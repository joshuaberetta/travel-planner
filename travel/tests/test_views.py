from datetime import date

from django.test import TestCase
from django.urls import reverse

from travel.models import Event, Place, Stay, Visibility

from .factories import make_contact, make_place, make_stay, make_user, share

HTMX = {"HTTP_HX_REQUEST": "true"}


class ViewTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.shan = make_user("shantara")
        self.client.force_login(self.josh)
        self.place = make_place()

    def stay_post(self, **over):
        data = {
            "person": self.josh.person.pk,
            "title": "UNDAC refresher",
            "place_id": self.place.pk,
            "start_date": "2027-01-15",
            "end_date": "2027-01-22",
            "date_precision": "exact",
            "category": "work",
            "status": "confirmed",
            "visibility": "private",
            "notes": "",
        }
        data.update(over)
        return data

    def test_login_required(self):
        self.client.logout()
        for name in ["travel:timeline", "travel:map", "travel:stay_list", "travel:data_json"]:
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 302, name)
            self.assertIn("/accounts/login/", resp["Location"])

    def test_signup_closed(self):
        self.client.logout()
        resp = self.client.get(reverse("account_signup"))
        self.assertContains(resp, "Sign-up is by invitation")

    def test_pages_render(self):
        stay = make_stay(self.josh.person, self.place)
        for url in [
            reverse("travel:timeline"),
            reverse("travel:map"),
            reverse("travel:stay_list"),
            reverse("travel:stay_create"),
            reverse("travel:stay_detail", args=[stay.code]),
            reverse("travel:stay_edit", args=[stay.code]),
            reverse("travel:event_create") + f"?stay={stay.pk}",
            reverse("travel:profile"),
            reverse("healthz"),
        ]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_create_stay_with_existing_place(self):
        resp = self.client.post(reverse("travel:stay_create"), self.stay_post())
        stay = Stay.objects.get()
        self.assertRedirects(resp, reverse("travel:stay_detail", args=[stay.code]))
        self.assertEqual(stay.place, self.place)

    def test_create_stay_with_new_geocoded_place(self):
        data = self.stay_post(
            place_id="",
            place_name="Tbilisi",
            place_city="Tbilisi",
            place_country="ge",
            place_lat="41.7151",
            place_lng="44.8271",
            place_source="photon",
            place_source_id="R123",
        )
        self.client.post(reverse("travel:stay_create"), data)
        place = Stay.objects.get().place
        self.assertEqual((place.name, place.country, place.source_id), ("Tbilisi", "GE", "R123"))
        # The same result again reuses the Place.
        self.client.post(reverse("travel:stay_create"), data)
        self.assertEqual(Place.objects.filter(name="Tbilisi").count(), 1)

    def test_htmx_validation_returns_form_partial(self):
        resp = self.client.post(
            reverse("travel:stay_create"),
            self.stay_post(place_id="", end_date="2027-01-01"),
            **HTMX,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, "travel/stay_edit_form.html")
        self.assertTemplateNotUsed(resp, "base.html")
        self.assertContains(resp, "Pick a place")
        self.assertContains(resp, "End date must be on or after")
        self.assertFalse(Stay.objects.exists())

    def test_htmx_success_redirects_via_header(self):
        resp = self.client.post(reverse("travel:stay_create"), self.stay_post(), **HTMX)
        self.assertEqual(resp.status_code, 204)
        self.assertEqual(
            resp["HX-Redirect"], reverse("travel:stay_detail", args=[Stay.objects.get().code])
        )

    def test_cannot_create_for_someone_else(self):
        resp = self.client.post(
            reverse("travel:stay_create"), self.stay_post(person=self.shan.person.pk)
        )
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Stay.objects.exists())

    def test_edit_and_delete_own_stay(self):
        stay = make_stay(self.josh.person, self.place)
        self.client.post(
            reverse("travel:stay_edit", args=[stay.code]), self.stay_post(title="Renamed")
        )
        stay.refresh_from_db()
        self.assertEqual(stay.title, "Renamed")
        resp = self.client.post(
            reverse("travel:stay_delete", args=[stay.code]),
            HTTP_HX_TARGET=f"stay-row-{stay.pk}",
            **HTMX,
        )
        self.assertEqual(resp.content, b"")
        self.assertFalse(Stay.objects.exists())

    def test_cannot_touch_friends_stay(self):
        share(self.shan, self.josh)
        stay = make_stay(self.shan.person, self.place, visibility=Visibility.FRIENDS)
        self.assertEqual(
            self.client.get(reverse("travel:stay_detail", args=[stay.code])).status_code, 200
        )
        self.assertEqual(
            self.client.get(reverse("travel:stay_edit", args=[stay.code])).status_code, 404
        )
        self.assertEqual(
            self.client.post(reverse("travel:stay_delete", args=[stay.code])).status_code, 404
        )
        self.assertTrue(Stay.objects.filter(pk=stay.pk).exists())

    def test_private_stay_of_other_user_is_404(self):
        stay = make_stay(self.shan.person, self.place)
        self.assertEqual(
            self.client.get(reverse("travel:stay_detail", args=[stay.code])).status_code, 404
        )

    def test_event_crud(self):
        stay = make_stay(self.josh.person, self.place)
        resp = self.client.post(
            reverse("travel:event_create") + f"?stay={stay.pk}",
            {
                "person": self.josh.person.pk,
                "stay": stay.pk,
                "title": "Dinner",
                "start_date": "2027-01-16",
                "end_date": "2027-01-16",
                "category": "personal",
                "visibility": "private",
                "link": "",
                "notes": "",
            },
        )
        self.assertRedirects(resp, reverse("travel:stay_detail", args=[stay.code]))
        event = Event.objects.get()
        self.assertIsNone(event.place)
        self.assertEqual(event.effective_place, self.place)
        self.client.post(reverse("travel:event_delete", args=[event.code]))
        self.assertFalse(Event.objects.exists())

    def test_event_stay_must_match_person(self):
        liam = make_contact(self.josh)
        stay = make_stay(self.josh.person, self.place)
        resp = self.client.post(
            reverse("travel:event_create"),
            {
                "person": liam.pk,
                "stay": stay.pk,
                "title": "X",
                "start_date": "2027-01-16",
                "end_date": "2027-01-16",
                "category": "personal",
                "visibility": "private",
            },
        )
        self.assertContains(resp, "same person")
        self.assertFalse(Event.objects.exists())

    def test_list_filters(self):
        make_stay(self.josh.person, self.place, title="Work one", category="work")
        make_stay(
            self.josh.person,
            self.place,
            title="Fun one",
            category="personal",
            start=date(2027, 7, 1),
            end=date(2027, 7, 5),
        )
        resp = self.client.get(reverse("travel:stay_list"), {"category": "work"})
        self.assertContains(resp, "Work one")
        self.assertNotContains(resp, "Fun one")
        resp = self.client.get(reverse("travel:stay_list"), {"start": "2027-06-01"}, **HTMX)
        self.assertTemplateUsed(resp, "travel/_stay_table.html")
        self.assertContains(resp, "Fun one")
        self.assertNotContains(resp, "Work one")

    def test_data_json(self):
        share(self.shan, self.josh)
        make_stay(self.josh.person, self.place, title="Mine")
        make_stay(self.shan.person, self.place, title="Hers shared", visibility=Visibility.FRIENDS)
        make_stay(self.shan.person, self.place, title="Hers private")
        data = self.client.get(reverse("travel:data_json")).json()
        titles = {s["title"] for s in data["stays"]}
        self.assertEqual(titles, {"Mine", "Hers shared"})
        self.assertEqual(data["people"][0]["id"], self.josh.person.pk)  # me first
        mine = next(s for s in data["stays"] if s["title"] == "Mine")
        self.assertEqual(mine["end_exclusive"], "2027-01-23")
        self.assertTrue(mine["editable"])
        self.assertEqual(mine["place"]["lat"], self.place.lat)

    def test_profile_update(self):
        resp = self.client.post(
            reverse("travel:profile"),
            {
                "name": "Josh B",
                "colour": "#123456",
                "overlap_radius_km": 80,
                "overlap_emails": "weekly",
                "reach_out_weeks": 3,
                "home_currency": "EUR",
                "home-place_id": self.place.pk,
            },
        )
        self.assertRedirects(resp, reverse("travel:profile"))
        self.josh.refresh_from_db()
        self.assertEqual(self.josh.profile.overlap_radius_km, 80)
        self.assertEqual(self.josh.person.name, "Josh B")
        self.assertEqual(self.josh.profile.home_base, self.place)

    def test_approximate_dates_are_saved_and_shown(self):
        self.client.post(
            reverse("travel:stay_create"),
            self.stay_post(start_date="2027-06-01", end_date="2027-06-30", date_precision="month"),
        )
        stay = Stay.objects.get()
        self.assertEqual(stay.date_precision, "month")
        self.assertTrue(stay.dates_are_approximate)
        resp = self.client.get(reverse("travel:stay_list"))
        self.assertContains(resp, "Jun 2027 (TBC)")
        self.assertNotContains(resp, "29 nights")
        data = self.client.get(reverse("travel:data_json")).json()["stays"][0]
        self.assertEqual((data["date_precision"], data["dates_label"]), ("month", "Jun 2027 (TBC)"))

    def test_date_range_filter(self):
        from travel.templatetags.travel_tags import date_range

        s = Stay(start_date=date(2027, 1, 29), end_date=date(2027, 2, 20))
        self.assertEqual(date_range(s), "29 Jan – 20 Feb 2027")
        s.end_date = date(2027, 1, 31)
        self.assertEqual(date_range(s), "29–31 Jan 2027")
        s.date_precision = "about"
        self.assertEqual(date_range(s), "~29–31 Jan 2027")
        s.date_precision = "month"
        s.end_date = date(2027, 3, 5)
        self.assertEqual(date_range(s), "Jan–Mar 2027 (TBC)")
        s.end_date = date(2028, 1, 5)
        self.assertEqual(date_range(s), "Jan 2027 – Jan 2028 (TBC)")
