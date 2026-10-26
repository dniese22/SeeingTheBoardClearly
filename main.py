from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging
import os
import time
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import nflreadpy as nfl
import polars as pl
import requests
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

STATIC_DIR = Path(__file__).resolve().parent / "static"
PULLED_DATA_DIR = Path(__file__).resolve().parent / "pulled_data"
ROOT_DIR = Path(__file__).resolve().parent
RUNDOWN_API_BASE_URL = "https://therundown.io/api/v2"
RUNDOWN_MARKET_IDS = (1, 2, 3)
RUNDOWN_SPORT_IDS = {"PRE": 25, "REG": 2, "POST": 26}
TEAM_ABBREVIATION_ALIASES = {"JAC": "JAX", "LAR": "LA", "WSH": "WAS"}
logger = logging.getLogger(__name__)
if not STATIC_DIR.is_dir():
    raise RuntimeError(f"Static directory not found: '{STATIC_DIR}'. Create a 'static' folder next to main.py.")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        pull_rundown_lines()
    except (requests.RequestException, RuntimeError, ValueError, OSError):
        logger.exception("Unable to fetch The Rundown betting lines on startup.")
    yield


app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _canonical_team_abbreviation(team: dict) -> str | None:
    if not isinstance(team, dict):
        raise ValueError("The Rundown event includes an invalid team entry.")
    abbreviation = team.get("abbreviation")
    if not abbreviation:
        return None
    abbreviation = str(abbreviation).strip().upper()
    return TEAM_ABBREVIATION_ALIASES.get(abbreviation, abbreviation)


def _schedule_kickoff_utc(gameday: object, gametime: object) -> datetime:
    game_date = date.fromisoformat(str(gameday)[:10])
    start_time = (
        gametime
        if isinstance(gametime, datetime_time)
        else datetime_time.fromisoformat(str(gametime))
    )
    first_sunday = date(game_date.year, 3, 1)
    dst_start = first_sunday + timedelta(days=(6 - first_sunday.weekday()) % 7 + 7)
    dst_end = date(game_date.year, 11, 1)
    dst_end += timedelta(days=(6 - dst_end.weekday()) % 7)
    # nflreadpy schedule kickoff times are Eastern; NFL kickoffs avoid DST transition hours.
    eastern_offset = -4 if dst_start <= game_date < dst_end else -5
    eastern_timezone = timezone(timedelta(hours=eastern_offset))
    return datetime.combine(game_date, start_time, tzinfo=eastern_timezone).astimezone(
        timezone.utc
    )


def _next_unplayed_games(schedules: pl.DataFrame, season: int, now: datetime) -> list[dict]:
    upcoming = schedules.filter(
        (pl.col("season") == season)
        & pl.col("result").is_null()
        & pl.col("home_team").is_not_null()
        & pl.col("away_team").is_not_null()
    )
    candidates = []
    for game in upcoming.to_dicts():
        if game.get("gameday") is None or game.get("gametime") is None:
            raise ValueError(
                f"Unplayed game {game.get('away_team')} at {game.get('home_team')} "
                "is missing its scheduled date or time."
            )
        game_type = str(game.get("game_type", ""))
        sport_id = RUNDOWN_SPORT_IDS.get(game_type)
        if sport_id is None:
            raise ValueError(f"Unsupported NFL game type for The Rundown: {game_type}")
        kickoff = _schedule_kickoff_utc(game["gameday"], game["gametime"])
        if kickoff <= now:
            continue
        game["kickoff_utc"] = kickoff
        game["sport_id"] = sport_id
        candidates.append(game)

    candidates.sort(key=lambda game: game["kickoff_utc"])
    next_game_by_team = {}
    for game in candidates:
        for team in (game["away_team"], game["home_team"]):
            next_game_by_team.setdefault(str(team), game)

    selected_games = {}
    for team, game in next_game_by_team.items():
        game_key = (
            game["game_type"],
            game["week"],
            game["gameday"],
            game["away_team"],
            game["home_team"],
        )
        selected_games.setdefault(game_key, {"game": game, "teams": set()})["teams"].add(team)
    return list(selected_games.values())


def _rundown_event_teams(event: dict) -> tuple[str | None, str | None]:
    teams = event.get("teams")
    if not isinstance(teams, list) or len(teams) != 2:
        raise ValueError(f"The Rundown event {event.get('event_id')} has invalid teams data.")
    return _canonical_team_abbreviation(teams[0]), _canonical_team_abbreviation(teams[1])


def pull_rundown_lines(now: datetime | None = None) -> pl.DataFrame:
    """Fetch The Rundown lines for every team's next not-yet-started NFL game."""
    api_key = os.getenv("THERUNDOWN_API_KEY")
    if not api_key:
        raise RuntimeError("THERUNDOWN_API_KEY is not set.")

    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    now = now.astimezone(timezone.utc)
    season = int(nfl.get_current_season())
    schedules = nfl.load_schedules(seasons=True)
    selected_games = _next_unplayed_games(schedules, season, now)
    if not selected_games:
        raise RuntimeError(f"No unplayed NFL games found for season {season}.")

    games_by_date_and_sport = {}
    for selected in selected_games:
        game = selected["game"]
        request_key = (game["sport_id"], game["kickoff_utc"].date().isoformat())
        games_by_date_and_sport.setdefault(request_key, []).append(selected)

    rows = []
    headers = {"X-TheRundown-Key": api_key}
    market_ids = set(RUNDOWN_MARKET_IDS)
    for (sport_id, event_date), date_games in games_by_date_and_sport.items():
        response = requests.get(
            f"{RUNDOWN_API_BASE_URL}/sports/{sport_id}/events/{event_date}",
            headers=headers,
            params={"market_ids": ",".join(map(str, RUNDOWN_MARKET_IDS)), "main_line": "true"},
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError(
                f"The Rundown response for sport {sport_id} on {event_date} was not an object."
            )
        events = payload.get("events")
        if not isinstance(events, list):
            raise ValueError(
                f"The Rundown response for sport {sport_id} on {event_date} "
                "did not include an events list."
            )
        events_by_matchup = {}
        for event in events:
            if not isinstance(event, dict):
                raise ValueError(
                    f"The Rundown response for sport {sport_id} on {event_date} "
                    "contains an invalid event."
                )
            away_team, home_team = _rundown_event_teams(event)
            if away_team and home_team:
                events_by_matchup[(away_team, home_team)] = event

        for selected in date_games:
            game = selected["game"]
            away_team = _canonical_team_abbreviation({"abbreviation": game["away_team"]})
            home_team = _canonical_team_abbreviation({"abbreviation": game["home_team"]})
            event = events_by_matchup.get((away_team, home_team))
            event_schedule = (event.get("schedule") or {}) if event else {}
            if not isinstance(event_schedule, dict):
                raise ValueError(f"The Rundown event {event.get('event_id')} has invalid schedule data.")
            common = {
                "season": season,
                "week": game["week"],
                "game_type": game["game_type"],
                "sport_id": sport_id,
                "gameday": event_date,
                "scheduled_gameday": str(game["gameday"])[:10],
                "kickoff_utc": game["kickoff_utc"].isoformat(),
                "away_team": game["away_team"],
                "home_team": game["home_team"],
                "teams_with_this_as_next_game": ",".join(sorted(selected["teams"])),
                "event_id": str(event["event_id"]) if event else None,
                "event_name": event_schedule.get("event_name") if event else None,
                "fetch_status": "ok" if event else "event_not_returned",
            }
            if event is None:
                logger.warning(
                    "The Rundown did not return the scheduled matchup %s at %s.",
                    f"{game['away_team']} @ {game['home_team']}",
                    event_date,
                )
                rows.append({**common, "market_id": None, "market_name": None})
                continue

            odds_rows = 0
            markets = event.get("markets") or []
            if not isinstance(markets, list):
                raise ValueError(f"The Rundown event {event.get('event_id')} has invalid markets data.")
            for market in markets:
                try:
                    market_id = int(market["market_id"])
                    period_id = int(market.get("period_id", 0))
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(
                        f"The Rundown event {event.get('event_id')} has invalid market data."
                    ) from exc
                if market_id not in market_ids or period_id != 0:
                    continue
                for participant in market.get("participants") or []:
                    for line in participant.get("lines") or []:
                        for affiliate_id, price in (line.get("prices") or {}).items():
                            if not isinstance(price, dict):
                                raise ValueError(
                                    f"The Rundown event {event.get('event_id')} has "
                                    "an invalid price entry."
                                )
                            rows.append(
                                {
                                    **common,
                                    "market_id": market_id,
                                    "market_name": market.get("name"),
                                    "period_id": period_id,
                                    "participant": participant.get("name"),
                                    "line_value": line.get("value"),
                                    "affiliate_id": affiliate_id,
                                    "price": price.get("price"),
                                    "is_main_line": price.get("is_main_line"),
                                    "updated_at": price.get("updated_at"),
                                }
                            )
                            odds_rows += 1
            if odds_rows == 0:
                rows.append(
                    {
                        **common,
                        "market_id": None,
                        "market_name": None,
                        "fetch_status": "no_main_lines_returned",
                    }
                )

    lines = pl.DataFrame(rows, infer_schema_length=None)
    if "price" not in lines.columns or lines["price"].null_count() == lines.height:
        raise RuntimeError("The Rundown returned no betting prices for the selected games.")

    PULLED_DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    root_output_path = ROOT_DIR / "pullingFromRundown.csv"
    local_output_path = PULLED_DATA_DIR / "pullingFromRundown.csv"
    published_output_path = STATIC_DIR / "pullingFromRundown.csv"
    lines.write_csv(root_output_path)
    lines.write_csv(local_output_path)
    lines.write_csv(published_output_path)
    logger.info(
        "Saved The Rundown lines for NFL season %s to %s, %s, and %s (%s rows).",
        season,
        root_output_path,
        local_output_path,
        published_output_path,
        lines.height,
    )
    return lines


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


# --- Metrics ---

EXCLUDED_SCHEDULE_COLS = {
    "surface",
    "wind",
    "away_qb_id",
    "home_qb_id",
    "away_qb_name",
    "home_qb_name",
    "away_coach",
    "home_coach",
    "referee",
    "stadium_id",
    "stadium",
}
METRIC_REQUIRED_COLS = [
    "season",
    "home_team",
    "away_team",
    "home_score",
    "away_score",
    "spread_line",
    "total_line",
    "result",
]

METRIC_DEFINITIONS = {
    "win_pct": "Team win rate (straight up). Home uses result > 0; Away uses result < 0.",
    "over_pct": "Over rate: (home_score + away_score) > total_line",
    "ats_pct": "Against the spread win rate from team perspective (cover the spread)",
    "cover_pct": "ATS cover rate (same as ats_pct in this MVP definition)",
}


@lru_cache(maxsize=1)
def _team_metrics(_hour: int) -> pl.DataFrame:
    """Per-season, per-team win/over/ATS rates for every season. Cached; `_hour` is the cache key."""
    schedules = nfl.load_schedules(seasons=True)
    schedule_cols = [column for column in schedules.columns if column not in EXCLUDED_SCHEDULE_COLS]
    games = (
        schedules.select(schedule_cols)
        .drop_nulls(subset=METRIC_REQUIRED_COLS)
        .with_columns(pl.col("result").cast(pl.Float64, strict=False))
        .drop_nulls(subset=["result"])
    )
    over = pl.col("home_score") + pl.col("away_score") > pl.col("total_line")
    margin = pl.col("result") - pl.col("spread_line")  # >0 home covers, <0 away covers, 0 push
    

    def side(team: str, sign: int) -> pl.DataFrame:  # sign: +1 home, -1 away
        return games.select(
            "season",
            team=pl.col(team),
            win=sign * pl.col("result") > 0,
            over=over,
            ats=pl.when(margin == 0).then(None).otherwise(sign * margin > 0),  # None = push
        )

    return (
        pl.concat([side("home_team", 1), side("away_team", -1)])
        .group_by("season", "team")
        .agg(
            games=pl.len(),
            win_pct=pl.col("win").mean(),
            over_pct=pl.col("over").mean(),
            ats_pct=pl.col("ats").mean(),  # mean() skips nulls, so pushes are excluded
            pushes=pl.col("ats").null_count(),
        )
        .with_columns(cover_pct=pl.col("ats_pct"))
        .sort("season", "team")
    )


def _metrics() -> pl.DataFrame:
    return _team_metrics(int(time.time() // 3600))  # refreshes at most once an hour


# --- API ---

@app.get("/api/team_metrics/seasons")
def team_metrics_seasons():
    return {"status": "ok", "seasons": _metrics()["season"].unique().sort().to_list()}


@app.get("/api/team_metrics")
def team_metrics(season: int | None = Query(default=None)):
    df = _metrics()
    if season is not None:
        df = df.filter(pl.col("season") == season)
    response = {"status": "ok", "season": season, "metric_definitions": METRIC_DEFINITIONS, "teams": df.to_dicts()}
    if df.is_empty():
        response["message"] = "No rows found for that season."
    return response


def main() -> None:
    pull_rundown_lines()
    print(
        "Saved The Rundown lines to "
        f"{ROOT_DIR / 'pullingFromRundown.csv'}, "
        f"{PULLED_DATA_DIR / 'pullingFromRundown.csv'} and "
        f"{STATIC_DIR / 'pullingFromRundown.csv'}"
    )


if __name__ == "__main__":
    main()
