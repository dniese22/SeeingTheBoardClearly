"""Refresh DraftKings NCAA men's basketball odds from The Odds API."""

import json
import logging
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path

import requests
import polars as pl

from mbb_data import (
    DAYTON_SCHEDULE_SEASON,
    MAX_JSON_BYTES,
    MIN_SEASON,
    OUTPUT_DIR,
    _load_schedules,
    _team_scope,
    _write_json,
    export_mbb_data,
)

API_KEY_ENV = "ODDS_API_KEY"
API_BASE = "https://api.the-odds-api.com/v4"
SPORT_KEY = "basketball_ncaab"
BOOKMAKER = "draftkings"
HISTORICAL_MARKETS = ("spreads", "totals")
UPCOMING_MARKETS = ("h2h", "spreads", "totals")
SNAPSHOT_SECONDS = 5 * 60
MAX_START_TIME_DIFFERENCE = timedelta(hours=6)
MAX_HISTORICAL_SNAPSHOTS_PER_RUN = 10
ODDS_PATH = OUTPUT_DIR / "odds.json"
FUTURES_PATH = OUTPUT_DIR / "futures.json"
logger = logging.getLogger(__name__)


def _parse_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif value is not None:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError(f"Invalid game timestamp: {value!r}") from error
    else:
        raise ValueError("Schedule game is missing its start timestamp.")
    if parsed.tzinfo is None:
        raise ValueError(f"Game timestamp has no timezone: {value!r}")
    return parsed.astimezone(timezone.utc)


def _game_start(game: dict) -> datetime:
    for key in ("start_date", "date", "game_date_time"):
        if game.get(key) is not None:
            return _parse_datetime(game[key])
    raise ValueError(
        f"Schedule game {game.get('game_id')} has no start timestamp."
    )


def _snapshot_time(game: dict) -> datetime:
    target = _game_start(game) - timedelta(minutes=1)
    timestamp = int(target.timestamp())
    rounded = timestamp - timestamp % SNAPSHOT_SECONDS
    return datetime.fromtimestamp(rounded, tz=timezone.utc)


def _normalize_team_name(value: object) -> str:
    text = str(value or "").lower().replace("&", " and ")
    tokens = re.findall(r"[a-z0-9]+", text)
    replacements = {"st": "saint", "mt": "mount", "uconn": "connecticut"}
    return " ".join(replacements.get(token, token) for token in tokens)


def _team_aliases(schedules) -> dict[str, set[int]]:
    aliases: dict[str, set[int]] = defaultdict(set)
    for side in ("home", "away"):
        for row in schedules.select(f"{side}_id", f"{side}_display_name").unique().to_dicts():
            team_id = row.get(f"{side}_id")
            name = row.get(f"{side}_display_name")
            if team_id is None or not name:
                continue
            tokens = _normalize_team_name(name).split()
            if not tokens:
                continue
            aliases[" ".join(tokens)].add(int(team_id))
            for count in (1, 2):
                if count <= len(tokens):
                    alias = " ".join(tokens[:count])
                    if len(alias) >= 4:
                        aliases[alias].add(int(team_id))
    return aliases


def _resolve_team_id(name: object, aliases: dict[str, set[int]]) -> int | None:
    normalized = _normalize_team_name(name)
    ids = aliases.get(normalized, set())
    if len(ids) == 1:
        return next(iter(ids))

    similar = [
        (SequenceMatcher(None, normalized, alias).ratio(), team_ids)
        for alias, team_ids in aliases.items()
        if len(normalized) >= 6
        and len(alias) >= 6
        and (normalized in alias or alias in normalized)
    ]
    similar.sort(key=lambda result: result[0], reverse=True)
    if similar and similar[0][0] >= 0.8:
        best_score = similar[0][0]
        best_ids = {
            team_id
            for score, team_ids in similar
            if score == best_score
            for team_id in team_ids
        }
        if len(best_ids) == 1:
            return next(iter(best_ids))
    return None


def _scope_games(
    schedules,
    team_ids_by_season: dict[int, set[int]],
) -> list[dict]:
    games = []
    for game in schedules.filter(
        pl.col("season").is_between(MIN_SEASON, DAYTON_SCHEDULE_SEASON)
    ).to_dicts():
        season = int(game["season"])
        if not (
            game.get("home_id") in team_ids_by_season.get(season, set())
            or game.get("away_id") in team_ids_by_season.get(season, set())
        ):
            continue
        games.append(game)
    return games


def _pair_index(games: list[dict]) -> dict[tuple[int, int], list[dict]]:
    index: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for game in games:
        index[(int(game["home_id"]), int(game["away_id"]))].append(game)
    return index


def _match_schedule_game(
    event: dict,
    aliases: dict[str, set[int]],
    pair_index: dict[tuple[int, int], list[dict]],
) -> dict | None:
    home_id = _resolve_team_id(event.get("home_team"), aliases)
    away_id = _resolve_team_id(event.get("away_team"), aliases)
    if home_id is None or away_id is None:
        return None
    candidates = pair_index.get((home_id, away_id), [])
    if not candidates:
        return None
    event_start = _parse_datetime(event.get("commence_time"))
    candidates = [
        game
        for game in candidates
        if abs(_game_start(game) - event_start) <= MAX_START_TIME_DIFFERENCE
    ]
    if len(candidates) > 1:
        raise ValueError(
            "The Odds API event ambiguously matches multiple scheduled games: "
            f"{event.get('away_team')} @ {event.get('home_team')}."
        )
    return candidates[0] if candidates else None


def _number(value: object, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"The Odds API returned a boolean for {field}.")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"The Odds API returned an invalid {field}: {value!r}") from error
    if not (float("-inf") < parsed < float("inf")):
        raise ValueError(f"The Odds API returned a non-finite {field}.")
    return parsed


def _bookmaker_markets(event: dict) -> dict[str, dict]:
    bookmakers = event.get("bookmakers", [])
    if not isinstance(bookmakers, list):
        raise ValueError("The Odds API returned an invalid bookmakers list.")
    bookmaker = next(
        (
            entry
            for entry in bookmakers
            if isinstance(entry, dict) and entry.get("key") == BOOKMAKER
        ),
        None,
    )
    if bookmaker is None:
        return {}
    markets = bookmaker.get("markets", [])
    if not isinstance(markets, list):
        raise ValueError("The Odds API returned an invalid markets list.")
    return {
        market["key"]: market
        for market in markets
        if isinstance(market, dict) and isinstance(market.get("key"), str)
    }


def _market_outcomes(market: dict | None) -> list[dict]:
    if market is None:
        return []
    outcomes = market.get("outcomes", [])
    if not isinstance(outcomes, list):
        raise ValueError("The Odds API returned an invalid market outcomes list.")
    if any(not isinstance(outcome, dict) for outcome in outcomes):
        raise ValueError("The Odds API returned an invalid market outcome.")
    return outcomes


def _outcome_for_team(
    outcomes: list[dict],
    team_name: object,
    aliases: dict[str, set[int]],
) -> dict | None:
    team_id = _resolve_team_id(team_name, aliases)
    for outcome in outcomes:
        outcome_id = _resolve_team_id(outcome.get("name"), aliases)
        if team_id is not None and outcome_id == team_id:
            return outcome
    return None


def _extract_history_lines(
    event: dict, aliases: dict[str, set[int]]
) -> dict[str, float | None]:
    markets = _bookmaker_markets(event)
    home_name = event.get("home_team")
    spreads = _market_outcomes(markets.get("spreads"))
    home_spread = _number(
        (_outcome_for_team(spreads, home_name, aliases) or {}).get("point"),
        "home spread",
    )
    total_outcomes = _market_outcomes(markets.get("totals"))
    over = next(
        (
            outcome
            for outcome in total_outcomes
            if str(outcome.get("name", "")).casefold() == "over"
        ),
        None,
    )
    under = next(
        (
            outcome
            for outcome in total_outcomes
            if str(outcome.get("name", "")).casefold() == "under"
        ),
        None,
    )
    total_line = _number(
        (over or under or {}).get("point"),
        "game total",
    )
    if over is not None and under is not None:
        over_line = _number(over.get("point"), "Over total")
        under_line = _number(under.get("point"), "Under total")
        if over_line != under_line:
            raise ValueError(
                f"The Odds API returned inconsistent totals for event "
                f"{event.get('id')}."
            )
    return {"home_spread": home_spread, "total_line": total_line}


def _american_odds(value: object) -> str | None:
    number = _number(value, "American odds")
    if number is None:
        return None
    if number.is_integer():
        return f"+{int(number)}" if number > 0 else str(int(number))
    return f"+{number:g}" if number > 0 else f"{number:g}"


def _extract_future_lines(
    event: dict,
    game: dict,
    aliases: dict[str, set[int]],
) -> dict:
    markets = _bookmaker_markets(event)
    moneylines = _market_outcomes(markets.get("h2h"))
    spreads = _market_outcomes(markets.get("spreads"))
    totals = _market_outcomes(markets.get("totals"))
    home_name = event.get("home_team")
    away_name = event.get("away_team")
    home_moneyline = _outcome_for_team(moneylines, home_name, aliases)
    away_moneyline = _outcome_for_team(moneylines, away_name, aliases)
    home_spread = _outcome_for_team(spreads, home_name, aliases)
    away_spread = _outcome_for_team(spreads, away_name, aliases)
    over = next(
        (outcome for outcome in totals if str(outcome.get("name", "")).casefold() == "over"),
        None,
    )
    under = next(
        (outcome for outcome in totals if str(outcome.get("name", "")).casefold() == "under"),
        None,
    )
    total_line = _number((over or under or {}).get("point"), "game total")
    if over is not None and under is not None:
        over_line = _number(over.get("point"), "Over total")
        under_line = _number(under.get("point"), "Under total")
        if over_line != under_line:
            raise ValueError(
                f"The Odds API returned inconsistent totals for event "
                f"{event.get('id')}."
            )
    return {
        "game_id": int(game["game_id"]),
        "season": int(game["season"]),
        "commence_time": str(event.get("commence_time")),
        "away_team": str(game["away_display_name"]),
        "home_team": str(game["home_display_name"]),
        "away_moneyline": _american_odds(
            (away_moneyline or {}).get("price")
        ),
        "home_moneyline": _american_odds(
            (home_moneyline or {}).get("price")
        ),
        "away_spread": _number(
            (away_spread or {}).get("point"), "away spread"
        ),
        "away_spread_odds": _american_odds(
            (away_spread or {}).get("price")
        ),
        "home_spread": _number(
            (home_spread or {}).get("point"), "home spread"
        ),
        "home_spread_odds": _american_odds(
            (home_spread or {}).get("price")
        ),
        "total_line": total_line,
        "over_odds": _american_odds((over or {}).get("price")),
        "under_odds": _american_odds((under or {}).get("price")),
    }


def _request_json(
    session: requests.Session, path: str, params: dict, api_key: str
) -> object:
    response = session.get(
        f"{API_BASE}{path}",
        params={**params, "apiKey": api_key},
        timeout=30,
    )
    if not response.ok:
        if response.status_code == 401:
            raise RuntimeError(
                f"The Odds API rejected {API_KEY_ENV} (HTTP 401). Verify that "
                "the Actions secret contains the active API key from "
                "the-odds-api.com, copied without quotes or extra whitespace."
            )
        if response.status_code == 403:
            raise RuntimeError(
                "The Odds API denied the request (HTTP 403). Check that the "
                "account plan permits this endpoint and has credits remaining."
            )
        raise RuntimeError(
            f"The Odds API request failed with HTTP {response.status_code}."
        )
    try:
        return response.json()
    except requests.exceptions.JSONDecodeError as error:
        raise ValueError("The Odds API returned invalid JSON.") from error


def _read_cache() -> dict:
    if not ODDS_PATH.exists():
        return {"history": {}, "attempted": []}
    payload = json.loads(ODDS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{ODDS_PATH} must contain a JSON object.")
    history = payload.get("history")
    attempted = payload.get("attempted")
    if not isinstance(history, dict) or not isinstance(attempted, list):
        raise ValueError(f"{ODDS_PATH} has an invalid history cache.")
    return {"history": history, "attempted": attempted}


def refresh_odds(
    api_key: str,
    schedules=None,
    now: datetime | None = None,
    session: requests.Session | None = None,
    max_historical_snapshots: int = MAX_HISTORICAL_SNAPSHOTS_PER_RUN,
) -> tuple[dict, dict]:
    if not api_key or not api_key.strip():
        raise ValueError(f"{API_KEY_ENV} must not be empty.")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    if (
        isinstance(max_historical_snapshots, bool)
        or not isinstance(max_historical_snapshots, int)
        or max_historical_snapshots < 0
    ):
        raise ValueError("max_historical_snapshots must be a non-negative integer.")
    now = now.astimezone(timezone.utc)
    schedules = schedules if schedules is not None else _load_schedules()
    team_ids_by_season, _, _ = _team_scope(schedules)
    scoped_games = _scope_games(schedules, team_ids_by_season)
    aliases = _team_aliases(schedules)
    pair_index = _pair_index(scoped_games)
    cache = _read_cache()
    history = cache["history"]
    attempted = {str(game_id) for game_id in cache["attempted"]}

    pending = [
        game
        for game in scoped_games
        if game.get("status_type_completed")
        and str(game.get("game_id")) not in attempted
    ]
    snapshots: dict[datetime, list[dict]] = defaultdict(list)
    for game in pending:
        snapshots[_snapshot_time(game)].append(game)
    pending_snapshot_count = len(snapshots)
    snapshots = dict(sorted(snapshots.items())[:max_historical_snapshots])
    selected_game_ids = {
        str(game["game_id"])
        for snapshot_games in snapshots.values()
        for game in snapshot_games
    }

    own_session = session is None
    client = session or requests.Session()
    try:
        for index, (snapshot, snapshot_games) in enumerate(snapshots.items(), 1):
            payload = _request_json(
                client,
                f"/historical/sports/{SPORT_KEY}/odds",
                {
                    "bookmakers": BOOKMAKER,
                    "markets": ",".join(HISTORICAL_MARKETS),
                    "date": snapshot.isoformat(timespec="seconds").replace("+00:00", "Z"),
                    "oddsFormat": "american",
                },
                api_key,
            )
            if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
                raise ValueError("The Odds API historical response has no data list.")
            matched: dict[str, dict] = {}
            for event in payload["data"]:
                if not isinstance(event, dict):
                    raise ValueError("The Odds API returned an invalid historical event.")
                game = _match_schedule_game(event, aliases, pair_index)
                if game is not None and str(game["game_id"]) in selected_game_ids:
                    game_id = str(game["game_id"])
                    if game_id in matched:
                        raise ValueError(
                            f"The Odds API returned duplicate odds for game {game_id}."
                        )
                    matched[game_id] = _extract_history_lines(event, aliases)

            for game in snapshot_games:
                game_id = str(game["game_id"])
                lines = matched.get(game_id, {})
                available = (
                    lines.get("home_spread") is not None
                    or lines.get("total_line") is not None
                )
                history[game_id] = {
                    "season": int(game["season"]),
                    "home_spread": lines.get("home_spread"),
                    "total_line": lines.get("total_line"),
                    "snapshot_time": snapshot.isoformat().replace("+00:00", "Z"),
                    "status": "available" if available else "unavailable",
                }
                attempted.add(game_id)
            if index % 100 == 0:
                logger.info(
                    "Fetched historical odds for %s of %s snapshot times",
                    index,
                    len(snapshots),
                )
            if index < len(snapshots):
                time.sleep(0.05)

        current_games = [
            game
            for game in scoped_games
            if int(game["season"]) == DAYTON_SCHEDULE_SEASON
            and not game.get("status_type_completed")
        ]
        current_pair_index = _pair_index(current_games)
        current_payload = _request_json(
            client,
            f"/sports/{SPORT_KEY}/odds",
            {
                "bookmakers": BOOKMAKER,
                "markets": ",".join(UPCOMING_MARKETS),
                "oddsFormat": "american",
                "dateFormat": "iso",
            },
            api_key,
        )
        if not isinstance(current_payload, list):
            raise ValueError("The Odds API upcoming response must be a JSON list.")
        futures_by_id = {}
        for event in current_payload:
            if not isinstance(event, dict):
                raise ValueError("The Odds API returned an invalid upcoming event.")
            if _parse_datetime(event.get("commence_time")) <= now:
                continue
            game = _match_schedule_game(event, aliases, current_pair_index)
            if game is None:
                continue
            game_id = str(game["game_id"])
            if game_id in futures_by_id:
                raise ValueError(
                    f"The Odds API returned duplicate upcoming odds for game {game_id}."
                )
            futures_by_id[game_id] = _extract_future_lines(
                event, game, aliases
            )
    finally:
        if own_session:
            client.close()

    odds_payload = {
        "source": "The Odds API",
        "bookmaker": "DraftKings",
        "generated_at": now.isoformat(),
        "history": history,
        "attempted": sorted(attempted, key=int),
    }
    futures_payload = {
        "source": "The Odds API",
        "bookmaker": "DraftKings",
        "generated_at": now.isoformat(),
        "games": sorted(
            futures_by_id.values(),
            key=lambda game: (game["commence_time"], game["away_team"]),
        ),
    }
    remaining = max(0, pending_snapshot_count - len(snapshots))
    if remaining:
        logger.info(
            "%s historical snapshot requests remain; at most %s were fetched "
            "this run to limit API credit usage.",
            remaining,
            max_historical_snapshots,
        )
    return odds_payload, futures_payload


def refresh_and_export(api_key: str | None = None) -> None:
    api_key = api_key or os.environ.get(API_KEY_ENV)
    if not api_key:
        raise RuntimeError(
            f"Set the {API_KEY_ENV} environment variable using a GitHub Actions "
            "repository secret; do not commit or paste the API key."
        )
    schedules = _load_schedules()
    odds_payload, futures_payload = refresh_odds(api_key, schedules=schedules)
    _write_json(ODDS_PATH, odds_payload)
    _write_json(FUTURES_PATH, futures_payload)
    export_mbb_data(schedules=schedules, odds_payload=odds_payload)
    logger.info(
        "Published %s cached historical lines and %s upcoming DraftKings games.",
        len(odds_payload["history"]),
        len(futures_payload["games"]),
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    refresh_and_export()


if __name__ == "__main__":
    main()
