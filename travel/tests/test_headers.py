"""What every answer tells the browser it may load and do."""

from django.test import TestCase, override_settings
from django.urls import reverse


class HeadersTests(TestCase):
    def test_pages_carry_a_policy_that_allows_scripts_from_this_site_only(self):
        reply = self.client.get(reverse("account_login"))
        policy = reply["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertNotIn("unsafe-inline' https", policy.split("script-src")[1].split(";")[0])
        self.assertNotIn("unsafe-eval", policy)
        for part in ("object-src 'none'", "frame-ancestors 'none'", "form-action 'self'"):
            self.assertIn(part, policy)
        self.assertIn("camera=()", reply["Permissions-Policy"])

    def test_signing_in_to_a_connector_may_end_at_the_client_s_address(self):
        reply = self.client.get("/o/authorize/")
        self.assertNotIn("form-action", reply["Content-Security-Policy"])

    @override_settings(CSP_MODE="report")
    def test_report_mode_only_logs(self):
        reply = self.client.get(reverse("account_login"))
        self.assertNotIn("Content-Security-Policy", reply)
        self.assertIn("script-src 'self'", reply["Content-Security-Policy-Report-Only"])

    @override_settings(CSP_MODE="off")
    def test_off_sends_none(self):
        reply = self.client.get(reverse("account_login"))
        self.assertNotIn("Content-Security-Policy", reply)

    @override_settings(BILLING_ENABLED=True)
    def test_the_payment_provider_is_allowed_only_when_billing_is_on(self):
        self.assertIn(
            "cdn.paddle.com", self.client.get(reverse("account_login"))["Content-Security-Policy"]
        )


class NoBillingTests(TestCase):
    @override_settings(BILLING_ENABLED=False)
    def test_no_outside_script_host_without_billing(self):
        policy = self.client.get(reverse("account_login"))["Content-Security-Policy"]
        self.assertNotIn("paddle", policy)


class QuietLogsTests(TestCase):
    """Secret links and what people type stay out of logs and error reports."""

    def test_the_access_log_drops_keys_and_queries(self):
        from config.gunicorn import without_secrets

        self.assertEqual(without_secrets("/b/abcDEF123456_-abcDEF123456xyz/?x=1"), "/b/[key]/")
        self.assertEqual(without_secrets("/places/search?q=Lisbon"), "/places/search")
        self.assertEqual(without_secrets("/stays/k3j2h1/"), "/stays/k3j2h1/")

    def test_an_error_report_keeps_the_route_not_the_address(self):
        from config.sentry import without_address

        event = {
            "transaction": "/b/{token}/",
            "request": {
                "url": "https://example.test/b/abcDEF123456_-abcDEF123456xyz/",
                "query_string": "q=Lisbon",
                "headers": {"Referer": "https://example.test/follow/secret/", "Accept": "*/*"},
            },
        }
        said = without_address(event)["request"]
        self.assertEqual(said["url"], "https://example.test/b/{token}/")
        self.assertNotIn("query_string", said)
        self.assertEqual(said["headers"], {"Accept": "*/*"})
        # A route that isn't known keeps no path at all.
        event = {"transaction": "generic WSGI request", "request": {"url": "https://x.test/a/b"}}
        self.assertEqual(without_address(event)["request"]["url"], "https://x.test/[path not kept]")
