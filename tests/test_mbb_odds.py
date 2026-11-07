import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import polars as pl

from mbb_odds import (
    _extract_future_lines,
    _extract_history_lines,
    _match_schedule_game,
    _pair_index,
    _request_json,
    _team_aliases,
    refresh_odds,
)


class MbbOddsTests(unittest.TestCase):
    def setUp(self):
        self.schedules = pl.DataFrame(
            [
                {
                    "season": 2025,
                    "game_id": 25,
                    "start_date": "2024-11-01T19:00:00Z",
                    "game_date": "2024-11-01",
                    "home_id": 150,
                    "home_display_name": "Duke Blue Devils",
                    "home_conference_id": 2,
                    "home_score": 80,
                    "away_id": 2168,
                    "away_display_name": "Dayton Flyers",
                    "away_conference_id": 3,
                    "away_score": 75,
                    "status_type_completed": True,
                }
            ]
        )
        self.aliases = _team_aliases(self.schedules)
        self.game = self.schedules.to_dicts()[0]

    def test_schedule_matching_and_historical_draftkings_lines(self):
        event = {
            "id": "odds-event",
            "commence_time": "2024-11-01T19:00:00Z",
            "home_team": "Duke Blue Devils",
            "away_team": "Dayton Flyers",
            "bookmakers": [
                {
                    "key": "draftkings",
                    "markets": [
                        {
                            "key": "spreads",
                            "outcomes": [
                                {"name": "Duke Blue Devils", "point": -4.5},
                                {"name": "Dayton Flyers", "point": 4.5},
                            ],
                        },
                        {
                            "key": "totals",
                            "outcomes": [
                                {"name": "Over", "point": 150.5},
                                {"name": "Under", "point": 150.5},
                            ],
                        },
                    ],
                }
            ],
        }
        matched = _match_schedule_game(
            event,
            self.aliases,
            _pair_index([self.game]),
        )

        self.assertEqual(matched["game_id"], 25)
        self.assertEqual(
            _extract_history_lines(event, self.aliases),
            {"home_spread": -4.5, "total_line": 150.5},
        )

    def test_upcoming_lines_include_moneyline_spread_and_total_prices(self):
        event = {
            "commence_time": "2026-11-01T19:00:00Z",
            "home_team": "Duke Blue Devils",
            "away_team": "Dayton Flyers",
            "bookmakers": [
                {
                    "key": "draftkings",
                    "markets": [
                        {
                            "key": "h2h",
                            "outcomes": [
                                {"name": "Duke Blue Devils", "price": -180},
                                {"name": "Dayton Flyers", "price": 155},
                            ],
                        },
                        {
                            "key": "spreads",
                            "outcomes": [
                                {
                                    "name": "Duke Blue Devils",
                                    "point": -4.5,
                                    "price": -110,
                                },
                                {
                                    "name": "Dayton Flyers",
                                    "point": 4.5,
                                    "price": -110,
                                },
                            ],
                        },
                        {
                            "key": "totals",
                            "outcomes": [
                                {"name": "Over", "point": 150.5, "price": -115},
                                {"name": "Under", "point": 150.5, "price": -105},
                            ],
                        },
                    ],
                }
            ],
        }
        game = {
            "game_id": 26,
            "season": 2027,
            "away_display_name": "Dayton Flyers",
            "home_display_name": "Duke Blue Devils",
        }

        lines = _extract_future_lines(event, game, self.aliases)

        self.assertEqual(lines["away_moneyline"], "+155")
        self.assertEqual(lines["home_moneyline"], "-180")
        self.assertEqual(lines["away_spread"], 4.5)
        self.assertEqual(lines["home_spread"], -4.5)
        self.assertEqual(lines["total_line"], 150.5)
        self.assertEqual(lines["under_odds"], "-105")

    def test_historical_request_limit_rejects_invalid_values(self):
        with self.assertRaisesRegex(ValueError, "non-negative integer"):
            refresh_odds(
                "key",
                now=datetime(2026, 1, 1, tzinfo=timezone.utc),
                max_historical_snapshots=-1,
            )

    def test_unauthorized_response_gives_safe_key_troubleshooting(self):
        class UnauthorizedResponse:
            ok = False
            status_code = 401

        class FakeSession:
            def get(self, url, params, timeout):
                return UnauthorizedResponse()

        with self.assertRaisesRegex(
            RuntimeError,
            r"rejected ODDS_API_KEY \(HTTP 401\).*active API key",
        ) as error:
            _request_json(FakeSession(), "/test", {}, "do-not-log-this-key")

        self.assertNotIn("do-not-log-this-key", str(error.exception))

    def test_refresh_matches_historical_and_upcoming_events(self):
        upcoming_game = {
            **self.game,
            "season": 2027,
            "game_id": 27,
            "start_date": "2026-11-08T19:00:00Z",
            "game_date": "2026-11-08",
            "home_id": 2168,
            "home_display_name": "Dayton Flyers",
            "home_conference_id": 3,
            "away_id": 150,
            "away_display_name": "Duke Blue Devils",
            "away_conference_id": 2,
            "home_score": 0,
            "away_score": 0,
            "status_type_completed": False,
        }
        schedules = pl.concat(
            [self.schedules, pl.DataFrame([upcoming_game])],
            how="diagonal",
        )
        markets = [
            {
                "key": "h2h",
                "outcomes": [
                    {"name": "Dayton Flyers", "price": 155},
                    {"name": "Duke Blue Devils", "price": -180},
                ],
            },
            {
                "key": "spreads",
                "outcomes": [
                    {"name": "Dayton Flyers", "point": 4.5, "price": -110},
                    {"name": "Duke Blue Devils", "point": -4.5, "price": -110},
                ],
            },
            {
                "key": "totals",
                "outcomes": [
                    {"name": "Over", "point": 150.5, "price": -115},
                    {"name": "Under", "point": 150.5, "price": -105},
                ],
            },
        ]
        historical_event = {
            "id": "historical",
            "commence_time": "2024-11-01T19:00:00Z",
            "home_team": "Duke Blue Devils",
            "away_team": "Dayton Flyers",
            "bookmakers": [
                {
                    "key": "draftkings",
                    "markets": [
                        {
                            "key": "spreads",
                            "outcomes": [
                                {"name": "Duke Blue Devils", "point": -4.5}
                            ],
                        },
                        {
                            "key": "totals",
                            "outcomes": [{"name": "Over", "point": 150.5}],
                        },
                    ],
                }
            ],
        }
        upcoming_event = {
            "id": "upcoming",
            "commence_time": "2026-11-08T19:00:00Z",
            "home_team": "Dayton Flyers",
            "away_team": "Duke Blue Devils",
            "bookmakers": [{"key": "draftkings", "markets": markets}],
        }

        class FakeResponse:
            ok = True
            status_code = 200

            def __init__(self, value):
                self.value = value

            def json(self):
                return self.value

        class FakeSession:
            def __init__(self):
                self.calls = []

            def get(self, url, params, timeout):
                self.calls.append((url, params, timeout))
                if "/historical/" in url:
                    return FakeResponse({"data": [historical_event]})
                return FakeResponse([upcoming_event])

        with TemporaryDirectory() as directory:
            client = FakeSession()
            with patch("mbb_odds.ODDS_PATH", Path(directory) / "odds.json"):
                history, futures = refresh_odds(
                    "test-key",
                    schedules=schedules,
                    now=datetime(2026, 11, 7, tzinfo=timezone.utc),
                    session=client,
                )

        self.assertEqual(len(client.calls), 2)
        self.assertEqual(history["history"]["25"]["home_spread"], -4.5)
        self.assertIn("25", history["attempted"])
        self.assertEqual(futures["games"][0]["game_id"], 27)
        self.assertEqual(futures["games"][0]["away_moneyline"], "-180")
        self.assertEqual(futures["games"][0]["home_moneyline"], "+155")


if __name__ == "__main__":
    unittest.main()
