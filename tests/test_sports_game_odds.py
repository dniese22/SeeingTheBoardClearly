import os
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import sports_game_odds
from betting_budget import BudgetExceeded


NOW = datetime(2026, 8, 1, tzinfo=timezone.utc)


def event(event_id="game-1", starts_at="2026-09-01T17:00:00Z", **overrides):
    result = {
        "eventID": event_id,
        "leagueID": "NFL",
        "status": {
            "started": False,
            "completed": False,
            "cancelled": False,
            "startsAt": starts_at,
        },
        "teams": {
            "away": {
                "teamID": "BUF_NFL",
                "names": {"long": "Buffalo Bills", "short": "BUF"},
            },
            "home": {
                "teamID": "KC_NFL",
                "names": {"long": "Kansas City Chiefs", "short": "KC"},
            },
        },
        "odds": {
            "points-away-game-ou-over": {
                "statID": "points",
                "statEntityID": "away",
                "periodID": "game",
                "betTypeID": "ou",
                "sideID": "over",
                "bookOverUnder": "21.5",
                "byBookmaker": {
                    "draftkings": {"overUnder": "25.5"},
                    "fanduel": {"overUnder": "24.5"},
                },
            },
            "points-away-game-ou-under": {
                "statID": "points",
                "statEntityID": "away",
                "periodID": "game",
                "betTypeID": "ou",
                "sideID": "under",
                "bookOverUnder": "21.5",
                "byBookmaker": {
                    "draftkings": {"overUnder": "25.5"},
                    "fanduel": {"overUnder": "24.5"},
                },
            },
            "points-home-game-ou-over": {
                "statID": "points",
                "statEntityID": "home",
                "periodID": "game",
                "betTypeID": "ou",
                "sideID": "over",
                "bookOverUnder": "27.5",
                "byBookmaker": {
                    "draftkings": {"overUnder": "29.5"},
                    "fanduel": {"overUnder": "28.5"},
                },
            },
            "points-home-game-ou-under": {
                "statID": "points",
                "statEntityID": "home",
                "periodID": "game",
                "betTypeID": "ou",
                "sideID": "under",
                "bookOverUnder": "27.5",
                "byBookmaker": {
                    "draftkings": {"overUnder": "29.5"},
                    "fanduel": {"overUnder": "28.5"},
                },
            },
            "passing_yards-player-game-ou-over": {
                "statID": "passing_yards",
                "statEntityID": "PLAYER_NFL",
                "periodID": "game",
                "betTypeID": "ou",
                "sideID": "over",
                "playerID": "PLAYER_NFL",
                "bookOverUnder": "250.5",
                "byBookmaker": {"draftkings": {"overUnder": "250.5"}},
            },
        },
    }
    result.update(overrides)
    return result


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, payloads):
        self.payloads = iter(payloads)
        self.requests = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url, **kwargs):
        self.requests.append((url, kwargs))
        return FakeResponse(next(self.payloads))


class SportsGameOddsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.archive_path = Path(directory.name)
        archive = patch("betting_history.ARCHIVE_DIR", self.archive_path)
        archive.start()
        self.addCleanup(archive.stop)
        allowance = patch("betting_budget.sports_game_odds_allowance", return_value=100)
        allowance.start()
        self.addCleanup(allowance.stop)

    def test_build_payload_exports_only_team_score_totals(self):
        with patch.object(sports_game_odds, "_fetch_events", return_value=[event()]):
            payload = sports_game_odds.build_payload("test-key", NOW)

        self.assertEqual(payload["eventCount"], 1)
        self.assertEqual(
            payload["teamTotals"],
            [
                {
                    "eventId": "game-1",
                    "startsAt": "2026-09-01T17:00:00Z",
                    "awayTeam": "BUF",
                    "homeTeam": "KC",
                    "awayTotal": "25.5",
                    "homeTotal": "29.5",
                }
            ],
        )

    def test_fetch_events_requests_only_team_score_total_outcomes(self):
        first_page = {
            "success": True,
            "data": [
                event(),
                event(
                    event_id="started",
                    starts_at="2026-07-31T17:00:00Z",
                    status={
                        "started": True,
                        "completed": False,
                        "cancelled": False,
                        "startsAt": "2026-07-31T17:00:00Z",
                    },
                ),
            ],
            "nextCursor": "cursor-1",
        }
        second_page = {"success": True, "data": [event("game-2")]}
        session = FakeSession([first_page, second_page])

        with patch.object(sports_game_odds.requests, "Session", return_value=session):
            events = sports_game_odds._fetch_events("test-key", NOW)

        archive_file = next((self.archive_path / "nfl" / "sportsgameodds").glob("*.jsonl"))
        records = [json.loads(line) for line in archive_file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([record["data"] for record in records], [first_page["data"], second_page["data"]])
        self.assertEqual([item["eventID"] for item in events], ["game-1", "game-2"])
        self.assertEqual(len(session.requests), 2)
        params = session.requests[0][1]["params"]
        self.assertEqual(params["leagueID"], "NFL")
        self.assertEqual(params["oddID"], ",".join(sports_game_odds.TEAM_TOTAL_ODDS))
        self.assertEqual(params["bookmakerID"], "draftkings")
        self.assertEqual(params["startsAfter"], "2026-08-01T00:00:00Z")
        self.assertEqual(params["startsBefore"], "2026-08-15T00:00:00Z")
        self.assertEqual(session.requests[1][1]["params"]["cursor"], "cursor-1")

    def test_fetch_events_rejects_repeated_cursor(self):
        repeated_page = {
            "success": True,
            "data": [event()],
            "nextCursor": "cursor-1",
        }
        session = FakeSession([repeated_page, repeated_page])

        with patch.object(sports_game_odds.requests, "Session", return_value=session):
            with self.assertRaisesRegex(ValueError, "repeated a pagination cursor"):
                sports_game_odds._fetch_events("test-key", NOW)

    def test_budget_limit_stops_pagination_without_publishing_partial_data(self):
        session = FakeSession([{"success": True, "data": [event()], "nextCursor": "next"}])
        with patch.object(sports_game_odds.requests, "Session", return_value=session), \
             patch("betting_budget.sports_game_odds_allowance",
                   side_effect=[1, BudgetExceeded("budget")]):
            with self.assertRaises(BudgetExceeded):
                sports_game_odds._fetch_events("test-key", NOW)
        self.assertEqual(session.requests[0][1]["params"]["limit"], 1)
        self.assertEqual(len(session.requests), 1)
        history_file = next((self.archive_path / "nfl" / "sportsgameodds").glob("*.jsonl"))
        self.assertEqual(json.loads(history_file.read_text(encoding="utf-8"))["data"], [event()])

    def test_missing_draftkings_line_does_not_fall_back_to_consensus(self):
        test_event = event()
        test_event["odds"]["points-away-game-ou-over"]["byBookmaker"] = {
            "fanduel": {"overUnder": "24.5"}
        }
        test_event["odds"]["points-away-game-ou-under"]["byBookmaker"] = {
            "fanduel": {"overUnder": "24.5"}
        }
        with patch.object(
            sports_game_odds, "_fetch_events", return_value=[test_event]
        ):
            payload = sports_game_odds.build_payload("test-key", NOW)

        self.assertIsNone(payload["teamTotals"][0]["awayTotal"])

    def test_export_refuses_json_over_size_limit_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "team-totals.json"
            with (
                patch.dict(os.environ, {sports_game_odds.API_KEY_ENV: "test-key"}),
                patch.object(sports_game_odds, "OUTPUT_PATH", output_path),
                patch.object(sports_game_odds, "MAX_JSON_BYTES", 1),
                patch.object(
                    sports_game_odds,
                    "build_payload",
                    return_value={
                        "eventCount": 1,
                        "bookmaker": "DraftKings",
                        "teamTotals": [
                            {"awayTotal": "25.5", "homeTotal": "29.5"}
                        ],
                    },
                ),
            ):
                with self.assertRaisesRegex(ValueError, "exceeds the"):
                    sports_game_odds.main()

            self.assertFalse(output_path.exists())

    def test_export_refuses_to_publish_when_all_team_totals_are_missing(self):
        with patch.dict(
            os.environ, {sports_game_odds.API_KEY_ENV: "test-key"}
        ), patch.object(
            sports_game_odds,
            "build_payload",
            return_value={
                "eventCount": 1,
                "teamTotals": [{"awayTotal": None, "homeTotal": None}],
            },
        ):
            with self.assertRaisesRegex(ValueError, "no DraftKings team total lines"):
                sports_game_odds.main()


if __name__ == "__main__":
    unittest.main()
