"""Where people are based: dates on a base, being away from it, who is along
a route, the could-stay mark, and the connector tools. All private to the
user who noted it."""

from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import known, mcp, overlaps
from travel.models import Change, KnownPerson, KnownPlace, Person, ReachOut, Stay, Trip

from . import pages
from .factories import follow, invite_to, make_contact, make_place, make_stay, make_user

START = date(2027, 5, 10)


def day(n: int) -> date:
    return START + timedelta(days=n)


class Base(TestCase):
    def setUp(self):
        self.ana = make_user("ana")
        self.porto = make_place("Porto", 41.15, -8.61, "PT")
        self.braga = make_place("Braga", 41.55, -8.42, "PT")  # ~47 km
        self.lyon = make_place("Lyon", 45.76, 4.84, "FR")
        self.visit = make_stay(self.ana.person, self.porto, start=day(0), end=day(6), title="Porto")
        self.mira = make_contact(self.ana, "Mira Okafor")
        self.record = KnownPerson.objects.create(owner=self.ana, person=self.mira)
        self.base = KnownPlace.objects.create(known=self.record, place=self.porto)
        self.client.force_login(self.ana)

    def matches(self, stay=None):
        stay = stay or self.visit
        return known.matches_for_stays(self.ana, [stay]).get(stay.pk, [])

    def call(self, tool, user=None, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            user or self.ana,
            {"read", "write"},
            "mcp:Claude",
        )
        result = reply.get("error") or reply["result"]
        return result.get("structuredContent", result)


class BaseDatesTests(Base):
    def test_a_base_with_no_dates_always_holds(self):
        [m] = self.matches()
        self.assertEqual((m.where, m.away), ("here", ""))

    def test_a_base_they_have_left_is_no_match(self):
        self.base.until_date = day(-1)
        self.base.save()
        self.assertEqual(self.matches(), [])

    def test_a_base_they_have_not_moved_to_yet_is_no_match(self):
        self.base.from_date = day(7)
        self.base.save()
        self.assertEqual(self.matches(), [])

    def test_a_base_that_starts_during_the_visit_matches(self):
        self.base.from_date = day(6)
        self.base.save()
        self.assertEqual(len(self.matches()), 1)

    def test_a_past_base_and_the_next_one_each_hold_in_their_own_time(self):
        self.base.until_date = day(-1)
        self.base.save()
        KnownPlace.objects.create(known=self.record, place=self.lyon, from_date=day(0))
        self.assertEqual(self.matches(), [])
        there = make_stay(self.ana.person, self.lyon, start=day(20), end=day(22))
        [m] = self.matches(there)
        self.assertEqual(m.place.place, self.lyon)


class AwayTests(Base):
    def test_away_for_all_of_it(self):
        make_stay(self.mira, self.lyon, start=day(-2), end=day(9))
        [m] = self.matches()
        self.assertEqual((m.away, m.away_in), ("all", "Lyon"))

    def test_away_for_part_of_it(self):
        make_stay(self.mira, self.lyon, start=day(3), end=day(9))
        [m] = self.matches()
        self.assertEqual((m.away, m.away_in), ("part", "Lyon"))

    def test_a_trip_near_home_is_not_away(self):
        make_stay(self.mira, self.braga, start=day(0), end=day(6))
        self.assertEqual(self.matches()[0].away, "")

    def test_an_idea_of_theirs_is_not_being_away(self):
        make_stay(self.mira, self.lyon, start=day(-2), end=day(9), status="idea")
        self.assertEqual(self.matches()[0].away, "")

    def test_no_reminder_for_someone_away_the_whole_time(self):
        self.ana.profile.reach_out_weeks = 60
        self.ana.profile.save()
        today = day(-20)
        self.assertEqual(len(known.due(self.ana, today)), 1)
        make_stay(self.mira, self.lyon, start=day(-2), end=day(9))
        self.assertEqual(known.due(self.ana, today), [])

    def test_a_followed_persons_hidden_trip_is_not_given_away(self):
        tomas = make_user("tomas")
        follow(self.ana, tomas, level="busy")
        record = KnownPerson.objects.create(owner=self.ana, person=tomas.person)
        KnownPlace.objects.create(known=record, place=self.porto)
        make_stay(tomas.person, self.lyon, start=day(-2), end=day(9), visibility="friends")
        mine = {m.known.person_id: m for m in self.matches()}
        self.assertEqual(mine[tomas.person.pk].away, "")


class ConnectorTests(Base):
    def test_save_a_base_and_read_it_back(self):
        sam = make_contact(self.ana, "Sam Idowu")
        saved = self.call(
            "save_home_base",
            person_id=sam.pk,
            place="Lyon",
            country="FR",
            **{"from": "2026-09-01"},
            note="Moved for work",
        )
        self.assertEqual(saved.get("action"), "create", saved)
        self.assertEqual(saved["base"]["from"], "2026-09-01")
        rows = {p["name"]: p for p in self.call("list_people")["people"]}
        self.assertEqual(rows["Sam Idowu"]["bases"][0]["place"], "Lyon, FR")
        changed = self.call(
            "save_home_base", person_id=sam.pk, base_id=saved["base"]["base_id"], until="2027-12-31"
        )
        self.assertEqual(changed["action"], "update")
        self.assertEqual(changed["base"]["until"], "2027-12-31")
        self.assertEqual(changed["base"]["from"], "2026-09-01")

    def test_dry_run_saves_nothing(self):
        sam = make_contact(self.ana, "Sam Idowu")
        out = self.call("save_home_base", person_id=sam.pk, place="Lyon", dry_run=True)
        self.assertTrue(out["dry_run"], out)
        self.assertFalse(KnownPlace.objects.filter(known__person=sam).exists())

    def test_until_before_from_is_refused(self):
        out = self.call(
            "save_home_base",
            person_id=self.mira.pk,
            place="Lyon",
            **{"from": "2027-02-01"},
            until="2027-01-01",
        )
        self.assertIn("until is before from", str(out))

    def test_nobody_else_can_read_or_set_it(self):
        other = make_user("other")
        out = self.call("save_home_base", other, person_id=self.mira.pk, place="Lyon")
        self.assertIn("person_id must be", str(out))
        out = self.call("remove_home_base", other, base_id=self.base.pk)
        self.assertIn("No base", str(out))
        self.assertTrue(KnownPlace.objects.filter(pk=self.base.pk).exists())
        self.assertEqual(self.call("who_do_i_know", other, country="PT")["people"], [])
        self.assertNotIn("Mira", str(self.call("list_people", other)))

    def test_a_follower_never_sees_the_notes_on_them_or_on_others(self):
        tomas = make_user("tomas")
        follow(tomas, self.ana, level="full")
        for row in self.call("list_people", tomas)["people"]:
            self.assertNotIn("bases", row)
        self.assertEqual(self.call("who_do_i_know", tomas, place="Porto")["people"], [])

    def test_who_do_i_know_with_and_without_dates(self):
        [row] = self.call("who_do_i_know", place="Porto")["people"]
        self.assertEqual(row["person"]["name"], "Mira Okafor")
        self.assertNotIn("away_then", row)
        make_stay(self.mira, self.lyon, start=day(-2), end=day(9))
        [row] = self.call(
            "who_do_i_know", place="Porto", start=day(0).isoformat(), end=day(6).isoformat()
        )["people"]
        self.assertEqual((row["away_then"], row["away_in"]), ("all", "Lyon"))
        self.base.until_date = day(-5)
        self.base.save()
        out = self.call(
            "who_do_i_know", place="Porto", start=day(0).isoformat(), end=day(6).isoformat()
        )
        self.assertEqual(out["people"], [])

    def test_who_is_along_a_trip(self):
        trip = Trip.objects.create(owner=self.ana, title="North loop")
        self.visit.trip = trip
        self.visit.save()
        idea = make_stay(
            self.ana.person, self.lyon, start=day(10), end=day(12), status="idea", trip=trip
        )
        sam = make_contact(self.ana, "Sam Idowu")
        make_stay(sam, self.porto, start=day(2), end=day(3), title="Conference")
        out = self.call("who_is_along", trip_id=trip.pk)
        first, second = out["stops"]
        self.assertEqual(first["based_there"][0]["person"]["name"], "Mira Okafor")
        self.assertIn("Porto", first["based_there"][0]["message_draft"])
        self.assertEqual(
            [r["person"]["name"] for r in first["travelling_there_too"]], ["Sam Idowu"]
        )
        self.assertEqual((second["stay_id"], second["based_there"]), (idea.pk, []))

    def test_who_is_along_only_takes_the_users_own_stays(self):
        theirs = make_stay(self.mira, self.lyon, start=day(0), end=day(1))
        self.assertIn(
            "stays of the user's own", str(self.call("who_is_along", stay_ids=[theirs.pk]))
        )

    def test_where_is_falls_back_to_the_base(self):
        out = self.call("where_is", person_id=self.mira.pk, date=day(1).isoformat())
        self.assertEqual(out["stays"], [])
        self.assertEqual(out["based"][0]["place"], "Porto, PT")
        self.assertIn("probably at their base", out["note"])

    def test_could_stay_is_only_what_the_user_said(self):
        rows = {p["name"]: p for p in self.call("list_people")["people"]}
        self.assertIsNone(rows["Mira Okafor"]["could_stay_with_them"])
        out = self.call("save_person_notes", person_id=self.mira.pk, could_stay_with_them="maybe")
        self.assertIn("must be yes, ask or null", str(out))
        out = self.call(
            "save_person_notes",
            person_id=self.mira.pk,
            could_stay_with_them="ask",
            reach_out="mira@example.org",
            tags=["climbing", "host"],
        )
        self.assertEqual(out["notes"]["could_stay_with_them"], "ask")
        self.assertEqual(out["notes"]["tags"], ["climbing", "host"])
        out = self.call("save_person_notes", person_id=self.mira.pk, could_stay_with_them=None)
        self.assertIsNone(out["notes"]["could_stay_with_them"])
        self.assertEqual(out["notes"]["reach_out"], "mira@example.org")

    def test_add_a_contact_with_where_they_live(self):
        out = self.call("add_contact", name="Noor Haddad", based_in="Lyon", country="FR")
        kp = KnownPlace.objects.get(known__person_id=out["person"]["id"])
        self.assertEqual((kp.place, kp.known.owner), (self.lyon, self.ana))

    def test_remove_a_base(self):
        out = self.call("remove_home_base", base_id=self.base.pk, dry_run=True)
        self.assertTrue(KnownPlace.objects.filter(pk=self.base.pk).exists())
        self.assertEqual(out["would"], "remove")
        self.call("remove_home_base", base_id=self.base.pk)
        self.assertFalse(KnownPlace.objects.filter(pk=self.base.pk).exists())


class FeedbackTests(Base):
    def test_list_overlaps_says_who_is_based_there(self):
        soon = make_stay(
            self.ana.person,
            self.porto,
            start=timezone.localdate() + timedelta(days=5),
            end=timezone.localdate() + timedelta(days=8),
        )
        out = self.call("list_overlaps")
        [stop] = [s for s in out["based_there"] if s["stay_id"] == soon.pk]
        self.assertEqual(stop["people"][0]["person"]["name"], "Mira Okafor")
        self.assertIn("overlaps", out)

    def test_the_draft_names_the_city_they_know(self):
        village = make_stay(self.ana.person, self.braga, start=day(20), end=day(22))
        self.ana.profile.overlap_radius_km = 60
        self.ana.profile.save()
        [m] = self.matches(village)
        self.assertIn("I'll be near Porto", known.draft(m))
        [m] = self.matches()
        self.assertIn("I'll be in Porto", known.draft(m))

    def test_further_off_the_draft_names_where_the_user_really_is(self):
        vigo = make_place("Vigo", 42.24, -8.72, "ES")  # ~120 km from Porto
        far = make_stay(self.ana.person, vigo, start=day(20), end=day(22))
        for radius in (60, 200):  # "nearby", then "here" on a wide radius
            self.ana.profile.overlap_radius_km = radius
            self.ana.profile.save()
            [m] = self.matches(far)
            self.assertIn("I'll be in Vigo", known.draft(m))

    def test_a_country_wide_base_keeps_the_users_own_place(self):
        self.base.scope = "country"
        self.base.save()
        village = make_stay(self.ana.person, self.braga, start=day(20), end=day(22))
        [m] = self.matches(village)
        self.assertIn("I'll be in Braga", known.draft(m))

    def test_bases_show_in_the_change_history(self):
        sam = make_contact(self.ana, "Sam Idowu")
        saved = self.call("save_home_base", person_id=sam.pk, place="Lyon", country="FR")
        base_id = saved["base"]["base_id"]
        self.call("save_home_base", person_id=sam.pk, base_id=base_id, until="2027-12-31")
        self.call("remove_home_base", base_id=base_id)
        rows = [c for c in self.call("list_changes")["changes"] if c["kind"] == "base"]
        self.assertEqual([c["action"] for c in rows], ["delete", "update", "create"])
        self.assertEqual(rows[0]["label"], "Sam Idowu: Lyon, FR")
        self.assertEqual(rows[1]["changes"]["until"], [None, "2027-12-31"])

    def test_a_preview_leaves_no_trace_in_the_history(self):
        self.call("save_home_base", person_id=self.mira.pk, place="Lyon", dry_run=True)
        self.assertFalse(Change.objects.filter(kind="base").exists())

    def test_undo_leaves_bases_alone(self):
        self.call("save_home_base", person_id=self.mira.pk, place="Lyon", country="FR")
        out = self.call("undo_last_change")
        self.assertIn("No change to undo", str(out))
        self.assertEqual(KnownPlace.objects.filter(known=self.record).count(), 2)

    def test_both_histories_list_bases_changed_either_way(self):
        self.call("save_home_base", person_id=self.mira.pk, place="Lyon", country="FR")
        self.client.post(reverse("travel:known_place_delete", args=[self.base.pk]))
        data = pages.props(self.client, reverse("travel:profile"))
        self.assertEqual(
            [c["text"] for c in data["changes"]],
            ["Deleted base “Mira Okafor: Porto, PT”", "Added base “Mira Okafor: Lyon, FR”"],
        )
        rows = [c for c in self.call("list_changes")["changes"] if c["kind"] == "base"]
        self.assertEqual([(c["action"], c["channel"]) for c in rows][0], ("delete", "web"))

    def test_a_base_that_ends_during_the_visit_says_when(self):
        self.base.until_date = day(2)
        self.base.save()
        url = reverse("travel:stay_detail", args=[self.visit.code])
        [row] = pages.props(self.client, url)["known"]
        self.assertEqual(row["note"], "there until 12 May")

    def test_a_reminder_date_is_never_a_bare_past_day(self):
        url = reverse("travel:stay_detail", args=[self.visit.code])
        [row] = pages.props(self.client, url)["known"]
        self.assertEqual((row["remind"], row["remind_due"]), ("19 Apr 2027", False))
        soon = make_stay(
            self.ana.person,
            self.porto,
            start=timezone.localdate() + timedelta(days=3),
            end=timezone.localdate() + timedelta(days=5),
        )
        [row] = pages.props(self.client, reverse("travel:stay_detail", args=[soon.code]))["known"]
        self.assertTrue(row["remind_due"])

    def test_a_new_contact_gets_the_least_used_colour(self):
        from travel.views_people import PALETTE, _next_colour

        for i, colour in enumerate(PALETTE):
            person = make_contact(self.ana, f"P{i}")
            person.colour = colour
            person.save()
        spare = PALETTE[3]
        Person.objects.filter(owner=self.ana, colour=spare).delete()
        self.ana.person.colour = PALETTE[0]
        self.ana.person.save()
        self.mira.colour = PALETTE[0]
        self.mira.save()
        self.assertEqual(_next_colour(self.ana), spare)


class RemainingFindingsTests(Base):
    def test_a_base_is_edited_where_it_stands(self):
        url = reverse("travel:known_place_edit", args=[self.base.pk])
        self.client.post(
            url, {"scope": "country", "from_date": "2027-01-05", "until_date": "", "note": "flat"}
        )
        self.base.refresh_from_db()
        self.assertEqual(
            (self.base.scope, str(self.base.from_date), self.base.note),
            ("country", "2027-01-05", "flat"),
        )
        self.assertEqual(Change.objects.filter(kind="base").latest("pk").action, "update")
        # An end before the start is refused, and someone else's base is not found.
        self.client.post(
            url,
            {"scope": "city", "from_date": "2027-03-01", "until_date": "2027-02-01", "note": ""},
        )
        self.base.refresh_from_db()
        self.assertEqual(self.base.scope, "country")
        self.client.force_login(make_user("eve"))
        self.assertEqual(self.client.post(url, {"scope": "city"}).status_code, 404)

    def test_a_deleted_stay_is_put_back_from_the_profile(self):
        self.client.post(reverse("travel:stay_delete", args=[self.visit.code]))
        self.assertFalse(Stay.objects.filter(person=self.ana.person).exists())
        [row] = pages.props(self.client, reverse("travel:profile"))["changes"]
        self.client.post(row["undo"])
        self.assertEqual(Stay.objects.get(person=self.ana.person).title, "Porto")
        rows = pages.props(self.client, reverse("travel:profile"))["changes"]
        self.assertEqual([r["undo"] for r in rows], ["", ""])  # undone, and the undoing itself
        # Nobody else can undo it.
        change = Change.objects.filter(user=self.ana).first()
        self.client.force_login(make_user("eve"))
        undo = reverse("travel:change_undo", args=[change.pk])
        self.assertEqual(self.client.post(undo).status_code, 404)

    def test_a_draft_writes_rough_dates_in_words(self):
        self.visit.date_precision = "about"
        self.visit.save()
        self.assertIn("around 10", known.draft(self.matches()[0]))
        self.assertNotIn("~", known.draft(self.matches()[0]))
        self.visit.date_precision = "month"
        self.visit.save()
        text = known.draft(self.matches()[0])
        self.assertIn("some time in May 2027", text)
        self.assertNotIn("TBC", text)

    def test_whoever_the_stay_is_for_is_not_also_a_companion(self):
        from travel.forms import StayForm

        me = self.ana.person
        form = StayForm(
            {
                "person": me.pk,
                "start_date": "2027-08-01",
                "end_date": "2027-08-05",
                "category": "personal",
                "status": "confirmed",
                "visibility": "private",
                "companions": [me.pk, self.mira.pk],
                "place_id": self.porto.pk,
                "place_name": "Porto",
                "place_country": "PT",
                "place_lat": "41.15",
                "place_lng": "-8.61",
            },
            user=self.ana,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(list(form.cleaned_data["companions"]), [self.mira])


class VisitingTests(Base):
    """A contact has no account; the pages that list overlaps must cope."""

    def setUp(self):
        super().setUp()
        self.sam = make_contact(self.ana, "Sam Idowu")
        make_stay(self.sam, self.porto, start=day(2), end=day(3), title="Conference")

    def test_the_overlaps_page_opens_with_a_contact_on_it(self):
        self.record.reach_out = "mira@example.org"
        self.record.save()
        make_stay(self.mira, self.porto, start=day(1), end=day(2))
        data = pages.props(self.client, reverse("travel:overlaps"))
        names = {f["person"]["name"]: f for f in data["friends"]}
        self.assertEqual(set(names), {"Sam Idowu", "Mira Okafor"})
        self.assertEqual(names["Mira Okafor"]["reach_out"], "mira@example.org")
        self.assertEqual((names["Sam Idowu"]["reach_out"], names["Sam Idowu"]["mailto"]), ("", ""))

    def test_the_stay_page_lists_who_is_visiting_as_well_as_who_lives_there(self):
        data = pages.props(self.client, reverse("travel:stay_detail", args=[self.visit.code]))
        self.assertEqual([v["person"]["name"] for v in data["visiting"]], ["Sam Idowu"])
        self.assertEqual([k["person"]["name"] for k in data["known"]], ["Mira Okafor"])

    def test_someone_only_nearby_is_not_tagged_as_here(self):
        far = make_place("Vigo", 42.24, -8.72, "ES")  # ~120 km
        theirs = make_stay(self.mira, far, start=day(0), end=day(6))
        overlaps.sync(self.ana)
        self.assertNotIn(theirs.pk, overlaps.highlighted_stay_ids(self.ana))
        self.assertIn(self.visit.pk, overlaps.highlighted_stay_ids(self.ana))  # Sam is here


class ConvertTests(Base):
    def setUp(self):
        super().setUp()
        self.sam = make_contact(self.ana, "Sam Idowu")
        self.stand_in = make_stay(
            self.sam, self.lyon, start=date(2026, 1, 1), end=date(2030, 1, 1), title="Sam's base"
        )
        self.real = make_stay(self.sam, self.porto, start=day(2), end=day(3), title="Conference")

    def test_it_previews_first(self):
        out = self.call("convert_base_stays")
        self.assertTrue(out["dry_run"])
        [row] = out["would_convert"]
        self.assertEqual((row["stay_id"], row["becomes_base"]["until"]), (self.stand_in.pk, None))
        self.assertTrue(Stay.objects.filter(pk=self.stand_in.pk).exists())
        self.assertFalse(KnownPlace.objects.filter(known__person=self.sam).exists())

    def test_convert_drops_the_made_up_end(self):
        out = self.call("convert_base_stays", dry_run=False)
        self.assertFalse(out["dry_run"])
        kp = KnownPlace.objects.get(known__person=self.sam)
        self.assertEqual((kp.place, kp.from_date, kp.until_date), (self.lyon, None, None))
        self.assertFalse(Stay.objects.filter(pk=self.stand_in.pk).exists())
        self.assertTrue(Stay.objects.filter(pk=self.real.pk).exists())

    def test_a_real_end_can_be_kept(self):
        self.call(
            "convert_base_stays", stay_ids=[self.stand_in.pk], keep_end_dates=True, dry_run=False
        )
        self.assertEqual(
            KnownPlace.objects.get(known__person=self.sam).until_date, date(2030, 1, 1)
        )

    def test_made_up_dates_are_dropped_unless_kept(self):
        [row] = self.call("convert_base_stays")["would_convert"]
        self.assertEqual(row["becomes_base"], {"place": "Lyon, FR", "from": None, "until": None})
        self.assertEqual(row["stay_dates"], ["2026-01-01", "2030-01-01"])
        [row] = self.call("convert_base_stays", keep_start_dates=True)["would_convert"]
        self.assertEqual(row["becomes_base"]["from"], "2026-01-01")

    def test_someone_who_already_has_that_base_gets_no_second_one(self):
        record = KnownPerson.objects.create(owner=self.ana, person=self.sam)
        had = KnownPlace.objects.create(known=record, place=self.lyon)
        [row] = self.call("convert_base_stays")["would_convert"]
        self.assertIsNone(row["becomes_base"])
        self.assertEqual(row["bases_they_already_have"][0]["base_id"], had.pk)
        self.call("convert_base_stays", dry_run=False)
        self.assertEqual(list(KnownPlace.objects.filter(known=record)), [had])
        self.assertFalse(Stay.objects.filter(pk=self.stand_in.pk).exists())

    def test_a_base_elsewhere_is_flagged(self):
        record = KnownPerson.objects.create(owner=self.ana, person=self.sam)
        KnownPlace.objects.create(known=record, place=self.porto)
        [row] = self.call("convert_base_stays")["would_convert"]
        self.assertEqual(row["becomes_base"]["place"], "Lyon, FR")
        self.assertIn("second base", row["result"])

    def test_only_stays_noted_for_contacts(self):
        out = self.call("convert_base_stays", stay_ids=[self.visit.pk], dry_run=False)
        self.assertIn("noted for the user's contacts", str(out))
        self.assertTrue(Stay.objects.filter(pk=self.visit.pk).exists())


class PageTests(Base):
    def test_add_a_base_with_dates(self):
        url = reverse("travel:known_edit", args=[self.mira.pk])
        self.client.post(
            url,
            {
                "add_place": "1",
                "kp-place_name": "Lyon",
                "kp-place_lat": "45.76",
                "kp-place_lng": "4.84",
                "kp-place_country": "FR",
                "kp-scope": "city",
                "kp-from_date": "2027-09-01",
                "kp-until_date": "2028-06-30",
            },
        )
        kp = KnownPlace.objects.get(known=self.record, place__name="Lyon")
        self.assertEqual((kp.from_date, kp.until_date), (date(2027, 9, 1), date(2028, 6, 30)))
        rows = pages.props(self.client, url)["places"]
        self.assertEqual(rows[-1]["dates"], "1 Sep 2027 to 30 Jun 2028")

    def test_the_stay_page_says_who_is_away_and_drafts_a_message(self):
        make_stay(self.mira, self.lyon, start=day(3), end=day(9))
        url = reverse("travel:stay_detail", args=[self.visit.code])
        [row] = pages.props(self.client, url)["known"]
        self.assertEqual(row["away"], "away for part of it, in Lyon")
        self.assertEqual(row["host"], "")
        [draft] = row["drafts"]
        self.assertIn("Hi Mira, I'll be in Porto", draft["text"])

    def test_asking_to_stay_is_offered_only_when_the_user_marked_it(self):
        self.record.can_host = "yes"
        self.record.save()
        url = reverse("travel:stay_detail", args=[self.visit.code])
        [row] = pages.props(self.client, url)["known"]
        self.assertEqual(row["host"], "Yes, they've offered")
        self.assertEqual(len(row["drafts"]), 2)
        self.assertIn("stay with you", row["drafts"][1]["text"])

    def test_the_could_stay_mark_is_saved_from_the_notes_form(self):
        url = reverse("travel:known_edit", args=[self.mira.pk])
        self.client.post(url, {"k-can_host": "ask", "k-how_known": "School"})
        self.record.refresh_from_db()
        self.assertEqual((self.record.can_host, self.record.how_known), ("ask", "School"))

    def test_a_follower_of_mine_sees_none_of_it(self):
        tomas = make_user("tomas")
        follow(tomas, self.ana, level="full")
        self.visit.visibility = "friends"
        self.visit.save()
        self.client.force_login(tomas)
        url = reverse("travel:stay_detail", args=[self.visit.code])
        self.assertIsNone(pages.props(self.client, url)["known"])
        self.assertEqual(
            self.client.get(reverse("travel:known_edit", args=[self.mira.pk])).status_code, 404
        )
        self.assertFalse(ReachOut.objects.exists())


class LastFindingsTests(Base):
    def test_bases_are_on_the_map_for_their_owner_alone(self):
        left = timezone.localdate() - timedelta(days=3)
        KnownPlace.objects.create(known=self.record, place=self.lyon, until_date=left)
        bases = pages.props(self.client, reverse("travel:map"))["bases"]
        self.assertEqual([(b["name"], b["where"]) for b in bases], [("Mira Okafor", "Porto, PT")])
        self.client.force_login(make_user("eve"))
        self.assertEqual(pages.props(self.client, reverse("travel:map"))["bases"], [])

    def test_a_drive_apart_is_close_by_not_the_same_place(self):
        friend = make_user("ben")
        follow(self.ana, friend)
        make_stay(friend.person, self.braga, start=day(1), end=day(3), visibility="friends")
        make_stay(friend.person, self.porto, start=day(4), end=day(5), visibility="friends")
        self.ana.profile.overlap_radius_km = 60
        self.ana.profile.save()
        rows = self.call("list_overlaps")["overlaps"]
        labels = {r["theirs"]["place"]["name"]: r["kind_label"] for r in rows}
        self.assertEqual(labels, {"Braga": "Close by, same time", "Porto": "Same place, same time"})

    def test_nationalities_are_picked_by_country(self):
        form = pages.props(self.client, reverse("travel:contact_edit", args=[self.mira.pk]))["form"]
        field = form["fields"]["nationalities"]
        self.assertEqual(field["picker"], "countries")
        self.assertIn(["PT", "Portugal"], field["choices"])
        self.assertNotIn("GB-ENG", [c[0] for c in field["choices"]])

    def test_boards_are_in_the_menu_once_you_have_one(self):
        from travel.models_board import Board

        def keys():
            nav = pages.page(self.client, reverse("travel:stay_list"))["shared"]["nav"]
            return [i["key"] for i in nav["items"]]

        self.assertNotIn("threads", keys())
        invite_to(self.ana, "boards")
        self.assertNotIn("threads", keys())
        Board.objects.create(owner=self.ana, name="Spring")
        self.assertIn("threads", keys())

    def test_the_contact_page_shows_and_keeps_nationalities(self):
        self.mira.nationalities = "PT"
        self.mira.save()
        url = reverse("travel:contact_edit", args=[self.mira.pk])
        field = pages.props(self.client, url)["form"]["fields"]["nationalities"]
        self.assertEqual(field["value"], "PT")
        self.client.post(
            url,
            {"name": "Mira Okafor", "colour": "#2563eb", "notes": "", "nationalities": "PT, BR"},
        )
        self.mira.refresh_from_db()
        self.assertEqual(self.mira.nationalities, "PT, BR")


class PicksTests(Base):
    """Choices made after the re-test: a friend who comes along, Undo, new stays."""

    def post(self, name, *args, **data):
        return self.client.post(reverse(f"travel:{name}", args=args), data)

    def test_they_are_coming_with_me_puts_them_on_the_stay_and_ends_the_reminder(self):
        [row] = pages.props(self.client, reverse("travel:stay_detail", args=[self.visit.code]))[
            "known"
        ]
        self.assertEqual(row["actions"][0]["action"], "along")
        self.post("reach_out_action", self.visit.code, self.record.pk, action="along")
        self.assertEqual(list(self.visit.companions.all()), [self.mira])
        self.assertEqual(self.matches(), [])
        self.assertFalse(ReachOut.objects.exists())
        # Saved as a change to the stay, so it shows in the history and can be undone.
        change = Change.objects.get(user=self.ana, kind="stay", item_id=self.visit.pk)
        self.assertEqual(change.action, Change.Action.UPDATE)

    def test_someone_elses_record_cannot_be_put_on_my_stay(self):
        other = make_user("otto")
        theirs = KnownPerson.objects.create(owner=other, person=make_contact(other, "Pia Lund"))
        reply = self.post("reach_out_action", self.visit.code, theirs.pk, action="along")
        self.assertEqual(reply.status_code, 404)
        self.assertFalse(self.visit.companions.exists())

    def test_a_deleted_contact_and_their_base_are_in_the_history(self):
        pk, base = self.mira.pk, self.base.pk
        self.post("contact_delete", pk)
        rows = {(c.kind, c.item_id): c for c in Change.objects.filter(user=self.ana)}
        self.assertEqual(rows[("contact", pk)].label, "Mira Okafor")
        self.assertEqual(rows[("base", base)].action, Change.Action.DELETE)
        texts = [c["text"] for c in pages.props(self.client, reverse("travel:profile"))["changes"]]
        self.assertIn("Deleted contact “Mira Okafor”", texts)
        # Listed, not undone from there.
        changes = pages.props(self.client, reverse("travel:profile"))["changes"]
        self.assertTrue(all(not c["undo"] for c in changes))

    def test_the_connector_logs_a_deleted_contact_too(self):
        self.call("update_contact", id=self.mira.pk, delete=True)
        self.assertTrue(Change.objects.filter(user=self.ana, kind="contact").exists())
        self.assertTrue(Change.objects.filter(user=self.ana, kind="base").exists())

    def test_a_restored_stay_has_its_old_address(self):
        code = self.visit.code
        self.post("stay_delete", code)
        self.assertFalse(Stay.objects.filter(code=code).exists())
        gone = Change.objects.get(user=self.ana, kind="stay", action=Change.Action.DELETE)
        self.post("change_undo", gone.pk)
        back = Stay.objects.get(code=code)
        self.assertEqual((back.place, back.start_date), (self.porto, day(0)))
        page = self.client.get(reverse("travel:stay_detail", args=[code]))
        self.assertEqual(page.status_code, 200)

    def test_a_new_stay_on_the_web_starts_as_tentative_and_saved_ones_keep_theirs(self):
        form = pages.props(self.client, reverse("travel:stay_create"))["form"]
        self.assertEqual(form["fields"]["status"]["value"], "tentative")
        form = pages.props(self.client, reverse("travel:stay_edit", args=[self.visit.code]))["form"]
        self.assertEqual(form["fields"]["status"]["value"], "confirmed")
