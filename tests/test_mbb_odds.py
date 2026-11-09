import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import polars as pl

from mbb_odds import (
    UPCOMING_LOOKAHEAD,
    _extract_future_lines,
    _match_schedule_game,
    _pair_index,
    _PacedRequester,
    _request_page,
    _team_aliases,
    refresh_and_export,
    refresh_odds,
)


NOW = datetime(2026, 11, 7, 12, tzinfo=timezone.utc)


def schedule_game(
    season,
    game_id,
    start,
    home_id,
    home_name,
    away_id,
    away_name,
    *,
    completed,
    home_score=0,
    away_score=0,
):
    return {
        "season": season,
        "game_id": game_id,
        "start_date": start,
        "game_date": start[:10],
        "home_id": home_id,
        "home_display_name": home_name,
        "home_conference_id": 3 if home_id == 2168 else 2,
        "home_score": home_score,
        "away_id": away_id,
        "away_display_name": away_name,
        "away_conference_id": 2 if away_id == 150 else 3,
        "away_score": away_score,
        "status_type_completed": completed,
    }


class MbbOddsTests(unittest.TestCase):
    def setUp(self):
        scope_patcher = patch("mbb_odds.dayton_only", return_value=False)
        scope_patcher.start()
        self.addCleanup(scope_patcher.stop)
        metadata = {
            150: {"name": "Duke Blue Devils", "conference": "ACC"},
            2168: {"name": "Dayton Flyers", "conference": "Atlantic 10"},
        }
        patcher = patch("mbb_odds._load_team_metadata", return_value=metadata)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.completed_game = schedule_game(
            2027,
            25,
            "2026-11-01T19:00:00Z",
            150,
            "Duke Blue Devils",
            2168,
            "Dayton Flyers",
            completed=True,
            home_score=80,
            away_score=75,
        )
        self.upcoming_game = schedule_game(
            2027,
            26,
            "2026-11-07T19:00:00Z",
            2168,
            "Dayton Flyers",
            150,
            "Duke Blue Devils",
            completed=False,
        )
        self.old_game = schedule_game(
            2025,
            24,
            "2024-11-01T19:00:00Z",
            150,
            "Duke Blue Devils",
            2168,
            "Dayton Flyers",
            completed=True,
            home_score=80,
            away_score=75,
        )
        self.schedules = pl.DataFrame(
            [self.old_game, self.completed_game, self.upcoming_game]
        )
        self.aliases = _team_aliases(self.schedules)
        self.scoped_games = [self.completed_game, self.upcoming_game]
        self.pair_index = _pair_index(self.scoped_games)

    @staticmethod
    def market(odd_id, bookmaker_values):
        return {
            "oddID": odd_id,
            "byBookmaker": {"draftkings": bookmaker_values},
        }

    def upcoming_event(self):
        return {
            "eventID": "upcoming",
            "leagueID": "NCAAB",
            "status": {"startsAt": self.upcoming_game["start_date"]},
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
                "points-home-game-sp-home": self.market(
                    "points-home-game-sp-home",
                    {"spread": "+4.5", "odds": "-110"},
                ),
                "points-away-game-sp-away": self.market(
                    "points-away-game-sp-away",
                    {"spread": "-4.5", "odds": "-110"},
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

    def test_schedule_matching_and_future_draftkings_lines(self):
        event = self.upcoming_event()
        matched = _match_schedule_game(event, self.aliases, self.pair_index)

        self.assertEqual(matched["game_id"], 26)
        lines = _extract_future_lines(event, matched)
        self.assertEqual(lines["away_moneyline"], "-180")
        self.assertEqual(lines["home_moneyline"], "+155")
        self.assertEqual(lines["away_spread"], -4.5)
        self.assertEqual(lines["home_spread"], 4.5)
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

    def test_forbidden_response_explains_subscription_access(self):
        class ForbiddenResponse:
            status_code = 403

        class FakeSession:
            def get(self, url, headers, params, timeout):
                return ForbiddenResponse()

        with self.assertRaisesRegex(RuntimeError, r"NCAA Basketball"):
            _request_page(FakeSession(), {"leagueID": "NCAAB"}, "test-key")

    def test_rate_limit_response_explains_free_tier_limit(self):
        class RateLimitedResponse:
            status_code = 429
            headers = {"Retry-After": "17"}

        class FakeSession:
            def get(self, url, headers, params, timeout):
                return RateLimitedResponse()

        with self.assertRaisesRegex(RuntimeError, r"10 requests per minute.*17 seconds"):
            _request_page(FakeSession(), {"leagueID": "NCAAB"}, "test-key")

    def test_requester_waits_between_api_requests(self):
        with (
            patch("mbb_odds.MIN_REQUEST_INTERVAL_SECONDS", 6.1),
            patch("mbb_odds.time.monotonic", side_effect=[0, 4, 7]),
            patch("mbb_odds.time.sleep") as sleep,
            patch("mbb_odds._request_page", return_value=([], None)) as request,
        ):
            requester = _PacedRequester(object(), "test-key")
            requester.get_page({"page": 1})
            requester.get_page({"page": 2})

        self.assertAlmostEqual(sleep.call_args.args[0], 2.1)
        self.assertEqual(request.call_count, 2)

    def test_refresh_captures_only_near_term_current_season_odds(self):
        class FakeResponse:
            status_code = 200

            def raise_for_status(self):
                pass

            def json(self):
                return {"success": True, "data": [self_event]}

        self_event = self.upcoming_event()

        class FakeSession:
            def __init__(self):
                self.calls = []

            def get(self, url, headers, params, timeout):
                self.calls.append((url, headers, params, timeout))
                return FakeResponse()

        client = FakeSession()
        with TemporaryDirectory() as directory:
            with (
                patch("mbb_odds.ODDS_PATH", Path(directory) / "odds.json"),
                patch("mbb_odds.MIN_REQUEST_INTERVAL_SECONDS", 0),
            ):
                history, futures = refresh_odds(
                    "test-key",
                    schedules=self.schedules,
                    now=NOW,
                    session=client,
                )

        self.assertEqual(len(client.calls), 1)
        params = client.calls[0][2]
        self.assertEqual(params["leagueID"], "NCAAB")
        self.assertEqual(params["bookmakerID"], "draftkings")
        self.assertNotIn("finalized", params)
        self.assertEqual(params["includeOpenCloseOdds"], "false")
        self.assertEqual(
            datetime.fromisoformat(params["startsBefore"].replace("Z", "+00:00")),
            datetime.fromisoformat(self.upcoming_game["start_date"].replace("Z", "+00:00"))
            + timedelta(seconds=1),
        )
        self.assertNotIn("24", history["history"])
        self.assertEqual(history["history"]["26"]["home_spread"], 4.5)
        self.assertEqual(history["history"]["26"]["total_line"], 150.5)
        self.assertEqual(history["history"]["26"]["status"], "captured")
        self.assertEqual(futures["games"][0]["game_id"], 26)
        self.assertEqual(futures["games"][0]["home_team_id"], 2168)
        self.assertEqual(futures["games"][0]["away_team_id"], 150)

    def test_completed_game_keeps_lines_captured_before_tipoff(self):
        finished_game = {
            **self.upcoming_game,
            "status_type_completed": True,
            "home_score": 79,
            "away_score": 74,
        }
        finished_schedules = pl.DataFrame([self.completed_game, finished_game])

        class UnexpectedRequestSession:
            def get(self, url, headers, params, timeout):
                raise AssertionError("No API request is needed after the game ends.")

        with TemporaryDirectory() as directory:
            cache_path = Path(directory) / "odds.json"
            cache_path.write_text(
                json.dumps(
                    {
                        "source": "SportsGameOdds",
                        "history": {
                            "26": {
                                "season": 2027,
                                "home_spread": 4.5,
                                "total_line": 150.5,
                                "status": "captured",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            with patch("mbb_odds.ODDS_PATH", cache_path):
                history, futures = refresh_odds(
                    "test-key",
                    schedules=finished_schedules,
                    now=datetime(2026, 11, 9, tzinfo=timezone.utc),
                    session=UnexpectedRequestSession(),
                )

        self.assertEqual(history["history"]["26"]["home_spread"], 4.5)
        self.assertEqual(history["history"]["26"]["total_line"], 150.5)
        self.assertEqual(futures["games"], [])

    def test_score_metrics_export_without_an_odds_api_key(self):
        cached_line = {
            "season": 2027,
            "home_spread": 4.5,
            "total_line": 150.5,
            "status": "captured",
        }
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with (
                patch("mbb_odds.ODDS_PATH", root / "odds.json"),
                patch("mbb_odds.FUTURES_PATH", root / "futures.json"),
                patch("mbb_odds._load_schedules", return_value=self.schedules),
                patch(
                    "mbb_odds._read_cache",
                    return_value={"source": "SportsGameOdds", "history": {"25": cached_line}},
                ),
                patch("mbb_odds.export_mbb_data") as export_data,
                patch.dict("os.environ", {"SPORTSGAMEODDS_API_KEY": ""}),
            ):
                refresh_and_export()

            self.assertEqual(
                json.loads((root / "odds.json").read_text(encoding="utf-8"))["history"][
                    "25"
                ],
                cached_line,
            )
            self.assertEqual(
                json.loads((root / "futures.json").read_text(encoding="utf-8"))["games"],
                [],
            )
            self.assertEqual(
                export_data.call_args.kwargs["odds_payload"]["history"]["25"],
                cached_line,
            )


if __name__ == "__main__":
    unittest.main()
