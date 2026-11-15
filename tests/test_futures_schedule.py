import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import polars as pl

from cfb_data import _current_futures, canonicalize_schedules
from data_logic import get_next_week_games
from mbb_data import _upcoming_schedule


class FuturesScheduleTests(unittest.TestCase):
    def test_nfl_export_keeps_utc_kickoff_and_dst(self):
        schedules = pl.DataFrame([
            {"season": 2026, "week": 10, "gameday": "2026-11-15",
             "gametime": "13:00", "home_team": "AAA", "away_team": "BBB", "result": None},
            {"season": 2026, "week": 10, "gameday": "2026-11-15",
             "gametime": "16:25", "home_team": "CCC", "away_team": "DDD", "result": None},
        ])
        with patch("data_logic.nfl.get_current_season", return_value=2026):
            payload = get_next_week_games(schedules, datetime(2026, 11, 14, tzinfo=timezone.utc))
        self.assertEqual([game["commence_time"] for game in payload["games"]],
                         ["2026-11-15T18:00:00+00:00", "2026-11-15T21:25:00+00:00"])

    def test_cfb_preserves_timestamps_without_inventing_date_only_times(self):
        schedules = canonicalize_schedules(pl.DataFrame([
            {"season": 2026, "week": 11, "home_team": "Alpha", "away_team": "Beta",
             "home_score": None, "away_score": None, "home_conference": "SEC",
             "away_conference": "SEC", "start_date": "2026-11-15T19:30:00Z"},
            {"season": 2026, "week": 11, "home_team": "Charlie", "away_team": "Delta",
             "home_score": None, "away_score": None, "home_conference": "SEC",
             "away_conference": "SEC", "start_date": "2026-11-16"},
            {"season": 2026, "week": 11, "home_team": "Echo", "away_team": "Foxtrot",
             "home_score": None, "away_score": None, "home_conference": "SEC",
             "away_conference": "SEC", "start_date": "2026-11-16T00:00:00Z",
             "start_time_tbd": True},
        ]))
        with patch("cfb_data.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 11, 14, tzinfo=timezone.utc)
            games = _current_futures(schedules)["games"]
        by_team = {game["away_team"]: game for game in games}
        self.assertEqual(by_team["Beta"]["commence_time"], "2026-11-15T19:30:00+00:00")
        self.assertIsNone(by_team["Delta"]["commence_time"])
        self.assertIsNone(by_team["Foxtrot"]["commence_time"])
        self.assertEqual(by_team["Beta"]["gameday"], "2026-11-15")

    def test_mbb_keeps_scheduled_placeholder_but_marks_unknown_time(self):
        schedules = pl.DataFrame([{
            "season": 2027, "game_id": 1, "start_date": "2026-11-16T05:00:00Z",
            "home_id": 1, "away_id": 2, "home_display_name": "Alpha",
            "away_display_name": "Beta", "status_type_completed": False,
            "time_valid": False,
        }])
        games = _upcoming_schedule(schedules, {1, 2}, datetime(2026, 11, 14, tzinfo=timezone.utc))["games"]
        self.assertEqual(games[0]["commence_time"], "2026-11-16T05:00:00+00:00")
        self.assertTrue(games[0]["start_time_tbd"])
