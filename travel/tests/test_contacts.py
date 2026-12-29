from django.test import TestCase
from django.urls import reverse

from travel import access
from travel.models import PALETTE, Event, Person, Stay

from .factories import make_place, make_stay, make_user
from .pages import props


class ContactTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.eve = make_user("eve")
        self.client.force_login(self.jody)

    def add(self, **data):
        data = {"name": "Mum", "colour": "#16a34a", "notes": "lives in Cape Town", **data}
        return self.client.post(reverse("travel:contact_create"), data)

    def test_add_contact(self):
        resp = self.add()
        mum = Person.objects.get(name="Mum")
        # Straight on to where they are based.
        self.assertRedirects(resp, reverse("travel:known_edit", args=[mum.pk]) + "?new=1")
        self.assertEqual((mum.owner, mum.user), (self.jody, None))
        self.assertIn(mum, access.editable_people(self.jody))
        self.assertNotIn(mum, access.visible_people(self.eve))
        [contact] = props(self.client, reverse("travel:people"))["contacts"]
        self.assertEqual((contact["name"], contact["stays"]), ("Mum", 0))

    def test_new_contact_gets_an_unused_colour(self):
        self.jody.person.colour = PALETTE[0]
        self.jody.person.save()
        form = props(self.client, reverse("travel:contact_create"))["form"]
        self.assertEqual(form["fields"]["colour"]["value"], PALETTE[1])

    def test_new_contact_avoids_followed_colours(self):
        from .factories import follow

        self.jody.person.colour = PALETTE[0]
        self.jody.person.save()
        self.eve.person.colour = PALETTE[1]
        self.eve.person.save()
        follow(self.jody, self.eve)
        form = props(self.client, reverse("travel:contact_create"))["form"]
        self.assertEqual(form["fields"]["colour"]["value"], PALETTE[2])

    def test_contacts_listed_by_name(self):
        self.add(name="Zed")
        self.add(name="Amy")
        names = [c["name"] for c in props(self.client, reverse("travel:people"))["contacts"]]
        self.assertEqual(names, ["Amy", "Zed"])

    def test_bad_colour_rejected(self):
        resp = self.add(colour="green")
        self.assertEqual(resp.status_code, 422)
        self.assertContains(resp, "Use a colour like #2563eb.", status_code=422)
        self.assertFalse(Person.objects.filter(name="Mum").exists())

    def test_edit_contact(self):
        self.add()
        mum = Person.objects.get(name="Mum")
        self.client.post(
            reverse("travel:contact_edit", args=[mum.pk]),
            {"name": "Mom", "colour": "#2563eb", "notes": ""},
        )
        mum.refresh_from_db()
        self.assertEqual(mum.name, "Mom")

    def test_delete_contact_warns_and_cascades(self):
        self.add()
        mum = Person.objects.get(name="Mum")
        stay = make_stay(mum, make_place())
        Event.objects.create(
            person=mum,
            stay=stay,
            title="Dinner",
            start_date=stay.start_date,
            end_date=stay.start_date,
        )
        url = reverse("travel:contact_delete", args=[mum.pk])
        self.assertContains(self.client.get(url), "1 stay(s) and 1 event(s)")
        self.client.post(url)
        self.assertFalse(Person.objects.filter(pk=mum.pk).exists())
        self.assertFalse(Stay.objects.filter(pk=stay.pk).exists())

    def test_cannot_touch_others_contacts_or_users(self):
        self.client.force_login(self.eve)
        self.client.post(
            reverse("travel:contact_create"), {"name": "Eve's friend", "colour": "#2563eb"}
        )
        theirs = Person.objects.get(name="Eve's friend")
        self.client.force_login(self.jody)
        for name in ["travel:contact_edit", "travel:contact_delete"]:
            for pk in [theirs.pk, self.eve.person.pk, self.jody.person.pk]:
                self.assertEqual(self.client.post(reverse(name, args=[pk])).status_code, 404)
        self.assertTrue(Person.objects.filter(pk=theirs.pk).exists())

    def test_add_stay_for_contact(self):
        self.add()
        mum = Person.objects.get(name="Mum")
        url = reverse("travel:stay_create")
        form = props(self.client, f"{url}?person={mum.pk}")["form"]
        self.assertEqual(form["fields"]["person"]["value"], str(mum.pk))
        # Someone else's person id is ignored.
        form = props(self.client, f"{url}?person={self.eve.person.pk}")["form"]
        self.assertEqual(form["fields"]["person"]["value"], str(self.jody.person.pk))
