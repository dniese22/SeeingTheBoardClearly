import copy
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import requests

import college_sports_game_odds as college


NOW = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)


class Response:
    status_code = 200

    def __init__(self, data, cursor=None):
        self.payload = {"success": True, "data": data, "nextCursor": cursor}

    def json(self):
        return self.payload


class Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, headers, params, timeout):
        self.calls.append((url, dict(params)))
        result = next(self.responses)
        if isinstance(result, Exception):
            raise result
        return result


def event(league="NCAAB"):
    return {
        "eventID": "event",
        "leagueID": league,
        "status": {"startsAt": "2026-11-09T18:00:00Z"},
        "teams": {
            "away": {"teamID": "DUKE_NCAAB", "names": {"long": "Duke Blue Devils"}},
            "home": {"teamID": "OTHER_NCAAB", "names": {"long": "Dayton Flyers"}},
        },
        "odds": {
            "points-away-game-ml-away": {"byBookmaker": {"draftkings": {"odds": "+115"}}},
            "points-home-game-sp-home": {"byBookmaker": {"draftkings": {"spread": "-2.5"}}},
            "points-all-game-ou-under": {"byBookmaker": {"draftkings": {"overUnder": "145.5"}}},
            "points-away-game-ou-over": {
                "statID": "points", "periodID": "game", "betTypeID": "ou",
                "statEntityID": "away", "sideID": "over",
                "byBookmaker": {"draftkings": {"overUnder": "71.5"}},
            },
        },
    }


class CollegeOddsTests(unittest.TestCase):
    def setUp(self):
        allowance = patch.object(college, "sports_game_odds_allowance", return_value=100)
        allowance.start()
        self.addCleanup(allowance.stop)
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        archive = patch("betting_history.ARCHIVE_DIR", root / "archive")
        archive.start()
        self.addCleanup(archive.stop)
        self.state_path = root / "state.json"
        self.outputs = {"CFB": root / "cfb.json", "CBB": root / "cbb.json"}
        self.state_patch = patch.object(college, "STATE_PATH", self.state_path)
        self.output_patch = patch.object(college, "OUTPUT", self.outputs)
        self.state_patch.start()
        self.output_patch.start()
        self.addCleanup(self.state_patch.stop)
        self.addCleanup(self.output_patch.stop)
        self.state = college._state(NOW)
        self.snapshots = []

    def persist(self, state):
        self.snapshots.append(copy.deepcopy(state))
        self.state_path.write_text(json.dumps(state), encoding="utf-8")

    def test_request_reserves_before_network_and_counts_empty_response(self):
        session = Session([Response([])])
        data, _ = college._request(session, "key", self.state, "CFB", college.API_URL,
                                    {"limit": 10}, events=True, persist=self.persist)
        self.assertEqual(data, [])
        self.assertEqual(self.snapshots[0]["sports"]["CFB"]["used"], 10)
        self.assertEqual(self.snapshots[-1]["sports"]["CFB"]["used"], 1)
        self.assertEqual(self.snapshots[-1]["sports"]["CFB"]["events"], 0)
        self.assertEqual(college._state(NOW)["sports"]["CFB"]["used"], 1)

    def test_failed_request_keeps_maximum_reservation_without_leaking_secret(self):
        session = Session([requests.ConnectionError("sensitive-key")])
        with self.assertRaises(RuntimeError) as raised:
            college._request(session, "sensitive-key", self.state, "CBB", college.API_URL,
                             {"limit": 20}, events=True, persist=self.persist)
        self.assertNotIn("sensitive-key", str(raised.exception))
        self.assertEqual(college._state(NOW)["sports"]["CBB"]["used"], 20)
        self.assertEqual(college._state(NOW)["sports"]["CBB"]["events"], 20)

    def test_budget_and_daily_limits_block_requests(self):
        session = Session([])
        self.state["sports"]["CBB"]["used"] = 499
        with self.assertRaisesRegex(ValueError, "monthly"):
            college._request(session, "key", self.state, "CBB", college.API_URL,
                             {"limit": 2}, persist=self.persist)
        self.state["sports"]["CBB"]["events"] = 20
        with self.assertRaisesRegex(ValueError, "daily"):
            college._request(session, "key", self.state, "CBB", college.API_URL,
                             {"limit": 1}, events=True, persist=self.persist)
        self.assertEqual(session.calls, [])

    def test_provider_allowance_limits_request_and_reservation(self):
        session = Session([Response([event("NCAAF")])])
        with patch.object(college, "sports_game_odds_allowance", return_value=2):
            college._request(session, "key", self.state, "CFB", college.API_URL,
                             {"limit": 10}, events=True, persist=self.persist)
        self.assertEqual(session.calls[0][1]["limit"], 2)
        self.assertEqual(self.snapshots[0]["sports"]["CFB"]["used"], 2)

    def test_invalid_or_excess_response_keeps_reservation(self):
        for response in (Response([{}, {}]), Response([])):
            if not response.payload["data"]:
                response.payload["success"] = False
            state = copy.deepcopy(self.state)
            with self.assertRaises(ValueError):
                college._request(Session([response]), "key", state, "CFB", college.API_URL,
                                 {"limit": 1}, events=True, persist=lambda x: None)
            self.assertEqual(state["sports"]["CFB"]["used"], 1)

    def test_http_failure_keeps_reservation(self):
        response = Response([])
        response.status_code = 429
        with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
            college._request(Session([response]), "key", self.state, "CFB", college.API_URL,
                             {"limit": 10}, events=True, persist=self.persist)
        self.assertEqual(college._state(NOW)["sports"]["CFB"]["used"], 10)

    def test_persistence_failure_prevents_request(self):
        session = Session([])
        def fail(_state):
            raise RuntimeError("Unable to persist reservation.")
        with self.assertRaisesRegex(RuntimeError, "persist"):
            college._request(session, "key", self.state, "CFB", college.API_URL,
                             {"limit": 10}, events=True, persist=fail)
        self.assertEqual(session.calls, [])

    def test_discovery_only_records_verified_eligible_teams(self):
        teams = [
            {"teamID": "DUKE_NCAAB", "names": {"long": "Duke Blue Devils"}},
            {"teamID": "OTHER_NCAAB", "names": {"long": "Other Team"}},
        ]
        session = Session([Response(teams)])
        college._discover(session, "key", self.state,
                          {"duke blue devils": "150", "dayton flyers": "2168"}, self.persist)
        self.assertEqual(self.state["teams"], {"150": "DUKE_NCAAB"})
        self.assertTrue(self.state["teams_complete"])
        self.assertEqual(self.state["sports"]["CBB"]["used"], 2)
        self.assertEqual(session.calls[0][1]["leagueID"], "NCAAB")

    def test_published_conference_metadata(self):
        eligible = college._eligible()
        self.assertIn("duke blue devils", eligible)
        self.assertIn("dayton flyers", eligible)
        self.assertIn("illinois fighting illini", eligible)
        self.assertIn("kansas jayhawks", eligible)
        self.assertIn("alabama crimson tide", eligible)
        self.assertNotIn("abilene christian wildcats", eligible)
        self.assertEqual(college.CONFERENCES, {
            "Big Ten Conference", "Big 12 Conference", "Southeastern Conference",
            "Atlantic Coast Conference", "Atlantic 10 Conference",
        })

    def test_discovery_resumes_cursor_when_monthly_budget_exhausted(self):
        self.state["sports"]["CBB"]["used"] = 499
        teams = [{"teamID": "DUKE_NCAAB", "names": {"long": "Duke Blue Devils"}}]
        session = Session([Response(teams, "next-page")])
        college._discover(session, "key", self.state,
                          {"duke blue devils": "150", "dayton flyers": "2168"}, self.persist)
        self.assertFalse(self.state["teams_complete"])
        self.assertEqual(self.state["cursor"], "next-page")
        self.assertEqual(self.state["sports"]["CBB"]["used"], 500)
        self.assertEqual(self.state["sports"]["CBB"]["discovery_used"], 1)
        self.assertEqual(session.calls[0][1]["limit"], 1)

    def test_discovery_uses_one_bounded_page_and_leaves_event_budget(self):
        roster = {"duke blue devils": "150", "dayton flyers": "2168"}
        teams = [{"teamID": f"OTHER_{i}", "names": {"long": f"Other {i}"}} for i in range(25)]
        teams[0] = {"teamID": "DUKE_NCAAB", "names": {"long": "Duke Blue Devils"}}
        session = Session([Response(teams, "next-page")])
        college._discover(session, "key", self.state, roster, self.persist)
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(session.calls[0][1]["limit"], 25)
        self.assertEqual(self.state["sports"]["CBB"]["discovery_used"], 25)
        self.assertEqual(self.state["sports"]["CBB"]["used"], 25)
        game = {"game_id": 1, "commence_time": "2026-11-09T18:00:00Z",
                "away_team": "Duke Blue Devils", "home_team": "Dayton Flyers"}
        events = Session([Response([event()])])
        college._refresh_sport("CBB", events, "key", self.state, [game], NOW,
                               set(self.state["teams"].values()), self.persist)
        history_file = next((Path(self.temp.name) / "archive" / "cbb" / "sportsgameodds").glob("*.jsonl"))
        record = json.loads(history_file.read_text(encoding="utf-8"))
        self.assertEqual(record["data"], [event()])
        self.assertEqual(json.loads(self.outputs["CBB"].read_text())["games"][0]["away_team_total"], 71.5)
        self.assertEqual(self.state["sports"]["CBB"]["used"], 26)

    def test_monthly_discovery_cap_keeps_verified_teams_and_resets(self):
        self.state["sports"]["CBB"]["used"] = 100
        self.state["sports"]["CBB"]["discovery_used"] = 100
        self.state["teams"] = {"150": "DUKE_NCAAB"}
        self.state["roster"] = [["dayton flyers", "2168"], ["duke blue devils", "150"]]
        self.state["cursor"] = "page"
        session = Session([])
        college._discover(session, "key", self.state,
                          {"duke blue devils": "150", "dayton flyers": "2168"}, self.persist)
        self.assertEqual(session.calls, [])
        self.assertEqual(self.state["teams"]["150"], "DUKE_NCAAB")
        self.persist(self.state)
        reset = college._state(datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(reset["sports"]["CBB"]["discovery_used"], 0)
        self.assertEqual(reset["cursor"], "page")

    def test_roster_change_preserves_only_unchanged_verified_teams(self):
        self.state["roster"] = [["duke blue devils", "150"], ["old name", "2168"]]
        self.state["teams"] = {"150": "DUKE_NCAAB", "2168": "OLD_NCAAB"}
        self.state["sports"]["CBB"]["used"] = 500
        college._discover(Session([]), "key", self.state,
                          {"duke blue devils": "150", "dayton flyers": "2168"}, self.persist)
        self.assertEqual(self.state["teams"], {"150": "DUKE_NCAAB"})

    def test_discovery_failure_keeps_metadata_reservation(self):
        with self.assertRaises(RuntimeError):
            college._request(Session([requests.ConnectionError("error")]), "key", self.state,
                             "CBB", college.TEAM_URL, {"limit": 25}, discovery=True,
                             persist=self.persist)
        state = college._state(NOW)
        self.assertEqual(state["sports"]["CBB"]["used"], 25)
        self.assertEqual(state["sports"]["CBB"]["discovery_used"], 25)

    def test_cbb_scope_matching_and_actual_lines(self):
        game = {"game_id": 1, "commence_time": "2026-11-09T18:00:00Z",
                "away_team": "Duke Blue Devils", "home_team": "Dayton Flyers"}
        session = Session([Response([event()])])
        college._refresh_sport("CBB", session, "key", self.state, [game], NOW,
                               {"DUKE_NCAAB"}, self.persist)
        params = session.calls[0][1]
        self.assertEqual(params["teamID"], "DUKE_NCAAB")
        self.assertEqual(params["limit"], 20)
        row = json.loads(self.outputs["CBB"].read_text())["games"][0]
        self.assertEqual(row["game_id"], 1)
        self.assertEqual(row["away_moneyline"], "+115")
        self.assertEqual(row["home_spread"], -2.5)
        self.assertEqual(row["total_line"], 145.5)
        self.assertEqual(row["away_team_total"], 71.5)
        self.assertIsNone(row["home_team_total"])
        self.assertEqual(self.state["sports"]["CBB"]["used"], 1)

    def test_event_outside_requested_teams_fails(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            college._match(event(), [], "CBB", {"UNRELATED"}, NOW)

    def test_cfb_matching_and_unavailable_offers(self):
        game = {"event_id": "42", "gameday": "2026-11-09",
                "away_team": "Duke", "home_team": "Dayton"}
        item = event("NCAAF")
        item["odds"]["points-away-game-ml-away"]["byBookmaker"]["draftkings"]["available"] = False
        college._refresh_sport("CFB", Session([Response([item])]), "key",
                               self.state, [game], NOW, set(), self.persist)
        row = json.loads(self.outputs["CFB"].read_text())["games"][0]
        self.assertEqual(row["event_id"], "42")
        self.assertIsNone(row["away_moneyline"])
        self.assertEqual(row["away_team_total"], 71.5)

    def test_month_reset_keeps_team_mapping(self):
        self.state["teams"] = {"150": "DUKE_NCAAB"}
        self.state["sports"]["CFB"]["used"] = 500
        self.persist(self.state)
        reset = college._state(datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(reset["sports"]["CFB"]["used"], 0)
        self.assertEqual(reset["teams"]["150"], "DUKE_NCAAB")

    def test_main_pauses_cbb_in_november_and_resumes_in_december(self):
        for now, expected in ((NOW, ["CFB"]), (datetime(2026, 12, 1, tzinfo=timezone.utc), ["CFB", "CBB"])):
            with self.subTest(now=now), \
                    patch.dict("os.environ", {"SPORTSGAMEODDS_API_KEY": "key"}), \
                    patch.object(college, "datetime") as clock, \
                    patch.object(college, "_state", return_value={"teams": {"150": "DUKE_NCAAB"}}), \
                    patch.object(college, "_eligible", return_value={"duke": "150"}), \
                    patch.object(college, "_read_json", return_value={"games": []}), \
                    patch.object(college, "PacedSession"), \
                    patch.object(college, "_discover") as discover, \
                    patch.object(college, "_refresh_sport") as refresh:
                clock.now.return_value = now
                college.main()
                self.assertEqual([call.args[0] for call in refresh.call_args_list], expected)
                self.assertEqual(discover.call_count, int(now.month == 12))


if __name__ == "__main__":
    unittest.main()
