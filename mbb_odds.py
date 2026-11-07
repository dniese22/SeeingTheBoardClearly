"""Refresh DraftKings NCAA men's basketball odds from SportsGameOdds."""

import json
import logging
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path

import polars as pl
import requests

from mbb_data import (
    DAYTON_SCHEDULE_SEASON,
    MIN_SEASON,
    OUTPUT_DIR,
    _load_schedules,
    _team_scope,
    _write_json,
    export_mbb_data,
)

API_KEY_ENV = "SPORTSGAMEODDS_API_KEY"
API_URL = "https://api.sportsgameodds.com/v2/events"
LEAGUE_ID = "NCAAB"
BOOKMAKER_ID = "draftkings"
HISTORICAL_ODDS = (
    "points-home-game-sp-home",
    "points-all-game-ou-over",
)
UPCOMING_ODDS = (
    "points-home-game-ml-home",
    "points-away-game-ml-away",
    "points-home-game-sp-home",
    "points-away-game-sp-away",
    "points-all-game-ou-over",
    "points-all-game-ou-under",
)
MAX_START_TIME_DIFFERENCE = timedelta(hours=6)
MAX_HISTORICAL_PAGES_PER_RUN = 10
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
        raise ValueError("Game is missing its start timestamp.")
    if parsed.tzinfo is None:
        raise ValueError(f"Game timestamp has no timezone: {value!r}")
    return parsed.astimezone(timezone.utc)


def _game_start(game: dict) -> datetime:
    for key in ("start_date", "date", "game_date_time"):
        if game.get(key) is not None:
            return _parse_datetime(game[key])
    raise ValueError(f"Schedule game {game.get('game_id')} has no start timestamp.")


def _event_start(event: dict) -> datetime:
    status = event.get("status")
    if not isinstance(status, dict):
        raise ValueError(f"SportsGameOdds event {event.get('eventID')} has no status.")
    return _parse_datetime(status.get("startsAt"))


def _normalize_team_name(value: object) -> str:
    text = str(value or "").lower().replace("&", " and ")
    tokens = re.findall(r"[a-z0-9]+", text)
    replacements = {"st": "saint", "mt": "mount", "uconn": "connecticut"}
    return " ".join(replacements.get(token, token) for token in tokens)


def _team_aliases(schedules) -> dict[str, set[int]]:
    aliases: dict[str, set[int]] = defaultdict(set)
    for side in ("home", "away"):
        fields = [f"{side}_id", f"{side}_display_name"]
        for row in schedules.select(*fields).unique().to_dicts():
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
        if (
            game.get("home_id") in team_ids_by_season.get(season, set())
            or game.get("away_id") in team_ids_by_season.get(season, set())
        ):
            games.append(game)
    return games


def _pair_index(games: list[dict]) -> dict[tuple[int, int], list[dict]]:
    index: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for game in games:
        index[(int(game["home_id"]), int(game["away_id"]))].append(game)
    return index


def _event_team_name(event: dict, side: str) -> object:
    teams = event.get("teams")
    if not isinstance(teams, dict) or not isinstance(teams.get(side), dict):
        raise ValueError(
            f"SportsGameOdds event {event.get('eventID')} has invalid teams."
        )
    names = teams[side].get("names")
    if not isinstance(names, dict):
        raise ValueError(
            f"SportsGameOdds event {event.get('eventID')} has invalid team names."
        )
    return names.get("long") or names.get("medium") or names.get("short")


def _match_schedule_game(
    event: dict,
    aliases: dict[str, set[int]],
    pair_index: dict[tuple[int, int], list[dict]],
) -> dict | None:
    home_id = _resolve_team_id(_event_team_name(event, "home"), aliases)
    away_id = _resolve_team_id(_event_team_name(event, "away"), aliases)
    if home_id is None or away_id is None:
        return None
    candidates = pair_index.get((home_id, away_id), [])
    if not candidates:
        return None
    event_start = _event_start(event)
    candidates = [
        game
        for game in candidates
        if abs(_game_start(game) - event_start) <= MAX_START_TIME_DIFFERENCE
    ]
    if len(candidates) > 1:
        raise ValueError(
            "SportsGameOdds event ambiguously matches multiple scheduled games: "
            f"{_event_team_name(event, 'away')} @ "
            f"{_event_team_name(event, 'home')}."
        )
    return candidates[0] if candidates else None


def _number(value: object, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"SportsGameOdds returned a boolean for {field}.")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(
            f"SportsGameOdds returned an invalid {field}: {value!r}"
        ) from error
    if not (float("-inf") < parsed < float("inf")):
        raise ValueError(f"SportsGameOdds returned a non-finite {field}.")
    return parsed


def _market_offer(event: dict, odd_id: str) -> dict:
    odds = event.get("odds") or {}
    if not isinstance(odds, dict):
        raise ValueError(f"SportsGameOdds event {event.get('eventID')} has invalid odds.")
    market = odds.get(odd_id)
    if market is None:
        return {}
    if not isinstance(market, dict):
        raise ValueError(f"SportsGameOdds event {event.get('eventID')} has an invalid market.")
    bookmakers = market.get("byBookmaker") or {}
    if not isinstance(bookmakers, dict):
        raise ValueError(
            f"SportsGameOdds event {event.get('eventID')} has invalid bookmaker odds."
        )
    offer = bookmakers.get(BOOKMAKER_ID) or {}
    if not isinstance(offer, dict):
        raise ValueError(
            f"SportsGameOdds event {event.get('eventID')} has invalid DraftKings odds."
        )
    return offer


def _extract_history_lines(event: dict) -> dict[str, float | None]:
    spread_offer = _market_offer(event, "points-home-game-sp-home")
    total_offer = _market_offer(event, "points-all-game-ou-over")
    return {
        "home_spread": _number(spread_offer.get("closeSpread"), "closing home spread"),
        "total_line": _number(total_offer.get("closeOverUnder"), "closing game total"),
    }


def _american_odds(value: object, field: str) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    number = _number(text, field)
    if number is None:
        return None
    if number.is_integer():
        return f"+{int(number)}" if number > 0 else str(int(number))
    return f"+{number:g}" if number > 0 else f"{number:g}"


def _extract_future_lines(event: dict, game: dict) -> dict:
    home_moneyline = _market_offer(event, "points-home-game-ml-home")
    away_moneyline = _market_offer(event, "points-away-game-ml-away")
    home_spread = _market_offer(event, "points-home-game-sp-home")
    away_spread = _market_offer(event, "points-away-game-sp-away")
    over = _market_offer(event, "points-all-game-ou-over")
    under = _market_offer(event, "points-all-game-ou-under")
    start = _event_start(event)
    return {
        "game_id": int(game["game_id"]),
        "season": int(game["season"]),
        "commence_time": start.isoformat().replace("+00:00", "Z"),
        "away_team": str(game["away_display_name"]),
        "home_team": str(game["home_display_name"]),
        "away_moneyline": _american_odds(away_moneyline.get("odds"), "away moneyline"),
        "home_moneyline": _american_odds(home_moneyline.get("odds"), "home moneyline"),
        "away_spread": _number(away_spread.get("spread"), "away spread"),
        "away_spread_odds": _american_odds(away_spread.get("odds"), "away spread odds"),
        "home_spread": _number(home_spread.get("spread"), "home spread"),
        "home_spread_odds": _american_odds(home_spread.get("odds"), "home spread odds"),
        "total_line": _number(over.get("overUnder"), "game total"),
        "over_odds": _american_odds(over.get("odds"), "Over odds"),
        "under_odds": _american_odds(under.get("odds"), "Under odds"),
    }


def _read_cache() -> dict:
    if not ODDS_PATH.exists():
        return {
            "source": "SportsGameOdds",
            "history": {},
            "attempted": [],
            "cursors": {},
            "ranges": {},
        }
    payload = json.loads(ODDS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{ODDS_PATH} must contain a JSON object.")
    if payload.get("source") != "SportsGameOdds":
        logger.warning("Ignoring historical odds cache from a different provider.")
        return {
            "source": "SportsGameOdds",
            "history": {},
            "attempted": [],
            "cursors": {},
            "ranges": {},
        }
    for field, expected_type in (
        ("history", dict),
        ("attempted", list),
        ("cursors", dict),
        ("ranges", dict),
    ):
        if not isinstance(payload.get(field), expected_type):
            payload[field] = expected_type()
    return {
        "source": "SportsGameOdds",
        "history": payload["history"],
        "attempted": payload["attempted"],
        "cursors": payload["cursors"],
        "ranges": payload["ranges"],
    }


def _date_param(value: datetime) -> str:
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _request_page(
    session: requests.Session, params: dict, api_key: str
) -> tuple[list[dict], str | None]:
    response = session.get(
        API_URL,
        headers={"x-api-key": api_key},
        params=params,
        timeout=30,
    )
    if response.status_code == 401:
        raise RuntimeError(
            f"SportsGameOdds rejected {API_KEY_ENV} (HTTP 401). Check the "
            "repository secret against the active key used by the NFL team-totals workflow."
        )
    if response.status_code == 403:
        raise RuntimeError(
            "SportsGameOdds denied the request (HTTP 403). Historical event "
            "odds require the Pro plan or higher; check the subscription and billing."
        )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or payload.get("success") is not True:
        error = payload.get("error", "invalid events response") if isinstance(payload, dict) else "invalid response"
        raise ValueError(f"SportsGameOdds returned an unsuccessful response: {error}")
    events = payload.get("data")
    if not isinstance(events, list) or any(not isinstance(item, dict) for item in events):
        raise ValueError("SportsGameOdds events response has an invalid data list.")
    cursor = payload.get("nextCursor")
    if cursor is not None and not isinstance(cursor, str):
        raise ValueError("SportsGameOdds returned an invalid pagination cursor.")
    return events, cursor


def _format_odds_cache(cache: dict, now: datetime) -> dict:
    return {
        "source": "SportsGameOdds",
        "bookmaker": "DraftKings",
        "generated_at": now.isoformat(),
        "history": cache["history"],
        "attempted": sorted(cache["attempted"], key=int),
        "cursors": cache["cursors"],
        "ranges": cache["ranges"],
    }


def refresh_odds(
    api_key: str,
    schedules=None,
    now: datetime | None = None,
    session: requests.Session | None = None,
    max_historical_pages: int = MAX_HISTORICAL_PAGES_PER_RUN,
) -> tuple[dict, dict]:
    if not api_key or not api_key.strip():
        raise ValueError(f"{API_KEY_ENV} must not be empty.")
    if isinstance(max_historical_pages, bool) or not isinstance(max_historical_pages, int) or max_historical_pages < 0:
        raise ValueError("max_historical_pages must be a non-negative integer.")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    now = now.astimezone(timezone.utc)
    schedules = schedules if schedules is not None else _load_schedules()
    team_ids_by_season, _, _ = _team_scope(schedules)
    scoped_games = _scope_games(schedules, team_ids_by_season)
    aliases = _team_aliases(schedules)
    pair_index = _pair_index(scoped_games)
    cache = _read_cache()
    history = cache["history"]
    attempted = {str(game_id) for game_id in cache["attempted"]}
    cursors = cache["cursors"]
    ranges = cache["ranges"]
    games_by_season: dict[int, list[dict]] = defaultdict(list)
    for game in scoped_games:
        if game.get("status_type_completed"):
            games_by_season[int(game["season"])].append(game)

    own_session = session is None
    client = session or requests.Session()
    try:
        pages_remaining = max_historical_pages
        for season, season_games in sorted(games_by_season.items()):
            pending = [
                game for game in season_games
                if str(game["game_id"]) not in attempted
            ]
            if not pending or pages_remaining == 0:
                continue

            range_info = ranges.get(str(season))
            cursor = cursors.get(str(season))
            if cursor and isinstance(range_info, dict):
                starts_after = range_info["starts_after"]
                starts_before = range_info["starts_before"]
            else:
                starts = [_game_start(game) for game in pending]
                starts_after = _date_param(min(starts))
                starts_before = _date_param(max(starts) + timedelta(days=1))
                ranges[str(season)] = {
                    "starts_after": starts_after,
                    "starts_before": starts_before,
                }
                cursor = None

            params = {
                "leagueID": LEAGUE_ID,
                "finalized": "true",
                "includeOpenCloseOdds": "true",
                "oddID": ",".join(HISTORICAL_ODDS),
                "bookmakerID": BOOKMAKER_ID,
                "startsAfter": starts_after,
                "startsBefore": starts_before,
                "limit": 100,
            }
            seen_cursors = set()
            while pages_remaining > 0:
                page_params = {**params}
                if cursor:
                    if cursor in seen_cursors:
                        raise ValueError("SportsGameOdds repeated a pagination cursor.")
                    seen_cursors.add(cursor)
                    page_params["cursor"] = cursor
                events, next_cursor = _request_page(client, page_params, api_key)
                pages_remaining -= 1
                for event in events:
                    if event.get("leagueID") not in (None, LEAGUE_ID):
                        continue
                    game = _match_schedule_game(event, aliases, pair_index)
                    if game is None or int(game["season"]) != season:
                        continue
                    game_id = str(game["game_id"])
                    if game_id in attempted:
                        continue
                    lines = _extract_history_lines(event)
                    available = (
                        lines["home_spread"] is not None
                        or lines["total_line"] is not None
                    )
                    history[game_id] = {
                        "season": season,
                        **lines,
                        "status": "available" if available else "unavailable",
                    }
                    attempted.add(game_id)

                if not events or not next_cursor:
                    cursors.pop(str(season), None)
                    range_start = _parse_datetime(starts_after)
                    range_end = _parse_datetime(starts_before)
                    for game in season_games:
                        game_id = str(game["game_id"])
                        start = _game_start(game)
                        if (
                            game_id not in attempted
                            and range_start <= start < range_end
                        ):
                            history[game_id] = {
                                "season": season,
                                "home_spread": None,
                                "total_line": None,
                                "status": "unavailable",
                            }
                            attempted.add(game_id)
                    ranges.pop(str(season), None)
                    break
                cursor = next_cursor
                cursors[str(season)] = cursor
            if pages_remaining == 0:
                break

        future_games = [
            game
            for game in scoped_games
            if int(game["season"]) == DAYTON_SCHEDULE_SEASON
            and not game.get("status_type_completed")
            and _game_start(game) > now
        ]
        futures_by_id = {}
        if future_games:
            starts_before = _date_param(
                max(_game_start(game) for game in future_games) + timedelta(days=1)
            )
            params = {
                "leagueID": LEAGUE_ID,
                "oddsAvailable": "true",
                "includeOpenCloseOdds": "false",
                "oddID": ",".join(UPCOMING_ODDS),
                "bookmakerID": BOOKMAKER_ID,
                "startsAfter": _date_param(now),
                "startsBefore": starts_before,
                "limit": 100,
            }
            cursor = None
            seen_cursors = set()
            while True:
                page_params = {**params}
                if cursor:
                    if cursor in seen_cursors:
                        raise ValueError("SportsGameOdds repeated an upcoming pagination cursor.")
                    seen_cursors.add(cursor)
                    page_params["cursor"] = cursor
                events, cursor = _request_page(client, page_params, api_key)
                for event in events:
                    if event.get("leagueID") not in (None, LEAGUE_ID):
                        continue
                    game = _match_schedule_game(event, aliases, pair_index)
                    if game is None or int(game["season"]) != DAYTON_SCHEDULE_SEASON:
                        continue
                    game_id = str(game["game_id"])
                    if game_id in futures_by_id:
                        raise ValueError(
                            f"SportsGameOdds returned duplicate upcoming game {game_id}."
                        )
                    futures_by_id[game_id] = _extract_future_lines(event, game)
                if not cursor or not events:
                    break
    finally:
        if own_session:
            client.close()

    cache["attempted"] = sorted(attempted, key=int)
    odds_payload = _format_odds_cache(cache, now)
    futures_payload = {
        "source": "SportsGameOdds",
        "bookmaker": "DraftKings",
        "generated_at": now.isoformat(),
        "games": sorted(
            futures_by_id.values(),
            key=lambda game: (game["commence_time"], game["away_team"]),
        ),
    }
    return odds_payload, futures_payload


def refresh_and_export(api_key: str | None = None) -> None:
    api_key = api_key or os.environ.get(API_KEY_ENV)
    if not api_key:
        raise RuntimeError(
            f"Set the {API_KEY_ENV} environment variable using the existing "
            "GitHub Actions repository secret; do not commit or paste the API key."
        )
    schedules = _load_schedules()
    odds_payload, futures_payload = refresh_odds(api_key, schedules=schedules)
    _write_json(ODDS_PATH, odds_payload)
    _write_json(FUTURES_PATH, futures_payload)
    export_mbb_data(schedules=schedules, odds_payload=odds_payload)
    attempted = set(odds_payload["attempted"])
    team_ids_by_season, _, _ = _team_scope(schedules)
    remaining = sum(
        str(game["game_id"]) not in attempted
        for game in _scope_games(schedules, team_ids_by_season)
        if game.get("status_type_completed")
    )
    logger.info(
        "Published %s cached historical lines, %s upcoming DraftKings games, "
        "and %s historical games remain to be checked.",
        len(odds_payload["history"]),
        len(futures_payload["games"]),
        remaining,
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    refresh_and_export()


if __name__ == "__main__":
    main()
