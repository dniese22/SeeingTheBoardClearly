"""Fetch public ESPN NFL odds and export upcoming game lines to CSV."""

import logging
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path

import nflreadpy as nfl
import polars as pl
import requests

ROOT_DIR = Path(__file__).resolve().parent
STATIC_DIR = ROOT_DIR / "static"
PULLED_DATA_DIR = ROOT_DIR / "pulled_data"
OUTPUT_FILENAME = "nflBettingLines.csv"
OUTPUT_PATH = ROOT_DIR / OUTPUT_FILENAME
ESPN_SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary"
logger = logging.getLogger(__name__)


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
    # nflreadpy kickoff times are Eastern; NFL games avoid DST transition hours.
    eastern_offset = -4 if dst_start <= game_date < dst_end else -5
    eastern_timezone = timezone(timedelta(hours=eastern_offset))
    return datetime.combine(game_date, start_time, tzinfo=eastern_timezone).astimezone(
        timezone.utc
    )


def _next_unplayed_games(
    schedules: pl.DataFrame, season: int, now: datetime
) -> list[dict]:
    upcoming = schedules.filter(
        (pl.col("season") == season)
        & pl.col("result").is_null()
        & pl.col("home_team").is_not_null()
        & pl.col("away_team").is_not_null()
    )
    candidates = []
    for game in upcoming.to_dicts():
        if (
            game.get("gameday") is None
            or game.get("gametime") is None
            or game.get("espn") is None
        ):
            logger.warning(
                "Skipping unplayed game %s at %s because its date, time, or ESPN id is missing.",
                game.get("away_team"),
                game.get("home_team"),
            )
            continue
        kickoff = _schedule_kickoff_utc(game["gameday"], game["gametime"])
        if kickoff <= now:
            continue
        game["kickoff_utc"] = kickoff
        candidates.append(game)

    candidates.sort(key=lambda game: game["kickoff_utc"])
    next_game_by_team = {}
    for game in candidates:
        for team in (game["away_team"], game["home_team"]):
            next_game_by_team.setdefault(str(team), game)

    selected_games = {}
    for team, game in next_game_by_team.items():
        event_id = str(game["espn"])
        selected_games.setdefault(event_id, {"game": game, "teams": set()})[
            "teams"
        ].add(team)
    return list(selected_games.values())


def _market_value(market: dict, side: str, state: str, key: str) -> object:
    return ((market.get(side) or {}).get(state) or {}).get(key)


def _extract_bookmaker_lines(
    pickcenter: dict, game: dict, season: int, event_id: str, teams: set[str]
) -> dict:
    moneyline = pickcenter.get("moneyline") or {}
    spread = pickcenter.get("pointSpread") or {}
    total = pickcenter.get("total") or {}
    away_odds = pickcenter.get("awayTeamOdds") or {}
    home_odds = pickcenter.get("homeTeamOdds") or {}
    total_line = pickcenter.get("overUnder")

    return {
        "season": season,
        "week": game.get("week"),
        "game_type": game.get("game_type"),
        "event_id": event_id,
        "event_name": pickcenter.get("event_name"),
        "gameday": str(game["gameday"])[:10],
        "kickoff_utc": game["kickoff_utc"].isoformat(),
        "away_team": game["away_team"],
        "home_team": game["home_team"],
        "teams_with_this_as_next_game": ",".join(sorted(teams)),
        "provider": (pickcenter.get("provider") or {}).get("name"),
        "spread_line": pickcenter.get("spread"),
        "spread_details": pickcenter.get("details"),
        "away_spread_open_line": _market_value(spread, "away", "open", "line"),
        "away_spread_open_odds": _market_value(spread, "away", "open", "odds"),
        "away_spread_close_line": _market_value(spread, "away", "close", "line"),
        "away_spread_close_odds": _market_value(spread, "away", "close", "odds"),
        "home_spread_open_line": _market_value(spread, "home", "open", "line"),
        "home_spread_open_odds": _market_value(spread, "home", "open", "odds"),
        "home_spread_close_line": _market_value(spread, "home", "close", "line"),
        "home_spread_close_odds": _market_value(spread, "home", "close", "odds"),
        "total_line": total_line,
        "over_open_line": _market_value(total, "over", "open", "line"),
        "over_open_odds": _market_value(total, "over", "open", "odds"),
        "over_close_line": _market_value(total, "over", "close", "line"),
        "over_close_odds": _market_value(total, "over", "close", "odds"),
        "under_open_line": _market_value(total, "under", "open", "line"),
        "under_open_odds": _market_value(total, "under", "open", "odds"),
        "under_close_line": _market_value(total, "under", "close", "line"),
        "under_close_odds": _market_value(total, "under", "close", "odds"),
        "away_moneyline_open": _market_value(moneyline, "away", "open", "odds"),
        "away_moneyline_close": _market_value(moneyline, "away", "close", "odds")
        or away_odds.get("moneyLine"),
        "home_moneyline_open": _market_value(moneyline, "home", "open", "odds"),
        "home_moneyline_close": _market_value(moneyline, "home", "close", "odds")
        or home_odds.get("moneyLine"),
        "away_favorite": away_odds.get("favorite"),
        "home_favorite": home_odds.get("favorite"),
    }


def pull_nfl_betting_lines(now: datetime | None = None) -> pl.DataFrame:
    """Fetch public ESPN odds for every team's next unstarted NFL game."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    now = now.astimezone(timezone.utc)
    season = int(nfl.get_current_season())
    schedules = nfl.load_schedules(seasons=True)
    selected_games = _next_unplayed_games(schedules, season, now)
    if not selected_games:
        raise RuntimeError(f"No unplayed NFL games with ESPN IDs found for season {season}.")

    rows = []
    for selected in selected_games:
        game = selected["game"]
        event_id = str(game["espn"])
        response = requests.get(
            ESPN_SUMMARY_URL,
            params={"event": event_id},
            timeout=30,
        )
        response.raise_for_status()
        summary = response.json()
        if not isinstance(summary, dict):
            raise ValueError(f"ESPN returned an invalid summary for event {event_id}.")

        pickcenter = summary.get("pickcenter") or []
        if isinstance(pickcenter, dict):
            pickcenter = [pickcenter]
        if not isinstance(pickcenter, list):
            raise ValueError(f"ESPN returned invalid odds data for event {event_id}.")
        event_header = summary.get("header") or {}
        event_name = (
            event_header.get("name")
            or event_header.get("shortName")
            or f"{game['away_team']} at {game['home_team']}"
        )
        for bookmaker in pickcenter:
            if not isinstance(bookmaker, dict):
                raise ValueError(f"ESPN returned invalid odds data for event {event_id}.")
            odds = _extract_bookmaker_lines(
                {**bookmaker, "event_name": event_name},
                game,
                season,
                event_id,
                selected["teams"],
            )
            has_lines = any(
                odds.get(key) is not None
                for key in (
                    "spread_line",
                    "total_line",
                    "away_moneyline_close",
                    "home_moneyline_close",
                )
            )
            if has_lines:
                rows.append(odds)

        if not pickcenter or not any(
            row["event_id"] == event_id for row in rows
        ):
            logger.warning(
                "ESPN has no betting lines for %s at %s (event %s).",
                game["away_team"],
                game["home_team"],
                event_id,
            )
            rows.append(
                {
                    "season": season,
                    "week": game.get("week"),
                    "game_type": game.get("game_type"),
                    "event_id": event_id,
                    "gameday": str(game["gameday"])[:10],
                    "kickoff_utc": game["kickoff_utc"].isoformat(),
                    "away_team": game["away_team"],
                    "home_team": game["home_team"],
                    "teams_with_this_as_next_game": ",".join(
                        sorted(selected["teams"])
                    ),
                    "fetch_status": "no_lines_available",
                }
            )

    lines = pl.DataFrame(rows, infer_schema_length=None)
    if not any(
        lines[column].is_not_null().any()
        for column in (
            "spread_line",
            "total_line",
            "away_moneyline_close",
            "home_moneyline_close",
        )
        if column in lines.columns
    ):
        raise RuntimeError("ESPN returned no betting lines for the selected NFL games.")

    PULLED_DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    output_paths = (
        OUTPUT_PATH,
        PULLED_DATA_DIR / OUTPUT_FILENAME,
        STATIC_DIR / OUTPUT_FILENAME,
    )
    for output_path in output_paths:
        lines.write_csv(output_path)
    logger.info(
        "Saved ESPN NFL betting lines for season %s to %s (%s rows).",
        season,
        ", ".join(map(str, output_paths)),
        lines.height,
    )
    return lines


def pull_nfl_betting_lines_on_startup() -> None:
    try:
        pull_nfl_betting_lines()
    except (requests.RequestException, RuntimeError, ValueError, OSError):
        logger.exception("Unable to fetch NFL betting lines from ESPN on startup.")
