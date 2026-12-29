"""Cards for Apple Wallet and Google Wallet, with keys made for the test."""

import base64
import io
import json
import subprocess
import tempfile
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID
from django.core.cache import cache
from django.core.management import call_command
from django.test import override_settings

from travel import wallet
from travel.models import Event

from .factories import make_group_trip, share
from .test_details import NOTE, Base

PASS_TYPE = "pass.com.example.plan"


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _named(name: str, uid: str = "") -> x509.Name:
    parts = [x509.NameAttribute(NameOID.COMMON_NAME, name)]
    return x509.Name(parts + ([x509.NameAttribute(NameOID.USER_ID, uid)] if uid else []))


def _signed(subject, issuer, public, signer, days=(-400, 400)):
    now = datetime.now(UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(public)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now + timedelta(days=days[0]))
        .not_valid_after(now + timedelta(days=days[1]))
        .add_extension(x509.BasicConstraints(ca=subject == issuer, path_length=None), True)
        .sign(signer, hashes.SHA256())
    )


CA_KEY, KEY = _key(), _key()
CA = _signed(_named("Made-up CA"), _named("Made-up CA"), CA_KEY.public_key(), CA_KEY)


def _p12(**more) -> str:
    certificate = _signed(
        _named("Made-up pass", PASS_TYPE), CA.subject, KEY.public_key(), CA_KEY, **more
    )
    data = pkcs12.serialize_key_and_certificates(
        b"pass", KEY, certificate, None, serialization.BestAvailableEncryption(b"abc123")
    )
    return base64.b64encode(data).decode()


APPLE = {
    "APPLE_WALLET_PASS_TYPE_ID": PASS_TYPE,
    "APPLE_WALLET_TEAM_ID": "TEAM123456",
    "APPLE_WALLET_P12": _p12(),
    "APPLE_WALLET_P12_PASSWORD": "abc123",
    "APPLE_WALLET_WWDR": base64.b64encode(CA.public_bytes(serialization.Encoding.DER)).decode(),
}
GOOGLE = {
    "GOOGLE_WALLET_ISSUER_ID": "3388000000000000000",
    "GOOGLE_WALLET_KEY": base64.b64encode(
        json.dumps(
            {
                "client_email": "cards@example.iam.gserviceaccount.com",
                "private_key": KEY.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                ).decode(),
            }
        ).encode()
    ).decode(),
}


class WalletBase(Base):
    def setUp(self):
        super().setUp()
        cache.clear()

    def card(self, user, item, kind="booking"):
        self.client.force_login(user)
        return self.client.get(self.url("wallet_apple", kind, item.code))

    def unzip(self, got) -> dict:
        self.assertEqual(got.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(got.content)) as archive:
            return {n: archive.read(n) for n in archive.namelist()}


class OffTests(WalletBase):
    def test_without_keys_there_is_no_button_link_or_address(self):
        b = self.booking()
        data = self.see(self.ana, self.url("booking_detail", b.code))
        self.assertEqual(data["wallet"], {})
        self.assertNotIn("wallet_cards", self.call("list_bookings")["bookings"][0])
        for name in ("wallet_apple", "wallet_google"):
            got = self.client.get(self.url(name, "booking", b.code))
            self.assertEqual(got.status_code, 404)

    def test_a_broken_wrong_or_old_key_counts_as_off(self):
        other = _signed(_named("Other"), _named("Other"), CA_KEY.public_key(), CA_KEY)
        other = base64.b64encode(other.public_bytes(serialization.Encoding.DER)).decode()
        for wrong in (
            {"APPLE_WALLET_P12": "bm9wZQ=="},
            {"APPLE_WALLET_P12_PASSWORD": "wrong"},
            {"APPLE_WALLET_PASS_TYPE_ID": "pass.com.example.other"},
            {"APPLE_WALLET_WWDR": other},
            {"APPLE_WALLET_P12": _p12(days=(-400, -10))},
            {"APPLE_WALLET_TEAM_ID": ""},
        ):
            with self.subTest(list(wrong)), override_settings(**(APPLE | wrong)):
                self.assertFalse(wallet.apple_ready())

    def test_the_check_says_what_is_wrong_and_shows_no_key(self):
        out = io.StringIO()
        with override_settings(**APPLE):
            call_command("wallet_check", stdout=out)
        self.assertIn("Apple Wallet: ready. The certificate runs out on", out.getvalue())
        self.assertIn("Google Wallet: off, no key set.", out.getvalue())
        out = io.StringIO()
        with override_settings(**(APPLE | {"APPLE_WALLET_P12_PASSWORD": "wrong"})):
            call_command("wallet_check", stdout=out)
        self.assertIn("can't be read", out.getvalue())
        self.assertNotIn("wrong", out.getvalue())


@override_settings(**APPLE)
class AppleTests(WalletBase):
    def test_a_train_is_a_boarding_card_without_private_things(self):
        b = self.booking(seat="14A", link="https://example.com/mine")
        got = self.card(self.ana, b)
        self.assertEqual(got["Content-Type"], "application/vnd.apple.pkpass")
        files = self.unzip(got)
        said = json.loads(files["pass.json"])
        fields = said["boardingPass"]
        self.assertEqual(fields["transitType"], "PKTransitTypeTrain")
        self.assertEqual([f["value"] for f in fields["primaryFields"]], ["Lisbon", "Porto"])
        self.assertIn("10:05 WET", fields["secondaryFields"][0]["value"])
        self.assertEqual([f["value"] for f in fields["auxiliaryFields"]], ["QX7-TEST", "14A"])
        text = files["pass.json"].decode()
        self.assertIn(self.url("booking_detail", b.code), text)
        self.assertIn("Not a ticket.", text)
        for hidden in ("42.50", NOTE, "+351", "example.com/mine"):
            self.assertNotIn(hidden, text)

    def test_the_signature_holds(self):
        files = self.unzip(self.card(self.ana, self.booking()))
        manifest = json.loads(files["manifest.json"])
        self.assertEqual(set(manifest), set(files) - {"manifest.json", "signature"})
        self.assertTrue({"icon.png", "icon@2x.png", "logo.png"} <= set(manifest))
        with tempfile.TemporaryDirectory() as folder:
            at = Path(folder)
            (at / "ca.pem").write_bytes(CA.public_bytes(serialization.Encoding.PEM))
            (at / "manifest").write_bytes(files["manifest.json"])
            (at / "signature").write_bytes(files["signature"])
            done = subprocess.run(
                "openssl smime -verify -binary -inform DER -in signature -content manifest "
                "-CAfile ca.pem -purpose any".split(),
                cwd=folder,
                capture_output=True,
            )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_flight_says_it_is_not_the_boarding_pass(self):
        b = self.booking(kind="flight", origin="Lisbon (LIS)", destination="Porto (OPO)")
        said = json.loads(self.unzip(self.card(self.ana, b))["pass.json"])
        ends = said["boardingPass"]["primaryFields"]
        self.assertEqual(
            [(f["label"], f["value"]) for f in ends], [("Lisbon", "LIS"), ("Porto", "OPO")]
        )
        self.assertIn("Not a boarding pass.", said["description"])

    def test_a_room_and_a_table_have_their_own_shapes(self):
        for kind, shape in (("lodging", "generic"), ("restaurant", "eventTicket")):
            with self.subTest(kind):
                b = self.booking(
                    kind=kind, title=kind, reference="", origin="", destination="Rua das Flores 12"
                )
                said = json.loads(self.unzip(self.card(self.ana, b))["pass.json"])
                self.assertIn("Rua das Flores 12", json.dumps(said[shape]))

    def test_only_who_sees_it_in_full_makes_one(self):
        b = self.booking()
        event = Event.objects.create(
            person=self.ana.person,
            stay=self.stay,
            title="Tile fair",
            start_date=self.stay.start_date,
            end_date=self.stay.start_date,
            notes=NOTE,
        )
        follow = share(self.ana, self.bo, "full")
        self.assertNotIn(NOTE, self.unzip(self.card(self.bo, event, "event"))["pass.json"].decode())
        self.unzip(self.card(self.bo, b))
        follow.level = "details"
        follow.save()
        for user in (self.bo, self.kit):
            self.assertEqual(self.card(user, b).status_code, 404)
            self.assertEqual(self.card(user, event, "event").status_code, 404)
        data = self.see(self.bo, self.url("event_detail", event.code))
        self.assertNotIn("wallet", data)
        self.client.logout()
        got = self.client.get(self.url("wallet_apple", "booking", b.code))
        self.assertIn("/accounts/login/", got["Location"])

    def test_a_group_trip_member_makes_one_of_a_shared_booking(self):
        trip = make_group_trip(self.ana, "Tiles together", members=[self.bo])
        b = self.booking(stay="", trip=trip.pk)
        self.assertEqual(self.card(self.bo, b).status_code, 404)
        b.shared_with_group = True
        b.save()
        self.unzip(self.card(self.bo, b))

    def test_the_connector_hands_out_the_links(self):
        self.booking()
        (card,) = self.call("list_bookings")["bookings"][0]["wallet_cards"]
        self.assertEqual(card["wallet"], "apple")
        self.assertTrue(card["url"].startswith("http"))


@override_settings(**GOOGLE)
class GoogleTests(WalletBase):
    def answer(self, status, body=None):
        return mock.Mock(status_code=status, json=lambda: body or {})

    def test_the_card_goes_to_google_and_the_link_is_signed(self):
        b = self.booking()
        sent = []

        def google(method, address, **more):
            sent.append((method, address.rsplit("/", 1)[-1], more.get("json")))
            if address == wallet.GOOGLE_TOKEN:
                return self.answer(200, {"access_token": "made-up"})
            return self.answer(409 if method == "POST" else 200)  # there from before

        with mock.patch.object(wallet.requests, "request", side_effect=google):
            got = self.client.get(self.url("wallet_google", "booking", b.code))
        self.assertTrue(got["Location"].startswith(wallet.GOOGLE_SAVE))
        self.assertEqual([m for m, _a, _b in sent], ["POST", "POST", "POST", "PUT"])
        thing = sent[-1][2]
        text = json.dumps(thing)
        self.assertIn("QX7-TEST", text)
        for hidden in ("42.50", NOTE, "+351"):
            self.assertNotIn(hidden, text)
        head, body, signature = got["Location"].removeprefix(wallet.GOOGLE_SAVE).split(".")
        KEY.public_key().verify(
            base64.urlsafe_b64decode(signature + "=="),
            f"{head}.{body}".encode(),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        claims = json.loads(base64.urlsafe_b64decode(body + "=="))
        self.assertEqual(claims["payload"]["genericObjects"][0]["id"], thing["id"])
        self.assertLess(len(got["Location"]), 1800)  # the longest Google calls safe

    def test_when_google_refuses_the_person_is_told_and_nothing_is_lost(self):
        b = self.booking()
        with mock.patch.object(wallet.requests, "request", return_value=self.answer(403)):
            got = self.client.get(self.url("wallet_google", "booking", b.code), follow=True)
        self.assertEqual(got.request["PATH_INFO"], self.url("booking_detail", b.code))
        self.assertContains(got, "Google Wallet didn")
