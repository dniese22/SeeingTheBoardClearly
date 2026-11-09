import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import polars as pl

from mbb_data import (
    DAYTON_SCHEDULE_SEASON,
    _current_ap_ranks,
    _load_team_metadata,
    _payload,
    _team_scope,
    _upcoming_schedule,
    _write_json,
    _write_metrics_parts,
    export_mbb_data,
    export_mbb_schedule,
)

DAYTON_TEAM_ID = 2168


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
        self.teams = {
            150: {"name": "Duke Blue Devils", "conference": "ACC"},
            2168: {"name": "Dayton Flyers", "conference": "Atlantic 10"},
            400: {"name": "Scheduled Opponent", "conference": "Other Conference"},
            901: {"name": "Another", "conference": "Other Conference"},
            902: {"name": "No Games", "conference": "Other Conference"},
        }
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

    def test_scope_includes_all_division_one_members_even_without_games(self):
        teams_by_season, names = _team_scope(self.teams)

        self.assertEqual(set(teams_by_season), {DAYTON_SCHEDULE_SEASON})
        self.assertEqual(teams_by_season[DAYTON_SCHEDULE_SEASON], set(self.teams))
        self.assertEqual(names[902], "No Games")

    def test_metadata_uses_division_one_memberships_and_conference_names(self):
        groups = pl.DataFrame([
            {"season": 2027, "level": "conference", "group_id": "mbb:acc", "name": "ACC"},
        ])
        memberships = pl.DataFrame([
            {"subdivision_id": "mbb:d1", "team_id_source": "espn", "team_id": "150",
             "team_name": "Duke", "conference_id": "mbb:acc"},
            {"subdivision_id": "mbb:d2", "team_id_source": "espn", "team_id": "999",
             "team_name": "Other", "conference_id": "mbb:acc"},
        ])
        with (
            patch("sportsdataverse.mbb.load_mbb_group_seasons", return_value=groups),
            patch("sportsdataverse.mbb.load_mbb_team_group_seasons", return_value=memberships),
        ):
            self.assertEqual(_load_team_metadata(), {150: {"name": "Duke", "conference": "ACC"}})

    def test_current_ap_ranks_excludes_other_polls_and_unranked_teams(self):
        rankings = pl.DataFrame([
            {"poll_short_name": "AP Poll", "season": 2027, "ranked": True, "rank": 2, "team_id": 150},
            {"poll_short_name": "AP Poll", "season": 2027, "ranked": False, "rank": 26, "team_id": 2168},
            {"poll_short_name": "Coaches Poll", "season": 2027, "ranked": True, "rank": 1, "team_id": 400},
        ])
        with patch("sportsdataverse.mbb.espn_mbb_rankings", return_value=rankings):
            self.assertEqual(_current_ap_ranks(), {150: 2})
            with patch("mbb_data.DAYTON_SCHEDULE_SEASON", 2028):
                with self.assertRaises(RuntimeError):
                    _current_ap_ranks()

    def test_win_and_points_metrics_use_current_season_final_games(self):
        teams_by_season, names = _team_scope(self.teams)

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
        teams_by_season, names = _team_scope(self.teams)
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

    def test_venue_metrics_and_recent_window_use_completed_games(self):
        teams_by_season, names = _team_scope(self.teams)
        odds = {
            "8": {"home_spread": -5, "total_line": 145},
            "9": {"home_spread": -2.5, "total_line": 150},
            "10": {"home_spread": -21, "total_line": 141},
        }
        payload = _payload(self.schedules, teams_by_season, names, odds_by_game=odds)
        dayton = next(row for row in payload["rows"] if row["team_id"] == DAYTON_TEAM_ID)
        self.assertEqual((dayton["home_win_wins"], dayton["away_win_wins"]), (1, 1))
        self.assertEqual((dayton["home_ats_pushes"], dayton["away_ats_wins"]), (1, 1))
        self.assertEqual((dayton["home_over_pushes"], dayton["away_over_losses"]), (1, 1))
        self.assertEqual(dayton["home_ats_line_diff"], 0)
        self.assertEqual(dayton["away_ats_line_diff"], 7.5)
        recent = _payload(self.schedules, teams_by_season, names, last_n=1, odds_by_game=odds)
        dayton_recent = next(row for row in recent["rows"] if row["team_id"] == DAYTON_TEAM_ID)
        self.assertEqual(dayton_recent["home_games"], 1)
        self.assertEqual(dayton_recent["away_games"], 0)
        self.assertIsNone(dayton_recent["away_win_pct"])
        self.assertIsNone(dayton_recent["home_over_pct"])
        self.assertEqual(dayton_recent["home_over_pushes"], 1)

    def test_missing_lines_do_not_count_as_losses(self):
        teams_by_season, names = _team_scope(self.teams)
        payload = _payload(self.schedules, teams_by_season, names)
        duke = next(row for row in payload["rows"] if row["team_id"] == 150)
        self.assertEqual(duke["win_wins"], 1)
        self.assertEqual((duke["over_wins"], duke["over_losses"]), (0, 0))
        self.assertEqual((duke["ats_wins"], duke["ats_losses"]), (0, 0))
        self.assertIsNone(duke["over_pct"])
        self.assertIsNone(duke["ats_pct"])

    def test_opponent_records_use_full_season_and_count_repeat_matchups(self):
        schedules = pl.DataFrame([
            game(DAYTON_SCHEDULE_SEASON, 1, "2026-11-01", 150, "Duke", 2, 80,
                 2168, "Dayton", 3, 70),
            game(DAYTON_SCHEDULE_SEASON, 2, "2026-11-02", 2168, "Dayton", 3, 75,
                 150, "Duke", 2, 65),
            game(DAYTON_SCHEDULE_SEASON, 3, "2026-11-03", 150, "Duke", 2, 85,
                 400, "Scheduled Opponent", 99, 60),
            game(DAYTON_SCHEDULE_SEASON, 4, "2026-11-04", 2168, "Dayton", 3, 90,
                 400, "Scheduled Opponent", 99, 60),
            game(DAYTON_SCHEDULE_SEASON, 5, "2026-11-05", 150, "Duke", 2, 0,
                 2168, "Dayton", 3, 0, completed=False),
        ])
        ids, names = _team_scope(self.teams)
        full = _payload(schedules, ids, names)
        recent = _payload(schedules, ids, names, last_n=2)
        duke = next(row for row in full["rows"] if row["team_id"] == 150)
        duke_recent = next(row for row in recent["rows"] if row["team_id"] == 150)
        self.assertEqual((duke["opponent_wins"], duke["opponent_losses"]), (4, 4))
        self.assertEqual((duke_recent["opponent_wins"], duke_recent["opponent_losses"]), (2, 3))
        missing = next(row for row in full["rows"] if row["team_id"] == 902)
        self.assertIsNone(missing["opponent_wins"])
        self.assertIsNone(missing["opponent_losses"])

    def test_non_division_one_opponent_uses_available_schedule_results(self):
        schedules = pl.DataFrame([
            game(DAYTON_SCHEDULE_SEASON, 1, "2026-11-01", 150, "Duke", 2, 80,
                 999, "Non Division I", 99, 70),
            game(DAYTON_SCHEDULE_SEASON, 2, "2026-11-02", 999, "Non Division I", 99, 90,
                 2168, "Dayton", 3, 70),
        ])
        ids, names = _team_scope(self.teams)
        duke = next(row for row in _payload(schedules, ids, names)["rows"] if row["team_id"] == 150)
        self.assertEqual((duke["opponent_wins"], duke["opponent_losses"]), (1, 1))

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
                export_mbb_data(
                    self.schedules, odds_payload={"history": {}},
                    team_metadata=self.teams, ap_ranks={150: 2},
                )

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
            rows = [row for part in exported["parts"] for row in json.loads(
                (output_dir / "2027" / part).read_text(encoding="utf-8")
            )]
            self.assertEqual(exported["rowCount"], len(rows))
            self.assertTrue(all(row["season"] == DAYTON_SCHEDULE_SEASON for row in rows))
            duke = next(row for row in rows if row["team_id"] == 150)
            self.assertEqual((duke["conference"], duke["ap_rank"]), ("ACC", 2))
            window = json.loads((output_dir / "2027" / "1.json").read_text(encoding="utf-8"))
            window_rows = [row for part in window["parts"] for row in json.loads(
                (output_dir / "2027" / part).read_text(encoding="utf-8")
            )]
            self.assertEqual(next(row for row in window_rows if row["team_id"] == 150)["ap_rank"], 2)

    def test_schedule_exports_all_upcoming_games_and_deduplicates(self):
        source = [
            game(DAYTON_SCHEDULE_SEASON, 10, "2026-11-09", 150, "Duke", 2, 0,
                 2168, "Dayton", 3, 0, completed=False),
            game(DAYTON_SCHEDULE_SEASON, 11, "2026-11-10", 150, "Duke", 2, 0,
                 999, "Non Division I", 99, 0, completed=False),
            game(DAYTON_SCHEDULE_SEASON, 12, "2026-11-06", 150, "Duke", 2, 0,
                 2168, "Dayton", 3, 0, completed=False),
            game(DAYTON_SCHEDULE_SEASON, 13, "2026-11-12", 150, "Duke", 2, 80,
                 2168, "Dayton", 3, 70, completed=True),
            game(DAYTON_SCHEDULE_SEASON, 14, "2026-11-12", 998, "Other", 2, 0,
                 999, "Other Two", 3, 0, completed=False),
        ]
        result = _upcoming_schedule(
            pl.DataFrame([*source, source[0]]),
            {150, 2168},
            datetime(2026, 11, 8, tzinfo=timezone.utc),
        )
        self.assertEqual([item["game_id"] for item in result["games"]], [10, 11])
        self.assertEqual(result["games"][0]["home_team"], "Duke")
        self.assertEqual(result["games"][1]["away_team_id"], 999)

    def test_conflicting_schedule_game_ids_fail(self):
        first = game(DAYTON_SCHEDULE_SEASON, 10, "2026-11-09", 150, "Duke", 2, 0,
                     2168, "Dayton", 3, 0, completed=False)
        second = {**first, "home_display_name": "Different Team"}
        with self.assertRaisesRegex(ValueError, "Conflicting MBB schedule"):
            _upcoming_schedule(
                pl.DataFrame([first, second]), {150, 2168},
                datetime(2026, 11, 8, tzinfo=timezone.utc),
            )

    def test_schedule_only_export_needs_no_odds_or_rankings(self):
        future = game(DAYTON_SCHEDULE_SEASON, 10, "2026-11-09", 150, "Duke", 2, 0,
                      2168, "Dayton", 3, 0, completed=False)
        with tempfile.TemporaryDirectory() as directory:
            with patch("mbb_data.OUTPUT_DIR", Path(directory)):
                export_mbb_schedule(
                    pl.DataFrame([future]), self.teams,
                    datetime(2026, 11, 8, tzinfo=timezone.utc),
                )
            result = json.loads((Path(directory) / "schedule.json").read_text(encoding="utf-8"))
            self.assertEqual(result["source"], "SportsDataverse")
            self.assertEqual([item["game_id"] for item in result["games"]], [10])

    def test_metrics_parts_preserve_rows_and_byte_limit(self):
        payload = {"maxGames": 4, "rows": [
            {"team_name": f"Team {index} \u00e9", "value": index}
            for index in range(20)
        ]}
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            with patch("mbb_data.METRICS_PART_MAX_BYTES", 100):
                files = _write_metrics_parts(folder, "full", payload)
            manifest = json.loads((folder / "full.json").read_text(encoding="utf-8"))
            self.assertGreater(len(manifest["parts"]), 1)
            self.assertEqual(files, {"full.json", *manifest["parts"]})
            self.assertEqual(manifest["rowCount"], len(payload["rows"]))
            self.assertEqual(manifest["maxGames"], 4)
            self.assertEqual(
                [row for name in manifest["parts"] for row in json.loads(
                    (folder / name).read_text(encoding="utf-8")
                )],
                payload["rows"],
            )
            for name in manifest["parts"]:
                self.assertLessEqual((folder / name).stat().st_size, 100)

    def test_metrics_reject_single_oversized_row(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch("mbb_data.METRICS_PART_MAX_BYTES", 20):
                with self.assertRaisesRegex(ValueError, "single MBB row"):
                    _write_metrics_parts(Path(directory), "full", {
                        "maxGames": 1, "rows": [{"name": "a" * 100}],
                    })

    def test_json_export_is_valid_and_respects_the_size_cap(self):
        teams_by_season, names = _team_scope(self.teams)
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
