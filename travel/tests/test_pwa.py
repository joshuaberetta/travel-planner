"""The Home Screen app: manifest, service worker, the offline copy, and push."""

import json
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import notify, push
from travel.management.commands.push_keys import make
from travel.models import Booking, Follow, PushSubscription

from . import pages
from .factories import make_place, make_stay, make_user

PUBLIC, PRIVATE = make()
KEYS = {"VAPID_PUBLIC_KEY": PUBLIC, "VAPID_PRIVATE_KEY": PRIVATE}
DEVICE = {
    "endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
    "keys": {"p256dh": "B" + "x" * 86, "auth": "y" * 22},
}


class Base(TestCase):
    def setUp(self):
        self.ann, self.bob = make_user("ann"), make_user("bob")
        self.today = timezone.localdate()

    def post(self, name, data):
        return self.client.post(
            reverse(f"travel:{name}"), json.dumps(data), content_type="application/json"
        )


class ShellTests(Base):
    def test_manifest_and_service_worker(self):
        data = json.loads(self.client.get("/manifest.webmanifest").content)
        self.assertEqual(
            (data["display"], data["start_url"]), ("standalone", "/?source=homescreen")
        )
        self.assertEqual([i["sizes"] for i in data["icons"]], ["192x192", "512x512", "512x512"])
        worker = self.client.get("/sw.js")
        self.assertEqual(worker["Content-Type"], "text/javascript")
        self.assertEqual(worker["Service-Worker-Allowed"], "/")
        self.assertContains(worker, "/offline/")
        self.client.force_login(self.ann)
        self.assertContains(self.client.get(reverse("travel:dashboard")), 'rel="manifest"')

    def test_the_offline_copy_has_whats_next_and_only_your_own(self):
        self.assertEqual(self.client.get("/offline/").status_code, 401)
        lisbon, tokyo = (
            make_place("Lisbon", 38.7, -9.1, "PT"),
            make_place("Tokyo", 35.6, 139.6, "JP"),
        )
        day = lambda n: self.today + timedelta(days=n)  # noqa: E731
        make_stay(self.ann.person, lisbon, day(3), day(9))
        make_stay(self.ann.person, tokyo, day(200), day(210))
        make_stay(self.bob.person, tokyo, day(3), day(9))
        Booking.objects.create(
            owner=self.ann,
            kind="flight",
            title="AMS to LIS",
            reference="XK42PQ",
            starts_at=timezone.now() + timedelta(days=3),
            start_tz="Europe/Amsterdam",
        )
        self.client.force_login(self.ann)
        page = self.client.get("/offline/")
        self.assertContains(page, "Lisbon")
        self.assertContains(page, "XK42PQ")
        self.assertNotContains(page, "Tokyo")
        self.assertNotContains(page, "<script")
        self.assertIn("no-cache", page["Cache-Control"])


@override_settings(**KEYS)
class PushTests(Base):
    def test_turning_notifications_on_and_off_for_a_device(self):
        self.assertEqual(self.post("push_subscribe", DEVICE).status_code, 302)  # signed out
        self.client.force_login(self.ann)
        state = pages.props(self.client, reverse("travel:profile"))["push"]
        self.assertEqual((state["key"], state["devices"]), (PUBLIC, 0))
        self.assertEqual(self.post("push_subscribe", DEVICE).json()["devices"], 1)
        self.assertEqual(self.post("push_subscribe", DEVICE).json()["devices"], 1)  # same device
        # Only real push services: nobody can point the server at a host of theirs.
        for endpoint in (
            "https://evil.example/push",
            "http://fcm.googleapis.com/x",
            "https://fcm.googleapis.com.evil.example/x",
        ):
            bad = self.post("push_subscribe", {**DEVICE, "endpoint": endpoint})
            self.assertEqual(bad.status_code, 400)
        self.assertEqual(
            self.post("push_unsubscribe", {"endpoint": DEVICE["endpoint"]}).json()["devices"], 0
        )

    def test_a_device_follows_whoever_signed_in_last(self):
        push.subscribe(self.ann, DEVICE)
        push.subscribe(self.bob, DEVICE)
        self.assertEqual(PushSubscription.objects.get().user, self.bob)

    def test_a_push_goes_with_the_email_and_kinds_can_be_switched_off(self):
        push.subscribe(self.ann, DEVICE)
        follow = Follow.objects.create(follower=self.bob, followed=self.ann)
        request = self.client.get("/").wsgi_request
        with mock.patch("travel.push._post", return_value=201) as post:
            notify.follow_requested(follow, request)
            sent = json.loads(post.call_args.args[1])
            self.assertEqual((sent["tag"], sent["url"]), ("people", "/people/"))
            self.assertIn("wants to follow", sent["title"])
            self.assertEqual(len(mail.outbox), 0)  # ann has no email; the push still goes
            self.assertIsNotNone(PushSubscription.objects.get().last_sent)

            self.client.force_login(self.ann)
            off = self.post("push_kinds", {"on": ["overlaps", "trips", "nonsense"]}).json()["off"]
            self.assertEqual(off, ["claims", "friends", "people"])
            post.reset_mock()
            notify.follow_requested(follow, request)
            post.assert_not_called()
            self.assertEqual(push.tell(self.ann, "trips", "Tomorrow: Lisbon", "/todo/"), 1)

    def test_a_dead_device_is_forgotten_and_trouble_never_raises(self):
        push.subscribe(self.ann, DEVICE)
        with mock.patch("travel.push._post", return_value=500):
            self.assertEqual(push.tell(self.ann, "people", "Hello"), 0)
        self.assertEqual(PushSubscription.objects.count(), 1)
        with mock.patch("travel.push._post", side_effect=RuntimeError("boom")):
            self.assertEqual(push.tell(self.ann, "people", "Hello"), 0)
        with mock.patch("travel.push._post", return_value=410):
            self.assertEqual(push.tell(self.ann, "people", "Hello"), 0)
        self.assertEqual(PushSubscription.objects.count(), 0)

    def test_the_real_sender_signs_and_encrypts(self):
        # A real subscription key pair, so the library's encryption runs; only the
        # network call is replaced.
        import base64

        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        key = (
            ec.generate_private_key(ec.SECP256R1())
            .public_key()
            .public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        )
        b64 = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=").decode()  # noqa: E731
        sub = push.subscribe(
            self.ann, {**DEVICE, "keys": {"p256dh": b64(key), "auth": b64(b"0123456789abcdef")}}
        )
        with mock.patch("pywebpush.requests.post") as post:
            post.return_value = mock.Mock(status_code=201)
            self.assertEqual(push._post(sub, json.dumps({"title": "Hi"})), 201)
        sent = post.call_args
        self.assertEqual(sent.args[0], DEVICE["endpoint"])
        self.assertTrue(sent.kwargs["headers"]["authorization"].lower().startswith("vapid "))
        self.assertNotIn(b"Hi", sent.kwargs["data"])  # encrypted for the device


class OffTests(Base):
    def test_without_keys_there_is_no_push(self):
        self.client.force_login(self.ann)
        self.assertIsNone(pages.props(self.client, reverse("travel:profile"))["push"])
        self.assertEqual(self.post("push_subscribe", DEVICE).status_code, 400)
        self.assertEqual(push.tell(self.ann, "people", "Hello"), 0)
