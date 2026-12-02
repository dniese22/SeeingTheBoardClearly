"""Capture DraftKings CFB team totals with a bounded Odds API budget."""

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import requests

from betting_budget import BudgetExceeded, check_odds_budget
from betting_history import archive_odds
from mbb_data import _write_json
from mbb_odds import _normalize_team_name, _number, _parse_datetime
from mbb_the_odds_api import _extract_team_totals

ROOT_DIR = Path(__file__).resolve().parent
FUTURES_PATH = ROOT_DIR / "static" / "data" / "cfb" / "futures.json"
STATE_PATH = FUTURES_PATH.parent / "team-total-state.json"
OUTPUT_PATH = FUTURES_PATH.parent / "team-totals.json"
EVENTS_URL = "https://api.the-odds-api.com/v4/sports/americanfootball_ncaaf/events"
DAILY_LIMIT = 3
logger = logging.getLogger(__name__)


def _request_json(session: requests.Session, url: str, params: dict) -> object:
    try:
        response = session.get(url, params=params, timeout=30)
    except requests.RequestException:
        raise RuntimeError("The Odds API CFB request failed due to a network error.") from None
    if response.status_code != 200:
        raise RuntimeError(f"The Odds API CFB request failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        raise ValueError("The Odds API CFB request returned invalid JSON.") from None
    logger.info(
        "The Odds API credits: remaining=%s, last request=%s.",
        response.headers.get("x-requests-remaining", "unknown"),
        response.headers.get("x-requests-last", "unknown"),
    )
    return payload


def _team_matches(schedule_name: str, provider_name: str) -> bool:
    schedule = _normalize_team_name(schedule_name)
    provider = _normalize_team_name(provider_name)
    return bool(schedule) and (provider == schedule or provider.startswith(schedule + " "))


def _match_events(games: list[dict], events: list[dict], now: datetime) -> list[tuple[dict, dict]]:
    matched = []
    matched_games = set()
    for event in events:
        if (
            not isinstance(event, dict)
            or not isinstance(event.get("id"), str)
            or not event["id"].isalnum()
            or not isinstance(event.get("home_team"), str)
            or not isinstance(event.get("away_team"), str)
        ):
            raise ValueError("The Odds API returned an invalid CFB event.")
        start = _parse_datetime(event.get("commence_time"))
        if start <= now:
            continue
        candidates = []
        for game in games:
            if not game.get("event_id") or not game.get("gameday"):
                continue
            try:
                date = datetime.strptime(game["gameday"], "%Y-%m-%d").date()
            except (TypeError, ValueError):
                raise ValueError("CFB futures contain an invalid game date.") from None
            if (
                abs((start.date() - date).days) <= 1
                and _team_matches(game["away_team"], event["away_team"])
                and _team_matches(game["home_team"], event["home_team"])
            ):
                candidates.append(game)
        if len(candidates) > 1:
            logger.warning("Skipping ambiguous CFB odds event %s.", event["id"])
            continue
        if candidates:
            game = candidates[0]
            game_id = str(game["event_id"])
            if game_id in matched_games:
                raise ValueError(f"Multiple Odds API events match CFB event {game_id}.")
            matched_games.add(game_id)
            matched.append((event, game))
    matched.sort(key=lambda pair: (_parse_datetime(pair[0]["commence_time"]), pair[0]["id"]))
    logger.info("Matched %s of %s CFB futures games to Odds API events.", len(matched), len(games))
    return matched


def refresh_team_totals(
    games: list[dict], api_key: str, session: requests.Session, now: datetime
) -> dict:
    if not api_key or not api_key.strip():
        raise ValueError("ODDS_API_KEY must not be empty.")
    if now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    now = now.astimezone(timezone.utc)
    if STATE_PATH.exists():
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if (
            not isinstance(state, dict)
            or not isinstance(state.get("date"), str)
            or not isinstance(state.get("attempted"), list)
            or any(not isinstance(item, str) for item in state["attempted"])
            or not isinstance(state.get("games"), dict)
        ):
            raise ValueError("Invalid CFB team-total request state.")
    else:
        state = {"date": now.date().isoformat(), "attempted": [], "games": {}}
    if state["date"] != now.date().isoformat():
        state["date"] = now.date().isoformat()
        state["attempted"] = []

    events = _request_json(session, EVENTS_URL, {"apiKey": api_key})
    if not isinstance(events, list):
        raise ValueError("The Odds API returned an invalid CFB events list.")
    candidates = _match_events(games, events, now)
    active = {event["id"] for event, _ in candidates}
    state["games"] = {key: value for key, value in state["games"].items() if key in active}
    candidates.sort(key=lambda pair: (
        pair[0]["id"] in state["games"],
        _parse_datetime(pair[0]["commence_time"]),
        pair[0]["id"],
    ))
    results = []
    budget_exhausted = False
    for event, game in candidates:
        event_id = event["id"]
        if (not budget_exhausted and event_id not in state["attempted"]
                and len(state["attempted"]) < DAILY_LIMIT):
            try:
                check_odds_budget(session, api_key, now, 1)
            except BudgetExceeded as error:
                logger.warning("%s Retaining saved CFB team totals.", error)
                budget_exhausted = True
        if (not budget_exhausted and event_id not in state["attempted"]
                and len(state["attempted"]) < DAILY_LIMIT):
            state["attempted"].append(event_id)
            _write_json(STATE_PATH, state)
            payload = _request_json(
                session,
                f"{EVENTS_URL}/{event_id}/odds",
                {"apiKey": api_key, "bookmakers": "draftkings", "markets": "team_totals", "oddsFormat": "american"},
            )
            if not isinstance(payload, dict):
                raise ValueError("The Odds API returned an invalid CFB team-total event.")
            archive_odds("CFB", "odds-api", "team_totals", payload, event_id=event_id)
            if payload.get("id") != event_id:
                raise ValueError("The Odds API returned an invalid CFB team-total event.")
            state["games"][event_id] = _extract_team_totals(
                payload, event["home_team"], event["away_team"]
            )
            _write_json(STATE_PATH, state)
        saved = state["games"].get(event_id, {})
        if not isinstance(saved, dict):
            raise ValueError("Invalid cached CFB team totals.")
        results.append({
            "event_id": str(game["event_id"]),
            "away_team": game["away_team"],
            "home_team": game["home_team"],
            "away_team_total": _number(saved.get("away_team_total"), "away team total"),
            "home_team_total": _number(saved.get("home_team_total"), "home team total"),
        })
    logger.info("CFB team-total requests today: %s/%s.", len(state["attempted"]), DAILY_LIMIT)
    results.sort(key=lambda result: result["event_id"])
    return {"source": "The Odds API", "bookmaker": "DraftKings", "generated_at": now.isoformat(), "games": results}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    api_key = os.environ.get("ODDS_API_KEY")
    if not api_key:
        raise RuntimeError("ODDS_API_KEY is not set; existing CFB team totals were not changed.")
    futures = json.loads(FUTURES_PATH.read_text(encoding="utf-8"))
    if not isinstance(futures, dict) or not isinstance(futures.get("games"), list):
        raise ValueError("Invalid CFB futures data.")
    with requests.Session() as session:
        result = refresh_team_totals(futures["games"], api_key, session, datetime.now(timezone.utc))
    _write_json(OUTPUT_PATH, result)


if __name__ == "__main__":
    main()
