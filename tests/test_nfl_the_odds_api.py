import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests

import nfl_the_odds_api as nfl
import sports_game_odds


NOW = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)
GAMES = [{"away_team": "BUF", "home_team": "LA"}]
NAMES = {"Buffalo Bills": "BUF", "Los Angeles Rams": "LAR"}


def event():
    return {
        "id": "event123", "commence_time": "2026-11-10T01:15:00Z",
        "away_team": "Buffalo Bills", "home_team": "Los Angeles Rams",
        "bookmakers": [{"key": "draftkings", "markets": [
            {"key": "h2h", "outcomes": [{"name": "Buffalo Bills", "price": -120},
                                         {"name": "Los Angeles Rams", "price": 110}]},
            {"key": "spreads", "outcomes": [{"name": "Buffalo Bills", "point": -2.5},
                                             {"name": "Los Angeles Rams", "point": 2.5}]},
            {"key": "totals", "outcomes": [{"name": "Over", "point": 45.5}]},
        ]}],
    }


class Response:
    status_code = 200
    headers = {}

    def __init__(self, value):
        self.value = value

    def json(self):
        return self.value


class Session:
    def __init__(self):
        self.calls = []

    def get(self, url, params, timeout):
        self.calls.append((url, params))
        if url in (nfl.ODDS_URL, nfl.EVENTS_URL):
            return Response([event()])
        return Response({**event(), "bookmakers": [{"key": "draftkings", "markets": [
            {"key": "team_totals", "outcomes": [
                {"name": "Over", "description": "Buffalo Bills", "point": 24.5},
                {"name": "Under", "description": "Los Angeles Rams", "point": 21.5},
            ]}
        ]}]})


class NflOddsTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        archive = patch("betting_history.ARCHIVE_DIR", Path(self.directory.name) / "archive")
        archive.start()
        self.addCleanup(archive.stop)
        patcher = patch.object(nfl, "STATE_PATH", Path(self.directory.name) / "state.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_november_utc_boundary_and_sgo_pause(self):
        self.assertFalse(nfl.november_only(nfl.START - timedelta(microseconds=1)))
        self.assertTrue(nfl.november_only(nfl.START))
        self.assertTrue(nfl.november_only(nfl.END - timedelta(microseconds=1)))
        self.assertFalse(nfl.november_only(nfl.END))
        with patch.object(sports_game_odds, "_fetch_events") as fetch:
            with self.assertRaisesRegex(RuntimeError, "paused"):
                sports_game_odds.build_payload("key", NOW)
            fetch.assert_not_called()
        with self.assertRaisesRegex(ValueError, "only enabled"):
            nfl.refresh("key", Session(), nfl.END, GAMES, NAMES)

    def test_features_totals_and_same_day_reuse(self):
        session = Session()
        result = nfl.refresh("key", session, NOW, GAMES, NAMES)
        history_file = next((Path(self.directory.name) / "archive" / "nfl" / "odds-api").glob("*.jsonl"))
        records = [json.loads(line) for line in history_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([record["market"] for record in records], ["featured", "team_totals"])
        self.assertEqual(records[0]["data"], [event()])
        row = result["teamTotals"][0]
        self.assertEqual((row["awayTeam"], row["homeTeam"]), ("BUF", "LA"))
        self.assertEqual((row["awayMoneyline"], row["homeMoneyline"]), ("-120", "+110"))
        self.assertEqual((row["awaySpread"], row["homeSpread"], row["gameTotal"]), (-2.5, 2.5, 45.5))
        self.assertEqual((row["awayTotal"], row["homeTotal"]), (24.5, 21.5))
        self.assertEqual(result["source"], "The Odds API")
        self.assertEqual(nfl.refresh("key", session, NOW, GAMES, NAMES), result)
        self.assertEqual(len(session.calls), 3)
        self.assertNotIn("markets", session.calls[0][1])
        self.assertEqual(session.calls[1][1]["markets"], "h2h,spreads,totals")
        self.assertEqual(session.calls[2][1]["markets"], "team_totals")

    def test_failure_is_counted_and_does_not_expose_key(self):
        class BadSession(Session):
            def get(self, url, params, timeout):
                if url not in (nfl.ODDS_URL, nfl.EVENTS_URL):
                    raise requests.ConnectionError("secret")
                return super().get(url, params, timeout)

        with self.assertRaises(RuntimeError) as error:
            nfl.refresh("secret", BadSession(), NOW, GAMES, NAMES)
        self.assertNotIn("secret", str(error.exception))
        state = json.loads(nfl.STATE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(state["attempted"], ["event123"])
        session = Session()
        with self.assertRaisesRegex(RuntimeError, "failed or was interrupted"):
            nfl.refresh("secret", session, NOW, GAMES, NAMES)
        self.assertEqual(session.calls, [])

    def test_featured_failure_is_not_retried_same_day(self):
        class BadSession:
            def get(self, *args, **kwargs):
                raise requests.ConnectionError("secret")
        with self.assertRaises(RuntimeError):
            nfl.refresh("secret", BadSession(), NOW, GAMES, NAMES)
        session = Session()
        with self.assertRaisesRegex(RuntimeError, "already ran or failed"):
            nfl.refresh("secret", session, NOW, GAMES, NAMES)
        self.assertEqual(session.calls, [])

    def test_only_future_matched_games_get_team_total_requests(self):
        session = Session()
        with self.assertRaisesRegex(RuntimeError, "No upcoming NFL futures matched"):
            nfl.refresh("key", session, NOW, [{"away_team": "SEA", "home_team": "LA"}], NAMES)
        self.assertEqual(len(session.calls), 2)

    def test_duplicate_or_mismatched_response_fails(self):
        class DuplicateSession(Session):
            def get(self, url, params, timeout):
                return Response([event(), event()])
        with self.assertRaisesRegex(ValueError, "duplicate or invalid NFL event IDs"):
            nfl.refresh("key", DuplicateSession(), NOW, GAMES, NAMES)

    def test_limit_is_sixteen_per_day_even_across_retries(self):
        names = {f"Team {i}": f"T{i}" for i in range(36)}
        games = [{"away_team": f"T{2*i}", "home_team": f"T{2*i+1}"} for i in range(18)]
        events = [{**event(), "id": f"game{i}", "away_team": f"Team {2*i}",
                   "home_team": f"Team {2*i+1}", "commence_time": "2026-11-12T01:15:00Z",
                   "bookmakers": []} for i in range(18)]

        class ManySession(Session):
            def get(self, url, params, timeout):
                self.calls.append((url, params))
                if url in (nfl.ODDS_URL, nfl.EVENTS_URL):
                    return Response(events)
                item = next(item for item in events if item["id"] == url.split("/")[-2])
                return Response(item)

        session = ManySession()
        result = nfl.refresh("key", session, NOW, games, names)
        self.assertEqual(len(result["teamTotals"]), 18)
        self.assertEqual(len(session.calls), 18)
        nfl.refresh("key", session, NOW, games, names)
        self.assertEqual(len(session.calls), 18)
        state = json.loads(nfl.STATE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(len(state["attempted"]), 16)
        never_requested = {item["id"] for item in events} - set(state["attempted"])
        nfl.refresh("key", session, NOW + timedelta(days=1), games, names)
        next_day_attempts = [url.split("/")[-2] for url, _ in session.calls[20:22]]
        self.assertEqual(set(next_day_attempts), never_requested)

    def test_team_totals_still_requested_if_featured_game_is_absent(self):
        class NoFeaturedSession(Session):
            def get(self, url, params, timeout):
                if url == nfl.ODDS_URL:
                    self.calls.append((url, params))
                    return Response([])
                return super().get(url, params, timeout)

        result = nfl.refresh("key", NoFeaturedSession(), NOW, GAMES, NAMES)
        row = result["teamTotals"][0]
        self.assertIsNone(row["awayMoneyline"])
        self.assertEqual(row["awayTotal"], 24.5)


if __name__ == "__main__":
    unittest.main()
