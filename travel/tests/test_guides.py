"""Guides (travel/guides.py): the travel style from history, and the shared
place guide with its research scripted."""

import json
from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import guides
from travel.models import AgentAllowance, AgentRun, GuideRequest, PlaceGuide

from . import pages
from .factories import make_place, make_stay, make_user

LONG = "Lisbon is built on hills above the Tagus, and most of daily life follows from that. " * 2
GUIDE = {
    "how": LONG, "season": LONG, "history": LONG, "customs": LONG, "food": LONG, "areas": LONG,
    "trips": "short",
    "phrase_language": "Portuguese",
    "phrases": [{"phrase": "Bom dia", "meaning": "Good morning", "say": "bong DEE-uh"}, {"x": 1}],
    "sources": [{"title": "Visit Lisboa", "url": "https://www.visitlisboa.com/"}, {"url": "ftp://x"}],
}  # fmt: skip


@override_settings(AGENT_ENABLED=True)
class Base(TestCase):
    def setUp(self):
        self.ann, self.bob = make_user("ann"), make_user("bob")
        self.today = timezone.localdate()
        self.lisbon = make_place("Lisbon", 38.7, -9.1, "PT")
        self.stay = make_stay(self.ann.person, self.lisbon, date(2027, 4, 3), date(2027, 4, 12))

    def write(self, data=GUIDE, user=None, stay=None):
        with (
            mock.patch("travel.agent.call", return_value=data) as call,
            mock.patch("travel.guides.launch", side_effect=guides.write),
        ):
            row = guides.request(user or self.ann, stay or self.stay)
        row.refresh_from_db()
        return row, call


class StyleTests(Base):
    def past(self, place, start, nights=7, **kw):
        return make_stay(self.ann.person, place, start, start + timedelta(nights), **kw)

    def test_too_little_history_says_nothing(self):
        self.past(self.lisbon, date(2024, 3, 1))
        style = guides.style(self.ann)
        self.assertEqual((style["lines"], style["enough"], style["stays"]), ([], False, 1))

    def test_lines_come_from_counting_their_own_past_stays(self):
        porto = make_place("Porto", 41.1, -8.6, "PT")
        for year in (2023, 2024, 2025):
            self.past(self.lisbon, date(year, 3, 1), 28)
        self.past(porto, date(2025, 6, 1), 30)
        make_stay(self.bob.person, make_place("Tokyo", 35.6, 139.6, "JP"), date(2024, 1, 1))
        self.ann.profile.travel_style = "Slow, by train"
        self.ann.profile.save()
        style = guides.style(self.ann)
        text = " ".join(style["lines"])
        self.assertEqual((style["own"], style["stays"]), ("Slow, by train", 4))
        self.assertIn("settle in", text)
        self.assertIn("28", text)
        self.assertIn("Lisbon 3 times", text)
        self.assertIn("Europe", text)
        self.assertIn("1 country", text)
        self.assertNotIn("Tokyo", text)
        # The coming stay isn't history.
        self.assertEqual(guides.style_facts(self.ann)["stays"], 4)


class GuideTests(Base):
    def test_seasons(self):
        got = [guides.season_of(date(2027, m, 15)) for m in (1, 2, 3, 5, 6, 8, 9, 11, 12)]
        self.assertEqual(got, ["dec-feb"] * 2 + ["mar-may"] * 2 + ["jun-aug"] * 2
                         + ["sep-nov"] * 2 + ["dec-feb"])  # fmt: skip

    def test_a_guide_is_written_checked_and_shared(self):
        row, call = self.write()
        self.assertEqual(row.status, "done")
        prompt = call.call_args.args[0]
        self.assertIn("Lisbon, Portugal", prompt)
        self.assertIn("March to May", prompt)
        self.assertNotIn("ann", prompt.lower())  # about the place, not the person
        guide = PlaceGuide.objects.get()
        self.assertEqual((guide.country, guide.city, guide.season, guide.language),
                         ("PT", "Lisbon", "mar-may", "en"))  # fmt: skip
        self.assertNotIn("trips", guide.sections)  # too short to keep
        self.assertEqual(guide.phrases, [
            {"phrase": "Bom dia", "meaning": "Good morning", "say": "bong DEE-uh"}
        ])  # fmt: skip
        self.assertEqual([s["url"] for s in guide.sources], ["https://www.visitlisboa.com/"])
        run = AgentRun.objects.get()
        self.assertEqual((run.user, run.purpose, run.status), (self.ann, "guide", "ok"))
        # Bob, going in the same season, reads the same guide and can't ask again.
        theirs = make_stay(self.bob.person, self.lisbon, date(2027, 5, 1), date(2027, 5, 4))
        shown = guides.for_stay(self.bob, theirs)
        self.assertEqual(shown["guide"]["city"], "Lisbon")
        self.assertEqual([s["key"] for s in shown["guide"]["sections"]],
                         ["how", "season", "history", "customs", "food", "areas"])  # fmt: skip
        with self.assertRaises(guides.GuideError):
            self.write(user=self.bob, stay=theirs)
        # Another season is another guide.
        winter = make_stay(self.bob.person, self.lisbon, date(2027, 12, 1), date(2027, 12, 4))
        self.assertIsNone(guides.for_stay(self.bob, winter)["guide"])

    def test_a_thin_guide_or_one_without_sources_is_not_kept(self):
        for bad in ({**GUIDE, "sources": []}, {"how": LONG, "sources": GUIDE["sources"]}):
            row, _call = self.write(bad)
            self.assertEqual(row.status, "failed")
            self.assertIn("couldn't be written", row.error)
        self.assertFalse(PlaceGuide.objects.exists())
        self.assertEqual(AgentRun.objects.filter(status="failed").count(), 2)
        self.assertIn("couldn't", guides.for_stay(self.ann, self.stay)["failed"])

    def test_who_may_ask(self):
        with override_settings(AGENT_ENABLED=False):
            self.assertIn("server", guides.blocked(self.ann))
        with override_settings(BILLING_ENABLED=True):
            self.assertIn("Plus", guides.blocked(self.ann))
        AgentAllowance.objects.create(user=self.ann, monthly_budget_usd=Decimal("0"))
        with self.assertRaises(guides.GuideError):
            self.write()
        nowhere = make_stay(self.bob.person, make_place("", 0, 0, ""), date(2027, 4, 1))
        self.assertIsNone(guides.key_for(nowhere))
        self.assertFalse(guides.for_stay(self.bob, nowhere)["possible"])

    def test_one_at_a_time_and_a_lost_request_fails(self):
        with mock.patch("travel.guides.launch"):
            row = guides.request(self.ann, self.stay)
            self.assertTrue(guides.for_stay(self.ann, self.stay)["working"])
            other = make_stay(
                self.ann.person, make_place("Porto", 41.1, -8.6, "PT"), date(2027, 6, 1)
            )
            with self.assertRaises(guides.GuideError):
                guides.request(self.ann, other)
            GuideRequest.objects.filter(pk=row.pk).update(
                created=timezone.now() - timedelta(minutes=10)
            )
            self.assertFalse(guides.for_stay(self.ann, self.stay)["working"])
            guides.request(self.ann, other)

    def test_a_stale_guide_can_be_written_again(self):
        self.write()
        PlaceGuide.objects.update(checked_at=timezone.now() - timedelta(days=400))
        self.assertTrue(guides.for_stay(self.ann, self.stay)["guide"]["stale"])
        self.assertEqual(self.write()[0].status, "done")
        self.assertEqual(PlaceGuide.objects.count(), 1)


class SourceTests(Base):
    def test_a_part_without_a_source_says_so(self):
        backed = [{"title": "Metro", "url": "https://example.org/metro", "parts": ["how", "food"]}]
        kept = guides.clean({**GUIDE, "sources": backed})
        self.assertEqual(kept["sources"], backed)
        guide = guides.save("PT", "Lisbon", "mar-may", "en", {**GUIDE, "sources": backed}, "agent")
        general = {s["key"]: s["general"] for s in guides.guide_dict(guide)["sections"]}
        self.assertFalse(general["how"])
        self.assertTrue(general["history"])
        # An older guide's sources don't say what they are for: nothing is claimed.
        guide.sources = [{"title": "Metro", "url": "https://example.org/metro"}]
        self.assertFalse(any(s["general"] for s in guides.guide_dict(guide)["sections"]))


class PageTests(Base):
    def test_the_shelf_and_a_guide_page(self):
        self.assertEqual(self.client.get(reverse("travel:guides")).status_code, 302)
        self.client.force_login(self.ann)
        shelf = pages.props(self.client, reverse("travel:guides"))
        self.assertEqual([(r["place"], r["written"]) for r in shelf["stays"]],
                         [("Lisbon, Portugal", False)])  # fmt: skip
        self.assertEqual(shelf["style"]["lines"], [])
        page = reverse("travel:stay_guide", args=[self.stay.code])
        props = pages.props(self.client, page)
        self.assertEqual((props["guide"], props["possible"], props["blocked"]), (None, True, ""))
        with (
            mock.patch("travel.agent.call", return_value=GUIDE),
            mock.patch("travel.guides.launch", side_effect=guides.write),
        ):
            self.assertEqual(self.client.post(page).status_code, 302)
        self.assertEqual(pages.props(self.client, page)["guide"]["season"], "March to May")
        self.assertTrue(pages.props(self.client, reverse("travel:guides"))["stays"][0]["written"])
        # Only for your own stays.
        self.client.force_login(self.bob)
        self.assertEqual(self.client.get(page).status_code, 404)


class ConnectorTests(Base):
    def call(self, name, scopes=("read", "write"), user=None, **arguments):
        from travel import mcp

        result = mcp._tools_call(
            user or self.ann, set(scopes), {"name": name, "arguments": arguments}, "mcp"
        )
        return json.loads(result["content"][0]["text"]), bool(result.get("isError"))

    def test_an_assistant_can_read_and_contribute_guides(self):
        key = {"country": "pt", "city": "Lisbon", "season": "mar-may"}
        data, _failed = self.call("get_place_guide", **key)
        self.assertIsNone(data["guide"])
        chapter = {k: v for k, v in GUIDE.items() if k not in ("season", "trips")}
        # The connector names a field it doesn't know instead of dropping it.
        chapter["phrases"] = GUIDE["phrases"][:1]
        thin = {**chapter, "how": "thin", "food": "thin", "areas": "thin"}
        _data, failed = self.call("save_place_guide", **key, **thin)
        self.assertTrue(failed)
        saved, failed = self.call("save_place_guide", **key, **chapter, season_notes=LONG)
        self.assertFalse(failed)
        self.assertEqual(saved["saved"]["season"], "March to May")
        guide = PlaceGuide.objects.get()
        self.assertEqual((guide.researched_by, sorted(guide.sections)), (
            "connector", ["areas", "customs", "food", "history", "how", "season"],
        ))  # fmt: skip
        # Fresh: whoever wrote it can correct it, nobody else can replace it.
        fixed = {**chapter, "history": LONG + " Corrected."}
        _data, failed = self.call("save_place_guide", **key, **fixed, season_notes=LONG)
        self.assertFalse(failed)
        self.assertTrue(PlaceGuide.objects.get().sections["history"].endswith("Corrected."))
        _data, failed = self.call(
            "save_place_guide", user=self.bob, **key, **chapter, season_notes=LONG
        )
        self.assertTrue(failed)
        self.assertTrue(PlaceGuide.objects.get().sections["history"].endswith("Corrected."))
        thin = {**fixed, "how": "thin", "food": "thin", "areas": "thin"}
        _data, failed = self.call("save_place_guide", **key, **thin)
        self.assertTrue(failed)  # a correction passes the same checks
        self.bob.is_staff = True
        self.bob.save()
        _data, failed = self.call(
            "save_place_guide", user=self.bob, **key, **chapter, season_notes=LONG
        )
        self.assertFalse(failed)  # the people who run the site can
        self.assertEqual(PlaceGuide.objects.get().written_by, self.bob)
        data, _failed = self.call("get_place_guide", scopes=("read",), **key)
        self.assertEqual(data["guide"]["city"], "Lisbon")
        _data, failed = self.call("get_place_guide", country="PT", city="Lisbon", season="spring")
        self.assertTrue(failed)
