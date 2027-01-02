"""A stay or event shown only to the people on it (Visibility.PEOPLE)."""

import importlib
from datetime import timedelta
from unittest import mock

from django.apps import apps
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from travel import (
    access,
    agent_rules,
    assistant_consent,
    assistant_memory,
    calendar,
    contacts,
    drafts,
    group,
    mcp,
    overlaps,
    plan_checks,
    services,
    together,
)
from travel.models import (
    Audience,
    ContactOffer,
    Draft,
    Event,
    Follow,
    Overlap,
    Person,
    ShareOverride,
    Stay,
    Trip,
    Visibility,
)

from .factories import (
    follow,
    full_menu,
    make_booking,
    make_contact,
    make_group_trip,
    make_place,
    make_stay,
    make_user,
    share,
)
from .pages import props

PEOPLE, PRIVATE, FRIENDS = Visibility.PEOPLE, Visibility.PRIVATE, Visibility.FRIENDS
Level = access.Level


def call(user, tool, arguments):
    request = {"name": tool, "arguments": arguments}
    reply = mcp.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": request},
        user,
        {"read", "write"},
        "mcp:Claude",
    )
    return (reply.get("result") or reply)["structuredContent"]


class Base(TestCase):
    def setUp(self):
        self.alex, self.robin, self.sam = (make_user(n) for n in ("alex", "robin", "sam"))
        self.stranger = make_user("kit")
        self.at_robin = share(self.alex, self.robin)
        share(self.alex, self.sam, "full")
        follow(self.alex, self.robin)
        self.day = timezone.localdate() + timedelta(days=20)
        self.place = make_place("Porto", 41.15, -8.61, "PT")
        self.stay = self.make("Quiet week")
        self.stay.companions.add(self.robin.person)

    def make(self, title, **kw):
        kw.setdefault("visibility", PEOPLE)
        kw.setdefault("start", self.day)
        return make_stay(
            self.alex.person, self.place, end=kw["start"] + timedelta(days=5), title=title, **kw
        )

    def event(self, **kw):
        return Event.objects.create(
            person=self.alex.person,
            title="Supper club",
            start_date=self.day,
            end_date=self.day,
            **{"visibility": PEOPLE, **kw},
        )

    def level(self, user, item=None):
        item = item or self.stay
        return access.level_for(user, type(item).objects.get(pk=item.pk))

    def nothing_for(self, user):
        """No page, list, search, feed, overlap or check shows this stay."""
        self.assertEqual(self.level(user), Level.NONE)
        self.assertNotIn(self.stay, access.visible_stays(user))
        self.assertEqual(services.search(user, "Quiet week"), [])
        self.assertNotIn(self.stay.pk, [s["id"] for s in services.overview(user)["stays"]])
        self.assertNotIn(self.stay.code, calendar.feed(user, True, "example.com", "https://x"))
        self.assertNotIn(self.stay, [f.their_stay for f in overlaps.find_overlaps(user)])
        self.assertNotIn(self.stay, agent_rules.my_stays(user))
        self.client.force_login(user)
        for name in ("stay_detail", "stay_edit"):
            self.assertEqual(
                self.client.get(reverse(f"travel:{name}", args=[self.stay.code])).status_code, 404
            )
        self.assertNotContains(self.client.get(reverse("travel:stay_list")), "Quiet week")


class WhoSeesTests(Base):
    def test_a_companion_sees_it_at_their_level(self):
        for name, level in access.NAMED.items():
            if name == "hidden":
                continue
            with self.subTest(name):
                Follow.objects.filter(pk=self.at_robin.pk).update(level=name)
                self.assertEqual(self.level(self.robin), level)
                self.assertIn(self.stay, access.visible_stays(self.robin))

    def test_another_follower_and_a_stranger_see_nothing(self):
        for user in (self.sam, self.stranger):
            make_stay(user.person, self.place, self.day, self.day + timedelta(days=5))
            with self.subTest(user.username):
                self.nothing_for(user)

    def test_a_signed_out_visitor_sees_nothing(self):
        resp = self.client.get(reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertEqual(resp.status_code, 302)

    def test_a_group_level_opens_it_to_nobody_else(self):
        trip = Trip.objects.create(owner=self.alex, title="Spring")
        Stay.objects.filter(pk=self.stay.pk).update(trip=trip)
        family = Audience.objects.create(owner=self.alex, name="Family")
        family.members.set(Follow.objects.filter(followed=self.alex))
        for target in ({"stay": self.stay}, {"trip": trip}):
            ShareOverride.objects.create(audience=family, level="full", **target)
            self.assertEqual(self.level(self.sam), Level.NONE)
            self.assertEqual(self.level(self.robin), Level.FULL)

    def test_events_and_bookings_go_with_the_stay(self):
        Follow.objects.filter(pk=self.at_robin.pk).update(level="full")
        supper = self.event(stay=self.stay, visibility=PRIVATE)
        booking = make_booking(self.alex, stay=self.stay, cost=120, currency="EUR")
        self.assertIn(supper, access.visible_events(self.robin))
        self.assertTrue(access.booking_sight(self.robin, booking))
        self.assertNotIn("cost", services.stay_detail(self.robin, self.stay.pk)["bookings"][0])
        self.assertNotIn(supper, access.visible_events(self.sam))
        self.assertFalse(access.booking_sight(self.sam, booking))

    def test_an_event_on_its_own(self):
        supper = self.event()
        supper.companions.add(self.robin.person)
        self.assertEqual(self.level(self.robin, supper), Level.DETAILS)
        self.assertEqual(self.level(self.sam, supper), Level.NONE)
        address = reverse("travel:event_detail", args=[supper.code])
        for user, status in ((self.robin, 200), (self.sam, 404), (self.stranger, 404)):
            self.client.force_login(user)
            self.assertEqual(self.client.get(address).status_code, status)

    def test_private_and_friends_are_as_they_were(self):
        for seen, robin, sam in (
            (PRIVATE, Level.NONE, Level.NONE),
            (FRIENDS, Level.DETAILS, Level.FULL),
        ):
            Stay.objects.filter(pk=self.stay.pk).update(visibility=seen)
            self.assertEqual((self.level(self.robin), self.level(self.sam)), (robin, sam))


class EndingTests(Base):
    def setUp(self):
        super().setUp()
        make_stay(self.robin.person, self.place, self.day, self.day + timedelta(days=5))
        self.assertEqual(self.level(self.robin), Level.DETAILS)

    def test_taken_off_the_stay(self):
        with (
            mock.patch.object(assistant_memory, "forget") as forget,
            self.captureOnCommitCallbacks(execute=True),
        ):
            services.save_stay(self.alex, {"companions": []}, self.stay)
        self.assertIn(self.robin.pk, [pk for c in forget.call_args_list for pk in c.args[0]] or [0])
        self.nothing_for(self.robin)
        self.assertFalse(Overlap.objects.filter(viewer=self.robin, their_stay=self.stay).exists())

    def test_the_follow_ended(self):
        self.at_robin.delete()
        self.nothing_for(self.robin)
        self.assertEqual(plan_checks.issues(self.robin.person), [])

    def test_blocked_either_way(self):
        group.block(self.alex, self.robin)
        self.nothing_for(self.robin)


class LinkedContactTests(Base):
    def setUp(self):
        super().setUp()
        self.record = make_contact(self.alex, "Robin from work")
        self.stay.companions.set([self.record])

    def test_a_contact_without_an_account_gives_nobody_access(self):
        self.nothing_for(self.robin)
        self.assertEqual(access.viewers(self.stay), {})

    def test_linking_opens_it_and_unlinking_closes_it(self):
        contacts.link(self.record, self.robin)
        self.assertEqual(self.level(self.robin), Level.DETAILS)
        self.assertEqual(self.level(self.sam), Level.NONE)
        with mock.patch.object(assistant_memory, "forget") as forget:
            contacts.unlink(self.record)
        self.assertIn([self.robin.pk], [list(c.args[0]) for c in forget.call_args_list])
        self.nothing_for(self.robin)

    def test_deleting_the_contact_closes_it(self):
        make_stay(self.robin.person, self.place, self.day, self.day + timedelta(days=5))
        contacts.link(self.record, self.robin)
        overlaps.sync(self.robin)
        rows = Overlap.objects.filter(viewer=self.robin, their_stay=self.stay)
        self.assertTrue(rows.exists())
        with (
            mock.patch.object(assistant_memory, "forget") as forget,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.record.delete()
        forget.assert_called_once_with([self.robin.pk])
        self.assertFalse(rows.exists())
        self.nothing_for(self.robin)

    def test_someone_elses_contact_for_them_opens_nothing(self):
        theirs = make_contact(self.sam, "Robin")
        contacts.link(theirs, self.robin)
        self.stay.companions.set([theirs])
        self.assertEqual(self.level(self.robin), Level.NONE)

    def test_they_read_their_own_name_never_the_contacts(self):
        contacts.link(self.record, self.robin)
        self.client.force_login(self.robin)
        page = self.client.get(reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertNotContains(page, "from work")
        for said in (
            services.stay_detail(self.robin, self.stay.pk),
            services.overview(self.robin),
            props(self.client, reverse("travel:stay_list")),
        ):
            self.assertNotIn("from work", str(said))
        self.assertEqual(
            [c["name"] for c in services.stay_detail(self.robin, self.stay.pk)["companions"]],
            ["robin"],
        )
        mine = services.stay_detail(self.alex, self.stay.pk)
        self.assertEqual([c["name"] for c in mine["companions"]], ["Robin from work"])

    def test_it_counts_as_together_for_both(self):
        contacts.link(self.record, self.robin)
        own = make_stay(self.robin.person, self.place, self.day, self.day + timedelta(days=5))
        Stay.objects.filter(pk=own.pk).update(visibility=FRIENDS)
        for user in (self.alex, self.robin):
            [found] = [f for f in overlaps.find_overlaps(user) if f.their_stay.person.user_id]
            self.assertTrue(found.together)

    def test_travelled_together_has_it_afterwards(self):
        contacts.link(self.record, self.robin)
        past = timezone.localdate() - timedelta(days=30)
        Stay.objects.filter(pk=self.stay.pk).update(
            start_date=past, end_date=past + timedelta(days=5), status="confirmed"
        )
        self.assertEqual([p["name"] for p in together.together(self.robin)["people"]], ["alex"])
        contacts.unlink(self.record)
        self.assertEqual(together.together(self.robin)["people"], [])


class StraightAwayTests(Base):
    """What opens with the link itself is said before it is made."""

    def setUp(self):
        super().setUp()
        self.record = make_contact(self.alex, "Robin from work")
        self.stay.companions.set([self.record])
        self.supper = self.event()
        self.supper.companions.add(self.record)
        self.make("Mine", visibility=PRIVATE).companions.add(self.record)
        self.client.force_login(self.alex)

    def opens(self):
        page = props(self.client, reverse("travel:contact_edit", args=[self.record.pk]))
        return {c["name"]: c["opens"] for c in page["linked"]["choices"]}

    def test_the_number_is_what_then_opens(self):
        self.assertEqual(self.opens(), {"robin": 2})
        contacts.link(self.record, self.robin)
        for item in (self.stay, self.supper):
            self.assertEqual(self.level(self.robin, item), Level.DETAILS)

    def test_none_for_someone_who_does_not_follow(self):
        self.at_robin.delete()
        self.assertEqual(self.opens(), {"robin": 0})

    def test_a_linked_contact_and_their_account_are_offered_once(self):
        def offered(item):
            page = props(self.client, reverse("travel:stay_edit", args=[item.code]))
            return {int(v) for v, _ in page["form"]["fields"]["companions"]["choices"]}

        both = {self.record.pk, self.robin.person.pk}
        empty = self.make("Empty")
        self.assertEqual(offered(empty) & both, both)
        contacts.link(self.record, self.robin)
        self.assertEqual(offered(empty) & both, {self.robin.person.pk})
        self.assertEqual(offered(self.stay) & both, {self.record.pk})
        # Both are on it from before: neither is taken off by a save.
        self.stay.companions.add(self.robin.person)
        self.assertEqual(offered(self.stay) & both, {self.robin.person.pk})
        edit = reverse("travel:stay_edit", args=[self.stay.code])

        def press(*ticked):
            form = props(self.client, edit)["form"]["fields"]
            data = {k: f["value"] for k, f in form.items() if f["value"] not in (None, False)}
            self.client.post(edit, data | {"companions": ticked})
            return set(self.stay.companions.values_list("pk", flat=True)) & both

        self.assertEqual(press(self.robin.person.pk), both)
        # Taken off, the person is off it: not left on as the other record.
        self.assertEqual(press(), set())
        # And both are still taken, by the connector say.
        services.save_stay(self.alex, {"companions": [self.record.pk]}, empty)
        self.assertEqual(list(empty.companions.all()), [self.record])


class InTheReadersLanguageTests(Base):
    def test_a_copy_of_plans_and_a_title(self):
        record = make_contact(self.alex, "Robin")
        make_stay(record, self.place, self.day, self.day + timedelta(days=2), status="tentative")
        contacts.link(record, self.robin)
        self.robin.profile.language = "ar"
        self.robin.profile.save()
        with translation.override("es"):
            contacts.share_plans(record)
        self.client.force_login(self.robin)
        self.client.cookies["django_language"] = "ar"
        [draft] = props(self.client, reverse("travel:drafts"))["drafts"]
        self.assertEqual(draft["source"], "alex")
        self.assertIn("مبدئية", [d["value"] for d in draft["details"]])
        row = Draft.objects.get()
        row.source, row.channel = "De alex", "friend"  # as it was kept before
        self.assertEqual(drafts.source_of(row), "alex")
        Follow.objects.filter(pk=self.at_robin.pk).update(level="location")
        page = self.client.get(reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertContains(page, "alex في Porto, PT")


class WhatWasOfferedTests(Base):
    """Kept per stay and per account, so the page says only what is true."""

    def setUp(self):
        super().setUp()
        follow(self.alex, self.sam)
        self.record = make_contact(self.alex, "Robin from work")
        self.noted("Alps week")
        contacts.link(self.record, self.robin)
        self.client.force_login(self.alex)
        self.link_url = reverse("travel:contact_link", args=[self.record.pk])

    def noted(self, title):
        end = self.day + timedelta(days=2)
        return make_stay(self.record, self.place, self.day, end, title=title)

    def says(self):
        page = props(self.client, reverse("travel:contact_edit", args=[self.record.pk]))
        return page["linked"]["offered"], page["linked"]["to_offer"]

    def offer(self):
        self.client.post(self.link_url, {"action": "share"})

    def test_a_stay_noted_later_can_be_offered_too(self):
        self.assertEqual(self.says(), (0, 1))
        self.offer()
        self.assertEqual(self.says(), (1, 0))
        self.noted("Lake house")
        self.assertEqual(self.says(), (1, 1))
        self.offer()
        self.assertEqual(self.says(), (2, 0))
        self.offer()  # nothing left: no second copy
        titles = [d.data["title"] for d in drafts.pending(self.robin)]
        self.assertEqual(sorted(titles), ["Alps week", "Lake house"])

    def test_another_account_was_offered_nothing(self):
        self.offer()
        contacts.unlink(self.record)
        contacts.link(self.record, self.sam)
        self.assertEqual(self.says(), (0, 1))
        share_page = reverse("travel:contact_share", args=[self.record.pk])
        self.assertEqual(props(self.client, share_page)["copy"], 1)
        self.client.post(share_page, {"copy": "on"})
        self.assertEqual(len(list(drafts.pending(self.sam))), 1)
        contacts.unlink(self.record)
        contacts.link(self.record, self.robin)
        self.assertEqual(self.says(), (1, 0))

    def test_offers_from_before_go_to_the_account_that_got_them(self):
        fill = importlib.import_module("travel.migrations.0146_past_offers").fill
        self.offer()
        contacts.unlink(self.record)
        contacts.link(self.record, self.sam)
        later = self.noted("Lake house")
        Stay.objects.filter(pk=later.pk).update(created=timezone.now() + timedelta(hours=1))
        ContactOffer.objects.all().delete()  # as it was kept before
        fill(apps, None)
        self.assertEqual([o.user for o in ContactOffer.objects.all()], [self.robin])
        self.assertEqual(self.says(), (0, 2))
        fill(apps, None)
        self.assertEqual(ContactOffer.objects.count(), 1)


class NamedOnAPrivateStayTests(Base):
    def test_checks_dont_show_a_stay_they_cannot_see(self):
        """Being named on a stay never showed it, except in these checks."""
        Stay.objects.filter(pk=self.stay.pk).update(visibility=PRIVATE)
        oslo = make_place("Oslo", 59.9, 10.7, "NO")
        make_stay(self.robin.person, oslo, self.day, self.day + timedelta(days=5))
        self.assertEqual(plan_checks.issues(self.robin.person), [])
        self.assertNotIn(self.stay, agent_rules.my_stays(self.robin))
        Stay.objects.filter(pk=self.stay.pk).update(visibility=PEOPLE)
        self.assertEqual(len(plan_checks.issues(self.robin.person)), 1)


class AfterLinkingTests(Base):
    def setUp(self):
        super().setUp()
        full_menu(self.alex)
        self.record = make_contact(self.alex, "Robin")
        Stay.objects.filter(pk=self.stay.pk).update(visibility=PRIVATE)
        self.stay.companions.set([self.record])
        self.supper = self.event(visibility=PRIVATE)
        self.supper.companions.add(self.record)
        self.old = self.make("Long ago", visibility=PRIVATE, start=self.day - timedelta(days=90))
        self.old.companions.add(self.record)
        self.make("Alone", visibility=PRIVATE)
        make_stay(self.record, self.place, self.day, self.day + timedelta(days=2))
        self.client.force_login(self.alex)
        self.url = reverse("travel:contact_share", args=[self.record.pk])

    def link(self):
        return self.client.post(
            reverse("travel:contact_link", args=[self.record.pk]),
            {"action": "link", "person": self.robin.person.pk},
        )

    def seen(self):
        self.stay.refresh_from_db()
        self.supper.refresh_from_db()
        return self.stay.visibility, self.supper.visibility

    def test_linking_leads_to_the_offer_and_shares_nothing(self):
        self.assertRedirects(self.link(), self.url)
        page = props(self.client, self.url)
        self.assertEqual([i["title"] for i in page["items"]], ["Quiet week", "Supper club"])
        self.assertEqual((page["level"], page["copy"]), ("details", 1))
        self.assertEqual(self.seen(), (PRIVATE, PRIVATE))
        self.assertEqual(self.level(self.robin), Level.NONE)

    def test_sending_it_empty_changes_nothing(self):
        self.link()
        self.client.post(self.url, {"level": "details", "trip": ""})
        self.record.refresh_from_db()
        self.assertEqual(self.seen(), (PRIVATE, PRIVATE))
        self.assertIsNone(self.record.plans_shared_at)
        self.assertEqual(mail.outbox, [])

    def test_only_what_is_ticked(self):
        self.link()
        others = Stay.objects.get(title="Alone").pk
        self.client.post(
            self.url, {"stay": [self.stay.pk, others, self.old.pk], "level": "location"}
        )
        self.assertEqual(self.seen(), (PEOPLE, PRIVATE))
        self.assertFalse(Stay.objects.filter(pk__in=[others, self.old.pk], visibility=PEOPLE))
        self.assertEqual(self.level(self.robin), Level.LOCATION)
        self.assertEqual(self.level(self.sam), Level.NONE)

    def test_an_invitation_and_a_copy(self):
        self.link()
        type(self.robin).objects.filter(pk=self.robin.pk).update(email="robin@example.com")
        trip = make_group_trip(self.alex, "Lisbon in May")
        theirs = make_group_trip(self.sam, "Not mine", members=[self.alex])
        self.assertEqual([t["id"] for t in props(self.client, self.url)["trips"]], [trip.pk])
        self.client.post(self.url, {"trip": theirs.pk})
        self.assertEqual(mail.outbox, [])
        self.client.post(self.url, {"trip": trip.pk, "copy": "on"})
        self.assertEqual(len(mail.outbox), 1)
        self.record.refresh_from_db()
        self.assertIsNotNone(self.record.plans_shared_at)
        self.assertEqual(props(self.client, self.url)["copy"], 0)

    def test_one_a_group_sees_is_left_as_it_is(self):
        self.link()
        family = Audience.objects.create(owner=self.alex, name="Family")
        family.members.set(Follow.objects.filter(follower=self.sam))
        ShareOverride.objects.create(audience=family, level="full", stay=self.stay)
        self.client.post(self.url, {"stay": self.stay.pk})
        self.assertEqual(self.seen()[0], PRIVATE)
        self.assertEqual(self.level(self.sam), Level.FULL)

    def test_it_opens_again_from_their_page_and_only_for_its_owner(self):
        self.link()
        for person in (self.record, self.robin.person):
            page = props(self.client, reverse("travel:person_detail", args=[person.code]))
            self.assertIn(self.url, str(page))
        self.client.force_login(self.robin)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_the_connector_lists_what_is_still_private(self):
        said = call(
            self.alex,
            "update_contact",
            {"id": self.record.pk, "link_to_person_id": self.robin.person.pk},
        )
        plans = said["plans_with_them"]
        self.assertEqual(
            [(p["kind"], p["id"]) for p in plans["still_private"]],
            [("stay", self.stay.pk), ("event", self.supper.pk)],
        )
        self.assertEqual(plans["their_level"], "details")
        self.assertEqual(self.seen(), (PRIVATE, PRIVATE))


class ConnectorTests(Base):
    def test_plan_update_and_read(self):
        made = call(
            self.alex,
            "update_item",
            {"id": self.stay.pk, "visibility": "private"},
        )
        self.assertEqual(made["item"]["visibility"], "private")
        call(self.alex, "update_item", {"id": self.stay.pk, "visibility": "people"})
        item = call(self.alex, "get_item", {"id": self.stay.pk})
        self.assertEqual(item["visibility"], "people")
        self.assertEqual(item["seen_by"], [{"name": "robin", "level": "details"}])
        [row] = call(self.alex, "get_overview", {})["stays"][:1]
        self.assertEqual(row["visibility"], "people")
        self.assertNotIn("visibility", str(call(self.robin, "get_overview", {})))
        self.assertNotIn("visibility", call(self.robin, "get_item", {"id": self.stay.pk}))

    def test_an_event_takes_its_people(self):
        made = call(
            self.alex,
            "add_event",
            {
                "title": "Supper",
                "start": self.day.isoformat(),
                "visibility": "people",
                "companion_ids": [self.robin.person.pk],
            },
        )
        self.assertEqual(made["item"]["seen_by"], [{"name": "robin", "level": "details"}])

    def test_vee_asks_before_the_people_on_it_see_it(self):
        change = mock.Mock(
            kind="stay", item_id=self.stay.pk, before={"visibility": "private"}, plan_of_id=None
        )
        opens, who = assistant_consent._opens(change, {})
        self.assertTrue(opens)
        self.assertEqual([w["name"] for w in who], ["robin"])
        # Putting one more person on it shows it to them, so that is asked too.
        change.before = {"visibility": "people"}
        self.assertTrue(assistant_consent._opens(change, {})[0])
        self.assertFalse(assistant_consent._opens(change, {self.robin.pk: Level.DETAILS})[0])
        change.before = {"visibility": "friends"}
        before = {self.robin.pk: Level.DETAILS, self.sam.pk: Level.FULL}
        self.assertFalse(assistant_consent._opens(change, before)[0])


class FormTests(Base):
    def test_an_event_moved_into_a_stay_has_the_stays_people(self):
        supper = self.event()
        supper.companions.add(self.sam.person)
        services.save_event(self.alex, {"stay": self.stay.pk}, supper)
        self.assertEqual(list(supper.companions.all()), [])

    def test_the_stay_page_says_who_sees_it(self):
        self.client.force_login(self.alex)
        page = props(self.client, reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertEqual([p["name"] for p in page["stay"]["seen_by"]], ["robin"])
        self.assertTrue(Person.objects.filter(user=self.robin).exists())
