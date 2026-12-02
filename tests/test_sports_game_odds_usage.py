import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import sports_game_odds_usage as usage


class UsageTests(unittest.TestCase):
    def test_usage_check_prints_only_monthly_fields(self):
        payload = {
            "success": True,
            "data": {
                "email": "private",
                "keyID": "private",
                "rateLimits": {"per-month": {
                    "currentIntervalEntities": 47,
                    "maxEntitiesPerInterval": 2500,
                    "currentIntervalEndTime": "2027-01-01T00:00:00Z",
                }},
            },
        }
        response = io.BytesIO(json.dumps(payload).encode())
        output = io.StringIO()
        with patch.dict("os.environ", {"SPORTSGAMEODDS_API_KEY": "secret"}), \
             patch.object(usage, "urlopen", return_value=response), redirect_stdout(output):
            usage.main()
        self.assertIn("Monthly objects used: 47", output.getvalue())
        self.assertIn("Monthly object limit: 2500", output.getvalue())
        self.assertIn("2027-01-01T00:00:00Z", output.getvalue())
        self.assertNotIn("private", output.getvalue())
        self.assertNotIn("secret", output.getvalue())

    def test_alternate_provider_fields_and_missing_reset(self):
        payload = {"success": True, "data": {"rateLimits": {
            "per-month": {"current-entities": 42, "max-entities": 2500}
        }}}
        self.assertEqual(usage.monthly_usage(payload), (42, 2500, None))

    def test_invalid_or_missing_usage_is_rejected(self):
        for value in (None, -1, True, "42"):
            payload = {"success": True, "data": {"rateLimits": {
                "per-month": {"current-entities": value, "max-entities": 2500}
            }}}
            with self.subTest(value=value), self.assertRaises(ValueError):
                usage.monthly_usage(payload)

    def test_invalid_reset_is_not_printed(self):
        payload = {"success": True, "data": {"rateLimits": {
            "per-month": {"current-entities": 42, "max-entities": 2500,
                          "currentIntervalEndTime": "private"}
        }}}
        with self.assertRaisesRegex(ValueError, "reset time"):
            usage.monthly_usage(payload)


if __name__ == "__main__":
    unittest.main()
