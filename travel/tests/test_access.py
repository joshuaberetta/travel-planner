from django.db import IntegrityError
from django.test import TestCase

from travel import access
from travel.models import Event, Person, Visibility

from .factories import make_contact, make_stay, make_user, share


class AccessTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.shan = make_user("shantara")
        self.eve = make_user("eve")

    def test_user_gets_person_and_profile(self):
        self.assertEqual(self.josh.person.name, "josh")
        self.assertIsNotNone(self.josh.profile)
        self.assertNotEqual(self.josh.person.colour, self.shan.person.colour)

    def test_person_needs_user_xor_owner(self):
        with self.assertRaises(IntegrityError):
            Person.objects.create(name="nobody")

    def test_private_by_default(self):
        stay = make_stay(self.shan.person)
        share(self.shan, self.josh)
        self.assertEqual(stay.visibility, Visibility.PRIVATE)
        self.assertIn(stay, access.visible_stays(self.shan))
        self.assertNotIn(stay, access.visible_stays(self.josh))

    def test_requested_follow_shows_nothing(self):
        from .factories import follow

        stay = make_stay(self.shan.person, visibility=Visibility.FRIENDS)
        follow(self.josh, self.shan, approved=False)
        self.assertNotIn(stay, access.visible_stays(self.josh))

    def test_friends_stays_need_a_share(self):
        stay = make_stay(self.shan.person, visibility=Visibility.FRIENDS)
        self.assertNotIn(stay, access.visible_stays(self.josh))
        share(self.shan, self.josh)
        self.assertIn(stay, access.visible_stays(self.josh))
        # Sharing is one-way: Josh has not shared with Shantara.
        josh_stay = make_stay(self.josh.person, visibility=Visibility.FRIENDS)
        self.assertNotIn(josh_stay, access.visible_stays(self.shan))
        self.assertNotIn(stay, access.visible_stays(self.eve))

    def test_contacts_belong_to_their_owner(self):
        liam = make_contact(self.josh)
        stay = make_stay(liam, visibility=Visibility.FRIENDS)
        share(self.josh, self.shan)
        self.assertIn(stay, access.visible_stays(self.josh))
        self.assertTrue(access.can_edit(self.josh, stay))
        # Contacts' stays are not shared onward (yet: Phase 2 decides).
        self.assertNotIn(stay, access.visible_stays(self.shan))
        self.assertFalse(access.can_edit(self.shan, stay))

    def test_events_follow_their_stay(self):
        share(self.shan, self.josh)
        stay = make_stay(self.shan.person)
        ev = Event.objects.create(
            person=self.shan.person,
            stay=stay,
            title="Wedding",
            start_date=stay.start_date,
            end_date=stay.start_date,
            visibility=Visibility.FRIENDS,  # ignored: the stay is private
        )
        self.assertNotIn(ev, access.visible_events(self.josh))
        stay.visibility = Visibility.FRIENDS
        stay.save()
        self.assertIn(ev, access.visible_events(self.josh))

    def test_visible_people(self):
        liam = make_contact(self.josh)
        share(self.shan, self.josh)
        people = set(access.visible_people(self.josh))
        self.assertEqual(people, {self.josh.person, self.shan.person, liam})
        self.assertEqual(set(access.editable_people(self.josh)), {self.josh.person, liam})
