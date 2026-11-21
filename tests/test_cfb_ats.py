import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import polars as pl

from cfb_data import (
    _prediction_scoring_rows,
    canonicalize_schedules,
    export_cfb_data,
)
from data_logic import compute_opponent_records, compute_team_metrics


class CfbAtsTests(unittest.TestCase):
    def test_prediction_scoring_includes_teams_without_betting_lines(self):
        schedules = canonicalize_schedules(pl.DataFrame([
            {
                "season": 2026,
                "home_team": "Team A",
                "away_team": "Team B",
                "home_score": 21,
                "away_score": 7,
            },
            {
                "season": 2026,
                "home_team": "Team C",
                "away_team": "Team A",
                "home_score": 20,
                "away_score": 30,
            },
        ]))

        rows = _prediction_scoring_rows(schedules, 2026)
        by_team = {row["team"]: row for row in rows}

        self.assertEqual(set(by_team), {"Team A", "Team B", "Team C"})
        self.assertEqual(by_team["Team A"]["games"], 2)
        self.assertEqual(by_team["Team A"]["avg_points_for"], 25.5)
        self.assertEqual(by_team["Team A"]["avg_points_against"], 13.5)
        self.assertEqual(by_team["Team A"]["point_diff"], 12)

    def test_export_excludes_pre_2023_seasons_from_all_history(self):
        schedules = canonicalize_schedules(pl.DataFrame([
            {
                "season": season, "week": 1, "home_team": "Georgia",
                "away_team": "Auburn", "home_score": 30, "away_score": 20,
                "spread_line": 3.5, "total_line": 42.5,
                "home_conference": "SEC", "away_conference": "SEC",
            }
            for season in (2022, 2023, 2024)
        ]))
        with TemporaryDirectory() as directory:
            output = Path(directory)
            with (
                patch("cfb_data.OUTPUT_DIR", output),
                patch("cfb_data._current_ap_ranks", return_value={}),
                patch("cfb_data._load_schedules", return_value=schedules) as load,
            ):
                export_cfb_data()
            requested = load.call_args.args[0]
            self.assertEqual(requested[0], 2023)
            self.assertNotIn(2022, requested)
            seasons = json.loads((output / "seasons.json").read_text(encoding="utf-8"))
            self.assertIn(2023, seasons)
            self.assertNotIn(2022, seasons)
            for path in (output / "all").glob("*.json"):
                payload = json.loads(path.read_text(encoding="utf-8"))
                self.assertTrue(all(row["season"] >= 2023 for row in payload["rows"]))
            self.assertFalse((output / "2022").exists())

    def test_existing_canonical_spread_line_is_not_reversed(self):
        schedules = pl.DataFrame(
            [
                {
                    "season": 2026,
                    "home_team": "Georgia",
                    "away_team": "Oklahoma",
                    "home_score": 41,
                    "away_score": 13,
                    "spread_line": 11.5,
                }
            ]
        )

        normalized = canonicalize_schedules(schedules)

        self.assertEqual(normalized["spread_line"][0], 11.5)

    def test_home_team_handicap_sign_produces_correct_ats_record(self):
        schedules = pl.DataFrame(
            [
                {
                    "season": 2026,
                    "week": 1,
                    "home_team": "Georgia",
                    "away_team": "Oklahoma",
                    "home_points": 41,
                    "away_points": 13,
                    "home_team_spread": -11.5,
                    "over_under": 54.5,
                },
                {
                    "season": 2026,
                    "week": 2,
                    "home_team": "Georgia",
                    "away_team": "Auburn",
                    "home_points": 24,
                    "away_points": 27,
                    "home_team_spread": -19.5,
                    "over_under": 49.5,
                },
                {
                    "season": 2026,
                    "week": 3,
                    "home_team": "Alabama",
                    "away_team": "Georgia",
                    "home_points": 17,
                    "away_points": 20,
                    "home_team_spread": -2.5,
                    "over_under": 45.5,
                },
            ]
        )

        normalized = canonicalize_schedules(schedules)
        metrics, _ = compute_team_metrics(normalized)
        georgia = metrics.filter(pl.col("team") == "Georgia").row(
            0, named=True
        )

        self.assertEqual(georgia["ats_wins"], 2)
        self.assertEqual(georgia["ats_losses"], 1)
        self.assertEqual(georgia["ats_pct"], 2 / 3)

    def test_opponent_record_uses_recent_opponents_and_full_season_records(self):
        schedules = pl.DataFrame(
            [
                {
                    "season": 2026,
                    "week": 1,
                    "home_team": "A",
                    "away_team": "B",
                    "home_points": 14,
                    "away_points": 7,
                    "home_team_spread": -3.5,
                    "over_under": 42.5,
                },
                {
                    "season": 2026,
                    "week": 2,
                    "home_team": "A",
                    "away_team": "C",
                    "home_points": 21,
                    "away_points": 10,
                    "home_team_spread": -4.5,
                    "over_under": 45.5,
                },
                {
                    "season": 2026,
                    "week": 3,
                    "home_team": "B",
                    "away_team": "C",
                    "home_points": 17,
                    "away_points": 14,
                    "home_team_spread": -2.5,
                    "over_under": 40.5,
                },
                {
                    "season": 2026,
                    "week": 4,
                    "home_team": "B",
                    "away_team": "D",
                    "home_points": 24,
                    "away_points": 7,
                },
            ]
        )

        normalized = canonicalize_schedules(schedules)
        full_metrics, _ = compute_team_metrics(normalized)
        recent_metrics, _ = compute_team_metrics(normalized, last_n=1)
        team_a_full = full_metrics.filter(pl.col("team") == "A").row(
            0, named=True
        )
        team_a_recent = recent_metrics.filter(pl.col("team") == "A").row(
            0, named=True
        )
        overall_opponent_records = compute_opponent_records(normalized)
        team_a_overall = overall_opponent_records.filter(
            pl.col("team") == "A"
        ).row(0, named=True)

        self.assertEqual(
            (team_a_full["opponent_wins"], team_a_full["opponent_losses"]),
            (2, 3),
        )
        self.assertEqual(
            (
                team_a_overall["opponent_wins"],
                team_a_overall["opponent_losses"],
            ),
            (2, 3),
        )
        self.assertEqual(
            (team_a_recent["opponent_wins"], team_a_recent["opponent_losses"]),
            (0, 2),
        )


if __name__ == "__main__":
    unittest.main()
