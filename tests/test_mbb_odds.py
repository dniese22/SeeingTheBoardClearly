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
    _request_page,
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

    @staticmethod
    def market(odd_id, bookmaker_values):
        return {
            "oddID": odd_id,
            "byBookmaker": {"draftkings": bookmaker_values},
        }

    def test_schedule_matching_and_historical_draftkings_closing_lines(self):
        event = {
            "eventID": "odds-event",
            "leagueID": "NCAAB",
            "status": {"startsAt": "2024-11-01T19:00:00Z"},
            "teams": {
                "home": {"names": {"long": "Duke Blue Devils"}},
                "away": {"names": {"long": "Dayton Flyers"}},
            },
            "odds": {
                "points-home-game-sp-home": self.market(
                    "points-home-game-sp-home", {"closeSpread": "-4.5"}
                ),
                "points-all-game-ou-over": self.market(
                    "points-all-game-ou-over", {"closeOverUnder": "150.5"}
                ),
            },
        }
        matched = _match_schedule_game(
            event,
            self.aliases,
            _pair_index([self.game]),
        )

        self.assertEqual(matched["game_id"], 25)
        self.assertEqual(
            _extract_history_lines(event),
            {"home_spread": -4.5, "total_line": 150.5},
        )

    def test_upcoming_lines_include_moneyline_spread_and_total_prices(self):
        event = {
            "eventID": "upcoming",
            "leagueID": "NCAAB",
            "status": {"startsAt": "2026-11-08T19:00:00Z"},
            "teams": {
                "home": {"names": {"long": "Duke Blue Devils"}},
                "away": {"names": {"long": "Dayton Flyers"}},
            },
            "odds": {
                "points-home-game-ml-home": self.market(
                    "points-home-game-ml-home", {"odds": "-180"}
                ),
                "points-away-game-ml-away": self.market(
                    "points-away-game-ml-away", {"odds": "+155"}
                ),
                "points-home-game-sp-home": self.market(
                    "points-home-game-sp-home",
                    {"spread": "-4.5", "odds": "-110"},
                ),
                "points-away-game-sp-away": self.market(
                    "points-away-game-sp-away",
                    {"spread": "+4.5", "odds": "-110"},
                ),
                "points-all-game-ou-over": self.market(
                    "points-all-game-ou-over",
                    {"overUnder": "150.5", "odds": "-115"},
                ),
                "points-all-game-ou-under": self.market(
                    "points-all-game-ou-under",
                    {"overUnder": "150.5", "odds": "-105"},
                ),
            },
        }
        game = {
            "game_id": 26,
            "season": 2027,
            "away_display_name": "Dayton Flyers",
            "home_display_name": "Duke Blue Devils",
        }

        lines = _extract_future_lines(event, game)

        self.assertEqual(lines["away_moneyline"], "+155")
        self.assertEqual(lines["home_moneyline"], "-180")
        self.assertEqual(lines["away_spread"], 4.5)
        self.assertEqual(lines["home_spread"], -4.5)
        self.assertEqual(lines["total_line"], 150.5)
        self.assertEqual(lines["under_odds"], "-105")

    def test_unauthorized_response_does_not_expose_api_key(self):
        class UnauthorizedResponse:
            status_code = 401

        class FakeSession:
            def get(self, url, headers, params, timeout):
                return UnauthorizedResponse()

        with self.assertRaisesRegex(RuntimeError, r"rejected SPORTSGAMEODDS_API_KEY"):
            _request_page(
                FakeSession(),
                {"leagueID": "NCAAB"},
                "do-not-log-this-key",
            )

    def test_forbidden_response_explains_historical_plan_requirement(self):
        class ForbiddenResponse:
            status_code = 403

        class FakeSession:
            def get(self, url, headers, params, timeout):
                return ForbiddenResponse()

        with self.assertRaisesRegex(RuntimeError, r"Pro plan or higher"):
            _request_page(FakeSession(), {"leagueID": "NCAAB"}, "test-key")

    def test_refresh_paginates_historical_data_and_exports_upcoming(self):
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
        historical_event = {
            "eventID": "historical",
            "leagueID": "NCAAB",
            "status": {"startsAt": "2024-11-01T19:00:00Z"},
            "teams": {
                "home": {"names": {"long": "Duke Blue Devils"}},
                "away": {"names": {"long": "Dayton Flyers"}},
            },
            "odds": {
                "points-home-game-sp-home": self.market(
                    "points-home-game-sp-home", {"closeSpread": "-4.5"}
                ),
                "points-all-game-ou-over": self.market(
                    "points-all-game-ou-over", {"closeOverUnder": "150.5"}
                ),
            },
        }
        unrelated_event = {
            **historical_event,
            "eventID": "unrelated",
            "teams": {
                "home": {"names": {"long": "Unknown Home Team"}},
                "away": {"names": {"long": "Unknown Away Team"}},
            },
        }
        upcoming_event = {
            "eventID": "upcoming",
            "leagueID": "NCAAB",
            "status": {"startsAt": "2026-11-08T19:00:00Z"},
            "teams": {
                "home": {"names": {"long": "Dayton Flyers"}},
                "away": {"names": {"long": "Duke Blue Devils"}},
            },
            "odds": {
                "points-home-game-ml-home": self.market(
                    "points-home-game-ml-home", {"odds": "+155"}
                ),
                "points-away-game-ml-away": self.market(
                    "points-away-game-ml-away", {"odds": "-180"}
                ),
            },
        }

        class FakeResponse:
            status_code = 200

            def __init__(self, value):
                self.value = value

            def raise_for_status(self):
                pass

            def json(self):
                return self.value

        class FakeSession:
            def __init__(self):
                self.calls = []

            def get(self, url, headers, params, timeout):
                self.calls.append((url, headers, params, timeout))
                if params.get("finalized") == "true":
                    if params.get("cursor") == "history-cursor":
                        return FakeResponse({"success": True, "data": [historical_event]})
                    return FakeResponse(
                        {
                            "success": True,
                            "data": [unrelated_event],
                            "nextCursor": "history-cursor",
                        }
                    )
                return FakeResponse({"success": True, "data": [upcoming_event]})

        with TemporaryDirectory() as directory:
            client = FakeSession()
            with patch("mbb_odds.ODDS_PATH", Path(directory) / "odds.json"):
                history, futures = refresh_odds(
                    "test-key",
                    schedules=schedules,
                    now=datetime(2026, 11, 7, tzinfo=timezone.utc),
                    session=client,
                )

        self.assertEqual(len(client.calls), 3)
        historical_params = client.calls[0][2]
        self.assertEqual(historical_params["leagueID"], "NCAAB")
        self.assertEqual(historical_params["bookmakerID"], "draftkings")
        self.assertEqual(historical_params["includeOpenCloseOdds"], "true")
        self.assertEqual(client.calls[1][2]["cursor"], "history-cursor")
        self.assertEqual(history["history"]["25"]["home_spread"], -4.5)
        self.assertIn("25", history["attempted"])
        self.assertEqual(futures["games"][0]["game_id"], 27)
        self.assertEqual(futures["games"][0]["away_moneyline"], "-180")
        self.assertEqual(futures["games"][0]["home_moneyline"], "+155")

    def test_empty_historical_page_clears_cursor_and_marks_games_unavailable(self):
        future_game = {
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
            [self.schedules, pl.DataFrame([future_game])],
            how="diagonal",
        )

        class EmptyResponse:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return {
                    "success": True,
                    "data": [],
                    "nextCursor": "empty-page-cursor",
                }

        class FakeSession:
            def get(self, url, headers, params, timeout):
                return EmptyResponse()

        with TemporaryDirectory() as directory:
            with patch("mbb_odds.ODDS_PATH", Path(directory) / "odds.json"):
                history, _ = refresh_odds(
                    "test-key",
                    schedules=schedules,
                    now=datetime(2024, 12, 1, tzinfo=timezone.utc),
                    session=FakeSession(),
                )

        self.assertEqual(history["history"]["25"]["status"], "unavailable")
        self.assertIn("25", history["attempted"])
        self.assertEqual(history["cursors"], {})
        self.assertEqual(history["ranges"], {})

    def test_historical_request_limit_rejects_invalid_values(self):
        with self.assertRaisesRegex(ValueError, "non-negative integer"):
            refresh_odds(
                "key",
                now=datetime(2026, 1, 1, tzinfo=timezone.utc),
                max_historical_pages=-1,
            )


if __name__ == "__main__":
    unittest.main()
