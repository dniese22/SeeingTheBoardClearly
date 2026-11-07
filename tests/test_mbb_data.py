import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import polars as pl

from mbb_data import (
    DAYTON_SCHEDULE_SEASON,
    DAYTON_TEAM_ID,
    _payload,
    _team_scope,
    _write_json,
    export_mbb_data,
)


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
                game(2024, 1, "2023-11-01", 150, "Duke Blue Devils", 2, 80, 900, "Other", 99, 70),
                game(2025, 2, "2024-11-01", 150, "Duke Blue Devils", 2, 80, 900, "Other", 99, 70),
                game(2025, 3, "2024-11-05", 150, "Duke Blue Devils", 2, 70, 2168, "Dayton Flyers", 3, 75),
                game(
                    DAYTON_SCHEDULE_SEASON,
                    6,
                    "2026-11-07",
                    DAYTON_TEAM_ID,
                    "Dayton Flyers",
                    3,
                    0,
                    400,
                    "Scheduled Opponent",
                    99,
                    0,
                    completed=False,
                ),
                game(
                    DAYTON_SCHEDULE_SEASON,
                    7,
                    "2026-11-08",
                    900,
                    "Other",
                    99,
                    0,
                    901,
                    "Another",
                    99,
                    0,
                    completed=False,
                ),
                game(
                    DAYTON_SCHEDULE_SEASON,
                    8,
                    "2026-11-01",
                    150,
                    "Duke Blue Devils",
                    2,
                    80,
                    900,
                    "Other",
                    99,
                    70,
                ),
                game(
                    DAYTON_SCHEDULE_SEASON,
                    9,
                    "2026-11-05",
                    150,
                    "Duke Blue Devils",
                    2,
                    70,
                    DAYTON_TEAM_ID,
                    "Dayton Flyers",
                    3,
                    75,
                ),
                game(
                    DAYTON_SCHEDULE_SEASON,
                    10,
                    "2026-11-10",
                    DAYTON_TEAM_ID,
                    "Dayton Flyers",
                    3,
                    81,
                    400,
                    "Scheduled Opponent",
                    99,
                    60,
                ),
                game(2028, 11, "2027-11-01", 150, "Duke Blue Devils", 2, 80, 900, "Other", 99, 70),
            ]
        )

    def test_scope_includes_only_2026_27_conferences_and_dayton_opponents(self):
        teams_by_season, _, dayton_ids = _team_scope(self.schedules)

        self.assertEqual(set(teams_by_season), {DAYTON_SCHEDULE_SEASON})
        self.assertEqual(teams_by_season[DAYTON_SCHEDULE_SEASON], {150, 400, DAYTON_TEAM_ID})
        self.assertEqual(dayton_ids, {150, 400, DAYTON_TEAM_ID})

    def test_win_and_points_metrics_use_current_season_final_games(self):
        teams_by_season, names, _ = _team_scope(self.schedules)

        payload = _payload(self.schedules, teams_by_season, names)
        duke = next(row for row in payload["rows"] if row["team_id"] == 150)
        self.assertEqual(duke["season"], DAYTON_SCHEDULE_SEASON)
        self.assertEqual((duke["win_wins"], duke["win_losses"]), (1, 1))
        self.assertAlmostEqual(duke["win_pct"], 0.5)
        self.assertEqual(duke["games"], 2)
        self.assertEqual(duke["avg_points_for"], 75)
        self.assertEqual(duke["avg_points_against"], 72.5)

        recent = _payload(
            self.schedules,
            teams_by_season,
            names,
            last_n=1,
        )
        recent_duke = next(row for row in recent["rows"] if row["team_id"] == 150)
        self.assertEqual((recent_duke["win_wins"], recent_duke["win_losses"]), (0, 1))
        self.assertEqual(recent_duke["games"], 1)

    def test_over_and_ats_metrics_use_captured_lines(self):
        teams_by_season, names, _ = _team_scope(self.schedules)
        odds = {
            "8": {"home_spread": -5, "total_line": 145},
            "9": {"home_spread": -2.5, "total_line": 150},
            "10": {"home_spread": -21, "total_line": 141},
        }

        payload = _payload(
            self.schedules,
            teams_by_season,
            names,
            odds_by_game=odds,
        )
        duke = next(row for row in payload["rows"] if row["team_id"] == 150)
        dayton = next(row for row in payload["rows"] if row["team_id"] == DAYTON_TEAM_ID)
        self.assertEqual((duke["over_wins"], duke["over_losses"]), (1, 1))
        self.assertEqual((duke["ats_wins"], duke["ats_losses"]), (1, 1))
        self.assertAlmostEqual(duke["over_pct"], 0.5)
        self.assertAlmostEqual(duke["ats_pct"], 0.5)
        self.assertEqual(dayton["over_losses"], 1)
        self.assertEqual(dayton["over_pushes"], 1)
        self.assertEqual(dayton["ats_wins"], 1)
        self.assertEqual(dayton["ats_pushes"], 1)

    def test_export_removes_previous_seasons_and_stale_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory) / "mbb"
            for season in (2025, 2026):
                stale = output_dir / str(season) / "full.json"
                stale.parent.mkdir(parents=True, exist_ok=True)
                stale.write_text("{}", encoding="utf-8")
            for folder in ("2027", "all"):
                stale_window = output_dir / folder / "99.json"
                stale_window.parent.mkdir(parents=True, exist_ok=True)
                stale_window.write_text("{}", encoding="utf-8")

            with patch("mbb_data.OUTPUT_DIR", output_dir):
                export_mbb_data(self.schedules, odds_payload={"history": {}})

            self.assertEqual(
                json.loads((output_dir / "seasons.json").read_text(encoding="utf-8")),
                [DAYTON_SCHEDULE_SEASON],
            )
            self.assertEqual(list((output_dir / "2025").glob("*.json")), [])
            self.assertEqual(list((output_dir / "2026").glob("*.json")), [])
            self.assertFalse((output_dir / "2027" / "99.json").exists())
            self.assertFalse((output_dir / "all" / "99.json").exists())
            exported = json.loads(
                (output_dir / "2027" / "full.json").read_text(encoding="utf-8")
            )
            self.assertTrue(all(row["season"] == DAYTON_SCHEDULE_SEASON for row in exported["rows"]))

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
