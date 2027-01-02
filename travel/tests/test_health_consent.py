"""The tick that a first vaccination and a first insurance claim are stored
on: asked once for each, never ticked by an assistant, gone with the last
entry, and kept out of the way of what was stored before it came."""

import json

from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from travel import account_data, claims, health_consent, mcp, vaccines
from travel.models_claims import Claim
from travel.models_vaccines import HealthConsent, VaccineDose

from . import pages
from .factories import invite_to, make_user

ON = {"VACCINATIONS_ENABLED": True, "PRIVATE_MONEY_KEY": Fernet.generate_key().decode()}
DOSE = {"vaccine": "typhoid", "date": "2026-01-10", "note": "At the clinic by the port"}
TEXT = (
    "I agree that Vagemo stores these details, which can include health data, as the "
    "<a>privacy page</a> describes. I can withdraw this at any time by deleting them."
)
VACCINATIONS, CLAIMS = health_consent.VACCINATIONS, health_consent.CLAIMS


@override_settings(**ON)
class Base(TestCase):
    def setUp(self):
        self.robin, self.kit = make_user("robin"), make_user("kit")
        invite_to(self.robin, "claims")
        for user in (self.robin, self.kit):
            user.profile.claims_connector = True
            user.profile.save()
        self.client.force_login(self.robin)

    def post(self, name, data, *args):
        return pages.post_page(self.client, reverse(f"travel:{name}", args=args), data)

    def call(self, tool, **arguments):
        scopes = {"read", "write", "budget", "vaccinations"}
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        reply = mcp.handle(message, self.robin, scopes, "mcp:X")
        return reply["result"] if "result" in reply else reply["error"]


class VaccinationTests(Base):
    def form(self):
        return pages.props(self.client, reverse("travel:vaccine_new"))

    def test_the_first_one_asks_and_is_refused_without_the_tick(self):
        self.assertEqual(self.form()["consent"], {"privacy": reverse("travel:privacy")})
        response = self.post("vaccine_new", DOSE)
        self.assertEqual(response.status_code, 422)
        shown = response.json()["props"]
        self.assertEqual(
            shown["form"]["errors"], ["Tick the box to agree before you save. Nothing was stored."]
        )
        # What they typed is still in the form, and the box is still asked.
        self.assertEqual(shown["form"]["fields"]["note"]["value"], DOSE["note"])
        self.assertEqual(shown["form"]["fields"]["vaccine"]["value"], "typhoid")
        self.assertTrue(shown["consent"])
        self.assertEqual(VaccineDose.objects.count(), 0)
        self.assertEqual(HealthConsent.objects.count(), 0)

    def test_ticked_it_is_stored_with_its_day_and_not_asked_again(self):
        self.assertEqual(self.post("vaccine_new", {**DOSE, "agree": "on"}).status_code, 302)
        self.assertEqual(len(vaccines.doses(self.robin)), 1)
        self.assertIsNotNone(health_consent.given(self.robin, VACCINATIONS))
        self.assertIsNone(health_consent.given(self.robin, CLAIMS))  # each asked for itself
        self.assertIsNone(self.form()["consent"])
        second = {"vaccine": "rabies", "date": "2026-02-10"}
        self.assertEqual(self.post("vaccine_new", second).status_code, 302)
        self.assertEqual(len(vaccines.doses(self.robin)), 2)
        # Nobody else's tick counts for them.
        self.client.force_login(self.kit)
        self.assertTrue(self.form()["consent"])

    def test_deleting_the_last_one_withdraws_it(self):
        self.post("vaccine_new", {**DOSE, "agree": "on"})
        self.post("vaccine_new", {"vaccine": "rabies", "date": "2026-02-10"})
        first, second = vaccines.doses(self.robin)
        self.post("vaccine_delete", {}, first.code)
        self.assertFalse(health_consent.needed(self.robin, VACCINATIONS))  # one is left
        self.post("vaccine_delete", {}, second.code)
        self.assertTrue(health_consent.needed(self.robin, VACCINATIONS))
        self.assertTrue(self.form()["consent"])
        self.assertEqual(self.post("vaccine_new", DOSE).status_code, 422)

    def test_what_was_stored_before_the_tick_stays_as_it_is(self):
        old = vaccines.save(self.robin, DOSE)  # as before there was a box
        listed = pages.props(self.client, reverse("travel:vaccines"))["vaccines"]
        self.assertEqual(len(listed), 1)
        # Changing it asks nothing; adding the next one does.
        edit = pages.props(self.client, reverse("travel:vaccine_edit", args=[old.code]))
        self.assertIsNone(edit["consent"])
        changed = {**DOSE, "note": "Changed"}
        self.assertEqual(self.post("vaccine_edit", changed, old.code).status_code, 302)
        self.assertEqual(vaccines.get(self.robin, old.code).note, "Changed")
        self.assertTrue(self.form()["consent"])
        more = {"vaccine": "rabies", "date": "2026-02-10"}
        self.assertEqual(self.post("vaccine_new", more).status_code, 422)
        self.assertEqual(len(vaccines.doses(self.robin)), 1)
        self.assertEqual(self.post("vaccine_new", {**more, "agree": "on"}).status_code, 302)

    def test_a_connected_assistant_cannot_agree_for_them(self):
        given = {"vaccine": "typhoid", "date": "2026-01-10"}
        for more in ({}, {"dry_run": True}):
            refused = self.call("save_vaccination", **given, **more)
            self.assertIn("an assistant cannot agree for them", json.dumps(refused))
            self.assertIn(reverse("travel:vaccine_new"), json.dumps(refused))
        # The tool has no way to send the tick.
        sent = self.call("save_vaccination", **given, agree=True)
        self.assertIn("this tool doesn't take agree", json.dumps(sent))
        self.assertEqual(VaccineDose.objects.count(), 0)
        self.assertEqual(HealthConsent.objects.count(), 0)
        # Once they ticked it on the site, the tool saves as usual.
        self.post("vaccine_new", {**DOSE, "agree": "on"})
        saved = self.call("save_vaccination", vaccine="rabies", date="2026-02-10")
        self.assertIn("dose", saved["structuredContent"])
        # Changing one that is there never needed it.
        HealthConsent.objects.all().delete()
        code = saved["structuredContent"]["dose"]["code"]
        changed = self.call("save_vaccination", code=code, has_certificate=True)
        self.assertTrue(changed["structuredContent"]["dose"]["has_certificate"])

    def test_it_is_in_their_download_and_goes_with_the_account(self):
        self.post("vaccine_new", {**DOSE, "agree": "on"})
        (row,) = account_data.export(self.robin)["health_data_consent"]
        self.assertEqual(row["for"], "vaccinations")
        self.assertTrue(row["given_at"])
        self.robin.delete()
        self.assertEqual(HealthConsent.objects.count(), 0)


class ClaimTests(Base):
    NEW = {"title": "Ankle, March", "country": "PT", "accident": "on"}

    def form(self):
        return pages.props(self.client, reverse("travel:claim_create"))

    def test_the_first_one_asks_and_is_refused_without_the_tick(self):
        self.assertTrue(self.form()["consent"])
        response = self.post("claim_create", self.NEW)
        self.assertEqual(response.status_code, 422)
        shown = response.json()["props"]
        self.assertEqual(
            shown["error"], "Tick the box to agree before you save. Nothing was stored."
        )
        self.assertEqual(
            shown["typed"],
            {"title": "Ankle, March", "country": "PT", "accident": True, "hospital_stay": False},
        )
        self.assertEqual(Claim.objects.count(), 0)
        self.assertEqual(HealthConsent.objects.count(), 0)

    def test_ticked_once_then_not_again_until_the_last_is_deleted(self):
        self.post("claim_create", {**self.NEW, "agree": "on"})
        (claim,) = claims.mine(self.robin)
        self.assertIsNotNone(health_consent.given(self.robin, CLAIMS))
        self.assertTrue(health_consent.needed(self.robin, VACCINATIONS))
        self.assertIsNone(self.form()["consent"])
        self.post("claim_create", {"title": "Tooth, May"})
        self.assertEqual(claims.mine(self.robin).count(), 2)
        for one in claims.mine(self.robin):
            self.assertFalse(health_consent.needed(self.robin, CLAIMS))
            claims.delete_claim(self.robin, one)
        self.assertTrue(health_consent.needed(self.robin, CLAIMS))
        self.assertEqual(self.post("claim_create", self.NEW).status_code, 422)
        self.assertEqual(claim.title, "Ankle, March")

    def test_a_claim_from_before_the_tick_stays_and_the_next_asks(self):
        old = claims.save_claim(self.robin, {"title": "Ankle, March"})
        page = pages.props(self.client, reverse("travel:claim_detail", args=[old.code]))
        self.assertTrue(page)
        saved = self.client.post(
            reverse("travel:claim_detail", args=[old.code]), {"do": "save", "title": "Ankle"}
        )
        self.assertLess(saved.status_code, 400)
        old.refresh_from_db()
        self.assertEqual(old.title, "Ankle")
        self.assertTrue(self.form()["consent"])
        self.assertEqual(self.post("claim_create", {"title": "Tooth"}).status_code, 422)
        self.assertEqual(claims.mine(self.robin).count(), 1)

    def test_a_connected_assistant_cannot_agree_for_them(self):
        for more in ({}, {"dry_run": True}):
            refused = self.call("save_claim", title="Ankle, March", **more)
            self.assertIn("an assistant cannot agree for them", json.dumps(refused))
            self.assertIn(reverse("travel:claim_create"), json.dumps(refused))
        self.assertEqual(Claim.objects.count(), 0)
        self.post("claim_create", {**self.NEW, "agree": "on"})
        saved = self.call("save_claim", title="Tooth, May")
        self.assertNotIn("cannot agree", json.dumps(saved))
        self.assertEqual(Claim.objects.count(), 2)
        # One that is there is changed without it.
        HealthConsent.objects.all().delete()
        code = claims.mine(self.robin).first().code
        self.assertNotIn("cannot agree", json.dumps(self.call("save_claim", claim=code, title="X")))


class WordingTests(Base):
    def test_the_privacy_page_names_the_consent_in_every_language(self):
        english = (
            "Vaccinations and insurance claims, which can include health data: your explicit "
            "consent, which you can withdraw at any time by deleting them."
        )
        page = self.client.get(reverse("travel:privacy")).content.decode()
        self.assertIn(english, page)
        self.assertIn("Last updated: 2 January 2027.", page)
        for code in ("fr", "es", "ar"):
            with translation.override(code):
                other = self.client.get(
                    reverse("travel:privacy"), headers={"accept-language": code}
                ).content.decode()
            self.assertNotIn(english, other, code)

    def test_the_privacy_page_says_what_happens_to_a_pasted_confirmation(self):
        """Word for word as agreed, and in every language."""
        agreed = (
            '<strong>Pasted booking confirmations</strong>, if you use "Paste a confirmation": '
            "when you press the button, the text you pasted is sent to the AI provider named "
            "below, which picks out the bookings in it. Before it is sent, we remove payment card "
            "numbers, bank account numbers, and the numbers of passports and identity cards that "
            "we recognise. Everything else in the text is sent, including names, addresses and "
            "booking references, so leave out anything you don't want read. We don't keep the "
            "text. We keep only the drafts made from it, which you can save or discard, and no "
            "other user sees them.",
            "Research agent, if you turn it on, and the assistant, guides, research on a decision, "
            "and reading a booking confirmation you paste or a photo or document you send, when "
            "you ask for them: Anthropic (Claude API). It keeps what is sent to it, and "
            "its answers, for up to 30 days, or longer where the law requires it or "
            "its safety checks flag something.",
        )
        url = reverse("travel:privacy")
        page = self.client.get(url).content.decode()
        for text in agreed:
            self.assertIn(text, page)
        for code, name in (
            ("fr", "Confirmations de réservation collées"),
            ("es", "Confirmaciones de reserva pegadas"),
            ("ar", "تأكيدات الحجز الملصقة"),
        ):
            other = self.client.get(url, headers={"accept-language": code}).content.decode()
            self.assertIn(name, other)
            for text in agreed:
                self.assertNotIn(text, other, code)

    def test_the_box_says_what_was_agreed_word_for_word(self):
        from pathlib import Path

        from django.conf import settings

        box = Path(settings.BASE_DIR, "frontend/src/app/components/HealthConsent.tsx").read_text()
        self.assertIn(TEXT, box)
        self.assertIn('name="agree"', box)
        self.assertNotIn("defaultChecked", box)  # never ticked for anyone
