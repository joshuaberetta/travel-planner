"""Budgets. Everyone and every amount here is made up. The clock stands at
25 December 2026, and Ana's home currency is the one her costs are in."""

import datetime as dt
from decimal import Decimal as D
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import account_data, budgets, mcp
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
        self.assertEqual(pages.props(self.client, page)["totals"]["planned"], "900.00")
        edit = f"{reverse('travel:budget')}?trip={self.trip.pk}"
        self.assertIn("900", pages.props(self.client, edit)["hint"])
        self.client.post(edit, {"total": "1200", "currency": self.cur, "lines": "[]"})
        totals = pages.props(self.client, page)["totals"]
        self.assertEqual((totals["planned"], totals["remaining"]), ("1,200.00", "1,100.00"))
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
