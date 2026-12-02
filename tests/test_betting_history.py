import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import betting_history
import cfb_betting_lines
import mbb_espn_history
import nfl_betting_lines


class BettingHistoryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        archive = patch.object(betting_history, "ARCHIVE_DIR", self.root / "history")
        archive.start()
        self.addCleanup(archive.stop)

    def records(self, sport, source):
        path = next((self.root / "history" / sport / source).glob("*.jsonl"))
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def test_each_pull_is_preserved_with_timestamp_even_when_unchanged(self):
        data = [{"price": -110, "point": 45.5}]
        betting_history.archive_odds("NFL", "odds-api", "featured", data)
        betting_history.archive_odds("NFL", "odds-api", "featured", data)
        records = self.records("nfl", "odds-api")
        self.assertEqual([r["data"] for r in records], [data, data])
        self.assertTrue(all(datetime.fromisoformat(r["captured_at"]).tzinfo for r in records))

    def test_concurrent_backfills_write_complete_records(self):
        with ThreadPoolExecutor(max_workers=3) as executor:
            list(executor.map(
                lambda i: betting_history.archive_odds("CBB", "espn", "pickcenter", [i], event_id=i),
                range(25),
            ))
        self.assertEqual({r["event_id"] for r in self.records("cbb", "espn")}, {str(i) for i in range(25)})

    def test_rolls_over_full_archive_without_truncating_existing_records(self):
        betting_history.archive_odds("CFB", "espn", "pickcenter", [])
        path = next((self.root / "history" / "cfb" / "espn").glob("*.jsonl"))
        before = path.read_bytes()
        with patch.object(betting_history, "MAX_FILE_BYTES", len(before)):
            betting_history.archive_odds("CFB", "espn", "pickcenter", [])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(len(list(path.parent.glob("*.jsonl"))), 2)

    def test_espn_cfb_and_cbb_keep_original_bookmakers(self):
        books = [{"provider": {"name": "Other"}, "spread": 4.5}]
        response = Mock()
        response.json.return_value = {"pickcenter": books}
        futures = self.root / "futures.json"
        futures.write_text(json.dumps({"games": [{"event_id": "42", "home_team": "Home", "away_team": "Away"}]}))
        with patch.object(cfb_betting_lines, "FUTURES_PATH", futures), \
             patch.object(cfb_betting_lines.requests, "get", return_value=response):
            cfb_betting_lines.pull_cfb_betting_lines()
        self.assertEqual(self.records("cfb", "espn")[0]["data"], books)
        with patch.object(mbb_espn_history.requests, "get", return_value=response):
            mbb_espn_history._fetch_game("43")
        record = self.records("cbb", "espn")[0]
        self.assertEqual((record["event_id"], record["data"]), ("43", books))

    def test_espn_nfl_saves_bookmaker_lines(self):
        response = Mock()
        books = [{"provider": {"name": "Other"}, "spread": 3.5}]
        response.json.return_value = {"pickcenter": books}
        game = {"espn": "11", "week": 1, "gameday": "2026-09-10",
                "kickoff_utc": datetime.fromisoformat("2026-09-10T18:00:00+00:00"),
                "away_team": "A", "home_team": "B"}
        with patch.object(nfl_betting_lines.nfl, "get_current_season", return_value=2026), \
             patch.object(nfl_betting_lines.nfl, "load_schedules"), \
             patch.object(nfl_betting_lines, "_next_unplayed_games", return_value=[{"game": game, "teams": {"A"}}]), \
             patch.object(nfl_betting_lines.requests, "get", return_value=response), \
             patch.object(nfl_betting_lines, "OUTPUT_PATH", self.root / "nfl.csv"), \
             patch.object(nfl_betting_lines, "PULLED_DATA_DIR", self.root / "pulled"), \
             patch.object(nfl_betting_lines, "STATIC_DIR", self.root / "static"):
            nfl_betting_lines.pull_nfl_betting_lines()
        record = self.records("nfl", "espn")[0]
        self.assertEqual((record["event_id"], record["data"]), ("11", books))


if __name__ == "__main__":
    unittest.main()
