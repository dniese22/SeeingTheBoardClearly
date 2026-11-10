"""Export upcoming DraftKings basketball lines from ESPN's public scoreboard."""

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from mbb_data import _write_json
from mbb_espn_history import _extract_closing_lines
from mbb_odds import _american_odds, _number, _parse_datetime

ROOT = Path(__file__).resolve().parent
SCHEDULE_PATH = ROOT / "static" / "data" / "mbb" / "schedule.json"
OUTPUT_PATH = SCHEDULE_PATH.parent / "espn-futures.json"
SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard"
LOOKAHEAD = timedelta(days=7)
PAGE_LIMIT = 500
logger = logging.getLogger(__name__)


def _extract_lines(odds):
    if not isinstance(odds, list) or any(not isinstance(book, dict) for book in odds):
        raise ValueError("ESPN returned invalid scoreboard odds.")
    books = [book for book in odds
             if isinstance(book.get("provider"), dict)
             and str(book["provider"].get("name", "")).lower() == "draftkings"]
    if not books:
        return None
    if len(books) != 1:
        raise ValueError("ESPN returned multiple DraftKings entries for a game.")
    book = books[0]
    detailed = _extract_closing_lines({"pickcenter": books})
    home_spread = detailed["home_spread"]
    if home_spread is None:
        home_spread = _number(book.get("spread"), "ESPN home spread")
    total = detailed["total_line"]
    if total is None:
        total = _number(book.get("overUnder"), "ESPN game total")
    lines = {"home_spread": home_spread, "away_spread": -home_spread if home_spread is not None else None,
             "total_line": total}
    for side in ("home", "away"):
        moneyline = detailed[f"{side}_moneyline"]
        team_odds = book.get(f"{side}TeamOdds") or {}
        if not isinstance(team_odds, dict):
            raise ValueError("ESPN returned invalid team odds.")
        if isinstance(moneyline, str) and moneyline.strip().upper() == "OFF":
            moneyline = None
            lines[f"{side}_moneyline"] = None
            continue
        if moneyline is None:
            moneyline = team_odds.get("moneyLine")
        if isinstance(moneyline, str) and moneyline.strip().upper() == "OFF":
            moneyline = None
        lines[f"{side}_moneyline"] = _american_odds(moneyline, f"ESPN {side} moneyline")
    return lines if any(value is not None for value in lines.values()) else None


def refresh(schedule, now, session):
    if now.tzinfo is None:
        raise ValueError("'now' must include timezone information.")
    now = now.astimezone(timezone.utc)
    if not isinstance(schedule, dict) or not isinstance(schedule.get("games"), list):
        raise ValueError("Invalid MBB schedule.")
    games = {}
    for game in schedule["games"]:
        if not isinstance(game, dict) or game.get("game_id") is None:
            raise ValueError("Invalid MBB schedule game.")
        game_id = str(game["game_id"])
        if game_id in games:
            raise ValueError("Duplicate MBB schedule game.")
        games[game_id] = game

    results = {}
    for offset in range(-1, LOOKAHEAD.days + 1):
        date = (now + timedelta(days=offset)).strftime("%Y%m%d")
        try:
            response = session.get(SCOREBOARD_URL, params={"groups": "50", "limit": PAGE_LIMIT, "dates": date}, timeout=30)
        except requests.RequestException:
            raise RuntimeError(f"ESPN scoreboard request failed for {date}.") from None
        if response.status_code != 200:
            raise RuntimeError(f"ESPN scoreboard request failed for {date} with HTTP {response.status_code}.")
        try:
            data = response.json()
        except ValueError:
            raise ValueError(f"ESPN scoreboard returned invalid JSON for {date}.") from None
        if not isinstance(data, dict) or not isinstance(data.get("events"), list) or len(data["events"]) >= PAGE_LIMIT:
            raise ValueError(f"ESPN scoreboard returned invalid or potentially truncated events for {date}.")
        for event in data["events"]:
            if not isinstance(event, dict):
                raise ValueError("ESPN scoreboard returned an invalid event.")
            game = games.get(str(event.get("id")))
            if game is None:
                continue
            start = _parse_datetime(event.get("date"))
            scheduled_start = _parse_datetime(game.get("commence_time"))
            if not now < start <= now + LOOKAHEAD or scheduled_start <= now:
                continue
            competitions = event.get("competitions")
            if not isinstance(competitions, list) or len(competitions) != 1 or not isinstance(competitions[0], dict):
                raise ValueError("ESPN scoreboard returned invalid competition data.")
            competition = competitions[0]
            status = competition.get("status", {}).get("type", {})
            if status.get("state") != "pre" or status.get("completed") is True:
                continue
            competitors = competition.get("competitors")
            if not isinstance(competitors, list) or len(competitors) != 2:
                raise ValueError("ESPN scoreboard returned invalid competitors.")
            sides = {}
            for competitor in competitors:
                if not isinstance(competitor, dict) or not isinstance(competitor.get("team"), dict):
                    raise ValueError("ESPN scoreboard returned invalid competitor details.")
                side = competitor.get("homeAway")
                if side not in ("home", "away") or side in sides:
                    raise ValueError("ESPN scoreboard returned invalid home/away sides.")
                sides[side] = str(competitor["team"].get("id"))
            if (any(sides[side] != str(game.get(f"{side}_team_id")) for side in ("home", "away"))
                    or abs(start - scheduled_start) > timedelta(hours=6)):
                logger.warning("Skipping ESPN game %s because its teams or start differ from the schedule.", event["id"])
                continue
            lines = _extract_lines(competition.get("odds", []))
            if lines is None:
                continue
            game_id = str(game["game_id"])
            if game_id in results and results[game_id] != lines:
                raise ValueError(f"ESPN returned conflicting odds for game {game_id}.")
            results[game_id] = lines
    logger.info("Found ESPN DraftKings lines for %s upcoming CBB games.", len(results))
    return {"source": "ESPN", "bookmaker": "DraftKings", "generated_at": now.isoformat(),
            "games": [{"game_id": int(game_id), "commence_time": games[game_id]["commence_time"],
                       "home_team_id": games[game_id]["home_team_id"],
                       "away_team_id": games[game_id]["away_team_id"], **lines}
                      for game_id, lines in results.items()]}


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    schedule = json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))
    with requests.Session() as session:
        result = refresh(schedule, datetime.now(timezone.utc), session)
    _write_json(OUTPUT_PATH, result)


if __name__ == "__main__":
    main()
