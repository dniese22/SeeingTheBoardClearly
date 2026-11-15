import unittest
from html.parser import HTMLParser
from pathlib import Path


STATIC_DIR = Path(__file__).resolve().parents[1] / "static"


class ScriptParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources = []
        self.text_by_id = {}
        self.current_id = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag in ("h2", "button") and attributes.get("id"):
            self.current_id = attributes["id"]
        if tag == "script":
            source = attributes.get("src")
            if source:
                self.sources.append(source)

    def handle_data(self, data):
        if self.current_id:
            self.text_by_id[self.current_id] = (
                self.text_by_id.get(self.current_id, "") + data
            )

    def handle_endtag(self, tag):
        if tag in ("h2", "button"):
            self.current_id = None


class FrontendScriptTests(unittest.TestCase):
    def test_shared_and_league_scripts_load_before_app(self):
        parser = ScriptParser()
        parser.feed((STATIC_DIR / "index.html").read_text(encoding="utf-8"))
        required = ["cfb.js", "mbb.js", "nfl.js", "data.js", "table.js"]
        for source in [*required, "app.js"]:
            self.assertEqual(parser.sources.count(source), 1)
            self.assertTrue((STATIC_DIR / source).is_file())
        self.assertTrue(all(
            parser.sources.index(source) < parser.sources.index("app.js")
            for source in required
        ))

    def test_stats_table_initial_labels(self):
        parser = ScriptParser()
        parser.feed((STATIC_DIR / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(parser.text_by_id["tableTitle"].strip(), "Team Stats")
        self.assertEqual(parser.text_by_id["percentagesViewButton"].strip(), "Team")
        self.assertEqual(parser.text_by_id["futuresViewButton"].strip(), "Matchup")
        self.assertEqual(parser.text_by_id["predictionsViewButton"].strip(), "Predictions")


if __name__ == "__main__":
    unittest.main()
