"""Inviting a contact: their noted plans go to the account they sign up with."""

import re
from datetime import date

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from travel import invites
from travel.models import Event, Expense, KnownPerson, Person, Stay

from .factories import make_contact, make_place, make_stay, make_user
from .pages import props

User = get_user_model()


class ContactInviteTests(TestCase):
    def setUp(self):
        self.josh = make_user("josh")
        self.liam = make_contact(self.josh, "Liam")
        self.cardiff = make_place("Cardiff", 51.48, -3.18, "GB")
        self.liams_stay = make_stay(
            self.liam, self.cardiff, date(2027, 7, 1), date(2027, 7, 31), notes="my guess"
        )
        Event.objects.create(
            person=self.liam,
            stay=self.liams_stay,
            title="Birthday",
            start_date=date(2027, 7, 10),
            end_date=date(2027, 7, 10),
        )
        self.joint = make_stay(self.josh.person, self.cardiff, date(2027, 7, 12), date(2027, 7, 18))
        self.joint.companions.add(self.liam)
        KnownPerson.objects.create(owner=self.josh, person=self.liam, how_known="school")
        self.expense = Expense.objects.create(
            owner=self.josh, description="Cabin", actual=300, currency="EUR", date=date(2027, 7, 12)
        )
        self.expense.split_with.add(self.liam)
        self.client.force_login(self.josh)

    def invite_and_sign_up(self):
        resp = self.client.post(
            reverse("travel:contact_invite", args=[self.liam.pk]), {"email": "liam@example.com"}
        )
        self.assertRedirects(resp, reverse("travel:people"))
        msg = mail.outbox[-1]
        self.assertIn("1 of your plans", msg.body)
        link = re.search(r"http://testserver(/invite/\S+/)", msg.body).group(1)
        self.client.logout()
        self.client.get(link)
        self.client.post(
            reverse("account_signup"),
            {
                "email": "liam@example.com",
                "username": "liam",
                "password1": "a-long-pass-123",
                "password2": "a-long-pass-123",
            },
        )
        return User.objects.get(username="liam")

    def test_plans_move_to_the_new_account(self):
        user = self.invite_and_sign_up()
        person = user.person
        self.assertFalse(Person.objects.filter(pk=self.liam.pk).exists())
        [stay] = Stay.objects.filter(person=person)
        self.assertEqual(
            (stay.place, stay.start_date, stay.notes), (self.cardiff, date(2027, 7, 1), "")
        )
        self.assertEqual(stay.visibility, "private")
        self.assertEqual(Event.objects.get(person=person).stay, stay)
        self.assertEqual(list(self.joint.companions.all()), [person])
        self.assertEqual(KnownPerson.objects.get(owner=self.josh).person, person)
        self.assertEqual(list(self.expense.split_with.all()), [person])
        # Josh's own stay is untouched.
        self.assertTrue(Stay.objects.filter(pk=self.joint.pk, person=self.josh.person).exists())

    def test_only_your_own_contacts(self):
        eve = make_user("eve")
        self.assertEqual(invites.create(eve, "liam@example.com", contact=self.liam), (None, None))
        self.client.force_login(eve)
        resp = self.client.post(
            reverse("travel:contact_invite", args=[self.liam.pk]), {"email": "liam@example.com"}
        )
        self.assertEqual(resp.status_code, 404)

    def test_contact_page_offers_the_invite(self):
        invite = props(self.client, reverse("travel:contact_edit", args=[self.liam.pk]))["invite"]
        self.assertEqual((invite["name"], invite["stays"]), ("Liam", 1))
        self.assertEqual(invite["url"], reverse("travel:contact_invite", args=[self.liam.pk]))
