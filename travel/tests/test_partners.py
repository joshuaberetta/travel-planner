"""Travel partners: who may see and change what, on the website and through the
connector, while it lasts and after it has ended."""

from datetime import timedelta
from io import BytesIO

from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from travel import access, booking_files, group, mcp, partners, services
from travel.models import (
    Booking,
    Change,
    EditedTogether,
    Event,
    Follow,
    OneStay,
    OwnNote,
    Partnership,
    Person,
    Stay,
    Trip,
    TripMember,
    Visibility,
)

from .factories import make_booking, make_group_trip, make_place, make_stay, make_user


def picture() -> bytes:
    out = BytesIO()
    Image.new("RGB", (30, 30), "white").save(out, "PNG")
    return out.getvalue()


PNG = picture()


def day(n: int):
    return timezone.localdate() + timedelta(days=n)


def make_event(person, **more):
    return Event.objects.create(
        **{"person": person, "start_date": day(12), "end_date": day(12), **more}
    )


def follow(follower, followed, level="details"):
    return Follow.objects.create(
        follower=follower, followed=followed, status=Follow.Status.APPROVED, level=level
    )


class Base(TestCase):
    """Alex owns a stay and a trip. Robin is the partner, and doesn't follow
    Alex: Alex follows Robin, which is how they can be asked."""

    def setUp(self):
        self.alex, self.robin = make_user("alex"), make_user("robin")
        for user in (self.alex, self.robin):
            user.email = f"{user.username}@example.com"
            user.save()
        self.place = make_place("Porto", 41.15, -8.61, "PT")
        follow(self.alex, self.robin)
        self.stay = make_stay(
            self.alex.person, self.place, day(10), day(20), title="Spring break",
            notes="Ask about the bikes", visibility=Visibility.PRIVATE,
        )  # fmt: skip
        self.other = make_stay(
            self.alex.person, self.place, day(40), day(45), title="Separate week",
            visibility=Visibility.PRIVATE,
        )  # fmt: skip
        self.trip = Trip.objects.create(owner=self.alex, title="Atlantic", notes="By train")
        self.row = Partnership.objects.create(
            asker=self.alex, asked=self.robin, accepted=timezone.now()
        )

    def open(self, *items):
        partners.open_up(self.alex, self.row, items or [self.stay])

    def call(self, user, tool, **arguments):
        return mcp.TOOLS[tool].run(user, arguments, **self._scopes(tool))

    def _scopes(self, tool):
        return {"scopes": {"read", "write", "budget"}} if mcp.TOOLS[tool].pass_scopes else {}

    def page(self, user, name, *args):
        self.client.force_login(user)
        return self.client.get(reverse(f"travel:{name}", args=args), headers={"X-Page": "1"})

    def post(self, user, name, *args, data=None, query=""):
        self.client.force_login(user)
        return self.client.post(reverse(f"travel:{name}", args=args) + query, data or {})

    def stay_data(self, **more):
        return {
            "title": self.stay.title, "start_date": self.stay.start_date.isoformat(),
            "end_date": self.stay.end_date.isoformat(), "date_precision": "exact",
            "category": self.stay.category, "status": self.stay.status,
            "notes": self.stay.notes, "place_id": self.place.pk, **more,
        }  # fmt: skip


class AskingTests(Base):
    def setUp(self):
        super().setUp()
        self.row.delete()
        self.sam = make_user("sam")

    def do(self, user, **data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.post(user, "partners_do", data=data)

    def test_asking_changes_nothing_until_accepted(self):
        self.do(self.alex, do="ask", who=self.robin.pk)
        row = Partnership.objects.get()
        self.assertIsNone(row.accepted)
        self.assertEqual(mail.outbox[-1].to, [self.robin.email])
        self.assertEqual(partners.partnerships(self.alex), [])
        self.do(self.robin, do="accept", id=row.pk)
        self.assertEqual(mail.outbox[-1].to, [self.alex.email])
        # And accepting opens nothing by itself.
        self.assertEqual(self.page(self.robin, "stay_detail", self.stay.code).status_code, 404)
        self.assertEqual(EditedTogether.objects.count(), 0)

    def test_only_the_one_asked_can_accept(self):
        self.do(self.alex, do="ask", who=self.robin.pk)
        row = Partnership.objects.get()
        for user in (self.alex, self.sam):
            self.do(user, do="accept", id=row.pk)
        row.refresh_from_db()
        self.assertIsNone(row.accepted)

    def test_a_stranger_cant_be_asked_nor_found(self):
        self.do(self.alex, do="ask", who=self.sam.pk)
        self.assertFalse(Partnership.objects.exists())
        said = self.call(self.alex, "list_partners")["can_be_asked"]
        self.assertEqual([p["user_id"] for p in said], [self.robin.pk])

    def test_not_twice_and_not_while_blocked(self):
        partners.ask(self.alex, self.robin)
        with self.assertRaises(services.ServiceError):
            partners.ask(self.robin, self.alex)
        group.block(self.robin, self.alex)
        self.assertFalse(Partnership.objects.exists())
        with self.assertRaises(services.ServiceError):
            partners.ask(self.alex, self.robin)

    def test_through_the_connector_with_dry_run(self):
        said = self.call(self.alex, "ask_partner", user_id=self.robin.pk, dry_run=True)
        self.assertTrue(said["dry_run"])
        self.assertFalse(Partnership.objects.exists())
        pk = self.call(self.alex, "ask_partner", user_id=self.robin.pk)["partner_id"]
        with self.assertRaises(mcp.RpcError):
            self.call(self.alex, "answer_partner", partner_id=pk, accept=True)
        self.call(self.robin, "answer_partner", partner_id=pk, accept=True)
        self.assertEqual(len(partners.partnerships(self.robin)), 1)

    def test_more_than_one(self):
        follow(self.sam, self.alex)
        for other in (self.robin, self.sam):
            partners.answer(other, partners.ask(self.alex, other).pk, True)
        self.assertEqual(len(partners.partnerships(self.alex)), 2)


class ChoosingTests(Base):
    def test_the_page_ticks_nothing_and_shows_the_notes_first(self):
        props = self.page(self.alex, "partner_choose", self.row.pk).json()["props"]
        self.assertEqual(len(props["stays"]), 2)
        self.assertEqual(props["preview"], [])
        self.client.force_login(self.alex)
        make_event(self.alex.person, stay=self.stay, title="Ring fitting", only_me=True)
        got = self.client.get(
            reverse("travel:partner_choose", args=[self.row.pk]),
            {"stay": [self.stay.pk]}, headers={"X-Page": "1"},
        ).json()["props"]["preview"][0]  # fmt: skip
        self.assertEqual((got["notes"], got["events"], got["kept"]), ("Ask about the bikes", [], 1))
        self.assertFalse(EditedTogether.objects.exists())  # looking opens nothing
        self.post(
            self.alex, "partner_choose", self.row.pk,
            data={"stay": [self.stay.pk], "trip": [self.trip.pk]},
        )  # fmt: skip
        self.assertEqual(EditedTogether.objects.count(), 2)

    def test_nobody_opens_what_isnt_theirs(self):
        self.assertEqual(
            self.post(
                self.robin, "partner_choose", self.row.pk, data={"stay": [self.stay.pk]}
            ).status_code,
            404,
        )
        with self.assertRaises(mcp.RpcError):
            self.call(
                self.robin, "choose_edited_together",
                partner_id=self.row.pk, open_stay_ids=[self.stay.pk],
            )  # fmt: skip
        self.assertFalse(EditedTogether.objects.exists())

    def test_a_group_trip_isnt_offered(self):
        Trip.objects.filter(pk=self.trip.pk).update(shared=True)
        with self.assertRaises(services.NotFound):
            partners.pick(self.alex, trips=[self.trip.pk])

    def test_the_connector_shows_what_they_will_read(self):
        said = self.call(
            self.alex, "choose_edited_together",
            partner_id=self.row.pk, open_stay_ids=[self.stay.pk], dry_run=True,
        )  # fmt: skip
        self.assertEqual(said["they_will_read"][0]["notes"], "Ask about the bikes")
        self.assertFalse(EditedTogether.objects.exists())

    def test_new_stays_with_both_on_them_only_when_switched_on(self):
        def plan(**more):
            return services.save_stay(
                self.alex,
                services.with_model_defaults(Stay, {
                    "person": self.alex.person.pk, "start_date": day(60), "end_date": day(62),
                    "place_id": self.place.pk, "companions": [self.robin.person.pk], **more,
                }),
            )  # fmt: skip

        self.assertFalse(plan(visibility="friends").together.exists())
        partners.set_new(self.alex, self.row, True)
        self.assertTrue(plan(visibility="friends").together.exists())
        self.assertFalse(plan().together.exists())  # private may be a surprise
        self.assertFalse(plan(visibility="friends", companions=[]).together.exists())
        self.assertFalse(partners.new_on(self.robin, self.row))  # each chooses for themself


class EditingTests(Base):
    def setUp(self):
        super().setUp()
        self.open(self.stay, self.trip)

    def test_sees_what_is_opened_and_nothing_else(self):
        page = self.page(self.robin, "stay_detail", self.stay.code).json()["props"]
        self.assertEqual(page["stay"]["notes"], "Ask about the bikes")
        self.assertEqual(page["partner"]["name"], "alex")
        self.assertFalse(page["editable"])
        self.assertEqual(self.page(self.robin, "stay_detail", self.other.code).status_code, 404)
        self.assertEqual(
            list(access.visible_stays(self.robin).exclude(person__user=self.robin)), [self.stay]
        )

    def test_changes_it_on_the_website(self):
        said = self.post(
            self.robin, "stay_edit", self.stay.code,
            data=self.stay_data(title="Easter", notes="Bikes booked", visibility="friends",
                                person=self.robin.person.pk),
        )  # fmt: skip
        self.assertEqual(said.status_code, 302)
        self.stay.refresh_from_db()
        self.assertEqual((self.stay.title, self.stay.notes), ("Easter", "Bikes booked"))
        # What only the owner decides is as it was, whatever was sent.
        self.assertEqual(self.stay.visibility, Visibility.PRIVATE)
        self.assertEqual(self.stay.person, self.alex.person)

    def test_changes_it_through_the_connector(self):
        said = self.call(self.robin, "update_item", id=self.stay.pk, status="confirmed",
                         end=day(21).isoformat())  # fmt: skip
        self.assertEqual(said["item"]["level"], "full")
        self.stay.refresh_from_db()
        self.assertEqual((self.stay.status, self.stay.end_date), ("confirmed", day(21)))
        self.assertEqual(self.stay.title, "Spring break")
        for field in ({"visibility": "friends"}, {"person_id": self.robin.person.pk}):
            with self.assertRaises(mcp.RpcError):
                self.call(self.robin, "update_item", id=self.stay.pk, **field)

    def test_cant_delete_only_suggest(self):
        self.assertEqual(self.post(self.robin, "stay_delete", self.stay.code).status_code, 404)
        said = self.call(self.robin, "delete_item", id=self.stay.pk)
        self.assertEqual(said["action"], "suggest_delete")
        self.assertTrue(Stay.objects.filter(pk=self.stay.pk).exists())
        props = self.page(self.alex, "stay_detail", self.stay.code).json()["props"]
        self.assertTrue(props["together"]["with"][0]["suggested"])
        self.post(self.alex, "partners_do", data={"do": "keep", "item": self.stay.pk})
        self.assertIsNone(self.stay.together.get().delete_suggested)
        with self.assertRaises(mcp.RpcError):
            self.call(self.robin, "delete_trip", id=self.trip.pk)

    def test_events(self):
        self.post(
            self.robin, "event_create", query=f"?stay={self.stay.pk}",
            data={"title": "Boat ride", "start_date": day(12).isoformat(),
                  "end_date": day(12).isoformat(), "date_precision": "exact",
                  "category": "joint"},
        )  # fmt: skip
        event = Event.objects.get()
        self.assertEqual((event.stay, event.person), (self.stay, self.alex.person))
        self.call(self.robin, "update_item", kind="event", id=event.pk, title="Canoe ride")
        event.refresh_from_db()
        self.assertEqual(event.title, "Canoe ride")
        made = self.call(self.robin, "add_event", title="Dinner", stay_id=self.stay.pk,
                         start=day(13).isoformat())  # fmt: skip
        self.assertEqual(Event.objects.get(pk=made["id"]).person, self.alex.person)
        self.assertEqual(self.post(self.robin, "event_delete", event.code).status_code, 302)
        self.assertEqual(Event.objects.count(), 1)

    def test_their_own_surprise_goes_in_their_own_plan(self):
        said = self.call(self.robin, "add_event", title="Secret party", stay_id=self.stay.pk,
                         start=day(13).isoformat(), only_me=True)  # fmt: skip
        event = Event.objects.get(pk=said["id"])
        self.assertEqual((event.stay, event.person), (None, self.robin.person))
        self.assertEqual(event.visibility, Visibility.PRIVATE)
        self.assertNotIn(event, access.visible_events(self.alex))
        self.assertFalse(partners.changes(self.alex).exists())

    def test_bookings_are_added_without_costs(self):
        made = self.call(
            self.robin, "add_booking", stay_id=self.stay.pk, kind="train", title="To the coast",
            origin="Lisbon", destination="Porto", starts_at=f"{day(10).isoformat()}T09:00",
            start_tz="Europe/Lisbon",
        )  # fmt: skip
        booking = Booking.objects.get()
        self.assertEqual((booking.owner, booking.stay), (self.alex, self.stay))
        self.assertNotIn("cost", str(made))
        with self.assertRaises(mcp.RpcError):
            self.call(self.robin, "add_booking", stay_id=self.stay.pk, kind="train", cost=10,
                      starts_at=f"{day(10).isoformat()}T09:00", start_tz="UTC")  # fmt: skip
        self.assertEqual(
            self.client.get(reverse("travel:booking_create")).status_code, 302
        )  # signed out
        self.client.force_login(self.robin)
        page = self.client.get(
            reverse("travel:booking_create") + f"?stay={self.stay.pk}", headers={"X-Page": "1"}
        ).json()["props"]
        self.assertNotIn("cost", page["form"]["fields"])
        self.assertEqual(self.post(self.robin, "booking_edit", booking.code).status_code, 404)
        booking.refresh_from_db()
        self.assertEqual(booking.title, "To the coast")

    def test_costs_and_documents_stay_hidden(self):
        booking = make_booking(
            self.alex, stay=self.stay, cost="345.67", currency="EUR", title="Old mill"
        )
        kept = booking_files.add(self.alex, booking, "ticket.png", PNG)
        shown = booking_files.add(self.alex, booking, "map.png", PNG)
        url = reverse("travel:booking_file", args=[kept.pk])
        self.client.force_login(self.robin)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.post(self.alex, "booking_ticket", booking.code, data={"share": shown.pk, "on": "1"})
        said = self.call(self.robin, "get_item", id=self.stay.pk)
        page = self.page(self.robin, "booking_detail", booking.code).content.decode()
        for text in (str(said), page, self.page(self.robin, "stay_detail", self.stay.code)
                     .content.decode()):  # fmt: skip
            self.assertNotIn("345", text)
            self.assertNotIn("ticket.png", text)
        self.assertIn("map.png", page)
        self.assertIn("map.png", str(said))
        self.assertEqual(
            self.client.get(reverse("travel:booking_file", args=[shown.pk])).status_code, 200
        )
        with self.assertRaises(mcp.RpcError):
            self.call(self.robin, "get_booking_document", document_id=kept.pk)

    def test_the_trip(self):
        self.stay.trip = self.other.trip = self.trip
        self.stay.save()
        self.other.save()
        page = self.page(self.robin, "partner_trip", self.trip.code)
        self.assertEqual([s["id"] for s in page.json()["props"]["stays"]], [self.stay.pk])
        self.assertNotIn("Separate week", page.content.decode())
        said = self.call(self.robin, "get_trip", id=self.trip.pk)
        self.assertNotIn("Separate week", str(said))
        self.post(self.robin, "partner_trip", self.trip.code,
                  data={"do": "out", "stay": self.stay.pk})  # fmt: skip
        self.stay.refresh_from_db()
        self.assertIsNone(self.stay.trip)
        self.call(self.robin, "save_trip", id=self.trip.pk, title="West coast",
                  stay_ids=[self.stay.pk])  # fmt: skip
        self.trip.refresh_from_db()
        self.stay.refresh_from_db()
        self.assertEqual((self.trip.title, self.stay.trip), ("West coast", self.trip))
        # One that isn't edited together is refused, and not said to be there.
        with self.assertRaises(services.ServiceError):
            self.call(self.robin, "save_trip", id=self.trip.pk, stay_ids=[self.other.pk])
        self.assertEqual(self.page(self.robin, "trip_detail", self.trip.code).status_code, 404)
        self.assertEqual(self.post(self.robin, "trip_delete", self.trip.code).status_code, 404)

    def test_people_on_it(self):
        contact = Person.objects.create(name="Kit", owner=self.alex)
        hidden = Person.objects.create(name="Ana", owner=self.alex)
        self.stay.companions.add(contact)
        form = partners.stay_form(self.robin, self.stay)
        names = {str(label) for _v, label in form.fields["companions"].choices}
        self.assertEqual(names, {"Kit", "robin"})
        with self.assertRaises(services.ServiceError):
            self.call(self.robin, "update_item", id=self.stay.pk, companion_ids=[hidden.pk])

    def test_who_made_it_and_undo(self):
        self.call(self.robin, "update_item", id=self.stay.pk, title="Changed")
        change = Change.objects.latest("pk")
        self.assertEqual((change.user, change.plan_of), (self.robin, self.alex))
        rows = self.page(self.alex, "profile").json()["props"]["changes"]
        self.assertEqual(rows[0]["by"], "robin")
        self.assertEqual(self.call(self.alex, "list_changes")["changes"][0]["by"], "robin")
        self.post(self.alex, "change_undo", change.pk)
        self.stay.refresh_from_db()
        self.assertEqual(self.stay.title, "Spring break")

    def test_undoing_keeps_what_the_owner_set_since(self):
        self.call(self.robin, "update_item", id=self.stay.pk, title="Changed")
        change = Change.objects.latest("pk")
        Stay.objects.filter(pk=self.stay.pk).update(visibility=Visibility.FRIENDS)
        services.undo(self.robin, change)
        self.stay.refresh_from_db()
        self.assertEqual(
            (self.stay.title, self.stay.visibility), ("Spring break", Visibility.FRIENDS)
        )

    def test_the_trips_change_can_be_undone(self):
        self.call(self.robin, "save_trip", id=self.trip.pk, notes="By boat")
        services.undo(self.alex, Change.objects.latest("pk"))
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.notes, "By train")

    def test_both_at_once_the_second_is_told(self):
        seen = self.page(self.alex, "stay_edit", self.stay.code).json()["props"]["seen"]
        self.call(self.robin, "update_item", id=self.stay.pk, notes="Bikes booked")
        mine = {**self.stay_data(title="Easter"), "person": self.alex.person.pk,
                "visibility": "private", "seen": seen}  # fmt: skip
        said = self.client.post(
            reverse("travel:stay_edit", args=[self.stay.code]), mine, headers={"X-Page": "1"}
        )
        self.assertEqual(said.status_code, 422)
        props = said.json()["props"]
        self.assertIn("robin changed this", props["form"]["errors"][0])
        self.assertEqual(props["form"]["fields"]["title"]["value"], "Easter")  # still there
        self.stay.refresh_from_db()
        self.assertEqual(self.stay.notes, "Bikes booked")
        self.client.post(
            reverse("travel:stay_edit", args=[self.stay.code]), {**mine, "seen": props["seen"]}
        )
        self.stay.refresh_from_db()
        self.assertEqual(self.stay.title, "Easter")

    def test_both_at_once_through_the_connector(self):
        seen = self.call(self.robin, "get_item", id=self.stay.pk)["last_change"]
        services.save_stay(self.alex, {"title": "Mine"}, self.stay)
        with self.assertRaises(services.ServiceError):
            self.call(self.robin, "update_item", id=self.stay.pk, title="Theirs", seen_change=seen)

    def test_notes_just_for_me(self):
        self.post(self.robin, "stay_note", self.stay.code, data={"text": "Buy a present"})
        self.call(self.alex, "save_own_note", id=self.stay.pk, text="Mine alone")
        for user, text, others in (
            (self.robin, "Buy a present", "Mine alone"),
            (self.alex, "Mine alone", "Buy a present"),
        ):
            got = self.page(user, "stay_detail", self.stay.code)
            self.assertEqual(got.json()["props"]["own_note"]["text"], text)
            self.assertNotIn(others, got.content.decode())
            self.assertNotIn(others, str(self.call(user, "get_item", id=self.stay.pk)))
            self.assertNotIn(others, str(self.call(user, "search", query="present alone")))


class SurpriseTests(Base):
    """What one keeps to themself shows nowhere, not even as a number."""

    def setUp(self):
        super().setUp()
        self.open()
        self.ring = make_event(
            self.alex.person, stay=self.stay, title="Ring fitting", only_me=True,
            start_date=day(12), end_date=day(12),
        )  # fmt: skip

    def test_an_event_on_a_stay_edited_together(self):
        follow(self.robin, self.alex, "full")
        self.assertEqual(self.page(self.robin, "event_detail", self.ring.code).status_code, 404)
        self.assertEqual(self.post(self.robin, "event_edit", self.ring.code).status_code, 404)
        for tool, args in (
            ("get_item", {"id": self.stay.pk}), ("get_overview", {}),
            ("search", {"query": "Ring"}), ("list_changes", {}), ("list_overlaps", {}),
        ):  # fmt: skip
            self.assertNotIn("Ring", str(self.call(self.robin, tool, **args)), tool)
        for name, args in (("stay_detail", [self.stay.code]), ("stay_list", []), ("map", [])):
            page = self.page(self.robin, name, *args)
            self.assertNotIn("Ring", page.content.decode(), name)
        self.assertIn("Ring", self.page(self.alex, "stay_detail", self.stay.code).content.decode())

    def test_no_tool_that_reads_shows_it_or_a_cost(self):
        follow(self.robin, self.alex, "full")
        make_booking(self.alex, stay=self.stay, cost="345.67", currency="EUR")
        mark_note = "Mine alone"
        partners.set_note(self.alex, self.stay, mark_note)
        ran = 0
        for name, tool in mcp.TOOLS.items():
            needs = tool.input_schema.get("required")
            if tool.read_only and not needs:
                try:
                    said = str(self.call(self.robin, name))
                except mcp.RpcError:
                    continue
                ran += 1
                for text in ("Ring fitting", "345.67", mark_note):
                    self.assertNotIn(text, said, name)
        self.assertGreater(ran, 20)

    def test_moving_the_stay_tells_nothing_of_the_rest(self):
        said = self.call(self.robin, "update_item", id=self.stay.pk, start=day(41).isoformat(),
                         end=day(44).isoformat())  # fmt: skip
        self.assertEqual(said["warnings"], [])
        self.assertNotIn("Separate week", str(said))

    def test_making_the_stay_private_again_hides_it(self):
        services.save_stay(self.alex, {"visibility": "private"}, self.stay)
        self.assertFalse(access.visible_stays(self.robin).filter(pk=self.stay.pk).exists())

    def test_the_owner_can_set_it_through_the_connector(self):
        made = self.call(self.alex, "add_event", title="Cake", stay_id=self.stay.pk,
                         start=day(12).isoformat(), only_me=True)  # fmt: skip
        self.assertTrue(Event.objects.get(pk=made["id"]).only_me)
        self.assertNotIn("Cake", str(self.call(self.robin, "get_item", id=self.stay.pk)))


class OthersTests(Base):
    """A follower, a co-organiser, a member, a viewer, a stranger and someone
    signed out gain nothing from two others being partners."""

    def setUp(self):
        super().setUp()
        self.open(self.stay, self.trip)
        self.people = {n: make_user(n) for n in ("stranger", "follower", "co", "member", "viewer")}
        follow(self.people["follower"], self.alex, "full")
        group_trip = make_group_trip(
            self.alex, members=[self.people["co"], self.people["member"]],
            viewers=[self.people["viewer"]],
        )  # fmt: skip
        TripMember.objects.filter(trip=group_trip, user=self.people["co"]).update(
            role=TripMember.Role.CO_ORGANISER
        )

    def test_none_of_them_sees_or_changes_it(self):
        for who, user in self.people.items():
            with self.subTest(who):
                self.assertEqual(self.page(user, "stay_detail", self.stay.code).status_code, 404)
                for name, code in (("stay_edit", self.stay.code), ("stay_note", self.stay.code),
                                   ("partner_suggest", self.stay.code),
                                   ("partner_trip", self.trip.code)):  # fmt: skip
                    said = self.post(user, name, code, data=self.stay_data(title="Taken"))
                    self.assertEqual(said.status_code, 404, name)
                with self.assertRaises(mcp.RpcError):
                    self.call(user, "update_item", id=self.stay.pk, title="Taken")
                with self.assertRaises(mcp.RpcError):
                    self.call(user, "get_item", id=self.stay.pk)
                with self.assertRaises(mcp.RpcError):
                    self.call(user, "end_partner", partner_id=self.row.pk)
        self.stay.refresh_from_db()
        self.assertEqual(self.stay.title, "Spring break")

    def test_signed_out(self):
        for name, args in (("partners", []), ("partner_choose", [self.row.pk]),
                           ("partner_trip", [self.trip.code]),
                           ("stay_edit", [self.stay.code])):  # fmt: skip
            said = self.client.get(reverse(f"travel:{name}", args=args))
            self.assertEqual(said.status_code, 302, name)
            self.assertIn("login", said.url)

    def test_a_follower_who_is_also_partner_isnt_counted_twice(self):
        follow(self.robin, self.alex, "location")
        self.assertEqual(access.level_for(self.robin, self.stay), access.Level.FULL)
        self.assertEqual(
            [f.follower for f, _l in access.event_viewers(self.stay)].count(self.robin), 1
        )

    def test_following_stays_separate(self):
        follow(self.robin, self.alex, "location")
        Stay.objects.filter(pk=self.other.pk).update(visibility=Visibility.FRIENDS)
        self.other.refresh_from_db()
        self.assertEqual(access.level_for(self.robin, self.other), access.Level.LOCATION)
        partners.end(self.alex, self.row.pk)
        self.assertEqual(Follow.objects.filter(follower=self.robin).count(), 1)


class EndingTests(Base):
    def setUp(self):
        super().setUp()
        self.open(self.stay, self.trip)
        self.event = self.call(self.robin, "add_event", title="Boat ride", stay_id=self.stay.pk,
                               start=day(12).isoformat())["id"]  # fmt: skip

    def gone(self):
        for name, code in (("stay_detail", self.stay.code), ("stay_edit", self.stay.code),
                           ("partner_trip", self.trip.code)):  # fmt: skip
            self.assertEqual(self.page(self.robin, name, code).status_code, 404, name)
        for tool, args in (("get_item", {"id": self.stay.pk}), ("get_trip", {"id": self.trip.pk}),
                           ("update_item", {"id": self.stay.pk, "title": "x"}),
                           ("update_item", {"kind": "event", "id": self.event, "title": "x"}),
                           ("delete_item", {"kind": "event", "id": self.event}),
                           ("undo_last_change", {})):  # fmt: skip
            with self.assertRaises(mcp.RpcError, msg=tool):
                self.call(self.robin, tool, **args)
        self.assertEqual(self.call(self.robin, "list_changes")["changes"], [])
        # What the partner added remains, and the owner can still undo it.
        self.assertTrue(Event.objects.filter(pk=self.event, stay=self.stay).exists())
        services.undo(self.alex, Change.objects.filter(user=self.robin).latest("pk"))
        self.assertFalse(Event.objects.filter(pk=self.event).exists())

    def test_either_can_end_it_in_one_step(self):
        self.post(self.robin, "partners_do", data={"do": "end", "id": self.row.pk})
        self.assertFalse(Partnership.objects.exists())
        self.gone()

    def test_the_connector_says_first_what_remains(self):
        said = self.call(self.alex, "end_partner", partner_id=self.row.pk, dry_run=True)
        self.assertIn("remains there", said["would"])
        self.call(self.alex, "end_partner", partner_id=self.row.pk)
        self.gone()

    def test_blocking_ends_it(self):
        group.block(self.robin, self.alex)
        self.gone()

    def test_one_item_can_be_stopped(self):
        self.post(self.alex, "partners_do",
                  data={"do": "stop", "item": self.stay.pk, "id": self.row.pk})  # fmt: skip
        self.assertEqual(self.page(self.robin, "stay_detail", self.stay.code).status_code, 404)
        self.assertEqual(self.page(self.robin, "partner_trip", self.trip.code).status_code, 200)

    def test_an_account_that_goes(self):
        self.robin.delete()
        self.assertTrue(Event.objects.filter(pk=self.event).exists())
        self.assertFalse(EditedTogether.objects.exists())


class OneStayTests(Base):
    def setUp(self):
        super().setUp()
        self.open()
        self.theirs = make_stay(
            self.robin.person, self.place, day(11), day(20), notes="My flight is late",
            title="Porto with A", visibility=Visibility.PRIVATE,
        )  # fmt: skip
        make_event(self.robin.person, stay=self.theirs, title="Tile museum",
                   start_date=day(12), end_date=day(12))  # fmt: skip
        make_event(self.robin.person, stay=self.theirs, title="Present", only_me=True,
                   start_date=day(13), end_date=day(13))  # fmt: skip

    def test_offered_only_to_whom_sees_both(self):
        self.assertEqual(partners.doubles(self.alex), [])  # Robin's is private
        self.assertEqual(
            [(a.pk, b.pk) for _r, a, b in partners.doubles(self.robin)],
            [(self.theirs.pk, self.stay.pk)],
        )

    def test_nothing_goes_without_both(self):
        merge = partners.suggest_one(self.robin, self.row, self.stay.pk, self.theirs.pk)
        with self.assertRaises(services.ServiceError):
            partners.agree_one(self.robin, merge.pk)
        self.assertEqual(Stay.objects.filter(pk=self.theirs.pk).count(), 1)
        partners.decline_one(self.alex, merge.pk)
        self.assertFalse(OneStay.objects.exists())

    def test_agreed(self):
        merge = partners.suggest_one(self.robin, self.row, self.stay.pk, self.theirs.pk)
        self.post(self.alex, "partners_do", data={"do": "agree", "id": merge.pk})
        self.assertFalse(Stay.objects.filter(pk=self.theirs.pk).exists())
        self.assertEqual([e.title for e in self.stay.events.all()], ["Tile museum"])
        own = Event.objects.get(title="Present")
        self.assertEqual((own.stay, own.person), (None, self.robin.person))
        self.assertNotIn(own, access.visible_events(self.alex))
        self.assertEqual(OwnNote.objects.get(user=self.robin).text, "My flight is late")
        self.assertIn(self.robin.person, self.stay.companions.all())
        gone = Change.objects.filter(user=self.robin, kind="stay", action="delete").latest("pk")
        services.undo(self.robin, gone)
        self.assertTrue(Stay.objects.filter(person=self.robin.person).exists())


class PageTests(Base):
    def test_an_assistant_opens_files_only_with_the_bookings_permission(self):
        """The privacy page says so."""
        for tool in ("get_booking_document", "get_expense_receipt"):
            self.assertEqual(mcp.TOOLS[tool].scope, mcp.BUDGET)
            said = mcp.handle(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool}},
                self.alex,
                {"read", "write"},
            )
            self.assertIn("error", said)

    def test_the_pages_open(self):
        self.open(self.stay, self.trip)
        for user, name, args in (
            (self.alex, "partners", []),
            (self.robin, "partners", []),
            (self.alex, "partner_choose", [self.row.pk]),
            (self.alex, "trip_detail", [self.trip.code]),
            (self.robin, "partner_trip", [self.trip.code]),
            (self.robin, "stay_edit", [self.stay.code]),
        ):  # fmt: skip
            self.assertEqual(self.page(user, name, *args).status_code, 200, name)

    def test_the_download_has_ones_own_side(self):
        self.open()
        self.call(self.robin, "update_item", id=self.stay.pk, title="Changed")
        partners.set_note(self.robin, self.stay, "Just mine")
        from travel import account_data

        mine, theirs = account_data.export(self.robin), account_data.export(self.alex)
        self.assertEqual(mine["travel_partners"]["just_for_me_notes"][0]["text"], "Just mine")
        self.assertNotIn("Just mine", str(theirs))
        self.assertNotIn("private", str(mine["travel_partners"]))

    def test_overlaps_are_told_again_only_by_following(self):
        self.open()
        self.assertEqual(self.call(self.robin, "list_overlaps")["overlaps"], [])
