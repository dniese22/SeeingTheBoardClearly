import unittest
from unittest.mock import Mock, patch

from teamrankings_mbb import parse_trend_table, pull_teamrankings


HTML = """
<table class="tr-table datatable scrollable">
  <thead><tr><th>Team</th><th>W-L</th><th>Win %</th><th>Margin</th></tr></thead>
  <tbody><tr>
    <td><a href="/ncaa-basketball/team/gonzaga-bulldogs">Gonzaga</a></td>
    <td data-sort="27">27-6-0</td>
    <td data-sort="0.8182">81.8%</td>
    <td data-sort="5.4">+5.4</td>
  </tr></tbody>
</table>
"""


class TeamRankingsMbbTests(unittest.TestCase):
    def test_parse_trend_table_uses_sort_values(self):
        rows = parse_trend_table(HTML)
        self.assertEqual(rows, [{"team": "Gonzaga", "W-L": "27-6-0", "Win %": 0.8182, "Margin": 5.4}])

    def test_pull_teamrankings_requests_each_trend_for_each_season(self):
        session = Mock()
        response = Mock()
        response.text = HTML
        response.url = "https://www.teamrankings.com/ncb/trends/win_trends/"
        response.raise_for_status.return_value = None
        session.get.return_value = response
        session.headers = {}

        payload = pull_teamrankings(
            start_season=2019,
            end_season=2019,
            session=session,
            delay_seconds=0,
        )

        self.assertEqual(payload["seasons"]["2019"]["win"][0]["team"], "Gonzaga")
        self.assertEqual(session.get.call_count, 3)


if __name__ == "__main__":
    unittest.main()
