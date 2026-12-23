"""The back office beyond the queue: accounts, newsletters and Paddle."""

from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import billing, calendar, mcp, office
from travel.models import NewsletterSubscriber, Profile, Proposal, Subscription
from travel.services import ServiceError

from . import pages
from .factories import make_user

LETTER = {
    "subject": "Where to go in March",
    "body": "Three places at their best next month, and what is new on Vagemo.",
    "translations": {
        "fr": {
            "subject": "Où aller en mars",
            "body": "Trois endroits à leur meilleur le mois prochain, et les nouveautés.",
        }
    },
}


class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.boss = get_user_model().objects.create_superuser("boss", "b@example.com", "pw-1234567")
        self.ann, self.bob = make_user("ann"), make_user("bob")
        self.url = reverse("travel:office")

    def propose(self, kind, payload, title="A proposal to weigh"):
        return office.propose(self.boss, kind, title, "Why.", payload, agent="support")

    def call(self, name, arguments=None, user=None):
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
        return mcp.handle(message, user or self.boss, {"read", "office"}, "mcp:test")


class AccountTests(Base):
    def test_finding_and_suspending_an_account(self):
        self.client.force_login(self.boss)
        found = pages.props(self.client, self.url + "?q=ann")["accounts"]
        self.assertEqual([(a["username"], a["suspended"]) for a in found], [("ann", False)])
        self.assertEqual(pages.props(self.client, self.url)["accounts"], [])
        prof = Profile.objects.get(user=self.ann)
        prof.calendar_key = calendar.new_key()
        prof.save()
        token = calendar.token_for(prof)
        self.assertIsNotNone(calendar.profile_for_token(token))
        self.client.post(self.url, {"do": "suspend", "username": "ann"})
        self.ann.refresh_from_db()
        self.assertFalse(self.ann.is_active)
        self.assertTrue(pages.props(self.client, self.url + "?q=ann")["accounts"][0]["suspended"])
        self.assertIsNone(calendar.profile_for_token(token))
        # Signed out everywhere: the session no longer counts.
        other = self.client_class()
        other.force_login(self.ann)
        self.assertEqual(other.get(reverse("travel:dashboard")).status_code, 302)
        self.client.post(self.url, {"do": "restore", "username": "ann"})
        self.ann.refresh_from_db()
        self.assertTrue(self.ann.is_active)

    def test_free_access_and_who_cant_be_suspended(self):
        self.client.force_login(self.boss)
        self.client.post(self.url, {"do": "free", "username": "bob"})
        with override_settings(BILLING_ENABLED=True):
            self.assertEqual(billing.plan(get_user_model().objects.get(pk=self.bob.pk)), "max")
            self.client.post(self.url, {"do": "unfree", "username": "bob"})
            self.assertEqual(billing.plan(get_user_model().objects.get(pk=self.bob.pk)), "free")
        with self.assertRaises(ServiceError):
            office.suspend(self.boss, self.boss)
        self.client.force_login(self.ann)
        self.assertEqual(
            self.client.post(self.url, {"do": "suspend", "username": "bob"}).status_code, 404
        )
        self.bob.refresh_from_db()
        self.assertTrue(self.bob.is_active)

    def test_an_agent_proposes_and_a_person_suspends(self):
        reply = self.call(
            "office_propose",
            {
                "kind": "suspend_account",
                "title": "Suspend bob for spam",
                "payload": {"username": "bob"},
            },
        )
        pk = reply["result"]["structuredContent"]["proposal"]["id"]
        self.bob.refresh_from_db()
        self.assertTrue(self.bob.is_active)
        bad = self.call(
            "office_propose",
            {
                "kind": "suspend_account",
                "title": "Suspend nobody",
                "payload": {"username": "nobody"},
            },
        )
        self.assertTrue(bad["result"]["isError"])
        done = office.decide(self.boss, pk, True)
        self.assertEqual(done.status, "done")
        self.bob.refresh_from_db()
        self.assertFalse(self.bob.is_active)
        seen = self.call("office_account", {"who": "bob"})["result"]["structuredContent"]
        self.assertTrue(seen["suspended"])


class NewsletterTests(Base):
    def setUp(self):
        super().setUp()
        now = timezone.now()
        make = NewsletterSubscriber.objects.create
        make(email="en@example.com", language="en", confirmed_at=now)
        make(email="fr@example.com", language="fr", confirmed_at=now)
        make(email="unconfirmed@example.com", language="en")
        make(email="left@example.com", language="en", confirmed_at=now, unsubscribed_at=now)

    def test_a_newsletter_goes_out_only_when_approved(self):
        p = self.propose("newsletter", LETTER, "March newsletter")
        mail.outbox.clear()
        self.client.force_login(self.boss)
        waiting = pages.props(self.client, self.url)["waiting"][0]
        self.assertEqual((waiting["readers"], waiting["by_app"]), (2, True))
        self.client.post(self.url, {"do": "test", "id": p.pk})
        self.assertEqual([m.to for m in mail.outbox], [["b@example.com"]])
        self.assertIn("[test] Where to go in March", mail.outbox[0].subject)
        mail.outbox.clear()
        self.client.post(self.url, {"do": "approve", "id": p.pk})
        sent = {m.to[0]: m for m in mail.outbox}
        self.assertEqual(set(sent), {"en@example.com", "fr@example.com"})
        self.assertIn("Où aller en mars", sent["fr@example.com"].subject)
        self.assertIn("Three places", sent["en@example.com"].body)
        self.assertIn("/newsletter/unsubscribe/", sent["en@example.com"].body)
        self.assertIn("List-Unsubscribe", sent["en@example.com"].extra_headers)
        p.refresh_from_db()
        self.assertEqual((p.status, p.result), ("done", "Sent to 2 of 2 confirmed addresses."))
        # Deciding twice sends nothing more.
        with self.assertRaises(ServiceError):
            office.decide(self.boss, p.pk, True)

    def test_a_newsletter_needs_a_subject_and_a_body(self):
        for payload in (
            {},
            {"subject": "Hi", "body": "x" * 60},
            {**LETTER, "translations": {"xx": LETTER}},
        ):
            with self.assertRaises(ServiceError):
                self.propose("newsletter", payload)
        declined = office.decide(self.boss, self.propose("newsletter", LETTER).pk, False)
        self.assertEqual(declined.status, "declined")
        self.assertEqual([m for m in mail.outbox if "March" in m.subject], [])


@override_settings(PADDLE_API_KEY="key", PADDLE_ENV="sandbox")
class PaddleTests(Base):
    def setUp(self):
        super().setUp()
        Subscription.objects.create(user=self.ann, paddle_subscription_id="sub_1", status="active")

    def reply(self, data, status=200):
        return mock.Mock(status_code=status, json=lambda: data)

    def test_cancelling_and_refunding_go_to_paddle_on_approval(self):
        cancel = self.propose("cancel_plan", {"username": "ann"}, "Cancel ann's plan")
        refund = self.propose("refund_payment", {"username": "ann"}, "Refund ann: charged twice")
        with mock.patch("travel.billing.requests.request") as request:
            request.return_value = self.reply({"data": {}})
            self.assertEqual(request.call_count, 0)
            done = office.decide(self.boss, cancel.pk, True)
            method, where = request.call_args.args
            self.assertEqual(
                (method, where),
                ("POST", "https://sandbox-api.paddle.com/subscriptions/sub_1/cancel"),
            )
            self.assertEqual(
                request.call_args.kwargs["json"], {"effective_from": "next_billing_period"}
            )
            self.assertIn("end with the paid period", done.result)

            request.side_effect = [
                self.reply({"data": [{"id": "txn_9"}]}),
                self.reply({"data": {"status": "pending_approval"}}),
            ]
            done = office.decide(self.boss, refund.pk, True)
            sent = request.call_args.kwargs["json"]
            self.assertEqual(
                (sent["action"], sent["type"], sent["transaction_id"]), ("refund", "full", "txn_9")
            )
            self.assertIn("pending_approval", done.result)

    def test_a_refusal_from_paddle_leaves_the_proposal_waiting(self):
        refund = self.propose("refund_payment", {"username": "ann"}, "Refund ann: charged twice")
        with mock.patch("travel.billing.requests.request") as request:
            request.return_value = self.reply({"error": {"detail": "transaction not found"}}, 404)
            with self.assertRaises(ServiceError) as raised:
                office.decide(self.boss, refund.pk, True)
        self.assertIn("transaction not found", str(raised.exception))
        self.assertEqual(Proposal.objects.get(pk=refund.pk).status, "waiting")
        nobody = self.propose("cancel_plan", {"username": "bob"}, "Cancel bob's plan")
        with self.assertRaises(ServiceError):
            office.decide(self.boss, nobody.pk, True)


class SwitchTests(Base):
    def test_the_profile_switches_getting_started_emails_off(self):
        self.client.force_login(self.ann)
        url = reverse("travel:profile")
        fields = pages.props(self.client, url)["form"]["fields"]
        names = [f["name"] for f in fields] if isinstance(fields, list) else list(fields)
        self.assertIn("getting_started_emails", names)
        self.assertTrue(Profile.objects.get(user=self.ann).getting_started_emails)
        self.client.post(
            url,
            {
                "name": "Ann",
                "colour": "#2563eb",
                "overlap_radius_km": 50,
                "overlap_emails": "weekly",
                "reach_out_weeks": 2,
                "home_currency": "EUR",
            },
        )
        self.assertFalse(Profile.objects.get(user=self.ann).getting_started_emails)
