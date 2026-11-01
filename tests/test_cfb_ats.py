import unittest

import polars as pl

from cfb_data import canonicalize_schedules
from data_logic import compute_team_metrics


class CfbAtsTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
