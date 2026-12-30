"""The street map comes through the web server; its makers learn nothing about who looks."""

import gzip
import re
import tempfile
from pathlib import Path
from unittest import mock

import requests
from django.test import SimpleTestCase, TestCase

from config.gunicorn import without_secrets
from travel import map_tiles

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


SQUARE = "/map-tiles/planet/latest/14/8185/5448.pbf"


def answer(status=200, content=b"a square"):
    return mock.Mock(status_code=status, content=content)


class FetchedTilesTests(TestCase):
    """Without the gate, the app fetches them itself."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for patch in (
            mock.patch.object(map_tiles, "_folder", lambda: Path(folder.name)),
            mock.patch.object(map_tiles.requests, "get", return_value=answer()),
        ):
            self.get = patch.start()
            self.addCleanup(patch.stop)

    def test_a_square_is_fetched_once_and_without_the_visitor(self):
        for _ in range(2):
            with self.assertNumQueries(0):
                reply = self.client.get(SQUARE, HTTP_REFERER="https://example.org/secret")
            self.assertEqual(gzip.decompress(reply.content), b"a square")
            self.assertIn("max-age", reply["Cache-Control"])
        self.get.assert_called_once()
        self.assertEqual(self.get.call_args.args[0], map_tiles.SOURCE + SQUARE[10:])
        self.assertEqual(list(self.get.call_args.kwargs["headers"]), ["User-Agent"])

    def test_the_letters(self):
        reply = self.client.get("/map-tiles/fonts/Noto%20Sans%20Regular/256-511.pbf")
        self.assertEqual(reply.status_code, 200)

    def test_nothing_else_can_be_asked_for(self):
        for path in (
            "/map-tiles/planet/latest/2/4/0.pbf",
            "/map-tiles/planet/latest/15/1/1.pbf",
            "/map-tiles/fonts/Other/0-255.pbf",
            "/map-tiles/fonts/Noto%20Sans%20Regular/1-255.pbf",
        ):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        away = self.client.get(SQUARE, HTTP_SEC_FETCH_SITE="cross-site")
        self.assertEqual(away.status_code, 404)
        self.get.assert_not_called()

    def test_a_server_that_does_not_answer_is_left_alone_for_a_while(self):
        self.get.side_effect = requests.Timeout
        with self.assertLogs("travel.map_tiles", "WARNING"):
            self.assertEqual(self.client.get(SQUARE).status_code, 404)
        self.assertEqual(self.client.get(SQUARE).status_code, 404)
        self.get.assert_called_once()

    def test_the_oldest_go_when_there_is_too_much(self):
        for x in range(4):
            self.client.get(f"/map-tiles/planet/latest/14/{x}/1.pbf")
        folder = map_tiles._folder()
        with mock.patch.object(map_tiles, "MOST", 60):
            map_tiles._tidy(folder)
        self.assertLess(len(list(folder.glob("*.gz"))), 4)

    def test_the_log_does_not_keep_where_someone_looked(self):
        self.assertNotIn("8185", without_secrets(SQUARE))
