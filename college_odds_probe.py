"""Probe a bounded number of SportsGameOdds college markets without publishing odds."""

import argparse
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from cbb_odds_scope import dayton_only
from mbb_odds import UPCOMING_ODDS, _normalize_team_name
from sports_game_odds import API_URL, TEAM_TOTAL_ODDS, _team_totals

TEAM_URL = "https://api.sportsgameodds.com/v2/teams"
MBB_DATA = Path(__file__).resolve().parent / "static" / "data" / "mbb"
CONFERENCES = {
    "Atlantic Coast Conference",
    "Atlantic 10 Conference",
    "Big Ten Conference",
    "Big 12 Conference",
    "Southeastern Conference",
}
logger = logging.getLogger(__name__)


def _request(session: requests.Session, url: str, api_key: str, params: dict) -> list[dict]:
    try:
        response = session.get(url, headers={"x-api-key": api_key}, params=params, timeout=30)
    except requests.RequestException:
        raise RuntimeError("SportsGameOdds probe failed due to a network error.") from None
    if response.status_code != 200:
        raise RuntimeError(f"SportsGameOdds probe failed with HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError:
        raise ValueError("SportsGameOdds probe returned invalid JSON.") from None
    if not isinstance(payload, dict) or payload.get("success") is not True:
        raise ValueError("SportsGameOdds probe returned an unsuccessful response.")
    data = payload.get("data")
    if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
        raise ValueError("SportsGameOdds probe returned an invalid object list.")
    if len(data) > params["limit"]:
        raise ValueError("SportsGameOdds probe exceeded the requested object limit.")
    return data


def _eligible_teams() -> dict[str, set[str]]:
    seasons = json.loads((MBB_DATA / "seasons.json").read_text(encoding="utf-8"))
    if not isinstance(seasons, list) or not seasons:
        raise ValueError("Invalid MBB seasons data.")
    folder = MBB_DATA / str(seasons[-1])
    manifest = json.loads((folder / "full.json").read_text(encoding="utf-8"))
    parts = manifest.get("parts")
    if not isinstance(parts, list) or any(
        not isinstance(part, str) or Path(part).name != part for part in parts
    ):
        raise ValueError("Invalid MBB metrics manifest.")
    rows = []
    for part in parts:
        payload = json.loads((folder / part).read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError("Invalid MBB metrics part.")
        rows.extend(payload)
    if len(rows) != manifest.get("rowCount"):
        raise ValueError("MBB metrics parts do not match the manifest.")
    teams: dict[str, set[str]] = {}
    for row in rows:
        if row.get("conference") in CONFERENCES and row.get("team_name"):
            teams.setdefault(_normalize_team_name(row["team_name"]), set()).add(row["conference"])
    return teams


def _verify_cbb_team(session: requests.Session, api_key: str, team_id: str) -> tuple[str, str]:
    if not team_id or not all(c.isascii() and (c.isalnum() or c in "_-") for c in team_id):
        raise ValueError("Enter a valid SportsGameOdds CBB team ID.")
    data = _request(session, TEAM_URL, api_key, {"teamID": team_id, "leagueID": "NCAAB", "limit": 1})
    if len(data) != 1 or data[0].get("teamID") != team_id:
        raise ValueError("SportsGameOdds did not return the requested CBB team.")
    names = data[0].get("names")
    if not isinstance(names, dict):
        raise ValueError("SportsGameOdds returned invalid team names.")
    eligible = _eligible_teams()
    matches = {
        (name, conference)
        for name in names.values() if isinstance(name, str)
        for conference in eligible.get(_normalize_team_name(name), set())
    }
    if len(matches) != 1:
        raise ValueError("CBB team could not be uniquely verified in the five selected conferences.")
    return next(iter(matches))


def _market_available(event: dict, market_id: str, field: str) -> bool:
    odds = event.get("odds")
    if not isinstance(odds, dict):
        raise ValueError("SportsGameOdds event has invalid odds.")
    market = odds.get(market_id)
    if market is None:
        return False
    if not isinstance(market, dict) or not isinstance(market.get("byBookmaker", {}), dict):
        raise ValueError("SportsGameOdds event has invalid bookmaker data.")
    offer = market.get("byBookmaker", {}).get("draftkings", {})
    if not isinstance(offer, dict):
        raise ValueError("SportsGameOdds event has invalid DraftKings data.")
    return offer.get("available") is not False and offer.get(field) is not None


def probe(api_key: str, team_id: str, session: requests.Session, now: datetime) -> list[dict]:
    if not api_key or not api_key.strip():
        raise ValueError("SPORTSGAMEODDS_API_KEY is not set.")
    if now.tzinfo is None:
        raise ValueError("Probe time must have a timezone.")
    if dayton_only(now):
        raise RuntimeError("The college SportsGameOdds probe is paused during November 2026 Dayton-only collection.")
    name, conference = _verify_cbb_team(session, api_key, team_id)
    now = now.astimezone(timezone.utc)
    common = {
        "oddsAvailable": "true",
        "bookmakerID": "draftkings",
        "oddID": ",".join((*UPCOMING_ODDS, *TEAM_TOTAL_ODDS)),
        "startsAfter": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "startsBefore": (now + timedelta(days=14)).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "limit": 1,
    }
    summaries = []
    for league, label in (("NCAAF", "CFB"), ("NCAAB", "CBB")):
        params = {**common, "leagueID": league}
        if league == "NCAAB":
            params["teamID"] = team_id
        events = _request(session, API_URL, api_key, params)
        if not events:
            summaries.append({"sport": label, "events": 0})
            continue
        event = events[0]
        if event.get("leagueID") not in (None, league):
            raise ValueError("SportsGameOdds returned an event from the wrong league.")
        if league == "NCAAB":
            teams = event.get("teams")
            if not isinstance(teams, dict) or not any(
                isinstance(teams.get(side), dict) and teams[side].get("teamID") == team_id
                for side in ("home", "away")
            ):
                raise ValueError("SportsGameOdds returned a CBB event for a different team.")
        totals = _team_totals(event)
        summaries.append({
            "sport": label,
            "events": 1,
            "moneyline": any(_market_available(event, f"points-{side}-game-ml-{side}", "odds") for side in ("away", "home")),
            "spread": any(_market_available(event, f"points-{side}-game-sp-{side}", "spread") for side in ("away", "home")),
            "game_total": any(_market_available(event, f"points-all-game-ou-{side}", "overUnder") for side in ("over", "under")),
            "away_team_total": totals["away"] is not None,
            "home_team_total": totals["home"] is not None,
        })
    logger.info("Verified CBB team %s (%s).", name, conference)
    return summaries


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cbb-team-id", required=True, help="SportsGameOdds teamID for a team in an approved conference.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    with requests.Session() as session:
        result = probe(os.environ.get("SPORTSGAMEODDS_API_KEY", ""), args.cbb_team_id, session, datetime.now(timezone.utc))
    for row in result:
        logger.info("%s", json.dumps(row))
    logger.info("Probe returned at most 1 CBB team object and 1 event per sport; no odds files changed.")


if __name__ == "__main__":
    main()
