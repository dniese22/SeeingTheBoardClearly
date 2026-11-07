"""Capture DraftKings men's basketball odds from The Odds API."""

import json
import logging
import os
from datetime import datetime, timezone

import requests

from mbb_data import (
    DAYTON_SCHEDULE_SEASON,
    _load_schedules,
    _load_team_metadata,
    _team_scope,
    _write_json,
    export_mbb_data,
)
from mbb_odds import (
    FUTURES_PATH,
    ODDS_PATH,
    _american_odds,
    _game_start,
    _match_schedule_game,
    _number,
    _pair_index,
    _parse_datetime,
    _scope_games,
    _team_aliases,
)

API_KEY_ENV = "ODDS_API_KEY"
API_URL = "https://api.the-odds-api.com/v4/sports/basketball_ncaab/odds"
SOURCE = "The Odds API"
BOOKMAKER = "draftkings"
CAPTURED_FIELDS = (
    "home_spread", "total_line", "home_moneyline", "away_moneyline",
    "home_spread_odds", "away_spread", "away_spread_odds", "over_odds", "under_odds",
)
logger = logging.getLogger(__name__)


def _read_cache() -> dict:
    if not ODDS_PATH.exists():
        return {"history": {}}
    payload = json.loads(ODDS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("history"), dict):
        raise ValueError(f"{ODDS_PATH} has an invalid historical odds cache.")
    if payload.get("source") not in ("SportsGameOdds", SOURCE):
        raise ValueError(f"{ODDS_PATH} has an unsupported odds provider.")
    return payload


def _request_odds(session: requests.Session, api_key: str) -> list[dict]:
    try:
        response = session.get(
            API_URL,
            params={
                "apiKey": api_key,
                "bookmakers": BOOKMAKER,
                "markets": "h2h,spreads,totals",
                "oddsFormat": "american",
            },
            timeout=30,
        )
    except requests.RequestException:
        raise RuntimeError("The Odds API request failed due to a network error.") from None
    if response.status_code != 200:
        raise RuntimeError(
            f"The Odds API request failed with HTTP {response.status_code}; "
            "check ODDS_API_KEY, plan access, and remaining credits."
        )
    try:
        events = response.json()
    except ValueError:
        raise ValueError("The Odds API returned invalid JSON.") from None
    if not isinstance(events, list) or any(not isinstance(event, dict) for event in events):
        raise ValueError("The Odds API returned an invalid events list.")
    logger.info(
        "The Odds API credits: remaining=%s, last request=%s.",
        response.headers.get("x-requests-remaining", "unknown"),
        response.headers.get("x-requests-last", "unknown"),
    )
    return events


def _extract_lines(event: dict, game: dict) -> dict | None:
    bookmakers = event.get("bookmakers")
    if not isinstance(bookmakers, list):
        raise ValueError("The Odds API event has invalid bookmakers.")
    selected = [book for book in bookmakers if isinstance(book, dict) and book.get("key") == BOOKMAKER]
    if not selected:
        return None
    if len(selected) != 1 or not isinstance(selected[0].get("markets"), list):
        raise ValueError("The Odds API event has invalid DraftKings markets.")
    markets = {}
    for market in selected[0]["markets"]:
        if not isinstance(market, dict) or not isinstance(market.get("outcomes"), list):
            raise ValueError("The Odds API event has an invalid market.")
        key = market.get("key")
        if key in markets:
            raise ValueError(f"The Odds API returned duplicate {key} markets.")
        outcomes = {}
        for outcome in market["outcomes"]:
            if not isinstance(outcome, dict) or not isinstance(outcome.get("name"), str):
                raise ValueError("The Odds API event has an invalid outcome.")
            if outcome["name"] in outcomes:
                raise ValueError("The Odds API event has duplicate outcomes.")
            outcomes[outcome["name"]] = outcome
        markets[key] = outcomes

    home = event["home_team"]
    away = event["away_team"]
    h2h = markets.get("h2h", {})
    spreads = markets.get("spreads", {})
    totals = markets.get("totals", {})
    over = totals.get("Over", {})
    under = totals.get("Under", {})
    total_line = _number(over.get("point"), "game total")
    under_line = _number(under.get("point"), "under total")
    if total_line is not None and under_line is not None and total_line != under_line:
        raise ValueError("DraftKings over and under totals do not match.")
    if total_line is None:
        total_line = under_line
    home_spread = _number(spreads.get(home, {}).get("point"), "home spread")
    away_spread = _number(spreads.get(away, {}).get("point"), "away spread")
    if home_spread is not None and away_spread is not None and home_spread != -away_spread:
        raise ValueError("DraftKings home and away spreads do not match.")
    return {
        "game_id": int(game["game_id"]),
        "season": int(game["season"]),
        "commence_time": event["commence_time"],
        "away_team": str(game["away_display_name"]),
        "home_team": str(game["home_display_name"]),
        "away_team_id": int(game["away_id"]),
        "home_team_id": int(game["home_id"]),
        "away_moneyline": _american_odds(h2h.get(away, {}).get("price"), "away moneyline"),
        "home_moneyline": _american_odds(h2h.get(home, {}).get("price"), "home moneyline"),
        "away_spread": away_spread,
        "away_spread_odds": _american_odds(spreads.get(away, {}).get("price"), "away spread odds"),
        "home_spread": home_spread,
        "home_spread_odds": _american_odds(spreads.get(home, {}).get("price"), "home spread odds"),
        "total_line": total_line,
        "over_odds": _american_odds(over.get("price"), "over odds"),
        "under_odds": _american_odds(under.get("price"), "under odds"),
    }


def refresh_odds(api_key: str, schedules, now: datetime | None, session: requests.Session) -> tuple[dict, dict]:
    if not api_key or not api_key.strip():
        raise ValueError(f"{API_KEY_ENV} must not be empty.")
    if now is not None and now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    team_ids_by_season, _ = _team_scope(_load_team_metadata())
    games = _scope_games(schedules, team_ids_by_season)
    aliases = _team_aliases(schedules)
    index = _pair_index(games)
    cache = _read_cache()
    history = {}
    for game_id, previous in cache["history"].items():
        if not isinstance(previous, dict):
            raise ValueError(f"Invalid cached odds for game {game_id}.")
        record = previous.copy()
        if cache.get("source") == "SportsGameOdds":
            for key in CAPTURED_FIELDS:
                if record.get(key) is not None:
                    record.setdefault(f"{key}_source", "SportsGameOdds")
                    if record.get("captured_at"):
                        record.setdefault(f"{key}_captured_at", record["captured_at"])
        history[game_id] = record
    futures = {}
    unmatched = 0
    events = _request_odds(session, api_key)
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    for event in events:
        home, away = event.get("home_team"), event.get("away_team")
        if not isinstance(home, str) or not isinstance(away, str):
            raise ValueError("The Odds API event has invalid team names.")
        start = _parse_datetime(event.get("commence_time"))
        if start <= now:
            continue
        match_input = {
            "eventID": event.get("id"),
            "status": {"startsAt": event["commence_time"]},
            "teams": {"home": {"names": {"long": home}}, "away": {"names": {"long": away}}},
        }
        game = _match_schedule_game(match_input, aliases, index)
        if game is None:
            unmatched += 1
            continue
        if int(game["season"]) != DAYTON_SCHEDULE_SEASON or game.get("status_type_completed"):
            continue
        if _game_start(game) <= now:
            continue
        lines = _extract_lines(event, game)
        if lines is None:
            continue
        game_id = str(game["game_id"])
        if game_id in futures:
            raise ValueError(f"The Odds API returned duplicate scheduled game {game_id}.")
        futures[game_id] = lines
        previous = history.get(game_id, {})
        record = {**previous, "season": int(game["season"]), "status": "captured"}
        values = {key: lines[key] for key in CAPTURED_FIELDS}
        if values["home_spread"] is None and values["away_spread"] is not None:
            values["home_spread"] = -values["away_spread"]
        for key, value in values.items():
            if value is not None:
                record[key] = value
                record[f"{key}_captured_at"] = now.isoformat()
                record[f"{key}_source"] = SOURCE
        record["captured_at"] = now.isoformat()
        history[game_id] = record
    if unmatched:
        logger.warning("Could not match %s upcoming odds events to the schedule.", unmatched)
    return (
        {"source": SOURCE, "bookmaker": "DraftKings", "generated_at": now.isoformat(), "history": history},
        {"source": SOURCE, "bookmaker": "DraftKings", "generated_at": now.isoformat(),
         "games": sorted(futures.values(), key=lambda game: (game["commence_time"], game["away_team"]))},
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    api_key = os.environ.get(API_KEY_ENV)
    if not api_key:
        raise RuntimeError(f"{API_KEY_ENV} is not set; existing odds were not changed.")
    schedules = _load_schedules()
    with requests.Session() as session:
        odds, futures = refresh_odds(api_key, schedules, None, session)
    _write_json(ODDS_PATH, odds)
    _write_json(FUTURES_PATH, futures)
    export_mbb_data(schedules=schedules, odds_payload=odds)
    logger.info("Captured odds for %s upcoming games; %s games in history.", len(futures["games"]), len(odds["history"]))


if __name__ == "__main__":
    main()
