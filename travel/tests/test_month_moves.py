"""A stay kept by the month and then moved: by days it has dates, by whole
months it stays a month. From the connector and from the form."""

from datetime import date

from django.test import TestCase
from django.urls import reverse

from travel import dates
from travel.models import Stay

from .factories import make_place, make_stay, make_user
from .test_wall import mcp_call


class MonthMoveTests(TestCase):
    def setUp(self):
        self.ana = make_user("ana")
        self.stay = make_stay(
            self.ana.person,
            make_place("Porto", 41.15, -8.61, "PT"),
            date(2027, 5, 1),
            date(2027, 5, 31),
            date_precision="month",
        )

    def move(self, start, end, **more):
        Stay.objects.filter(pk=self.stay.pk).update(
            start_date=date(2027, 5, 1), end_date=date(2027, 5, 31), date_precision="month"
        )
        given = {"kind": "stay", "id": self.stay.pk, "start": start, "end": end, **more}
        mcp_call(self.ana, "update_item", **given)
        self.stay.refresh_from_db()
        self.assertEqual(self.stay.start_date.isoformat(), start)
        return self.stay.date_precision

    def test_from_the_connector(self):
        self.assertEqual(self.move("2027-05-08", "2027-06-07"), "exact")
        shown = dates.format_dates(self.stay.start_date, self.stay.end_date, "exact")
        self.assertEqual(shown, "8 May – 7 Jun 2027")
        self.assertEqual(self.move("2027-04-29", "2027-05-29"), "exact")
        self.assertEqual(self.move("2027-06-01", "2027-06-30"), "month")
        self.assertEqual(self.move("2027-05-08", "2027-06-07", date_precision="about"), "about")

    def test_other_changes_leave_it_a_month(self):
        mcp_call(self.ana, "update_item", kind="stay", id=self.stay.pk, title="Work")
        self.stay.refresh_from_db()
        self.assertEqual((self.stay.title, self.stay.date_precision), ("Work", "month"))

    def test_from_the_form(self):
        self.client.force_login(self.ana)
        data = {
            "person": self.ana.person.pk,
            "place_id": self.stay.place_id,
            "start_date": "2027-05-08",
            "end_date": "2027-06-07",
            "date_precision": "month",
            "category": "personal",
            "status": "confirmed",
            "visibility": "private",
        }
        self.client.post(reverse("travel:stay_edit", args=[self.stay.code]), data)
        self.stay.refresh_from_db()
        self.assertEqual(
            (self.stay.start_date, self.stay.date_precision), (date(2027, 5, 8), "exact")
        )
