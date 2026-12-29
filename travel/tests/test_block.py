"""Blocking someone ends what either sees of the other's own plans,
everywhere, and leaves alone what a trip they share shows everyone on it."""

import importlib
import json
from datetime import timedelta

from django.apps import apps
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone

from travel import access, following, group, now, overlaps
from travel.models import (
    AssistantChat,
    AssistantTurn,
    Audience,
    CurrentPlace,
    Event,
    Follow,
    FollowLevel,
    Overlap,
)
from travel.models_group import Block

from .factories import follow, make_group_trip, make_place, make_stay, make_stop, share
from .pages import props
from .test_wall import mcp_call, person

CANARY = "tangerine"


def told(user, tool, **arguments):
    return json.dumps(mcp_call(user, tool, **arguments))


@override_settings(MCP_ENABLED=True)
class BlockTests(TestCase):
    """robin and kit see each other's plans; robin blocks kit."""

    def setUp(self):
        self.robin, self.kit = person("robin"), person("kit")
        self.today = timezone.localdate()
        self.lisbon = make_place("Lisbon", lat=38.72, lng=-9.14)
        self.stays, self.events, self.follows = {}, {}, {}
        for owner, viewer in ((self.robin, self.kit), (self.kit, self.robin)):
            self.stays[owner] = make_stay(
                owner.person,
                self.lisbon,
                self.today - timedelta(1),
                self.today + timedelta(9),
                visibility="friends",
                title=f"{CANARY} trip",
                notes=f"{CANARY} house",
            )
            self.events[owner] = Event.objects.create(
                person=owner.person,
                title=f"{CANARY} show",
                start_date=self.today,
                end_date=self.today,
                visibility="friends",
            )
            CurrentPlace.objects.create(user=owner, mode="auto")
            self.follows[owner] = follow(viewer, owner, level="full")

    def sees_nothing(self, viewer, owner):
        stay = self.stays[owner]
        self.assertFalse(access.visible_stays(viewer).filter(person__user=owner).exists())
        self.assertFalse(access.visible_events(viewer).filter(person__user=owner).exists())
        self.assertEqual(access.level_for(viewer, stay), access.Level.NONE)
        self.assertEqual(now.friends(viewer), [])
        overlaps.sync(viewer)
        self.assertEqual(overlaps.current(viewer), [])
        self.client.force_login(viewer)
        name = owner.person.name
        for path in ("/", "/map/", "/stays/", "/overlaps/", "/dashboard/"):
            page = self.client.get(path, follow=True)
            self.assertEqual(page.status_code, 200, path)
            body = page.content.decode()
            self.assertNotIn(stay.code, body, path)
            self.assertNotIn(f'"{name}"', body, path)
        self.assertEqual(self.client.get(f"/people/{owner.person.code}/").status_code, 404)
        self.assertEqual(self.client.get(f"/stays/{stay.code}/").status_code, 404)
        found = {"kind": "stay", "id": stay.pk}
        self.assertNotIn(CANARY, told(viewer, "get_item", **found))
        for tool, arguments in (
            ("search", {"query": CANARY}),
            ("where_is", {"person": name}),
            ("friends_now", {}),
            ("list_overlaps", {}),
            ("list_people", {}),
            ("get_overview", {}),
        ):
            self.assertNotIn(stay.code, told(viewer, tool, **arguments), tool)

    def test_before_the_block_there_is_something_to_see(self):
        self.assertTrue(access.visible_stays(self.kit).filter(person__user=self.robin).exists())
        self.assertIn(self.stays[self.robin].code, told(self.kit, "search", query=CANARY))
        self.client.force_login(self.kit)
        self.assertEqual(self.client.get(f"/people/{self.robin.person.code}/").status_code, 200)

    def test_at_every_level_both_ways(self):
        for level in FollowLevel.values:
            with self.subTest(level=level):
                Block.objects.all().delete()
                Follow.objects.all().delete()
                follow(self.kit, self.robin, level=level)
                follow(self.robin, self.kit, level=level)
                group.block(self.robin, self.kit)
                self.assertFalse(Follow.objects.exists())
                self.sees_nothing(self.kit, self.robin)
                self.sees_nothing(self.robin, self.kit)
        self.assertEqual(mail.outbox, [])

    def test_the_calendar(self):
        self.kit.profile.calendar_key = "a-long-key"
        self.kit.profile.calendar_include_following = True
        self.kit.profile.save()
        path = f"/calendar/{self.kit.pk}-a-long-key.ics"
        self.assertIn(self.robin.person.name, self.client.get(path).content.decode())
        group.block(self.robin, self.kit)
        self.assertNotIn(self.robin.person.name, self.client.get(path).content.decode())

    def test_through_a_sharing_group(self):
        family = Audience.objects.create(owner=self.robin, name="Family")
        family.members.add(self.follows[self.robin])
        self.stays[self.robin].overrides.create(audience=family, level="full")
        group.block(self.robin, self.kit)
        self.assertEqual(family.members.count(), 0)
        self.sees_nothing(self.kit, self.robin)

    def test_the_second_lock_holds_when_a_follow_is_left_over(self):
        for a, b in ((self.robin, self.kit), (self.kit, self.robin)):
            Block.objects.all().delete()
            Block.objects.create(blocker=a, blocked=b)
            for viewer, owner in ((self.robin, self.kit), (self.kit, self.robin)):
                self.assertEqual(access.grants(viewer).follows, {})
                self.assertEqual(access.level_for(viewer, self.stays[owner]), access.Level.NONE)

    def test_the_assistant_forgets_for_who_lost_access(self):
        for user in (self.robin, self.kit):
            chat = AssistantChat.objects.create(
                user=user, messages=[{"role": "user", "content": CANARY}]
            )
            AssistantTurn.objects.create(chat=chat, asked="?", reply=CANARY, status="done")
        group.block(self.robin, self.kit)
        self.assertEqual([c.messages for c in AssistantChat.objects.all()], [[], []])

    def test_a_waiting_request_goes_and_cannot_come_back(self):
        Follow.objects.all().delete()
        Follow.objects.create(follower=self.kit, followed=self.robin)
        Follow.objects.create(follower=self.robin, followed=self.kit)
        group.block(self.robin, self.kit)
        self.assertFalse(Follow.objects.exists())
        self.assertIsNone(following.ask(self.kit, "robin"))
        self.assertFalse(Follow.objects.exists())

    def test_a_shared_trip_is_as_before_and_unblocking_brings_no_follow_back(self):
        trip = make_group_trip(self.robin, members=[self.kit])
        make_stop(trip, self.lisbon)
        group.block(self.robin, self.kit)
        self.assertTrue(group.together(self.robin, self.kit))
        for user in (self.robin, self.kit):
            self.client.force_login(user)
            page = self.client.get(f"/trips/{trip.code}/group/", follow=True)
            self.assertContains(page, "Lisbon")
        group.unblock(self.robin, self.kit)
        self.assertFalse(Follow.objects.exists())
        self.assertIsNotNone(following.ask(self.kit, "robin"))

    def test_from_the_people_page(self):
        other = person("bo")
        make_group_trip(self.robin, members=[self.kit])
        self.client.force_login(self.robin)
        page = props(self.client, "/people/")
        row = page["followers"][0]
        self.assertTrue(row["together"])
        self.assertEqual(page["following"][0]["block_url"], row["block_url"])
        detail = props(self.client, f"/people/{self.kit.person.code}/")
        self.assertEqual(detail["block"]["url"], row["block_url"])
        # Someone they have nothing to do with reads as not there.
        self.assertEqual(self.client.post(f"/people/block/{other.pk}/").status_code, 404)
        self.assertEqual(self.client.post("/people/block/999999/").status_code, 404)
        self.client.post(row["block_url"])
        page = props(self.client, "/people/")
        self.assertEqual(page["followers"] + page["following"], [])
        self.assertEqual([b["username"] for b in page["blocked"]], ["kit"])
        self.assertEqual(self.client.post(f"/people/unblock/{other.pk}/").status_code, 404)
        self.client.post(page["blocked"][0]["url"])
        self.assertFalse(Block.objects.exists())
        # The one who was blocked is shown nothing about it.
        group.block(self.robin, self.kit)
        self.client.force_login(self.kit)
        self.assertEqual(props(self.client, "/people/")["blocked"], [])

    def test_from_the_connector(self):
        row = mcp_call(self.robin, "list_follows")["structuredContent"]["followers"][0]
        tried = told(self.robin, "block_person", follow_id=row["follow_id"], dry_run=True)
        self.assertIn("They aren't told", tried)
        self.assertFalse(Block.objects.exists())
        other = follow(person("bo"), person("maya"))
        self.assertIn("No follow with that", told(self.robin, "block_person", follow_id=other.pk))
        mcp_call(self.robin, "block_person", follow_id=row["follow_id"])
        listed = mcp_call(self.robin, "list_follows")["structuredContent"]
        self.assertEqual([b["username"] for b in listed["blocked"]], ["kit"])
        self.assertEqual(listed["followers"], [])
        mcp_call(self.robin, "block_person", unblock=True, username="kit")
        self.assertFalse(Block.objects.exists())
        self.assertIn("Nobody blocked", told(self.robin, "block_person", unblock=True))

    def test_pairs_blocked_before_this(self):
        family = Audience.objects.create(owner=self.robin, name="Family")
        family.members.add(self.follows[self.robin])
        bo = person("bo")
        kept = follow(bo, self.robin)
        Block.objects.create(blocker=self.robin, blocked=self.kit)
        for user in (self.kit, bo):
            AssistantChat.objects.create(user=user, messages=[{"role": "user", "content": CANARY}])
        overlaps.sync(self.kit)
        overlaps.sync(bo)
        migration = importlib.import_module("travel.migrations.0111_end_blocked_follows")
        migration.end_blocked_follows(apps, None)
        self.assertEqual(list(Follow.objects.all()), [kept])
        self.assertFalse(Overlap.objects.filter(viewer=self.kit).exists())
        self.assertEqual(family.members.count(), 0)
        self.assertEqual(AssistantChat.objects.get(user=self.kit).messages, [])
        self.assertTrue(AssistantChat.objects.get(user=bo).messages)
        self.sees_nothing(self.kit, self.robin)

    def test_noted_overlaps_go_from_the_menu_at_once(self):
        def lower():
            following.set_level(self.robin, self.follows[self.robin].pk, "busy")

        def remove():
            following.end(self.robin, self.follows[self.robin].pk)

        def block():
            group.block(self.robin, self.kit)

        for change in (lower, remove, block):
            with self.subTest(change=change.__name__):
                Follow.objects.all().delete()
                Overlap.objects.all().delete()
                self.follows[self.robin] = follow(self.kit, self.robin, level="full")
                overlaps.sync(self.kit)
                self.assertEqual(overlaps.new_count(self.kit), 1)
                self.assertTrue(overlaps.highlighted_stay_ids(self.kit))
                mail.outbox = []
                with self.captureOnCommitCallbacks(execute=True):
                    change()
                self.assertEqual(overlaps.new_count(self.kit), 0)
                self.assertEqual(overlaps.highlighted_stay_ids(self.kit), set())
                self.assertEqual(mail.outbox, [])

    def test_share_helper_is_not_a_way_back(self):
        group.block(self.robin, self.kit)
        share(self.robin, self.kit, "full")
        self.sees_nothing(self.kit, self.robin)
