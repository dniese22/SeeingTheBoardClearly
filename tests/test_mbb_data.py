import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import polars as pl

from mbb_data import DAYTON_TEAM_ID, _payload, _team_scope, _write_json


def game(
    season,
    game_id,
    date,
    home_id,
    home_name,
    home_conference,
    home_score,
    away_id,
    away_name,
    away_conference,
    away_score,
    completed=True,
):
    return {
        "season": season,
        "game_id": game_id,
        "game_date": date,
        "start_date": f"{date}T19:00:00Z",
        "home_id": home_id,
        "home_display_name": home_name,
        "home_conference_id": home_conference,
        "home_score": home_score,
        "away_id": away_id,
        "away_display_name": away_name,
        "away_conference_id": away_conference,
        "away_score": away_score,
        "status_type_completed": completed,
    }


class MbbDataTests(unittest.TestCase):
    def setUp(self):
        self.schedules = pl.DataFrame(
            [
                game(2024, 1, "2024-11-01", 150, "Duke Blue Devils", 2, 80, 900, "Other", 99, 70),
                game(2025, 2, "2024-11-01", 150, "Duke Blue Devils", 2, 80, 900, "Other", 99, 70),
                game(2025, 3, "2024-11-05", 150, "Duke Blue Devils", 2, 70, 2168, "Dayton Flyers", 3, 75),
                game(2025, 4, "2024-11-10", 2168, "Dayton Flyers", 3, 81, 400, "Scheduled Opponent", 99, 60),
                game(
                    2025,
                    5,
                    "2024-11-20",
                    150,
                    "Duke Blue Devils",
                    2,
                    88,
                    400,
                    "Scheduled Opponent",
                    99,
                    80,
                    completed=False,
                ),
                game(2027, 6, "2026-11-07", DAYTON_TEAM_ID, "Dayton Flyers", 3, 0, 400, "Scheduled Opponent", 99, 0, completed=False),
                game(2027, 7, "2026-11-10", 900, "Other", 99, 0, 901, "Another", 99, 0, completed=False),
            ]
        )

    def test_scope_uses_conferences_and_dayton_2026_27_opponents(self):
        teams_by_season, _, dayton_ids = _team_scope(self.schedules)

        self.assertIn(400, dayton_ids)
        self.assertIn(DAYTON_TEAM_ID, dayton_ids)
        self.assertEqual(teams_by_season[2025], {150, DAYTON_TEAM_ID, 400})
        self.assertEqual(teams_by_season[2027], {DAYTON_TEAM_ID, 400})
        self.assertNotIn(900, teams_by_season[2025])
        self.assertNotIn(2024, teams_by_season)

    def test_metrics_use_final_games_and_recent_game_windows(self):
        teams_by_season, names, _ = _team_scope(self.schedules)

        payload = _payload(self.schedules, teams_by_season, names)
        duke = next(
            row for row in payload["rows"]
            if row["season"] == 2025 and row["team_id"] == 150
        )
        self.assertEqual((duke["win_wins"], duke["win_losses"]), (1, 1))
        self.assertAlmostEqual(duke["win_pct"], 0.5)
        self.assertEqual(duke["games"], 2)
        self.assertEqual(duke["avg_points_for"], 75)
        self.assertEqual(duke["avg_points_against"], 72.5)

        recent = _payload(self.schedules, teams_by_season, names, last_n=1)
        recent_duke = next(
            row for row in recent["rows"]
            if row["season"] == 2025 and row["team_id"] == 150
        )
        self.assertEqual((recent_duke["win_wins"], recent_duke["win_losses"]), (0, 1))
        self.assertEqual(recent_duke["games"], 1)

    def test_betting_metrics_use_home_spread_and_exclude_pushes(self):
        teams_by_season, names, _ = _team_scope(self.schedules)
        odds = {
            "2": {"home_spread": -5, "total_line": 145},
            "3": {"home_spread": -2.5, "total_line": 150},
            "4": {"home_spread": -21, "total_line": 141},
        }

        payload = _payload(
            self.schedules,
            teams_by_season,
            names,
            odds_by_game=odds,
        )
        duke = next(
            row for row in payload["rows"]
            if row["season"] == 2025 and row["team_id"] == 150
        )
        dayton = next(
            row for row in payload["rows"]
            if row["season"] == 2025 and row["team_id"] == DAYTON_TEAM_ID
        )
        self.assertEqual((duke["over_wins"], duke["over_losses"]), (1, 1))
        self.assertEqual((duke["ats_wins"], duke["ats_losses"]), (1, 1))
        self.assertAlmostEqual(duke["over_pct"], 0.5)
        self.assertAlmostEqual(duke["ats_pct"], 0.5)
        self.assertEqual(dayton["over_pushes"], 1)
        self.assertEqual(dayton["ats_pushes"], 1)
        self.assertEqual((dayton["over_wins"], dayton["over_losses"]), (0, 1))
        self.assertEqual((dayton["ats_wins"], dayton["ats_losses"]), (1, 0))
        self.assertAlmostEqual(dayton["over_pct"], 0.0)
        self.assertAlmostEqual(dayton["ats_pct"], 1.0)

    def test_json_export_is_valid_and_respects_the_size_cap(self):
        teams_by_season, names, _ = _team_scope(self.schedules)
        payload = _payload(self.schedules, teams_by_season, names)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mbb.json"
            _write_json(path, payload)
            self.assertIn('"rows"', path.read_text(encoding="utf-8"))

    def test_json_export_rejects_files_over_the_size_cap(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mbb.json"
            with patch("mbb_data.MAX_JSON_BYTES", 1):
                with self.assertRaisesRegex(ValueError, "exceeds"):
                    _write_json(path, {"rows": []})


if __name__ == "__main__":
    unittest.main()
