"""One set of rules for following: the same cases through every way of asking.
The outcome is the same whichever way it comes in."""

from datetime import timedelta

from django.contrib.messages import get_messages
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import follow_link, following, invites
from travel.models import Follow, FollowAsk, Invite
from travel.models_group import Block

from .factories import follow
from .pages import props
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
        """sam's invitation to another address, used by jody, who has an account
        and says it is theirs (a POST: the page asks first)."""
        invite, token = invites.create(self.sam, "someone@example.com")
        if invite is None:  # the wall: a made-up account can't invite at all
            return None
        self.client.force_login(self.jody)
        return self.said(self.client.post(reverse("travel:invite_accept", args=[token])))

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


@override_settings(SIGNUP_MODE="invite")
class SameLookTests(TestCase):
    """What the People page and the connector show after asking says nothing of
    whether the name or address reached an account."""

    def setUp(self):
        self.sam, self.jody, self.ana = person("sam"), person("jody"), person("ana")
        Block.objects.create(blocker=self.ana, blocked=self.sam)
        self.asked = [
            "jody", self.jody.email, "@ana", self.ana.email, "nobody-here", "nobody@example.com",
        ]  # fmt: skip
        self.client.force_login(self.sam)

    def ask_all(self):
        for who in self.asked:
            self.client.post(reverse("travel:follow_request"), {"who": who})

    def page(self):
        return props(self.client, "/people/")

    def test_only_what_was_typed(self):
        self.ask_all()
        page = self.page()
        self.assertEqual([p["name"] for p in page["pending"]], self.asked)
        self.assertEqual({len(p) for p in page["pending"]}, {3})
        self.assertEqual({p["url"].split("/")[2] for p in page["pending"]}, {"asks"})
        self.assertEqual((page["invites"], page["following"], page["blocked"]), ([], [], []))
        listed = mcp_call(self.sam, "list_follows")["structuredContent"]
        self.assertEqual([a["asked_for"] for a in listed["you_asked_to_follow"]], self.asked)
        self.assertEqual((listed["you_follow"], listed["invites_sent"]), ([], []))
        from travel.account_data import export

        data = export(self.sam)
        self.assertEqual((data["following"], data["invites_sent"]), ([], []))
        self.assertEqual([a["typed"] for a in data["asked_to_follow"]], self.asked)

    def test_the_follow_behind_it_cannot_be_looked_up(self):
        self.ask_all()
        pk = Follow.objects.get().pk
        self.assertEqual(self.client.post(f"/people/follows/{pk}/remove/").status_code, 404)
        self.assertEqual(self.client.post(f"/people/block/{self.jody.pk}/").status_code, 404)
        for tool in ("remove_follow", "block_person"):
            said = str(mcp_call(self.sam, tool, follow_id=pk, dry_run=True))
            self.assertIn("No follow with that", said)
        self.assertTrue(Follow.objects.exists())

    def test_each_can_be_cancelled(self):
        self.ask_all()
        self.assertTrue(Follow.objects.exists() and Invite.objects.exists())
        answers = set()
        for row in self.page()["pending"]:
            r = self.client.post(row["url"])
            answers.add((r.status_code, *self_said(r)))
        self.assertEqual(len(answers), 1)
        self.assertEqual(self.page()["pending"], [])
        self.assertFalse(Follow.objects.exists() or Invite.objects.exists())
        # By the connector too, and only their own.
        self.client.post(reverse("travel:follow_request"), {"who": "jody"})
        pk = FollowAsk.objects.get().pk
        self.assertIn("No request", str(mcp_call(self.ana, "remove_follow", request_id=pk)))
        mcp_call(self.sam, "remove_follow", request_id=pk)
        self.assertFalse(Follow.objects.exists())

    def test_declined_looks_the_same_and_all_go_together(self):
        self.ask_all()
        following.end(self.jody, Follow.objects.get().pk)
        self.assertEqual([p["name"] for p in self.page()["pending"]], self.asked)
        FollowAsk.objects.update(created=timezone.now() - timedelta(days=15))
        self.assertEqual(self.page()["pending"], [])

    def test_an_old_request_still_open_does_not_get_a_name(self):
        self.ask_all()
        FollowAsk.objects.update(created=timezone.now() - timedelta(days=15))
        self.assertTrue(Follow.objects.exists())
        self.assertEqual(self.page()["pending"], [])
        # The other person can still answer.
        following.approve(self.jody, Follow.objects.get().pk, "busy")
        self.assertEqual([f["person"]["name"] for f in self.page()["following"]], ["jody"])

    def test_let_in_the_line_gives_way_to_the_name(self):
        self.client.post(reverse("travel:follow_request"), {"who": "jody"})
        following.approve(self.jody, Follow.objects.get().pk, "busy")
        page = self.page()
        self.assertEqual(page["pending"], [])
        self.assertEqual(len(page["following"]), 1)

    def test_asking_twice_is_one_line(self):
        self.ask_all()
        self.ask_all()
        self.assertEqual([p["name"] for p in self.page()["pending"]], self.asked)
        self.assertEqual(Follow.objects.count(), 1)

    def test_a_name_known_when_asking_is_shown(self):
        follow(self.jody, self.sam)
        self.client.post(f"/people/follow-back/{self.jody.pk}/")
        [row] = self.page()["pending"]
        self.assertEqual(row["name"], "jody")
        self.client.post(row["url"])
        self.assertEqual(self.page()["pending"], [])


def self_said(response):
    return [str(m) for m in get_messages(response.wsgi_request)][-1:]
