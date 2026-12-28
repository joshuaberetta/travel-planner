"""A friend someone privately split a cost with deletes their account: the
cost stays split, under "Someone who left" and without their name."""

from decimal import Decimal as D

from django.urls import reverse

from travel import account_data, contacts, money, services, visa
from travel.models import Change, Expense, Person

from . import pages
from .factories import follow, make_contact, make_user
from .test_budgets import Base


class LeaverTests(Base):
    """Ana's own costs, split with Robin and Sam, who have accounts, and Kit,
    a contact of hers."""

    def setUp(self):
        super().setUp()
        self.robin, self.sam = make_user("robin"), make_user("sam")
        for friend in (self.robin, self.sam):
            follow(self.ana, friend)
        self.kit = make_contact(self.ana, "Kit")
        self.me = self.ana.person

    def split(self, amount, *people, paid_by=None, **more):
        e = self.spend(amount, "2026-12-05", paid_by=paid_by or self.me, **more)
        e.split_with.set(people)
        return e

    def owed(self):
        rows, _left_out = money.balances(self.ana, self.cur)
        return sorted((b.name, b.amount) for b in rows)

    def share(self, e):
        return round(money.own_share(Expense.objects.get(pk=e.pk)) * e.actual, 2)

    def test_an_equal_split_with_one_friend_stays(self):
        e = self.split(60, self.robin.person)
        account_data.delete_account(self.robin)
        self.assertEqual(self.owed(), [("Someone who left", D(30))])
        self.assertEqual(self.share(e), D(30))

    def test_two_friends_by_amount_stay_two_people(self):
        robin, sam = self.robin.person, self.sam.person
        parts = {"me": "20", str(robin.pk): "50", str(sam.pk): "30"}
        e = self.split(100, robin, sam, split_mode="amount", split_parts=parts)
        account_data.delete_account(self.robin)
        self.assertEqual(self.owed(), [("Someone who left", D(50)), ("sam", D(30))])
        account_data.delete_account(self.sam)
        self.assertEqual(self.owed(), [("Someone who left", D(30)), ("Someone who left", D(50))])
        self.assertEqual(self.share(e), D(20))

    def test_what_was_settled_or_a_treat_stays_so(self):
        settled = self.split(60, self.robin.person)
        settled.settled_with.add(self.robin.person)
        treat = self.split(40, self.robin.person, given="gift")
        treat.lost_with.add(self.robin.person)
        account_data.delete_account(self.robin)
        self.assertEqual(self.owed(), [])
        self.assertEqual((self.share(settled), self.share(treat)), (D(30), D(40)))
        treat.refresh_from_db()
        self.assertEqual(treat.given, "gift")

    def test_what_they_paid_is_still_owed_to_them(self):
        self.split(60, self.robin.person, paid_by=self.robin.person)
        account_data.delete_account(self.robin)
        self.assertEqual(self.owed(), [("Someone who left", D(-30))])

    def test_one_stand_in_for_each_owner(self):
        for _again in range(2):
            self.split(60, self.robin.person)
        theirs = self.spend(10, "2026-12-05", user=self.bo, paid_by=self.bo.person)
        theirs.split_with.add(self.robin.person)
        account_data.delete_account(self.robin)
        self.assertEqual(self.owed(), [("Someone who left", D(60))])
        self.assertEqual(Person.objects.filter(left=True, owner=self.ana).count(), 1)
        self.assertEqual(Person.objects.filter(left=True, owner=self.bo).count(), 1)

    def test_nobody_stands_in_where_nothing_was_split(self):
        self.split(60, self.kit)
        account_data.delete_account(self.robin)
        self.assertFalse(Person.objects.filter(left=True).exists())

    def test_their_name_is_kept_nowhere_and_the_stand_in_is_no_contact(self):
        e = self.split(60, self.robin.person)
        account_data.delete_account(self.robin)
        self.client.force_login(self.ana)
        for name, args in (("people", []), ("money", []), ("expense_edit", [e.code])):
            text = pages.text(pages.props(self.client, reverse(f"travel:{name}", args=args)))
            self.assertNotIn("robin", text.lower())
            (self.assertNotIn if name == "people" else self.assertIn)("Someone who left", text)
        other = Person.objects.get(left=True)
        self.assertNotIn(other, visa.travellers(self.ana))
        page = self.client.get(reverse("travel:contact_edit", args=[other.pk]))
        self.assertEqual(page.status_code, 404)
        self.assertIn("Someone who left", str(account_data.export(self.ana)))

    def test_the_owner_decides_it_will_not_come_back(self):
        e = self.split(60, self.robin.person)
        account_data.delete_account(self.robin)
        self.client.force_login(self.ana)
        other = Person.objects.get(left=True)
        self.client.post(reverse("travel:settle", args=[other.pk]), {"lost": "1"})
        self.assertEqual((self.owed(), self.share(e)), ([], D(60)))

    def test_an_earlier_change_can_still_be_undone(self):
        e = self.split(60, self.robin.person)
        services.save_expense(self.ana, {"actual": "80"}, e)
        account_data.delete_account(self.robin)
        services.undo(self.ana, Change.objects.get(user=self.ana, kind="expense"))
        self.assertEqual(self.owed(), [("Someone who left", D(30))])

    def test_a_private_record_of_them_keeps_its_own_name(self):
        record = make_contact(self.ana, "R. from the climbing gym")
        contacts.link(record, self.robin)
        account_data.delete_account(self.robin)
        record.refresh_from_db()
        self.assertEqual((record.name, record.left), ("R. from the climbing gym", False))

    def test_in_the_owners_language(self):
        self.ana.profile.language = "es"
        self.ana.profile.save()
        self.split(60, self.robin.person)
        account_data.delete_account(self.robin)
        self.assertEqual(self.owed(), [("Alguien que ya no está", D(30))])


class StillOnItTests(Base):
    def test_saving_a_cost_keeps_someone_no_longer_followed(self):
        robin = make_user("robin")
        link = follow(self.ana, robin)
        e = self.spend(60, "2026-12-05", paid_by=self.ana.person)
        e.split_with.add(robin.person)
        link.delete()
        services.save_expense(self.ana, {"description": "Dinner"}, e)
        self.assertEqual(list(e.split_with.all()), [robin.person])
