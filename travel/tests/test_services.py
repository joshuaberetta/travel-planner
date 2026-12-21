from datetime import date

from django.test import TestCase

from travel import services
from travel.models import Event, Stay, Visibility

from .factories import follow, make_contact, make_place, make_stay, make_user

F = Visibility.FRIENDS


class WriteTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.eve = make_user("eve")
        self.bxl = make_place()

    def data(self, **over):
        return {
            "person": self.josh.person.pk,
            "title": "Forum",
            "place_id": self.bxl.pk,
            "start_date": "2027-06-01",
            "end_date": "2027-06-02",
            "category": "work",
            "status": "confirmed",
            "visibility": "private",
            **over,
        }

    def test_create_and_partial_update(self):
        stay = services.save_stay(self.josh, self.data(notes="bring badge"))
        self.assertEqual(
            (stay.title, stay.place, stay.date_precision), ("Forum", self.bxl, "exact")
        )
        stay.companions.add(make_contact(self.josh).pk)
        updated = services.save_stay(self.josh, {"end_date": "2027-06-03"}, instance=stay)
        self.assertEqual(updated.end_date, date(2027, 6, 3))
        self.assertEqual(
            (updated.title, updated.notes, updated.place), ("Forum", "bring badge", self.bxl)
        )
        self.assertEqual(updated.companions.count(), 1)

    def test_validation_errors_name_the_field(self):
        with self.assertRaises(services.ServiceError) as ctx:
            services.save_stay(self.josh, self.data(end_date="2027-05-01"))
        self.assertIn("end_date", ctx.exception.errors)
        with self.assertRaises(services.ServiceError) as ctx:
            services.save_stay(self.josh, self.data(place_id=None))
        self.assertIn("__all__", ctx.exception.errors)

    def test_cannot_write_for_others(self):
        with self.assertRaises(services.ServiceError):
            services.save_stay(self.eve, self.data())  # josh's person isn't eve's
        stay = make_stay(self.josh.person, self.bxl)
        with self.assertRaises(services.NotFound):
            services.save_stay(self.eve, {"title": "x"}, instance=stay)
        with self.assertRaises(services.NotFound):
            services.delete(self.eve, stay)
        with self.assertRaises(services.NotFound):
            services.get_editable(self.eve, Stay, stay.pk)

    def test_events_and_delete(self):
        stay = make_stay(self.josh.person, self.bxl)
        event = services.save_event(
            self.josh,
            {
                "person": self.josh.person.pk,
                "stay": stay.pk,
                "title": "Dinner",
                "start_date": "2027-01-16",
                "end_date": "2027-01-16",
                "category": "personal",
                "visibility": "private",
            },
        )
        self.assertEqual(event.stay, stay)
        services.delete(self.josh, stay)
        self.assertFalse(Event.objects.exists())


class QueryTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.anna = make_user("anna")
        self.tbs = make_place("Tbilisi", 41.7, 44.8, "GE")
        self.tbs.name = "Hotel Secret"
        self.tbs.save()
        self.stay = make_stay(
            self.anna.person,
            self.tbs,
            title="Secret retreat",
            notes="door code",
            start=date(2027, 5, 1),
            end=date(2027, 5, 10),
            visibility=F,
        )
        self.follow = follow(self.josh, self.anna, "location")

    def test_overview_trims(self):
        data = services.overview(self.josh, date(2027, 5, 1), date(2027, 5, 31))
        [row] = data["stays"]
        self.assertEqual(row["title"], "Tbilisi, GE")
        self.assertEqual(services.overview(self.josh, date(2027, 6, 1))["stays"], [])

    def test_search_never_matches_hidden_fields(self):
        self.assertEqual(len(services.search(self.josh, "tbilisi")), 1)
        self.assertEqual(len(services.search(self.josh, "anna")), 1)
        self.assertEqual(services.search(self.josh, "secret"), [])
        self.assertEqual(services.search(self.josh, "door"), [])
        self.follow.level = "details"
        self.follow.save()
        self.assertEqual(services.search(self.josh, "secret")[0]["title"], "Secret retreat")
        self.assertEqual(services.search(self.josh, "door"), [])  # notes: owner only
        self.assertEqual(len(services.search(self.anna, "door")), 1)

    def test_search_busy_level_finds_nothing(self):
        self.follow.level = "busy"
        self.follow.save()
        self.assertEqual(services.search(self.josh, "tbilisi"), [])

    def test_where_is(self):
        found = services.where_is(self.josh, self.anna.person, date(2027, 5, 5))
        self.assertEqual(found.stays[0]["title"], "Tbilisi, GE")
        self.assertEqual(services.where_is(self.josh, self.anna.person, date(2027, 6, 5)).stays, [])
        eve = make_user("eve")
        with self.assertRaises(services.NotFound):
            services.where_is(eve, self.anna.person, date(2027, 5, 5))

    def test_get_stay_levels(self):
        self.assertEqual(services.get_stay(self.josh, self.stay.pk).level, 2)
        self.follow.level = "busy"
        self.follow.save()
        with self.assertRaises(services.NotFound):
            services.get_stay(self.josh, self.stay.pk)

    def test_find_people(self):
        self.assertEqual(list(services.find_people(self.josh, "ann")), [self.anna.person])
        self.assertEqual(list(services.find_people(make_user("eve"), "anna")), [])
