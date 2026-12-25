"""Offers on a handoff board: each place asked about a need, where it stands,
and what happens to the rest when one is taken or the plan changes."""

from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from travel import board as boards
from travel import services
from travel.models import Draft
from travel.models_board import Card, Offer, Party, Via

from . import pages
from .test_board import Base

A, G, OWNER = Party.ASSISTANT, Party.GUEST, Party.OWNER


class OfferBase(Base):
    def setUp(self):
        super().setUp()
        self.need = boards.add_card(
            self.board, A, Via.CONNECTOR, "A car in Faro", "Automatic, 3 days.", G,
            need="car", place="Faro", starts="2027-05-04", ends="2027-05-07",
        )  # fmt: skip

    def offer(self, vendor, **data):
        return boards.add_offer(self.board, self.need, G, Via.LINK, {"vendor": vendor, **data})


class LinkOfferTests(OfferBase):
    def test_the_outside_agent_records_each_place_asked_and_its_answer(self):
        self.client.post(
            self.url,
            {"do": "offer", "card": self.need.pk, "vendor": "Sol Cars", "channel": "call"},
        )
        offer = Offer.objects.get()
        self.assertEqual((offer.vendor, offer.status, offer.via), ("Sol Cars", "asked", Via.LINK))
        response = self.client.post(
            self.url,
            {
                "do": "offer-update",
                "offer": offer.pk,
                "version": offer.version,
                "status": "quoted",
                "price": "180",
                "currency": "eur",
                "terms": "3 days, full cover",
            },
        )
        self.assertContains(response, f"Offer {offer.pk} from Sol Cars saved.")
        self.assertContains(response, "180 EUR")
        self.assertContains(response, "Looking for:</strong> Car hire in Faro")
        offer.refresh_from_db()
        self.assertEqual(
            (offer.status, str(offer.price), offer.currency), ("quoted", "180.00", "EUR")
        )
        # An empty box on the page keeps what was there.
        self.client.post(
            self.url,
            {"do": "offer-update", "offer": offer.pk, "version": offer.version, "status": "held"},
        )
        offer.refresh_from_db()
        self.assertEqual((offer.status, offer.terms), ("held", "3 days, full cover"))

    def test_a_stale_page_changes_nothing(self):
        offer = self.offer("Sol Cars")
        seen = offer.version
        boards.update_offer(self.board, offer, A, Via.CONNECTOR, seen, {"price": 150})
        response = self.client.post(
            self.url,
            {"do": "offer-update", "offer": offer.pk, "version": seen, "status": "held"},
        )
        self.assertEqual(response.status_code, 409)
        offer.refresh_from_db()
        self.assertEqual(offer.status, "asked")

    def test_choosing_is_not_the_outside_agents(self):
        offer = self.offer("Sol Cars", status="quoted", price="180", currency="EUR")
        response = self.client.post(
            self.url,
            {"do": "offer-update", "offer": offer.pk, "version": offer.version, "status": "chosen"},
        )
        self.assertContains(response, "Choosing between offers is the owner", status_code=409)
        offer.refresh_from_db()
        self.assertEqual(offer.status, "quoted")

    def test_a_card_number_in_an_offer_is_refused(self):
        response = self.client.post(
            self.url,
            {
                "do": "offer",
                "card": self.need.pk,
                "vendor": "Sol Cars",
                "notes": "pay with 4111 1111 1111 1111",
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Offer.objects.exists())


class ConnectorOfferTests(OfferBase):
    def test_offers_come_back_on_the_card_marked_as_the_outside_partys(self):
        self.offer("Sol Cars", status="quoted", price="180", currency="EUR")
        mine = self.data(
            "save_board_offer",
            {
                "board": self.board.pk,
                "card": self.need.pk,
                "vendor": "Ria Rent",
                "channel": "email",
            },
        )
        self.assertEqual(mine["offer"]["status"], "asked")
        card = self.data("get_board", {"board": self.board.pk})["cards"][0]
        self.assertEqual(card["need"]["kind"], "car")
        self.assertEqual(card["offers_open"], 2)
        by = {o["vendor"]: o for o in card["offers"]}
        self.assertTrue(by["Sol Cars"]["written_by"]["outside_party"])
        self.assertNotIn("outside_party", by["Ria Rent"]["written_by"])
        self.assertEqual(by["Sol Cars"]["price_text"], "180 EUR")

    def test_choosing_drops_the_rest_hands_the_card_on_and_drafts_a_booking(self):
        sol = self.offer(
            "Sol Cars", status="quoted", price="180", currency="EUR", reference="Q-77",
            starts_at="2027-05-04T10:00", ends_at="2027-05-07T10:00", tz="Europe/Lisbon",
        )  # fmt: skip
        ria = self.offer("Ria Rent")
        full = self.offer("Algarve Auto", status="unavailable")
        out = self.data(
            "choose_board_offer",
            {"board": self.board.pk, "offer": sol.pk, "version": sol.version},
            scopes=("read", "write", "budget"),
        )
        self.assertEqual(out["offer"]["status"], "chosen")
        ria.refresh_from_db(), full.refresh_from_db(), self.need.refresh_from_db()
        self.assertEqual((ria.status, ria.dropped_why), ("dropped", "Sol Cars was taken instead"))
        self.assertEqual(full.status, "unavailable")  # it was never in play
        self.assertEqual((self.need.status, self.need.waiting_on), ("todo", G))
        draft = Draft.objects.get(user=self.josh)
        self.assertEqual(out["offer"]["draft_id"], draft.pk)
        self.assertEqual(draft.status, Draft.Status.PENDING)  # for the owner to confirm
        self.assertEqual(draft.data["kind"], "car")
        self.assertEqual((draft.data["cost"], draft.data["currency"]), ("180.00", "EUR"))
        self.assertEqual(draft.data["reference"], "Q-77")
        # Asking twice changes nothing more.
        self.data(
            "choose_board_offer", {"board": self.board.pk, "offer": sol.pk, "version": sol.version}
        )
        self.assertEqual(Draft.objects.count(), 1)

    def test_without_times_no_draft_is_made_and_the_answer_says_so(self):
        sol = self.offer("Sol Cars", status="quoted", price="180", currency="EUR")
        out = self.data(
            "choose_board_offer", {"board": self.board.pk, "offer": sol.pk, "version": sol.version}
        )
        self.assertIn("No draft booking was made", out["note"])
        self.assertFalse(Draft.objects.exists())

    def test_when_the_plan_changes_every_open_offer_goes_with_the_card(self):
        self.offer("Sol Cars", status="quoted", price="180", currency="EUR")
        self.offer("Ria Rent")
        self.data(
            "change_board_card",
            {
                "board": self.board.pk,
                "card": self.need.pk,
                "version": self.need.version,
                "status": "cancelled",
            },
        )
        self.assertEqual(set(Offer.objects.values_list("status", flat=True)), {"dropped"})
        self.assertEqual(
            set(Offer.objects.values_list("dropped_why", flat=True)), {"The card was cancelled"}
        )

    def test_open_threads_lists_every_board_by_trip(self):
        self.offer("Sol Cars", status="quoted", price="180", currency="EUR")
        quiet = self.offer("Ria Rent")
        Offer.objects.filter(pk=quiet.pk).update(asked_on=timezone.localdate() - timedelta(days=3))
        other, _token = boards.create(self.josh, "Kyoto dinner", "Ka")
        boards.add_card(other, A, Via.CONNECTOR, "A table for six", "", OWNER, need="restaurant")
        boards.create(self.liam, "Not Josh's", "Ka")
        out = self.data("list_open_threads")
        self.assertEqual((out["open_cards"], out["waiting_on_user"]), (2, 1))
        self.assertEqual((out["offers_open"], out["offers_without_an_answer"]), (2, 1))
        self.assertEqual(out["offers_quiet"], 1)
        self.assertEqual({g["name"] for g in out["by_trip"]}, {"Japan in April", "Kyoto dinner"})

    def test_someone_elses_board_is_not_reachable(self):
        sol = self.offer("Sol Cars")
        result = self.call(
            "choose_board_offer",
            {"board": self.board.pk, "offer": sol.pk, "version": sol.version},
            user=self.liam,
        )
        self.assertTrue(result["isError"])


class ThreadsPageTests(OfferBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.josh)
        self.page = reverse("travel:threads")

    def test_a_card_that_only_needs_closing_is_not_counted_as_waiting(self):
        o = self.offer("Sol Cars", status="quoted", price="180", currency="EUR")
        Card.objects.filter(pk=self.need.pk).update(waiting_on="owner")
        need = pages.props(self.client, self.page)["groups"][0]["needs"][0]
        self.assertFalse(need["settled"])
        self.assertEqual(self.badge(), 1)
        Offer.objects.filter(pk=o.pk).update(status="booked")
        need = pages.props(self.client, self.page)["groups"][0]["needs"][0]
        self.assertTrue(need["settled"])
        self.assertEqual(self.badge(), 0)
        # The connector counts as the website does.
        said = self.data("list_open_threads", {})
        self.assertEqual((said["waiting_on_user"], said["only_to_mark_as_done"]), (0, 1))
        [listed] = self.data("list_boards", {})["boards"]
        self.assertEqual(listed["waiting_on_owner"], 0)
        boards_page = pages.props(self.client, reverse("travel:boards"))
        self.assertEqual(boards_page["boards"][0]["needs_you"], 0)

    def badge(self):
        items = pages.page(self.client, self.page)["shared"]["nav"]["items"]
        return next(i["count"] for i in items if i["key"] == "threads")

    def test_the_page_shows_each_need_with_its_offers(self):
        self.offer("Sol Cars", status="quoted", price="180", currency="EUR")
        self.offer("Ria Rent", status="dropped", dropped_why="No automatics")
        props = pages.props(self.client, self.page)
        need = props["groups"][0]["needs"][0]
        self.assertEqual(
            (need["title"], need["need"], need["place"]), ("A car in Faro", "car", "Faro")
        )
        self.assertEqual([o["status"] for o in need["offers"]], ["quoted", "dropped"])

    def test_the_owner_chooses_drops_and_brings_back(self):
        sol = self.offer("Sol Cars", status="quoted", price="180", currency="EUR")
        ria = self.offer("Ria Rent")
        post = {"board": self.board.pk, "offer": ria.pk, "version": ria.version}
        self.client.post(self.page, {"do": "drop", **post})
        ria.refresh_from_db()
        self.assertEqual(ria.status, "dropped")
        self.client.post(self.page, {"do": "reopen", **post, "version": ria.version})
        ria.refresh_from_db()
        self.assertEqual(ria.status, "asked")
        self.client.post(
            self.page,
            {"do": "choose", "board": self.board.pk, "offer": sol.pk, "version": sol.version},
        )
        sol.refresh_from_db(), ria.refresh_from_db()
        self.assertEqual((sol.status, ria.status), ("chosen", "dropped"))

    def test_settled_another_way_closes_the_need_and_drops_what_was_open(self):
        sol = self.offer("Sol Cars", status="quoted", price="180", currency="EUR")
        self.client.post(
            self.page,
            {"do": "done", "board": self.board.pk, "card": self.need.pk, "version": 1},
        )
        sol.refresh_from_db(), self.need.refresh_from_db()
        self.assertEqual(self.need.status, Card.Status.DONE)
        self.assertEqual((sol.status, sol.dropped_why), ("dropped", "It was settled another way"))
        self.assertEqual(pages.props(self.client, self.page)["groups"], [])

    def test_another_users_board_is_a_404(self):
        sol = self.offer("Sol Cars")
        self.client.force_login(self.liam)
        response = self.client.post(
            self.page,
            {"do": "choose", "board": self.board.pk, "offer": sol.pk, "version": sol.version},
        )
        self.assertEqual(response.status_code, 404)
        sol.refresh_from_db()
        self.assertEqual(sol.status, "asked")

    def test_the_menu_shows_boards_while_you_have_one(self):
        def menu():
            return [i["key"] for i in pages.page(self.client, "/")["shared"]["nav"]["items"]]

        self.assertIn("threads", menu())
        # With nothing open the boards are still a click away...
        boards.change(self.board, self.need, OWNER, Via.APP, 1, Card.Status.CANCELLED)
        self.assertIn("threads", menu())
        # ...until the last board is closed.
        self.board.closed_at = timezone.now()
        self.board.save()
        self.assertNotIn("threads", menu())


class WhenThingsHappenedTests(OfferBase):
    """The days a place was asked and last answered are what the writer says
    they were, not the moment the offer was written down."""

    def test_an_offer_written_down_later_keeps_its_real_days(self):
        day = timezone.localdate()
        asked, heard = day - timedelta(days=4), day - timedelta(days=2)
        self.client.post(
            self.url,
            {
                "do": "offer",
                "card": self.need.pk,
                "vendor": "Sol Cars",
                "status": "quoted",
                "price": "180",
                "currency": "EUR",
                "asked_on": asked.isoformat(),
                "last_heard": heard.isoformat(),
            },
        )
        offer = Offer.objects.get()
        self.assertEqual((offer.asked_on, offer.last_heard), (asked, heard))
        card = self.data("get_board", {"board": self.board.pk})["cards"][0]
        self.assertEqual(card["offers"][0]["last_heard"], heard.isoformat())
        self.assertContains(self.client.get(self.url), f"last heard from {heard.isoformat()}")

    def test_a_place_that_never_answered_has_no_last_heard_and_counts_from_asked(self):
        asked = timezone.localdate() - timedelta(days=3)
        out = self.data(
            "save_board_offer",
            {
                "board": self.board.pk,
                "card": self.need.pk,
                "vendor": "Ria Rent",
                "asked_on": asked.isoformat(),
            },
        )
        self.assertIsNone(out["offer"]["last_heard"])
        self.assertEqual((out["offer"]["no_answer_days"], out["offer"]["quiet"]), (3, True))
        threads = self.data("list_open_threads")
        self.assertEqual((threads["offers_without_an_answer"], threads["offers_quiet"]), (1, 1))

    def test_asked_today_counts_as_unanswered_but_not_yet_quiet(self):
        offer = self.offer("Ria Rent")
        row = boards.offer_dict(self.board, offer)
        self.assertEqual((row["no_answer_days"], row["quiet"], row["last_heard"]), (0, False, None))
        self.assertEqual(self.data("list_open_threads")["offers_without_an_answer"], 1)

    def test_saving_other_details_does_not_move_the_days(self):
        asked = timezone.localdate() - timedelta(days=3)
        offer = self.offer("Ria Rent", asked_on=asked.isoformat())
        boards.update_offer(self.board, offer, G, Via.LINK, offer.version, {"notes": "Rang again"})
        offer.refresh_from_db()
        self.assertEqual((offer.asked_on, offer.last_heard), (asked, None))

    def test_an_answer_recorded_later_is_today_unless_the_day_is_given(self):
        day = timezone.localdate()
        one = self.offer("Ria Rent", asked_on=(day - timedelta(days=3)).isoformat())
        boards.update_offer(self.board, one, G, Via.LINK, one.version, {"status": "quoted"})
        one.refresh_from_db()
        self.assertEqual(one.last_heard, day)
        two = self.offer("Sol Cars", asked_on=(day - timedelta(days=3)).isoformat())
        heard = (day - timedelta(days=1)).isoformat()
        boards.update_offer(
            self.board, two, G, Via.LINK, two.version, {"status": "quoted", "last_heard": heard}
        )
        two.refresh_from_db()
        self.assertEqual(two.last_heard.isoformat(), heard)

    def test_days_out_of_order_or_ahead_are_refused(self):
        day = timezone.localdate()
        with self.assertRaises(services.ServiceError):
            self.offer(
                "A", asked_on=day.isoformat(), last_heard=(day - timedelta(days=1)).isoformat()
            )
        with self.assertRaises(services.ServiceError):
            self.offer("B", asked_on=(day + timedelta(days=5)).isoformat())
