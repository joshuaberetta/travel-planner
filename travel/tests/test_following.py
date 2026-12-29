"""One set of rules for following: the same cases through every way of asking.
The outcome is the same whichever way it comes in."""

from django.contrib.messages import get_messages
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from travel import follow_link, following, invites
from travel.models import Follow, Invite
from travel.models_group import Block

from .factories import follow
from .test_wall import mcp_call, person

ASKED = "wants to follow your travel plans"


@override_settings(SIGNUP_MODE="invite")
class EveryWayInTests(TestCase):
    def setUp(self):
        # sam asks to follow jody.
        self.sam, self.jody = person("sam"), person("jody")

    # --- The ways in. Each returns what the person asking is told.

    def said(self, response):
        return [str(m) for m in get_messages(response.wsgi_request)][-1:]  # the last one

    def by_name(self, who=None):
        self.client.force_login(self.sam)
        who = who or self.jody.username
        return self.said(self.client.post(reverse("travel:follow_request"), {"who": who}))

    def by_email(self):
        return self.by_name(self.jody.email)

    def by_connector(self, who=None):
        reply = mcp_call(self.sam, "follow_someone", who=who or self.jody.username)
        return reply.get("structuredContent") or reply

    def by_link(self):
        self.client.force_login(self.sam)
        here = reverse("travel:follow_join", args=[follow_link.link(self.jody)])
        return self.said(self.client.post(here))

    def by_invitation(self):
        """sam's invitation, opened by jody, who has an account."""
        invite, token = invites.create(self.sam, "someone@example.com")
        if invite is None:  # the wall: a made-up account can't invite at all
            return None
        self.client.force_login(self.jody)
        return self.said(self.client.get(reverse("travel:invite_accept", args=[token])))

    WAYS = ("by_name", "by_email", "by_connector", "by_link", "by_invitation")

    def through_each_way(self, prepare, status: str, emails: int):
        for way in self.WAYS:
            with self.subTest(way):
                Follow.objects.all().delete()
                Block.objects.all().delete()
                Invite.objects.all().delete()
                prepare()
                mail.outbox.clear()
                getattr(self, way)()
                self.assertEqual(following.state(self.sam, self.jody), status)
                told = [m for m in mail.outbox if ASKED in m.subject]
                self.assertEqual([m.to for m in told], [[self.jody.email]] * emails)
                self.assertFalse(Invite.objects.filter(email=self.jody.email).exists())

    # --- The cases

    def test_normal(self):
        self.through_each_way(lambda: None, "requested", 1)

    def test_already_asked_or_approved(self):
        self.through_each_way(lambda: follow(self.sam, self.jody, approved=False), "requested", 0)
        self.through_each_way(lambda: follow(self.sam, self.jody), "approved", 0)

    def test_the_free_plans_limit(self):
        kit = person("kit")
        # An invitation is written while there is room and opened when there is none.
        with override_settings(BILLING_ENABLED=True, FREE_FOLLOW_LIMIT=1):
            self.through_each_way(lambda: follow(self.sam, kit), "", 0)
            # Someone already asked takes no new place.
            self.through_each_way(
                lambda: follow(self.sam, self.jody, approved=False), "requested", 0
            )

    def test_refused_whoever_blocked_whom(self):
        for blocker, blocked in ((self.jody, self.sam), (self.sam, self.jody)):
            self.through_each_way(
                lambda a=blocker, b=blocked: Block.objects.create(blocker=a, blocked=b), "", 0
            )

    def test_a_closed_account(self):
        self.jody.is_active = False
        self.jody.save()
        for way in ("by_name", "by_connector", "by_link"):
            getattr(self, way)()
            self.assertEqual(following.state(self.sam, self.jody), "", way)

    def test_a_test_account_and_a_real_person(self):
        real, made_up = self.sam, person("ana", test=True)
        for self.sam, self.jody in ((real, made_up), (made_up, real)):
            self.through_each_way(lambda: None, "", 0)

    def test_yourself(self):
        self.jody = self.sam
        for way in self.WAYS:
            with self.subTest(way):
                getattr(self, way)()
                self.assertFalse(Follow.objects.exists())

    # --- What the person asking is told

    def test_the_answer_never_says_who_is_here_or_who_refused(self):
        for ask in (self.by_name, self.by_connector):
            with self.subTest(ask.__name__):
                Follow.objects.all().delete()
                Block.objects.all().delete()

                def told(who, ask=ask):
                    return str(ask(who)).replace(who, "…")

                asked = told("jody")
                self.assertTrue(Follow.objects.exists())
                Follow.objects.all().delete()
                Block.objects.create(blocker=self.jody, blocked=self.sam)
                self.assertEqual(told("jody"), asked)
                self.assertEqual(told("nobody-here"), asked)
                self.assertFalse(Follow.objects.exists())

    def test_an_address_nobody_has_is_invited_once(self):
        mail.outbox.clear()
        for ask in (self.by_name, self.by_connector):
            ask("new@example.com")
        self.assertEqual([m.to for m in mail.outbox], [["new@example.com"]])
        self.assertEqual(Invite.objects.count(), 1)

    def test_text_that_is_nobody_is_said_everywhere(self):
        self.assertEqual(self.by_name("not a name!"), ["Enter a username or email address."])
        self.assertTrue(self.by_connector("not a name!").get("isError"))
        self.assertFalse(Follow.objects.exists())

    def test_following_back_keeps_the_same_rules(self):
        follow(self.jody, self.sam)
        self.client.force_login(self.sam)
        back = reverse("travel:follow_back", args=[self.jody.pk])
        Block.objects.create(blocker=self.jody, blocked=self.sam)
        self.client.post(back)
        self.assertEqual(following.state(self.sam, self.jody), "")
        Block.objects.all().delete()
        self.client.post(back)
        self.assertEqual(following.state(self.sam, self.jody), "requested")


class AnsweringTests(TestCase):
    """Approving, changing and ending, on the website and through the connector."""

    def setUp(self):
        self.sam, self.jody, self.kit = person("sam"), person("jody"), person("kit")

    def website(self, user, what, f, **data):
        name = {"approve": "follow_approve", "level": "follow_set_level", "end": "follow_remove"}
        self.client.force_login(user)
        return self.client.post(reverse(f"travel:{name[what]}", args=[f.pk]), data)

    def connector(self, user, what, f, **data):
        tool = "remove_follow" if what == "end" else "set_follower_access"
        return mcp_call(user, tool, follow_id=f.pk, **data)

    def test_the_same_through_both(self):
        for act in (self.website, self.connector):
            with self.subTest(act.__name__):
                mail.outbox.clear()
                f = follow(self.sam, self.jody, "location", approved=False)
                # Only the person asked can answer.
                for someone in (self.sam, self.kit):
                    act(someone, "approve", f, level="full")
                f.refresh_from_db()
                self.assertEqual((f.status, mail.outbox), ("requested", []))
                act(self.jody, "approve", f, level="everything")
                f.refresh_from_db()
                self.assertEqual(f.status, "requested")
                act(self.jody, "approve", f, level="busy")
                f.refresh_from_db()
                self.assertEqual((f.status, f.level), ("approved", "busy"))
                self.assertIsNotNone(f.approved_at)
                self.assertEqual([m.to for m in mail.outbox], [[self.sam.email]])
                act(self.jody, "level", f, level="details")
                act(self.sam, "level", f, level="full")
                f.refresh_from_db()
                self.assertEqual(f.level, "details")
                act(self.kit, "end", f)
                self.assertTrue(Follow.objects.filter(pk=f.pk).exists())
                act(self.sam, "end", f)
                self.assertFalse(Follow.objects.exists())
                self.assertEqual(len(mail.outbox), 1)
