import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

from cbb_odds_scope import dayton_only, involves_dayton
from college_odds_probe import probe
from mbb_odds import refresh_odds


class CbbOddsScopeTests(unittest.TestCase):
    def test_utc_boundaries_and_team_ids(self):
        start = datetime(2026, 11, 1, tzinfo=timezone.utc)
        end = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.assertFalse(dayton_only(start - timedelta(microseconds=1)))
        self.assertTrue(dayton_only(start))
        self.assertTrue(dayton_only(end - timedelta(microseconds=1)))
        self.assertFalse(dayton_only(end))
        self.assertFalse(dayton_only(datetime(2027, 11, 1, tzinfo=timezone.utc)))
        self.assertTrue(involves_dayton({"away_id": 2168}))
        self.assertFalse(involves_dayton({"home_id": 150}))
        with self.assertRaisesRegex(ValueError, "timezone"):
            dayton_only(datetime(2026, 11, 1))

    def test_legacy_collectors_cannot_request_cbb_odds_during_november(self):
        now = datetime(2026, 11, 15, tzinfo=timezone.utc)
        session = Mock()
        with self.assertRaisesRegex(RuntimeError, "paused"):
            refresh_odds("key", now=now, session=session)
        with self.assertRaisesRegex(RuntimeError, "paused"):
            probe("key", "DUKE_NCAAB", session, now)
        session.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
