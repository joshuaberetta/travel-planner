"""Trips (D1): private groupings of the owner's stays."""

import json
from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import mcp, services, trips
from travel.models import Change, Trip

from . import pages
from .factories import make_contact, make_place, make_stay, make_user, share


class TripTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.eve = make_user("eve")
        share(self.jody, self.eve)  # eve sees jody's shared stays at Details
        self.london = make_place("London", 51.5, -0.12, "GB")
        self.cardiff = make_place("Cardiff", 51.48, -3.18, "GB")
        d = timezone.localdate() + timedelta(days=30)
        self.forum = make_stay(
            self.jody.person,
            self.london,
            d,
            d + timedelta(days=4),
            title="Forum",
            visibility="friends",
        )
        self.wales = make_stay(
            self.jody.person,
            self.cardiff,
            d + timedelta(days=6),
            d + timedelta(days=9),
        )
        self.trip = Trip.objects.create(owner=self.jody, title="Scotland run", notes="secret")
        self.client.force_login(self.jody)

    def pick(self, *stays):
        return self.client.post(
            reverse("travel:trip_detail", args=[self.trip.code]),
            {"stays": [s.pk for s in stays]},
        )

    def test_pick_stays_logs_changes_and_summarises(self):
        self.pick(self.forum, self.wales)
        self.forum.refresh_from_db()
        self.assertEqual(self.forum.trip, self.trip)
        self.assertEqual(Change.objects.filter(user=self.jody, action="update").count(), 2)
        s = trips.trip_summary(self.jody, self.trip)
        self.assertEqual([leg.stay for leg in s.legs], [self.forum, self.wales])
        self.assertEqual(s.legs[1].gap_before, 2)
        self.assertEqual(s.nights, 7)
        self.assertEqual(s.places, ["London", "Cardiff"])
        self.assertEqual(s.countries, ["GB"])
        page = self.client.get(reverse("travel:trip_detail", args=[self.trip.code]))
        self.assertEqual(page.status_code, 200)
        props = pages.props(self.client, reverse("travel:trip_detail", args=[self.trip.code]))
        self.assertEqual(props["trip"]["places"], ["London", "Cardiff"])
        self.assertEqual([leg["gap_before"] for leg in props["legs"]], [0, 2])

    def test_unpick_removes(self):
        self.pick(self.forum, self.wales)
        self.pick(self.wales)
        self.forum.refresh_from_db()
        self.assertIsNone(self.forum.trip)

    def test_cannot_pick_others_stays_or_stays_in_another_trip(self):
        eves = make_stay(self.eve.person, self.london)
        other = Trip.objects.create(owner=self.jody, title="Other")
        self.wales.trip = other
        self.wales.save()
        self.pick(self.forum, self.wales, eves)
        eves.refresh_from_db()
        self.wales.refresh_from_db()
        self.assertIsNone(eves.trip)
        self.assertEqual(self.wales.trip, other)

    def test_contacts_stays_can_be_picked(self):
        lian = make_stay(make_contact(self.jody), self.london)
        self.pick(lian)
        lian.refresh_from_db()
        self.assertEqual(lian.trip, self.trip)

    def test_others_get_404(self):
        self.client.force_login(self.eve)
        for name in ("trip_detail", "trip_edit", "trip_delete"):
            r = self.client.get(reverse(f"travel:{name}", args=[self.trip.code]))
            self.assertEqual(r.status_code, 404, name)
        r = self.client.post(reverse("travel:trip_delete", args=[self.trip.code]))
        self.assertEqual(r.status_code, 404)
        self.assertNotContains(self.client.get(reverse("travel:trips")), "Scotland run")

    def test_followers_never_see_the_trip(self):
        self.pick(self.forum)
        self.client.force_login(self.eve)
        page = self.client.get(reverse("travel:stay_detail", args=[self.forum.code]))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Scotland run")
        data = self.client.get(reverse("travel:data_json")).content.decode()
        self.assertNotIn("Scotland run", data)
        self.assertNotIn("trip", json.loads(data)["stays"][0])
        self.assertNotIn("trip", services.stay_detail(self.eve, self.forum.pk))
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "get_item", "arguments": {"kind": "stay", "id": self.forum.pk}},
            },
            self.eve,
            {"read"},
            "mcp:Claude",
        )
        self.assertNotIn("Scotland run", json.dumps(reply))

    def test_owner_sees_trip_on_stay(self):
        self.pick(self.forum)
        page = self.client.get(reverse("travel:stay_detail", args=[self.forum.code]))
        self.assertContains(page, "Scotland run")
        detail = services.stay_detail(self.jody, self.forum.pk)
        self.assertEqual(detail["trip"], {"id": self.trip.pk, "title": "Scotland run"})

    def test_create_edit_delete(self):
        r = self.client.post(reverse("travel:trip_create"), {"title": "Japan", "notes": ""})
        trip = Trip.objects.get(title="Japan")
        self.assertEqual(trip.owner, self.jody)
        self.assertRedirects(r, reverse("travel:trip_detail", args=[trip.code]))
        self.client.post(reverse("travel:trip_edit", args=[trip.code]), {"title": "Japan 2027"})
        trip.refresh_from_db()
        self.assertEqual(trip.title, "Japan 2027")
        self.trip.stays.add(self.forum)
        self.client.post(reverse("travel:trip_delete", args=[self.trip.code]))
        self.assertFalse(Trip.objects.filter(pk=self.trip.pk).exists())
        self.forum.refresh_from_db()
        self.assertIsNone(self.forum.trip)

    def test_list_upcoming_and_past(self):
        self.pick(self.forum)
        old = Trip.objects.create(owner=self.jody, title="Old")
        make_stay(self.jody.person, self.london, date(2020, 1, 1), date(2020, 1, 5), trip=old)
        Trip.objects.create(owner=self.jody, title="Empty")
        upcoming, past = trips.list_trips(self.jody)
        self.assertEqual([s.trip.title for s in upcoming], ["Scotland run", "Empty"])
        self.assertEqual([s.trip.title for s in past], ["Old"])
        props = pages.props(self.client, reverse("travel:trips"))
        self.assertEqual([t["title"] for t in props["upcoming"]], ["Scotland run", "Empty"])
        self.assertEqual(props["upcoming"][1]["dates"], "")  # shown as "No stays yet"
        self.assertEqual([t["title"] for t in props["past"]], ["Old"])

    def test_stay_form_offers_only_own_trips(self):
        Trip.objects.create(owner=self.eve, title="Eve's trip")
        form = services.stay_form(self.jody)
        self.assertEqual(list(form.fields["trip"].queryset), [self.trip])

    def test_undo_after_trip_deleted(self):
        self.pick(self.forum)
        change = Change.objects.filter(user=self.jody).latest("pk")
        self.trip.delete()
        services.save_stay(self.jody, {"title": "Forum 2"}, self.forum)
        later = Change.objects.filter(user=self.jody).latest("pk")
        services.undo(self.jody, later)
        self.forum.refresh_from_db()
        self.assertEqual(self.forum.title, "Forum")
        self.assertIsNone(self.forum.trip)
        self.assertIsNotNone(change)

    def test_mcp_update_keeps_trip(self):
        self.pick(self.forum)
        self.forum.refresh_from_db()
        services.save_stay(self.jody, {"title": "Forum (moved)"}, self.forum, "mcp:Claude")
        self.forum.refresh_from_db()
        self.assertEqual(self.forum.trip, self.trip)
