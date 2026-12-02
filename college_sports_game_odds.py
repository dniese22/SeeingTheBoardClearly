"""Publish bounded SportsGameOdds college futures alongside existing feeds."""

import json
import logging
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from betting_budget import sports_game_odds_allowance
from betting_history import archive_odds
from cbb_odds_scope import dayton_only
from cfb_team_totals import _team_matches
from college_odds_probe import CONFERENCES, MBB_DATA, TEAM_URL
from mbb_data import _write_json
from mbb_odds import UPCOMING_ODDS, _american_odds, _normalize_team_name, _number, _parse_datetime
from sports_game_odds import API_URL, TEAM_TOTAL_ODDS, _team_totals

ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "static" / "data" / "college-sgo-state.json"
OUTPUT = {
    "CFB": ROOT / "static" / "data" / "cfb" / "sports-game-odds.json",
    "CBB": ROOT / "static" / "data" / "mbb" / "sports-game-odds.json",
}
DAILY_LIMIT = {"CFB": 10, "CBB": 20}
MONTHLY_LIMIT = 500
CBB_DISCOVERY_MONTHLY_LIMIT = 100
CBB_DISCOVERY_PAGE_LIMIT = 25
logger = logging.getLogger(__name__)


class PacedSession(requests.Session):
    def __init__(self):
        super().__init__()
        self._last_request = None

    def get(self, *args, **kwargs):
        if self._last_request is not None:
            delay = 6.1 - (time.monotonic() - self._last_request)
            if delay > 0:
                time.sleep(delay)
        try:
            return super().get(*args, **kwargs)
        finally:
            self._last_request = time.monotonic()


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _publish_state(state):
    if os.environ.get("COLLEGE_SGO_PERSIST_BUDGET") != "1":
        raise RuntimeError("Budget persistence must be enabled before making requests.")
    branch = subprocess.run(
        ["git", "branch", "--show-current"], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout.strip()
    if branch != "main":
        raise RuntimeError("College odds budget can only be updated on main.")
    _write_json(STATE_PATH, state)
    subprocess.run(["git", "add", str(STATE_PATH)], cwd=ROOT, check=True)
    result = subprocess.run(
        ["git", "diff", "--cached", "--quiet", "--", str(STATE_PATH)], cwd=ROOT
    )
    if result.returncode not in (0, 1):
        raise RuntimeError("Unable to inspect the college odds budget state.")
    if result.returncode == 1:
        subprocess.run(
            ["git", "commit", "-m", "Reserve college odds budget [automated]", "--", str(STATE_PATH)],
            cwd=ROOT, check=True,
        )
        subprocess.run(["git", "push"], cwd=ROOT, check=True)


def _state(now):
    if STATE_PATH.exists():
        state = _read_json(STATE_PATH)
        if not isinstance(state, dict) or state.get("version") != 1:
            raise ValueError("Invalid college SportsGameOdds budget state.")
    else:
        state = {"version": 1, "sports": {}, "teams": {}, "cursor": None, "teams_complete": False}
    if (not isinstance(state.get("sports"), dict) or not isinstance(state.get("teams"), dict)
            or any(not isinstance(key, str) or not isinstance(value, str) or not value
                   or "," in value or any(char.isspace() for char in value)
                   for key, value in state["teams"].items())):
        raise ValueError("Invalid college SportsGameOdds budget state.")
    if not isinstance(state.get("teams_complete"), bool) or (
        state.get("cursor") is not None and not isinstance(state["cursor"], str)
    ):
        raise ValueError("Invalid college SportsGameOdds team discovery state.")
    for sport in DAILY_LIMIT:
        entry = state["sports"].setdefault(sport, {
            "month": now.strftime("%Y-%m"), "used": 0, "day": now.date().isoformat(), "events": 0
        })
        if sport == "CBB" and isinstance(entry, dict):
            entry.setdefault("discovery_used", 0)
        if (not isinstance(entry, dict) or not isinstance(entry.get("month"), str)
                or not isinstance(entry.get("day"), str)
                or type(entry.get("used")) is not int or type(entry.get("events")) is not int
                or not 0 <= entry["used"] <= MONTHLY_LIMIT
                or not 0 <= entry["events"] <= DAILY_LIMIT[sport]
                or (sport == "CBB" and (
                    type(entry["discovery_used"]) is not int
                    or not 0 <= entry["discovery_used"] <= CBB_DISCOVERY_MONTHLY_LIMIT
                    or entry["discovery_used"] > entry["used"]
                ))):
            raise ValueError("Invalid college SportsGameOdds usage counters.")
        if entry["month"] > now.strftime("%Y-%m") or entry["day"] > now.date().isoformat():
            raise ValueError("College SportsGameOdds state is dated in the future.")
        if entry["month"] != now.strftime("%Y-%m"):
            entry["month"], entry["used"] = now.strftime("%Y-%m"), 0
            if sport == "CBB":
                entry["discovery_used"] = 0
        if entry["day"] != now.date().isoformat():
            entry["day"], entry["events"] = now.date().isoformat(), 0
    return state


def _request(session, key, state, sport, url, params, *, events=False, discovery=False, persist=_publish_state):
    limit = params["limit"]
    entry = state["sports"][sport]
    if type(limit) is not int or limit < 1 or limit > MONTHLY_LIMIT - entry["used"]:
        raise ValueError("Request exceeds the college monthly object budget.")
    if events and limit > DAILY_LIMIT[sport] - entry["events"]:
        raise ValueError("Request exceeds the college daily event budget.")
    if discovery and (sport != "CBB" or events or
                      limit > CBB_DISCOVERY_MONTHLY_LIMIT - entry["discovery_used"]):
        raise ValueError("Request exceeds the CBB team discovery budget.")
    now = datetime.fromisoformat(entry["day"]).replace(tzinfo=timezone.utc)
    limit = min(limit, sports_game_odds_allowance(session, key, now))
    params = {**params, "limit": limit}
    # Reserve the maximum before sending the request, so failed or interrupted runs
    # cannot retry against an unrecorded allowance.
    entry["used"] += limit
    if events:
        entry["events"] += limit
    if discovery:
        entry["discovery_used"] += limit
    persist(state)
    try:
        response = session.get(url, headers={"x-api-key": key}, params=params, timeout=30)
    except requests.RequestException:
        raise RuntimeError("SportsGameOdds college request failed due to a network error.") from None
    if response.status_code != 200:
        raise RuntimeError(f"SportsGameOdds college request failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        raise ValueError("SportsGameOdds returned invalid JSON.") from None
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError("SportsGameOdds returned an unsuccessful response.")
    data = payload.get("data")
    cursor = payload.get("nextCursor")
    if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
        raise ValueError("SportsGameOdds returned invalid or excessive objects.")
    if events:
        archive_odds(sport, "sportsgameodds", "events", data)
    if len(data) > limit or (cursor is not None and not isinstance(cursor, str)):
        raise ValueError("SportsGameOdds returned invalid or excessive objects.")
    entry["used"] -= limit - max(1, len(data))
    if events:
        entry["events"] -= limit - len(data)
    if discovery:
        entry["discovery_used"] -= limit - max(1, len(data))
    persist(state)
    if payload.get("notice"):
        logger.warning("SportsGameOdds reports account coverage restrictions.")
    return data, cursor


def _eligible():
    seasons = _read_json(MBB_DATA / "seasons.json")
    if not isinstance(seasons, list) or not seasons:
        raise ValueError("Invalid CBB seasons.")
    folder = MBB_DATA / str(seasons[-1])
    manifest = _read_json(folder / "full.json")
    parts = manifest.get("parts")
    if (not isinstance(parts, list) or not parts
            or any(not isinstance(p, str) or Path(p).name != p for p in parts)):
        raise ValueError("Invalid CBB metrics manifest.")
    rows = []
    for part in parts:
        chunk = _read_json(folder / part)
        if not isinstance(chunk, list):
            raise ValueError("Invalid CBB metrics part.")
        rows.extend(chunk)
    if len(rows) != manifest.get("rowCount"):
        raise ValueError("CBB metrics row count does not match manifest.")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid CBB team metadata.")
        if row.get("conference") in CONFERENCES:
            name, team_id = row.get("team_name"), row.get("team_id")
            if not isinstance(name, str) or team_id is None:
                raise ValueError("Missing CBB team metadata.")
            key = _normalize_team_name(name)
            if key in result:
                raise ValueError("Ambiguous CBB team names.")
            result[key] = str(team_id)
    if not result:
        raise ValueError("No eligible CBB teams found.")
    return result


def _discover(session, key, state, eligible, persist):
    roster = sorted(eligible.items())
    if state.get("roster") != [list(pair) for pair in roster]:
        previous = state.get("roster", [])
        if not isinstance(previous, list) or any(
            not isinstance(pair, list) or len(pair) != 2 for pair in previous
        ):
            raise ValueError("Invalid saved CBB roster.")
        unchanged = {team_id for name, team_id in roster if [name, team_id] in previous}
        state["roster"] = [list(pair) for pair in roster]
        state["teams"] = {team_id: provider_id for team_id, provider_id in state["teams"].items()
                          if team_id in unchanged}
        state["cursor"] = None
        state["teams_complete"] = False
        persist(state)
    if not state["teams_complete"]:
        entry = state["sports"]["CBB"]
        remaining = min(MONTHLY_LIMIT - entry["used"],
                        CBB_DISCOVERY_MONTHLY_LIMIT - entry["discovery_used"])
        if not remaining:
            logger.warning("CBB team discovery budget exhausted; using already verified teams.")
            return
        params = {"leagueID": "NCAAB", "limit": min(CBB_DISCOVERY_PAGE_LIMIT, remaining)}
        if state["cursor"]:
            params["cursor"] = state["cursor"]
        teams, cursor = _request(session, key, state, "CBB", TEAM_URL, params,
                                 discovery=True, persist=persist)
        if cursor and (not teams or cursor == state["cursor"]):
            raise ValueError("SportsGameOdds team discovery cursor did not advance.")
        for team in teams:
            names, team_id = team.get("names"), team.get("teamID")
            if (not isinstance(names, dict) or not isinstance(team_id, str) or not team_id
                    or "," in team_id or any(char.isspace() for char in team_id)):
                raise ValueError("SportsGameOdds returned invalid CBB team metadata.")
            matches = {eligible[_normalize_team_name(name)] for name in names.values()
                       if isinstance(name, str) and _normalize_team_name(name) in eligible}
            if len(matches) > 1:
                raise ValueError("SportsGameOdds team matches multiple eligible CBB teams.")
            if matches:
                local_id = next(iter(matches))
                if local_id in state["teams"] and state["teams"][local_id] != team_id:
                    raise ValueError("Multiple SportsGameOdds teams match one CBB team.")
                state["teams"][local_id] = team_id
        state["cursor"] = cursor
        state["teams_complete"] = cursor is None or set(eligible.values()) <= set(state["teams"])
        persist(state)
    missing = set(eligible.values()) - set(state["teams"])
    if missing and state["teams_complete"]:
        logger.warning("Could not verify SportsGameOdds IDs for %s eligible CBB teams.", len(missing))
    elif missing:
        logger.info("CBB team discovery will continue; %s eligible teams remain unverified.", len(missing))


def _offer(event, odd_id, field):
    odds = event.get("odds")
    if not isinstance(odds, dict):
        raise ValueError("SportsGameOdds event has invalid odds.")
    market = odds.get(odd_id)
    if market is None:
        return None
    if not isinstance(market, dict) or not isinstance(market.get("byBookmaker", {}), dict):
        raise ValueError("SportsGameOdds event has invalid market.")
    offer = market.get("byBookmaker", {}).get("draftkings", {})
    if not isinstance(offer, dict):
        raise ValueError("SportsGameOdds event has invalid DraftKings offer.")
    return None if offer.get("available") is False else offer.get(field)


def _lines(event):
    result = {}
    for side in ("away", "home"):
        result[f"{side}_moneyline"] = _american_odds(
            _offer(event, f"points-{side}-game-ml-{side}", "odds"), f"{side} moneyline"
        )
        result[f"{side}_spread"] = _number(
            _offer(event, f"points-{side}-game-sp-{side}", "spread"), f"{side} spread"
        )
    total = _offer(event, "points-all-game-ou-over", "overUnder")
    if total is None:
        total = _offer(event, "points-all-game-ou-under", "overUnder")
    result["total_line"] = _number(total, "game total")
    totals = _team_totals(event)
    for side in ("away", "home"):
        result[f"{side}_team_total"] = _number(totals[side], f"{side} team total")
    return result


def _name(event, side):
    teams = event.get("teams")
    team = teams.get(side) if isinstance(teams, dict) else None
    names = team.get("names") if isinstance(team, dict) else None
    if not isinstance(names, dict):
        raise ValueError("SportsGameOdds event has invalid teams.")
    return [value for value in names.values() if isinstance(value, str) and value]


def _match(event, games, sport, eligible_ids, now):
    status = event.get("status")
    if not isinstance(status, dict):
        raise ValueError("SportsGameOdds event has no status.")
    if any(status.get(k) is True for k in ("started", "completed", "cancelled")):
        return None
    start = _parse_datetime(status.get("startsAt"))
    if start <= now:
        return None
    if sport == "CBB":
        teams = event.get("teams")
        if not isinstance(teams, dict):
            raise ValueError("SportsGameOdds event has invalid teams.")
        if not any(isinstance(teams.get(side), dict)
                   and teams[side].get("teamID") in eligible_ids for side in ("away", "home")):
            raise ValueError("SportsGameOdds returned a CBB event outside the requested teams.")
    names = {side: _name(event, side) for side in ("away", "home")}
    matches = []
    for game in games:
        if sport == "CBB":
            game_start = _parse_datetime(game["commence_time"])
            date_matches = abs(game_start - start) <= timedelta(hours=6)
            matches_name = lambda side, name: _normalize_team_name(name) == _normalize_team_name(game[f"{side}_team"])
        else:
            game_date = datetime.strptime(game["gameday"], "%Y-%m-%d").date()
            date_matches = abs((game_date - start.date()).days) <= 1
            matches_name = lambda side, name: _team_matches(game[f"{side}_team"], name)
        if date_matches and all(any(matches_name(side, name) for name in names[side])
                                for side in ("away", "home")):
            matches.append(game)
    if len(matches) > 1:
        raise ValueError("SportsGameOdds event matches multiple scheduled games.")
    return matches[0] if matches else None


def _refresh_sport(sport, session, key, state, games, now, eligible_ids, persist):
    path = OUTPUT[sport]
    previous = _read_json(path) if path.exists() else {"games": []}
    if not isinstance(previous, dict) or not isinstance(previous.get("games"), list):
        raise ValueError("Invalid saved SportsGameOdds college futures.")
    id_key = "event_id" if sport == "CFB" else "game_id"
    active_ids = {str(g[id_key]) for g in games}
    saved = {str(row[id_key]): row for row in previous["games"]
             if isinstance(row, dict) and id_key in row and str(row[id_key]) in active_ids}
    entry = state["sports"][sport]
    limit = min(DAILY_LIMIT[sport] - entry["events"], MONTHLY_LIMIT - entry["used"])
    if sport == "CBB" and not eligible_ids:
        logger.warning("No verified eligible CBB team IDs; skipping CBB event request.")
        limit = 0
    if limit:
        params = {
            "leagueID": "NCAAF" if sport == "CFB" else "NCAAB",
            "oddsAvailable": "true", "bookmakerID": "draftkings",
            "oddID": ",".join((*UPCOMING_ODDS, *TEAM_TOTAL_ODDS)),
            "startsAfter": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "startsBefore": (now + timedelta(days=14)).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "limit": limit,
        }
        if sport == "CBB":
            params["teamID"] = ",".join(sorted(eligible_ids))
        events, _ = _request(session, key, state, sport, API_URL, params, events=True, persist=persist)
        seen = set()
        for event in events:
            if event.get("leagueID") not in (None, params["leagueID"]):
                raise ValueError("SportsGameOdds returned an event from the wrong league.")
            game = _match(event, games, sport, eligible_ids, now)
            if not game:
                logger.warning("Could not match SportsGameOdds %s event %s (%s at %s, %s).",
                               sport, event.get("eventID"), _name(event, "away"),
                               _name(event, "home"), event.get("status", {}).get("startsAt"))
                continue
            game_id = str(game[id_key])
            if game_id in seen:
                raise ValueError("Duplicate SportsGameOdds event for a college game.")
            seen.add(game_id)
            saved[game_id] = {id_key: game[id_key], **_lines(event)}
    else:
        logger.info("%s has no remaining event budget for this run.", sport)
    result = {"source": "SportsGameOdds", "bookmaker": "DraftKings",
              "generated_at": now.isoformat(), "games": list(saved.values())}
    _write_json(path, result)
    logger.info("%s usage: %s/%s objects this UTC month, %s/%s events today.",
                sport, entry["used"], MONTHLY_LIMIT, entry["events"], DAILY_LIMIT[sport])


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    key = os.environ.get("SPORTSGAMEODDS_API_KEY", "").strip()
    if not key:
        raise RuntimeError("SPORTSGAMEODDS_API_KEY is not set.")
    now = datetime.now(timezone.utc)
    state = _state(now)
    eligible = _eligible()
    cfb = _read_json(ROOT / "static" / "data" / "cfb" / "futures.json")
    cbb = _read_json(ROOT / "static" / "data" / "mbb" / "schedule.json")
    if not isinstance(cfb.get("games"), list) or not isinstance(cbb.get("games"), list):
        raise ValueError("Invalid college schedule data.")
    failures = []
    with PacedSession() as session:
        try:
            _refresh_sport("CFB", session, key, state, cfb["games"], now, set(), _publish_state)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
            logger.error("CFB SportsGameOdds refresh failed: %s", error)
            failures.append("CFB")
        if dayton_only(now):
            logger.info("CBB SportsGameOdds requests paused during November Dayton-only collection.")
        else:
            try:
                _discover(session, key, state, eligible, _publish_state)
                ids = {state["teams"][local] for local in eligible.values() if local in state["teams"]}
                _refresh_sport("CBB", session, key, state, cbb["games"], now, ids, _publish_state)
            except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                logger.error("CBB SportsGameOdds refresh failed: %s", error)
                failures.append("CBB")
    if failures:
        raise RuntimeError(f"College SportsGameOdds refresh failed for: {', '.join(failures)}.")


if __name__ == "__main__":
    main()
