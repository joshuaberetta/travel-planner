"""What the pages offer someone who has just begun: their first stay, and a trip from it."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import mcp
from travel.models import Stay, Trip

from . import pages
from .factories import make_contact, make_place, make_stay, make_user, share


class FirstTripTests(TestCase):
    def setUp(self):
        self.kit = make_user("kit")
        self.sam = make_user("sam")
        self.porto = make_place("Porto", 41.15, -8.61, "PT")
        self.day = timezone.localdate() + timedelta(days=20)
        self.stay = make_stay(self.kit.person, self.porto, self.day, self.day + timedelta(days=4))
        self.client.force_login(self.kit)

    def props(self, name, *args, query=""):
        return pages.props(self.client, reverse(f"travel:{name}", args=args) + query)

    def test_the_trips_page_lists_own_stays_without_a_trip(self):
        old = self.day - timedelta(days=400)
        make_stay(self.kit.person, self.porto, old, old)
        make_stay(self.sam.person, self.porto, self.day, self.day)
        make_stay(make_contact(self.kit, "Bo"), self.porto, self.day, self.day)
        loose = self.props("trips")["loose"]
        self.assertEqual([s["id"] for s in loose], [self.stay.pk])
        told = mcp.TOOLS["list_trips"].run(self.kit, {}, "mcp:Claude")
        self.assertEqual([s["id"] for s in told["stays_without_trip"]], [self.stay.pk])
        self.stay.trip = Trip.objects.create(owner=self.kit, title="North")
        self.stay.save()
        self.assertEqual(self.props("trips")["loose"], [])

    def test_a_trip_made_from_a_stay(self):
        props = self.props("trip_create", query=f"?stay={self.stay.pk}")
        self.assertEqual([(s["id"], s["picked"]) for s in props["stays"]], [(self.stay.pk, True)])
        self.assertEqual(props["form"]["fields"]["title"]["value"], self.stay.label)
        r = self.client.post(
            reverse("travel:trip_create"), {"title": "North", "stays": [self.stay.pk]}, follow=True
        )
        self.stay.refresh_from_db()
        self.assertEqual(self.stay.trip, Trip.objects.get(title="North"))
        self.assertIn("Made “North”.", [str(m) for m in r.context["messages"]])

    def test_nobody_elses_stay_can_be_picked(self):
        theirs = make_stay(self.sam.person, self.porto, self.day, self.day)
        props = self.props("trip_create", query=f"?stay={theirs.pk}")
        self.assertEqual([s["picked"] for s in props["stays"]], [False])
        self.assertEqual(props["form"]["fields"]["title"]["value"], "")
        self.client.post(
            reverse("travel:trip_create"), {"title": "North", "stays": [theirs.pk, "x"]}
        )
        theirs.refresh_from_db()
        self.assertIsNone(theirs.trip)

    def test_a_title_forgotten_keeps_the_ticks(self):
        r = self.client.post(reverse("travel:trip_create"), {"title": "", "stays": [self.stay.pk]})
        self.assertEqual(r.status_code, 422)
        self.assertFalse(Trip.objects.exists())

    def test_picking_stays_says_what_changed_in_words(self):
        trip = Trip.objects.create(owner=self.kit, title="North")
        page = reverse("travel:trip_detail", args=[trip.code])
        said = self.client.post(page, {"stays": [self.stay.pk]}, follow=True).context["messages"]
        self.assertEqual([str(m) for m in said], ["Added 1 stay."])
        said = self.client.post(page, {}, follow=True).context["messages"]
        self.assertEqual([str(m) for m in said], ["Took out 1 stay."])


class WhoSeesTheFirstStayTests(TestCase):
    def setUp(self):
        self.kit, self.sam = make_user("kit"), make_user("sam")
        day = timezone.localdate() + timedelta(days=20)
        place = make_place("Porto", 41.15, -8.61, "PT")
        self.stay = make_stay(self.kit.person, place, day, day, visibility="friends")
        self.client.force_login(self.kit)

    def unseen(self):
        url = reverse("travel:stay_detail", args=[self.stay.code])
        return pages.props(self.client, url).get("unseen")

    def test_without_followers_the_link_is_offered(self):
        self.assertEqual(self.unseen()["link"], "")
        self.client.post(reverse("travel:follow_link_set"), {"do": "on"})
        self.kit.profile.refresh_from_db()
        self.assertIn(self.kit.profile.follow_token, self.unseen()["link"])
        form = pages.props(self.client, reverse("travel:stay_create"))
        self.assertTrue(form["no_followers"])

    def test_with_a_follower_it_is_not(self):
        share(self.kit, self.sam)
        self.assertIsNone(self.unseen())
        form = pages.props(self.client, reverse("travel:stay_create"))
        self.assertFalse(form["no_followers"])

    def test_only_its_owner_is_told(self):
        Stay.objects.filter(pk=self.stay.pk).update(person=self.sam.person)
        share(self.sam, self.kit)
        self.assertIsNone(self.unseen())
