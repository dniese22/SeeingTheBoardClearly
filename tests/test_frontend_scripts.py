import unittest
from html.parser import HTMLParser
from pathlib import Path


STATIC_DIR = Path(__file__).resolve().parents[1] / "static"


class ScriptParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            source = dict(attrs).get("src")
            if source:
                self.sources.append(source)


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


if __name__ == "__main__":
    unittest.main()
