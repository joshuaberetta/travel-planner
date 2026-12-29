"""Early check-in and late checkout, on lodging offers and bookings."""

from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from travel import board as boards
from travel import flex, money, services
from travel.models import Booking, Draft
from travel.models_board import Card, Offer, Party, Via

from . import pages
from .test_board import Base

A, G = Party.ASSISTANT, Party.GUEST


class StayTimesTests(Base):
    def setUp(self):
        super().setUp()
        self.room = boards.add_card(
            self.board, A, Via.CONNECTOR, "A room in Porto", "", G, need="lodging", place="Porto"
        )
        patcher = mock.patch.object(money, "_fetch", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def offer(self, **data):
        return boards.add_offer(
            self.board, self.room, A, Via.CONNECTOR, {"vendor": "Casa Azul", **data}
        )

    def test_nothing_asked_reads_as_not_asked_never_as_no(self):
        row = boards.offer_dict(self.board, self.offer())
        self.assertIsNone(row["early_checkin"])
        self.assertIsNone(row["late_checkout"])
        self.assertEqual(
            row["stay_times"], ["Early check-in: not asked yet", "Late checkout: not asked yet"]
        )

    def test_the_link_records_both_with_time_and_fee(self):
        self.client.post(
            self.url,
            {
                "do": "offer",
                "card": self.room.pk,
                "vendor": "Casa Azul",
                "status": "quoted",
                "price": "300",
                "currency": "eur",
                "starts_at": "2027-05-04T15:00",
                "ends_at": "2027-05-07T11:00",
                "tz": "Europe/Lisbon",
                "early_checkin": "yes",
                "early_checkin_time": "12:00",
                "early_checkin_fee": "0",
                "late_checkout": "on_request",
                "late_checkout_time": "14:00",
                "late_checkout_fee": "25",
            },
        )
        offer = Offer.objects.get()
        self.assertEqual((offer.early_checkin, offer.early_checkin_time), ("yes", "12:00"))
        self.assertEqual((offer.early_checkin_fee, offer.late_checkout_fee), (0, Decimal("25")))
        page = self.client.get(self.url)
        self.assertContains(page, "Early check-in: yes, from 12:00, free")
        self.assertContains(page, "Late checkout: on request, not promised, until 14:00, 25 EUR")

    def test_the_connector_sets_and_clears_them(self):
        out = self.data(
            "save_board_offer",
            {
                "board": self.board.pk,
                "card": self.room.pk,
                "vendor": "Casa Azul",
                "late_checkout": "no",
                "early_checkin": "yes",
                "early_checkin_time": "13:00",
            },
        )["offer"]
        self.assertEqual((out["late_checkout"], out["early_checkin_time"]), ("no", "13:00"))
        again = self.data(
            "save_board_offer",
            {"board": self.board.pk, "offer": out["id"], "version": out["version"],
             "late_checkout": ""},
        )["offer"]  # fmt: skip
        self.assertIsNone(again["late_checkout"])
        self.assertEqual(again["early_checkin"], "yes")

    def test_bad_values_are_refused(self):
        for data in (
            {"early_checkin": "maybe"},
            {"late_checkout_time": "2pm"},
            {"early_checkin_fee": "-5"},
        ):
            with self.assertRaises(services.ServiceError):
                self.offer(**data)

    def test_choosing_carries_them_to_the_draft_booking(self):
        offer = self.offer(
            status="quoted", price="300", currency="EUR", tz="Europe/Lisbon",
            starts_at="2027-05-04T15:00", ends_at="2027-05-07T11:00",
            early_checkin="yes", early_checkin_time="12:00", late_checkout="no",
        )  # fmt: skip
        boards.choose(self.board, offer, Party.OWNER, Via.APP, offer.version)
        data = Draft.objects.get().data
        self.assertEqual(data["kind"], "lodging")
        self.assertEqual(
            (data["early_checkin"], data["early_checkin_time"], data["late_checkout"]),
            ("yes", "12:00", "no"),
        )
        self.assertNotIn("late_checkout_fee", data)

    def test_they_show_on_the_owners_page(self):
        self.offer(early_checkin="yes", early_checkin_time="12:00")
        self.client.force_login(self.jody)
        groups = pages.props(self.client, "/threads/")["groups"]
        offers = [o for g in groups for n in g["needs"] for o in n["offers"]]
        self.assertEqual(offers[0]["stay_times"][0], "Early check-in: yes, from 12:00")

    def test_a_car_offer_says_nothing_about_them(self):
        car = boards.add_card(self.board, A, Via.CONNECTOR, "A car", "", G, need="car")
        offer = boards.add_offer(self.board, car, A, Via.CONNECTOR, {"vendor": "Sol Cars"})
        self.assertEqual(boards.offer_dict(self.board, offer)["stay_times"], [])
        self.assertEqual(Card.objects.count(), 2)


class BookingStayTimesTests(Base):
    def booking(self, **extra):
        day = timezone.localdate() + timedelta(days=30)
        return services.save_booking(
            self.jody,
            {
                "kind": "lodging",
                "title": "Casa Azul",
                "starts_at": f"{day}T15:00",
                "start_tz": "Europe/Lisbon",
                "ends_at": f"{day + timedelta(days=3)}T11:00",
                "currency": "EUR",
                **extra,
            },
        )

    def test_a_lodging_booking_keeps_and_shows_them(self):
        b = self.booking(late_checkout="yes", late_checkout_time="14:00", late_checkout_fee="20")
        self.assertEqual((b.late_checkout, b.early_checkin), ("yes", ""))
        self.assertEqual(
            flex.lines(b, b.currency),
            [
                "Early check-in: not asked yet",
                f"Late checkout: yes, until 14:00 {b.local_end.tzname()}, 20 EUR",
            ],
        )
        self.assertEqual(b.local_end.strftime("%H:%M"), "11:00")

    def test_a_bad_time_is_refused(self):
        with self.assertRaises(services.ServiceError):
            self.booking(early_checkin_time="noon")

    def test_other_kinds_say_nothing(self):
        from travel import pagedata

        b = self.booking(kind="flight")
        self.assertEqual(pagedata.booking_row(b)["stay_times"], [])
        self.assertEqual(Booking.objects.count(), 1)
