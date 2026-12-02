import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests

from betting_budget import BudgetExceeded
from cfb_team_totals import _match_events, refresh_team_totals


NOW = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)


def matchup(index):
    game = {
        "event_id": str(index),
        "away_team": f"Away {index}",
        "home_team": f"Home {index}",
        "gameday": "2026-11-09",
    }
    event = {
        "id": f"event{index}",
        "away_team": f"Away {index} Eagles",
        "home_team": f"Home {index} Tigers",
        "commence_time": f"2026-11-09T{12 + index:02}:00:00Z",
    }
    return game, event


class Response:
    status_code = 200
    headers = {"x-requests-remaining": "400", "x-requests-last": "1"}

    def __init__(self, value):
        self.value = value

    def json(self):
        return self.value


class Session:
    def __init__(self, events, fail=False):
        self.events = events
        self.calls = []
        self.fail = fail

    def get(self, url, params, timeout):
        self.calls.append((url, params))
        if "/odds" not in url:
            return Response(self.events)
        if self.fail:
            raise requests.ConnectionError("https://example.test?apiKey=secret")
        event = next(item for item in self.events if item["id"] in url)
        return Response({
            **event,
            "bookmakers": [{
                "key": "draftkings",
                "markets": [{"key": "team_totals", "outcomes": [
                    {"name": "Over", "description": event["away_team"], "point": 24.5},
                    {"name": "Under", "description": event["home_team"], "point": 30.5},
                ]}],
            }],
        })


class CfbTeamTotalsTests(unittest.TestCase):
    def setUp(self):
        budget = patch("cfb_team_totals.check_odds_budget")
        budget.start()
        self.addCleanup(budget.stop)
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        archive = patch("betting_history.ARCHIVE_DIR", Path(self.directory.name) / "archive")
        archive.start()
        self.addCleanup(archive.stop)
        self.path = Path(self.directory.name) / "state.json"
        state_patch = patch("cfb_team_totals.STATE_PATH", self.path)
        state_patch.start()
        self.addCleanup(state_patch.stop)
        pairs = [matchup(index) for index in range(1, 5)]
        self.games = [pair[0] for pair in pairs]
        self.events = [pair[1] for pair in pairs]

    def test_budget_cache_and_new_day_priority(self):
        session = Session(self.events)
        first = refresh_team_totals(self.games, "secret", session, NOW)
        history_file = next((Path(self.directory.name) / "archive" / "cfb" / "odds-api").glob("*.jsonl"))
        records = [json.loads(line) for line in history_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0]["market"], "team_totals")
        self.assertEqual(records[0]["data"]["bookmakers"][0]["markets"][0]["outcomes"][0]["point"], 24.5)
        self.assertEqual(len(session.calls), 4)
        self.assertEqual(first["games"][0]["away_team_total"], 24.5)
        self.assertEqual(first["games"][0]["home_team_total"], 30.5)
        self.assertIsNone(first["games"][3]["away_team_total"])
        self.assertEqual(session.calls[1][1]["bookmakers"], "draftkings")
        self.assertEqual(session.calls[1][1]["markets"], "team_totals")

        repeat = Session(self.events)
        second = refresh_team_totals(self.games, "secret", repeat, NOW)
        self.assertEqual(len(repeat.calls), 1)
        self.assertEqual(second, first)

        tomorrow = Session(self.events)
        refresh_team_totals(self.games, "secret", tomorrow, NOW + timedelta(days=1))
        self.assertIn("event4", tomorrow.calls[1][0])
        self.assertEqual(len(tomorrow.calls), 4)

    def test_failure_records_attempt_without_exposing_key(self):
        session = Session(self.events, fail=True)
        with self.assertRaises(RuntimeError) as error:
            refresh_team_totals(self.games, "secret", session, NOW)
        self.assertNotIn("secret", str(error.exception))
        self.assertEqual(json.loads(self.path.read_text())["attempted"], ["event1"])
        retry = Session(self.events)
        refresh_team_totals(self.games, "secret", retry, NOW)
        self.assertEqual(len(retry.calls), 3)
        self.assertNotIn("event1", retry.calls[1][0])

    def test_event_matching_requires_both_sides_and_close_date(self):
        wrong = {**self.events[0], "home_team": "Unrelated Tigers"}
        old = {**self.events[1], "commence_time": "2026-11-12T12:00:00Z"}
        started = {**self.events[2], "commence_time": NOW.isoformat()}
        self.assertEqual(_match_events(self.games, [wrong, old, started], NOW), [])

    def test_ambiguous_match_is_skipped(self):
        duplicate = {**self.games[0], "event_id": "different"}
        self.assertEqual(_match_events([self.games[0], duplicate], self.events[:1], NOW), [])

    def test_duplicate_provider_events_fail(self):
        second = {**self.events[0], "id": "different"}
        with self.assertRaisesRegex(ValueError, "Multiple Odds API events"):
            _match_events(self.games, [self.events[0], second], NOW)

    def test_invalid_cached_state_fails(self):
        self.path.write_text('{"date":"2026-11-08","attempted":"bad","games":{}}')
        with self.assertRaisesRegex(ValueError, "Invalid CFB team-total request state"):
            refresh_team_totals(self.games, "secret", Session(self.events), NOW)

    def test_missing_draftkings_market_stays_unavailable(self):
        class NoMarketSession(Session):
            def get(self, url, params, timeout):
                response = super().get(url, params, timeout)
                if "/odds" in url:
                    response.value["bookmakers"] = []
                return response

        result = refresh_team_totals(self.games[:1], "secret", NoMarketSession(self.events), NOW)
        self.assertIsNone(result["games"][0]["away_team_total"])
        self.assertIsNone(result["games"][0]["home_team_total"])

    def test_budget_limit_keeps_saved_totals_without_requesting_more(self):
        state = {"date": NOW.date().isoformat(), "attempted": [], "games": {
            "event1": {"away_team_total": 24.5, "home_team_total": 30.5}
        }}
        self.path.write_text(json.dumps(state), encoding="utf-8")
        session = Session(self.events)
        with patch("cfb_team_totals.check_odds_budget", side_effect=BudgetExceeded("budget")):
            result = refresh_team_totals(self.games[:1], "secret", session, NOW)
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(result["games"][0]["away_team_total"], 24.5)
        self.assertEqual(json.loads(self.path.read_text())["attempted"], [])

    def test_inconsistent_market_is_rejected(self):
        class BadMarketSession(Session):
            def get(self, url, params, timeout):
                response = super().get(url, params, timeout)
                if "/odds" in url:
                    response.value["bookmakers"][0]["markets"][0]["outcomes"].append({
                        "name": "Under",
                        "description": response.value["away_team"],
                        "point": 23.5,
                    })
                return response

        with self.assertRaisesRegex(ValueError, "team totals do not match"):
            refresh_team_totals(self.games[:1], "secret", BadMarketSession(self.events), NOW)
        self.assertEqual(json.loads(self.path.read_text())["attempted"], ["event1"])


if __name__ == "__main__":
    unittest.main()
