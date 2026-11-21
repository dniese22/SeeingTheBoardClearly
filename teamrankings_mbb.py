"""Pull public NCAA team trend data from TeamRankings."""

import argparse
import json
import logging
import re
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import requests

ROOT_DIR = Path(__file__).resolve().parent
START_SEASON = 2019
CRAWL_DELAY_SECONDS = 10
LEAGUES = {"MBB": "ncb", "CFB": "ncf"}
TREND_ENDPOINTS = {
    "win": "trends/win_trends",
    "ats": "trends/ats_trends",
    "over_under": "trends/ou_trends",
}
logger = logging.getLogger(__name__)


def _season_label(season: int, league: str = "MBB") -> str:
    return str(season) if league == "CFB" else f"{season}-{season + 1}"


def _range_for_season(season: int, league: str = "MBB") -> str:
    return f"yearly_{season}" if league == "CFB" else f"yearly_{season}_{season + 1}"


def _number(value: str):
    value = (value or "").strip().replace(",", "")
    if value.endswith("%"):
        try:
            return float(value[:-1]) / 100
        except ValueError:
            return None
    try:
        return float(value)
    except ValueError:
        return None


class _TrendTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.headers: list[str] = []
        self.rows: list[list[tuple[str | None, str]]] = []
        self._in_table = False
        self._section: str | None = None
        self._row: list[tuple[str | None, str]] | None = None
        self._cell: tuple[str | None, list[str]] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "table" and not self._in_table and "tr-table" in (attributes.get("class") or "").split():
            self._in_table = True
        elif not self._in_table:
            return
        elif tag in ("thead", "tbody"):
            self._section = tag
        elif tag == "tr" and self._section is not None:
            self._row = []
        elif tag in ("th", "td") and self._row is not None:
            self._cell = (attributes.get("data-sort"), [])
        elif tag == "br" and self._cell is not None:
            self._cell[1].append(" ")

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell[1].append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("th", "td") and self._cell is not None and self._row is not None:
            sort_value, parts = self._cell
            self._row.append((sort_value, " ".join(" ".join(parts).split())))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._section == "thead":
                self.headers = [text for _, text in self._row]
            elif self._section == "tbody":
                self.rows.append(self._row)
            self._row = None
        elif tag in ("thead", "tbody"):
            self._section = None
        elif tag == "table" and self._in_table:
            self._in_table = False


def parse_trend_table(html: str) -> list[dict]:
    parser = _TrendTableParser()
    parser.feed(html)
    if not parser.headers:
        return []

    rows = []
    for cells in parser.rows:
        if not cells:
            continue
        team = cells[0][1]
        row = {"team": team}
        for index, (data_sort, text) in enumerate(cells[1:], start=1):
            if index >= len(parser.headers):
                break
            header = parser.headers[index].strip()
            if not header:
                continue
            if data_sort not in (None, "") and not re.fullmatch(r"\d+-\d+(?:-\d+)?", text):
                row[header] = _number(data_sort)
            else:
                row[header] = text
        rows.append(row)
    return rows


def fetch_season_trend(
    season: int,
    trend: str,
    session: requests.Session,
    league: str = "MBB",
) -> list[dict]:
    if league not in LEAGUES:
        raise ValueError(f"Unsupported TeamRankings league: {league}")
    endpoint = TREND_ENDPOINTS[trend]
    url = f"https://www.teamrankings.com/{LEAGUES[league]}/{endpoint}/"
    response = session.get(
        url,
        params={"range": _range_for_season(season, league)},
        timeout=30,
    )
    response.raise_for_status()
    rows = parse_trend_table(response.text)
    if not rows:
        raise RuntimeError(f"No {trend} rows found for {season}-{season + 1} at {response.url}")
    expected_columns = {
        "win": "Win-Loss Record",
        "ats": "ATS Record",
        "over_under": "Over Record",
    }
    if expected_columns[trend] not in rows[0]:
        raise RuntimeError(
            f"TeamRankings returned the wrong {trend} table for {league} {season}."
        )
    return rows


def pull_teamrankings(
    start_season: int = START_SEASON,
    end_season: int | None = None,
    session: requests.Session | None = None,
    delay_seconds: float = CRAWL_DELAY_SECONDS,
    league: str = "MBB",
) -> dict:
    if league not in LEAGUES:
        raise ValueError(f"Unsupported TeamRankings league: {league}")
    if end_season is None:
        end_season = datetime.now(timezone.utc).year
    if end_season < start_season:
        raise ValueError("end_season must be greater than or equal to start_season")

    session = session or requests.Session()
    session.headers.update({
        "User-Agent": "SeeingTheBoardClearly/1.0 (historical public trend data)",
        "Accept": "text/html",
    })
    payload = {
        "source": "TeamRankings",
        "league": league,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "start_season": start_season,
        "end_season": end_season,
        "seasons": {},
    }
    request_count = 0
    for season in range(start_season, end_season + 1):
        season_rows = {}
        for trend in TREND_ENDPOINTS:
            if request_count:
                time.sleep(delay_seconds)
            season_rows[trend] = fetch_season_trend(season, trend, session, league)
            request_count += 1
            logger.info(
                "Pulled TeamRankings %s data for %s.",
                trend,
                _season_label(season, league),
            )
        payload["seasons"][str(season)] = season_rows
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-season", type=int, default=START_SEASON)
    parser.add_argument("--end-season", type=int)
    parser.add_argument("--no-delay", action="store_true", help="Disable crawl delay for testing.")
    parser.add_argument("--league", choices=sorted(LEAGUES), default="MBB")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    payload = pull_teamrankings(
        start_season=args.start_season,
        end_season=args.end_season,
        delay_seconds=0 if args.no_delay else CRAWL_DELAY_SECONDS,
        league=args.league,
    )
    output_path = ROOT_DIR / "static" / "data" / ("mbb" if args.league == "MBB" else "cfb") / "teamrankings.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Saved TeamRankings {args.league} historical trends to {output_path}")


if __name__ == "__main__":
    main()
