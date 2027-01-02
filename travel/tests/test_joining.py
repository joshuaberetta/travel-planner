"""The whole way in for someone new: from the homepage's waiting list to a
first overlap and a first trip together, as one person would click it. Then
each way an invitation can go wrong."""

import re
from datetime import timedelta

from allauth.account.models import EmailAddress
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import invites, notify
from travel.models import Follow, Invite, NewsletterSubscriber, Stay, Trip, TripMember

from .factories import make_place, make_stay
from .pages import props

User = get_user_model()
PASSWORD = "a-long-pass-123"
HOME = "https://home.example"


@override_settings(HOME_URL=HOME, SITE_URL="http://testserver")
class Base(TestCase):
    def setUp(self):
        cache.clear()
        self.owner = User.objects.create_superuser("jody", "jody@example.com", "pw-1234567")
        self.boss, self.new = Client(), Client()
        self.boss.force_login(self.owner)

    def emailed(self, to, path):
        """The newest link of this kind sent to them, as they would open it."""
        for message in reversed(mail.outbox):
            if message.to == [to] and (
                found := re.search(rf"http://testserver({path})", message.body)
            ):
                return found.group(1)
        raise AssertionError(f"No {path} sent to {to}")

    def invited(self, email="lian@example.com"):
        """A waiting-list invitation's link."""
        s = NewsletterSubscriber.objects.create(email=email, confirmed_at=timezone.now())
        self.boss.post(reverse("travel:office_joining"), {"do": "invite", "id": s.pk})
        return self.emailed(email, r"/invite/\S+/")

    def asked(self, email="lian@example.com"):
        """The link of an ordinary one: the owner asked to follow an address."""
        self.boss.post(reverse("travel:follow_request"), {"who": email})
        return self.emailed(email, r"/invite/\S+/")

    def sign_up(self, client, username="lian", email="lian@example.com"):
        return client.post(
            reverse("account_signup"),
            {"email": email, "username": username, "password1": PASSWORD, "password2": PASSWORD},
        )

    def gone(self, client, link) -> dict:
        response = client.get(link, HTTP_X_PAGE="1")
        self.assertEqual(response.status_code, 404)
        return response.json()["props"]


class JourneyTests(Base):
    def test_from_the_waiting_list_to_a_trip_together(self):
        new, boss = self.new, self.boss
        # The homepage's form, and the one email that asks them to confirm.
        new.post("/newsletter/", {"email": "lian@example.com"})
        entry = NewsletterSubscriber.objects.get()
        office = reverse("travel:office_joining")
        boss.post(office, {"do": "invite", "id": entry.pk})
        self.assertFalse(Invite.objects.exists())  # not before they confirm
        new.post(self.emailed("lian@example.com", r"/newsletter/confirm/\S+/"))
        boss.post(office, {"do": "invite", "id": entry.pk})

        # The invitation's link opens sign-up, filled in, with the terms.
        opened = new.get(self.emailed("lian@example.com", r"/invite/\S+/"), follow=True)
        self.assertContains(opened, 'value="lian@example.com"')
        self.assertContains(opened, reverse("travel:terms"))
        self.assertContains(opened, reverse("travel:privacy"))
        self.assertRedirects(self.sign_up(new), reverse("travel:welcome"))
        lian = User.objects.get(username="lian")
        self.assertTrue(EmailAddress.objects.get(user=lian).verified)  # nothing more to confirm
        self.assertFalse(Follow.objects.exists())
        for name in ("timeline", "dashboard", "profile", "people", "stay_create"):
            self.assertEqual(new.get(reverse(f"travel:{name}")).status_code, 200, name)

        # A first stay, with the form's own starting values.
        start = timezone.localdate() + timedelta(days=60)
        form = props(new, reverse("travel:stay_create"))["form"]["fields"]
        lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        saved = new.post(
            reverse("travel:stay_create"),
            {
                k: f["value"] or ""
                for k, f in form.items()
                if not isinstance(f["value"], dict | list)
            }
            | {
                "place_id": lisbon.pk,
                "start_date": start.isoformat(),
                "end_date": (start + timedelta(days=7)).isoformat(),
            },
        )
        stay = Stay.objects.get(person=lian.person)
        self.assertRedirects(saved, reverse("travel:stay_detail", args=[stay.code]))
        make_stay(
            self.owner.person,
            lisbon,
            start + timedelta(days=3),
            start + timedelta(days=10),
            visibility="friends",
        )

        # They follow each other, at Location.
        people = reverse("travel:people")
        new.post(reverse("travel:follow_request"), {"who": "jody"})
        [request] = props(boss, people)["requests"]
        level = {"level": "location"}
        boss.post(reverse("travel:follow_approve", args=[request["id"]]), level)
        boss.post(reverse("travel:follow_back", args=[lian.pk]))
        [request] = props(new, people)["requests"]
        said = new.post(reverse("travel:follow_approve", args=[request["id"]]), level, follow=True)
        # A first stay is "Only me", so they are told why nobody sees it, and can change that.
        self.assertContains(said, "1 upcoming stay of yours is set to")
        self.assertNotIn("Lisbon", str(props(boss, reverse("travel:overlaps"))))
        with self.captureOnCommitCallbacks(execute=True):
            new.post(reverse("travel:stays_share"))

        # Both see that their plans cross.
        for client, other in ((new, "jody"), (boss, "lian")):
            shown = str(props(client, reverse("travel:overlaps")))
            self.assertIn("Lisbon", shown)
            self.assertIn(other, shown)

        # And a trip together, by invitation.
        trip = Trip.objects.create(owner=self.owner, title="Coast walk")
        boss.post(reverse("travel:group_start", args=[trip.code]), {"understood": "on"})
        boss.post(
            reverse("travel:group_people", args=[trip.code]),
            {"invite-who": lian.pk, "invite-role": "member"},
        )
        join = self.emailed("lian@example.com", r"/trips/join/\S+/")
        self.assertEqual(props(new, join)["invitation"]["trip"], "Coast walk")
        there = reverse("travel:group_trip", args=[trip.code])
        self.assertRedirects(new.post(join, {"answer": "accept"}), there)
        self.assertEqual(TripMember.objects.get(user=lian).status, "joined")
        row = props(boss, office)["waitlist"]["people"][0]
        self.assertEqual(row["status"], "joined")


class WrongTurnTests(Base):
    def test_an_expired_link(self):
        link = self.invited()
        Invite.objects.update(created=timezone.now() - timedelta(days=15))
        self.assertContains(self.new.get(link), "InviteInvalid", status_code=404)
        self.assertFalse(self.gone(self.new, link)["used"])
        # Opened in time and sent too late, it makes no account either.
        Invite.objects.update(created=timezone.now())
        self.new.get(link)
        Invite.objects.update(created=timezone.now() - timedelta(days=15))
        self.assertContains(self.sign_up(self.new), "Sign-up is by invitation")
        self.assertFalse(User.objects.filter(username="lian").exists())

    def test_a_link_used_twice(self):
        link, second = self.invited(), Client()
        second.get(link)  # open in two browsers
        self.new.get(link)
        self.sign_up(self.new)
        self.assertRedirects(self.new.get(link), reverse("travel:timeline"))  # their own, again
        self.assertContains(
            self.sign_up(second, "other", "other@example.com"), "Sign-up is by invitation"
        )
        self.assertTrue(self.gone(second, link)["used"])
        self.assertEqual(User.objects.count(), 2)

    def test_an_address_that_has_an_account(self):
        for link in (self.invited(), self.asked()):
            lian = User.objects.filter(username="lian").first()
            if lian is None:
                lian = User.objects.create_user("lian", "lian@example.com", PASSWORD)
            opened = self.new.get(link, follow=True)
            self.assertContains(opened, "lian@example.com already has an account")
            self.assertIn(reverse("account_login"), opened.redirect_chain[-1][0])
        # Signing in there finishes what the ordinary one was for.
        login = opened.redirect_chain[-1][0]
        after = login.split("next=")[1].replace("%2F", "/")
        done = self.new.post(
            reverse("account_login"),
            {"login": "lian", "password": PASSWORD, "next": after},
            follow=True,
        )
        self.assertEqual(done.status_code, 200)
        self.assertEqual(Follow.objects.get().followed, lian)
        self.assertEqual(Invite.objects.get(subscriber=None).accepted_by, lian)
        self.assertIsNone(Invite.objects.exclude(subscriber=None).get().accepted_at)

    def test_signed_in_as_someone_else(self):
        robin = User.objects.create_user("robin", "robin@example.com", PASSWORD)
        self.new.force_login(robin)
        link = self.invited("ana@example.com")
        page = props(self.new, link)
        self.assertEqual((page["username"], page["by"]), ("robin", None))
        self.new.post(link)  # the button isn't there; neither is the way
        link = self.asked()
        self.assertEqual(props(self.new, link)["by"], notify.display_name(self.owner))
        self.assertFalse(Invite.objects.filter(accepted_at__isnull=False).exists())
        self.assertFalse(Follow.objects.exists())
        # Out and in again as someone new, from the same link.
        out = self.new.post(reverse("account_logout"), {"next": link}, follow=True)
        self.assertEqual(out.redirect_chain[-1][0], reverse("account_signup"))
        # Or theirs after all: the request comes to the account they have.
        self.new.force_login(robin)
        self.assertRedirects(self.new.post(link), reverse("travel:people"))
        self.assertEqual(Follow.objects.get().followed, robin)
        self.assertIsNone(invites.find(link.split("/")[2]))

    def test_the_address_is_the_one_invited(self):
        opened = self.new.get(self.invited(), follow=True)
        self.assertContains(opened, "Your invitation works.")
        self.assertContains(opened, "Your invitation was sent to this address")
        self.assertContains(opened, "disabled")
        # Whatever is posted: only the invited address has been shown to be theirs.
        self.sign_up(self.new, email="other@example.com")
        user = User.objects.get(username="lian")
        self.assertEqual(user.email, "lian@example.com")
        self.assertEqual(list(user.emailaddress_set.values_list("email", flat=True)), [user.email])

    def test_password_rules_come_only_when_one_is_broken(self):
        page = self.new.get(self.invited(), follow=True).content.decode()
        self.assertNotIn("too similar", page)
        self.assertNotIn("password2", page)
        reply = self.new.post(
            reverse("account_signup"), {"username": "lian", "password1": "12345678"}
        ).content.decode()
        self.assertIn("This password is entirely numeric.", reply)

    def test_what_is_wrong_stands_under_its_field(self):
        self.new.get(self.invited())
        User.objects.create_user("lian", "other@example.com", PASSWORD)
        body = self.sign_up(self.new).content.decode()
        self.assertLess(body.index('name="username"'), body.index("username already exists"))
        self.assertLess(body.index("username already exists"), body.index('name="password1"'))
