"""Inviting a contact, and the private record kept of someone with an account.

When a contact signs up, or is linked to someone already followed, the contact
stays its owner's alone: notes, bases and the stays noted for them. The account
is shown none of it. A copy of the noted stays is given only if the owner
chooses to."""

import json
import re
from datetime import date

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from travel import access, drafts, invites, mcp
from travel.models import Event, Expense, Follow, KnownPerson, Person, Stay

from .factories import follow, make_contact, make_place, make_stay, make_user
from .pages import props

User = get_user_model()


class ContactInviteTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.lian = make_contact(self.jody, "Lian")
        self.cardiff = make_place("Cardiff", 51.48, -3.18, "GB")
        self.liams_stay = make_stay(
            self.lian, self.cardiff, date(2027, 7, 1), date(2027, 7, 31), notes="my guess"
        )
        Event.objects.create(
            person=self.lian,
            stay=self.liams_stay,
            title="Birthday",
            start_date=date(2027, 7, 10),
            end_date=date(2027, 7, 10),
        )
        self.joint = make_stay(self.jody.person, self.cardiff, date(2027, 7, 12), date(2027, 7, 18))
        self.joint.companions.add(self.lian)
        KnownPerson.objects.create(owner=self.jody, person=self.lian, how_known="school")
        self.expense = Expense.objects.create(
            owner=self.jody,
            description="Cabin",
            actual=300,
            currency="EUR",
            date=date(2027, 7, 12),
        )
        self.expense.split_with.add(self.lian)
        self.client.force_login(self.jody)

    def invite_and_sign_up(self):
        resp = self.client.post(
            reverse("travel:contact_invite", args=[self.lian.pk]), {"email": "lian@example.com"}
        )
        self.assertRedirects(resp, reverse("travel:people"))
        msg = mail.outbox[-1]
        # The email doesn't say that anything was noted about them.
        self.assertNotIn("noted", msg.body)
        self.assertNotIn("Cardiff", msg.body)
        link = re.search(r"http://testserver(/invite/\S+/)", msg.body).group(1)
        self.client.logout()
        self.client.get(link)
        self.client.post(
            reverse("account_signup"),
            {
                "email": "lian@example.com",
                "username": "lian",
                "password1": "a-long-pass-123",
                "password2": "a-long-pass-123",
            },
        )
        return User.objects.get(username="lian")

    def test_on_joining_the_contact_stays_private_and_nothing_is_handed_over(self):
        user = self.invite_and_sign_up()
        lian = Person.objects.get(pk=self.lian.pk)
        self.assertEqual((lian.owner, lian.linked_user), (self.jody, user))
        # Everything Jody kept is still his, on the contact.
        self.assertEqual(Stay.objects.get(person=lian).notes, "my guess")
        self.assertEqual(KnownPerson.objects.get(owner=self.jody).person, lian)
        self.assertEqual(list(self.joint.companions.all()), [lian])
        self.assertEqual(list(self.expense.split_with.all()), [lian])
        # The new account starts empty, and Jody has asked to follow it.
        self.assertFalse(Stay.objects.filter(person=user.person).exists())
        self.assertFalse(Event.objects.filter(person=user.person).exists())
        self.assertTrue(Follow.objects.filter(follower=self.jody, followed=user).exists())

    def test_the_linked_person_is_shown_none_of_it(self):
        user = self.invite_and_sign_up()
        Follow.objects.filter(follower=self.jody).update(status="approved")
        follow(user, self.jody)  # even following Jody back at full level
        self.client.force_login(user)
        for name in ("travel:people", "travel:timeline", "travel:stay_list", "travel:overlaps"):
            page = self.client.get(reverse(name)).content.decode()
            self.assertNotIn("my guess", page)
            self.assertNotIn("school", page)
            self.assertNotIn("Birthday", page)
        self.assertEqual(
            self.client.get(reverse("travel:stay_detail", args=[self.liams_stay.code])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse("travel:contact_edit", args=[self.lian.pk])).status_code, 404
        )
        self.assertNotIn(self.lian, access.visible_people(user))
        self.assertNotIn(self.liams_stay, access.visible_stays(user))

    def test_a_copy_is_given_only_when_the_owner_chooses(self):
        user = self.invite_and_sign_up()
        self.client.force_login(self.jody)
        page = props(self.client, reverse("travel:contact_edit", args=[self.lian.pk]))
        self.assertEqual(
            (page["linked"]["account"], page["linked"]["stays"], page["linked"]["shared"]),
            ("lian", 1, False),
        )
        self.assertIsNone(page["invite"])
        link = reverse("travel:contact_link", args=[self.lian.pk])
        self.client.post(link, {"action": "share"})
        # Nothing goes into their plan by itself: it waits for them to review.
        self.assertFalse(Stay.objects.filter(person=user.person).exists())
        self.assertFalse(Event.objects.filter(person=user.person).exists())
        waiting = list(drafts.pending(user))
        self.assertEqual(sorted(d.kind for d in waiting), ["event", "stay"])
        self.assertTrue(all(d.source.startswith("From ") and not d.problems for d in waiting))
        self.assertNotIn("link", next(d for d in waiting if d.kind == "event").data)
        offered = next(d for d in waiting if d.kind == "stay")
        stay = drafts.confirm(user, offered)
        self.assertEqual(
            (stay.place, stay.start_date, stay.notes, stay.visibility),
            (self.cardiff, date(2027, 7, 1), "", "private"),
        )
        # Jody's own record is untouched, and a second press makes no second copy.
        self.assertEqual(Stay.objects.get(person=self.lian).notes, "my guess")
        self.client.post(link, {"action": "share"})
        self.assertEqual(Stay.objects.filter(person=user.person).count(), 1)
        self.assertEqual(len(list(drafts.pending(user))), 1)

    def test_an_invitation_passed_on_links_nobody_else_to_the_contact(self):
        # The link reaches someone it was not written for, who is signed in.
        invite = invites.create(self.jody, "lian@example.com", contact=self.lian)[0]
        other = make_user("other")
        invites.accept(invite, other)
        self.lian.refresh_from_db()
        self.assertIsNone(self.lian.linked_user)

    def test_a_contact_can_be_linked_to_someone_already_followed(self):
        mia = make_user("mia")
        stranger = make_user("stranger")
        follow(self.jody, mia)
        link = reverse("travel:contact_link", args=[self.lian.pk])
        choices = props(self.client, reverse("travel:contact_edit", args=[self.lian.pk]))["linked"][
            "choices"
        ]
        self.assertEqual([c["name"] for c in choices], ["mia"])
        self.client.post(link, {"action": "link", "person": stranger.person.pk})
        self.assertIsNone(Person.objects.get(pk=self.lian.pk).linked_user)
        self.client.post(link, {"action": "link", "person": mia.person.pk})
        self.assertEqual(Person.objects.get(pk=self.lian.pk).linked_user, mia)
        self.assertFalse(Stay.objects.filter(person=mia.person).exists())
        [row] = [
            c
            for c in props(self.client, reverse("travel:people"))["contacts"]
            if c["name"] == "Lian"
        ]
        self.assertEqual(row["linked"], "mia")
        # Stays he is told about still go on the contact, after linking.
        told = make_stay(self.lian, self.cardiff, date(2027, 9, 1), date(2027, 9, 4))
        self.assertIn(told, access.visible_stays(self.jody))
        self.assertNotIn(told, access.visible_stays(mia))
        self.client.post(link, {"action": "unlink"})
        self.assertIsNone(Person.objects.get(pk=self.lian.pk).linked_user)

    def test_only_the_owner_can_link_or_share(self):
        mia = make_user("mia")
        self.client.force_login(mia)
        link = reverse("travel:contact_link", args=[self.lian.pk])
        self.assertEqual(self.client.post(link, {"action": "share"}).status_code, 404)

    def test_if_the_account_goes_the_record_is_a_plain_contact_again(self):
        user = self.invite_and_sign_up()
        user.delete()
        lian = Person.objects.get(pk=self.lian.pk)
        self.assertIsNone(lian.linked_user)
        self.assertEqual(Stay.objects.get(person=lian).notes, "my guess")
        self.assertTrue(KnownPerson.objects.filter(owner=self.jody, person=lian).exists())

    def test_the_connector_links_and_shares_only_when_told(self):
        mia = make_user("mia")
        follow(self.jody, mia)

        def call(**arguments):
            reply = mcp.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "update_contact",
                        "arguments": {"id": self.lian.pk, **arguments},
                    },
                },
                self.jody,
                {"read", "write"},
                "mcp:Claude",
            )
            return json.loads(reply["result"]["content"][0]["text"])

        done = call(link_to_person_id=mia.person.pk)
        self.assertEqual(done["person"]["linked_account"]["name"], "mia")
        self.assertFalse(Stay.objects.filter(person=mia.person).exists())
        self.assertTrue(call(give_plans_copy=True, dry_run=True)["dry_run"])
        self.assertFalse(Stay.objects.filter(person=mia.person).exists())
        self.assertEqual(call(give_plans_copy=True)["stays_copied"], 1)
        self.assertEqual(call(unlink=True)["action"], "unlink")

    def test_the_connector_makes_a_private_record_of_someone_followed(self):
        mia = make_user("mia")
        follow(self.jody, mia)

        def call(tool, **arguments):
            reply = mcp.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": tool, "arguments": arguments},
                },
                self.jody,
                {"read", "write"},
                "mcp:Claude",
            )
            return json.loads(reply["result"]["content"][0]["text"])

        made = call(
            "add_contact", name="mia", notes="met in Cardiff", link_to_person_id=mia.person.pk
        )
        record = Person.objects.get(pk=made["person"]["id"])
        self.assertEqual(
            (record.owner, record.linked_user, record.notes), (self.jody, mia, "met in Cardiff")
        )
        again = call("add_contact", name="Mia B", link_to_person_id=mia.person.pk)
        self.assertEqual((again["action"], again["person"]["id"]), ("unchanged", record.pk))
        rows = {p["id"]: p for p in call("list_people")["people"]}
        self.assertEqual(rows[mia.person.pk]["private_record"]["contact_id"], record.pk)
        self.assertEqual(rows[record.pk]["linked_account"]["person_id"], mia.person.pk)
        # Mia's own list shows nothing of it.
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "list_people", "arguments": {}},
            },
            mia,
            {"read"},
            "mcp:Claude",
        )
        self.assertNotIn("met in Cardiff", json.dumps(reply))
        self.assertNotIn("private_record", json.dumps(reply))

    def test_only_your_own_contacts(self):
        eve = make_user("eve")
        self.assertEqual(invites.create(eve, "lian@example.com", contact=self.lian), (None, None))
        self.client.force_login(eve)
        resp = self.client.post(
            reverse("travel:contact_invite", args=[self.lian.pk]), {"email": "lian@example.com"}
        )
        self.assertEqual(resp.status_code, 404)

    def test_contact_page_offers_the_invite(self):
        invite = props(self.client, reverse("travel:contact_edit", args=[self.lian.pk]))["invite"]
        self.assertEqual((invite["name"], invite["stays"]), ("Lian", 1))
        self.assertEqual(invite["url"], reverse("travel:contact_invite", args=[self.lian.pk]))
