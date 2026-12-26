"""Logging and error reporting: what is logged, and that a bug in one tool or
job is reported rather than swallowed or leaking details."""

import json
from io import StringIO
from unittest import mock

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase

from config import sentry
from travel import mcp, services

from .factories import make_place, make_stay, make_user


class SentryInitTests(TestCase):
    def test_off_without_dsn(self):
        with mock.patch.dict("os.environ", {"SENTRY_DSN": ""}):
            self.assertFalse(sentry.init())

    def test_sends_no_personal_data(self):
        with (
            mock.patch.dict("os.environ", {"SENTRY_DSN": "https://k@o0.ingest.sentry.io/1"}),
            mock.patch("sentry_sdk.init") as init,
        ):
            self.assertTrue(sentry.init())
        options = init.call_args.kwargs
        self.assertEqual(options["max_request_body_size"], "never")
        collect = options["data_collection"]
        self.assertFalse(collect["user_info"])
        self.assertFalse(collect["stack_frame_variables"])
        self.assertEqual(collect["http_bodies"], [])
        self.assertEqual(collect["cookies"], {"mode": "off"})


class McpLoggingTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")

    def call(self, name, **arguments):
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        return mcp.handle(message, self.jody, {"read", "write"})["result"]

    def test_tool_calls_are_logged_with_ids_only(self):
        with self.assertLogs("travel.mcp", "INFO") as logs:
            self.call("get_overview")
        line = logs.output[0]
        self.assertIn("tool=get_overview", line)
        self.assertIn(f"user={self.jody.pk}", line)
        self.assertIn(" ok ", line)
        self.assertNotIn("jody", line.replace("travel.mcp", ""))

    def test_a_bug_in_a_tool_is_reported_not_leaked(self):
        with (
            mock.patch.object(mcp.TOOLS["get_overview"], "run", side_effect=KeyError("x")),
            self.assertLogs("travel.mcp", "INFO") as logs,
        ):
            result = self.call("get_overview")
        self.assertTrue(result["isError"])
        self.assertIn("has been reported", result["content"][0]["text"])
        self.assertNotIn("KeyError", result["content"][0]["text"])
        errors = [r for r in logs.records if r.levelname == "ERROR"]
        self.assertEqual(len(errors), 1)
        self.assertIsNotNone(errors[0].exc_info)


class ChangeLoggingTests(TestCase):
    def test_writes_are_logged(self):
        jody = make_user("jody")
        stay = make_stay(jody.person, make_place())
        with self.assertLogs("travel.services", "INFO") as logs:
            services.save_stay(jody, {"title": "Work"}, stay, "mcp:Claude")
        self.assertIn(f"update stay id={stay.pk} user={jody.pk} channel=mcp:Claude", logs.output[0])


class JobLoggingTests(TestCase):
    def test_finished_job_is_logged(self):
        with self.assertLogs("travel.jobs", "INFO") as logs:
            call_command("check_overlaps", "--no-email", stdout=StringIO())
        self.assertIn("job check_overlaps finished", logs.output[0])

    def test_crashed_job_is_logged_as_error(self):
        with (
            mock.patch("travel.overlaps.sync", side_effect=RuntimeError("boom")),
            self.assertLogs("travel.jobs", "ERROR") as logs,
            self.assertRaises(RuntimeError),
        ):
            make_user("jody")
            call_command("check_overlaps", "--no-email", stdout=StringIO())
        self.assertIn("job check_overlaps failed", logs.output[0])


class BrowserErrorTests(TestCase):
    url = "/client-error/"

    def post(self, data):
        return self.client.post(self.url, json.dumps(data), content_type="application/json")

    def test_logged_as_error_for_signed_in_users(self):
        jody = make_user("jody")
        self.client.force_login(jody)
        with self.assertLogs("travel.browser", "ERROR") as logs:
            r = self.post({"message": "x is undefined", "source": "/static/js/t.js", "line": 9})
        self.assertEqual(r.status_code, 204)
        self.assertIn("x is undefined", logs.output[0])
        self.assertIn(f"user={jody.pk}", logs.output[0])

    def test_ignored_when_signed_out(self):
        with self.assertNoLogs("travel.browser"):
            self.assertEqual(self.post({"message": "x"}).status_code, 204)

    def test_rejects_junk(self):
        self.client.force_login(make_user("jody"))
        self.assertEqual(self.post(["x"]).status_code, 400)

    def test_the_app_reports_its_errors(self):
        # The reporter is part of the app's bundle now (frontend/src/app/lib/errors.ts).
        source = (settings.BASE_DIR / "frontend/src/app/main.tsx").read_text()
        self.assertIn("watchErrors(", source)
