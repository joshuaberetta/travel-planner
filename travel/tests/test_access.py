from django.db import IntegrityError
from django.test import TestCase

from travel import access
from travel.models import Event, Person, Visibility

from .factories import make_contact, make_stay, make_user, share


class AccessTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.shan = make_user("shira")
        self.eve = make_user("eve")

    def test_user_gets_person_and_profile(self):
        self.assertEqual(self.jody.person.name, "jody")
        self.assertIsNotNone(self.jody.profile)
        self.assertNotEqual(self.jody.person.colour, self.shan.person.colour)

    def test_person_needs_user_xor_owner(self):
        with self.assertRaises(IntegrityError):
            Person.objects.create(name="nobody")

    def test_private_by_default(self):
        stay = make_stay(self.shan.person)
        share(self.shan, self.jody)
        self.assertEqual(stay.visibility, Visibility.PRIVATE)
        self.assertIn(stay, access.visible_stays(self.shan))
        self.assertNotIn(stay, access.visible_stays(self.jody))

    def test_requested_follow_shows_nothing(self):
        from .factories import follow

        stay = make_stay(self.shan.person, visibility=Visibility.FRIENDS)
        follow(self.jody, self.shan, approved=False)
        self.assertNotIn(stay, access.visible_stays(self.jody))

    def test_friends_stays_need_a_share(self):
        stay = make_stay(self.shan.person, visibility=Visibility.FRIENDS)
        self.assertNotIn(stay, access.visible_stays(self.jody))
        share(self.shan, self.jody)
        self.assertIn(stay, access.visible_stays(self.jody))
        # Sharing is one-way: Jody has not shared with Shira.
        jody_stay = make_stay(self.jody.person, visibility=Visibility.FRIENDS)
        self.assertNotIn(jody_stay, access.visible_stays(self.shan))
        self.assertNotIn(stay, access.visible_stays(self.eve))

    def test_contacts_belong_to_their_owner(self):
        lian = make_contact(self.jody)
        stay = make_stay(lian, visibility=Visibility.FRIENDS)
        share(self.jody, self.shan)
        self.assertIn(stay, access.visible_stays(self.jody))
        self.assertTrue(access.can_edit(self.jody, stay))
        # Contacts' stays are not shared onward (yet: Phase 2 decides).
        self.assertNotIn(stay, access.visible_stays(self.shan))
        self.assertFalse(access.can_edit(self.shan, stay))

    def test_events_follow_their_stay(self):
        share(self.shan, self.jody)
        stay = make_stay(self.shan.person)
        ev = Event.objects.create(
            person=self.shan.person,
            stay=stay,
            title="Wedding",
            start_date=stay.start_date,
            end_date=stay.start_date,
            visibility=Visibility.FRIENDS,  # ignored: the stay is private
        )
        self.assertNotIn(ev, access.visible_events(self.jody))
        stay.visibility = Visibility.FRIENDS
        stay.save()
        self.assertIn(ev, access.visible_events(self.jody))

    def test_visible_people(self):
        lian = make_contact(self.jody)
        share(self.shan, self.jody)
        people = set(access.visible_people(self.jody))
        self.assertEqual(people, {self.jody.person, self.shan.person, lian})
        self.assertEqual(set(access.editable_people(self.jody)), {self.jody.person, lian})
