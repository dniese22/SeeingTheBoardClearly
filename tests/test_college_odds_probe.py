import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import requests

from college_odds_probe import API_URL, CONFERENCES, TEAM_URL, _eligible_teams, _request, probe


NOW = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)


class Response:
    status_code = 200

    def __init__(self, data):
        self.data = data

    def json(self):
        return {"success": True, "data": self.data}


def event(league):
    team = {"teamID": "DUKE_NCAAB"}
    return {
        "leagueID": league,
        "teams": {"home": team, "away": {"teamID": "OPPONENT"}},
        "odds": {
            "points-home-game-ml-home": {"byBookmaker": {"draftkings": {"odds": "-150"}}},
            "points-away-game-sp-away": {"byBookmaker": {"draftkings": {"spread": 3.5}}},
            "points-all-game-ou-over": {"byBookmaker": {"draftkings": {"overUnder": 150.5}}},
            "points-home-game-ou-over": {
                "statID": "points", "periodID": "game", "betTypeID": "ou",
                "statEntityID": "home", "sideID": "over",
                "byBookmaker": {"draftkings": {"overUnder": 78.5}},
            },
        },
    }


class Session:
    def __init__(self, team_name="Duke Blue Devils"):
        self.calls = []
        self.team_name = team_name

    def get(self, url, headers, params, timeout):
        self.calls.append((url, params))
        if url == TEAM_URL:
            return Response([{"teamID": "DUKE_NCAAB", "names": {"long": self.team_name}}])
        return Response([event(params["leagueID"])])


class CollegeOddsProbeTests(unittest.TestCase):
    def test_scoped_bounded_probe_and_market_summary(self):
        session = Session()
        with patch("college_odds_probe._eligible_teams", return_value={"duke blue devils": {"Atlantic Coast Conference"}}):
            result = probe("key", "DUKE_NCAAB", session, NOW)
        self.assertEqual(len(session.calls), 3)
        self.assertTrue(all(call[1]["limit"] == 1 for call in session.calls))
        self.assertEqual(session.calls[2][1]["teamID"], "DUKE_NCAAB")
        self.assertEqual(session.calls[2][1]["leagueID"], "NCAAB")
        self.assertEqual(session.calls[1][1]["leagueID"], "NCAAF")
        self.assertEqual(session.calls[1][0], API_URL)
        for item in result:
            self.assertTrue(item["moneyline"])
            self.assertTrue(item["spread"])
            self.assertTrue(item["game_total"])
            self.assertTrue(item["home_team_total"])
            self.assertFalse(item["away_team_total"])

    def test_unapproved_team_does_not_request_odds(self):
        session = Session("Other Team")
        with patch("college_odds_probe._eligible_teams", return_value={"duke blue devils": {"Atlantic Coast Conference"}}):
            with self.assertRaisesRegex(ValueError, "five selected conferences"):
                probe("key", "DUKE_NCAAB", session, NOW)
        self.assertEqual(len(session.calls), 1)

    def test_published_teams_cover_only_the_five_conferences(self):
        teams = _eligible_teams()
        self.assertEqual({conference for values in teams.values() for conference in values}, CONFERENCES)

    def test_ambiguous_team_names_are_rejected(self):
        session = Session()
        with patch("college_odds_probe._eligible_teams", return_value={
            "duke blue devils": {"Atlantic Coast Conference", "Big Ten Conference"}
        }):
            with self.assertRaisesRegex(ValueError, "uniquely verified"):
                probe("key", "DUKE_NCAAB", session, NOW)
        self.assertEqual(len(session.calls), 1)

    def test_empty_events_are_reported(self):
        class EmptySession(Session):
            def get(self, url, headers, params, timeout):
                response = super().get(url, headers, params, timeout)
                if url == API_URL:
                    response.data = []
                return response
        with patch("college_odds_probe._eligible_teams", return_value={"duke blue devils": {"Atlantic Coast Conference"}}):
            result = probe("key", "DUKE_NCAAB", EmptySession(), NOW)
        self.assertEqual(result, [{"sport": "CFB", "events": 0}, {"sport": "CBB", "events": 0}])

    def test_missing_and_unavailable_draftkings_offers(self):
        class MissingSession(Session):
            def get(self, url, headers, params, timeout):
                response = super().get(url, headers, params, timeout)
                if url == API_URL:
                    response.data[0]["odds"]["points-home-game-ml-home"]["byBookmaker"] = {"other": {"odds": "-150"}}
                    response.data[0]["odds"]["points-home-game-ou-over"]["byBookmaker"]["draftkings"]["available"] = False
                return response
        with patch("college_odds_probe._eligible_teams", return_value={"duke blue devils": {"Atlantic Coast Conference"}}):
            result = probe("key", "DUKE_NCAAB", MissingSession(), NOW)
        for item in result:
            self.assertFalse(item["moneyline"])
            self.assertFalse(item["home_team_total"])
            self.assertTrue(item["spread"])

    def test_wrong_team_event_is_rejected(self):
        class BadSession(Session):
            def get(self, url, headers, params, timeout):
                response = super().get(url, headers, params, timeout)
                if params.get("leagueID") == "NCAAB" and url == API_URL:
                    response.data[0]["teams"]["home"]["teamID"] = "OTHER"
                return response
        with patch("college_odds_probe._eligible_teams", return_value={"duke blue devils": {"Atlantic Coast Conference"}}):
            with self.assertRaisesRegex(ValueError, "different team"):
                probe("key", "DUKE_NCAAB", BadSession(), NOW)

    def test_network_failure_does_not_expose_secret(self):
        class BrokenSession:
            def get(self, *args, **kwargs):
                raise requests.ConnectionError("secret key")
        with self.assertRaises(RuntimeError) as error:
            probe("secret key", "DUKE_NCAAB", BrokenSession(), NOW)
        self.assertNotIn("secret key", str(error.exception))

    def test_invalid_payload_and_excess_objects_are_rejected(self):
        class PayloadSession:
            def __init__(self, payload):
                self.payload = payload

            def get(self, *args, **kwargs):
                class PayloadResponse:
                    status_code = 200

                    def json(inner_self):
                        return self.payload
                return PayloadResponse()

        for payload in (None, {"success": False}, {"success": True, "data": {}},
                        {"success": True, "data": [{}, {}]}):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    _request(PayloadSession(payload), TEAM_URL, "key", {"limit": 1})

    def test_http_failure_does_not_expose_secret(self):
        class HttpSession:
            def get(self, *args, **kwargs):
                response = Response([])
                response.status_code = 429
                return response
        with self.assertRaisesRegex(RuntimeError, "HTTP 429") as error:
            probe("secret key", "DUKE_NCAAB", HttpSession(), NOW)
        self.assertNotIn("secret key", str(error.exception))


if __name__ == "__main__":
    unittest.main()
