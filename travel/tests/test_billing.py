"""Vagemo trial (F): open sign-up, export and deletion, plans, Paddle
webhooks and checkout, legal pages."""

import hashlib
import hmac
import json
import time
from datetime import timedelta
from unittest import mock

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import billing
from travel.models import BillingEvent, Follow, Stay, Subscription

from . import test_mcp
from .factories import follow, make_stay, make_user
from .pages import page, post_page, props

SECRET = "pdl_ntfset_test_secret"
BILLING = {
    "BILLING_ENABLED": True,
    "PADDLE_WEBHOOK_SECRET": SECRET,
    "PADDLE_CLIENT_TOKEN": "test_client_token",
    "PADDLE_API_KEY": "test_api_key",
    "PADDLE_PRICES": {
        "plus": {"monthly": "pri_monthly", "yearly": "pri_yearly"},
        "max": {"monthly": "pri_max_monthly", "yearly": "pri_max_yearly"},
    },
}


def signed(body: bytes, ts=None, secret=SECRET) -> str:
    ts = str(int(ts or time.time()))
    h1 = hmac.new(secret.encode(), f"{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return f"ts={ts};h1={h1}"


class BillingOffTests(TestCase):
    def test_everything_on_while_billing_is_off(self):
        user = make_user("ann")
        for feature in billing.FEATURES:
            self.assertTrue(billing.has_feature(user, feature))
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("travel:money")).status_code, 200)
        self.assertEqual(self.client.get(reverse("travel:billing")).status_code, 404)
        self.assertEqual(self.client.post(reverse("travel:paddle_webhook")).status_code, 404)


@override_settings(**BILLING)
class PlanTests(TestCase):
    def setUp(self):
        self.ann = make_user("ann")

    def subscribe(self, user, status="active", **kw):
        return Subscription.objects.create(
            user=user, paddle_subscription_id=f"sub_{user.pk}", status=status, **kw
        )

    def test_the_price_bought_decides_the_plan(self):
        self.assertEqual(billing.plan(self.ann), "free")
        sub = self.subscribe(self.ann, price_id="pri_yearly")
        self.assertEqual(billing.plan(self.ann), "plus")
        self.assertTrue(billing.has_feature(self.ann, "group_trips"))
        self.assertFalse(billing.has_feature(self.ann, "assistant"))
        self.assertFalse(billing.has_feature(self.ann, "agent_daily"))
        sub.price_id = "pri_max_monthly"
        sub.save()
        self.assertEqual(billing.plan(self.ann), "max")
        for feature in billing.FEATURES:
            self.assertTrue(billing.has_feature(self.ann, feature), feature)
        # A price made in Paddle but not yet listed here still gives what Plus gives.
        sub.price_id = "pri_someday"
        sub.save()
        self.assertEqual(billing.plan(self.ann), "plus")
        # A lapsed subscription gives nothing, whatever it was for.
        sub.price_id, sub.status = "pri_max_yearly", "canceled"
        sub.save()
        self.assertEqual(billing.plan(self.ann), "free")

    def test_complimentary_and_staff_have_max(self):
        self.ann.profile.complimentary = True
        self.ann.profile.save()
        self.assertEqual(billing.plan(self.ann), "max")
        boss = make_user("boss")
        boss.is_staff = True
        boss.save()
        self.assertEqual(billing.plan(boss), "max")

    def test_free_user_gets_free_features_only(self):
        self.assertFalse(billing.has_feature(self.ann, "money"))
        self.client.force_login(self.ann)
        for name in ["money", "bookings", "expense_create", "booking_create"]:
            resp = self.client.get(reverse(f"travel:{name}"))
            self.assertRedirects(resp, reverse("travel:pricing"), fetch_redirect_response=False)
        data = page(self.client, reverse("travel:dashboard"))
        # The dashboard says these come with Plus, and sends no money figures.
        self.assertIs(data["props"]["has_money"], False)
        self.assertIsNone(data["props"]["bookings"])
        self.assertIsNone(data["props"]["totals"])
        self.assertIs(data["shared"]["user"]["has_money"], False)

    def test_who_has_plus(self):
        self.ann.profile.complimentary = True
        self.ann.profile.save()
        self.assertTrue(billing.has_feature(self.ann, "money"))
        bob = make_user("bob")
        bob.is_staff = True
        bob.save()
        self.assertTrue(billing.has_feature(bob, "connector"))
        cat = make_user("cat")
        sub = self.subscribe(cat, "past_due")
        self.assertTrue(billing.has_feature(cat, "money"))
        sub.status = "canceled"
        sub.save()
        self.assertFalse(billing.has_feature(cat, "money"))

    @override_settings(FREE_FOLLOW_LIMIT=1)
    def test_free_follow_limit(self):
        follow(self.ann, make_user("bob"))
        make_user("cat")
        self.client.force_login(self.ann)
        self.client.post(reverse("travel:follow_request"), {"who": "cat"})
        self.assertFalse(Follow.objects.filter(followed__username="cat").exists())
        self.subscribe(self.ann)
        self.client.post(reverse("travel:follow_request"), {"who": "cat"})
        self.assertTrue(Follow.objects.filter(followed__username="cat").exists())

    def test_downgrade_keeps_data(self):
        self.subscribe(self.ann, "canceled")
        stay = make_stay(self.ann.person, title="Kept")
        self.client.force_login(self.ann)
        page = self.client.get(reverse("travel:stay_detail", args=[stay.code]))
        self.assertContains(page, "Kept")


@override_settings(**BILLING)
class ConnectorPlanTests(TestCase):
    setUp = test_mcp.ConnectorFlow.setUp
    register = test_mcp.ConnectorFlow.register
    authorize = test_mcp.ConnectorFlow.authorize
    token = test_mcp.ConnectorFlow.token
    connect = test_mcp.ConnectorFlow.connect
    rpc = test_mcp.ConnectorFlow.rpc

    def tools(self, token):
        return [t["name"] for t in self.rpc(token, "tools/list").json()["result"]["tools"]]

    def test_the_connector_is_free_but_money_tools_need_plus(self):
        self.assertTrue(billing.has_feature(self.josh, "connector"))
        _, tokens = self.connect("read write budget", grant="read write budget")
        names = self.tools(tokens["access_token"])
        self.assertIn("get_overview", names)
        self.assertIn("plan_stay", names)
        self.assertNotIn("add_booking", names)
        self.assertNotIn("get_budget", names)
        self.josh.profile.complimentary = True
        self.josh.profile.save()
        self.assertIn("add_booking", self.tools(tokens["access_token"]))

    @override_settings(MCP_CALLS_AN_HOUR=2)
    def test_the_connector_has_an_hourly_ceiling(self):
        cache.clear()
        _, tokens = self.connect("read", grant="read")
        for _ in range(2):
            self.assertEqual(self.rpc(tokens["access_token"], "tools/list").status_code, 200)
        self.assertEqual(self.rpc(tokens["access_token"], "tools/list").status_code, 429)
        cache.clear()


@override_settings(**BILLING)
class WebhookTests(TestCase):
    def setUp(self):
        self.ann = make_user("ann")
        self.url = reverse("travel:paddle_webhook")

    def event(
        self, status="active", event_id="evt_1", occurred=None, ref=None, sub_id="sub_1", **data
    ):
        return {
            "event_id": event_id,
            "event_type": f"subscription.{'created' if event_id == 'evt_1' else 'updated'}",
            "occurred_at": (occurred or timezone.now()).isoformat(),
            "data": {
                "id": sub_id,
                "status": status,
                "customer_id": "ctm_1",
                "custom_data": {"ref": ref if ref is not None else billing.checkout_ref(self.ann)},
                "items": [{"price": {"id": "pri_monthly"}}],
                "current_billing_period": {"ends_at": "2027-01-21T00:00:00Z"},
                **data,
            },
        }

    def post(self, event, sig=None):
        body = json.dumps(event).encode()
        return self.client.post(
            self.url,
            body,
            content_type="application/json",
            HTTP_PADDLE_SIGNATURE=sig or signed(body),
        )

    def test_signature(self):
        body = b'{"a":1}'
        now = time.time()
        self.assertTrue(billing.verify_signature(signed(body, now), body, SECRET, now))
        self.assertFalse(billing.verify_signature(signed(body, now), b'{"a":2}', SECRET, now))
        self.assertFalse(billing.verify_signature(signed(body, now, "other"), body, SECRET, now))
        self.assertFalse(billing.verify_signature(signed(body, now - 3600), body, SECRET, now))
        self.assertFalse(billing.verify_signature("", body, SECRET, now))

    def test_bad_signature_rejected(self):
        resp = self.post(self.event(), sig="ts=1;h1=deadbeef")
        self.assertEqual(resp.status_code, 400)
        self.assertFalse(Subscription.objects.exists())

    def test_created_then_cancelled(self):
        self.assertEqual(self.post(self.event()).status_code, 200)
        sub = Subscription.objects.get(user=self.ann)
        self.assertEqual(
            (sub.status, sub.paddle_customer_id, sub.price_id), ("active", "ctm_1", "pri_monthly")
        )
        self.assertTrue(billing.has_feature(self.ann, "money"))
        later = timezone.now() + timedelta(minutes=5)
        cancel = self.event(
            event_id="evt_2",
            occurred=later,
            ref="",
            scheduled_change={"action": "cancel", "effective_at": "2027-01-21T00:00:00Z"},
        )
        self.post(cancel)
        sub.refresh_from_db()
        self.assertIsNotNone(sub.cancel_at)
        self.assertEqual(sub.status, "active")
        self.post(self.event("canceled", event_id="evt_3", occurred=later + timedelta(minutes=1)))
        self.assertFalse(billing.has_feature(self.ann, "money"))

    def test_retries_and_out_of_order_events(self):
        now = timezone.now()
        self.post(self.event("active", event_id="evt_2", occurred=now))
        self.post(self.event("active", event_id="evt_2", occurred=now))  # retried delivery
        self.assertEqual(BillingEvent.objects.count(), 1)
        self.post(self.event("past_due", event_id="evt_0", occurred=now - timedelta(hours=1)))
        self.assertEqual(Subscription.objects.get().status, "active")

    def test_reference_must_be_signed(self):
        self.post(self.event(ref=str(self.ann.pk)))
        self.assertFalse(Subscription.objects.exists())

    def test_lapsed_second_subscription_keeps_the_active_one(self):
        self.post(self.event())
        self.post(self.event("canceled", event_id="evt_9", sub_id="sub_2"))
        sub = Subscription.objects.get(user=self.ann)
        self.assertEqual((sub.paddle_subscription_id, sub.status), ("sub_1", "active"))


@override_settings(**BILLING)
class CheckoutAndPortalTests(TestCase):
    def setUp(self):
        self.ann = make_user("ann")

    def test_pricing_page(self):
        url = reverse("travel:pricing")
        data = props(self.client, url)
        self.assertIsNone(data["checkout"])  # signed out: nothing to pay with
        self.assertEqual(data["plan"], "free")
        plus = data["prices"]["plus"]
        self.assertEqual(
            (plus["monthly"]["amount"], plus["yearly"]["amount"], plus["yearly"]["per_month"]),
            ("€6", "€48", "€4"),
        )
        self.assertEqual(plus["yearly"]["saving"], 33)
        self.assertEqual(data["prices"]["max"]["yearly"]["per_month"], "€10")
        self.assertEqual(data["on_sale"], {"plus": True, "max": True})
        self.client.force_login(self.ann)
        data = props(self.client, url)
        self.assertEqual(data["prices"]["plus"]["yearly"]["id"], "pri_yearly")
        self.assertEqual(data["checkout"]["token"], "test_client_token")
        self.assertIs(data["checkout"]["sandbox"], True)
        self.assertEqual(billing.user_id_from_ref(data["checkout"]["ref"]), self.ann.pk)

    def test_someone_paying_changes_plan_in_paddle_not_with_a_second_checkout(self):
        Subscription.objects.create(
            user=self.ann, paddle_subscription_id="sub_1", status="active", price_id="pri_yearly"
        )
        self.client.force_login(self.ann)
        data = props(self.client, reverse("travel:pricing"))
        self.assertEqual((data["plan"], data["paying"], data["checkout"]), ("plus", True, None))

    @mock.patch("travel.billing.requests.post")
    def test_portal(self, post):
        Subscription.objects.create(
            user=self.ann,
            paddle_subscription_id="sub_1",
            paddle_customer_id="ctm_1",
            status="active",
        )
        post.return_value.json.return_value = {
            "data": {"urls": {"general": {"overview": "https://customer-portal.paddle.com/x"}}}
        }
        self.client.force_login(self.ann)
        data = props(self.client, reverse("travel:billing"))
        self.assertEqual((data["plan"], data["subscription"]["source"]), ("Plus", "paddle"))
        resp = self.client.post(reverse("travel:billing_portal"))
        self.assertRedirects(
            resp, "https://customer-portal.paddle.com/x", fetch_redirect_response=False
        )
        self.assertIn(
            "sandbox-api.paddle.com/customers/ctm_1/portal-sessions", post.call_args[0][0]
        )


class SignupTests(TestCase):
    def signup(self, **extra):
        return self.client.post(
            reverse("account_signup"),
            {
                "email": "new@example.com",
                "username": "newbie",
                "password1": "a-long-pass-phrase-9",
                "password2": "a-long-pass-phrase-9",
                **extra,
            },
        )

    def test_invite_mode_is_closed(self):
        self.assertContains(self.client.get(reverse("account_signup")), "by invitation")

    @override_settings(SIGNUP_MODE="open", ACCOUNT_EMAIL_VERIFICATION="mandatory")
    def test_open_signup_confirms_email(self):
        self.signup()
        user = get_user_model().objects.get(username="newbie")
        self.assertFalse(EmailAddress.objects.get(user=user).verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(user.person.name, "newbie")

    @override_settings(SIGNUP_MODE="open", ACCOUNT_EMAIL_VERIFICATION="mandatory")
    def test_honeypot(self):
        self.signup(website="http://spam.example")
        self.assertFalse(get_user_model().objects.filter(username="newbie").exists())

    @override_settings(SITE_NAME="Vagemo")
    def test_site_name(self):
        self.assertContains(self.client.get(reverse("travel:terms")), "Vagemo")


class AccountDataTests(TestCase):
    def setUp(self):
        self.ann = make_user("ann")
        self.bob = make_user("bob")
        make_stay(self.ann.person, title="Mine")
        make_stay(self.bob.person, title="Not mine")
        self.ann.profile.calendar_key = "secret-key-123"
        self.ann.profile.save()
        self.client.force_login(self.ann)

    def test_export(self):
        resp = self.client.post(reverse("travel:account_export"))
        self.assertEqual(resp["Content-Type"], "application/json")
        data = json.loads(resp.content)
        self.assertEqual([s["title"] for s in data["stays"]], ["Mine"])
        self.assertEqual(data["account"]["username"], "ann")
        self.assertNotIn("secret-key-123", resp.content.decode())

    def test_delete_needs_username(self):
        url = reverse("travel:account_delete")
        self.client.post(url, {"username": "bob"})
        self.assertTrue(get_user_model().objects.filter(username="ann").exists())
        resp = self.client.post(url, {"username": "ann"})
        self.assertRedirects(resp, reverse("account_login"), fetch_redirect_response=False)
        self.assertFalse(get_user_model().objects.filter(username="ann").exists())
        self.assertEqual(list(Stay.objects.values_list("title", flat=True)), ["Not mine"])

    def test_delete_blocked_while_subscribed(self):
        Subscription.objects.create(user=self.ann, paddle_subscription_id="sub_1", status="active")
        resp = post_page(self.client, reverse("travel:account_delete"), {"username": "ann"})
        self.assertEqual(resp.json()["props"]["subscription"], "active")  # "cancel it first"
        self.assertTrue(get_user_model().objects.filter(username="ann").exists())


class LegalPageTests(TestCase):
    def test_public(self):
        for name in ["terms", "privacy", "refunds", "contact", "pricing"]:
            self.assertEqual(self.client.get(reverse(f"travel:{name}")).status_code, 200, name)
