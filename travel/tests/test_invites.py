import re
from datetime import timedelta
from unittest import mock

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import invites
from travel.models import Follow, FollowAsk, Invite

from .factories import make_user
from .pages import props

User = get_user_model()


class InviteTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.jody.email = "jody@example.com"
        self.jody.save()
        self.client.force_login(self.jody)

    def invite(self, who="Lian@Example.com"):
        self.client.post(reverse("travel:follow_request"), {"who": who})
        msg = next(m for m in mail.outbox if m.to == [who.lower()])
        return re.search(r"http://testserver(/invite/\S+/)", msg.body).group(1)

    def sign_up(self, link, **over):
        self.client.logout()
        resp = self.client.get(link)
        self.assertRedirects(resp, reverse("account_signup"))
        page = self.client.get(reverse("account_signup"))
        self.assertContains(page, 'value="lian@example.com"')
        data = {
            "email": "lian@example.com",
            "username": "lian",
            "password1": "a-long-pass-123",
            "password2": "a-long-pass-123",
            **over,
        }
        return self.client.post(reverse("account_signup"), data)

    @override_settings(SIGNUP_ALERTS_TO=["owner@example.com"])
    def test_owner_hears_about_new_accounts(self):
        link = self.invite()
        mail.outbox.clear()
        self.sign_up(link)
        alert = next(m for m in mail.outbox if m.to == ["owner@example.com"])
        self.assertIn("New account: lian", alert.subject)
        self.assertIn("invited by jody", alert.body)

    def test_unknown_email_gets_an_invite(self):
        self.invite()
        invite = Invite.objects.get()
        self.assertEqual((invite.inviter, invite.email), (self.jody, "lian@example.com"))
        self.assertIn("jody invited you", mail.outbox[0].subject)
        # The token is in the email, never stored.
        self.assertNotIn(invite.token_hash, mail.outbox[0].body)

    def test_full_signup_through_invite(self):
        link = self.invite()
        mail.outbox.clear()
        resp = self.sign_up(link)
        self.assertEqual(resp.status_code, 302)
        lian = User.objects.get(username="lian")
        self.assertTrue(EmailAddress.objects.get(user=lian).verified)
        invite = Invite.objects.get()
        self.assertEqual(invite.accepted_by, lian)
        follow = Follow.objects.get()
        self.assertEqual(
            (follow.follower, follow.followed, follow.status), (self.jody, lian, "requested")
        )
        subjects = sorted(m.subject for m in mail.outbox)
        self.assertTrue(any("lian joined from your invite" in s for s in subjects))
        self.assertTrue(any("jody wants to follow" in s for s in subjects))
        # Single use.
        self.client.logout()
        self.assertEqual(self.client.get(link).status_code, 404)
        self.assertEqual(self.client.get(reverse("account_signup")).status_code, 200)
        self.assertContains(self.client.get(reverse("account_signup")), "Sign-up is by invitation")

    def test_signup_closed_without_invite(self):
        self.client.logout()
        resp = self.client.post(
            reverse("account_signup"),
            {
                "email": "x@example.com",
                "username": "x",
                "password1": "a-long-pass-123",
                "password2": "a-long-pass-123",
            },
        )
        self.assertFalse(User.objects.filter(username="x").exists())
        self.assertContains(resp, "Sign-up is by invitation")

    def test_login_page_has_no_signup_link(self):
        self.client.logout()
        resp = self.client.get(reverse("account_login"))
        self.assertNotContains(resp, reverse("account_signup"))
        self.assertContains(resp, "Sign-up is by invitation")

    def test_new_user_can_ask_to_follow_back_from_the_request(self):
        self.sign_up(self.invite())
        [request] = props(self.client, reverse("travel:people"))["requests"]
        self.assertEqual(
            request["follow_back_url"], reverse("travel:follow_back", args=[self.jody.pk])
        )
        self.client.post(reverse("travel:follow_back", args=[self.jody.pk]))
        self.assertTrue(
            Follow.objects.filter(follower__username="lian", followed=self.jody).exists()
        )

    def test_bad_and_expired_links(self):
        self.client.logout()
        self.assertEqual(self.client.get("/invite/nonsense/").status_code, 404)
        self.client.force_login(self.jody)
        link = self.invite()
        later = timezone.now() + timedelta(minutes=1)
        with self.settings(INVITE_DAYS=0), mock.patch("django.utils.timezone.now", lambda: later):
            self.client.logout()
            self.assertEqual(self.client.get(link).status_code, 404)

    def test_existing_user_gets_a_follow_request_not_an_invite(self):
        lian = make_user("lian")
        lian.email = "lian@example.com"
        lian.save()
        self.client.post(reverse("travel:follow_request"), {"who": "lian@example.com"})
        self.assertFalse(Invite.objects.exists())
        self.assertTrue(Follow.objects.filter(follower=self.jody, followed=lian).exists())

    def test_same_message_either_way(self):
        a = self.client.post(
            reverse("travel:follow_request"), {"who": "new@example.com"}, follow=True
        )
        b = self.client.post(reverse("travel:follow_request"), {"who": "nobody"}, follow=True)
        msg = "If they have an account, they've been sent your request"
        self.assertContains(a, msg)
        self.assertContains(b, msg)

    def test_no_duplicate_invites_and_a_cap(self):
        self.invite()
        self.client.post(reverse("travel:follow_request"), {"who": "lian@example.com"})
        self.assertEqual(Invite.objects.count(), 1)
        with self.settings(INVITE_MAX_PENDING=1):
            self.client.post(reverse("travel:follow_request"), {"who": "other@example.com"})
        self.assertEqual(Invite.objects.count(), 1)

    def test_cancel_invite(self):
        link = self.invite()
        invite = Invite.objects.get()
        ask = FollowAsk.objects.get()
        self.assertContains(self.client.get(reverse("travel:people")), ask.typed)
        # By the invite itself it isn't there: that would say who has an account.
        own = self.client.post(reverse("travel:invite_cancel", args=[invite.pk]))
        self.assertEqual(own.status_code, 404)
        other = make_user("eve")
        self.client.force_login(other)
        resp = self.client.post(reverse("travel:follow_ask_cancel", args=[ask.pk]))
        self.assertEqual(resp.status_code, 404)
        self.client.force_login(self.jody)
        self.client.post(reverse("travel:follow_ask_cancel", args=[ask.pk]))
        self.assertFalse(Invite.objects.exists())
        self.client.logout()
        self.assertEqual(self.client.get(link).status_code, 404)

    def test_signed_in_user_accepts_for_their_account(self):
        link = self.invite()
        eve = make_user("eve")
        self.client.force_login(eve)
        self.client.get(link)  # sent to another address: asked first (test_joining.py)
        self.assertRedirects(self.client.post(link), reverse("travel:people"))
        self.assertTrue(Follow.objects.filter(follower=self.jody, followed=eve).exists())
        self.assertEqual(Invite.objects.get().accepted_by, eve)

    @override_settings(SIGNUP_MODE="closed")
    def test_closed_mode_sends_no_invites(self):
        self.client.post(reverse("travel:follow_request"), {"who": "lian@example.com"})
        self.assertFalse(Invite.objects.exists())
        self.assertEqual(mail.outbox, [])
        self.assertNotContains(self.client.get(reverse("travel:people")), "invite to join")

    def test_closed_mode_refuses_old_links(self):
        link = self.invite()
        with self.settings(SIGNUP_MODE="closed"):
            self.client.logout()
            self.assertEqual(self.client.get(link).status_code, 404)

    def test_inviting_yourself_by_email_does_nothing(self):
        self.client.post(reverse("travel:follow_request"), {"who": "jody@example.com"})
        self.assertFalse(Invite.objects.exists())
        self.assertFalse(Follow.objects.exists())

    def test_pending_helper(self):
        invite, token = invites.create(self.jody, "a@example.com")
        self.assertEqual(invites.find(token), invite)
        self.assertIsNone(invites.find(token + "x"))
