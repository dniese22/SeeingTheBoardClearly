import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import polars as pl

from mbb_espn_history import _extract_closing_lines, backfill
from test_mbb_odds import schedule_game


def summary():
    return {"pickcenter": [{
        "provider": {"name": "DraftKings"},
        "spread": -99,
        "overUnder": 999,
        "pointSpread": {
            "home": {"close": {"line": "+7.5"}, "open": {"line": "+5.5"}},
            "away": {"close": {"line": "-7.5"}},
        },
        "total": {
            "over": {"close": {"line": "o142.5"}, "open": {"line": "o146.5"}},
            "under": {"close": {"line": "u142.5"}},
        },
        "moneyline": {
            "home": {"close": {"odds": "+260"}},
            "away": {"close": {"odds": "-325"}},
        },
    }]}


class EspnHistoryTests(unittest.TestCase):
    def setUp(self):
        self.teams = {
            150: {"name": "Duke", "conference": "ACC"},
            2168: {"name": "Dayton", "conference": "Atlantic 10"},
        }
        self.games = pl.DataFrame([
            schedule_game(2027, 26, "2026-11-07T19:00:00Z", 2168, "Dayton", 150, "Duke", completed=True),
            schedule_game(2027, 27, "2026-11-08T19:00:00Z", 2168, "Dayton", 150, "Duke", completed=False),
        ])

    def test_extracts_only_draftkings_closing_lines(self):
        result = _extract_closing_lines(summary())
        self.assertEqual(result, {"home_spread": 7.5, "total_line": 142.5,
                                  "home_moneyline": "+260", "away_moneyline": "-325"})
        self.assertEqual(_extract_closing_lines({"pickcenter": [{"provider": {"name": "Other"}}]}), {})
        self.assertEqual(_extract_closing_lines({"pickcenter": [{"provider": {"name": "DraftKings"}, "spread": 5}]}),
                         {"home_spread": None, "total_line": None, "home_moneyline": None, "away_moneyline": None})

    def test_inconsistent_lines_fail(self):
        data = summary()
        data["pickcenter"][0]["total"]["under"]["close"]["line"] = "u143"
        with self.assertRaisesRegex(ValueError, "totals do not match"):
            _extract_closing_lines(data)

    def test_backfill_preserves_existing_captured_line_and_checks_completed_only(self):
        cache = {"source": "The Odds API", "history": {"26": {"home_spread": 4.5}}}
        with patch("mbb_espn_history._fetch_game", return_value=_extract_closing_lines(summary())) as fetch:
            result = backfill(self.games, cache, self.teams)
        fetch.assert_called_once_with("26")
        row = result["history"]["26"]
        self.assertEqual(row["home_spread"], 4.5)
        self.assertEqual(row["total_line"], 142.5)
        self.assertEqual(row["total_line_source"], "ESPN DraftKings close")
        self.assertNotIn("27", result["history"])
        self.assertNotIn("total_line", cache["history"]["26"])

    def test_missing_lines_are_not_repeated_unless_requested(self):
        cache = {"history": {"26": {"espn_backfill_checked_at": "earlier"}}}
        with patch("mbb_espn_history._fetch_game", return_value={}) as fetch:
            backfill(self.games, cache, self.teams)
            fetch.assert_not_called()
            backfill(self.games, cache, self.teams, retry_missing=True)
            fetch.assert_called_once_with("26")

    def test_request_failure_is_not_silently_ignored(self):
        with patch("mbb_espn_history._fetch_game", side_effect=RuntimeError("ESPN failure")):
            with self.assertRaisesRegex(RuntimeError, "ESPN failure"):
                backfill(self.games, {"history": {}}, self.teams)

    def test_backfill_includes_all_teams_in_november_and_december(self):
        teams = {**self.teams, 300: {"name": "Other", "conference": "ACC"}}
        other = schedule_game(2027, 28, "2026-11-07T19:00:00Z",
                              300, "Other", 150, "Duke", completed=True)
        games = pl.concat([self.games, pl.DataFrame([other])])
        with patch("mbb_espn_history._fetch_game", return_value={}) as fetch:
            backfill(games, {"history": {}}, teams, now=datetime(2026, 11, 30, 23, 59, tzinfo=timezone.utc))
            self.assertCountEqual([call.args[0] for call in fetch.call_args_list], ["26", "28"])
            fetch.reset_mock()
            backfill(games, {"history": {}}, teams, now=datetime(2026, 12, 1, tzinfo=timezone.utc))
            self.assertCountEqual([call.args[0] for call in fetch.call_args_list], ["26", "28"])


if __name__ == "__main__":
    unittest.main()
