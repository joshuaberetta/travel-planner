"""Scripts and styles while one version takes over from another (travel/assets.py)."""

import tempfile
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from travel import assets


class BuildsTests(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        settings = override_settings(MEDIA_ROOT=str(self.root / "media"))
        settings.enable()
        self.addCleanup(settings.disable)

    def start(self, **files):
        """A version with these files starts."""
        dist = self.root / "-".join(files)
        (dist / "assets").mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (dist / "assets" / f"{name}.css").write_text(text)
        with override_settings(FRONTEND_DIST=dist):
            return assets.keep()

    def get(self, name):
        return self.client.get(f"/static/app/assets/{name}")

    def test_each_of_two_versions_can_send_the_files_of_the_other(self):
        self.assertTrue(self.start(one="a{}"))
        self.assertTrue(self.start(two="b{}"))
        for name, text in (("one", b"a{}"), ("two", b"b{}")):
            reply = self.get(f"{name}.css")
            self.assertEqual(b"".join(reply.streaming_content), text)
            self.assertEqual(reply["Content-Type"], "text/css")
            self.assertIn("immutable", reply["Cache-Control"])

    def test_two_are_kept_and_starting_again_drops_neither(self):
        self.start(one="a{}")
        self.start(two="b{}")
        self.assertFalse(self.start(two="b{}"))
        self.assertEqual(self.get("one.css").status_code, 200)
        self.start(three="c{}")
        self.assertEqual(self.get("one.css").status_code, 404)
        self.assertEqual(self.get("two.css").status_code, 200)

    def test_nothing_else_can_be_read(self):
        self.start(one="a{}")
        (self.root / "media" / "receipt.pdf").write_text("private")
        for name in ("no.css", "..", "%2e%2e%2f%2e%2e%2freceipt.pdf", "..%2f..%2freceipt.pdf"):
            self.assertEqual(self.get(name).status_code, 404, name)

    def test_without_a_build_the_start_goes_on(self):
        with override_settings(FRONTEND_DIST=self.root / "none"):
            self.assertFalse(assets.keep())
