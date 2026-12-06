"""Capture DraftKings men's basketball odds from The Odds API."""

import json
import logging
import os
from datetime import datetime, timezone

import requests

from betting_budget import BudgetExceeded, check_odds_budget
from betting_history import archive_odds
from cbb_odds_scope import DAYTON_TEAM_ID, dayton_only, involves_dayton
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
EVENTS_URL = "https://api.the-odds-api.com/v4/sports/basketball_ncaab/events"
TEAM_TOTAL_STATE_PATH = ODDS_PATH.parent / "team-total-state.json"
TEAM_TOTAL_DAILY_LIMIT = 6
SOURCE = "The Odds API"
BOOKMAKER = "draftkings"
CAPTURED_FIELDS = (
    "home_spread", "total_line", "home_moneyline", "away_moneyline",
    "home_spread_odds", "away_spread", "away_spread_odds", "over_odds", "under_odds",
)
logger = logging.getLogger(__name__)


class DailyFeaturedLimit(RuntimeError):
    """Today's featured odds request was already attempted."""


def _read_request_state(now: datetime) -> dict:
    if TEAM_TOTAL_STATE_PATH.exists():
        state = json.loads(TEAM_TOTAL_STATE_PATH.read_text(encoding="utf-8"))
        if (not isinstance(state, dict) or not isinstance(state.get("date"), str)
                or not isinstance(state.get("attempted"), list)
                or any(not isinstance(item, str) for item in state["attempted"])
                or not isinstance(state.get("games"), dict)
                or not isinstance(state.get("featured_attempted", False), bool)):
            raise ValueError("Invalid MBB team-total request state.")
        if state["date"] > now.date().isoformat():
            raise ValueError("MBB request state is dated in the future.")
    else:
        state = {"date": now.date().isoformat(), "attempted": [], "games": {}}
    if state["date"] != now.date().isoformat():
        state.update(date=now.date().isoformat(), attempted=[], featured_attempted=False)
    return state


def _read_cache() -> dict:
    if not ODDS_PATH.exists():
        return {"history": {}}
    payload = json.loads(ODDS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("history"), dict):
        raise ValueError(f"{ODDS_PATH} has an invalid historical odds cache.")
    if payload.get("source") not in ("SportsGameOdds", SOURCE):
        raise ValueError(f"{ODDS_PATH} has an unsupported odds provider.")
    return payload


def _request_odds(session: requests.Session, api_key: str, event_ids: list[str] | None = None,
                  now: datetime | None = None) -> list[dict]:
    if event_ids is not None and not event_ids:
        return []
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    state = _read_request_state(now)
    if state.get("featured_attempted", False):
        raise DailyFeaturedLimit("Today's CBB featured odds request was already attempted; saved odds were retained.")
    check_odds_budget(session, api_key, now, 3)
    state["featured_attempted"] = True
    _write_json(TEAM_TOTAL_STATE_PATH, state)
    params = {
        "apiKey": api_key,
        "bookmakers": BOOKMAKER,
        "markets": "h2h,spreads,totals",
        "oddsFormat": "american",
    }
    if event_ids is not None:
        params["eventIds"] = ",".join(event_ids)
    try:
        response = session.get(
            API_URL,
            params=params,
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
    archive_odds("CBB", "odds-api", "featured", events)
    if event_ids is not None and any(event.get("id") not in event_ids for event in events):
        raise ValueError("The Odds API returned an event outside the requested Dayton games.")
    logger.info(
        "The Odds API credits: remaining=%s, last request=%s.",
        response.headers.get("x-requests-remaining", "unknown"),
        response.headers.get("x-requests-last", "unknown"),
    )
    return events


def _dayton_event_ids(session, api_key, aliases, index, now):
    try:
        response = session.get(EVENTS_URL, params={"apiKey": api_key}, timeout=30)
    except requests.RequestException:
        raise RuntimeError("The Odds API event list request failed due to a network error.") from None
    if response.status_code != 200:
        raise RuntimeError(f"The Odds API event list request failed with HTTP {response.status_code}.")
    try:
        events = response.json()
    except ValueError:
        raise ValueError("The Odds API event list returned invalid JSON.") from None
    if not isinstance(events, list) or any(not isinstance(event, dict) for event in events):
        raise ValueError("The Odds API returned an invalid event list.")
    selected = {}
    selected_games = set()
    for event in events:
        event_id, home, away = event.get("id"), event.get("home_team"), event.get("away_team")
        if (not isinstance(event_id, str) or not event_id.isalnum()
                or not isinstance(home, str) or not isinstance(away, str)):
            raise ValueError("The Odds API event list contains an invalid event.")
        start = _parse_datetime(event.get("commence_time"))
        if start <= now:
            continue
        if not any(name.strip().casefold() in ("dayton", "dayton flyers") for name in (home, away)):
            continue
        match_input = {
            "eventID": event_id, "status": {"startsAt": event["commence_time"]},
            "teams": {"home": {"names": {"long": home}}, "away": {"names": {"long": away}}},
        }
        game = _match_schedule_game(match_input, aliases, index)
        if (game and involves_dayton(game) and int(game["season"]) == DAYTON_SCHEDULE_SEASON
                and not game.get("status_type_completed") and _game_start(game) > now):
            if event_id in selected or str(game["game_id"]) in selected_games:
                raise ValueError("The Odds API event list contains duplicate Dayton events.")
            selected[event_id] = (event, str(game["game_id"]))
            selected_games.add(str(game["game_id"]))
    logger.info("Found %s upcoming Dayton events for odds collection.", len(selected))
    return selected


def _extract_lines(event: dict, game: dict, allow_missing_bookmaker: bool = False) -> dict | None:
    bookmakers = event.get("bookmakers")
    if not isinstance(bookmakers, list):
        raise ValueError("The Odds API event has invalid bookmakers.")
    selected = [book for book in bookmakers if isinstance(book, dict) and book.get("key") == BOOKMAKER]
    if not selected and not allow_missing_bookmaker:
        return None
    if len(selected) > 1 or (selected and not isinstance(selected[0].get("markets"), list)):
        raise ValueError("The Odds API event has invalid DraftKings markets.")
    markets = {}
    for market in selected[0]["markets"] if selected else []:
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


def _extract_team_totals(event: dict, home: str, away: str) -> dict:
    if event.get("home_team") != home or event.get("away_team") != away:
        raise ValueError("The Odds API team-total event has mismatched teams.")
    books = event.get("bookmakers")
    if not isinstance(books, list):
        raise ValueError("The Odds API team-total event has invalid bookmakers.")
    selected = [book for book in books if isinstance(book, dict) and book.get("key") == BOOKMAKER]
    if len(selected) > 1:
        raise ValueError("The Odds API returned duplicate DraftKings bookmakers.")
    result = {"home_team_total": None, "away_team_total": None}
    if not selected:
        return result
    markets = selected[0].get("markets")
    if not isinstance(markets, list):
        raise ValueError("The Odds API event has invalid DraftKings markets.")
    totals = [market for market in markets if isinstance(market, dict) and market.get("key") == "team_totals"]
    if len(totals) > 1:
        raise ValueError("The Odds API returned duplicate team-total markets.")
    if not totals:
        return result
    outcomes = totals[0].get("outcomes")
    if not isinstance(outcomes, list):
        raise ValueError("The Odds API returned invalid team-total outcomes.")
    values = {}
    for outcome in outcomes:
        if not isinstance(outcome, dict) or outcome.get("description") not in (home, away) or outcome.get("name") not in ("Over", "Under"):
            raise ValueError("The Odds API returned an invalid team-total outcome.")
        key = (outcome["description"], outcome["name"])
        if key in values:
            raise ValueError("The Odds API returned duplicate team-total outcomes.")
        values[key] = _number(outcome.get("point"), "team total")
    for team, field in ((home, "home_team_total"), (away, "away_team_total")):
        over = values.get((team, "Over"))
        under = values.get((team, "Under"))
        if over is not None and under is not None and over != under:
            raise ValueError("DraftKings over and under team totals do not match.")
        result[field] = over if over is not None else under
    return result


def _update_team_totals(api_key: str, session: requests.Session, now: datetime, candidates: list[tuple[dict, dict]]) -> None:
    state = _read_request_state(now)

    active_ids = {event["id"] for event, _ in candidates}
    if not dayton_only(now):
        state["games"] = {key: value for key, value in state["games"].items() if key in active_ids}
    budget_exhausted = False
    for event, lines in candidates:
        event_id = event["id"]
        if (not budget_exhausted and event_id not in state["attempted"]
                and len(state["attempted"]) < TEAM_TOTAL_DAILY_LIMIT):
            try:
                check_odds_budget(session, api_key, now, 1)
            except BudgetExceeded as error:
                logger.warning("%s Retaining saved MBB team totals.", error)
                budget_exhausted = True
        if (not budget_exhausted and event_id not in state["attempted"]
                and len(state["attempted"]) < TEAM_TOTAL_DAILY_LIMIT):
            state["attempted"].append(event_id)
            _write_json(TEAM_TOTAL_STATE_PATH, state)
            try:
                response = session.get(
                    f"{EVENTS_URL}/{event_id}/odds",
                    params={"apiKey": api_key, "bookmakers": BOOKMAKER, "markets": "team_totals", "oddsFormat": "american"},
                    timeout=30,
                )
            except requests.RequestException:
                raise RuntimeError("The Odds API team-total request failed due to a network error.") from None
            if response.status_code != 200:
                raise RuntimeError(f"The Odds API team-total request failed with HTTP {response.status_code}.")
            try:
                payload = response.json()
            except ValueError:
                raise ValueError("The Odds API team-total request returned invalid JSON.") from None
            if not isinstance(payload, dict):
                raise ValueError("The Odds API returned an invalid team-total event.")
            archive_odds("CBB", "odds-api", "team_totals", payload, event_id=event_id)
            if payload.get("id") != event_id:
                raise ValueError("The Odds API returned an invalid team-total event.")
            state["games"][event_id] = _extract_team_totals(payload, event["home_team"], event["away_team"])
            _write_json(TEAM_TOTAL_STATE_PATH, state)
            logger.info("Team-total request credits: remaining=%s, last request=%s.",
                        response.headers.get("x-requests-remaining", "unknown"),
                        response.headers.get("x-requests-last", "unknown"))
        saved = state["games"].get(event_id, {})
        if not isinstance(saved, dict):
            raise ValueError("Invalid cached MBB team totals.")
        lines["home_team_total"] = _number(saved.get("home_team_total"), "home team total")
        lines["away_team_total"] = _number(saved.get("away_team_total"), "away team total")
    logger.info("MBB team-total requests today: %s/%s.", len(state["attempted"]), TEAM_TOTAL_DAILY_LIMIT)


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
    candidates = []
    unmatched = 0
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    restricted = dayton_only(now)
    selected = _dayton_event_ids(session, api_key, aliases, index, now)
    events = _request_odds(session, api_key, list(selected) if restricted else None, now)
    seen = set()
    for event in events:
        event_id = event.get("id")
        if isinstance(event_id, str) and event_id in selected:
            original, _ = selected[event_id]
            if event_id in seen:
                raise ValueError("The Odds API returned duplicate Dayton event IDs.")
            if any(event.get(key) != original[key] for key in ("home_team", "away_team")):
                raise ValueError("The Odds API returned mismatched Dayton event teams.")
            seen.add(event_id)
    events.extend({**original, "bookmakers": []} for event_id, (original, _) in selected.items()
                  if event_id not in seen)
    for event in events:
        home, away = event.get("home_team"), event.get("away_team")
        event_id = event.get("id")
        is_selected_dayton = isinstance(event_id, str) and event_id in selected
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
        if is_selected_dayton and (game is None or str(game["game_id"]) != selected[event_id][1]):
            raise ValueError("The Odds API returned a Dayton event that does not match the selected schedule game.")
        if game is None:
            unmatched += 1
            continue
        if int(game["season"]) != DAYTON_SCHEDULE_SEASON or game.get("status_type_completed"):
            continue
        if restricted and not involves_dayton(game):
            raise ValueError("The Odds API returned a non-Dayton game for a Dayton-only request.")
        if _game_start(game) <= now:
            continue
        lines = _extract_lines(event, game, allow_missing_bookmaker=is_selected_dayton)
        if lines is None:
            continue
        game_id = str(game["game_id"])
        if game_id in futures:
            raise ValueError(f"The Odds API returned duplicate scheduled game {game_id}.")
        if not isinstance(event.get("id"), str) or not event["id"].isalnum():
            raise ValueError("The Odds API event has an invalid ID.")
        futures[game_id] = lines
        candidates.append((event, lines))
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
        if any(value is not None for value in values.values()):
            record["captured_at"] = now.isoformat()
            history[game_id] = record
    if unmatched:
        logger.warning("Could not match %s upcoming odds events to the schedule.", unmatched)
    candidates.sort(key=lambda item: (
        DAYTON_TEAM_ID not in (item[1]["home_team_id"], item[1]["away_team_id"]),
        _parse_datetime(item[0]["commence_time"]),
        item[1]["away_team"],
    ))
    _update_team_totals(api_key, session, now, candidates)
    selected_game_ids = {game_id for _, game_id in selected.values()}
    futures = {game_id: lines for game_id, lines in futures.items()
               if game_id not in selected_game_ids
               or any(lines.get(key) is not None for key in (*CAPTURED_FIELDS, "home_team_total", "away_team_total"))}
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
    try:
        with requests.Session() as session:
            odds, futures = refresh_odds(api_key, schedules, None, session)
    except DailyFeaturedLimit as error:
        logger.info("%s", error)
        return
    _write_json(ODDS_PATH, odds)
    _write_json(FUTURES_PATH, futures)
    export_mbb_data(schedules=schedules, odds_payload=odds)
    logger.info("Captured odds for %s upcoming games; %s games in history.", len(futures["games"]), len(odds["history"]))


if __name__ == "__main__":
    main()
