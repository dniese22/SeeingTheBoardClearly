"""Fetch current college football lines from ESPN for the CFB Futures table."""

import csv
import json
import logging
from pathlib import Path

import requests

from betting_history import archive_odds

ROOT_DIR = Path(__file__).resolve().parent
FUTURES_PATH = ROOT_DIR / "static" / "data" / "cfb" / "futures.json"
OUTPUT_PATH = ROOT_DIR / "static" / "cfbBettingLines.csv"
ESPN_SUMMARY_URL = (
    "https://site.api.espn.com/apis/site/v2/sports/football/college-football/summary"
)
FIELDS = [
    "event_id",
    "away_team",
    "home_team",
    "provider",
    "spread_line",
    "away_spread_open_line",
    "away_spread_close_line",
    "home_spread_open_line",
    "home_spread_close_line",
    "total_line",
    "away_moneyline_open",
    "away_moneyline_close",
    "home_moneyline_open",
    "home_moneyline_close",
    "fetch_status",
]
logger = logging.getLogger(__name__)


def _market_value(market: dict, side: str, state: str, key: str):
    return ((market.get(side) or {}).get(state) or {}).get(key)


def _extract_lines(event_id: str, game: dict, bookmaker: dict) -> dict:
    spread = bookmaker.get("pointSpread") or {}
    total = bookmaker.get("total") or {}
    moneyline = bookmaker.get("moneyline") or {}
    away_odds = bookmaker.get("awayTeamOdds") or {}
    home_odds = bookmaker.get("homeTeamOdds") or {}
    return {
        "event_id": event_id,
        "away_team": game["away_team"],
        "home_team": game["home_team"],
        "provider": (bookmaker.get("provider") or {}).get("name"),
        "spread_line": bookmaker.get("spread"),
        "away_spread_open_line": _market_value(spread, "away", "open", "line"),
        "away_spread_close_line": _market_value(spread, "away", "close", "line"),
        "home_spread_open_line": _market_value(spread, "home", "open", "line"),
        "home_spread_close_line": _market_value(spread, "home", "close", "line"),
        "total_line": bookmaker.get("overUnder"),
        "away_moneyline_open": _market_value(moneyline, "away", "open", "odds"),
        "away_moneyline_close": _market_value(moneyline, "away", "close", "odds")
        or away_odds.get("moneyLine"),
        "home_moneyline_open": _market_value(moneyline, "home", "open", "odds"),
        "home_moneyline_close": _market_value(moneyline, "home", "close", "odds")
        or home_odds.get("moneyLine"),
    }


def pull_cfb_betting_lines() -> list[dict]:
    futures = json.loads(FUTURES_PATH.read_text(encoding="utf-8"))
    rows = []
    for game in futures.get("games", []):
        event_id = game.get("event_id")
        if not event_id:
            logger.warning(
                "Skipping CFB matchup %s at %s because its ESPN event ID is missing.",
                game.get("away_team"),
                game.get("home_team"),
            )
            continue
        response = requests.get(
            ESPN_SUMMARY_URL,
            params={"event": event_id},
            timeout=30,
        )
        response.raise_for_status()
        summary = response.json()
        if not isinstance(summary, dict):
            raise ValueError(f"ESPN returned an invalid summary for event {event_id}.")
        pickcenter = summary.get("pickcenter") or []
        if isinstance(pickcenter, dict):
            pickcenter = [pickcenter]
        if not isinstance(pickcenter, list):
            raise ValueError(f"ESPN returned invalid odds data for event {event_id}.")
        archive_odds("CFB", "espn", "pickcenter", pickcenter, event_id=event_id)

        valid_bookmakers = [book for book in pickcenter if isinstance(book, dict)]
        if valid_bookmakers:
            preferred = next(
                (
                    book
                    for book in valid_bookmakers
                    if "draftkings" in str((book.get("provider") or {}).get("name", "")).lower()
                ),
                valid_bookmakers[0],
            )
            row = _extract_lines(str(event_id), game, preferred)
            row["fetch_status"] = "ok"
            rows.append(row)
        else:
            logger.info("No CFB lines available for ESPN event %s.", event_id)
            rows.append(
                {
                    "event_id": str(event_id),
                    "away_team": game["away_team"],
                    "home_team": game["home_team"],
                    "fetch_status": "no_lines_available",
                }
            )
    return rows


def main() -> None:
    rows = pull_cfb_betting_lines()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT_PATH.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Saved CFB betting lines for {len(rows)} matchups to {OUTPUT_PATH}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    main()
