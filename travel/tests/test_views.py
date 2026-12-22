from datetime import date

from django.test import TestCase
from django.urls import reverse

from travel.models import Event, Place, Stay, Visibility

from .factories import make_contact, make_place, make_stay, make_user, share
from .pages import page, post_page, props, text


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

    def test_invalid_form_comes_back_as_page_data(self):
        resp = post_page(
            self.client,
            reverse("travel:stay_create"),
            self.stay_post(place_id="", end_date="2027-01-01"),
        )
        self.assertEqual(resp.status_code, 422)
        data = resp.json()
        self.assertEqual(data["component"], "plans/ItemForm")
        form = data["props"]["form"]
        self.assertIn("Pick a place", " ".join(form["errors"]))
        self.assertIn("End date must be on or after", text(form))
        # What was typed comes back, so nothing has to be entered twice.
        self.assertEqual(form["fields"]["end_date"]["value"], "2027-01-01")
        self.assertFalse(Stay.objects.exists())

    def test_saved_form_redirects_the_router(self):
        resp = post_page(self.client, reverse("travel:stay_create"), self.stay_post())
        self.assertRedirects(
            resp,
            reverse("travel:stay_detail", args=[Stay.objects.get().code]),
            fetch_redirect_response=False,
        )

    def test_page_data_only_for_the_router(self):
        url = reverse("travel:stay_list")
        html = self.client.get(url)
        self.assertEqual(html["Content-Type"].split(";")[0], "text/html")
        self.assertIn("X-Page", html["Vary"])
        data = page(self.client, url)
        self.assertEqual(data["component"], "plans/List")
        self.assertEqual(data["shared"]["user"]["name"], self.josh.person.name)
        # Signed out, the router is sent to the sign-in page like anyone else.
        self.client.logout()
        self.assertEqual(self.client.get(url, HTTP_X_PAGE="1").status_code, 302)

    def test_cannot_create_for_someone_else(self):
        resp = self.client.post(
            reverse("travel:stay_create"), self.stay_post(person=self.shan.person.pk)
        )
        self.assertEqual(resp.status_code, 422)
        self.assertFalse(Stay.objects.exists())

    def test_edit_and_delete_own_stay(self):
        stay = make_stay(self.josh.person, self.place)
        self.client.post(
            reverse("travel:stay_edit", args=[stay.code]), self.stay_post(title="Renamed")
        )
        stay.refresh_from_db()
        self.assertEqual(stay.title, "Renamed")
        url = reverse("travel:stay_delete", args=[stay.code])
        self.assertEqual(page(self.client, url)["component"], "Confirm")
        # Deleted from the list, the list comes back; never somewhere off the site.
        resp = self.client.post(url, {"next": "/stays/?category=work"})
        self.assertRedirects(resp, "/stays/?category=work", fetch_redirect_response=False)
        self.assertFalse(Stay.objects.exists())
        stay = make_stay(self.josh.person, self.place)
        resp = self.client.post(
            reverse("travel:stay_delete", args=[stay.code]), {"next": "https://evil.example/"}
        )
        self.assertRedirects(resp, reverse("travel:stay_list"), fetch_redirect_response=False)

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
        self.assertContains(resp, "same person", status_code=422)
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
        # The list is filtered in the browser (frontend/src/app/components/filters.tsx,
        # tested there): the page is sent every stay, with what the filters match on.
        rows = props(self.client, reverse("travel:stay_list") + "?category=work")["stays"]
        self.assertEqual(
            [(r["title"], r["category"], r["start"]) for r in rows],
            [("Work one", "work", "2027-01-15"), ("Fun one", "personal", "2027-07-01")],
        )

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
