"""The rest of the app doesn't know this part: neither its code, nor what
anyone who isn't invited can get to see of it."""

import ast
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR)
# What this part may use of travel. Keep it short: it is what a change there can break.
MAY_USE = {
    "amounts", "assets", "budgets", "codes", "currencies", "dates", "language", "loans", "mcp",
    "money", "pages", "plug", "sealing", "services",
}  # fmt: skip


class ApartTests(SimpleTestCase):
    def test_travel_never_names_it(self):
        files = [*ROOT.glob("travel/**/*.py"), *ROOT.glob("templates/**/*.*")]
        self.assertGreater(len(files), 100)
        named = [str(f) for f in files if "freedom" in f.read_text(encoding="utf-8").lower()]
        self.assertEqual(named, [])

    def test_what_everyones_browser_loads_never_names_it(self):
        src = ROOT / "frontend" / "src"
        files = [f for d in ("app", "i18n", "site") for f in (src / d).glob("**/*.*")]
        self.assertGreater(len(files), 100)
        for file in files:
            if file.suffix in (".ts", ".tsx", ".json", ".css"):
                text = file.read_text(encoding="utf-8").lower()
                for word in ("freedom goal", "net worth", "/worth", "private_money", "src/freedom"):
                    self.assertNotIn(word, text, file)

    def test_it_uses_little_of_travel(self):
        used = set()
        for file in (ROOT / "freedom").glob("*.py"):
            for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module == "travel":
                    used |= {a.name for a in node.names}
                elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("travel."):
                    used.add(node.module.split(".")[1])
                elif isinstance(node, ast.Import):
                    self.assertFalse([a for a in node.names if a.name.startswith("travel")])
        self.assertEqual(used - MAY_USE, set())

    def test_nobody_adds_a_rail_of_colour(self):
        css = (ROOT / "frontend/src/freedom/freedom.css").read_text()
        self.assertIsNone(re.search(r"border-(inline-start|inline-end|left|right)\s*:", css))
