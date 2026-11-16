import unittest
from datetime import datetime, timezone

import polars as pl

from prediction_history import prediction_history


class PredictionHistoryTests(unittest.TestCase):
    def test_football_requires_valid_time_and_tracks_stats_eligibility(self):
        schedules = pl.DataFrame([
            {"season": 2026, "home_team": "A", "away_team": "B", "home_score": 30,
             "away_score": 20, "spread_line": -3, "total_line": 45, "result": 10,
             "gameday": "2026-11-01T18:00:00Z", "start_time_tbd": False},
            {"season": 2026, "home_team": "C", "away_team": "D", "home_score": 20,
             "away_score": 10, "spread_line": None, "total_line": 40, "result": 10,
             "gameday": "2026-11-02T18:00:00Z", "start_time_tbd": False},
            {"season": 2026, "home_team": "E", "away_team": "F", "home_score": 20,
             "away_score": 10, "spread_line": 1, "total_line": 40, "result": 10,
             "gameday": "2026-11-03T18:00:00Z", "start_time_tbd": True},
        ])
        result = prediction_history(schedules, 2026, "CFB", now=datetime(2026, 11, 5, tzinfo=timezone.utc))
        self.assertEqual(len(result["games"]), 2)
        self.assertTrue(result["games"][0]["stats_eligible"])
        self.assertFalse(result["games"][1]["stats_eligible"])
        self.assertEqual(result["games"][1]["total"], 40)
        self.assertEqual([game["home_spread"] for game in result["games"]], [3, None])

    def test_basketball_accepts_close_or_pregame_capture_only(self):
        schedules = pl.DataFrame([
            {"season": 2027, "game_id": 1, "home_id": 1, "away_id": 2,
             "home_score": 80, "away_score": 70, "status_type_completed": True,
             "start_date": "2026-11-01T18:00:00Z", "time_valid": True},
            {"season": 2027, "game_id": 2, "home_id": 2, "away_id": 3,
             "home_score": 75, "away_score": 70, "status_type_completed": True,
             "start_date": "2026-11-02T18:00:00Z", "time_valid": True},
            {"season": 2027, "game_id": 3, "home_id": 3, "away_id": 4,
             "home_score": 75, "away_score": 70, "status_type_completed": True,
             "start_date": "2026-11-03T18:00:00Z", "time_valid": True},
        ])
        odds = {
            "1": {"total_line": 145.5, "total_line_source": "ESPN DraftKings close",
                  "home_spread": -3, "home_spread_source": "ESPN DraftKings close"},
            "2": {"total_line": 140, "total_line_captured_at": "2026-11-02T17:00:00Z",
                  "home_spread": 4, "home_spread_captured_at": "2026-11-02T17:00:00Z"},
            "3": {"total_line": 140, "total_line_captured_at": "2026-11-03T19:00:00Z",
                  "home_spread": -2, "home_spread_captured_at": "2026-11-03T19:00:00Z"},
        }
        games = prediction_history(schedules, 2027, "MBB", odds, datetime(2026, 11, 5, tzinfo=timezone.utc))["games"]
        self.assertEqual([game["total"] for game in games], [145.5, 140, None])
        self.assertEqual([game["home_spread"] for game in games], [-3, 4, None])
        self.assertTrue(all(game["stats_eligible"] for game in games))


if __name__ == "__main__":
    unittest.main()
