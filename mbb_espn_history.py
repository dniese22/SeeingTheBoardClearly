"""Backfill completed basketball games with ESPN's DraftKings closing lines."""

import argparse
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import requests

from betting_history import archive_odds
from mbb_data import DAYTON_SCHEDULE_SEASON, _load_schedules, _load_team_metadata, _team_scope, _write_json, export_mbb_data
from mbb_odds import ODDS_PATH, _number, _scope_games
from mbb_the_odds_api import SOURCE, _read_cache

SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/summary"
logger = logging.getLogger(__name__)


def _close(market: dict, side: str, field: str):
    return (((market.get(side) or {}).get("close") or {}).get(field))


def _extract_closing_lines(summary: dict) -> dict:
    if not isinstance(summary, dict):
        raise ValueError("ESPN returned an invalid game summary.")
    books = summary.get("pickcenter") or []
    if not isinstance(books, list) or any(not isinstance(book, dict) for book in books):
        raise ValueError("ESPN returned invalid game odds.")
    draftkings = [
        book for book in books
        if str((book.get("provider") or {}).get("name", "")).lower() == "draftkings"
    ]
    if len(draftkings) > 1:
        raise ValueError("ESPN returned multiple DraftKings entries for a game.")
    if not draftkings:
        return {}
    book = draftkings[0]
    spread = book.get("pointSpread") or {}
    total = book.get("total") or {}
    moneyline = book.get("moneyline") or {}
    home_spread = _number(_close(spread, "home", "line"), "ESPN home closing spread")
    away_spread = _number(_close(spread, "away", "line"), "ESPN away closing spread")
    if home_spread is None and away_spread is not None:
        home_spread = -away_spread
    if home_spread is not None and away_spread is not None and home_spread != -away_spread:
        raise ValueError("ESPN home and away closing spreads do not match.")
    total_line = _close(total, "over", "line")
    under_line = _close(total, "under", "line")
    def parse_total(value):
        if isinstance(value, str) and value[:1].lower() in ("o", "u"):
            value = value[1:]
        return _number(value, "ESPN closing total")
    over = parse_total(total_line)
    under = parse_total(under_line)
    if over is not None and under is not None and over != under:
        raise ValueError("ESPN over and under closing totals do not match.")
    return {
        "home_spread": home_spread,
        "total_line": over if over is not None else under,
        "home_moneyline": _close(moneyline, "home", "odds"),
        "away_moneyline": _close(moneyline, "away", "odds"),
    }


def _fetch_game(game_id: str) -> dict:
    response = requests.get(SUMMARY_URL, params={"event": game_id}, timeout=30)
    response.raise_for_status()
    summary = response.json()
    if not isinstance(summary, dict) or not isinstance(summary.get("pickcenter") or [], list):
        raise ValueError("ESPN returned invalid game odds.")
    archive_odds("CBB", "espn", "pickcenter", summary.get("pickcenter") or [], event_id=game_id)
    return _extract_closing_lines(summary)


def backfill(schedules, cache: dict, team_metadata: dict, retry_missing: bool = False, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    team_ids, _ = _team_scope(team_metadata)
    games = _scope_games(schedules, team_ids)
    history = {str(key): value.copy() for key, value in cache["history"].items()}
    candidates = []
    for game in games:
        if game.get("season") != DAYTON_SCHEDULE_SEASON or not game.get("status_type_completed"):
            continue
        if game.get("game_id") is None:
            raise ValueError("Completed MBB game is missing its ESPN game ID.")
        game_id = str(game["game_id"])
        previous = history.get(game_id, {})
        missing = previous.get("home_spread") is None or previous.get("total_line") is None
        if missing and (retry_missing or not previous.get("espn_backfill_checked_at")):
            candidates.append((game_id, game))
    logger.info("Checking ESPN closing lines for %s completed games.", len(candidates))
    fetched_at = now.astimezone(timezone.utc).isoformat()
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = executor.map(_fetch_game, [game_id for game_id, _ in candidates])
        for (game_id, game), lines in zip(candidates, results):
            record = history.get(game_id, {}).copy()
            record["season"] = int(game["season"])
            record["espn_backfill_checked_at"] = fetched_at
            for key, value in lines.items():
                if value is not None and record.get(key) is None:
                    record[key] = value
                    record[f"{key}_source"] = "ESPN DraftKings close"
                    record[f"{key}_retrieved_at"] = fetched_at
            history[game_id] = record
    logger.info(
        "History now has %s spreads and %s totals across %s cached games.",
        sum(row.get("home_spread") is not None for row in history.values()),
        sum(row.get("total_line") is not None for row in history.values()),
        len(history),
    )
    return {"source": SOURCE, "bookmaker": "DraftKings", "generated_at": fetched_at, "history": history}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retry-missing", action="store_true", help="Retry previously checked games missing lines.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    schedules = _load_schedules()
    metadata = _load_team_metadata()
    odds = backfill(schedules, _read_cache(), metadata, args.retry_missing)
    _write_json(ODDS_PATH, odds)
    export_mbb_data(schedules=schedules, odds_payload=odds, team_metadata=metadata)


if __name__ == "__main__":
    main()
