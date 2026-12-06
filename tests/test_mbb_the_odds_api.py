import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import polars as pl
import requests

from betting_budget import BudgetExceeded
from mbb_data import _payload, _team_scope
from mbb_the_odds_api import (
    DailyFeaturedLimit, _extract_team_totals, _request_odds, _update_team_totals, main, refresh_odds,
)
from test_mbb_odds import schedule_game


NOW = datetime(2026, 11, 7, 12, tzinfo=timezone.utc)


def event():
    return {
        "id": "oddsevent",
        "commence_time": "2026-11-07T19:00:00Z",
        "home_team": "Dayton Flyers",
        "away_team": "Duke Blue Devils",
        "bookmakers": [{
            "key": "draftkings",
            "markets": [
                {"key": "h2h", "outcomes": [
                    {"name": "Dayton Flyers", "price": 155},
                    {"name": "Duke Blue Devils", "price": -180},
                ]},
                {"key": "spreads", "outcomes": [
                    {"name": "Dayton Flyers", "point": 4.5, "price": -110},
                    {"name": "Duke Blue Devils", "point": -4.5, "price": -110},
                ]},
                {"key": "totals", "outcomes": [
                    {"name": "Over", "point": 150.5, "price": -115},
                    {"name": "Under", "point": 150.5, "price": -105},
                ]},
            ],
        }],
    }


class Response:
    status_code = 200
    headers = {"x-requests-remaining": "497", "x-requests-last": "3"}

    def __init__(self, events):
        self.events = events

    def json(self):
        return self.events


class Session:
    def __init__(self, events):
        self.events = events
        self.calls = []

    def get(self, url, params, timeout):
        self.calls.append((url, params, timeout))
        if "markets" not in params:
            return Response(self.events)
        if params["markets"] == "team_totals":
            source = next(item for item in self.events if item["id"] in url)
            return Response({**source, "bookmakers": []})
        if "eventIds" in params:
            ids = set(params["eventIds"].split(","))
            return Response([item for item in self.events if item["id"] in ids])
        return Response(self.events)


class TheOddsApiTests(unittest.TestCase):
    def setUp(self):
        budget = patch("mbb_the_odds_api.check_odds_budget")
        budget.start()
        self.addCleanup(budget.stop)
        self.team_metadata = {
            150: {"name": "Duke Blue Devils", "conference": "ACC"},
            2168: {"name": "Dayton Flyers", "conference": "Atlantic 10"},
        }
        self.game = schedule_game(
            2027, 26, "2026-11-07T19:00:00Z", 2168, "Dayton Flyers",
            150, "Duke Blue Devils", completed=False,
        )
        self.schedules = pl.DataFrame([self.game])
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        archive = patch("betting_history.ARCHIVE_DIR", Path(self.directory.name) / "archive")
        archive.start()
        self.addCleanup(archive.stop)
        self.cache_path = Path(self.directory.name) / "odds.json"
        self.state_path = Path(self.directory.name) / "team-total-state.json"
        patches = [
            patch("mbb_the_odds_api.ODDS_PATH", self.cache_path),
            patch("mbb_the_odds_api.TEAM_TOTAL_STATE_PATH", self.state_path),
            patch("mbb_the_odds_api._load_team_metadata", return_value=self.team_metadata),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def refresh(self, events):
        session = Session(events)
        history, futures = refresh_odds("test-key", self.schedules, NOW, session)
        return history, futures, session

    def test_upcoming_odds_capture_and_history_metrics(self):
        history, futures, session = self.refresh([event()])
        history_file = next((Path(self.directory.name) / "archive" / "cbb" / "odds-api").glob("*.jsonl"))
        records = [json.loads(line) for line in history_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([record["market"] for record in records], ["featured", "team_totals"])
        self.assertEqual(records[0]["data"], [event()])
        self.assertEqual(records[1]["event_id"], "oddsevent")
        self.assertNotIn("markets", session.calls[0][1])
        params = session.calls[1][1]
        self.assertEqual(params["markets"], "h2h,spreads,totals")
        self.assertEqual(params["bookmakers"], "draftkings")
        self.assertEqual(params["eventIds"], "oddsevent")
        self.assertEqual(len(session.calls), 3)
        self.assertEqual(session.calls[2][1]["markets"], "team_totals")
        self.assertEqual(futures["source"], "The Odds API")
        lines = futures["games"][0]
        self.assertEqual((lines["home_moneyline"], lines["away_moneyline"]), ("+155", "-180"))
        self.assertEqual((lines["home_spread"], lines["away_spread"], lines["total_line"]), (4.5, -4.5, 150.5))
        self.assertEqual((lines["over_odds"], lines["under_odds"]), ("-115", "-105"))
        self.assertEqual((lines["home_team_id"], lines["away_team_id"]), (2168, 150))
        self.assertIsNone(lines["home_team_total"])
        self.assertIsNone(lines["away_team_total"])
        record = history["history"]["26"]
        self.assertEqual(record["home_spread_source"], "The Odds API")
        self.assertEqual(record["home_spread_captured_at"], NOW.isoformat())
        finished = pl.DataFrame([{**self.game, "status_type_completed": True, "home_score": 79, "away_score": 74}])
        team_ids, names = _team_scope(self.team_metadata)
        result = _payload(finished, team_ids, names, odds_by_game=history["history"])
        dayton = next(row for row in result["rows"] if row["team_id"] == 2168)
        self.assertEqual((dayton["ats_wins"], dayton["over_wins"]), (1, 1))

    def test_november_only_dayton_odds_are_requested(self):
        other_game = schedule_game(
            2027, 27, "2026-11-07T19:00:00Z", 150, "Duke Blue Devils",
            300, "Other School", completed=False,
        )
        self.team_metadata[300] = {"name": "Other School", "conference": "ACC"}
        self.schedules = pl.DataFrame([self.game, other_game])
        other = {**event(), "id": "othergame", "home_team": "Duke Blue Devils", "away_team": "Other School"}
        history, futures, session = self.refresh([event(), other])
        odds_requests = [params for _, params, _ in session.calls if "markets" in params]
        self.assertEqual(odds_requests[0]["eventIds"], "oddsevent")
        self.assertEqual(len(odds_requests), 2)
        self.assertEqual([game["game_id"] for game in futures["games"]], [26])
        self.assertNotIn("27", history["history"])

    def test_no_dayton_event_makes_no_odds_request(self):
        other = {**event(), "id": "othergame", "home_team": "Other School", "away_team": "Duke Blue Devils"}
        _, futures, session = self.refresh([other])
        self.assertEqual(futures["games"], [])
        self.assertEqual(len(session.calls), 1)
        self.assertNotIn("markets", session.calls[0][1])

    def test_featured_response_cannot_change_selected_event_or_add_other_events(self):
        class BadSession(Session):
            def __init__(self, response):
                super().__init__([event()])
                self.response = response

            def get(self, url, params, timeout):
                if params.get("markets") == "h2h,spreads,totals":
                    return Response(self.response)
                return super().get(url, params, timeout)

        with self.assertRaisesRegex(ValueError, "outside the requested"):
            refresh_odds("key", self.schedules, NOW, BadSession([{**event(), "id": "other"}]))
        self.state_path.unlink()
        with self.assertRaisesRegex(ValueError, "mismatched Dayton event teams"):
            refresh_odds("key", self.schedules, NOW, BadSession([{**event(), "away_team": "Other"}]))
        self.state_path.unlink()
        with self.assertRaisesRegex(ValueError, "duplicate Dayton event IDs"):
            refresh_odds("key", self.schedules, NOW, BadSession([event(), event()]))
        self.state_path.unlink()
        with self.assertRaisesRegex(ValueError, "does not match the selected schedule"):
            refresh_odds("key", self.schedules, NOW, BadSession([
                {**event(), "commence_time": "2026-11-09T19:00:00Z"},
            ]))

    def test_team_total_is_requested_when_featured_event_is_missing(self):
        class NoFeaturedSession(Session):
            def get(self, url, params, timeout):
                if params.get("markets") == "h2h,spreads,totals":
                    self.calls.append((url, params, timeout))
                    return Response([])
                if params.get("markets") == "team_totals":
                    self.calls.append((url, params, timeout))
                    return Response({**event(), "bookmakers": [{"key": "draftkings", "markets": [{
                        "key": "team_totals", "outcomes": [
                            {"name": "Over", "description": "Dayton Flyers", "point": 72.5},
                        ]}]}]})
                return super().get(url, params, timeout)

        session = NoFeaturedSession([event()])
        history, futures = refresh_odds("key", self.schedules, NOW, session)
        self.assertEqual(futures["games"][0]["home_team_total"], 72.5)
        self.assertEqual(history["history"], {})
        self.assertEqual(session.calls[-1][1]["markets"], "team_totals")

    def test_december_restores_bulk_odds_request(self):
        december = datetime(2026, 12, 1, tzinfo=timezone.utc)
        future = {**event(), "commence_time": "2026-12-01T19:00:00Z"}
        self.schedules = pl.DataFrame([{**self.game, "start_date": "2026-12-01T19:00:00Z"}])
        session = Session([future])
        _, futures = refresh_odds("test-key", self.schedules, december, session)
        self.assertEqual(len(futures["games"]), 1)
        self.assertNotIn("markets", session.calls[0][1])
        self.assertNotIn("eventIds", session.calls[1][1])
        self.assertEqual(session.calls[1][1]["markets"], "h2h,spreads,totals")

    def test_dayton_team_totals_take_priority_over_earlier_games(self):
        december = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        dayton = {**event(), "commence_time": "2026-12-01T19:00:00Z",
                  "home_team": "Duke Blue Devils", "away_team": "Dayton Flyers"}
        games = [schedule_game(2027, 26, dayton["commence_time"], 150, "Duke Blue Devils",
                               2168, "Dayton Flyers", completed=False)]
        other_events = []
        for i in range(6):
            name = f"Other School {i}"
            start = f"2026-12-01T{13 + i}:00:00Z"
            self.team_metadata[300 + i] = {"name": name, "conference": "ACC"}
            games.append(schedule_game(2027, 30 + i, start, 150, "Duke Blue Devils",
                                       300 + i, name, completed=False))
            other_events.append({**event(), "id": f"other{i}", "commence_time": start,
                                 "home_team": "Duke Blue Devils", "away_team": name})
        self.schedules = pl.DataFrame(games)
        session = Session([*other_events, dayton])
        _, futures = refresh_odds("key", self.schedules, december, session)
        urls = [url for url, params, _ in session.calls if params.get("markets") == "team_totals"]
        self.assertEqual([url.split("/")[-2] for url in urls],
                         ["oddsevent", "other0", "other1", "other2", "other3", "other4"])
        self.assertEqual(len(futures["games"]), 7)
        self.assertEqual(futures["games"][0]["game_id"], 30)

    def test_dayton_team_totals_requested_when_bulk_response_omits_game(self):
        december = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        source = {**event(), "commence_time": "2026-12-01T19:00:00Z"}
        self.schedules = pl.DataFrame([{**self.game, "start_date": source["commence_time"]}])

        class NoFeaturedSession(Session):
            def get(self, url, params, timeout):
                if params.get("markets") == "h2h,spreads,totals":
                    self.calls.append((url, params, timeout))
                    return Response([])
                if params.get("markets") == "team_totals":
                    self.calls.append((url, params, timeout))
                    return Response({**source, "bookmakers": [{"key": "draftkings", "markets": [{
                        "key": "team_totals", "outcomes": [
                            {"name": "Over", "description": "Dayton Flyers", "point": 72.5},
                        ]}]}]})
                return super().get(url, params, timeout)

        session = NoFeaturedSession([source])
        _, futures = refresh_odds("key", self.schedules, december, session)
        self.assertEqual(futures["games"][0]["home_team_total"], 72.5)
        self.assertEqual(session.calls[-1][1]["markets"], "team_totals")

    def test_prior_attempts_still_limit_dayton_team_total_requests(self):
        december = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        source = {**event(), "commence_time": "2026-12-01T19:00:00Z"}
        self.schedules = pl.DataFrame([{**self.game, "start_date": source["commence_time"]}])
        self.state_path.write_text(json.dumps({
            "date": december.date().isoformat(),
            "attempted": ["other0", "other1", "other2", "other3", "other4", "other5"],
            "games": {},
        }), encoding="utf-8")
        session = Session([source])
        refresh_odds("key", self.schedules, december, session)
        self.assertFalse(any(params.get("markets") == "team_totals" for _, params, _ in session.calls))

    def test_featured_budget_limit_blocks_paid_request(self):
        session = Session([event()])
        with patch("mbb_the_odds_api.check_odds_budget", side_effect=BudgetExceeded("budget")):
            with self.assertRaises(BudgetExceeded):
                _request_odds(session, "key", now=NOW)
        self.assertEqual(session.calls, [])
        self.assertFalse(self.state_path.exists())

    def test_team_total_budget_limit_keeps_cached_lines(self):
        self.state_path.write_text(json.dumps({
            "date": NOW.date().isoformat(), "attempted": [],
            "games": {"oddsevent": {"home_team_total": 72.5, "away_team_total": 70.5}},
        }), encoding="utf-8")
        session = Session([event()])
        lines = {}
        with patch("mbb_the_odds_api.check_odds_budget", side_effect=BudgetExceeded("budget")):
            _update_team_totals("key", session, NOW, [(event(), lines)])
        self.assertEqual(session.calls, [])
        self.assertEqual(lines["home_team_total"], 72.5)
        self.assertEqual(json.loads(self.state_path.read_text())["attempted"], [])

    def test_cache_migration_and_partial_update_preserve_old_values(self):
        self.cache_path.write_text(json.dumps({
            "source": "SportsGameOdds", "history": {
                "25": {"home_spread": -3, "total_line": 141},
                "26": {"home_spread": 3, "total_line": 148, "captured_at": "old"},
            },
        }), encoding="utf-8")
        partial = event()
        partial["bookmakers"][0]["markets"] = partial["bookmakers"][0]["markets"][:1]
        history, futures, _ = self.refresh([partial])
        self.assertEqual(history["history"]["25"]["home_spread"], -3)
        self.assertEqual(history["history"]["26"]["home_spread"], 3)
        self.assertEqual(history["history"]["26"]["total_line"], 148)
        self.assertEqual(history["history"]["26"]["home_moneyline"], "+155")
        self.assertEqual(history["history"]["26"]["home_spread_source"], "SportsGameOdds")
        self.assertEqual(history["history"]["26"]["home_spread_captured_at"], "old")
        self.assertIsNone(futures["games"][0]["total_line"])

    def test_live_and_completed_games_are_not_captured(self):
        live = event()
        live["commence_time"] = NOW.isoformat()
        history, futures, _ = self.refresh([live])
        self.assertEqual(history["history"], {})
        self.assertEqual(futures["games"], [])
        self.schedules = pl.DataFrame([{**self.game, "status_type_completed": True}])
        history, futures, _ = self.refresh([event()])
        self.assertEqual(history["history"], {})

    def test_schedule_start_prevents_capture_even_if_provider_start_is_later(self):
        self.schedules = pl.DataFrame([{**self.game, "start_date": NOW.isoformat()}])
        history, futures, _ = self.refresh([event()])
        self.assertEqual(history["history"], {})
        self.assertEqual(futures["games"], [])

    def test_no_draftkings_or_unmatched_teams(self):
        no_book = event()
        no_book["bookmakers"] = [{"key": "fanduel", "markets": []}]
        unmatched = event()
        unmatched["id"] = "unmatched"
        unmatched["home_team"] = "Unmatched School"
        history, futures, _ = self.refresh([no_book, unmatched])
        self.assertEqual(history["history"], {})
        self.assertEqual(futures["games"], [])

    def test_malformed_totals_and_duplicate_games_fail(self):
        bad = event()
        bad["bookmakers"][0]["markets"][2]["outcomes"][1]["point"] = 151
        with self.assertRaisesRegex(ValueError, "totals do not match"):
            self.refresh([bad])
        self.state_path.unlink()
        with self.assertRaisesRegex(ValueError, "duplicate Dayton events"):
            self.refresh([event(), event()])
        with self.assertRaisesRegex(ValueError, "duplicate Dayton events"):
            self.refresh([event(), {**event(), "id": "second"}])

    def test_provider_errors_do_not_expose_secret(self):
        class BadSession:
            def get(self, *args, **kwargs):
                raise requests.ConnectionError("https://example.test?apiKey=secret")

        with self.assertRaises(RuntimeError) as error:
            _request_odds(BadSession(), "secret")
        self.assertNotIn("secret", str(error.exception))
        self.state_path.unlink()
        response = Response([])
        response.status_code = 401
        with patch.object(Session, "get", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
                _request_odds(Session([]), "secret")

    def test_team_total_outcomes_and_missing_or_invalid_markets(self):
        source = event()
        source["bookmakers"][0]["markets"] = [{
            "key": "team_totals",
            "outcomes": [
                {"name": "Over", "description": "Dayton Flyers", "point": 72.5},
                {"name": "Under", "description": "Dayton Flyers", "point": 72.5},
                {"name": "Over", "description": "Duke Blue Devils", "point": 78.5},
            ],
        }]
        self.assertEqual(_extract_team_totals(source, "Dayton Flyers", "Duke Blue Devils"),
                         {"home_team_total": 72.5, "away_team_total": 78.5})
        source["bookmakers"][0]["markets"][0]["outcomes"][1]["point"] = 73.5
        with self.assertRaisesRegex(ValueError, "team totals do not match"):
            _extract_team_totals(source, "Dayton Flyers", "Duke Blue Devils")
        source["bookmakers"] = []
        self.assertEqual(_extract_team_totals(source, "Dayton Flyers", "Duke Blue Devils"),
                         {"home_team_total": None, "away_team_total": None})

    def test_refresh_publishes_actual_totals_and_blocks_second_daily_request(self):
        source = event()

        class AvailableSession(Session):
            def get(self, url, params, timeout):
                if params.get("markets") != "team_totals":
                    return super().get(url, params, timeout)
                self.calls.append((url, params, timeout))
                return Response({**source, "bookmakers": [{"key": "draftkings", "markets": [{
                    "key": "team_totals", "outcomes": [
                        {"name": "Over", "description": "Dayton Flyers", "point": 72.5},
                        {"name": "Under", "description": "Duke Blue Devils", "point": 78.5},
                    ]}]}]})

        session = AvailableSession([source])
        _, futures = refresh_odds("test-key", self.schedules, NOW, session)
        lines = futures["games"][0]
        self.assertEqual((lines["home_team_total"], lines["away_team_total"]), (72.5, 78.5))
        with self.assertRaises(DailyFeaturedLimit):
            refresh_odds("test-key", self.schedules, NOW, session)
        self.assertEqual(len(session.calls), 4)

    def test_failed_featured_attempt_is_not_retried_until_next_utc_day(self):
        class BadSession(Session):
            def get(self, url, params, timeout):
                self.calls.append((url, params, timeout))
                raise requests.ConnectionError("network error")

        session = BadSession([])
        with self.assertRaisesRegex(RuntimeError, "network error"):
            _request_odds(session, "key", now=NOW)
        self.assertTrue(json.loads(self.state_path.read_text(encoding="utf-8"))["featured_attempted"])
        with self.assertRaises(DailyFeaturedLimit):
            _request_odds(session, "key", now=NOW)
        self.assertEqual(len(session.calls), 1)
        next_day = NOW.replace(day=8)
        with self.assertRaisesRegex(RuntimeError, "network error"):
            _request_odds(session, "key", now=next_day)
        self.assertEqual(len(session.calls), 2)

    def test_daily_budget_persists_and_resets_with_saved_totals(self):
        candidates = []
        for i in range(8):
            source = {**event(), "id": f"game{i}"}
            candidates.append((source, {}))

        class TotalsSession:
            def __init__(self):
                self.calls = []

            def get(self, url, params, timeout):
                self.calls.append(url)
                event_id = url.split("/")[-2]
                return Response({"id": event_id, "home_team": "Dayton Flyers", "away_team": "Duke Blue Devils",
                                 "bookmakers": [{"key": "draftkings", "markets": [{
                                     "key": "team_totals", "outcomes": [
                                         {"name": "Over", "description": "Dayton Flyers", "point": 72.5},
                                         {"name": "Under", "description": "Duke Blue Devils", "point": 78.5},
                                     ]}]}]})

        session = TotalsSession()
        _update_team_totals("secret", session, NOW, candidates)
        self.assertEqual(len(session.calls), 6)
        self.assertEqual(candidates[0][1]["home_team_total"], 72.5)
        self.assertEqual(candidates[0][1]["away_team_total"], 78.5)
        self.assertIsNone(candidates[6][1]["home_team_total"])
        _update_team_totals("secret", session, NOW, candidates)
        self.assertEqual(len(session.calls), 6)
        later = NOW.replace(day=8)
        _update_team_totals("secret", session, later, candidates[2:])
        self.assertEqual(len(session.calls), 12)

    def test_failed_team_total_request_is_counted_and_secret_is_not_logged(self):
        class BadSession:
            def get(self, *args, **kwargs):
                raise requests.ConnectionError("https://example.test?apiKey=secret")

        with self.assertRaises(RuntimeError) as error:
            _update_team_totals("secret", BadSession(), NOW, [(event(), {})])
        self.assertNotIn("secret", str(error.exception))
        self.assertEqual(json.loads(self.state_path.read_text(encoding="utf-8"))["attempted"], ["oddsevent"])

    def test_unknown_cache_provider_is_not_overwritten(self):
        self.cache_path.write_text('{"source":"unknown","history":{"25":{}}}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unsupported odds provider"):
            self.refresh([event()])

    def test_workflow_publishes_cache_and_futures_and_exports_metrics(self):
        futures_path = Path(self.directory.name) / "futures.json"
        odds = {"source": "The Odds API", "history": {"26": {"home_spread": 4.5}}}
        futures = {"source": "The Odds API", "bookmaker": "DraftKings", "games": []}
        with (
            patch.dict("os.environ", {"ODDS_API_KEY": "test-key"}),
            patch("mbb_the_odds_api.FUTURES_PATH", futures_path),
            patch("mbb_the_odds_api._load_schedules", return_value=self.schedules),
            patch("mbb_the_odds_api.refresh_odds", return_value=(odds, futures)) as refresh,
            patch("mbb_the_odds_api.export_mbb_data") as export,
        ):
            main()
        self.assertEqual(refresh.call_args.args[0], "test-key")
        self.assertEqual(json.loads(self.cache_path.read_text(encoding="utf-8")), odds)
        self.assertEqual(json.loads(futures_path.read_text(encoding="utf-8")), futures)
        self.assertEqual(export.call_args.kwargs["odds_payload"], odds)

    def test_failed_request_does_not_replace_saved_cache(self):
        original = '{"source":"SportsGameOdds","history":{"25":{"home_spread":3}}}'
        self.cache_path.write_text(original, encoding="utf-8")
        with (
            patch.dict("os.environ", {"ODDS_API_KEY": "test-key"}),
            patch("mbb_the_odds_api._load_schedules", return_value=self.schedules),
            patch("mbb_the_odds_api.refresh_odds", side_effect=RuntimeError("HTTP 429")),
            patch("mbb_the_odds_api.export_mbb_data") as export,
        ):
            with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
                main()
        self.assertEqual(self.cache_path.read_text(encoding="utf-8"), original)
        export.assert_not_called()

    def test_daily_featured_limit_keeps_saved_files(self):
        original = '{"source":"The Odds API","history":{}}'
        self.cache_path.write_text(original, encoding="utf-8")
        with (
            patch.dict("os.environ", {"ODDS_API_KEY": "test-key"}),
            patch("mbb_the_odds_api._load_schedules", return_value=self.schedules),
            patch("mbb_the_odds_api.refresh_odds", side_effect=DailyFeaturedLimit("already attempted")),
            patch("mbb_the_odds_api.export_mbb_data") as export,
        ):
            main()
        self.assertEqual(self.cache_path.read_text(encoding="utf-8"), original)
        export.assert_not_called()


if __name__ == "__main__":
    unittest.main()
