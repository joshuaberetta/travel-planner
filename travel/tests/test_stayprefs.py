"""What a traveller looks for in a place to stay, and what was found."""

from django.urls import reverse

from travel import board as boards
from travel import pagedata
from travel.models_board import Via

from . import pages
from .factories import make_booking
from .test_board import OWNER, A
from .test_board import Base as BoardBase

BED = "What reviews say about the bed"
FOUND = {"what": BED, "found": "Firm and new, say most guests.", "source": "https://example.com/r"}


class StayPrefsTests(BoardBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.jody)
        self.page = reverse("travel:stay_prefs")
        self.card_ = boards.add_card(
            self.board, A, Via.CONNECTOR, "A room in Kyoto", "", OWNER, need="lodging"
        )

    def money(self, name, arguments):
        return self.data(name, arguments, scopes=("read", "write", "budget"))

    def test_the_lists_are_kept_on_the_page_and_are_ones_own(self):
        shown = pages.props(self.client, self.page)
        self.assertEqual([part["lines"] for part in shown["lists"]], [[], []])
        self.assertIn(BED, shown["lists"][0]["suggested"])
        self.client.post(
            self.page, {"do": "add", "list": "check", "line": [BED, " noise  at night "]}
        )
        self.client.post(self.page, {"do": "add", "list": "check", "line": BED.upper()})
        self.client.post(
            self.page, {"do": "add", "list": "ask", "line": "A room on an upper floor"}
        )
        shown = pages.props(self.client, self.page)
        self.assertEqual(shown["lists"][0]["lines"], [BED, "noise at night"])
        self.assertNotIn(BED, shown["lists"][0]["suggested"])
        self.assertIn("- A room on an upper floor", shown["request_text"])
        self.client.post(self.page, {"do": "remove", "list": "check", "line": "noise at night"})
        self.assertEqual(pages.props(self.client, self.page)["lists"][0]["lines"], [BED])
        # Somebody else has their own, empty, lists.
        theirs = self.data("get_my_details", user=self.lian)["details"]["places_to_stay"]
        self.assertEqual((theirs["must_check"], theirs["ask_for"]), ([], []))

    def test_an_assistant_reads_and_sets_them(self):
        saved = self.data(
            "update_my_details",
            {
                "stay_must_check": [BED, BED.lower()],
                "stay_ask_for": ["A quiet part of the property"],
            },
        )
        kept = saved["details"]["places_to_stay"]
        self.assertEqual(kept["must_check"], [BED])
        self.assertIn("A quiet part of the property", kept["request_text"])
        self.assertEqual(
            self.data("get_board", {"board": self.board.pk})["places_to_stay"]["must_check"], [BED]
        )
        self.assertEqual(self.data("list_todo")["traveller"]["places_to_stay"]["must_check"], [BED])
        too_many = self.call(
            "update_my_details", {"stay_ask_for": [f"Line {n}" for n in range(13)]}
        )
        self.assertTrue(too_many.get("isError"))
        cleared = self.data("update_my_details", {"stay_must_check": []})
        self.assertEqual(cleared["details"]["places_to_stay"]["must_check"], [])
        self.assertEqual(len(cleared["details"]["places_to_stay"]["ask_for"]), 1)

    def test_lists_sent_as_text_are_read_as_lists(self):
        # A client that hasn't learned the new arguments sends them as text.
        saved = self.data(
            "update_my_details",
            {
                "stay_must_check": f'["{BED}", "Noise at night"]',
                "stay_ask_for": "- A late checkout\nA mattress topper\n",
            },
        )["details"]["places_to_stay"]
        self.assertEqual(saved["must_check"], [BED, "Noise at night"])
        self.assertEqual(saved["ask_for"], ["A late checkout", "A mattress topper"])
        offer = {"board": self.board.pk, "card": self.card_.pk, "vendor": "Inn by the river"}
        import json

        made = self.data("save_board_offer", {**offer, "checks": json.dumps([FOUND])})["offer"]
        self.assertTrue(made["stay_checks"][0]["checked"])
        refused = self.call(
            "save_board_offer", {**offer, "vendor": "Other inn", "checks": "good bed"}
        )
        self.assertTrue(refused.get("isError"))

    def test_an_offer_says_what_was_found_or_that_nobody_looked(self):
        self.data("update_my_details", {"stay_must_check": [BED, "Noise at night"]})
        offer = {"board": self.board.pk, "card": self.card_.pk, "vendor": "Inn by the river"}
        made = self.data("save_board_offer", offer)["offer"]
        self.assertEqual([c["checked"] for c in made["stay_checks"]], [False, False])
        # Never a guess: a check without where it was read is refused.
        guess = {**FOUND, "source": ""}
        refused = self.call(
            "save_board_offer",
            {
                "board": self.board.pk,
                "offer": made["id"],
                "version": made["version"],
                "checks": [guess],
            },
        )
        self.assertTrue(refused.get("isError"))
        saved = self.data(
            "save_board_offer",
            {
                "board": self.board.pk,
                "offer": made["id"],
                "version": made["version"],
                "checks": [FOUND],
            },
        )["offer"]
        first, second = saved["stay_checks"]
        self.assertEqual(
            (first["checked"], first["found"], first["source"]),
            (True, FOUND["found"], FOUND["source"]),
        )
        self.assertFalse(second["checked"])
        # The owner's page shows it; the outside agent's link never does.
        threads = pages.props(self.client, reverse("travel:threads"))
        text = str(threads)
        self.assertIn(FOUND["found"], text)
        self.client.logout()
        link = self.client.get(self.url).content.decode()
        self.assertIn("Inn by the river", link)
        for private in (FOUND["found"], BED, "Noise at night"):
            self.assertNotIn(private, link)

    def test_a_lodging_booking_carries_them_for_its_owner_alone(self):
        self.data("update_my_details", {"stay_must_check": [BED]})
        booking = make_booking(self.jody, kind="lodging", title="Inn by the river")
        row = self.money("add_booking", {"id": booking.pk, "checks": [FOUND]})["item"]
        self.assertEqual(row["stay_checks"][0]["found"], FOUND["found"])
        booking.refresh_from_db()
        mine = pagedata.booking_row(booking)
        self.assertTrue(mine["stay_checks"][0]["checked"])
        self.assertEqual(pagedata.booking_row(booking, readonly=True)["stay_checks"], [])
        flight = make_booking(self.jody, kind="flight")
        self.assertNotIn(
            "stay_checks", self.money("add_booking", {"id": flight.pk, "seat": "12A"})["item"]
        )
