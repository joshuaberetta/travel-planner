"""Shared pots: a pot of two accounts, what each owes, labels and totals,
payments that are never spending, who sees what, and moving a group trip's
costs in. Every name, place and amount here is made up."""

from datetime import UTC, date
from decimal import Decimal as D

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import costs, group, mcp, pots, trips
from travel.models import Expense, Trip

from . import pages
from .factories import follow, make_group_trip, make_user


class Base(TestCase):
    def setUp(self):
        self.alex, self.robin, self.sam = make_user("alex"), make_user("robin"), make_user("sam")
        follow(self.alex, self.robin)
        self.pot = pots.create(self.alex, "Alex and Robin")
        group.accept(self.robin, group.invite_user(self.alex, self.pot, self.robin))
        self.m = {m.user.username: m for m in group.joined(self.pot)}

    def call(self, user, tool, scopes=("read", "write", "budget"), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            user,
            set(scopes),
        )
        if "error" in reply:
            return reply["error"]
        result = reply["result"]
        return {"error": result} if result.get("isError") else result["structuredContent"]

    def failed(self, reply) -> bool:
        return bool(reply.get("code") or reply.get("error"))

    def net(self, currency="EUR") -> dict:
        names = {m.pk: name for name, m in self.m.items()}
        return {names[k]: v for k, v in costs.balances(self.pot).get(currency, {}).items()}

    def cost(self, user, **arguments):
        arguments.setdefault("currency", "EUR")
        arguments.setdefault("date", "2027-03-07")
        reply = self.call(user, "save_group_cost", code=self.pot.code, **arguments)
        self.assertFalse(self.failed(reply), reply)
        return reply["saved"]


class LeavingTheSiteTests(Base):
    """Deleting an account doesn't change what the others owe each other."""

    def test_costs_and_shares_stay_under_someone_who_left(self):
        from travel import account_data

        self.cost(self.alex, description="Groceries", amount=60)
        self.cost(self.robin, description="Train", amount=40)
        before = self.net()
        self.assertEqual(before, {"alex": D("10"), "robin": D("-10")})
        account_data.delete_account(self.robin)
        pot = Trip.objects.get(pk=self.pot.pk)
        self.assertEqual(pot.costs.count(), 2)
        self.assertEqual(self.net(), before)
        gone = pot.members.get(pk=self.m["robin"].pk)
        self.assertIsNone(gone.user)
        self.assertEqual((gone.status, gone.email), ("left", ""))
        self.client.force_login(self.alex)
        page = pages.props(self.client, reverse("travel:group_costs", args=[pot.code]))
        self.assertIn("Someone who left", pages.text(page))
        # Their name is nowhere but in the title the pot was given.
        shown = pages.text(page).replace(pot.title, "")
        self.assertNotIn("robin", shown.lower())

    def test_the_owner_leaving_hands_the_pot_on_with_its_costs(self):
        from travel import account_data

        self.cost(self.alex, description="Groceries", amount=60)
        self.cost(self.robin, description="Train", amount=40)
        before = self.net()
        account_data.delete_account(self.alex)
        pot = Trip.objects.get(pk=self.pot.pk)
        self.assertEqual(pot.owner, self.robin)
        self.assertEqual(pot.costs.count(), 2)
        self.assertEqual(self.net(), before)
        self.client.force_login(self.robin)
        page = pages.props(self.client, reverse("travel:group_costs", args=[pot.code]))
        self.assertIn("Someone who left", pages.text(page))

    def test_a_pot_its_owner_ended_stays_for_the_others(self):
        from travel import account_data, money

        self.cost(self.alex, description="Groceries", amount=60)
        self.cost(self.robin, description="Train", amount=40)
        group.stop_sharing(self.alex, self.pot)

        def robins():
            return sorted((r.description, r.actual) for r in money.pot_rows(self.robin))

        before, owed = robins(), self.net()
        self.assertEqual(before, [("Groceries", D(30)), ("Train", D(20))])
        account_data.delete_account(self.alex)
        pot = Trip.objects.get(pk=self.pot.pk)
        self.assertEqual((pot.owner, pot.shared, pot.notes), (self.robin, False, ""))
        self.assertEqual((robins(), self.net()), (before, owed))
        gone = pot.members.get(pk=self.m["alex"].pk)
        self.assertEqual((gone.user, gone.email, gone.status), (None, "", "left"))

    def test_a_member_leaving_an_ended_pot_changes_nothing_for_its_owner(self):
        from travel import account_data

        self.cost(self.alex, description="Groceries", amount=60)
        group.stop_sharing(self.alex, self.pot)
        before = self.net()
        account_data.delete_account(self.robin)
        self.assertEqual(Trip.objects.get(pk=self.pot.pk).costs.count(), 1)
        self.assertEqual(self.net(), before)

    def test_an_ended_trip_without_costs_goes_with_its_owner(self):
        from travel import account_data

        group.stop_sharing(self.alex, self.pot)
        account_data.delete_account(self.alex)
        self.assertFalse(Trip.objects.filter(pk=self.pot.pk).exists())

    def test_a_member_with_no_costs_leaves_no_trace(self):
        from travel import account_data

        account_data.delete_account(self.robin)
        self.assertFalse(self.pot.members.filter(pk=self.m["robin"].pk).exists())


class BalanceTests(Base):
    def test_the_four_checks_from_the_request(self):
        code = self.pot.code
        # Robin pays 90.00 for a hotel, split equally: both see it, Alex owes 45.00.
        self.cost(self.robin, description="Hotel in Lisbon", amount=90, category="lodging")
        for user in (self.alex, self.robin):
            seen = self.call(user, "get_pot", code=code)
            self.assertEqual([c["description"] for c in seen["costs"]], ["Hotel in Lisbon"])
        self.assertEqual(self.net(), {"robin": D("45.00"), "alex": D("-45.00")})
        # Alex pays 30.00 for something only for Robin: Robin owes Alex 30.00 more.
        self.cost(self.alex, description="Robin's ferry", amount=30, parts=[{"who": "robin"}])
        self.assertEqual(self.net(), {"robin": D("15.00"), "alex": D("-15.00")})
        # Alex pays Robin 15.00 back: the balance moves by 15.00, the year's spending doesn't.
        before = self.call(self.alex, "get_pot", code=code)["by_year"]
        paid = self.call(
            self.alex,
            "record_group_payment",
            **{"code": code, "from": "alex", "to": "robin", "amount": 15, "currency": "EUR"},
        )
        self.assertFalse(self.failed(paid), paid)
        self.assertEqual(self.net(), {})
        after = self.call(self.alex, "get_pot", code=code)
        self.assertEqual(after["by_year"], before)
        self.assertEqual(after["by_year"], {"2027": "120.00"})
        self.assertEqual((after["spent"], after["currency"]), ("120.00", "EUR"))

    def test_something_only_for_whoever_paid_owes_nobody_anything(self):
        self.cost(self.alex, description="Alex's haircut", amount=25, parts=[{"who": "alex"}])
        self.assertEqual(self.net(), {})
        self.assertEqual(self.call(self.robin, "get_pot", code=self.pot.code)["spent"], "25.00")

    def test_either_can_log_what_the_other_paid(self):
        saved = self.cost(self.alex, description="Groceries", amount=40, paid_by="robin")
        self.assertEqual(saved["paid_by"], "robin")
        self.assertEqual(self.net(), {"robin": D("20.00"), "alex": D("-20.00")})


class LabelTests(Base):
    def test_a_label_or_none_and_totals_by_label_month_year_and_category(self):
        code = self.pot.code
        label = self.call(
            self.alex,
            "save_pot_label",
            code=code,
            name="Lisbon",
            start="2027-03-01",
            end="2027-03-10",
        )["saved"]
        self.cost(self.alex, description="Tram", amount=10, label="Lisbon", category="transport")
        # No label given: the one whose dates hold the day.
        self.assertEqual(self.cost(self.robin, description="Dinner", amount=60)["label"], "Lisbon")
        # No label at all: counts in the month and the year, and in no trip.
        plain = self.cost(self.robin, description="Phone plan", amount=20, date="2027-04-02")
        self.assertNotIn("label", plain)
        seen = self.call(self.robin, "get_pot", code=code)
        self.assertEqual(seen["by_label"], {"(no trip)": "20.00", "Lisbon": "70.00"})
        self.assertEqual(seen["by_month"], {"2027-03": "70.00", "2027-04": "20.00"})
        self.assertEqual(seen["by_year"], {"2027": "90.00"})
        self.assertEqual(seen["by_category"]["transport"], "10.00")
        # Between two dates, and by label: the totals follow, the balance stays whole.
        april = self.call(self.robin, "get_pot", code=code, start="2027-04-01", end="2027-04-30")
        self.assertEqual((april["spent"], len(april["costs"])), ("20.00", 1))
        self.assertEqual(april["balances"], seen["balances"])
        only = self.call(self.alex, "get_pot", code=code, label=str(label["id"]))
        self.assertEqual(only["spent"], "70.00")
        # An explicit empty label means none, also on a day a label covers.
        none = self.cost(self.alex, description="Gift", amount=5, label="")
        self.assertNotIn("label", none)

    def test_an_unknown_label_names_the_ones_there_are(self):
        pots.save_label(self.alex, self.pot, "Porto")
        reply = self.call(
            self.alex,
            "save_group_cost",
            code=self.pot.code,
            description="Taxi",
            amount=9,
            currency="EUR",
            label="Oporto",
        )
        self.assertTrue(self.failed(reply))
        self.assertIn("Porto", str(reply))
        self.assertEqual(self.pot.costs.count(), 0)

    def test_a_label_name_is_used_once_and_dates_run_forwards(self):
        pots.save_label(self.alex, self.pot, "Porto")
        with self.assertRaises(pots.PotError):
            pots.save_label(self.robin, self.pot, "porto")
        with self.assertRaises(pots.PotError):
            pots.save_label(self.robin, self.pot, "Faro", "2027-05-09", "2027-05-01")

    def test_a_dry_run_makes_the_same_checks_and_saves_nothing(self):
        args = {"code": self.pot.code, "description": "Taxi", "amount": 9, "currency": "EUR"}
        bad = self.call(self.alex, "save_group_cost", dry_run=True, label="Nowhere", **args)
        self.assertTrue(self.failed(bad))
        good = self.call(self.alex, "save_group_cost", dry_run=True, **args)
        self.assertEqual([p["amount"] for p in good["parts"]], ["4.50", "4.50"])
        self.assertEqual(self.pot.costs.count(), 0)


class PrivacyTests(Base):
    def test_a_third_account_sees_nothing(self):
        self.cost(self.alex, description="Dinner", amount=60)
        code = self.pot.code
        self.assertEqual(self.call(self.sam, "list_pots")["pots"], [])
        for tool, extra in (
            ("get_pot", {}),
            ("get_group_costs", {}),
            ("save_pot_label", {"name": "Mine"}),
            ("save_group_cost", {"description": "x", "amount": 1, "currency": "EUR"}),
        ):
            self.assertTrue(self.failed(self.call(self.sam, tool, code=code, **extra)), tool)
        self.client.force_login(self.sam)
        self.assertEqual(
            self.client.get(reverse("travel:group_costs", args=[code])).status_code, 404
        )
        self.assertEqual(self.pot.costs.count(), 1)

    def test_money_needs_the_budget_scope(self):
        reply = self.call(self.alex, "list_pots", scopes=("read", "write"))
        self.assertTrue(self.failed(reply))

    def test_a_pot_is_nobodys_trip(self):
        mine = Trip.objects.create(owner=self.alex, title="Azores")
        self.assertEqual(
            [s.trip.title for part in trips.list_trips(self.alex) for s in part], ["Azores"]
        )
        self.assertEqual(list(group.my_trips(self.alex)), [])
        self.assertEqual([p.title for p in pots.my_pots(self.robin)], ["Alex and Robin"])
        listed = self.call(self.alex, "list_trips")
        self.assertIn(mine.title, str(listed))
        self.assertNotIn("Alex and Robin", str(listed))
        self.assertNotIn("Alex and Robin", str(self.call(self.alex, "list_group_trips")))
        self.assertEqual(self.call(self.alex, "list_pots")["pots"][0]["name"], "Alex and Robin")

    def test_what_is_private_stays_private(self):
        from travel.models import Expense

        Expense.objects.create(
            owner=self.alex,
            description="Secret gift",
            date=date(2027, 3, 7),
            actual=80,
            currency="EUR",
        )
        self.cost(self.alex, description="Dinner", amount=60)
        seen = self.call(self.robin, "get_pot", code=self.pot.code)
        self.assertNotIn("Secret gift", str(seen))
        self.assertNotIn("Secret gift", str(self.call(self.robin, "get_budget", year=2027)))


class StartTests(Base):
    def test_starting_and_inviting_through_the_connector(self):
        follow(self.robin, self.sam)
        dry = self.call(self.robin, "create_pot", name="Flat", invite=["sam"], dry_run=True)
        self.assertIn("sam", dry["would"])
        self.assertEqual(pots.my_pots(self.robin).count(), 1)
        made = self.call(self.robin, "create_pot", name="Flat", invite=["sam"])
        flat = pots.get_pot(self.robin, made["code"])
        self.assertEqual([m.user.username for m in group.pending(flat)], ["sam"])
        # Not in until they accept: no costs, and not in the split.
        self.assertTrue(self.failed(self.call(self.sam, "get_pot", code=flat.code)))
        group.accept(self.sam, group.pending(flat).get())
        self.assertEqual(len(self.call(self.sam, "get_pot", code=flat.code)["people"]), 2)

    def test_a_stranger_cannot_be_invited_and_nothing_is_started(self):
        reply = self.call(self.robin, "create_pot", name="Flat", invite=["sam"])
        self.assertTrue(self.failed(reply))
        self.assertEqual(pots.my_pots(self.robin).count(), 1)

    def test_the_page_shows_this_month_this_year_and_by_trip(self):
        today = timezone.localdate()
        pots.save_label(self.alex, self.pot, "Lisbon", today, today)
        self.cost(self.alex, description="Tram", amount=10, date=today.isoformat())
        self.cost(self.alex, description="Gift", amount=5, date=today.isoformat(), label="")
        self.client.force_login(self.robin)
        props = pages.props(self.client, reverse("travel:group_costs", args=[self.pot.code]))
        pot = props["pot"]
        self.assertEqual(pot["month"], [{"amount": "15.00", "currency": "EUR"}])
        self.assertEqual(pot["year"], [{"amount": "15.00", "currency": "EUR"}])
        self.assertEqual([b["name"] for b in pot["by_label"]], ["Lisbon", "No trip"])
        self.assertEqual(props["form"]["labels"][0][1], "Lisbon")
        # The trip page of a pot is its costs; Money lists the pot.
        trip_page = self.client.get(reverse("travel:group_trip", args=[self.pot.code]))
        self.assertRedirects(trip_page, reverse("travel:group_costs", args=[self.pot.code]))
        money = pages.props(self.client, reverse("travel:money"))
        self.assertEqual([p["title"] for p in money["pots"]["list"]], ["Alex and Robin"])

    def test_starting_one_on_the_page_and_adding_a_cost_with_a_label(self):
        self.client.force_login(self.alex)
        made = self.client.post(reverse("travel:pot_new"), {"name": "Road trip"})
        pot = pots.my_pots(self.alex).get(title="Road trip")
        self.assertRedirects(made, reverse("travel:group_people", args=[pot.code]))
        here = reverse("travel:group_costs", args=[pot.code])
        self.client.post(here, {"do": "label", "name": "Coast", "start": "", "end": ""})
        label = pots.labels(pot).get()
        me = group.joined(pot).get()
        self.client.post(
            here,
            {
                "do": "add",
                "description": "Fuel",
                "amount": "50",
                "currency": "EUR",
                "date": "2027-06-01",
                "category": "transport",
                "paid_by": me.pk,
                "split": "equal",
                f"in_{me.pk}": "on",
                "label": label.pk,
            },
        )
        self.assertEqual(pot.costs.get().label, label)


class MoveTests(Base):
    def setUp(self):
        super().setUp()
        self.trip = make_group_trip(self.alex, title="Sicily", members=[self.robin])
        t = {m.user.username: m for m in group.joined(self.trip)}
        for payer, amount, parts in (
            ("alex", "90.00", ("alex", "robin")),
            ("robin", "30.00", ("alex",)),
        ):
            costs.save_cost(
                self.alex,
                self.trip,
                {
                    "description": "Stay",
                    "amount": amount,
                    "currency": "EUR",
                    "date": date(2027, 5, 2),
                    "paid_by": t[payer].pk,
                    "split": "equal",
                    "parts": {t[k].pk: None for k in parts},
                },
            )
        costs.record_payment(self.robin, self.trip, t["robin"].pk, t["alex"].pk, "5", "EUR")
        self.t = t

    def trip_net(self) -> dict:
        names = {m.pk: name for name, m in self.t.items()}
        return {names[k]: v for k, v in costs.balances(self.trip).get("EUR", {}).items()}

    def test_the_balances_move_over_unchanged_under_a_label(self):
        before = self.trip_net()
        self.assertEqual(before, {"alex": D("10.00"), "robin": D("-10.00")})
        dry = self.call(
            self.alex,
            "move_costs_to_pot",
            from_code=self.trip.code,
            pot_code=self.pot.code,
            dry_run=True,
        )
        self.assertIn("3 costs", dry["would"])
        self.assertEqual(self.pot.costs.count(), 0)
        moved = self.call(
            self.alex, "move_costs_to_pot", from_code=self.trip.code, pot_code=self.pot.code
        )
        self.assertFalse(self.failed(moved), moved)
        self.assertEqual(self.net(), before)
        self.assertEqual(self.trip_net(), {})
        seen = self.call(self.robin, "get_pot", code=self.pot.code)
        self.assertEqual(seen["by_label"], {"Sicily": "120.00"})

    def test_only_the_organiser_moves_and_everyone_has_to_be_in_the_pot(self):
        reply = self.call(
            self.robin, "move_costs_to_pot", from_code=self.trip.code, pot_code=self.pot.code
        )
        self.assertTrue(self.failed(reply))
        follow(self.alex, self.sam)
        solo = pots.create(self.alex, "Just me")
        reply = self.call(
            self.alex, "move_costs_to_pot", from_code=self.trip.code, pot_code=solo.code
        )
        self.assertTrue(self.failed(reply))
        self.assertIn("robin", str(reply))
        self.assertEqual(self.trip.costs.count(), 3)


class QuickEntryTests(Base):
    def quick(self, user, **arguments):
        return self.call(user, "save_group_cost", code=self.pot.code, **arguments)

    def test_an_amount_and_a_few_words_are_enough(self):
        from .factories import make_place, make_stay

        today = timezone.localdate()
        make_stay(self.alex.person, make_place("Kyoto", 35.0, 135.7, "JP"), today, today)
        self.assertEqual(self.alex.profile.home_currency, "EUR")
        reply = self.quick(self.alex, amount=3000, description="dinner")
        saved = reply["saved"]
        self.assertEqual(
            (saved["amount"], saved["currency"], saved["category"], saved["date"]),
            ("3000.00", "JPY", "food", today.isoformat()),
        )
        self.assertEqual(saved["paid_by"], "alex")
        self.assertEqual([p["amount"] for p in saved["parts"]], ["1500.00", "1500.00"])
        # One line on what was saved, naming what was filled in.
        self.assertIn("3,000.00 JPY", reply["summary"])
        for word in ("JPY, the currency where you are staying", "paid by you", "today"):
            self.assertIn(word, reply["summary"])
        # Robin has no stay that day: the pot's last currency, said as such.
        other = self.quick(self.robin, amount=12, description="Sunscreen at the pharmacy")
        self.assertEqual(
            (other["saved"]["currency"], other["saved"]["category"]), ("JPY", "health")
        )
        self.assertIn("as on the last cost", other["summary"])

    def test_one_receipt_with_a_part_for_one_person_is_one_entry(self):
        reply = self.quick(
            self.alex,
            amount=80,
            currency="EUR",
            description="Shop",
            only_for=[{"who": "robin", "amount": 20}],
        )
        self.assertEqual(self.pot.costs.count(), 1)
        self.assertEqual(
            {p["who"]: p["amount"] for p in reply["saved"]["parts"]},
            {"alex": "30.00", "robin": "50.00"},
        )
        self.assertEqual(self.net(), {"alex": D("50.00"), "robin": D("-50.00")})
        over = self.quick(
            self.alex,
            amount=10,
            currency="EUR",
            description="x",
            only_for=[{"who": "robin", "amount": 20}],
        )
        self.assertTrue(self.failed(over))

    def test_anyone_fixes_and_removes_and_it_can_be_undone_and_is_seen(self):
        made = self.quick(self.alex, amount=40, currency="EUR", description="Tapas")["saved"]
        fixed = self.quick(self.robin, cost_id=made["id"], amount=45)
        self.assertEqual(fixed["saved"]["amount"], "45.00")
        self.assertEqual(self.net(), {"alex": D("22.50"), "robin": D("-22.50")})
        gone = self.call(self.robin, "delete_group_cost", code=self.pot.code, cost_id=made["id"])
        self.assertIn("restore_group_cost", gone["note"])
        seen = self.call(self.alex, "get_pot", code=self.pot.code)
        self.assertEqual((seen["costs"], seen["spent"], seen["balances"]), ([], "0.00", []))
        self.assertEqual([r["removed_by"] for r in seen["removed"]], ["robin"])
        back = self.call(self.robin, "restore_group_cost", code=self.pot.code, cost_id=made["id"])
        self.assertEqual(back["restored"]["amount"], "45.00")
        self.assertEqual(self.net(), {"alex": D("22.50"), "robin": D("-22.50")})
        # Alex sees each change and who made it.
        changes = self.call(self.alex, "get_pot", code=self.pot.code)["changes"]
        said = [(c["who"], c["what"].split(":")[0]) for c in changes][:4]
        self.assertEqual(
            said,
            [
                ("robin", "put back a cost"),
                ("robin", "removed a cost"),
                ("robin", "changed a cost"),
                ("alex", "added a cost"),
            ],
        )
        self.assertIn("(was 40.00 EUR)", changes[2]["what"])
        # On the page too, with a way back.
        self.call(self.robin, "delete_group_cost", code=self.pot.code, cost_id=made["id"])
        self.client.force_login(self.alex)
        here = reverse("travel:group_costs", args=[self.pot.code])
        pot = pages.props(self.client, here)["pot"]
        self.assertEqual(
            [(r["description"], r["by"]) for r in pot["removed"]], [("Tapas", "robin")]
        )
        self.client.post(here, {"do": "restore", "id": made["id"]})
        self.assertEqual(self.pot.costs.filter(deleted_at__isnull=True).count(), 1)

    def test_the_same_reference_twice_is_one_expense(self):
        args = {"currency": "EUR", "description": "Train", "external_ref": "<msg-1@mail.example>"}
        first = self.quick(self.alex, amount=30, **args)
        again = self.quick(self.alex, amount=32, **args)
        self.assertTrue(again["updated_by_reference"])
        self.assertEqual(again["saved"]["id"], first["saved"]["id"])
        self.assertEqual([str(c.amount) for c in self.pot.costs.all()], ["32.00"])
        # A private expense too.
        own = {"description": "Visa", "actual": 50, "external_ref": "<msg-2@mail.example>"}
        self.call(self.alex, "add_expense", **own)
        twice = self.call(self.alex, "add_expense", **{**own, "actual": 55})
        self.assertTrue(twice["matched_existing"])
        self.assertEqual([str(e.actual) for e in self.alex.expenses.all()], ["55.00"])

    def test_a_likely_duplicate_is_not_saved_until_the_user_confirms(self):
        args = {"amount": 18, "currency": "EUR", "date": "2027-03-07"}
        self.quick(self.alex, description="Lunch", **args)
        # The other member logs the same amount the next day: a warning, nothing saved.
        for dry in (True, False):
            reply = self.quick(
                self.robin, description="Lunch out", dry_run=dry, **{**args, "date": "2027-03-08"}
            )
            self.assertIs(reply["saved"], False)
            self.assertEqual([c["description"] for c in reply["possible_duplicate"]], ["Lunch"])
        self.assertEqual(self.pot.costs.count(), 1)
        sure = self.quick(self.robin, description="Lunch out", confirm_duplicate=True, **args)
        self.assertEqual(sure["saved"]["description"], "Lunch out")
        self.assertEqual(self.pot.costs.count(), 2)
        # Two days apart, or another amount, is not a duplicate.
        far = self.quick(self.robin, description="Lunch", **{**args, "date": "2027-03-11"})
        self.assertNotIn("possible_duplicate", far)

    def test_a_dry_run_makes_the_same_checks(self):
        bad = self.quick(self.alex, amount=5, currency="EURO", description="x", dry_run=True)
        self.assertTrue(self.failed(bad))
        none = self.quick(self.alex, amount=5, currency="EUR", dry_run=True)
        self.assertTrue(self.failed(none))
        good = self.quick(self.alex, amount=5, description="coffee", currency="EUR", dry_run=True)
        self.assertEqual((good["dry_run"], self.pot.costs.count()), (True, 0))
        self.assertIn("category food, from the words", good["filled_in"])

    def test_the_three_new_categories_everywhere(self):
        for category in ("groceries", "health", "shopping"):
            saved = self.quick(
                self.alex, amount=len(category), currency="EUR", description="x", category=category
            )
            self.assertEqual(saved["saved"]["category"], category)
            own = self.call(
                self.alex,
                "add_expense",
                description="y",
                actual=len(category) + 0.5,
                category=category,
            )
            self.assertEqual(own["item"]["category"], category)

    def test_a_group_trip_keeps_its_own_rules(self):
        trip = make_group_trip(self.alex, title="Sicily", members=[self.robin])
        t = {m.user.username: m for m in group.joined(trip)}
        cost = costs.save_cost(
            self.alex,
            trip,
            {
                "description": "Stay",
                "amount": "90",
                "currency": "EUR",
                "date": date(2027, 5, 2),
                "paid_by": t["alex"].pk,
                "split": "equal",
                "parts": {t["alex"].pk: None, t["robin"].pk: None},
            },
        )
        self.assertFalse(costs.can_change(self.robin, cost))
        again = self.call(
            self.robin,
            "save_group_cost",
            code=trip.code,
            description="Stay",
            amount=90,
            currency="EUR",
            date="2027-05-02",
        )
        self.assertNotIn("possible_duplicate", again)
        costs.delete_cost(self.alex, cost)
        self.assertFalse(type(cost).objects.filter(pk=cost.pk).exists())


class CountedOnceTests(Base):
    """A member's own budget counts their share of a pot's costs, once."""

    YEAR = {"start": "2027-01-01", "end": "2027-12-31"}

    def spent(self, user) -> str:
        return self.call(user, "get_budget", **self.YEAR)["totals"]["spent"]

    def booking(self, owner, **kw):
        from datetime import datetime

        from .factories import make_booking

        kw.setdefault("starts_at", datetime(2027, 6, 10, 15, 0, tzinfo=UTC))
        kw.setdefault("cost", D("200.00"))
        kw.setdefault("currency", "EUR")
        return make_booking(owner, kind="lodging", title="Harbour rooms", **kw)

    def test_a_shared_booking_counts_as_each_ones_share(self):
        booking = self.booking(self.alex)
        self.assertEqual(self.spent(self.alex), "200.00")
        reply = self.call(self.alex, "save_group_cost", code=self.pot.code, booking_id=booking.pk)
        saved = reply["saved"]
        # Nothing was retyped.
        self.assertEqual(
            (saved["amount"], saved["currency"], saved["date"], saved["category"]),
            ("200.00", "EUR", "2027-06-10", "lodging"),
        )
        self.assertIn("your share", reply["your_budget"])
        self.assertEqual(self.spent(self.alex), "100.00")
        self.assertEqual(self.spent(self.robin), "100.00")
        self.assertEqual(self.spent(self.sam), "0.00")
        self.assertEqual(self.net(), {"alex": D("100.00"), "robin": D("-100.00")})
        # In the budget it reads as a share in the pot, and Robin gets no booking.
        mine = self.call(self.alex, "get_budget", **self.YEAR)["items"]
        self.assertEqual([i["shared_pot"]["title"] for i in mine], ["Alex and Robin"])
        theirs = self.call(self.robin, "get_budget", **self.YEAR)["items"]
        self.assertEqual([(i["booking_id"], i["spent"]) for i in theirs], [(None, "100.00")])
        self.assertNotIn("booking", str(self.call(self.robin, "get_pot", code=self.pot.code)))
        # Taking it out of the pot puts the full price back; putting it back halves it again.
        self.call(self.robin, "delete_group_cost", code=self.pot.code, cost_id=saved["id"])
        self.assertEqual((self.spent(self.alex), self.spent(self.robin)), ("200.00", "0.00"))
        self.call(self.alex, "restore_group_cost", code=self.pot.code, cost_id=saved["id"])
        self.assertEqual((self.spent(self.alex), self.spent(self.robin)), ("100.00", "100.00"))

    def test_any_pot_cost_counts_as_ones_share_whoever_paid(self):
        add = {"code": self.pot.code, "currency": "EUR", "date": "2027-03-07"}
        self.call(self.robin, "save_group_cost", description="Hotel", amount=90, **add)
        self.call(
            self.alex,
            "save_group_cost",
            description="Ferry",
            amount=30,
            parts=[{"who": "robin"}],
            **add,
        )
        self.assertEqual((self.spent(self.alex), self.spent(self.robin)), ("45.00", "75.00"))
        # Paying each other back is not spending.
        self.call(
            self.alex,
            "record_group_payment",
            code=self.pot.code,
            **{
                "from": "alex",
                "to": "robin",
                "amount": 15,
                "currency": "EUR",
                "date": "2027-03-08",
            },
        )
        self.assertEqual((self.spent(self.alex), self.spent(self.robin)), ("45.00", "75.00"))
        # A group trip's costs count the same way: each member's own share.
        trip = make_group_trip(self.alex, title="Sicily", members=[self.robin])
        self.call(
            self.alex,
            "save_group_cost",
            code=trip.code,
            description="Car",
            amount=60,
            **{k: v for k, v in add.items() if k != "code"},
        )
        self.assertEqual((self.spent(self.alex), self.spent(self.robin)), ("75.00", "105.00"))

    def test_only_ones_own_priced_booking_once(self):
        booking = self.booking(self.alex)
        theirs = self.call(self.robin, "save_group_cost", code=self.pot.code, booking_id=booking.pk)
        self.assertTrue(self.failed(theirs))
        unpriced = self.booking(self.alex, cost=None)
        none = self.call(self.alex, "save_group_cost", code=self.pot.code, booking_id=unpriced.pk)
        self.assertTrue(self.failed(none))
        dry = self.call(
            self.alex, "save_group_cost", code=self.pot.code, booking_id=booking.pk, dry_run=True
        )
        self.assertEqual((dry["dry_run"], self.pot.costs.count()), (True, 0))
        self.call(self.alex, "save_group_cost", code=self.pot.code, booking_id=booking.pk)
        for dry_run in (True, False):
            twice = self.call(
                self.alex,
                "save_group_cost",
                code=self.pot.code,
                booking_id=booking.pk,
                confirm_duplicate=True,
                dry_run=dry_run,
            )
            self.assertTrue(self.failed(twice))
        self.assertEqual(self.pot.costs.count(), 1)
        trip = make_group_trip(self.alex, title="Sicily", members=[self.robin])
        other = self.booking(self.alex)
        on_trip = self.call(self.alex, "save_group_cost", code=trip.code, booking_id=other.pk)
        self.assertTrue(self.failed(on_trip))

    def test_on_the_pages(self):
        booking = self.booking(self.alex)
        self.client.force_login(self.alex)
        here = reverse("travel:group_costs", args=[self.pot.code])
        offered = pages.props(self.client, here)["pot"]["bookings"]
        self.assertEqual([(b["id"], b["price"]) for b in offered], [(booking.pk, "200.00 EUR")])
        self.client.post(here, {"do": "booking", "id": booking.pk})
        self.assertEqual(pages.props(self.client, here)["pot"]["bookings"], [])
        rows = pages.props(self.client, reverse("travel:money") + "?year=2027")["rows"]
        self.assertEqual(
            [(r["pot"]["title"], r["actual"]) for r in rows], [("Alex and Robin", "100.00 EUR")]
        )
        # Robin is offered none of Alex's bookings.
        self.client.force_login(self.robin)
        self.assertEqual(pages.props(self.client, here)["pot"]["bookings"], [])


class OneCurrencyTests(Base):
    """A pot's balance and totals are in one currency; each cost keeps its own."""

    RATES = {"USD": D("1.25"), "JPY": D("160")}  # per euro, made up

    def setUp(self):
        super().setUp()
        from unittest import mock

        from .. import money

        def fetch(day):
            # No rates on the 9th, as on a day the source skips.
            return None if day == date(2026, 3, 9) else dict(self.RATES)

        patcher = mock.patch.object(money, "_fetch", side_effect=fetch)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.call(self.alex, "set_pot_currency", code=self.pot.code, currency="USD")
        self.add = {"code": self.pot.code, "date": "2026-03-07"}

    def cost(self, user, **arguments):
        return self.call(user, "save_group_cost", **{**self.add, **arguments})

    def pot_now(self, user=None):
        return self.call(user or self.alex, "get_pot", code=self.pot.code)

    def test_euro_yen_and_lari_show_one_balance_in_the_pots_currency(self):
        self.cost(self.alex, description="Hotel", amount=80, currency="EUR")  # 100.00 USD
        self.cost(self.robin, description="Sushi", amount=3200, currency="JPY")  # 25.00 USD
        lari = self.cost(
            self.alex, description="Taxi", amount=50, currency="GEL", charged_amount=18
        )
        self.assertEqual(lari["in_pot_currency"], "18.00 USD")
        self.assertEqual(lari["saved"]["charged"], "18.00 USD")
        seen = self.pot_now()
        self.assertEqual((seen["currency"], seen["spent"]), ("USD", "143.00"))
        # Each cost keeps what was entered.
        self.assertEqual(
            seen["spent_as_entered"], {"EUR": "80.00", "GEL": "50.00", "JPY": "3200.00"}
        )
        kept = {c["description"]: (c["amount"], c["currency"]) for c in seen["costs"]}
        self.assertEqual(kept["Taxi"], ("50.00", "GEL"))
        # One balance: Alex paid 118.00 of 143.00, so is owed 46.50.
        self.assertEqual(
            [(b["who"], b["balance"], b["currency"]) for b in seen["balances"]],
            [("alex", "46.50", "USD"), ("robin", "-46.50", "USD")],
        )
        self.assertEqual(
            [(s["from"], s["to"], s["amount"], s["currency"]) for s in seen["to_settle"]],
            [("robin", "alex", "46.50", "USD")],
        )
        self.assertEqual((seen["approximate"], seen["left_out"]), (False, []))
        # The page says the same.
        self.client.force_login(self.robin)
        page = pages.props(self.client, reverse("travel:group_costs", args=[self.pot.code]))
        self.assertEqual([b["currency"] for b in page["balances"]], ["USD"])
        self.assertEqual(page["balances"][0]["settle"][0]["amount"], "46.50")
        self.assertEqual(page["pot"]["currency"], "USD")

    def test_a_cost_with_no_rate_is_saved_and_said_to_be_left_out(self):
        self.cost(self.alex, description="Hotel", amount=80, currency="EUR")
        for dry in (True, False):
            lari = self.cost(self.alex, description="Taxi", amount=50, currency="GEL", dry_run=dry)
            self.assertFalse(self.failed(lari))
        self.assertIn("no rate for GEL", lari["no_rate"])
        seen = self.pot_now(self.robin)
        # Nothing breaks: the total and the balance show, and say what they leave out.
        self.assertEqual(seen["spent"], "100.00")
        self.assertEqual([b["balance"] for b in seen["balances"]], ["50.00", "-50.00"])
        self.assertEqual(
            [(c["description"], c["amount"], c["currency"]) for c in seen["left_out"]],
            [("Taxi", "50.00", "GEL")],
        )
        self.assertTrue(next(c for c in seen["costs"] if c["description"] == "Taxi")["left_out"])
        self.client.force_login(self.robin)
        page = pages.props(self.client, reverse("travel:group_costs", args=[self.pot.code]))
        self.assertEqual([c["description"] for c in page["pot"]["left_out"]], ["Taxi"])
        # Giving a rate once is enough: this cost counts, and so does the next
        # one in lari, with no question, marked approximate.
        self.cost(self.alex, cost_id=lari["saved"]["id"], rate=0.4)
        again = self.cost(self.robin, description="Bread", amount=10, currency="GEL")
        self.assertEqual((again["in_pot_currency"], again["approximate"]), ("4.00 USD", True))
        self.assertNotIn("no_rate", again)
        seen = self.pot_now()
        self.assertEqual(
            (seen["spent"], seen["left_out"], seen["approximate"]), ("124.00", [], True)
        )

    def test_a_day_with_no_rate_uses_the_nearest_earlier_one_marked_approximate(self):
        self.cost(self.alex, description="Hotel", amount=80, currency="EUR")
        late = self.cost(
            self.alex, description="Train", amount=40, currency="EUR", date="2026-03-09"
        )
        self.assertEqual((late["in_pot_currency"], late["approximate"]), ("50.00 USD", True))
        seen = self.pot_now()
        self.assertEqual((seen["spent"], seen["approximate"]), ("150.00", True))
        rough = {c["description"]: c.get("approximate", False) for c in seen["costs"]}
        self.assertEqual(rough, {"Hotel": False, "Train": True})

    def test_a_second_source_fills_in_what_the_first_does_not_publish(self):
        from unittest import mock

        from django.test import override_settings

        from .. import money

        reply = mock.Mock()
        reply.json.return_value = {"date": "2026-03-07", "eur": {"gel": 3.125, "btc": 0.00002}}
        with (
            override_settings(FX_SECOND_URL="https://rates.example/{date}/eur.json"),
            mock.patch.object(money.requests, "get", return_value=reply) as get,
        ):
            lari = self.cost(self.alex, description="Taxi", amount=50, currency="GEL")
            self.cost(self.alex, description="Bread", amount=10, currency="GEL")
        self.assertEqual(get.call_args.args[0], "https://rates.example/2026-03-07/eur.json")
        self.assertEqual(get.call_count, 1)  # asked once for the day
        # 50 GEL / 3.125 * 1.25 = 20.00 USD, at the day's own rate.
        self.assertEqual(lari["in_pot_currency"], "20.00 USD")
        self.assertNotIn("approximate", lari)
        self.assertEqual(self.pot_now()["spent"], "24.00")

    def test_the_currency_can_change_and_only_members_change_it(self):
        self.cost(self.alex, description="Hotel", amount=80, currency="EUR")
        self.assertEqual(self.pot_now()["spent"], "100.00")
        dry = self.call(
            self.robin, "set_pot_currency", code=self.pot.code, currency="EUR", dry_run=True
        )
        self.assertEqual((dry["dry_run"], self.pot_now()["currency"]), (True, "USD"))
        self.call(self.robin, "set_pot_currency", code=self.pot.code, currency="EUR")
        seen = self.pot_now()
        self.assertEqual((seen["currency"], seen["spent"]), ("EUR", "80.00"))
        for bad in (
            self.call(self.sam, "set_pot_currency", code=self.pot.code, currency="USD"),
            self.call(self.alex, "set_pot_currency", code=self.pot.code, currency="ZZZ"),
        ):
            self.assertTrue(self.failed(bad))
        self.client.force_login(self.alex)
        here = reverse("travel:group_costs", args=[self.pot.code])
        self.client.post(here, {"do": "currency", "currency": "JPY"})
        self.assertEqual(self.pot_now()["currency"], "JPY")
        # A new pot starts in its maker's home currency.
        self.assertEqual(pots.currency(pots.create(self.alex, "Another")), "EUR")

    def test_a_group_trip_stays_per_currency(self):
        trip = make_group_trip(self.alex, title="Sicily", members=[self.robin])
        for amount, currency in ((80, "EUR"), (3200, "JPY")):
            self.call(
                self.alex,
                "save_group_cost",
                code=trip.code,
                description="x",
                amount=amount,
                currency=currency,
                date="2026-03-07",
            )
        seen = self.call(self.alex, "get_group_costs", code=trip.code)
        self.assertEqual(seen["spent"], {"EUR": "80.00", "JPY": "3200.00"})
        self.assertEqual(sorted({b["currency"] for b in seen["balances"]}), ["EUR", "JPY"])
        charged = self.call(
            self.alex,
            "save_group_cost",
            code=trip.code,
            description="y",
            amount=5,
            currency="GEL",
            charged_amount=2,
        )
        self.assertTrue(self.failed(charged))


class AlreadyEnteredTests(Base):
    """The website asks before the same expense is there twice."""

    def own(self, user, **more):
        self.client.force_login(user)
        data = {
            "description": "Dinner",
            "category": "food",
            "date": "2027-03-07",
            "actual": "42.50",
            "currency": "EUR",
            "paid_by": user.person.pk,
            **more,
        }
        return pages.post_page(self.client, reverse("travel:expense_create"), data)

    def pot_cost(self, user, amount="42.50", payer=None, **more):
        self.client.force_login(user)
        payer = payer or self.m[user.username]
        data = {
            "do": "add",
            "description": "Dinner",
            "amount": amount,
            "currency": "EUR",
            "date": "2027-03-07",
            "category": "food",
            "paid_by": payer.pk,
            "split": "equal",
            **{f"in_{m.pk}": "on" for m in self.m.values()},
            **more,
        }
        return pages.post_page(
            self.client, reverse("travel:group_costs", args=[self.pot.code]), data
        )

    def asked(self, response) -> list:
        self.assertEqual(response.status_code, 422)
        return response.json()["props"]["duplicate"]

    def test_twice_as_an_own_expense(self):
        self.assertEqual(self.own(self.alex).status_code, 302)
        [line] = self.asked(self.own(self.alex))
        self.assertIn("in your own expenses", line)
        self.assertEqual(Expense.objects.filter(owner=self.alex).count(), 1)
        self.assertEqual(self.own(self.alex, confirm_duplicate="1").status_code, 302)
        self.assertEqual(Expense.objects.filter(owner=self.alex).count(), 2)

    def test_an_own_expense_then_the_same_in_the_pot(self):
        self.own(self.alex)
        [line] = self.asked(self.pot_cost(self.alex))
        self.assertIn("in your own expenses", line)
        self.assertEqual(costs.costs(self.pot).count(), 0)

    def test_twice_in_one_pot_and_by_two_people(self):
        self.assertEqual(self.pot_cost(self.robin, amount="60").status_code, 302)
        # Alex enters the dinner Robin paid for and already entered.
        [line] = self.asked(self.pot_cost(self.alex, amount="60", payer=self.m["robin"]))
        self.assertIn("Alex and Robin", line)
        self.assertEqual(costs.costs(self.pot).count(), 1)
        self.assertEqual(self.net()["alex"], D("-30.00"))
        self.pot_cost(self.alex, amount="60", payer=self.m["robin"], confirm_duplicate="1")
        self.assertEqual(costs.costs(self.pot).count(), 2)

    def test_nobody_is_shown_another_persons_own_expense(self):
        self.own(self.robin)
        self.assertEqual(self.pot_cost(self.alex).status_code, 302)
        self.assertEqual(self.own(self.sam).status_code, 302)


class PartPaymentTests(Base):
    def test_a_part_payment_leaves_the_rest_and_keeps_the_total(self):
        self.cost(self.robin, amount=60, description="Dinner", paid_by="robin")
        spent = costs.totals(self.pot)
        self.assertEqual(self.net(), {"alex": D("-30.00"), "robin": D("30.00")})
        costs.record_payment(
            self.alex, self.pot, self.m["alex"].pk, self.m["robin"].pk, "12.50", "EUR"
        )
        self.assertEqual(self.net(), {"alex": D("-17.50"), "robin": D("17.50")})
        self.assertEqual(costs.totals(self.pot), spent)


class EndedPotTests(Base):
    def test_money_still_says_what_is_owed_after_a_pot_ends(self):
        self.cost(self.robin, amount=120, description="Dinner", paid_by="robin")
        group.stop_sharing(self.alex, self.pot)
        self.client.force_login(self.alex)
        [ended] = pages.props(self.client, reverse("travel:money"))["pots"]["ended"]
        self.assertEqual(ended["title"], "Alex and Robin")
        self.assertEqual(ended["lines"], ["You owe robin 60.00 EUR"])
        self.client.force_login(self.robin)
        [ended] = pages.props(self.client, reverse("travel:money"))["pots"]["ended"]
        self.assertEqual(ended["lines"], ["alex owes you 60.00 EUR"])
        # Someone who was never in it sees nothing of it.
        self.client.force_login(self.sam)
        self.assertEqual(pages.props(self.client, reverse("travel:money"))["pots"]["ended"], [])

    def test_a_settled_pot_says_nothing_once_ended(self):
        self.cost(self.robin, amount=120, description="Dinner", paid_by="robin")
        costs.record_payment(
            self.alex, self.pot, self.m["alex"].pk, self.m["robin"].pk, "60", "EUR"
        )
        group.stop_sharing(self.alex, self.pot)
        self.client.force_login(self.alex)
        self.assertEqual(pages.props(self.client, reverse("travel:money"))["pots"]["ended"], [])


class SmallThingsTests(Base):
    def test_a_cost_left_on_other_is_filed_by_its_words(self):
        self.client.force_login(self.alex)
        people = {f"in_{m.pk}": "on" for m in self.m.values()}
        for words, kind in (("Groceries", "groceries"), ("dinner", "food"), ("Thing", "other")):
            pages.post_page(
                self.client,
                reverse("travel:group_costs", args=[self.pot.code]),
                {
                    "do": "add",
                    "description": words,
                    "amount": str(10 + len(words)),
                    "currency": "EUR",
                    "date": "2027-03-07",
                    "category": "other",
                    "paid_by": self.m["alex"].pk,
                    "split": "equal",
                    **people,
                },
            )
            self.assertEqual(costs.costs(self.pot).get(description=words).category, kind)
        response = pages.post_page(
            self.client,
            reverse("travel:expense_create"),
            {
                "description": "Dinner by the river",
                "category": "other",
                "date": "2027-03-09",
                "actual": "31",
                "currency": "EUR",
                "paid_by": self.alex.person.pk,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Expense.objects.get(owner=self.alex).category, "food")

    def test_a_booking_added_from_a_stay_starts_on_that_places_clock(self):
        from .factories import make_place, make_stay

        stay = make_stay(self.alex.person, make_place("Lisbon", 38.72, -9.14, "PT"))
        self.client.force_login(self.alex)
        form = pages.props(self.client, reverse("travel:booking_create") + f"?stay={stay.pk}")[
            "form"
        ]
        self.assertEqual(form["fields"]["start_tz"]["value"], "Europe/Lisbon")
