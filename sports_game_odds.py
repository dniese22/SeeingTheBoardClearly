"""Export upcoming NFL team score totals from SportsGameOdds."""

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from betting_history import archive_odds

ROOT_DIR = Path(__file__).resolve().parent
OUTPUT_PATH = ROOT_DIR / "static" / "nflTeamTotals.json"
API_URL = "https://api.sportsgameodds.com/v2/events"
API_KEY_ENV = "SPORTSGAMEODDS_API_KEY"
MAX_JSON_BYTES = 90 * 1024 * 1024
TEAM_TOTAL_ODDS = (
    "points-away-game-ou-over",
    "points-away-game-ou-under",
    "points-home-game-ou-over",
    "points-home-game-ou-under",
)
BOOKMAKER_ID = "draftkings"
logger = logging.getLogger(__name__)


def _team_names(team: dict) -> dict:
    names = team.get("names") or {}
    return {
        "id": team.get("teamID"),
        "name": names.get("long") or names.get("medium") or names.get("short"),
        "short": names.get("short") or names.get("medium") or names.get("long"),
    }


def _upcoming(event: dict, now: datetime) -> bool:
    status = event.get("status") or {}
    if any(status.get(key) is True for key in ("started", "completed", "cancelled")):
        return False
    starts_at = status.get("startsAt")
    if starts_at:
        try:
            start = datetime.fromisoformat(str(starts_at).replace("Z", "+00:00"))
        except ValueError as error:
            raise ValueError(
                f"SportsGameOdds returned an invalid start time: {starts_at!r}"
            ) from error
        if start.tzinfo is None:
            raise ValueError(
                f"SportsGameOdds returned a start time without a timezone: {starts_at!r}"
            )
        return start.astimezone(timezone.utc) > now
    return True


def _team_totals(event: dict) -> dict:
    odds = event.get("odds") or {}
    if not isinstance(odds, dict):
        raise ValueError(f"Invalid odds object for event {event.get('eventID')}.")
    totals = {"away": None, "home": None}
    for market in odds.values():
        if not isinstance(market, dict):
            raise ValueError(f"Invalid market in event {event.get('eventID')}.")
        entity_id = market.get("statEntityID")
        if (
            market.get("statID") != "points"
            or market.get("periodID") != "game"
            or market.get("betTypeID") != "ou"
            or entity_id not in totals
            or market.get("sideID") not in ("over", "under")
            or market.get("playerID")
        ):
            continue
        offers = market.get("byBookmaker") or {}
        if not isinstance(offers, dict):
            raise ValueError(
                f"Invalid bookmaker offers in event {event.get('eventID')}."
            )
        draftkings_offer = offers.get(BOOKMAKER_ID) or {}
        if not isinstance(draftkings_offer, dict):
            raise ValueError(
                f"Invalid DraftKings offer in event {event.get('eventID')}."
            )
        if draftkings_offer.get("available") is False:
            continue
        line = draftkings_offer.get("overUnder")
        if line is not None and totals[entity_id] is None:
            totals[entity_id] = line
    return totals


def _fetch_events(api_key: str, now: datetime) -> list[dict]:
    from betting_budget import sports_game_odds_allowance

    events = []
    cursor = None
    seen_cursors = set()
    starts_after = now.isoformat(timespec="seconds").replace("+00:00", "Z")
    starts_before = (now + timedelta(days=14)).isoformat(
        timespec="seconds"
    ).replace("+00:00", "Z")
    with requests.Session() as session:
        while True:
            allowance = sports_game_odds_allowance(session, api_key, now)
            params = {
                "leagueID": "NFL",
                "oddsAvailable": "true",
                "oddID": ",".join(TEAM_TOTAL_ODDS),
                "bookmakerID": BOOKMAKER_ID,
                "startsAfter": starts_after,
                "startsBefore": starts_before,
                "limit": min(100, allowance),
            }
            if cursor:
                params["cursor"] = cursor
            response = session.get(
                API_URL,
                headers={"x-api-key": api_key},
                params=params,
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("SportsGameOdds returned an invalid events response.")
            if payload.get("success") is not True:
                raise ValueError(
                    "SportsGameOdds returned an unsuccessful events response: "
                    + str(payload.get("error", "unknown error"))
                )
            batch = payload.get("data")
            if not isinstance(batch, list):
                raise ValueError("SportsGameOdds events response has no data list.")
            archive_odds("NFL", "sportsgameodds", "events", batch)
            events.extend(
                event
                for event in batch
                if isinstance(event, dict)
                and event.get("leagueID") in (None, "NFL")
                and _upcoming(event, now)
            )
            cursor = payload.get("nextCursor")
            if not cursor or not batch:
                break
            if cursor in seen_cursors:
                raise ValueError("SportsGameOdds repeated a pagination cursor.")
            seen_cursors.add(cursor)
    return events


def build_payload(api_key: str, now: datetime | None = None) -> dict:
    if not api_key.strip():
        raise ValueError(f"{API_KEY_ENV} must not be empty.")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    now = now.astimezone(timezone.utc)
    if datetime(2026, 11, 1, tzinfo=timezone.utc) <= now < datetime(2026, 12, 1, tzinfo=timezone.utc):
        raise RuntimeError("NFL SportsGameOdds collection is paused during November 2026; use The Odds API.")
    events = _fetch_events(api_key, now)
    events.sort(key=lambda event: (event.get("status") or {}).get("startsAt") or "")

    team_totals = []
    for event in events:
        teams_data = event.get("teams") or {}
        if not isinstance(teams_data, dict) or not all(
            side in teams_data and isinstance(teams_data[side], dict)
            for side in ("away", "home")
        ):
            raise ValueError(
                f"SportsGameOdds event {event.get('eventID')} has invalid teams."
            )
        teams = {side: _team_names(teams_data[side]) for side in ("away", "home")}
        totals = _team_totals(event)
        team_totals.append(
            {
                "eventId": event.get("eventID"),
                "startsAt": (event.get("status") or {}).get("startsAt"),
                "awayTeam": teams["away"]["short"],
                "homeTeam": teams["home"]["short"],
                "awayTotal": totals["away"],
                "homeTotal": totals["home"],
            }
        )

    return {
        "source": "SportsGameOdds",
        "bookmaker": "DraftKings",
        "generatedAt": now.isoformat(),
        "eventCount": len(events),
        "teamTotals": team_totals,
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    api_key = os.environ.get(API_KEY_ENV)
    if not api_key:
        raise RuntimeError(
            f"Set the {API_KEY_ENV} environment variable (use a GitHub Actions "
            "repository secret; do not commit the API key)."
        )
    payload = build_payload(api_key)
    if not payload["teamTotals"]:
        raise ValueError("SportsGameOdds returned no upcoming NFL games.")
    available_lines = sum(
        line is not None
        for game in payload["teamTotals"]
        for line in (game["awayTotal"], game["homeTotal"])
    )
    if not available_lines:
        raise ValueError(
            "SportsGameOdds returned no DraftKings team total lines for the "
            "next 14 days; refusing to publish an empty totals file."
        )
    content = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    size = len(content.encode("utf-8"))
    if size > MAX_JSON_BYTES:
        raise ValueError(
            f"Refusing to write {OUTPUT_PATH}: {size} bytes exceeds the "
            f"{MAX_JSON_BYTES}-byte GitHub-safe JSON limit."
        )
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(content, encoding="utf-8")
    logger.info(
        "Exported team totals for %s upcoming NFL events to %s",
        payload["eventCount"],
        OUTPUT_PATH,
    )


if __name__ == "__main__":
    main()
