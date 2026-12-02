import unittest
from datetime import datetime, timezone

from betting_budget import BudgetExceeded, check_odds_budget, sports_game_odds_allowance


class Response:
    status_code = 200

    def __init__(self, headers=None, payload=None):
        self.headers = headers or {}
        self.payload = payload

    def json(self):
        return self.payload


class Session:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


class BettingBudgetTests(unittest.TestCase):
    def test_odds_budget_accounts_for_cost_and_reserve(self):
        now = datetime(2026, 12, 31, tzinfo=timezone.utc)
        session = Session(Response({"x-requests-used": "397", "x-requests-remaining": "103"}))
        check_odds_budget(session, "key", now, 3)
        with self.assertRaises(BudgetExceeded):
            check_odds_budget(session, "key", now, 4)
        session.response.headers["x-requests-remaining"] = "102"
        with self.assertRaises(BudgetExceeded):
            check_odds_budget(session, "key", now, 3)

    def test_odds_budget_paces_and_requires_usage_headers(self):
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        session = Session(Response({"x-requests-used": "11", "x-requests-remaining": "489"}))
        with self.assertRaises(BudgetExceeded):
            check_odds_budget(session, "key", now, 3)
        session.response.headers = {}
        with self.assertRaisesRegex(ValueError, "usage headers"):
            check_odds_budget(session, "key", now, 1)

    def test_sports_game_odds_uses_provider_usage_and_limits_request(self):
        now = datetime(2026, 12, 31, tzinfo=timezone.utc)
        payload = {"success": True, "data": {"rateLimits": {"per-month": {
            "current-entities": 1996, "max-entities": 2500
        }}}}
        session = Session(Response(payload=payload))
        self.assertEqual(sports_game_odds_allowance(session, "key", now), 3)
        payload["data"]["rateLimits"]["per-month"]["current-entities"] = 1999
        with self.assertRaises(BudgetExceeded):
            sports_game_odds_allowance(session, "key", now)

    def test_sports_game_odds_paces_and_reserves_against_smaller_plan(self):
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        monthly = {"current-entities": 63, "max-entities": 2500}
        session = Session(Response(payload={"success": True, "data": {"rateLimits": {"per-month": monthly}}}))
        with self.assertRaises(BudgetExceeded):
            sports_game_odds_allowance(session, "key", now)
        monthly.update({"current-entities": 995, "max-entities": 1500})
        self.assertEqual(sports_game_odds_allowance(session, "key", now.replace(day=31)), 4)


if __name__ == "__main__":
    unittest.main()
