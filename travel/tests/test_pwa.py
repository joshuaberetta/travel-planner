"""The Home Screen app: manifest, service worker, the offline copy, and push."""

import base64
import json
import os
import subprocess
import sys
import time
from datetime import timedelta
from unittest import mock

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from django.core import mail
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import limits, notify, push
from travel.management.commands.push_keys import make
from travel.models import Booking, Follow, PushSubscription

from . import pages
from .factories import invite_to, make_place, make_stay, make_user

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
            invite_to(self.ann, "claims")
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
            self.assertEqual(push._post(sub, json.dumps({"title": "A title long enough"})), 201)
        sent = post.call_args
        self.assertEqual(sent.args[0], DEVICE["endpoint"])
        self.assertTrue(sent.kwargs["headers"]["authorization"].lower().startswith("vapid "))
        # Encrypted for the device. Long, so that it can't turn up in the bytes by chance.
        self.assertNotIn(b"A title long enough", sent.kwargs["data"])


class TestButtonTests(Base):
    OTHER = {**DEVICE, "endpoint": "https://web.push.apple.com/QOther"}

    def setUp(self):
        super().setUp()
        cache.clear()
        push.subscribe(self.ann, DEVICE)
        push.subscribe(self.ann, self.OTHER)
        self.client.force_login(self.ann)

    def test_it_reaches_the_device_that_asked_and_no_other(self):
        self.ann.profile.push_off = list(push.KINDS)
        self.ann.profile.save()
        with mock.patch("travel.push._post", return_value=201) as post:
            sent = self.post("push_test", {"endpoint": self.OTHER["endpoint"]})
        self.assertEqual(sent.json(), {"ok": True, "on": True})
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.args[0].endpoint, self.OTHER["endpoint"])
        self.assertIn("Test from", json.loads(post.call_args.args[1])["title"])

    def test_never_to_somebody_elses(self):
        self.client.force_login(self.bob)
        with mock.patch("travel.push._post", return_value=201) as post:
            for endpoint in (DEVICE["endpoint"], "", None, 7):
                answer = self.post("push_test", {"endpoint": endpoint})
                self.assertEqual((answer.status_code, answer.json()["on"]), (400, False))
        post.assert_not_called()
        self.client.logout()
        self.assertEqual(self.post("push_test", {"endpoint": DEVICE["endpoint"]}).status_code, 302)

    def test_it_says_what_went_wrong(self):
        asked = {"endpoint": DEVICE["endpoint"]}
        for status, words, on in (
            (403, "refused the notification (code 403)", True),
            (0, "didn't answer", True),
            (410, "aren't on for this device", False),
        ):
            with mock.patch("travel.push._post", return_value=status):
                answer = self.post("push_test", asked).json()
            self.assertIn(words, answer["error"])
            self.assertEqual(answer["on"], on)
        self.assertEqual(PushSubscription.objects.count(), 1)  # the dead one went

    def test_it_has_a_limit(self):
        with mock.patch("travel.push._post", return_value=201) as post:
            for _ in range(limits.PUSH_TESTS_AN_HOUR + 2):
                last = self.post("push_test", {"endpoint": DEVICE["endpoint"]})
        self.assertEqual(post.call_count, limits.PUSH_TESTS_AN_HOUR)
        self.assertIn("enough tests", last.json()["error"])

    def test_a_device_asks_whether_it_is_on_and_can_change_its_address(self):
        asked = {"endpoint": DEVICE["endpoint"]}
        self.assertTrue(self.post("push_device", asked).json()["on"])
        self.client.force_login(self.bob)
        self.assertFalse(self.post("push_device", asked).json()["on"])
        # Naming somebody else's address as the old one takes nothing from them.
        new = {**DEVICE, "endpoint": "https://web.push.apple.com/QNew"}
        self.post("push_subscribe", {**new, "replaces": DEVICE["endpoint"]})
        self.assertTrue(push.is_on(self.ann, DEVICE["endpoint"]))
        self.client.force_login(self.ann)
        newer = {**DEVICE, "endpoint": "https://web.push.apple.com/QNewer"}
        self.post("push_subscribe", {**newer, "replaces": DEVICE["endpoint"]})
        self.assertFalse(push.is_on(self.ann, DEVICE["endpoint"]))
        self.assertTrue(push.is_on(self.ann, newer["endpoint"]))


NONE = {"VAPID_PUBLIC_KEY": "", "VAPID_PRIVATE_KEY": "", "SECRET_KEY": "a made-up secret"}


@override_settings(**NONE)
class KeyTests(SimpleTestCase):
    """With nothing set the site makes its own pair."""

    def test_the_pair_is_the_same_everywhere_and_belongs_together(self):
        pair = push.keys()
        # Written down: another answer here would switch off every device.
        self.assertEqual(
            pair[0],
            "BHnyXVFGITngv0Tb1NvD4cVirG5AouZdntiVFx6nw-z7KW17s6w6HBfIa8eh0Q5Mqa-ZO1-drgCylS8EsOz7ReA",
        )
        code = "import django; django.setup(); from travel import push; print(*push.keys())"
        env = {
            **os.environ,
            "DJANGO_SETTINGS_MODULE": "config.settings.dev",
            "DJANGO_SECRET_KEY": NONE["SECRET_KEY"],
            "VAPID_PUBLIC_KEY": "",
            "VAPID_PRIVATE_KEY": "",
        }
        other = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, env=env, check=False
        )
        self.assertEqual(other.stdout.split(), list(pair), other.stderr[-500:])
        self.assertEqual(push._pair(push._given(pair[1])), pair)
        with override_settings(SECRET_KEY="another"):
            self.assertNotEqual(push.keys(), pair)

    def test_a_pair_that_is_set_wins_and_half_a_pair_never_mismatches(self):
        own = push.keys()
        with override_settings(**KEYS):
            self.assertEqual(push.keys(), (PUBLIC, PRIVATE))
        with override_settings(VAPID_PRIVATE_KEY=PRIVATE):
            self.assertEqual(push.keys(), (PUBLIC, PRIVATE))
        with override_settings(VAPID_PUBLIC_KEY=PUBLIC):
            self.assertEqual(push.keys(), own)
        with (
            override_settings(VAPID_PUBLIC_KEY=own[0], VAPID_PRIVATE_KEY=PRIVATE),
            self.assertLogs("travel.push", "WARNING"),
        ):
            self.assertEqual(push.keys(), (PUBLIC, PRIVATE))
        with (
            override_settings(VAPID_PRIVATE_KEY="not-a-key-at-all"),
            self.assertLogs("travel.push", "ERROR") as said,
        ):
            self.assertEqual(push.keys(), own)
        self.assertNotIn("not-a-key-at-all", str(said.output))

    def test_a_push_is_signed_with_it(self):
        from cryptography.hazmat.primitives.asymmetric import ec

        device = push._pair(ec.generate_private_key(ec.SECP256R1()))[0]
        sub = PushSubscription(
            endpoint="https://web.push.apple.com/QTest", p256dh=device, auth=push._b64(b"a" * 16)
        )
        with mock.patch("pywebpush.requests.post") as post:
            post.return_value = mock.Mock(status_code=201)
            self.assertEqual(push._post(sub, "{}"), 201)
        said = post.call_args.kwargs["headers"]["authorization"]
        token, key = (part.split("=", 1)[1] for part in said.removeprefix("vapid ").split(","))
        self.assertEqual(key.strip(), push.public_key())
        head, claims, signature = token.split(".")
        raw = lambda text: base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))  # noqa: E731
        r, s = raw(signature)[:32], raw(signature)[32:]
        point = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw(key.strip()))
        point.verify(  # raises when the signature isn't this key's
            encode_dss_signature(int.from_bytes(r, "big"), int.from_bytes(s, "big")),
            f"{head}.{claims}".encode(),
            ec.ECDSA(hashes.SHA256()),
        )
        claims = json.loads(raw(claims))
        self.assertEqual(claims["aud"], "https://web.push.apple.com")
        self.assertLessEqual(claims["exp"], time.time() + 24 * 3600)  # Apple's most
        self.assertRegex(claims["sub"], r"^(mailto:\S+@\S+|https?://)")

    def test_the_address_push_services_can_reach_us_at(self):
        site = {"SITE_URL": "https://app.example.com"}
        for given, sender, said in (
            ("", "Kiln <hello@example.com>", "mailto:hello@example.com"),
            ("", "'Kiln, Ltd <hello@example.com> '", "mailto:hello@example.com"),
            ("", "hello@example.com", "mailto:hello@example.com"),
            ("", "Travel <travel@localhost>", "https://app.example.com"),
            ("me@example.com", "x", "mailto:me@example.com"),
            ("mailto:me@example.com", "x", "mailto:me@example.com"),
            ("https://example.com/contact", "x", "https://example.com/contact"),
            ("nonsense", "Kiln <hello@example.com>", "mailto:hello@example.com"),
        ):
            with (
                self.subTest(given=given, sender=sender),
                override_settings(VAPID_SUBJECT=given, DEFAULT_FROM_EMAIL=sender, **site),
            ):
                self.assertEqual(push.subject(), said)


@override_settings(**NONE)
class NothingSetTests(Base):
    def test_a_device_can_be_turned_on_and_only_the_public_key_leaves(self):
        self.client.force_login(self.ann)
        page = self.client.get(reverse("travel:profile"))
        public, private = push.keys()
        self.assertContains(page, public)
        self.assertNotContains(page, private)
        self.assertEqual(pages.props(self.client, reverse("travel:profile"))["push"]["key"], public)
        # Nobody is on until they turn it on themselves.
        self.assertEqual(push.tell(self.ann, "people", "Hello"), 0)
        self.assertEqual(self.post("push_subscribe", DEVICE).json()["devices"], 1)
        with mock.patch("travel.push._post", return_value=201):
            self.assertEqual(push.tell(self.ann, "people", "Hello"), 1)
