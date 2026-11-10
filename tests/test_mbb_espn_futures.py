import unittest
from datetime import datetime, timezone

import requests

from mbb_espn_futures import LOOKAHEAD, _extract_lines, refresh


NOW = datetime(2026, 11, 10, 4, tzinfo=timezone.utc)


def game():
    return {"game_id": 42, "commence_time": "2026-11-10T23:00:00Z",
            "home_team_id": 150, "away_team_id": 2168}


def odds():
    return {"provider": {"name": "DraftKings"}, "spread": 99, "overUnder": 999,
            "pointSpread": {"home": {"close": {"line": "-3.5"}},
                            "away": {"close": {"line": "+3.5"}}},
            "total": {"over": {"close": {"line": "o145.5"}},
                      "under": {"close": {"line": "u145.5"}}},
            "moneyline": {"home": {"close": {"odds": "-150"}},
                          "away": {"close": {"odds": "+130"}}}}


def event():
    return {"id": "42", "date": "2026-11-10T23:00:00Z",
            "competitions": [{"status": {"type": {"state": "pre", "completed": False}},
                              "competitors": [{"homeAway": "home", "team": {"id": "150"}},
                                              {"homeAway": "away", "team": {"id": "2168"}}],
                              "odds": [odds()]}]}


class Response:
    status_code = 200

    def __init__(self, events):
        self.events = events

    def json(self):
        return {"events": self.events}


class Session:
    def __init__(self, events):
        self.events = events
        self.calls = []

    def get(self, url, params, timeout):
        self.calls.append(params)
        return Response(self.events if params["dates"] == "20261110" else [])


class EspnFuturesTests(unittest.TestCase):
    def test_featured_markets_and_scoreboard_date_range(self):
        session = Session([event()])
        result = refresh({"games": [game()]}, NOW, session)
        self.assertEqual(len(session.calls), LOOKAHEAD.days + 2)
        self.assertEqual(session.calls[0]["dates"], "20261109")
        self.assertEqual(session.calls[-1]["dates"], "20261117")
        self.assertEqual(result["games"], [{**game(), "home_spread": -3.5, "away_spread": 3.5,
                                             "total_line": 145.5, "home_moneyline": "-150",
                                             "away_moneyline": "+130"}])

    def test_other_provider_and_no_markets_are_ignored(self):
        self.assertIsNone(_extract_lines([{"provider": {"name": "other"}, "spread": 5}]))
        self.assertIsNone(_extract_lines([{"provider": {"name": "DraftKings"}}]))

    def test_top_level_scoreboard_fallback(self):
        row = _extract_lines([{"provider": {"name": "DraftKings"}, "spread": 4.5, "overUnder": 140,
                               "homeTeamOdds": {"moneyLine": 160}, "awayTeamOdds": {"moneyLine": -180}}])
        self.assertEqual(row, {"home_spread": 4.5, "away_spread": -4.5, "total_line": 140.0,
                               "home_moneyline": "+160", "away_moneyline": "-180"})

    def test_off_market_remains_unavailable(self):
        book = odds()
        book["moneyline"]["home"]["close"]["odds"] = "OFF"
        book["homeTeamOdds"] = {"moneyLine": -150}
        result = _extract_lines([book])
        self.assertIsNone(result["home_moneyline"])
        self.assertEqual(result["away_moneyline"], "+130")
        self.assertEqual(result["total_line"], 145.5)

    def test_only_upcoming_matched_games_are_included(self):
        item = event()
        item["competitions"][0]["competitors"][0]["team"]["id"] = "999"
        self.assertEqual(refresh({"games": [game()]}, NOW, Session([item]))["games"], [])
        item = event()
        item["competitions"][0]["status"]["type"]["state"] = "in"
        self.assertEqual(refresh({"games": [game()]}, NOW, Session([item]))["games"], [])
        self.assertEqual(refresh({"games": [game()]}, NOW.replace(day=11), Session([event()]))["games"], [])
        self.assertEqual(refresh({"games": []}, NOW, Session([event()]))["games"], [])

    def test_malformed_market_and_duplicate_schedule_fail(self):
        item = event()
        item["competitions"][0]["odds"][0]["pointSpread"]["away"]["close"]["line"] = "+4"
        with self.assertRaisesRegex(ValueError, "spreads do not match"):
            refresh({"games": [game()]}, NOW, Session([item]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            refresh({"games": [game(), game()]}, NOW, Session([]))

    def test_network_failure_is_explicit(self):
        class BadSession:
            def get(self, *args, **kwargs):
                raise requests.ConnectionError("network")
        with self.assertRaisesRegex(RuntimeError, "scoreboard request failed"):
            refresh({"games": [game()]}, NOW, BadSession())


if __name__ == "__main__":
    unittest.main()
