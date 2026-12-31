"""Travelling with friends: places been together, tips and questions, and the
city someone shows they're in. Mostly: who may see what."""

import re
from datetime import timedelta
from unittest import mock
from urllib.parse import quote

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import (
    account_data,
    follow_link,
    history,
    mcp,
    notes,
    notify,
    now,
    seasons,
    tips,
    together,
    whereabouts,
)
from travel.models import Follow, Stay
from travel.models_group import Block
from travel.models_social import CurrentPlace, NoteRecipient, Tip, TipRequest, TravelNote

from . import pages
from .factories import (
    follow,
    full_menu,
    make_booking,
    make_contact,
    make_group_trip,
    make_place,
    make_stay,
    make_stop,
    make_user,
)


class Base(TestCase):
    def setUp(self):
        self.jody, self.lian, self.sam = make_user("jody"), make_user("lian"), make_user("sam")
        for user in (self.jody, self.lian, self.sam):
            user.email = f"{user.username}@example.com"
            user.save()
        self.today = timezone.localdate()
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        self.fes = make_place("Fes", 34.03, -5.0, "MA")

    def ago(self, days):
        return self.today - timedelta(days)


class TogetherTests(Base):
    def test_stays_with_companions_and_group_trips_count_once_started(self):
        mum = make_contact(self.jody, "Mum")
        stay = make_stay(self.jody.person, self.lisbon, self.ago(400), self.ago(390))
        stay.companions.add(mum, self.lian.person)
        later = make_stay(self.jody.person, self.fes, self.today + timedelta(9), self.ago(-20))
        later.companions.add(mum)  # hasn't started
        make_stay(
            self.jody.person, make_place("Oslo", 59.9, 10.7, "NO"), self.ago(50), self.ago(40)
        )
        trip = make_group_trip(self.jody, "Morocco", members=[self.lian, self.sam])
        make_stop(trip, self.fes, self.ago(200), self.ago(195))
        only_sam = make_stop(
            trip, make_place("Rabat", 34, -6.8, "MA"), self.ago(194), self.ago(190)
        )
        only_sam.people.add(trip.members.get(user=self.sam))  # jody didn't go
        make_stop(trip, self.lisbon, self.today + timedelta(30), self.today + timedelta(33))

        data = together.together(self.jody)
        self.assertEqual([p["name"] for p in data["places"]], ["Fes", "Lisbon"])
        fes, lisbon = data["places"]
        self.assertEqual(fes["times"], [{"year": self.ago(200).year, "label": "Morocco"}])
        people = {p["name"]: p for p in data["people"]}
        self.assertEqual(set(people), {"Mum", "lian", "sam"})
        self.assertEqual((people["lian"]["places"], people["lian"]["codes"]), (2, ["MA", "PT"]))
        self.assertEqual(people["Mum"]["username"], None)
        self.assertEqual(len(lisbon["people"]), 2)
        self.assertEqual(data["countries"], ["MA", "PT"])

    def test_someone_elses_stay_naming_me_counts_only_if_i_may_see_who_they_were_with(self):
        stay = make_stay(
            self.lian.person, self.lisbon, self.ago(30), self.ago(20), visibility="friends"
        )
        stay.companions.add(self.jody.person)
        self.assertEqual(together.together(self.jody)["places"], [])
        f = follow(self.jody, self.lian, level="location")
        self.assertEqual(together.together(self.jody)["places"], [])
        f.level = "details"
        f.save()
        self.assertEqual([p["name"] for p in together.together(self.jody)["people"]], ["lian"])

    def test_the_page(self):
        self.client.force_login(self.jody)
        props = pages.props(self.client, reverse("travel:history_together"))
        self.assertEqual((props["places"], props["people"]), ([], []))
        tabs = pages.page(self.client, reverse("travel:history_together"))["shared"]["nav"]["tabs"]
        self.assertEqual([t["label"] for t in tabs], ["You", "Together", "Friends"])


class TipTests(Base):
    def setUp(self):
        super().setUp()
        history.set_countries(self.lian, ["PT", "JP"])
        history.set_sharing(self.lian, True)
        follow(self.jody, self.lian)

    def test_asking_needs_a_shared_list_with_that_country_on_it(self):
        with self.assertRaises(tips.TipError):
            tips.ask(self.jody, self.lian, "MA", "Where to eat?")  # lian hasn't been
        with self.assertRaises(tips.TipError):
            tips.ask(self.sam, self.lian, "PT", "Where to eat?")  # sam doesn't follow
        with self.assertRaises(tips.TipError):
            tips.ask(self.lian, self.jody, "PT", "Where to eat?")  # one way
        with self.assertRaises(tips.TipError):
            tips.ask(self.jody, self.lian, "PT", "   ")
        req = tips.ask(self.jody, self.lian, "pt", "Where to eat in Lisbon?", "Lisbon")
        self.assertEqual(list(tips.inbox(self.lian)), [req])
        with self.assertRaises(tips.TipError):
            tips.ask(self.jody, self.lian, "PT", "And again?")  # one waiting at a time
        history.set_sharing(self.lian, False)
        with self.assertRaises(tips.TipError):
            tips.ask(self.jody, self.lian, "JP", "Tokyo?")

    def test_blocked_people_cannot_ask_or_read(self):
        tips.add_tip(self.lian, "PT", "Time Out Market")
        self.assertEqual(tips.visible(self.jody).count(), 1)
        Block.objects.create(blocker=self.lian, blocked=self.jody)
        self.assertEqual(tips.visible(self.jody).count(), 0)
        self.assertEqual(tips.friends_been(self.jody), [])
        with self.assertRaises(tips.TipError):
            tips.ask(self.jody, self.lian, "PT", "Where to eat?")

    def test_an_answer_goes_to_whoever_asked_and_to_those_who_see_the_list(self):
        req = tips.ask(self.jody, self.lian, "PT", "Where to eat?")
        with self.assertRaises(tips.TipError):
            tips.add_tip(self.sam, title="Mine", request=req)  # not asked
        tip = tips.add_tip(
            self.lian, title="Taberna da Rua das Flores", body="Go early.", kind="eat", request=req
        )
        req.refresh_from_db()
        self.assertEqual((tip.country, req.status), ("PT", "answered"))
        self.assertEqual(list(tips.inbox(self.lian)), [])
        self.assertEqual(list(tips.visible(self.jody)), [tip])
        self.assertEqual(list(tips.visible(self.sam)), [])
        history.set_sharing(self.lian, False)
        self.assertEqual(list(tips.visible(self.jody)), [tip])  # it was written for jody
        other = tips.add_tip(self.lian, "JP", "Golden Gai")
        self.assertNotIn(other, tips.visible(self.jody))
        self.assertEqual(set(tips.visible(self.lian)), {tip, other})

    def test_what_a_tip_must_have(self):
        for kw in [
            {"country": "ZZ", "title": "x"},
            {"country": "PT", "title": " "},
            {"country": "PT", "title": "x", "kind": "nonsense"},
            {"country": "PT", "title": "x", "link": "javascript:alert(1)"},
        ]:
            with self.assertRaises(tips.TipError):
                tips.add_tip(self.lian, **kw)
        tip = tips.add_tip(self.lian, "PT", "Pastéis de Belém", link="https://example.com")
        self.assertFalse(tips.delete_tip(self.jody, tip.pk))
        self.assertEqual(
            tips.edit_tip(self.lian, tip.pk, body="Worth the queue.").body[:5], "Worth"
        )
        self.assertTrue(tips.delete_tip(self.lian, tip.pk))

    def test_friends_and_tips_feed_where_next(self):
        seasons.load_starter()
        dest = seasons.all_destinations()[0]
        start = self.today.replace(day=1) + timedelta(days=62)
        history.set_countries(self.lian, [dest.country])
        tips.add_tip(self.lian, dest.country, "A good bakery")

        def row(user):
            places = seasons.suggest(user, start, start + timedelta(13), limit=20, tags=[])
            return next((p for p in places["places"] if p["id"] == dest.pk), None)

        plain, known = row(self.sam), row(self.jody)
        if plain is None:  # a month to avoid there: nothing to compare
            return
        self.assertEqual((plain["friends"], plain["tips"]), ([], 0))
        self.assertEqual((known["friends"], known["tips"]), (["lian"], 1))
        self.assertAlmostEqual(known["points"] - plain["points"], 0.7, places=2)
        self.assertIn("lian has been: ask for tips", known["reasons"])

    def test_the_page_and_its_actions(self):
        url = reverse("travel:history_friends")
        self.client.force_login(self.jody)
        props = pages.props(self.client, url)
        self.assertEqual(
            [(f["username"], f["codes"]) for f in props["friends"]], [("lian", ["JP", "PT"])]
        )
        self.client.post(
            url, {"do": "ask", "username": "lian", "country": "PT", "message": "Where to eat?"}
        )
        self.assertEqual([m.to for m in mail.outbox], [["lian@example.com"]])
        self.assertIn("Where to eat?", mail.outbox[0].body)
        self.client.post(url, {"do": "ask", "username": "sam", "country": "PT", "message": "Hi"})
        self.assertEqual(TipRequest.objects.count(), 1)
        req = TipRequest.objects.get()

        self.client.force_login(self.lian)
        page = pages.page(self.client, url)
        self.assertEqual([q["message"] for q in page["props"]["inbox"]], ["Where to eat?"])
        badge = next(i for i in page["shared"]["nav"]["items"] if i["key"] == "history")
        self.assertEqual(badge["count"], 1)
        self.client.post(
            url, {"do": "tip", "request": req.pk, "title": "Cervejaria Ramiro", "kind": "eat"}
        )
        self.assertEqual(mail.outbox[-1].to, ["jody@example.com"])
        self.assertIn("Cervejaria Ramiro", mail.outbox[-1].body)

        self.client.force_login(self.jody)
        props = pages.props(self.client, url)
        self.assertEqual([t["title"] for t in props["tips"]], ["Cervejaria Ramiro"])
        self.assertEqual(props["sent"][0]["status"], "answered")
        self.client.post(url, {"do": "tip_delete", "id": Tip.objects.get().pk})  # not jody's
        self.assertEqual(Tip.objects.count(), 1)
        self.assertEqual(self.client.post(url, {"do": "nonsense"}).status_code, 404)

    def test_export_and_account_deletion(self):
        req = tips.ask(self.jody, self.lian, "PT", "Where to eat?")
        tips.add_tip(self.lian, title="Ramiro", request=req)
        data = account_data.export(self.lian)
        self.assertEqual([t["title"] for t in data["tips"]], ["Ramiro"])
        self.assertEqual(data["questions_received"][0]["from"], "jody")
        self.assertEqual(account_data.export(self.jody)["questions_asked"][0]["to"], "lian")
        account_data.delete_account(self.lian)
        self.assertFalse(Tip.objects.exists() or TipRequest.objects.exists())


class NowTests(Base):
    def setUp(self):
        super().setUp()
        self.follow = follow(self.jody, self.lian, level="location")

    def test_off_until_switched_on(self):
        make_stay(self.lian.person, self.lisbon, self.ago(2), self.ago(-5), visibility="friends")
        self.assertEqual(now.friends(self.jody), [])
        self.assertIsNone(now.mine(self.lian))

    def test_a_city_set_by_hand_shows_rounded_and_runs_out(self):
        now.set_city(self.lian, self.lisbon, days=3, note="coffee?")
        (row,) = now.friends(self.jody)
        self.assertEqual((row["city"], row["source"], row["note"]), ("Lisbon", "set", "coffee?"))
        self.assertEqual((row["lat"], row["lng"]), (38.7, -9.1))
        self.assertEqual(row["until"], (self.today + timedelta(2)).isoformat())
        self.assertEqual(now.friends(self.jody, self.today + timedelta(3)), [])
        self.assertEqual(now.friends(self.sam), [])  # doesn't follow
        self.assertEqual(now.friends(self.lian), [])  # one way
        with self.assertRaises(now.NowError):
            now.set_city(self.lian, self.lisbon, days=99)

    def test_busy_followers_and_blocked_people_see_nothing(self):
        now.set_city(self.lian, self.lisbon)
        self.assertEqual(now.audience(self.lian), 1)
        self.follow.level = "busy"
        self.follow.save()
        self.assertEqual((now.friends(self.jody), now.audience(self.lian)), ([], 0))
        self.follow.level = "full"
        self.follow.save()
        Block.objects.create(blocker=self.lian, blocked=self.jody)
        self.assertEqual(now.friends(self.jody), [])

    def test_from_plans_shows_a_stay_only_to_those_who_may_see_it(self):
        home = make_place("Cape Town", -33.9, 18.4, "ZA")
        self.lian.profile.home_base = home
        self.lian.profile.save()
        now.from_plans(self.lian)
        self.assertEqual(now.friends(self.jody)[0]["source"], "home")
        stay = make_stay(self.lian.person, self.lisbon, self.ago(2), self.ago(-5))  # private
        self.assertEqual(now.friends(self.jody), [])  # away, and not for jody to know where
        self.assertEqual(now.mine(self.lian)["city"], "Lisbon")
        Stay.objects.filter(pk=stay.pk).update(visibility="friends")
        (row,) = now.friends(self.jody)
        self.assertEqual((row["city"], row["source"]), ("Lisbon", "stay"))
        Stay.objects.filter(pk=stay.pk).update(status="tentative")
        self.assertEqual(now.friends(self.jody)[0]["source"], "home")
        now.turn_off(self.lian)
        self.assertEqual(now.friends(self.jody), [])

    def test_a_position_becomes_a_city_and_is_not_kept(self):
        place = now.locate("38.7361", "-9.1427")  # a street in Lisbon
        self.assertEqual((place.city, place.country), ("Lisbon", "PT"))
        self.assertEqual((place.lat, place.lng), (38.7, -9.1))
        self.assertEqual(now.locate(38.74, -9.11).pk, place.pk)
        reply = mock.Mock()
        reply.json.return_value = {
            "features": [{"properties": {"city": "Nuuk", "countrycode": "gl", "name": "A road"}}]
        }
        with mock.patch("travel.now.requests.get", return_value=reply) as get:
            far = now.locate(64.1814, -51.6941)
        self.assertEqual((far.city, far.country, far.lat), ("Nuuk", "GL", 64.2))
        self.assertEqual(get.call_args.kwargs["params"]["lat"], 64.2)  # rounded before it leaves
        for bad in [("x", 1), (95, 0)]:
            with self.assertRaises(now.NowError):
                now.locate(*bad)

    def test_the_page_and_its_actions(self):
        url = reverse("travel:history_now")
        self.client.force_login(self.lian)
        props = pages.props(self.client, url)
        self.assertEqual(
            (props["me"]["mode"], props["me"]["spot"], props["audience"]), ("off", None, 1)
        )
        self.client.post(url, {"do": "city", "now-place_id": self.lisbon.pk, "days": "5"})
        self.assertEqual(pages.props(self.client, url)["me"]["spot"]["city"], "Lisbon")
        self.assertEqual(self.client.post(url, {"do": "city"}).status_code, 422)
        self.client.post(url, {"do": "locate", "lat": "34.03", "lng": "-5.0"})
        self.assertEqual(CurrentPlace.objects.get(user=self.lian).place.city, "Fes")
        self.client.force_login(self.jody)
        self.assertEqual([f["city"] for f in pages.props(self.client, url)["friends"]], ["Fes"])
        self.client.force_login(self.lian)
        self.client.post(url, {"do": "off"})
        self.assertEqual(pages.props(self.client, url)["me"]["mode"], "off")
        self.assertEqual(account_data.export(self.lian)["current_city"], {"shown": "off"})


class ConnectorTests(Base):
    def setUp(self):
        super().setUp()
        history.set_countries(self.lian, ["PT"])
        history.set_sharing(self.lian, True)
        follow(self.jody, self.lian, level="location")

    def call(self, user, name, scopes=("read", "write"), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            user,
            set(scopes),
        )
        if "error" in reply:
            return reply["error"]
        result = reply["result"]
        if result.get("isError"):
            return {"error": result}
        return result["structuredContent"]

    def failed(self, reply) -> bool:
        return bool(reply.get("code") or reply.get("error") or reply.get("errors"))

    def test_ask_answer_edit_and_remove(self):
        ask = {"username": "lian", "country": "Portugal", "message": "Where to eat?"}
        self.assertTrue(self.call(self.jody, "ask_for_tips", dry_run=True, **ask)["dry_run"])
        self.assertEqual((TipRequest.objects.count(), mail.outbox), (0, []))
        self.assertTrue(self.failed(self.call(self.jody, "ask_for_tips", scopes=("read",), **ask)))
        asked = self.call(self.jody, "ask_for_tips", **ask)["asked"]
        self.assertEqual(len(mail.outbox), 1)
        self.assertTrue(self.failed(self.call(self.sam, "ask_for_tips", **ask)))
        waiting = self.call(self.lian, "get_tips", scopes=("read",))["questions_for_you"]
        self.assertEqual([q["request_id"] for q in waiting], [asked["request_id"]])
        tip = self.call(
            self.lian, "save_tip", request_id=asked["request_id"], title="Ramiro", kind="eat"
        )["tip"]
        self.assertEqual((tip["country"], mail.outbox[-1].to), ("Portugal", ["jody@example.com"]))
        self.call(self.lian, "save_tip", tip_id=tip["tip_id"], text="Book ahead.")
        got = self.call(self.jody, "get_tips", country="PT")
        self.assertEqual(
            [(t["title"], t["text"]) for t in got["tips"]], [("Ramiro", "Book ahead.")]
        )
        self.assertEqual(got["friends_who_have_been"][0]["username"], "lian")
        self.assertEqual(got["questions_you_asked"][0]["answers"][0]["title"], "Ramiro")
        self.assertTrue(self.failed(self.call(self.jody, "remove_tip", tip_id=tip["tip_id"])))
        self.call(self.lian, "remove_tip", tip_id=tip["tip_id"])
        self.assertFalse(Tip.objects.exists())
        own = self.call(self.jody, "save_tip", country="Morocco", title="Riad Laaroussa")
        self.assertEqual(own["tip"]["kind"], "do")

    def test_declining_and_withdrawing(self):
        first = tips.ask(self.jody, self.lian, "PT", "Where to eat?")
        self.assertTrue(self.failed(self.call(self.sam, "close_tip_request", request_id=first.pk)))
        self.assertEqual(
            self.call(self.lian, "close_tip_request", request_id=first.pk)["now"],
            "declined: nothing to add",
        )
        second = tips.ask(self.jody, self.lian, "PT", "And to stay?")
        self.call(self.jody, "close_tip_request", request_id=second.pk)
        self.assertFalse(TipRequest.objects.filter(pk=second.pk).exists())

    def test_current_city(self):
        out = self.call(self.lian, "set_current_city", city="Lisbon", days=2, dry_run=True)
        self.assertEqual(out["you"]["showing"]["city"], "Lisbon")
        self.assertEqual(self.call(self.jody, "friends_now", scopes=("read",))["friends"], [])
        self.call(self.lian, "set_current_city", city="Lisbon", note="coffee?")
        (friend,) = self.call(self.jody, "friends_now", scopes=("read",))["friends"]
        self.assertEqual((friend["city"], friend["note"]), ("Lisbon", "coffee?"))
        self.assertNotIn("lat", friend)
        self.call(self.lian, "set_current_city", show="off")
        self.assertEqual(self.call(self.jody, "friends_now")["friends"], [])
        self.assertTrue(self.failed(self.call(self.lian, "set_current_city", show="everywhere")))

    def test_travelled_together(self):
        stay = make_stay(self.jody.person, self.lisbon, self.ago(30), self.ago(20))
        stay.companions.add(self.lian.person)
        out = self.call(self.jody, "get_travelled_together", scopes=("read",))
        self.assertEqual(out["places"][0]["with"], ["lian"])
        self.assertEqual(out["people"][0]["countries"], ["Portugal"])


class TravelNoteTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.jody)
        self.url = reverse("travel:history_now")

    def mum(self, yes=True):
        person = notes.add(self.jody, "Mum", "Mum@Example.com")
        return notes.answer(person, True) if yes else person

    def flight(self, minutes_ago=5, **kw):
        kw.setdefault("destination", "Osaka")
        return make_booking(
            self.jody,
            title="BR 178",
            origin="Taipei",
            starts_at=timezone.now() - timedelta(minutes=minutes_ago),
            start_tz="Asia/Taipei",
            ends_at=timezone.now() + timedelta(hours=3),
            end_tz="Asia/Tokyo",
            reference="SECRET1",
            seat="34A",
            cost=420,
            **kw,
        )

    def test_someone_is_asked_once_and_hears_nothing_until_they_say_yes(self):
        self.client.post(self.url, {"do": "note_add", "name": "Mum", "email": "mum@example.com"})
        person = NoteRecipient.objects.get()
        self.assertEqual((person.owner, person.status), (self.jody, "asked"))
        self.assertEqual([m.to for m in mail.outbox], [["mum@example.com"]])
        # The link in the email, whichever second it was signed in.
        start = reverse("travel:travel_notes_answer", args=["x"]).rsplit("x/", 1)[0]
        sent = mail.outbox[0].body.split(start, 1)[1].split("/", 1)[0]
        self.assertEqual(notes.from_token(sent), person)
        link = reverse("travel:travel_notes_answer", args=[sent])
        self.flight()
        self.assertEqual(list(notes.due()), [])  # nobody has said yes
        with self.assertRaises(notes.NoteError):
            notes.send_arrived(self.jody, "Osaka")
        self.client.logout()  # they have no account
        self.assertEqual(pages.props(self.client, link)["status"], "asked")
        self.client.post(link, {"do": "yes"})
        person.refresh_from_db()
        self.assertEqual(person.status, "yes")
        self.assertEqual(len(notes.due()), 1)
        self.client.post(link, {"do": "stop"})
        self.assertEqual(list(notes.due()), [])
        self.assertEqual(self.client.get(link.replace(link[-8:-1], "tampered")).status_code, 404)

    def test_who_can_be_added(self):
        self.mum()
        for name, email in (
            ("", "a@example.com"),
            ("Dad", "not-an-address"),
            ("Me", "JODY@example.com"),
            ("Mum again", "mum@example.com"),
        ):
            with self.assertRaises(notes.NoteError):
                notes.add(self.jody, name, email)
        for i in range(notes.MOST - 1):
            notes.add(self.jody, f"P{i}", f"p{i}@example.com")
        with self.assertRaises(notes.NoteError):
            notes.add(self.jody, "One more", "more@example.com")
        notes.add(self.lian, "Mum", "mum@example.com")  # lists are each person's own

    def test_setting_off_goes_once_with_booked_times_and_nothing_private(self):
        self.mum()
        notes.add(self.jody, "Not yet", "later@example.com")
        booking = self.flight()
        self.flight(minutes_ago=-30)  # hasn't left
        self.flight(minutes_ago=60 * 5)  # too long ago to announce
        make_booking(self.jody, kind="lodging", starts_at=timezone.now(), start_tz="UTC")
        self.assertEqual(list(notes.due()), [booking])
        mail.outbox.clear()
        note = notes.send_leaving(booking)
        self.assertEqual((note.sent_to, note.text), (1, "jody is setting off for Osaka"))
        (message,) = mail.outbox
        self.assertEqual(message.to, ["mum@example.com"])
        self.assertIn("From Taipei to Osaka", message.body)
        self.assertIn("(Taipei time)", message.body)
        self.assertIn("(Tokyo time)", message.body)
        self.assertIn("times that were booked", message.body)
        self.assertIn("List-Unsubscribe", message.extra_headers)
        # Links aside: the one to stop the notes holds a random token, which
        # can happen to spell any of these.
        said = re.sub(r"https?://\S+", "", message.body)
        for private in ("SECRET1", "34A", "420"):
            self.assertNotIn(private, said)
        self.assertEqual(list(notes.due()), [])
        self.assertIsNone(notes.send_leaving(booking))
        self.assertEqual(len(mail.outbox), 1)

    def test_no_note_when_switched_off(self):
        self.mum()
        self.flight()
        self.client.post(self.url, {"do": "note_auto", "on": "0"})
        self.assertEqual(list(notes.due()), [])
        self.client.post(self.url, {"do": "note_auto", "on": "1"})
        self.assertEqual(len(notes.due()), 1)

    def test_arrived_is_said_by_the_traveller_and_not_twice_in_a_row(self):
        self.mum()
        notes.send_leaving(self.flight())
        props = pages.props(self.client, self.url)["notes"]
        self.assertEqual(props["city"], "Osaka")
        self.assertEqual([p["status"] for p in props["people"]], ["yes"])
        mail.outbox.clear()
        self.client.post(self.url, {"do": "note_arrived", "city": "Osaka"})
        self.assertIn("jody has arrived in Osaka", mail.outbox[0].subject)
        self.client.post(self.url, {"do": "note_arrived", "city": "Osaka"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(TravelNote.objects.filter(kind="arrived").count(), 1)

    def test_removing_someone(self):
        person = self.mum()
        other = notes.add(self.lian, "Dad", "dad@example.com")
        self.client.post(self.url, {"do": "note_remove", "person": other.pk})  # not jody's
        self.client.post(self.url, {"do": "note_remove", "person": person.pk})
        self.assertEqual(list(NoteRecipient.objects.all()), [other])

    def test_day_before_email(self):
        from travel import agent
        from travel.models import PlaceBrief

        tomorrow = self.today + timedelta(1)
        stay = make_stay(self.jody.person, self.fes, tomorrow, tomorrow + timedelta(4))
        make_stay(self.jody.person, self.lisbon, tomorrow, tomorrow, status="tentative")
        make_stay(self.lian.person, self.fes, self.today + timedelta(2), self.ago(-5))
        self.assertEqual(notes.tomorrow(), [stay])
        self.assertFalse(notes.send_day_before(stay))  # nothing to say
        self.assertEqual(len(mail.outbox), 0)
        agent.save_brief(
            "MA",
            "",
            "Morocco uses the dirham, which you can only get inside the country. " * 2,
            "",
            [{"title": "Visit Morocco", "url": "https://example.com/ma"}],
            PlaceBrief.By.AGENT,
        )
        make_booking(
            self.jody,
            title="TP 1442",
            origin="Lisbon",
            destination="Fes",
            starts_at=timezone.now() + timedelta(days=1),
            start_tz="UTC",
        )
        self.assertTrue(notes.send_day_before(stay))
        (message,) = mail.outbox
        self.assertEqual(message.to, ["jody@example.com"])
        self.assertIn("Tomorrow: Fes", message.subject)
        self.assertIn("TP 1442", message.body)
        self.assertIn("dirham", message.body)
        self.assertEqual(notes.tomorrow(), [])
        self.assertFalse(notes.send_day_before(stay))
        # The link in it switches it off, for the next stay too.
        link = message.body.split("Stop these emails: ")[1].split()[0]
        self.client.post(link[link.index("/notifications/") :])
        TravelNote.objects.all().delete()
        self.assertEqual(notes.tomorrow(), [])

    def test_home_is_not_a_trip(self):
        self.jody.profile.home_base = self.lisbon
        self.jody.profile.save()
        make_stay(self.jody.person, self.lisbon, self.today + timedelta(1), self.ago(-9))
        self.assertEqual(notes.tomorrow(), [])

    def test_connector(self):
        def call(name, **arguments):
            scopes = {"read", "write"}
            request = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
            return mcp.handle(request, self.jody, scopes)["result"]["structuredContent"]

        tried = call("save_travel_notes", add_name="Mum", add_email="mum@example.com", dry_run=True)
        self.assertTrue(tried["dry_run"])
        self.assertEqual((NoteRecipient.objects.count(), len(mail.outbox)), (0, 0))
        made = call("save_travel_notes", add_name="Mum", add_email="mum@example.com")
        self.assertEqual([p["status"] for p in made["people"]], ["asked"])
        self.assertEqual(len(mail.outbox), 1)
        notes.answer(NoteRecipient.objects.get(), True)
        self.assertEqual(call("say_arrived", city="Fes", dry_run=True)["would_tell"], ["Mum"])
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(call("say_arrived", city="Fes")["to"], 1)
        got = call("get_travel_notes")
        self.assertEqual(got["recent"][0]["text"], "jody has arrived in Fes")
        off = call(
            "save_travel_notes", note_when_setting_off=False, remove_id=got["people"][0]["id"]
        )
        self.assertEqual((off["people"], off["note_when_setting_off"]), ([], False))

    def test_export_has_the_people_and_the_notes(self):
        self.mum()
        notes.send_arrived(self.jody, "Fes")
        data = account_data.export(self.jody)
        self.assertEqual(data["travel_note_people"][0]["email"], "mum@example.com")
        self.assertEqual(data["travel_notes_sent"][0]["text"], "jody has arrived in Fes")


class WhereaboutsTests(Base):
    """Emails about where friends are: only what a follower already sees."""

    def setUp(self):
        super().setUp()
        self.follow = follow(self.jody, self.lian, level="location")
        self.madrid = make_place("Madrid", 40.42, -3.7, "ES")
        self.tokyo = make_place("Tokyo", 35.68, 139.69, "JP")
        now.set_city(self.lian, self.lisbon)
        whereabouts.send()  # Lisbon is told; from here a move is news
        mail.outbox.clear()

    def subjects(self):
        return sorted(m.subject.split("] ")[-1] for m in mail.outbox)

    def test_a_follower_hears_of_a_new_country_once(self):
        now.set_city(self.lian, self.tokyo, note="till the 30th")
        self.assertEqual(whereabouts.send(), 1)
        self.assertEqual(whereabouts.send(), 0)
        (message,) = mail.outbox
        self.assertEqual(message.to, ["jody@example.com"])
        self.assertIn("lian is in Japan", message.subject)
        self.assertIn("Tokyo", message.body)
        self.assertIn("till the 30th", message.body)
        # Another city in the same country is not news.
        now.set_city(self.lian, make_place("Osaka", 34.69, 135.5, "JP"))
        self.assertEqual(whereabouts.send(), 0)

    def test_what_is_there_at_first_is_noted_not_announced(self):
        CurrentPlace.objects.filter(user=self.lian).update(told_country=None)
        now.set_city(self.sam, self.tokyo)
        CurrentPlace.objects.filter(user=self.sam).update(told_country=None)
        self.assertEqual(whereabouts.send(), 0)
        self.assertEqual(CurrentPlace.objects.get(user=self.sam).told_country, "JP")

    def test_same_country_and_near(self):
        now.set_city(self.jody, self.lisbon)
        whereabouts.send()
        mail.outbox.clear()
        now.set_city(self.lian, self.madrid)  # about 500 km from Lisbon: another country, not near
        whereabouts.send()
        self.assertEqual(self.subjects(), ["lian is in Spain"])
        mail.outbox.clear()
        now.set_city(self.lian, make_place("Badajoz", 38.88, -6.97, "ES"))
        now.set_city(self.lian, make_place("Porto", 41.15, -8.61, "PT"))
        whereabouts.send()
        self.assertEqual(self.subjects(), ["lian is in Portugal too"])

    def test_near_across_a_border(self):
        now.set_city(self.jody, self.lisbon)
        whereabouts.send()
        now.set_city(self.lian, self.tokyo)
        whereabouts.send()
        mail.outbox.clear()
        now.set_city(self.lian, make_place("Badajoz", 38.88, -6.97, "ES"))
        whereabouts.send()
        self.assertEqual(self.subjects(), ["lian is near you, in Spain"])

    def test_the_one_who_moves_hears_who_is_there(self):
        follow(self.lian, self.sam, level="location")
        now.set_city(self.sam, self.tokyo)
        whereabouts.send()
        mail.outbox.clear()
        now.set_city(self.lian, self.tokyo)
        whereabouts.send()
        mine = [m for m in mail.outbox if m.to == ["lian@example.com"]]
        self.assertEqual(len(mine), 1)
        self.assertIn("1 friend is near you in Japan", mine[0].subject)
        self.assertIn("sam is in Tokyo", mine[0].body)

    def test_nothing_to_people_who_may_not_see_it_or_said_no(self):
        self.follow.level = "busy"
        self.follow.save()
        now.set_city(self.lian, self.tokyo)
        self.assertEqual(whereabouts.send(), 0)
        self.follow.level = "location"
        self.follow.save()
        Block.objects.create(blocker=self.lian, blocked=self.jody)
        now.set_city(self.lian, self.madrid)
        self.assertEqual(whereabouts.send(), 0)
        Block.objects.all().delete()
        profile = self.jody.profile
        profile.friend_country_emails = False
        profile.save()
        now.set_city(self.lian, self.tokyo)
        self.assertEqual(whereabouts.send(), 0)

    def test_coming_home_tells_nobody_and_a_stay_only_those_who_see_it(self):
        profile = self.lian.profile
        profile.home_base = self.lisbon
        profile.save()
        now.from_plans(self.lian)
        whereabouts.send()
        mail.outbox.clear()
        stay = make_stay(
            self.lian.person, self.tokyo, self.ago(1), self.ago(-5), visibility="private"
        )
        self.assertEqual(whereabouts.send(), 0)  # jody may not know where
        self.assertEqual(CurrentPlace.objects.get(user=self.lian).told_country, "JP")
        stay.delete()
        self.assertEqual(whereabouts.send(), 0)  # home again

    def test_the_link_in_the_email_stops_them(self):
        token = notify.unsubscribe_token(self.jody, "friends")
        self.client.post(reverse("travel:unsubscribe", args=[token]))
        self.jody.profile.refresh_from_db()
        self.assertFalse(self.jody.profile.friend_country_emails)
        self.assertFalse(self.jody.profile.friend_near_emails)

    def test_switches_on_the_page(self):
        self.client.force_login(self.jody)
        url = reverse("travel:history_now")
        self.client.post(url, {"do": "friend_near", "on": "0"})
        self.assertEqual(pages.props(self.client, url)["tell_me"], {"country": True, "near": False})


class FollowLinkTests(Base):
    """A follow link: anyone who has it can ask; the owner still approves."""

    def setUp(self):
        super().setUp()
        self.token = follow_link.link(self.jody)
        self.url = reverse("travel:follow_join", args=[self.token])

    def test_made_once_and_turned_off(self):
        self.assertEqual(follow_link.link(self.jody), self.token)
        self.client.force_login(self.jody)
        self.assertIn(self.token, pages.props(self.client, reverse("travel:people"))["link"])
        self.client.post(reverse("travel:follow_link_set"), {"do": "off"})
        self.assertIsNone(follow_link.owner(self.token))
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.jody.profile.refresh_from_db()
        self.assertNotEqual(follow_link.link(self.jody), self.token)

    def test_a_guest_sees_a_name_only_and_is_sent_to_sign_in(self):
        page = pages.props(self.client, self.url)
        self.assertEqual(set(page["who"]), {"name", "colour"})
        self.assertIn(quote(self.url, safe=""), page["guest"]["signup"])
        answer = self.client.post(self.url)
        self.assertIn(reverse("account_login"), answer["Location"])
        self.assertFalse(Follow.objects.exists())

    @override_settings(SIGNUP_MODE="invite")
    def test_the_link_opens_signup_while_it_is_by_invitation(self):
        signup = reverse("account_signup")
        self.assertNotContains(self.client.get(signup), 'name="password1"')
        self.client.get(self.url)
        self.assertContains(self.client.get(signup), 'name="password1"')
        follow_link.stop(self.jody)
        self.assertNotContains(self.client.get(signup), 'name="password1"')

    def test_asking_makes_a_request_the_owner_approves(self):
        self.client.force_login(self.lian)
        self.client.post(self.url)
        self.client.post(self.url)
        (asked,) = Follow.objects.all()
        self.assertEqual(
            (asked.follower, asked.followed, asked.status), (self.lian, self.jody, "requested")
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["jody@example.com"])
        self.assertEqual(pages.props(self.client, self.url)["state"], "requested")
        # Nothing of jody's is seen until he says yes.
        now.set_city(self.jody, self.lisbon)
        self.assertEqual(now.friends(self.lian), [])

    def test_your_own_link_and_blocked_people(self):
        self.client.force_login(self.jody)
        self.assertEqual(self.client.get(self.url).status_code, 302)
        Block.objects.create(blocker=self.jody, blocked=self.sam)
        self.client.force_login(self.sam)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.post(self.url)
        self.assertFalse(Follow.objects.exists())


class MenuTests(Base):
    """The sidebar's order and groups, and which section a page lights up."""

    def nav(self, name):
        self.client.force_login(self.jody)
        return pages.page(self.client, reverse(f"travel:{name}"))["shared"]["nav"]

    def test_sections_in_order_with_a_gap_before_each_group(self):
        full_menu(self.jody)
        items = self.nav("dashboard")["items"]
        self.assertEqual(
            [i["key"] for i in items if i["key"] != "money"],
            [
                "dashboard",
                "plans",
                "trips",
                "bookings",
                "todo",
                "whats_on",
                "bucket",
                "starred",
                "overlaps",
                "people",
                "history",
            ],
        )
        self.assertEqual(
            [i["key"] for i in items if i["starts"]], ["plans", "whats_on", "overlaps"]
        )

    def test_right_now_is_with_people(self):
        nav = self.nav("history_now")
        self.assertEqual([i["key"] for i in nav["items"] if i["active"]], ["people"])
        self.assertEqual([t["label"] for t in nav["tabs"]], ["People", "Right now", "Sharing"])
        self.assertEqual([t["label"] for t in nav["tabs"] if t["current"]], ["Right now"])

    def test_pages_without_a_tab_follow_their_name(self):
        full_menu(self.jody)
        for name, key in (("whats_on_add", "whats_on"), ("history_friends", "history")):
            active = [i["key"] for i in self.nav(name)["items"] if i["active"]]
            self.assertEqual(active, [key], name)
