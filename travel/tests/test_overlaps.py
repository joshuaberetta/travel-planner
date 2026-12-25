from datetime import date
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from travel import overlaps
from travel.geo import haversine_km
from travel.models import Overlap, Visibility

from .factories import follow, make_contact, make_place, make_stay, make_user

TODAY = date(2027, 1, 1)
F = Visibility.FRIENDS


def d(day, month=3):
    return date(2027, month, day)


class GeoTests(TestCase):
    def test_haversine(self):
        self.assertAlmostEqual(haversine_km(50.85, 4.35, 51.51, -0.13), 320, delta=5)  # BXL-LON
        self.assertEqual(haversine_km(1, 2, 1, 2), 0)


class OverlapTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.anna = make_user("anna")
        self.bxl = make_place("Brussels", 50.85, 4.35, "BE")
        self.leuven = make_place("Leuven", 50.88, 4.70, "BE")  # ~25 km
        self.antwerp = make_place("Antwerp", 51.22, 4.40, "BE")  # ~41 km
        self.lux = make_place("Liège", 50.63, 5.57, "BE")  # ~90 km
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        follow(self.josh, self.anna, "location")

    def mine(self, start, end, place=None, **kw):
        return make_stay(self.josh.person, place or self.bxl, start=start, end=end, **kw)

    def theirs(self, start, end, place=None, **kw):
        kw.setdefault("visibility", F)
        return make_stay(self.anna.person, place or self.bxl, start=start, end=end, **kw)

    def find(self):
        return overlaps.find_overlaps(self.josh, today=TODAY)

    def test_same_place_same_time(self):
        self.mine(d(1), d(10))
        self.theirs(d(8), d(15), self.leuven)
        [f] = self.find()
        self.assertEqual(f.kind, Overlap.Kind.OVERLAP)
        self.assertEqual((f.start_date, f.end_date, f.days), (d(8), d(10), 3))
        self.assertEqual(f.distance_km, 25)
        self.assertFalse(f.possible)

    def test_touching_on_one_day_counts(self):
        self.mine(d(1), d(10))
        self.theirs(d(10), d(12))
        [f] = self.find()
        self.assertEqual((f.kind, f.days), (Overlap.Kind.OVERLAP, 1))

    def test_near_miss_dates(self):
        self.mine(d(1), d(10))
        self.theirs(d(13), d(20))
        [f] = self.find()
        self.assertEqual(f.kind, Overlap.Kind.NEAR_DATES)
        self.assertEqual((f.start_date, f.end_date, f.days), (d(10), d(13), 3))

    def test_too_far_apart_in_time(self):
        self.mine(d(1), d(10))
        self.theirs(d(14), d(20))
        self.assertEqual(self.find(), [])

    def test_nearby(self):
        self.mine(d(1), d(10))
        self.theirs(d(5), d(6), self.lux)
        [f] = self.find()
        self.assertEqual(f.kind, Overlap.Kind.NEARBY)

    def test_nearby_but_not_same_time_is_nothing(self):
        self.mine(d(1), d(10))
        self.theirs(d(12), d(13), self.lux)
        self.assertEqual(self.find(), [])

    def test_far_away(self):
        self.mine(d(1), d(10))
        self.theirs(d(1), d(10), self.lisbon)
        self.assertEqual(self.find(), [])

    def test_radius_is_per_user(self):
        self.mine(d(1), d(10))
        self.theirs(d(1), d(10), self.antwerp)
        self.assertEqual(self.find()[0].kind, Overlap.Kind.OVERLAP)
        self.josh.profile.overlap_radius_km = 30
        self.josh.profile.save()
        self.assertEqual(self.find()[0].kind, Overlap.Kind.NEARBY)

    def test_possible_when_rough(self):
        self.mine(d(1), d(10), status="tentative")
        self.theirs(d(1), d(10))
        self.assertTrue(self.find()[0].possible)
        Overlap.objects.all().delete()
        self.josh.person.stays.update(status="confirmed")
        self.anna.person.stays.update(date_precision="month")
        self.assertTrue(self.find()[0].possible)

    def test_together_flag(self):
        stay = self.mine(d(1), d(10))
        stay.companions.add(self.anna.person)
        self.theirs(d(1), d(10))
        self.assertTrue(self.find()[0].together)

    def test_respects_visibility_and_levels(self):
        self.mine(d(1), d(10))
        self.theirs(d(1), d(10), visibility=Visibility.PRIVATE)
        self.assertEqual(self.find(), [])
        self.theirs(d(1), d(10))
        self.assertEqual(len(self.find()), 1)
        f = self.josh.following.get()
        f.level = "busy"
        f.save()
        self.assertEqual(self.find(), [])
        f.status = "requested"
        f.level = "details"
        f.save()
        self.assertEqual(self.find(), [])

    def test_one_way(self):
        # Anna can't see Josh's plans, so she gets nothing.
        self.mine(d(1), d(10), visibility=F)
        self.theirs(d(1), d(10))
        self.assertEqual(overlaps.find_overlaps(self.anna, today=TODAY), [])
        self.assertEqual(len(self.find()), 1)

    def test_strangers_and_others_contacts_ignored(self):
        self.mine(d(1), d(10))
        eve = make_user("eve")
        make_stay(eve.person, self.bxl, start=d(1), end=d(10), visibility=F)
        make_stay(make_contact(eve), self.bxl, start=d(1), end=d(10))
        self.assertEqual(self.find(), [])

    def test_own_contacts_count(self):
        self.mine(d(1), d(10))
        liam = make_contact(self.josh)
        make_stay(liam, self.bxl, start=d(5), end=d(12))
        [found] = self.find()
        self.assertEqual((found.their_stay.person, found.kind), (liam, "overlap"))

    def test_past_stays_ignored(self):
        self.mine(date(2026, 12, 1), date(2026, 12, 10))
        self.theirs(date(2026, 12, 1), date(2026, 12, 10))
        self.assertEqual(self.find(), [])

    def test_sync_new_once_then_changed_then_gone(self):
        self.mine(d(1), d(10))
        theirs = self.theirs(d(8), d(15))
        new, changed = overlaps.sync(self.josh, today=TODAY)
        self.assertEqual((len(new), len(changed)), (1, 0))
        row = Overlap.objects.get()
        row.notified_at = row.changed
        row.save()
        # Nothing new the second time.
        self.assertEqual(overlaps.sync(self.josh, today=TODAY), ([], []))
        # A different window is a material change: announce again.
        theirs.start_date = d(5)
        theirs.save()
        new, changed = overlaps.sync(self.josh, today=TODAY)
        self.assertEqual((new, [r.pk for r in changed]), ([], [row.pk]))
        row.refresh_from_db()
        self.assertIsNone(row.notified_at)
        self.assertEqual(row.start_date, d(5))
        # Moved away: the row goes.
        theirs.place = self.lisbon
        theirs.save()
        overlaps.sync(self.josh, today=TODAY)
        self.assertFalse(Overlap.objects.exists())

    def test_sync_drops_rows_after_unfollow(self):
        self.mine(d(1), d(10))
        self.theirs(d(1), d(10))
        overlaps.sync(self.josh, today=TODAY)
        self.josh.following.all().delete()
        overlaps.sync(self.josh, today=TODAY)
        self.assertFalse(Overlap.objects.exists())


class SeedOverlapTests(TestCase):
    def test_josh_and_shantara(self):
        call_command("seed", password="x" * 12, stdout=StringIO())
        from django.contrib.auth import get_user_model

        josh = get_user_model().objects.get(username="josh")
        found = overlaps.find_overlaps(josh, today=date(2027, 1, 1))
        same = {
            f.their_stay.place.city or f.their_stay.place.name for f in found if f.kind == "overlap"
        }
        for city in ["Galle", "Cape Town", "Tbilisi", "Oaxaca de Juárez"]:
            self.assertIn(city, same)
        self.assertTrue(all(f.together for f in found if f.kind == "overlap"))
        call_command("check_overlaps", stdout=StringIO())
        self.assertTrue(Overlap.objects.filter(viewer=josh).exists())
        self.assertTrue(Overlap.objects.filter(viewer__username="shantara").exists())


class NearbyReachTests(TestCase):
    def test_nearby_stops_at_150_km(self):
        self.assertEqual(overlaps.NEARBY_KM, 150)
        me, friend = make_user("ana"), make_user("ben")
        follow(me, friend)
        ghent = make_place("Ghent", 51.05, 3.72, "BE")
        mine = make_stay(me.person, ghent, start=d(1), end=d(10))
        rotterdam = make_place("Rotterdam", 51.92, 4.48, "NL")  # ~110 km
        london = make_place("London", 51.51, -0.13, "GB")  # ~270 km
        close = make_stay(friend.person, rotterdam, start=d(2), end=d(4), visibility="friends")
        make_stay(friend.person, london, start=d(5), end=d(7), visibility="friends")
        found = [f for f in overlaps.find_overlaps(me, today=TODAY) if f.my_stay == mine]
        self.assertEqual([(f.their_stay, f.kind) for f in found], [(close, Overlap.Kind.NEARBY)])


class PrivateRecordTests(TestCase):
    """A noted stay and the person's own stay for the same days are one overlap."""

    def test_their_own_stay_wins_over_the_note_of_it(self):
        me, friend = make_user("ana"), make_user("ben")
        follow(me, friend)
        record = make_contact(me, "Ben (notes)")
        record.linked_user = friend
        record.save()
        ghent = make_place("Ghent", 51.05, 3.72, "BE")
        make_stay(me.person, ghent, start=d(1), end=d(10))
        noted = make_stay(record, ghent, start=d(2), end=d(5))
        later = make_stay(record, ghent, start=d(8), end=d(9))  # only in the notes
        own = make_stay(friend.person, ghent, start=d(3), end=d(5), visibility="friends")
        theirs = [f.their_stay for f in overlaps.find_overlaps(me, today=TODAY)]
        self.assertEqual(theirs, [own, later])
        self.assertNotIn(noted, theirs)
        # Without the link they are two people, and both show.
        record.linked_user = None
        record.save()
        self.assertEqual(len(overlaps.find_overlaps(me, today=TODAY)), 3)


class OverlapsPageWordingTests(TestCase):
    def test_the_page_says_close_by_and_knows_a_contact(self):
        from . import pages

        me = make_user("ana")
        me.profile.overlap_radius_km = 60
        me.profile.save()
        contact = make_contact(me, "Rui Castro")
        make_stay(me.person, make_place("Porto", 41.15, -8.61, "PT"), start=d(1), end=d(6))
        make_stay(contact, make_place("Braga", 41.55, -8.42, "PT"), start=d(2), end=d(4))
        self.client.force_login(me)
        [friend] = pages.props(self.client, reverse("travel:overlaps"))["friends"]
        self.assertTrue(friend["contact"])
        self.assertEqual(friend["overlaps"][0]["kind_label"], "Close by, same time")


class QuietSyncTests(TestCase):
    def test_looking_again_writes_nothing(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        me, friend = make_user("ana"), make_user("ben")
        follow(me, friend)
        ghent = make_place("Ghent", 51.05, 3.72, "BE")
        make_stay(me.person, ghent, start=d(1), end=d(10))
        theirs = make_stay(friend.person, ghent, start=d(3), end=d(5), visibility=F)
        new, _changed = overlaps.sync(me, today=TODAY)
        self.assertEqual(len(new), 1)
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(overlaps.sync(me, today=TODAY), ([], []))
        self.assertFalse([q["sql"] for q in queries if q["sql"].startswith("UPDATE")])
        # A real change is still stored and announced again.
        theirs.end_date = d(7)
        theirs.save()
        _new, changed = overlaps.sync(me, today=TODAY)
        self.assertEqual(len(changed), 1)
        self.assertEqual(Overlap.objects.get().end_date, d(7))
