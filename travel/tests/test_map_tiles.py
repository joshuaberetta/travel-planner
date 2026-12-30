"""The street map comes through the web server; its makers learn nothing about who looks."""

import re
from pathlib import Path

from django.test import SimpleTestCase

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def block(name):
    text = (DEPLOY / name).read_text()
    return text[text.index("\t@map {") : text.index("\thandle {\n")]


class MapTilesTests(SimpleTestCase):
    def test_both_web_servers_serve_it_the_same_way(self):
        self.assertEqual(block("Caddyfile"), block("gate/Caddyfile"))

    def test_nothing_about_the_visitor_is_passed_on(self):
        sent = block("gate/Caddyfile")
        for header in (
            "Cookie",
            "Authorization",
            "Referer",
            "Origin",
            "User-Agent",
            "Accept-Language",
            "X-*",
        ):
            self.assertIn(f"header_up -{header}\n", sent)

    def test_only_tiles_and_letters_can_be_asked_for(self):
        path = re.search(r'path_regexp map "(.+)"', block("gate/Caddyfile"))[1]
        for good in (
            "/map-tiles/planet/latest/14/8185/5448.pbf",
            "/map-tiles/fonts/Noto Sans Regular/0-255.pbf",
        ):
            self.assertRegex(good, path)
        for bad in (
            "/map-tiles/",
            "/map-tiles/styles/bright",
            "/map-tiles/planet/latest/14/1/2.pbf/x",
            "/map-tiles/fonts/../0-255.pbf",
        ):
            self.assertNotRegex(bad, path)
