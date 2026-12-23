"""Research for an undecided plan (travel/decide_research.py), with the
model scripted."""

from datetime import date, timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import decide, decide_research
from travel.models import AgentAllowance, AgentRun, DecisionResearch
from travel.models_decide import Decision, OptionRating, Rating, Weight

from . import pages
from .factories import make_place, make_stay, make_user

SOURCE = [{"title": "Met office", "url": "https://example.org/climate"}]


def rated(option, priority, rating="strong", note="About 18 C and dry.", sources=SOURCE):
    return {"option": option, "priority": priority, "rating": rating, "note": note,
            "sources": sources}  # fmt: skip


@override_settings(AGENT_ENABLED=True)
class ResearchTests(TestCase):
    def setUp(self):
        self.ann, self.bob = make_user("ann"), make_user("bob")
        self.decision = Decision.objects.create(
            owner=self.ann, title="Spring with mum", start_date=date(2027, 3, 1),
            end_date=date(2027, 3, 21), notes="Her knee is bad", budget=Decimal("900"),
        )  # fmt: skip
        self.lisbon = make_place("Lisbon", 38.7, -9.1, "PT")
        self.porto = make_place("Porto", 41.1, -8.6, "PT")
        self.one = self.option("Lisbon only", self.lisbon)
        self.two = self.option("North", self.porto, self.lisbon)
        self.warm = decide.add_priority(self.ann, "Warm", decision=self.decision)
        self.flat = decide.add_priority(
            self.ann, "Step-free", Weight.MUST, "few stairs", decision=self.decision
        )
        self.skip = decide.add_priority(self.ann, "Nightlife", Weight.SKIP, decision=self.decision)
        make_stay(self.ann.person, make_place("Madrid", 40.4, -3.7, "ES"),
                  date(2027, 2, 20), date(2027, 3, 1))  # fmt: skip

    def option(self, title, *places):
        option = self.decision.options.create(title=title, notes="private note")
        for place in places:
            decide.add_stop(self.ann, option, place)
        return option

    def ask(self, ratings, ids=None, summary="Found most of it."):
        ids = ids if ids is not None else [self.warm.pk, self.flat.pk]
        with (
            mock.patch(
                "travel.agent.call", return_value={"ratings": ratings, "summary": summary}
            ) as call,
            mock.patch("travel.decide_research.launch", side_effect=decide_research.research),
        ):
            row = decide_research.request(self.ann, self.decision, ids)
        row.refresh_from_db()
        return row, call

    def test_only_what_the_rating_needs_is_sent(self):
        _row, call = self.ask([rated(1, 1)])
        prompt = call.call_args.args[0]
        self.assertIn("1 March 2027 to 21 March 2027", prompt)
        self.assertIn("Coming from: Madrid, ES", prompt)
        self.assertIn("1. Lisbon, PT (", prompt)
        self.assertIn("2. Porto, PT (", prompt)
        self.assertIn("1. Warm [important]", prompt)
        self.assertIn("2. Step-free (few stairs) [must have]", prompt)
        for private in ("mum", "knee", "900", "private note", "Nightlife", "ann", "North"):
            self.assertNotIn(private, prompt)

    def test_only_the_ticked_priorities_are_sent(self):
        _row, call = self.ask([rated(1, 1)], ids=[self.warm.pk, self.skip.pk, "x"])
        prompt = call.call_args.args[0]
        self.assertNotIn("Step-free", prompt)
        self.assertNotIn("Nightlife", prompt)
        with self.assertRaises(decide_research.ResearchError):
            self.ask([], ids=[self.skip.pk])

    def test_ratings_are_saved_with_sources_and_never_over_the_travellers_own(self):
        decide.save_rating(self.ann, self.two, self.warm, Rating.WEAK, "I was cold there")
        row, _call = self.ask([
            rated(1, 1), rated(1, 2, "weak", "Steep hills."),
            rated(2, 1), rated(2, 2, "fine", "Flat by the river.", sources=[]),
            rated(2, 2, "strong"), rated(9, 1), rated(0, 1), rated(1, "x"), "junk",
            rated(1, 1, "superb"),
        ])  # fmt: skip
        self.assertEqual((row.status, row.saved, row.kept), ("done", 3, 1))
        got = {(r.option_id, r.priority_id): r for r in OptionRating.objects.all()}
        mine = got[(self.two.pk, self.warm.pk)]
        self.assertEqual((mine.rating, mine.by, mine.note), ("weak", "you", "I was cold there"))
        first = got[(self.one.pk, self.warm.pk)]
        self.assertEqual((first.rating, first.by, first.sources), (
            "strong", "Vagemo research", [{"title": "Met office", "url": SOURCE[0]["url"]}],
        ))  # fmt: skip
        # No source, no claim.
        unsourced = got[(self.two.pk, self.flat.pk)]
        self.assertEqual((unsourced.rating, unsourced.note), ("unknown", "Flat by the river."))
        run = AgentRun.objects.get()
        self.assertEqual((run.user, run.purpose, run.status), (self.ann, "decide", "ok"))
        # The ranking is arithmetic over what was saved.
        ranking = decide.ranking(self.decision, [self.one, self.two])
        self.assertEqual(len(ranking), 2)
        card = decide_research.for_page(self.ann, self.decision)
        self.assertIn("saved 3 ratings", card["last"])
        self.assertIn("1 of your own", card["last"])
        self.assertEqual(card["summary"], "Found most of it.")

    def test_nothing_usable_is_a_failure_that_shows(self):
        row, _call = self.ask([rated(7, 7)])
        self.assertEqual(row.status, "failed")
        self.assertEqual(AgentRun.objects.get().status, "failed")
        self.assertIn("didn't work", decide_research.for_page(self.ann, self.decision)["failed"])

    def test_who_may_ask_and_when(self):
        blocked = decide_research.blocked
        with override_settings(AGENT_ENABLED=False):
            self.assertIn("server", blocked(self.ann, self.decision))
        with override_settings(BILLING_ENABLED=True):
            self.assertIn("Plus", blocked(self.ann, self.decision))
        self.assertEqual(blocked(self.ann, self.decision), "")
        allowance = AgentAllowance.objects.create(user=self.ann, monthly_budget_usd=Decimal("0"))
        self.assertTrue(blocked(self.ann, self.decision))
        allowance.delete()
        self.one.stops.all().delete()
        self.two.status = "aside"
        self.two.save()
        self.assertIn("option", blocked(self.ann, self.decision))
        self.decision.status = Decision.Status.DROPPED
        self.decision.save()
        self.assertIn("no longer", blocked(self.ann, self.decision))

    def test_one_at_a_time_and_a_lost_run_fails(self):
        with mock.patch("travel.decide_research.launch"):
            row = decide_research.request(self.ann, self.decision, [self.warm.pk])
            self.assertTrue(decide_research.for_page(self.ann, self.decision)["working"])
            with self.assertRaises(decide_research.ResearchError):
                decide_research.request(self.ann, self.decision, [self.warm.pk])
            DecisionResearch.objects.filter(pk=row.pk).update(
                created=timezone.now() - timedelta(minutes=10)
            )
            self.assertFalse(decide_research.for_page(self.ann, self.decision)["working"])

    def test_the_page(self):
        page = reverse("travel:decision_detail", args=[self.decision.code])
        post = reverse("travel:decision_research", args=[self.decision.code])
        self.client.force_login(self.bob)
        self.assertEqual(self.client.post(post, {"p": [self.warm.pk]}).status_code, 404)
        self.client.force_login(self.ann)
        card = pages.props(self.client, page)["research"]
        self.assertEqual([p["label"] for p in card["priorities"]], ["Warm", "Step-free"])
        self.assertEqual((card["options"], card["blocked"], card["working"]), (2, "", False))
        with (
            mock.patch("travel.agent.call", return_value={"ratings": [rated(1, 1)]}),
            mock.patch("travel.decide_research.launch", side_effect=decide_research.research),
        ):
            self.assertEqual(self.client.post(post, {"p": [self.warm.pk]}).status_code, 302)
        props = pages.props(self.client, page)
        self.assertIn("saved 1 rating", props["research"]["last"])
        option = next(o for o in props["options"] if o["id"] == self.one.pk)
        self.assertEqual(option["ratings"][str(self.warm.pk)]["by"], "Vagemo research")
        self.assertEqual(self.client.get(post).status_code, 405)
