"""Budgets. Everyone and every amount here is made up. The clock stands at
25 December 2026, and Ana's home currency is the one her costs are in."""

import datetime as dt
from decimal import Decimal as D
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import account_data, budgets, mcp, money
from travel.models import Budget, Expense, Trip

from . import pages
from .factories import follow, make_contact, make_stay, make_user


def at(day):
    """The clock moved to noon on `day`, for what is saved or read inside."""
    when = timezone.make_aware(dt.datetime.combine(day, dt.time(12)))
    return mock.patch.object(timezone, "now", return_value=when)


class Base(TestCase):
    def setUp(self):
        self.ana = make_user("ana")
        self.bo = make_user("bo")
        self.cur = self.ana.profile.home_currency

    def spend(self, amount, day, category="other", user=None, **more):
        return Expense.objects.create(
            owner=user or self.ana,
            description=more.pop("description", "Made up"),
            date=dt.date.fromisoformat(day),
            actual=D(str(amount)),
            currency=self.cur,
            category=category,
            **more,
        )

    def lines(self, state):
        return {
            ("rest" if line.rest else line.key): (line.amount, line.spent, line.booked, line.left)
            for line in state.lines
        }


class CountingTests(Base):
    def test_a_month_overall_per_category_and_everything_else(self):
        self.spend(40, "2026-12-05", "food")
        self.spend(10, "2026-12-06", "food", own_category="Coffee")
        self.spend(30, "2026-12-07", "groceries")
        self.spend(20, "2026-12-28", "lodging")  # still to come
        self.spend(99, "2026-11-30", "food")  # another month
        budgets.save_all(self.ana, [("", 500), ("Eating out", 100), ("coffee", 20)])
        state = budgets.status(self.ana)
        got = self.lines(state)
        self.assertEqual(got[""], (D(500), D(80), D(20), D(400)))
        # Coffee counts inside eating out, and on its own line: once overall.
        self.assertEqual(got["food"], (D(100), D(50), D(0), D(50)))
        self.assertEqual(got["Coffee"], (D(20), D(10), D(0), D(10)))
        coffee = next(line for line in state.lines if line.key == "Coffee")
        self.assertEqual(coffee.inside, "Eating out")
        # Everything else is the total less eating out; coffee is inside that.
        self.assertEqual(got["rest"], (D(400), D(30), D(20), D(350)))
        self.assertEqual(state.days_left, 7)  # 25 to 31 December
        self.assertEqual(state.per_day, D("57.14"))

    def test_only_the_users_share_and_no_work_that_is_paid_back(self):
        dinner = self.spend(60, "2026-12-10", "food")
        dinner.split_with.add(make_contact(self.ana, "Lian"), make_contact(self.ana, "Fay"))
        self.spend(200, "2026-12-11", "transport", is_work=True, claim="reimbursable")
        self.spend(15, "2026-12-12", "food", is_work=True)  # work, but hers to pay
        budgets.save_all(self.ana, [("", 300)])
        overall = budgets.status(self.ana).overall
        self.assertEqual((overall.spent, overall.left), (D(35), D(265)))

    def test_rent_paid_ahead_lands_in_the_months_it_is_for(self):
        self.spend(
            620,
            "2026-11-20",
            "lodging",
            covers_from=dt.date(2026, 12, 1),
            covers_to=dt.date(2027, 1, 31),
        )
        budgets.save_all(self.ana, [("", 1000)])
        december = budgets.status(self.ana).overall
        self.assertEqual(december.spent + december.booked, D(310))
        january = budgets.status(self.ana, month=dt.date(2027, 1, 1)).overall
        self.assertEqual(january.spent + january.booked, D(310))
        self.assertIsNone(budgets.status(self.ana, month=dt.date(2026, 11, 1)))

    def test_changing_the_monthly_budget_leaves_past_months_as_they_were(self):
        with at(dt.date(2026, 10, 3)):
            budgets.save_all(self.ana, [("", 300), ("food", 80)])
        budgets.save_all(self.ana, [("", 500)])  # food goes, the total grows
        october = self.lines(budgets.status(self.ana, month=dt.date(2026, 10, 1)))
        self.assertEqual((october[""][0], october["food"][0]), (D(300), D(80)))
        self.assertEqual(
            self.lines(budgets.status(self.ana, month=dt.date(2026, 11, 1)))[""][0], 300
        )
        now = self.lines(budgets.status(self.ana))
        self.assertEqual((now[""][0], "food" in now), (D(500), False))
        self.assertIsNone(budgets.status(self.ana, month=dt.date(2026, 9, 1)))
        # Taken away altogether: nothing from this month on, October untouched.
        budgets.remove_line(self.ana, "")
        self.assertIsNone(budgets.status(self.ana))
        self.assertIsNotNone(budgets.status(self.ana, month=dt.date(2026, 10, 1)))

    def test_a_trip_counts_all_of_it_and_planned_lines_are_not_added_on_top(self):
        trip = Trip.objects.create(owner=self.ana, title="Island loop")
        make_stay(
            self.ana.person, start=dt.date(2026, 12, 20), end=dt.date(2026, 12, 30), trip=trip
        )
        self.spend(300, "2026-08-02", "transport", trip=trip)  # paid months ahead
        self.spend(45, "2026-12-21", "food", trip=trip)
        Expense.objects.create(
            owner=self.ana,
            description="A guess",
            date=dt.date(2026, 12, 22),
            planned=D(900),
            currency=self.cur,
            trip=trip,
        )
        self.assertEqual(budgets.suggest_trip(self.ana, trip, self.cur), D(900))
        budgets.save_all(self.ana, [("", 1000), ("food", 200)], trip=trip)
        state = budgets.status(self.ana, trip=trip)
        got = self.lines(state)
        self.assertEqual(got[""], (D(1000), D(345), D(0), D(655)))
        self.assertEqual(got["food"][3], D(155))
        self.assertEqual(state.days_left, 6)  # 25 to 30 December
        # The month's budget is its own view of the same spending.
        budgets.save_all(self.ana, [("", 400)])
        self.assertEqual(budgets.status(self.ana).overall.spent, D(45))
        self.assertEqual(budgets.status(self.ana, trip=trip).overall.amount, D(1000))

    def test_nearly_used_and_passed(self):
        self.spend(85, "2026-12-02", "food")
        self.spend(60, "2026-12-03", "shopping")
        budgets.save_all(self.ana, [("food", 100), ("shopping", 50), ("health", 40)])
        signs = {line.key: (line.near, line.over) for line in budgets.status(self.ana).signs}
        self.assertEqual(signs, {"food": (True, False), "shopping": (False, True)})

    def test_what_is_refused(self):
        for lines in ([("", "lots")], [("", -5)], [("", 0)]):
            with self.assertRaises(budgets.BudgetError):
                budgets.save_all(self.ana, lines)
        with self.assertRaises(budgets.BudgetError):
            budgets.save_all(self.ana, [("", 10)], currency="ZZZ")
        self.assertEqual(Budget.objects.count(), 0)


class PageTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.ana)
        self.trip = Trip.objects.create(owner=self.ana, title="Island loop")

    def test_without_a_budget_only_a_way_to_set_one(self):
        card = pages.props(self.client, reverse("travel:money"))["budget"]
        self.assertEqual(card["lines"], [])
        self.assertEqual(card["edit_url"], reverse("travel:budget"))
        trip = pages.props(self.client, reverse("travel:trip_detail", args=[self.trip.code]))
        self.assertEqual(
            trip["budget"]["edit_url"], f"{reverse('travel:budget')}?trip={self.trip.pk}"
        )

    def test_set_it_on_the_page_and_see_the_bars(self):
        self.spend(40, "2026-12-05", "food")
        self.spend(20, "2026-12-28", "lodging")
        lines = '[{"category": "food", "amount": "100"}, {"category": "", "amount": ""}]'
        self.client.post(
            reverse("travel:budget"), {"total": "500", "currency": self.cur, "lines": lines}
        )
        card = pages.props(self.client, reverse("travel:money"))["budget"]
        overall, food, rest = card["lines"]
        self.assertTrue(overall["overall"])
        self.assertEqual((overall["spent_part"], overall["booked_part"]), (8, 4))
        self.assertEqual(
            (food["label"], food["left"], food["over"]), ("Eating out", "60.00", False)
        )
        self.assertEqual((rest["key"], rest["amount"]), ("rest", "400.00"))
        self.assertEqual(card["days_left"], 7)
        form = pages.props(self.client, reverse("travel:budget"))
        self.assertEqual(
            (form["total"], form["lines"]), ("500", [{"category": "food", "amount": "100"}])
        )
        # A past year shows no budget card; the page still works.
        self.assertIsNone(
            pages.props(self.client, reverse("travel:money") + "?year=2025")["budget"]
        )
        self.client.post(reverse("travel:budget"), {"do": "remove"})
        self.assertEqual(pages.props(self.client, reverse("travel:money"))["budget"]["lines"], [])

    def test_a_trips_budget_stands_in_for_its_planned_lines(self):
        Expense.objects.create(
            owner=self.ana,
            description="A guess",
            date=dt.date(2026, 12, 22),
            planned=D(900),
            actual=D(100),
            currency=self.cur,
            trip=self.trip,
        )
        page = reverse("travel:trip_detail", args=[self.trip.code])
        totals = pages.props(self.client, page)["totals"]
        self.assertEqual((totals["planned"], totals["has_planned"]), ("900.00", True))
        edit = f"{reverse('travel:budget')}?trip={self.trip.pk}"
        self.assertIn("900", pages.props(self.client, edit)["hint"])
        self.client.post(edit, {"total": "1200", "currency": self.cur, "lines": "[]"})
        # With a budget set, its card says what is left and "Planned" steps aside.
        props = pages.props(self.client, page)
        self.assertFalse(props["totals"]["has_planned"])
        overall = props["budget"]["lines"][0]
        self.assertEqual((overall["amount"], overall["left"]), ("1,200.00", "1,100.00"))
        other = Trip.objects.create(owner=self.ana, title="Next one")
        copies = pages.props(self.client, f"{reverse('travel:budget')}?trip={other.pk}")["copies"]
        self.assertEqual([(c["title"], c["total"]) for c in copies], [("Island loop", "1200")])

    def test_a_wrong_amount_changes_nothing(self):
        budgets.save_all(self.ana, [("", 300)])
        self.client.post(reverse("travel:budget"), {"total": "plenty", "lines": "[]"})
        self.assertEqual(budgets.monthly(self.ana)[0].amount, D(300))

    def test_a_starting_figure_from_the_last_months(self):
        self.assertEqual(budgets.suggest_monthly(self.ana, self.cur), {})
        self.spend(410, "2026-11-10", "food")
        self.spend(380, "2026-10-10", "food")
        self.spend(95, "2026-10-12", "groceries")
        got = budgets.suggest_monthly(self.ana, self.cur)
        self.assertEqual((got[""], got["food"], got["groceries"]), (D(440), D(400), D(50)))


class OnlyTheOwnerTests(Base):
    def setUp(self):
        super().setUp()
        self.trip = Trip.objects.create(owner=self.ana, title="Island loop")
        budgets.save_all(self.ana, [("", 500), ("food", 100)])
        budgets.save_all(self.ana, [("", 2500)], trip=self.trip)
        follow(self.bo, self.ana, level="full")

    def test_someone_else_sees_and_changes_nothing(self):
        self.client.force_login(self.bo)
        self.assertEqual(pages.props(self.client, reverse("travel:money"))["budget"]["lines"], [])
        edit = f"{reverse('travel:budget')}?trip={self.trip.pk}"
        self.assertEqual(self.client.get(edit).status_code, 404)
        self.assertEqual(self.client.post(edit, {"total": "1", "lines": "[]"}).status_code, 404)
        self.assertEqual(budgets.for_trip(self.ana, self.trip)[0].amount, D(2500))
        self.assertIsNone(self.call(self.bo, "list_budgets")["monthly"])
        with self.assertRaises(mcp.RpcError):
            self.call(self.bo, "save_budget", amount=5, trip_id=self.trip.pk)

    def test_signed_out_and_without_the_budget_scope(self):
        self.assertEqual(self.client.get(reverse("travel:budget")).status_code, 302)
        listed = {
            t["name"] for t in mcp._tools_list(self.ana, {"read", "write"}, {}, "mcp")["tools"]
        }
        self.assertFalse(listed & {"list_budgets", "save_budget", "remove_budget"})

    def test_in_the_export_and_gone_with_the_account(self):
        data = account_data.export(self.ana)
        self.assertEqual(len(data["budgets"]), 3)
        self.assertNotIn("budgets", str(account_data.export(self.bo).get("budgets") or ""))
        self.ana.delete()
        self.assertEqual(Budget.objects.count(), 0)

    def call(self, user, name, **arguments):
        import json

        out = mcp._tools_call(
            user, {"read", "write", "budget"}, {"name": name, "arguments": arguments}, "mcp"
        )
        return json.loads(out["content"][0]["text"])


class ConnectorTests(OnlyTheOwnerTests):
    def test_set_ask_and_remove_by_voice(self):
        self.spend(40, "2026-12-05", "food")
        got = self.call(self.ana, "save_budget", amount=150, category="Eating out", dry_run=True)
        self.assertTrue(got["dry_run"])
        self.assertEqual(budgets.monthly(self.ana)[1].amount, D(100))  # nothing changed
        self.call(self.ana, "save_budget", amount=150, category="Eating out")
        food = self.call(self.ana, "list_budgets")["monthly"]["lines"][1]
        self.assertEqual(
            (food["budget"], food["spent"], food["left"]), ("150.00", "40.00", "110.00")
        )
        added = self.call(
            self.ana,
            "add_expense",
            description="Lunch",
            actual=30,
            currency=self.cur,
            category="food",
            date="2026-12-24",
        )
        left = {(b["budget"], b["for"]): b["left"] for b in added["budgets_left"]}
        self.assertEqual(
            left, {("2026-12", "everything"): "430.00", ("2026-12", "Eating out"): "80.00"}
        )
        month = self.call(self.ana, "get_budget", start="2026-12-01", end="2026-12-31")
        self.assertEqual(month["budget_set"]["lines"][0]["left"], "430.00")
        trip = self.call(self.ana, "get_budget", trip_id=self.trip.pk)
        self.assertEqual(trip["budget_set"]["lines"][0]["budget"], "2500.00")
        self.assertNotIn("budget_set", self.call(self.ana, "get_budget", year=2026))
        gone = self.call(self.ana, "remove_budget", category="food")
        self.assertTrue(gone["removed"])
        self.assertEqual(len(gone["budget"]["lines"]), 1)
        self.call(self.ana, "remove_budget", all=True, trip_id=self.trip.pk)
        self.assertEqual(self.call(self.ana, "list_budgets")["trips"], [])


class LiveTestFixesTests(Base):
    """What a round of testing on the live site turned up (28 Dec 2026)."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.ana)

    def group_cost(self, trip, amount, day="2026-12-20", payer=None):
        from travel import costs

        payer = payer or self.ana
        member = trip.members.get(user=payer)
        return costs.save_cost(
            payer,
            trip,
            {
                "description": "Made-up dinner",
                "amount": amount,
                "currency": self.cur,
                "date": day,
                "paid_by": member.pk,
                "parts": {m.pk: None for m in trip.members.all()},
            },
        )

    def test_a_group_trips_shared_cost_counts_as_each_ones_share(self):
        from .factories import make_group_trip

        kit = make_user("kit")
        trip = make_group_trip(self.ana, title="Made-up ridge walk", members=[self.bo, kit])
        budgets.save_all(self.ana, [("", 777)], trip=trip)
        budgets.save_all(self.ana, [("", 1000)])
        self.group_cost(trip, 90, payer=self.bo)
        on_trip = budgets.status(self.ana, trip=trip).overall
        self.assertEqual((on_trip.spent, on_trip.amount), (D(30), D(777)))
        self.assertEqual(budgets.status(self.ana).overall.spent, D(30))
        year = money.total(
            money.rows_for(self.ana, dt.date(2026, 1, 1), dt.date(2026, 12, 31)), self.cur
        )
        self.assertEqual((year.actual, year.shared), (D(30), D(30)))
        # The others count their own thirds, whoever paid; a payment between them is no cost.
        for other in (self.bo, kit):
            self.assertEqual(money.total(money.rows_for(other), self.cur).actual, D(30))

    def test_moved_into_a_pot_it_is_counted_once(self):
        from travel import pots

        from .factories import make_group_trip

        trip = make_group_trip(self.ana, title="Made-up ridge walk", members=[self.bo])
        pot = make_group_trip(self.ana, title="Made-up kitty", members=[self.bo])
        pot.pot = True
        pot.save()
        self.group_cost(trip, 80)
        self.assertEqual(money.total(money.rows_for(self.ana), self.cur).actual, D(40))
        pots.move_costs(self.ana, trip, pot)
        self.assertEqual(money.total(money.rows_for(self.ana), self.cur).actual, D(40))

    def test_amounts_are_read_as_people_type_them(self):
        fifteen_hundred = ["1,500", "1.500", "1 500", "1500", "1\u202f500", "1'500"]
        for text in fifteen_hundred:
            self.assertEqual(budgets.read_amount(text), D(1500), text)
        for text in ["1500.50", "1500,50", "1.500,50", "1,500.50", "1 500,50"]:
            self.assertEqual(budgets.read_amount(text), D("1500.50"), text)
        self.assertEqual(budgets.read_amount("1,500,000"), D(1500000))
        self.assertEqual(budgets.read_amount("12,5"), D("12.5"))
        self.assertEqual(budgets.read_amount("0.500"), D("0.500"))
        self.assertEqual(budgets.read_amount(1500.5), D("1500.5"))
        for unclear in [
            "1,5000",
            "1500,500",
            "1.50.0",
            "12,",
            ",5",
            "plenty",
            "",
            "1,500,00",
            "-3",
        ]:
            self.assertIsNone(budgets.read_amount(unclear), unclear)

    def test_the_form_saves_what_was_meant_in_every_language(self):
        url = reverse("travel:budget")
        for lang in ("en", "es", "fr", "ar"):
            for typed in ("1,500", "1.500", "1 500"):
                self.client.post(
                    url, {"total": typed, "lines": "[]"}, headers={"accept-language": lang}
                )
                self.assertEqual(budgets.monthly(self.ana)[0].amount, D(1500), (lang, typed))
        said = self.client.post(url, {"total": "1,5000", "lines": "[]"}, follow=True)
        self.assertContains(said, "Write the amount as a number")
        self.assertEqual(budgets.monthly(self.ana)[0].amount, D(1500))

    def test_an_empty_form_saves_nothing_and_says_so(self):
        url = reverse("travel:budget")
        said = self.client.post(url, {"total": "", "lines": "[]"}, follow=True)
        self.assertContains(said, "Type an amount first.")
        self.assertNotContains(said, "Budget saved.")
        self.assertEqual(budgets.monthly(self.ana), [])
        # Emptying a budget that was there takes it away, and says that.
        budgets.save_all(self.ana, [("", 300)])
        said = self.client.post(url, {"total": " ", "lines": "[]"}, follow=True)
        self.assertContains(said, "Budget removed.")
        self.assertEqual(budgets.monthly(self.ana), [])

    def test_too_large_says_too_large_and_an_unknown_category_names_yours(self):
        with self.assertRaisesMessage(budgets.BudgetError, "too large"):
            budgets.save_line(self.ana, "999999999999999999")
        self.spend(4, "2026-12-03", "food", own_category="Coffee")
        with self.assertRaisesMessage(budgets.BudgetError, "Your own are: Coffee"):
            budgets.save_line(self.ana, 50, category="Cofee")
        self.assertEqual(budgets.monthly(self.ana), [])

    def test_planned_amounts_are_never_called_a_budget(self):
        self.spend(150, "2026-12-05", planned=D(100))
        totals = pages.props(self.client, reverse("travel:money"))["totals"]
        self.assertEqual((totals["has_planned"], totals["over_planned"]), (True, True))
        self.assertNotIn("has_budget", totals)
        self.assertNotIn("over_budget", totals)
        # With nothing planned, the tables carry no planned figure at all.
        Expense.objects.filter(owner=self.ana).update(planned=None)
        props = pages.props(self.client, reverse("travel:money"))
        self.assertFalse(props["totals"]["has_planned"])
        self.assertEqual({row["planned"] for row in props["categories"]}, {""})

    def test_home_has_a_line_for_the_month_and_a_running_trip(self):
        from .factories import make_place, make_stay

        home = reverse("travel:dashboard")
        self.assertEqual(pages.props(self.client, home)["budget_lines"], [])
        budgets.save_all(self.ana, [("", 200), ("food", 50)])
        self.spend(170, "2026-12-05", "groceries")
        self.spend(60, "2026-12-06", "food")
        trip = Trip.objects.create(owner=self.ana, title="Made-up coast")
        make_stay(
            self.ana.person,
            make_place("Faro", 37.02, -7.93, "PT"),
            dt.date(2026, 12, 20),
            dt.date(2026, 12, 30),
            trip=trip,
        )
        later = Trip.objects.create(owner=self.ana, title="Made-up hills")
        make_stay(
            self.ana.person,
            make_place("Braga", 41.55, -8.42, "PT"),
            dt.date(2027, 2, 1),
            dt.date(2027, 2, 5),
            trip=later,
        )
        budgets.save_all(self.ana, [("", 400)], trip=trip)
        budgets.save_all(self.ana, [("", 400)], trip=later)
        self.spend(400, "2026-12-21", trip=trip)
        month, running = pages.props(self.client, home)["budget_lines"]
        self.assertEqual(
            (month["title"], month["over"], month["spent"]), ("December", True, "630.00")
        )
        self.assertEqual(
            (running["title"], running["used_up"], running["near"]), ("Made-up coast", True, False)
        )
        # One nearly used says so, and a category over while the total is fine is named.
        Expense.objects.filter(owner=self.ana).exclude(category="food").delete()
        month = pages.props(self.client, home)["budget_lines"][0]
        self.assertEqual(
            (month["over"], month["also"], month["also_over"]), (False, "Eating out", True)
        )
