"""Layered sharing (E): Full level, groups with levels on single stays,
events and trips, the cap on unconfirmed stays, and every channel obeying it."""

from datetime import UTC, datetime, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import access, calendar, overlaps, services
from travel.access import Level
from travel.models import Audience, Booking, Event, ShareOverride, Status, Trip, Visibility

from .factories import follow, make_place, make_stay, make_user
from .pages import props


class SharingTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.anna = make_user("anna")  # family
        self.liam = make_user("liam")  # friend
        self.fanna = follow(self.anna, self.josh, "location")
        self.fliam = follow(self.liam, self.josh, "location")
        self.family = Audience.objects.create(owner=self.josh, name="Family")
        self.family.members.add(self.fanna)
        self.d = timezone.localdate() + timedelta(days=30)
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        self.stay = make_stay(
            self.josh.person,
            self.lisbon,
            self.d,
            self.d + timedelta(days=4),
            title="Wedding",
            notes="Room 12, key under the mat",
            visibility=Visibility.FRIENDS,
        )

    def level(self, viewer, obj=None):
        return access.level_for(viewer, obj or self.stay)

    def override(self, level, group=None, **target):
        return ShareOverride.objects.create(
            audience=group or self.family, level=level, **(target or {"stay": self.stay})
        )

    # --- The rules -----------------------------------------------------------

    def test_group_level_raises_and_lowers_for_members_only(self):
        self.override("details")
        self.assertEqual(self.level(self.anna), Level.DETAILS)
        self.assertEqual(self.level(self.liam), Level.LOCATION)
        ShareOverride.objects.update(level="hidden")
        self.assertEqual(self.level(self.anna), Level.NONE)
        self.assertNotIn(self.stay, access.visible_stays(self.anna))
        self.assertIn(self.stay, access.visible_stays(self.liam))

    def test_group_level_shares_a_private_stay(self):
        self.stay.visibility = Visibility.PRIVATE
        self.stay.save()
        self.assertEqual(self.level(self.anna), Level.NONE)
        self.override("full")
        self.assertEqual(self.level(self.anna), Level.FULL)
        self.assertIn(self.stay, access.visible_stays(self.anna))
        self.assertNotIn(self.stay, access.visible_stays(self.liam))

    def test_highest_group_wins(self):
        friends = Audience.objects.create(owner=self.josh, name="Friends")
        friends.members.add(self.fanna)
        self.override("busy")
        self.override("details", group=friends)
        self.assertEqual(self.level(self.anna), Level.DETAILS)

    def test_trip_level_applies_and_stay_level_wins(self):
        trip = Trip.objects.create(owner=self.josh, title="Portugal")
        self.stay.trip = trip
        self.stay.save()
        self.override("busy", trip=trip)
        self.assertEqual(self.level(self.anna), Level.BUSY)
        self.override("details")
        self.assertEqual(self.level(self.anna), Level.DETAILS)

    def test_unconfirmed_stays_capped_but_not_group_levels(self):
        self.josh.profile.rough_level = "busy"
        self.josh.profile.save()
        self.stay.status = Status.TENTATIVE
        self.stay.save()
        self.assertEqual(self.level(self.liam), Level.BUSY)
        self.override("details")
        self.assertEqual(self.level(self.anna), Level.DETAILS)
        self.stay.status = Status.CONFIRMED
        self.stay.save()
        self.assertEqual(self.level(self.liam), Level.LOCATION)

    def test_events_never_above_their_stay(self):
        event = Event.objects.create(
            person=self.josh.person,
            stay=self.stay,
            title="Ceremony",
            start_date=self.d,
            end_date=self.d,
        )
        self.fliam.level = "details"
        self.fliam.save()
        self.assertEqual(self.level(self.liam, event), Level.DETAILS)
        self.override("full", event=event)
        self.assertEqual(self.level(self.anna, event), Level.NONE)  # stay is Location
        self.override("hidden")
        self.assertNotIn(event, access.visible_events(self.anna))
        self.assertIn(event, access.visible_events(self.liam))
        ShareOverride.objects.filter(event=event).update(level="hidden")
        self.fanna.level = "details"
        self.fanna.save()
        ShareOverride.objects.filter(stay=self.stay).delete()
        self.assertEqual(self.level(self.anna), Level.DETAILS)
        self.assertNotIn(event, access.visible_events(self.anna))

    def test_unfollowing_ends_group_access(self):
        self.stay.visibility = Visibility.PRIVATE
        self.stay.save()
        self.override("full")
        self.fanna.delete()
        self.assertEqual(self.level(self.anna), Level.NONE)
        self.assertFalse(access.visible_stays(self.anna).filter(pk=self.stay.pk).exists())

    def test_group_of_someone_else_grants_nothing(self):
        # A group can only hold its owner's followers; a bad row must not leak.
        eve = make_user("eve")
        mine = follow(self.anna, eve, "busy")
        self.family.members.add(mine)
        self.family.members.remove(self.fanna)
        self.stay.visibility = Visibility.PRIVATE
        self.stay.save()
        self.override("full")
        self.assertEqual(self.level(self.anna), Level.NONE)

    # --- Full level ----------------------------------------------------------

    def booking(self):
        return Booking.objects.create(
            owner=self.josh,
            stay=self.stay,
            kind="lodging",
            title="Casa Azul",
            reference="CA-991",
            starts_at=datetime.combine(self.d, datetime.min.time(), tzinfo=UTC),
            start_tz="Europe/Lisbon",
            cost="73915.00",
            currency="EUR",
        )

    def test_full_shows_notes_and_bookings_but_not_cost(self):
        self.booking()
        self.fanna.level = "full"
        self.fanna.save()
        self.client.force_login(self.anna)
        page = self.client.get(reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertContains(page, "key under the mat")
        self.assertContains(page, "CA-991")
        self.assertNotContains(page, "73915")
        data = props(self.client, reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertFalse(data["editable"])
        self.assertIsNone(data["urls"])
        [booking] = data["bookings"]
        self.assertEqual((booking["cost"], booking["edit_url"]), (None, None))
        data = services.stay_detail(self.anna, self.stay.pk)
        self.assertEqual(data["notes"], "Room 12, key under the mat")
        self.assertEqual(data["bookings"][0]["reference"], "CA-991")
        self.assertNotIn("cost", data["bookings"][0])
        self.assertNotIn("visibility", data)

    def test_details_shows_no_notes_or_bookings(self):
        self.booking()
        self.fliam.level = "details"
        self.fliam.save()
        self.client.force_login(self.liam)
        page = self.client.get(reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertContains(page, "Wedding")
        self.assertNotContains(page, "key under the mat")
        self.assertNotContains(page, "CA-991")
        self.assertNotIn("notes", services.stay_detail(self.liam, self.stay.pk))

    # --- Every channel -------------------------------------------------------

    def test_hidden_stay_left_out_of_feed_calendar_and_search(self):
        self.override("hidden")
        self.client.force_login(self.anna)
        data = self.client.get(reverse("travel:data_json")).json()
        self.assertNotIn(self.stay.pk, [s["id"] for s in data["stays"]])
        self.assertNotIn("Lisbon", calendar.feed(self.anna, True, "test", "Travel"))
        self.assertIn("Lisbon", calendar.feed(self.liam, True, "test", "Travel"))
        self.assertEqual(services.search(self.anna, "Lisbon"), [])
        self.assertEqual(len(services.search(self.liam, "Lisbon")), 1)

    def test_category_filter_respects_group_level(self):
        self.fanna.level = "details"
        self.fanna.save()
        self.override("location")
        self.client.force_login(self.anna)
        url = reverse("travel:data_json") + f"?category={self.stay.category}"
        data = self.client.get(url).json()
        self.assertNotIn(self.stay.pk, [s["id"] for s in data["stays"]])

    def test_group_level_raises_busy_follower_into_overlaps(self):
        self.fanna.level = "busy"
        self.fanna.save()
        make_stay(self.anna.person, self.lisbon, self.d, self.d + timedelta(days=2))
        self.assertEqual(overlaps.find_overlaps(self.anna), [])
        self.override("location")
        found = overlaps.find_overlaps(self.anna)
        self.assertEqual([f.their_stay for f in found], [self.stay])

    # --- Pages and forms -----------------------------------------------------

    def stay_post(self, **extra):
        return {
            "person": self.josh.person.pk,
            "title": "Wedding",
            "place_name": "Lisbon",
            "place_lat": "38.72",
            "place_lng": "-9.14",
            "place_country": "PT",
            "place_city": "Lisbon",
            "start_date": self.stay.start_date.isoformat(),
            "end_date": self.stay.end_date.isoformat(),
            "date_precision": "exact",
            "category": self.stay.category,
            "status": "confirmed",
            "visibility": "friends",
            **extra,
        }

    def test_stay_form_sets_and_clears_group_levels(self):
        self.client.force_login(self.josh)
        url = reverse("travel:stay_edit", args=[self.stay.code])
        [group] = props(self.client, url)["groups"]
        self.assertEqual(group["name"], f"group_{self.family.pk}")
        resp = self.client.post(url, self.stay_post(**{f"group_{self.family.pk}": "busy"}))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.level(self.anna), Level.BUSY)
        # Saving through the connector leaves group levels alone.
        services.save_stay(self.josh, {"title": "Wedding!"}, self.stay, channel="mcp")
        self.assertEqual(self.level(self.anna), Level.BUSY)
        self.client.post(url, self.stay_post(**{f"group_{self.family.pk}": ""}))
        self.assertFalse(ShareOverride.objects.exists())

    def test_trip_form_sets_group_level(self):
        trip = Trip.objects.create(owner=self.josh, title="Portugal")
        self.stay.trip = trip
        self.stay.save()
        self.client.force_login(self.josh)
        self.client.post(
            reverse("travel:trip_edit", args=[trip.code]),
            {"title": "Portugal", "notes": "", f"group_{self.family.pk}": "hidden"},
        )
        self.assertEqual(self.level(self.anna), Level.NONE)

    def test_cannot_set_levels_with_someone_elses_group(self):
        theirs = Audience.objects.create(owner=self.liam, name="Mine")
        self.client.force_login(self.josh)
        self.client.post(
            reverse("travel:stay_edit", args=[self.stay.code]),
            self.stay_post(**{f"group_{theirs.pk}": "full"}),
        )
        self.assertFalse(ShareOverride.objects.exists())

    def test_sharing_page_groups_and_preview(self):
        self.client.force_login(self.josh)
        url = reverse("travel:sharing")
        self.client.post(url, {"action": "create", "name": "Close friends"})
        group = Audience.objects.get(name="Close friends")
        eve = make_user("eve")
        not_mine = follow(self.anna, eve)
        self.client.post(
            url,
            {"action": "members", "group": group.pk, "members": [self.fliam.pk, not_mine.pk]},
        )
        self.assertEqual(list(group.members.all()), [self.fliam])
        self.override("details")
        [row] = props(self.client, url + f"?as={self.fanna.pk}")["preview"]["rows"]
        self.assertEqual(row["level"], "details")
        page = self.client.get(url + f"?as={self.fliam.pk}")
        self.assertContains(page, "Lisbon, PT")
        self.client.post(url, {"action": "rough", "rough_level": "busy"})
        self.josh.profile.refresh_from_db()
        self.assertEqual(self.josh.profile.rough_level, "busy")
        # Someone else can't touch Josh's groups.
        self.client.force_login(self.liam)
        self.client.post(url, {"action": "delete", "group": group.pk})
        self.assertTrue(Audience.objects.filter(pk=group.pk).exists())
        page = self.client.get(url + f"?as={self.fanna.pk}")
        self.assertNotContains(page, "Wedding")
        self.assertIsNone(props(self.client, url + f"?as={self.fanna.pk}")["preview"])

    def test_full_level_offered_to_followers(self):
        self.client.force_login(self.josh)
        self.client.post(
            reverse("travel:follow_set_level", args=[self.fanna.pk]), {"level": "full"}
        )
        self.fanna.refresh_from_db()
        self.assertEqual(self.fanna.level, "full")
