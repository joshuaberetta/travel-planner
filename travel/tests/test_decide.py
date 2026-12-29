"""Undecided plans: options, checks, ranking, choosing, history, and above
all that none of it leaks: an option is not a stay until it is chosen."""

from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from travel import access, agent_rules, calendar, decide, mcp, overlaps, plan_checks, services
from travel.account_data import export
from travel.models import Change, Finding, Stay, Visibility
from travel.models_decide import (
    Decision,
    DecisionVersion,
    Option,
    OptionRating,
    OptionStop,
    Priority,
    Rating,
    Weight,
)

from .factories import full_menu, make_place, make_stay, make_user, share
from .pages import page, post_page, props, text

SOON = timezone.localdate() + timedelta(days=60)


def apart(decision):
    """Age the last version so the next change is a version of its own."""
    decide._apart(decision)


class Base(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.jody.email = "jody@example.com"
        self.jody.save()
        self.anna = make_user("anna")
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        self.rome = make_place("Rome", 41.9, 12.5, "IT")
        self.bologna = make_place("Bologna", 44.49, 11.34, "IT")
        self.madrid = make_place("Madrid", 40.42, -3.7, "ES")
        self.bogota = make_place("Bogotá", 4.71, -74.07, "CO")
        self.decision = Decision.objects.create(
            owner=self.jody,
            title="Spring: where?",
            start_date=SOON,
            end_date=SOON + timedelta(days=30),
            budget=Decimal("3000"),
            max_flight_hours=6,
        )
        self.must = Priority.objects.create(
            user=self.jody, decision=self.decision, label="No car", weight=Weight.MUST
        )
        self.nice = Priority.objects.create(
            user=self.jody, decision=self.decision, label="Good food", weight=Weight.NICE
        )
        self.italy = self.option("Italy", [(self.rome, 10), (self.bologna, 20)])
        self.spain = self.option("Spain", [(self.madrid, 30)])
        self.client.force_login(self.jody)

    def option(self, title, stops, **kw):
        o = Option.objects.create(
            decision=self.decision, title=title, position=self.decision.options.count(), **kw
        )
        for n, (place, nights) in enumerate(stops):
            OptionStop.objects.create(option=o, place=place, position=n, nights=nights)
        return o

    def url(self, tail=""):
        return f"/decide/{self.decision.code}/{tail}"

    def anna_in(self, place, start, end):
        return make_stay(
            self.anna.person,
            place,
            SOON + timedelta(start),
            SOON + timedelta(end),
            visibility=Visibility.FRIENDS,
        )


class ScheduleTests(Base):
    def test_stops_follow_each_other_from_the_start(self):
        legs = decide.schedule(self.decision, self.italy.stops.all())
        self.assertEqual(
            [(leg.start, leg.end) for leg in legs],
            [(SOON, SOON + timedelta(10)), (SOON + timedelta(10), SOON + timedelta(30))],
        )

    def test_stops_without_nights_share_what_is_left(self):
        o = self.option("Loose", [(self.rome, 10), (self.bologna, None), (self.madrid, None)])
        legs = decide.schedule(self.decision, o.stops.all())
        self.assertEqual([leg.nights for leg in legs], [10, 10, 10])

    def test_a_pinned_stop_keeps_its_dates(self):
        o = self.option("Pinned", [(self.rome, 5)])
        OptionStop.objects.create(
            option=o,
            place=self.bologna,
            position=1,
            pinned=True,
            start_date=SOON + timedelta(12),
            end_date=SOON + timedelta(15),
        )
        legs = decide.schedule(self.decision, o.stops.all())
        self.assertEqual(legs[1].start, SOON + timedelta(12))
        self.assertEqual(legs[1].nights, 3)


class CheckTests(Base):
    def test_distance_runs_from_the_stay_before_to_the_stay_after(self):
        alone = decide.checks(self.jody, self.decision, self.spain)["km"]
        self.assertEqual(alone, 0)  # one stop, nothing either side
        make_stay(self.jody.person, self.lisbon, SOON - timedelta(20), SOON - timedelta(2))
        make_stay(self.jody.person, self.lisbon, SOON + timedelta(40), SOON + timedelta(50))
        there_and_back = decide.checks(self.jody, self.decision, self.spain)["km"]
        self.assertAlmostEqual(there_and_back, 2 * 503, delta=30)  # Lisbon–Madrid twice

    def test_friend_nearby_is_named(self):
        share(self.anna, self.jody, "location")
        self.anna_in(self.rome, 3, 6)
        c = decide.checks(self.jody, self.decision, self.italy)
        self.assertEqual(
            [(p["name"], p["place"], p["where"]) for p in c["people"]], [("anna", "Rome", "here")]
        )
        self.assertEqual(c["friend_days"], 4)
        self.assertEqual(decide.checks(self.jody, self.decision, self.spain)["people"], [])

    def test_a_friend_whose_place_is_hidden_is_not_named(self):
        share(self.anna, self.jody, "busy")
        self.anna_in(self.rome, 3, 6)
        self.assertEqual(decide.checks(self.jody, self.decision, self.italy)["people"], [])

    def test_clash_with_an_existing_stay(self):
        make_stay(self.jody.person, self.lisbon, SOON + timedelta(5), SOON + timedelta(9))
        c = decide.checks(self.jody, self.decision, self.italy)
        self.assertEqual([(x["kind"], x["place"]) for x in c["clashes"]], [("clash", "Rome")])

    def test_cost_and_flight_limits(self):
        self.spain.cost = Decimal("3500")
        self.spain.save()
        self.assertTrue(decide.checks(self.jody, self.decision, self.spain)["over_budget"])
        make_stay(self.jody.person, self.lisbon, SOON - timedelta(20), SOON - timedelta(2))
        far = self.option("Colombia", [(self.bogota, 30)])
        c = decide.checks(self.jody, self.decision, far)
        self.assertTrue(c["over_flight"])
        self.assertGreater(c["longest_hop"]["hours"], 6)

    def test_schengen_as_if_chosen_and_real_findings_untouched(self):
        self.jody.profile.nationalities = "ZA"
        self.jody.profile.save()
        # 70 days in Portugal just before, then 30 more in Italy: 100 in the window.
        make_stay(self.jody.person, self.lisbon, SOON - timedelta(70), SOON - timedelta(1))
        c = decide.checks(self.jody, self.decision, self.italy)["schengen"]
        self.assertTrue(c["over"])
        self.assertGreater(c["days"], 90)
        agent_rules.sync(self.jody)
        self.assertFalse(Finding.objects.filter(user=self.jody, title__icontains="90").exists())
        far = self.option("Colombia", [(self.bogota, 30)])
        self.assertIsNone(decide.checks(self.jody, self.decision, far)["schengen"])

    def test_schengen_is_not_counted_without_a_nationality(self):
        self.jody.profile.nationalities = ""
        self.jody.profile.save()
        self.assertIsNone(decide.checks(self.jody, self.decision, self.italy)["schengen"])

    def test_schengen_not_counted_for_free_movers(self):
        self.jody.profile.nationalities = "PT"
        self.jody.profile.save()
        self.assertIsNone(decide.checks(self.jody, self.decision, self.italy)["schengen"])


class RankTests(TestCase):
    P = [(1, "No car", Weight.MUST), (2, "Hiking", Weight.IMPORTANT), (3, "Food", Weight.NICE)]

    def verdicts(self, ratings):
        return [(r["option"], r["verdict"]) for r in decide.rank(self.P, ratings)]

    def test_weak_must_have_ranks_below_whatever_else_it_scores(self):
        rows = self.verdicts(
            {
                "a": {1: Rating.WEAK, 2: Rating.STRONG, 3: Rating.STRONG},
                "b": {1: Rating.FINE, 2: Rating.FINE, 3: Rating.WEAK},
            }
        )
        self.assertEqual(rows, [("b", "Fits best"), ("a", "Breaks a must-have")])

    def test_unknown_never_counts_as_good(self):
        rows = decide.rank(
            self.P, {"a": {1: Rating.FINE, 2: Rating.FINE, 3: Rating.FINE}, "b": {2: Rating.STRONG}}
        )
        self.assertEqual([r["option"] for r in rows], ["a", "b"])
        self.assertEqual(rows[1]["verdict"], "One catch")  # the must-have isn't known yet
        self.assertEqual(rows[1]["unknown"], ["No car", "Food"])

    def test_nothing_rated_and_skipped_priorities(self):
        self.assertEqual(self.verdicts({"a": {}}), [("a", "Not rated yet")])
        skipped = [(1, "No car", Weight.SKIP)]
        rows = decide.rank(skipped, {"a": {1: Rating.WEAK}})
        self.assertEqual(rows[0]["breaks"], [])

    def test_no_numbers_in_the_verdict(self):
        for _, verdict in self.verdicts({"a": {1: Rating.STRONG}, "b": {1: Rating.WEAK}}):
            self.assertNotRegex(verdict, r"\d+\s*(/|%|points)")


class OrderTests(Base):
    def test_shorter_order_is_offered_and_applied(self):
        make_stay(self.jody.person, self.lisbon, SOON - timedelta(20), SOON - timedelta(2))
        # Lisbon → Rome → Madrid → Bologna zigzags; Madrid first is shorter.
        o = self.option("Zigzag", [(self.rome, 5), (self.madrid, 5), (self.bologna, 5)])
        found = decide.orders(self.jody, self.decision, o)
        self.assertGreaterEqual(len(found), 2)
        best = found[0]
        self.assertEqual(best["names"][0], "Madrid")
        self.assertIn("km less", best["reason"])
        self.assertTrue(found[-1]["current"])
        decide.apply_order(self.jody, o, best["ids"])
        self.assertEqual([s.place.name for s in o.stops.all()], best["names"])
        self.assertEqual(decide.orders(self.jody, self.decision, o), [])  # nothing better left

    def test_friends_change_the_best_order(self):
        share(self.anna, self.jody, "location")
        o = self.option("Two", [(self.rome, 10), (self.madrid, 10)])
        self.anna_in(self.madrid, 1, 8)  # in Madrid during the first ten days only
        found = decide.orders(self.jody, self.decision, o)
        self.assertEqual(found[0]["names"], ["Madrid", "Rome"])
        self.assertIn("near friends", found[0]["reason"])

    def test_pinned_stops_stay_put_and_one_stop_has_no_orders(self):
        self.assertEqual(decide.orders(self.jody, self.decision, self.spain), [])
        o = self.option("Pinned", [(self.rome, 5), (self.madrid, 5), (self.bologna, 5)])
        first = o.stops.first()
        first.pinned, first.start_date, first.end_date = True, SOON, SOON + timedelta(5)
        first.save()
        for row in decide.orders(self.jody, self.decision, o):
            self.assertEqual(row["names"][0], "Rome")


class ChooseTests(Base):
    def test_choose_makes_tentative_private_logged_stays(self):
        before = Change.objects.count()
        result = decide.choose(self.jody, self.italy, "Trains")
        stays = result["stays"]
        self.assertEqual([s.place.name for s in stays], ["Rome", "Bologna"])
        for s in stays:
            self.assertEqual((s.status, s.visibility), ("tentative", "private"))
            self.assertEqual(s.person, self.jody.person)
        self.assertEqual(Change.objects.count(), before + 2)
        self.assertEqual(Change.objects.latest("pk").action, "create")
        self.decision.refresh_from_db()
        self.assertEqual(self.decision.status, "decided")
        self.assertEqual(Option.objects.get(pk=self.italy.pk).status, "chosen")
        self.assertEqual(Option.objects.get(pk=self.spain.pk).status, "aside")

    def test_choose_reports_clashes(self):
        make_stay(self.jody.person, self.lisbon, SOON + timedelta(2), SOON + timedelta(6))
        result = decide.choose(self.jody, self.italy)
        self.assertEqual([w["kind"] for w in result["warnings"]], ["clash"])

    def test_undo_removes_untouched_stays_and_keeps_changed_ones(self):
        rome, bologna = decide.choose(self.jody, self.italy)["stays"]
        services.save_stay(self.jody, {"title": "Booked the flat"}, bologna)
        result = decide.undo_choice(self.jody, self.decision)
        self.assertEqual(result["removed"], 1)
        self.assertEqual([s.pk for s in result["kept"]], [bologna.pk])
        self.assertFalse(Stay.objects.filter(pk=rome.pk).exists())
        self.assertTrue(Stay.objects.filter(pk=bologna.pk).exists())
        self.decision.refresh_from_db()
        self.assertEqual(self.decision.status, "open")
        self.assertEqual(
            set(self.decision.options.values_list("status", flat=True)), {Option.Status.OPEN}
        )

    def test_an_option_set_aside_by_hand_stays_aside_after_undo(self):
        decide.set_aside(self.jody, self.spain, "Too hot")
        decide.choose(self.jody, self.italy)
        decide.undo_choice(self.jody, self.decision)
        self.assertEqual(Option.objects.get(pk=self.spain.pk).status, "aside")
        decide.bring_back(self.jody, Option.objects.get(pk=self.spain.pk))
        self.assertEqual(Option.objects.get(pk=self.spain.pk).status, "open")

    def test_cannot_choose_twice_or_with_no_stops(self):
        empty = self.option("Empty", [])
        with self.assertRaises(services.ServiceError):
            decide.choose(self.jody, empty)
        decide.choose(self.jody, self.italy)
        with self.assertRaises(services.ServiceError):
            decide.choose(self.jody, Option.objects.get(pk=self.spain.pk))
        with self.assertRaises(services.ServiceError):
            decide.bring_back(self.jody, Option.objects.get(pk=self.spain.pk))

    def test_someone_else_cannot_choose(self):
        with self.assertRaises(services.NotFound):
            decide.choose(self.anna, self.italy)


class CopyTests(Base):
    def test_copy_keeps_stops_and_ratings_and_remembers_the_first(self):
        decide.save_rating(self.jody, self.italy, self.must, Rating.STRONG, "Trains")
        variant = decide.copy_option(self.jody, self.italy, "Italy, Bologna first")
        self.assertEqual(variant.based_on, self.italy)
        self.assertEqual([s.place for s in variant.stops.all()], [self.rome, self.bologna])
        self.assertEqual(variant.ratings.get().rating, Rating.STRONG)
        again = decide.copy_option(self.jody, variant)
        self.assertEqual(again.based_on, self.italy)  # one level: points at the root
        self.italy.delete()
        variant.refresh_from_db()
        self.assertIsNone(variant.based_on)


class PrivacyTests(Base):
    """Options are not stays: nothing that reads stays may show them."""

    def setUp(self):
        super().setUp()
        share(self.jody, self.anna, "full")  # anna sees all jody shares
        share(self.anna, self.jody, "full")
        # Anna will be in Rome exactly when jody's Italy option would be.
        self.hers = self.anna_in(self.rome, 2, 8)

    def test_not_in_a_followers_feed_or_search(self):
        feed = services.feed(
            self.anna, access.visible_stays(self.anna), access.visible_events(self.anna)
        )
        self.assertEqual([s["person"] for s in feed["stays"]], [self.anna.person.pk])
        self.assertNotIn("Bologna", text(feed))
        self.assertEqual(services.search(self.anna, "Bologna"), [])
        self.assertNotIn("Bologna", text(services.overview(self.anna)))

    def test_not_in_overlaps_for_either_side(self):
        self.assertEqual(overlaps.find_overlaps(self.jody), [])
        self.assertEqual(overlaps.find_overlaps(self.anna), [])
        overlaps.sync(self.jody)
        overlaps.sync(self.anna)
        self.assertEqual(overlaps.new_count(self.anna), 0)

    def test_not_in_clashes_or_stay_limits(self):
        make_stay(self.jody.person, self.lisbon, SOON + timedelta(1), SOON + timedelta(4))
        self.assertEqual(plan_checks.issues(self.jody.person), [])
        self.jody.profile.nationalities = "ZA"
        self.jody.profile.save()
        make_stay(self.jody.person, self.lisbon, SOON - timedelta(75), SOON - timedelta(1))
        agent_rules.sync(self.jody)
        self.assertEqual(Finding.objects.filter(user=self.jody, kind="stay_limit").count(), 0)

    def test_not_in_the_calendar_feed(self):
        make_stay(self.jody.person, self.lisbon, SOON - timedelta(9), SOON - timedelta(1))
        body = calendar.feed(self.jody, True, "testserver", "http://testserver")
        self.assertIn("Lisbon", body)
        for word in ("Bologna", "Madrid", "Italy", "Spring: where?"):
            self.assertNotIn(word, body)

    def test_not_in_emails(self):
        for user in (self.jody, self.anna):
            user.email = f"{user.username}@example.com"
            user.save()
            user.profile.overlap_emails = "immediate"
            user.profile.save()
        for cmd in ("check_overlaps", "send_digests"):
            call_command(cmd, stdout=StringIO())
        self.assertEqual(mail.outbox, [])

    def test_pages_and_actions_are_the_owners_alone(self):
        self.client.force_login(self.anna)
        o = self.italy.pk
        gets = ("", "edit/", "compare/", "history/", "history/1/", "delete/", "options/new/")
        for tail in (*gets, f"options/{o}/edit/"):
            self.assertEqual(self.client.get(self.url(tail)).status_code, 404, tail)
        for tail in (
            f"options/{o}/choose/",
            f"options/{o}/delete/",
            "do/drop/",
            f"options/{o}/rate/",
        ):
            self.assertEqual(self.client.post(self.url(tail)).status_code, 404, tail)
        self.assertEqual(self.client.post(f"/priorities/{self.must.pk}/remove/").status_code, 404)
        self.assertTrue(Option.objects.filter(pk=o, status="open").exists())
        self.assertEqual(props(self.client, "/decide/")["open"], [])

    def test_the_plans_feed_carries_only_your_own(self):
        mine = props(self.client, "/lines/")["feed"]["decisions"]
        self.assertEqual([d["title"] for d in mine], ["Spring: where?"])
        self.assertEqual(mine[0]["person"], self.jody.person.pk)
        self.client.force_login(self.anna)
        for path in ("/", "/lines/", "/map/"):
            feed = props(self.client, path)["feed"]
            self.assertEqual(feed["decisions"], [])
            self.assertNotIn("Bologna", text(feed))

    def test_export_has_them_for_the_owner_only(self):
        data = decide.export_for(self.jody)
        self.assertEqual([d["title"] for d in data["decisions"]], ["Spring: where?"])
        self.assertEqual(decide.export_for(self.anna)["decisions"], [])
        self.assertNotIn("Bologna", text(export(self.anna)))


class VersionTests(Base):
    def test_every_change_saves_a_version_with_a_snapshot(self):
        decide.record(self.decision, "Started")
        apart(self.decision)
        stop = self.italy.stops.last()
        decide.move_stop(self.jody, stop, "up")
        v = self.decision.versions.first()
        self.assertEqual(v.number, 2)
        self.assertEqual(v.summary, "Moved Bologna before Rome in “Italy”")
        italy = next(o for o in v.snapshot["options"] if o["title"] == "Italy")
        self.assertEqual([s["place"] for s in italy["stops"]], ["Bologna", "Rome"])
        self.assertEqual(v.snapshot["priorities"][0]["label"], "No car")

    def test_quick_edits_by_one_author_collapse_and_another_author_does_not(self):
        decide.record(self.decision, "Started")
        decide.save_rating(self.jody, self.italy, self.must, Rating.STRONG)
        decide.save_rating(self.jody, self.italy, self.nice, Rating.FINE)
        self.assertEqual(self.decision.versions.count(), 1)
        self.assertIn("rated", self.decision.versions.first().summary)
        decide.save_rating(self.jody, self.spain, self.nice, Rating.FINE, by="Claude")
        self.assertEqual(self.decision.versions.count(), 2)
        self.assertEqual(self.decision.versions.first().by, "Claude")

    def test_restore_puts_options_stops_ratings_and_priorities_back(self):
        decide.save_rating(self.jody, self.italy, self.must, Rating.STRONG, "Trains")
        first = self.decision.versions.first()
        apart(self.decision)
        decide.remove_stop(self.jody, self.italy.stops.first())
        apart(self.decision)
        decide.delete_option(self.jody, self.spain)
        apart(self.decision)
        decide.remove_priority(self.jody, self.nice)
        apart(self.decision)
        extra = self.option("Colombia", [(self.bogota, 30)])
        decide.record(self.decision, "Added Colombia")
        changes = decide.changes_since(first.snapshot, decide.snapshot(self.decision))
        self.assertIn("“Spain” was removed since.", changes)
        self.assertIn("“Colombia” was added since.", changes)
        self.assertIn("Rome was removed from “Italy” since.", changes)
        count = self.decision.versions.count()

        decide.restore(self.jody, self.decision, first)
        titles = sorted(self.decision.options.values_list("title", flat=True))
        self.assertEqual(titles, ["Italy", "Spain"])
        self.assertFalse(Option.objects.filter(pk=extra.pk).exists())
        italy = self.decision.options.get(title="Italy")
        self.assertEqual(italy.pk, self.italy.pk)  # the same option, not a new one
        self.assertEqual([s.place.name for s in italy.stops.all()], ["Rome", "Bologna"])
        self.assertEqual(italy.ratings.get().note, "Trains")
        self.assertEqual(
            sorted(self.decision.priorities.values_list("label", flat=True)),
            ["Good food", "No car"],
        )
        # Restoring is itself a version, so the state it replaced is still there.
        self.assertEqual(self.decision.versions.count(), count + 1)
        self.assertIn("Restored the version of", self.decision.versions.first().summary)
        before_restore = self.decision.versions.all()[1]
        self.assertIn("Colombia", text(before_restore.snapshot))

    def test_restore_never_touches_real_stays(self):
        decide.record(self.decision, "Started")
        early = self.decision.versions.first()
        apart(self.decision)
        stays = decide.choose(self.jody, self.italy)["stays"]
        result = decide.restore(self.jody, self.decision, early)
        self.assertTrue(result["kept_choice"])
        self.assertEqual(Stay.objects.filter(pk__in=[s.pk for s in stays]).count(), 2)
        self.decision.refresh_from_db()
        self.assertEqual(self.decision.status, "decided")
        self.assertEqual(Option.objects.get(pk=self.italy.pk).status, "chosen")

    def test_only_the_newest_versions_are_kept(self):
        old = decide.MAX_VERSIONS
        decide.MAX_VERSIONS = 5
        try:
            for n in range(9):
                apart(self.decision)
                decide.record(self.decision, f"Change {n}")
        finally:
            decide.MAX_VERSIONS = old
        kept = list(self.decision.versions.values_list("summary", flat=True))
        self.assertEqual(kept, [f"Change {n}" for n in (8, 7, 6, 5, 4)])

    def test_history_is_the_owners_alone(self):
        decide.record(self.decision, "Started")
        with self.assertRaises(services.NotFound):
            decide.get_version(self.anna, self.decision, 1)
        with self.assertRaises(services.NotFound):
            decide.restore(self.anna, self.decision, self.decision.versions.first())
        self.assertEqual(len(decide.export_for(self.jody)["decisions"][0]["versions"]), 1)

    def test_history_pages(self):
        decide.record(self.decision, "Started")
        apart(self.decision)
        decide.delete_option(self.jody, self.spain)
        p = props(self.client, self.url("history/1/"))
        self.assertEqual(p["changes"], ["“Spain” was removed since."])
        self.assertFalse(p["latest"])
        r = post_page(self.client, self.url("history/1/restore/"))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(self.decision.options.filter(title="Spain").exists())
        self.assertEqual(len(props(self.client, self.url("history/"))["history"]), 3)


class PriorityTests(Base):
    def test_standing_list_on_travel_details(self):
        post_page(self.client, "/priorities/add/", {"label": "Hiking nearby", "weight": "must"})
        post_page(self.client, "/priorities/add/", {"label": ["Step-free access", "Good food"]})
        card = props(self.client, "/todo/details/")["matters"]
        self.assertEqual(
            [(p["label"], p["weight"]) for p in card["priorities"]],
            [
                ("Hiking nearby", "must"),
                ("Step-free access", "important"),
                ("Good food", "important"),
            ],
        )
        self.assertNotIn("Hiking nearby", card["suggested"])
        self.assertIn("Easy to walk around", card["suggested"])  # separate from step-free
        pk = card["priorities"][0]["id"]
        post_page(self.client, f"/priorities/{pk}/set/", {"weight": "nice"})
        self.assertEqual(Priority.objects.get(pk=pk).weight, "nice")
        post_page(self.client, f"/priorities/{pk}/remove/")
        self.assertFalse(Priority.objects.filter(pk=pk).exists())

    def test_a_new_decision_starts_from_a_copy(self):
        decide.add_priority(self.jody, "Hiking nearby", Weight.MUST)
        r = post_page(
            self.client,
            "/decide/new/",
            {"title": "Autumn?", "start_date": "2028-09-01", "end_date": "2028-10-01"},
        )
        self.assertEqual(r.status_code, 302)
        d = Decision.objects.get(title="Autumn?")
        own = d.priorities.get()
        self.assertEqual((own.label, own.weight), ("Hiking nearby", "must"))
        decide.set_priority(self.jody, own, weight=Weight.SKIP)
        self.assertEqual(decide.standing(self.jody).get().weight, "must")  # the list is untouched

    def test_same_label_twice_is_one(self):
        a = decide.add_priority(self.jody, "Hiking  nearby")
        b = decide.add_priority(self.jody, "hiking nearby")
        self.assertEqual(a.pk, b.pk)


class PageTests(Base):
    def test_list_detail_and_compare(self):
        decide.save_rating(self.jody, self.italy, self.must, Rating.WEAK)
        decide.save_rating(self.jody, self.spain, self.must, Rating.STRONG)
        cards = props(self.client, "/decide/")["open"]
        self.assertEqual(cards[0]["options"], ["Italy", "Spain"])
        p = props(self.client, self.url())
        self.assertEqual([o["title"] for o in p["options"]], ["Italy", "Spain"])
        self.assertEqual(p["options"][0]["checks"]["nights"], 30)
        self.assertEqual([r["verdict"] for r in p["ranking"]], ["Fits best", "Breaks a must-have"])
        self.assertEqual(p["ranking"][0]["option"], self.spain.pk)
        self.assertEqual(page(self.client, self.url("compare/"))["component"], "decide/Compare")

    def test_invalid_decision_comes_back_with_errors(self):
        r = post_page(
            self.client,
            "/decide/new/",
            {"title": "Backwards", "start_date": "2028-09-10", "end_date": "2028-09-01"},
        )
        self.assertEqual(r.status_code, 422)
        self.assertIn("after the start", text(r.json()["props"]["form"]))

    def test_option_and_stops_through_the_pages(self):
        r = post_page(self.client, self.url("options/new/"), {"title": "Portugal", "notes": ""})
        o = Option.objects.get(title="Portugal")
        self.assertEqual(r["Location"], self.url(f"options/{o.pk}/edit/"))
        for place, nights in ((self.lisbon, 7), (self.madrid, 4)):
            post_page(
                self.client,
                self.url(f"options/{o.pk}/stops/add/"),
                {"stop-place_id": place.pk, "stop-nights": nights},
            )
        second = o.stops.last()
        post_page(self.client, self.url(f"options/{o.pk}/stops/{second.pk}/up/"))
        self.assertEqual([s.place.name for s in o.stops.all()], ["Madrid", "Lisbon"])
        post_page(self.client, self.url(f"options/{o.pk}/stops/{second.pk}/remove/"))
        self.assertEqual([s.place.name for s in o.stops.all()], ["Lisbon"])
        r = post_page(self.client, self.url(f"options/{o.pk}/stops/add/"), {"stop-nights": 3})
        self.assertEqual(r.status_code, 422)
        self.assertIn("Pick a place", text(r.json()["props"]["stop_form"]))

    def test_rate_choose_and_reopen_through_the_pages(self):
        post_page(
            self.client,
            self.url(f"options/{self.italy.pk}/rate/"),
            {"priority": self.must.pk, "rating": "strong", "note": "Trains"},
        )
        self.assertEqual(OptionRating.objects.get().by, "you")
        post_page(self.client, self.url(f"options/{self.italy.pk}/choose/"), {"reason": "Trains"})
        self.assertEqual(Stay.objects.filter(person=self.jody.person).count(), 2)
        p = props(self.client, self.url())
        self.assertEqual(p["decision"]["status"], "decided")
        self.assertEqual(len(p["stays"]), 2)
        post_page(self.client, self.url("do/reopen/"))
        self.assertEqual(Stay.objects.filter(person=self.jody.person).count(), 0)

    def test_weights_copy_drop_and_delete(self):
        post_page(self.client, self.url("do/weights/"), {f"w_{self.nice.pk}": "must"})
        self.assertEqual(Priority.objects.get(pk=self.nice.pk).weight, "must")
        r = post_page(self.client, self.url(f"options/{self.italy.pk}/copy/"))
        variant = Option.objects.get(based_on=self.italy)
        self.assertEqual(r["Location"], self.url(f"options/{variant.pk}/edit/"))
        post_page(self.client, self.url("do/drop/"))
        self.assertEqual(props(self.client, "/decide/")["dropped"][0]["title"], "Spring: where?")
        post_page(self.client, self.url("do/pick-up/"))
        self.assertEqual(self.client.get(self.url("delete/")).status_code, 200)
        post_page(self.client, self.url("delete/"))
        self.assertFalse(Decision.objects.exists())
        self.assertFalse(DecisionVersion.objects.exists())

    def test_nav_has_lines_and_decide(self):
        full_menu(self.jody)
        tabs = page(self.client, "/lines/")["shared"]["nav"]["tabs"]
        self.assertEqual(
            [t["label"] for t in tabs], ["Timeline", "Lines", "Map", "List", "Decide", "Where next"]
        )
        nav = page(self.client, self.url())["shared"]["nav"]
        plans = next(i for i in nav["items"] if i["key"] == "plans")
        self.assertTrue(plans["active"])

    def test_tailor_made_opens_but_is_not_in_the_menu(self):
        data = page(self.client, "/tailor-made/")
        self.assertEqual(data["component"], "trips/Tailor")
        nav = data["shared"]["nav"]
        self.assertNotIn("Tailor-made", [t["label"] for t in nav["tabs"]])
        self.assertTrue(next(i for i in nav["items"] if i["key"] == "trips")["active"])

    def test_timeline_and_map_get_the_block(self):
        d = props(self.client, "/")["feed"]["decisions"][0]
        self.assertEqual(
            (d["start"], d["end"]), (SOON.isoformat(), (SOON + timedelta(30)).isoformat())
        )
        self.assertEqual([o["title"] for o in d["options"]], ["Italy", "Spain"])
        self.assertEqual(d["options"][0]["stops"][0]["place"]["name"], "Rome")
        decide.drop(self.jody, self.decision)
        self.assertEqual(props(self.client, "/map/")["feed"]["decisions"], [])


class ConnectorTests(Base):
    CH = "mcp:Claude"

    def call(self, tool, user=None, ok=True, scopes=("read", "write"), **arguments):
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        reply = mcp.handle(message, user or self.jody, set(scopes), self.CH)
        result = reply.get("error") or reply["result"]
        if ok:
            self.assertNotIn("code", result, result)
            self.assertFalse(result.get("isError"), result)
            return result["structuredContent"]
        return result

    def test_list_and_get(self):
        decide.add_priority(self.jody, "Hiking nearby")
        listed = self.call("list_decisions")
        self.assertEqual([d["title"] for d in listed["decisions"]], ["Spring: where?"])
        self.assertTrue(listed["decisions"][0]["url"].startswith("http"))
        self.assertEqual(listed["standing_priorities"][0]["label"], "Hiking nearby")
        got = self.call("get_decision", decision=self.decision.code)
        self.assertEqual([o["title"] for o in got["options"]], ["Italy", "Spain"])
        self.assertEqual(got["options"][0]["checks"]["nights"], 30)
        self.assertEqual([p["label"] for p in got["priorities"]], ["No car", "Good food"])

    def test_someone_elses_decision_is_not_there(self):
        self.assertEqual(self.call("list_decisions", user=self.anna)["decisions"], [])
        result = self.call("get_decision", user=self.anna, ok=False, decision=self.decision.code)
        self.assertEqual(result["code"], mcp.INVALID_PARAMS)

    def test_read_scope_cannot_write(self):
        result = self.call("choose_option", ok=False, scopes=("read",))
        self.assertIn("Unknown tool", result["message"])

    def test_add_option_with_dry_run(self):
        args = {
            "decision": self.decision.code,
            "title": "Portugal",
            "stops": [{"place": "Lisbon", "nights": 12}, {"place": "Madrid", "nights": 5}],
        }
        preview = self.call("add_option", dry_run=True, **args)
        self.assertTrue(preview["dry_run"])
        self.assertFalse(Option.objects.filter(title="Portugal").exists())
        saved = self.call("add_option", **args)
        o = Option.objects.get(pk=saved["option"]["id"])
        self.assertEqual(o.added_via, "mcp:Claude")
        self.assertEqual([s.place.name for s in o.stops.all()], ["Lisbon", "Madrid"])
        self.assertEqual(saved["checks"]["nights"], 17)
        self.assertEqual(self.decision.versions.first().by, "Claude")
        self.assertEqual(Stay.objects.count(), 0)  # an option is not a stay

    def test_rating_is_saved_with_the_assistants_name_but_never_over_yours(self):
        args = {
            "decision": self.decision.code,
            "option_id": self.italy.pk,
            "priority_id": self.must.pk,
        }
        sources = [{"title": "Trenitalia", "url": "https://www.trenitalia.com"}]
        saved = self.call("save_rating", rating="fine", note="Trains", sources=sources, **args)
        self.assertEqual((saved["action"], saved["by"]), ("saved", "Claude"))
        self.assertEqual(OptionRating.objects.get().sources[0]["title"], "Trenitalia")
        self.call("save_rating", rating="strong", **args)  # its own rating: may change
        self.assertEqual(OptionRating.objects.get().rating, "strong")
        decide.save_rating(self.jody, self.italy, self.must, Rating.WEAK, "I tried it")
        again = self.call("save_rating", rating="strong", **args)
        self.assertEqual(again["action"], "unchanged")
        r = OptionRating.objects.get()
        self.assertEqual((r.rating, r.by, r.note), ("weak", "you", "I tried it"))

    def test_choose_logs_changes_that_can_be_undone(self):
        args = {"decision": self.decision.code, "option_id": self.italy.pk}
        preview = self.call("choose_option", dry_run=True, **args)
        self.assertEqual(len(preview["stays"]), 2)
        self.assertEqual(Stay.objects.count(), 0)
        done = self.call("choose_option", **args)
        self.assertEqual([s["status"] for s in done["stays"]], ["tentative", "tentative"])
        change = Change.objects.get(pk=done["stays"][-1]["change_id"])
        self.assertEqual((change.channel, change.action), ("mcp:Claude", "create"))
        self.call("undo_last_change")
        self.assertEqual(Stay.objects.count(), 1)


class DemoTests(TestCase):
    def test_seed_demo_twice(self):
        user = make_user("maya")
        lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        make_stay(user.person, lisbon, date(2028, 5, 1), date(2028, 6, 5))
        decide.seed_demo(user, 2028)
        d = decide.seed_demo(user, 2028)
        self.assertEqual(Decision.objects.filter(owner=user).count(), 1)
        titles = list(d.options.values_list("title", flat=True))
        self.assertEqual(titles, ["Italy", "Spain", "Colombia", "Italy, Dolomites first"])
        self.assertEqual(d.options.last().based_on.title, "Italy")
        self.assertGreaterEqual(d.versions.count(), 4)
        ranked = decide.ranking(d, decide.options_of(d))
        self.assertEqual(ranked[-1]["verdict"], "Breaks a must-have")
        self.assertEqual(Stay.objects.filter(person=user.person).count(), 1)
