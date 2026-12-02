"""Capture November 2026 NFL DraftKings odds from The Odds API."""

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import nflreadpy as nfl
import requests

from betting_history import archive_odds
from mbb_data import _write_json
from mbb_odds import _parse_datetime
from mbb_the_odds_api import _extract_lines, _extract_team_totals

ROOT = Path(__file__).resolve().parent
FUTURES_PATH = ROOT / "static" / "data" / "futures.json"
OUTPUT_PATH = ROOT / "static" / "nflTeamTotals.json"
STATE_PATH = ROOT / "static" / "data" / "nfl-odds-api-state.json"
EVENTS_URL = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl/events"
ODDS_URL = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl/odds"
DAILY_TEAM_TOTAL_LIMIT = 16
START = datetime(2026, 11, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 1, tzinfo=timezone.utc)
logger = logging.getLogger(__name__)


def november_only(now: datetime) -> bool:
    if now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    return START <= now.astimezone(timezone.utc) < END


def _team_code(code):
    return {"LAR": "LA", "JAC": "JAX"}.get(code, code)


def _request(session, url, params):
    try:
        response = session.get(url, params=params, timeout=30)
    except requests.RequestException:
        raise RuntimeError("The Odds API NFL request failed due to a network error.") from None
    if response.status_code != 200:
        raise RuntimeError(f"The Odds API NFL request failed with HTTP {response.status_code}.")
    try:
        result = response.json()
    except ValueError:
        raise ValueError("The Odds API NFL request returned invalid JSON.") from None
    logger.info("The Odds API credits: remaining=%s, last request=%s.",
                response.headers.get("x-requests-remaining", "unknown"),
                response.headers.get("x-requests-last", "unknown"))
    return result


def _state(now):
    if STATE_PATH.exists():
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if (not isinstance(state, dict) or not isinstance(state.get("date"), str)
                or not isinstance(state.get("featured_attempted"), bool)
                or not isinstance(state.get("events"), list)
                or not isinstance(state.get("attempted"), list)
                or any(not isinstance(item, str) or not item.isalnum() for item in state["attempted"])
                or len(state["attempted"]) > DAILY_TEAM_TOTAL_LIMIT
                or len(set(state["attempted"])) != len(state["attempted"])
                or not isinstance(state.get("pending"), list)
                or any(item not in state["attempted"] for item in state["pending"])
                or not isinstance(state.get("totals"), dict)):
            raise ValueError("Invalid NFL Odds API request state.")
        if state["date"] > now.date().isoformat():
            raise ValueError("NFL Odds API request state is dated in the future.")
    else:
        state = {"date": now.date().isoformat(), "featured_attempted": False,
                 "events": [], "attempted": [], "pending": [], "totals": {}}
    if state["date"] != now.date().isoformat():
        state.update(date=now.date().isoformat(), featured_attempted=False, events=[], attempted=[], pending=[])
    return state


def refresh(api_key, session, now, games, team_names):
    if not api_key or not api_key.strip():
        raise ValueError("ODDS_API_KEY is not set.")
    if not november_only(now):
        raise ValueError("The NFL Odds API collector is only enabled during November 2026 UTC.")
    now = now.astimezone(timezone.utc)
    state = _state(now)
    if state["pending"]:
        raise RuntimeError("An NFL team-total request failed or was interrupted today; previous odds were retained.")
    if not state["featured_attempted"]:
        state["featured_attempted"] = True
        _write_json(STATE_PATH, state)
        metadata = _request(session, EVENTS_URL, {"apiKey": api_key})
        featured = _request(session, ODDS_URL, {
            "apiKey": api_key, "bookmakers": "draftkings",
            "markets": "h2h,spreads,totals", "oddsFormat": "american",
        })
        if not isinstance(featured, list) or any(not isinstance(event, dict) for event in featured):
            raise ValueError("The Odds API returned an invalid NFL events list.")
        archive_odds("NFL", "odds-api", "featured", featured)
        if not isinstance(metadata, list) or any(not isinstance(event, dict) for event in metadata):
            raise ValueError("The Odds API returned an invalid NFL events list.")
        event_index = {}
        for item in metadata:
            event_id = item.get("id")
            if not isinstance(event_id, str) or not event_id.isalnum() or event_id in event_index:
                raise ValueError("The Odds API returned duplicate or invalid NFL event IDs.")
            event_index[event_id] = {**item, "bookmakers": []}
        seen = set()
        for item in featured:
            event_id = item.get("id")
            if not isinstance(event_id, str) or event_id not in event_index or event_id in seen:
                raise ValueError("The Odds API returned an unknown or duplicate featured NFL event.")
            original = event_index[event_id]
            if any(item.get(field) != original.get(field) for field in ("home_team", "away_team", "commence_time")):
                raise ValueError("The Odds API returned mismatched NFL event details.")
            event_index[event_id] = item
            seen.add(event_id)
        events = list(event_index.values())
        state["events"] = events
        _write_json(STATE_PATH, state)
    elif not state["events"]:
        raise RuntimeError("Today's NFL featured odds request already ran or failed; no events are cached.")

    pairs = {(_team_code(game["away_team"]), _team_code(game["home_team"])) for game in games}
    if len(pairs) != len(games):
        raise ValueError("NFL futures contain duplicate matchups.")
    candidates = []
    seen_events, seen_pairs = set(), set()
    for event in state["events"]:
        event_id, home, away = event.get("id"), event.get("home_team"), event.get("away_team")
        if (not isinstance(event_id, str) or not event_id.isalnum()
                or not isinstance(home, str) or not isinstance(away, str)):
            raise ValueError("The Odds API returned an invalid NFL event.")
        start = _parse_datetime(event.get("commence_time"))
        if not now < start <= now + timedelta(days=14):
            continue
        if home not in team_names or away not in team_names:
            raise ValueError("The Odds API returned an unrecognized NFL team.")
        pair = (_team_code(team_names[away]), _team_code(team_names[home]))
        if pair not in pairs:
            continue
        if event_id in seen_events or pair in seen_pairs:
            raise ValueError("The Odds API returned duplicate NFL matchups.")
        seen_events.add(event_id)
        seen_pairs.add(pair)
        candidates.append((event, pair))
    candidates.sort(key=lambda item: (item[0]["id"] in state["totals"],
                                      _parse_datetime(item[0]["commence_time"]), item[0]["id"]))
    if not candidates:
        raise RuntimeError("No upcoming NFL futures matched The Odds API events; previous odds were retained.")

    rows = []
    for event, (away_code, home_code) in candidates:
        event_id = event["id"]
        if event_id not in state["attempted"] and len(state["attempted"]) < DAILY_TEAM_TOTAL_LIMIT:
            state["attempted"].append(event_id)
            state["pending"].append(event_id)
            _write_json(STATE_PATH, state)
            payload = _request(session, f"{EVENTS_URL}/{event_id}/odds", {
                "apiKey": api_key, "bookmakers": "draftkings",
                "markets": "team_totals", "oddsFormat": "american",
            })
            if not isinstance(payload, dict):
                raise ValueError("The Odds API returned an invalid NFL team-total event.")
            archive_odds("NFL", "odds-api", "team_totals", payload, event_id=event_id)
            if payload.get("id") != event_id:
                raise ValueError("The Odds API returned an invalid NFL team-total event.")
            state["totals"][event_id] = _extract_team_totals(payload, event["home_team"], event["away_team"])
            state["pending"].remove(event_id)
            _write_json(STATE_PATH, state)
        totals = state["totals"].get(event_id, {})
        if not isinstance(totals, dict):
            raise ValueError("Invalid cached NFL team totals.")
        game = {"game_id": 0, "season": 2026, "away_display_name": away_code,
                "home_display_name": home_code, "away_id": 0, "home_id": 0}
        lines = _extract_lines(event, game, allow_missing_bookmaker=True)
        rows.append({
            "eventId": event_id, "startsAt": event["commence_time"],
            "awayTeam": away_code, "homeTeam": home_code,
            "awayTotal": totals.get("away_team_total"), "homeTotal": totals.get("home_team_total"),
            "awayMoneyline": lines["away_moneyline"], "homeMoneyline": lines["home_moneyline"],
            "awaySpread": lines["away_spread"], "homeSpread": lines["home_spread"],
            "gameTotal": lines["total_line"],
        })
    logger.info("NFL team-total requests today: %s/%s.", len(state["attempted"]), DAILY_TEAM_TOTAL_LIMIT)
    return {"source": "The Odds API", "bookmaker": "DraftKings", "generatedAt": now.isoformat(),
            "eventCount": len(rows), "teamTotals": rows}


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    now = datetime.now(timezone.utc)
    if not november_only(now):
        raise RuntimeError("The NFL Odds API collector is only enabled during November 2026 UTC.")
    futures = json.loads(FUTURES_PATH.read_text(encoding="utf-8"))
    if not isinstance(futures, dict) or not isinstance(futures.get("games"), list):
        raise ValueError("Invalid NFL futures data.")
    teams = nfl.load_teams().select("team_name", "team_abbr").to_dicts()
    names = {}
    for row in teams:
        name, code = row["team_name"], _team_code(row["team_abbr"])
        if name in names and names[name] != code:
            raise ValueError("NFL team names are not unique.")
        names[name] = code
    with requests.Session() as session:
        payload = refresh(os.environ.get("ODDS_API_KEY"), session, now, futures["games"], names)
    _write_json(OUTPUT_PATH, payload)


if __name__ == "__main__":
    main()
