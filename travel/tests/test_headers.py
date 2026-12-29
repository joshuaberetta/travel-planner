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
        self.assertIn("microphone=(self)", reply["Permissions-Policy"])  # speaking to the assistant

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


class SmallLeaksTests(TestCase):
    """Findings of the access review, each closed. Made-up people and places."""

    def setUp(self):
        from .factories import follow, make_place, make_stay, make_user

        self.ana, self.bo = make_user("ana"), make_user("bo")
        self.place = make_place("Porto", 41.15, -8.61, "PT")
        self.stay = make_stay(
            self.ana.person, self.place, start="2031-03-01", end="2031-03-09", visibility="friends"
        )
        self.follow = follow(self.bo, self.ana)

    def test_a_follower_never_sees_what_an_early_check_in_cost(self):
        from decimal import Decimal

        from travel import flex

        from .factories import make_booking

        b = make_booking(self.ana, kind="lodging", stay=self.stay)
        b.early_checkin, b.early_checkin_fee = "yes", Decimal("20")
        self.assertIn("20", " ".join(flex.lines(b, "EUR")))
        self.assertNotIn("20", " ".join(flex.lines(b, "EUR", fees=False)))

    def test_being_named_on_a_stay_does_not_show_it(self):
        from travel import visa

        cy = make_stay_private(self.bo, self.ana)
        self.assertNotIn(cy.pk, [s.pk for s in visa.stays_of(self.ana, self.ana.person)])
        self.assertIn(self.stay.pk, [s.pk for s in visa.stays_of(self.ana, self.ana.person)])


def make_stay_private(owner, named):
    from .factories import make_place, make_stay

    stay = make_stay(
        owner.person,
        make_place("Hue", 16.46, 107.59, "VN"),
        start="2031-05-01",
        end="2031-05-09",
        visibility="private",
    )
    stay.companions.add(named.person)
    return stay


class CeilingsTests(TestCase):
    """What one account can make the site send or look up for it."""

    def setUp(self):
        from django.core.cache import cache

        from .factories import make_user

        cache.clear()
        self.addCleanup(cache.clear)
        self.ana = make_user("ana")

    def test_mail_to_outside_addresses_has_a_daily_ceiling(self):
        from travel import limits

        for n in range(limits.MAIL_A_DAY):
            self.assertTrue(limits.mail_allowed(self.ana, f"p{n}@example.com"))
        self.assertFalse(limits.mail_allowed(self.ana, "one-more@example.com"))

    def test_the_same_address_is_written_to_a_few_times_a_day_at_most(self):
        from django.core import mail

        from travel import group, limits, pots

        pot = pots.create(self.ana, "Flat https://evil.example/x share")
        for _n in range(limits.MAIL_TO_ONE_A_DAY):
            group.invite_email(self.ana, pot, "kit@example.com")
        with self.assertRaises(group.GroupError):
            group.invite_email(self.ana, pot, "kit@example.com")
        self.assertEqual(len(mail.outbox), limits.MAIL_TO_ONE_A_DAY)
        # A web address in the title is not sent on as a link.
        sent = mail.outbox[0]
        self.assertNotIn("evil.example", sent.subject + sent.body)
        self.assertNotIn("evil.example", str(sent.alternatives))

    def test_place_searches_have_an_hourly_ceiling(self):
        from unittest import mock

        from travel import limits

        self.client.force_login(self.ana)
        with (
            mock.patch.object(limits, "SEARCHES_AN_HOUR", 2),
            mock.patch("travel.views.search_checked", return_value=([], False)),
        ):
            url = "/places/search/?q=Porto"
            codes = [self.client.get(url).status_code for _ in range(3)]
        self.assertEqual(codes[-1], 429)
        self.assertEqual(codes[0], 200)


class SharedPlacesTests(TestCase):
    """Places are one list for everyone. Search must not show what others used."""

    def setUp(self):
        from .factories import make_place, make_stay, make_user

        self.ana, self.bo = make_user("ana"), make_user("bo")
        self.town = make_place("Porto", 41.15, -8.61, "PT")
        self.flat = make_place("14 Rua das Flores", 41.14, -8.61, "PT")
        self.flat.city = "Porto"
        self.flat.save()
        make_stay(self.bo.person, self.flat, start="2031-03-01", end="2031-03-09")
        make_stay(self.ana.person, self.town, start="2031-04-01", end="2031-04-03")

    def search(self, user, q):
        from unittest import mock

        self.client.force_login(user)
        with mock.patch("travel.geocoding.search_remote", return_value=[]):
            return self.client.get("/places/search/", {"q": q}).json()["results"]

    def test_a_town_does_not_list_addresses_others_saved_in_it(self):
        rows = self.search(self.ana, "Porto")
        self.assertEqual([r["name"] for r in rows], ["Porto"])
        self.assertTrue(rows[0]["mine"])

    def test_saved_is_said_only_of_your_own_places(self):
        self.assertEqual(self.search(self.ana, "14 Rua das Flores"), [])
        [row] = self.search(self.bo, "14 Rua das Flores")
        self.assertTrue(row["mine"])
        self.assertFalse(self.search(self.bo, "Porto")[-1]["mine"])

    def test_a_few_letters_do_not_list_what_others_saved(self):
        self.assertEqual(self.search(self.ana, "Rua"), [])
        self.assertEqual([r["name"] for r in self.search(self.bo, "Rua")], ["14 Rua das Flores"])
