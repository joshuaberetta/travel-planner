"""Budgets. Everyone and every amount here is made up. The clock stands at
25 December 2026, and Ana's home currency is the one her costs are in."""

import datetime as dt
import json
from decimal import Decimal as D
from unittest import mock

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from travel import account_data, budgets, flex, loans, mcp, mcp_money, money
from travel.language import amount_box
from travel.models import Bucket, Budget, Expense, Trip

from . import pages
from .factories import follow, full_menu, make_contact, make_stay, make_user
from .pages import props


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
            (form["total"], form["lines"]), ("500.00", [{"category": "food", "amount": "100.00"}])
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
        self.assertEqual([(c["title"], c["total"]) for c in copies], [("Island loop", "1,200.00")])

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
        full_menu(self.ana)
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


class NamedBudgetTests(Base):
    """Budgets of the user's own by name, beside the personal one."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.ana)
        self.shop = budgets.save_bucket(self.ana, "Made-up shop", "month", 400)

    def call(self, user, tool, **arguments):

        out = mcp._tools_call(
            user, {"read", "write", "budget"}, {"name": tool, "arguments": arguments}, "mcp"
        )
        return json.loads(out["content"][0]["text"])

    def personal(self, user=None):
        user = user or self.ana
        rows = money.rows_for(user, dt.date(2026, 1, 1), dt.date(2026, 12, 31))
        return money.total(rows, self.cur).actual

    def test_a_business_budget_can_count_what_the_business_pays_back(self):
        """A cost paid personally for the business and paid back by it: never
        the owner's spending, and the business's own cost when its budget
        says so. Either way the card says which."""
        self.spend(
            300, "2026-12-05", bucket=self.shop, claim="reimbursable", back_from="Made-up shop"
        )
        self.spend(50, "2026-12-06", bucket=self.shop)
        line = budgets.bucket_status(self.ana, self.shop)
        self.assertEqual((line.spent, line.back), (D(50), D(300)))
        (card,) = budgets.bucket_cards(self.ana)
        self.assertEqual(
            (card["spent"], card["back"], card["counts_back"]), ("50.00", "300.00", False)
        )
        got = self.call(
            self.ana, "save_named_budget", name="Made-up shop", count_paid_back_costs=True
        )
        self.assertEqual(got["before"]["paid_back_costs_are"], "not counted")
        self.assertEqual(
            (got["budget"]["spent"], got["budget"]["paid_back_costs_are"]),
            ("350.00", "counted in spent"),
        )
        (card,) = budgets.bucket_cards(self.ana)
        self.assertEqual(
            (card["spent"], card["back"], card["counts_back"]), ("350.00", "300.00", True)
        )
        self.assertEqual(self.personal(), 0)
        # Another change leaves the choice alone; the page can turn it off.
        self.call(self.ana, "save_named_budget", name="Made-up shop", amount=500)
        self.shop.refresh_from_db()
        self.assertTrue(self.shop.counts_back)
        edit = reverse("travel:bucket_edit", args=[self.shop.pk])
        self.assertTrue(pages.props(self.client, edit)["counts_back"])
        self.client.post(edit, {"name": "Made-up shop", "period": "month", "amount": "500"})
        self.shop.refresh_from_db()
        self.assertFalse(self.shop.counts_back)

    def test_the_personal_card_says_quietly_what_is_coming_back(self):
        budgets.save_all(self.ana, [("", 2000)])
        self.spend(1200, "2026-12-05", claim="reimbursable", back_from="Made-up employer")
        self.spend(80, "2026-12-06")
        state = budgets.status(self.ana)
        self.assertEqual((state.overall.spent, state.coming_back), (D(80), D(1200)))
        self.assertEqual(budgets.card(self.ana)["coming_back"], "1,200.00")
        got = self.call(self.ana, "list_budgets")
        self.assertEqual(got["monthly"]["coming_back_not_counted"], "1200.00")
        # Once it is back, nothing is coming any more, and it still isn't spending.
        Expense.objects.filter(actual=1200).update(claim="reimbursed")
        self.assertEqual(budgets.status(self.ana).coming_back, 0)
        self.assertEqual(budgets.status(self.ana).overall.spent, D(80))

    def test_an_expense_counts_in_its_budget_and_nowhere_else(self):
        trip = Trip.objects.create(owner=self.ana, title="Made-up fair")
        budgets.save_all(self.ana, [("", 1000)])
        budgets.save_all(self.ana, [("", 500)], trip=trip)
        self.spend(60, "2026-12-04", "food")
        stock = self.spend(120, "2026-12-05", "shopping", trip=trip, bucket=self.shop)
        self.spend(30, "2026-11-05", "fees", bucket=self.shop)  # another month
        self.assertEqual(self.personal(), D(60))
        self.assertEqual(budgets.status(self.ana).overall.spent, D(60))
        self.assertEqual(budgets.status(self.ana, trip=trip).overall.spent, D(0))
        line = budgets.bucket_status(self.ana, self.shop)
        self.assertEqual((line.spent, line.left), (D(120), D(280)))
        # Taken out again, it is personal spending like any other.
        stock.bucket = None
        stock.save()
        self.assertEqual(self.personal(), D(180))
        self.assertEqual(budgets.status(self.ana, trip=trip).overall.spent, D(120))

    def test_one_total_counts_everything_and_no_figure_only_keeps_apart(self):
        ring = budgets.save_bucket(self.ana, "Made-up wedding", "total", "12,000")
        self.spend(900, "2026-10-01", bucket=ring)
        self.spend(600, "2026-12-01", bucket=ring)
        line = budgets.bucket_status(self.ana, ring)
        self.assertEqual((line.amount, line.spent), (D(12000), D(1500)))
        loose = budgets.save_bucket(self.ana, "Made-up club", "month", "")
        self.spend(45, "2026-12-02", bucket=loose)
        card = next(c for c in budgets.bucket_cards(self.ana) if c["name"] == "Made-up club")
        self.assertEqual((card["amount"], card["spent"], card["over"]), ("", "45.00", False))

    def test_names_are_one_each_and_removing_puts_expenses_back(self):
        with self.assertRaisesMessage(budgets.BudgetError, "already have a budget"):
            budgets.save_bucket(self.ana, "made-up SHOP")
        with self.assertRaisesMessage(budgets.BudgetError, "Personal is the budget"):
            budgets.save_bucket(self.ana, "personal")
        with self.assertRaisesMessage(budgets.BudgetError, "Give the budget a name"):
            budgets.save_bucket(self.ana, "  ")
        self.spend(70, "2026-12-03", bucket=self.shop)
        self.assertEqual(self.personal(), D(0))
        self.assertEqual(budgets.remove_bucket(self.ana, self.shop), 1)
        self.assertEqual(self.personal(), D(70))
        self.assertEqual(Expense.objects.filter(owner=self.ana).count(), 1)

    def test_the_pages(self):
        self.spend(50, "2026-12-03", bucket=self.shop, description="Made-up labels")
        self.spend(20, "2026-12-03", description="Made-up lunch")
        props = pages.props(self.client, reverse("travel:money"))
        self.assertEqual([r["description"] for r in props["rows"]], ["Made-up lunch"])
        (card,) = props["buckets"]
        self.assertEqual(
            (card["name"], card["spent"], card["left"]), ("Made-up shop", "50.00", "350.00")
        )
        own = pages.props(self.client, card["url"])
        self.assertEqual([r["description"] for r in own["rows"]], ["Made-up labels"])
        self.assertEqual(own["bucket"]["name"], "Made-up shop")
        self.assertIn(f"budget={self.shop.pk}", own["add_url"])
        # The expense form offers it, starting on the one the page was for.
        form = pages.props(self.client, own["add_url"])["form"]
        self.assertEqual(str(form["fields"]["bucket"]["value"]), str(self.shop.pk))
        home = pages.props(self.client, reverse("travel:dashboard"))["budget_lines"]
        self.assertEqual([(b["title"], b["spent"]) for b in home], [("Made-up shop", "50.00")])

    def test_the_form_adds_changes_closes_and_removes(self):
        new = reverse("travel:bucket_new")
        self.client.post(new, {"name": "Made-up stall", "period": "total", "amount": "1.500"})
        stall = Bucket.objects.get(owner=self.ana, name="Made-up stall")
        self.assertEqual((stall.period, stall.amount, stall.currency), ("total", D(1500), self.cur))
        edit = reverse("travel:bucket_edit", args=[stall.pk])
        self.client.post(
            edit, {"name": "Made-up stall", "period": "total", "amount": "", "closed": "on"}
        )
        stall.refresh_from_db()
        self.assertEqual((stall.amount, stall.closed), (None, True))
        names = [c["name"] for c in pages.props(self.client, reverse("travel:money"))["buckets"]]
        self.assertEqual(names, ["Made-up shop"])
        said = self.client.post(new, {"name": "Made-up shop"}, follow=True)
        self.assertContains(said, "already have a budget")
        self.client.post(edit, {"do": "remove"})
        self.assertFalse(Bucket.objects.filter(pk=stall.pk).exists())

    def test_without_one_the_expense_form_does_not_mention_budgets(self):
        self.shop.delete()
        form = pages.props(self.client, reverse("travel:expense_create"))["form"]
        self.assertNotIn("bucket", form["fields"])

    def test_only_the_owner(self):
        self.spend(50, "2026-12-03", bucket=self.shop)
        follow(self.bo, self.ana, level="full")
        self.client.force_login(self.bo)
        for path in (
            reverse("travel:bucket_edit", args=[self.shop.pk]),
            reverse("travel:money") + f"?budget={self.shop.pk}",
        ):
            self.assertEqual(self.client.get(path).status_code, 404)
        self.client.post(reverse("travel:bucket_edit", args=[self.shop.pk]), {"do": "remove"})
        self.assertTrue(Bucket.objects.filter(pk=self.shop.pk).exists())
        self.assertEqual(self.call(self.bo, "list_budgets")["named"], [])
        with self.assertRaises(mcp.RpcError):
            self.call(self.bo, "get_budget", budget="Made-up shop")
        # Someone else's budget can't be put on an expense, by id either.
        theirs = self.call(
            self.bo, "add_expense", description="Made-up", actual=5, currency=self.cur
        )
        with self.assertRaises(mcp.RpcError):
            self.call(
                self.bo,
                "add_expense",
                id=theirs["id"],
                budget=str(self.shop.pk),
            )
        said = self.client.post(
            reverse("travel:expense_create"),
            {
                "description": "Made-up",
                "actual": "5",
                "currency": self.cur,
                "date": "2026-12-03",
                "category": "other",
                "bucket": self.shop.pk,
            },
        )
        self.assertFalse(Expense.objects.filter(owner=self.bo, bucket=self.shop).exists())
        self.assertNotEqual(said.status_code, 500)

    def test_the_connector(self):
        made = self.call(
            self.ana,
            "save_named_budget",
            name="Made-up studio",
            period="total",
            amount=900,
            dry_run=True,
        )
        self.assertTrue(made["dry_run"])
        self.assertFalse(Bucket.objects.filter(name="Made-up studio").exists())
        self.call(self.ana, "save_named_budget", name="Made-up studio", period="total", amount=900)
        changed = self.call(self.ana, "save_named_budget", name="made-up studio", amount=1200)
        self.assertEqual(
            (changed["action"], changed["before"]["budget"], changed["budget"]["budget"]),
            ("changed", "900.00", "1200.00"),
        )
        saved = self.call(
            self.ana,
            "add_expense",
            description="Made-up paint",
            actual=80,
            currency=self.cur,
            date="2026-12-02",
            budget="Made-up Studio",
        )
        self.assertEqual(saved["item"]["budget"], "Made-up studio")
        self.assertEqual(self.personal(), D(0))
        named = {b["name"]: b for b in self.call(self.ana, "list_budgets")["named"]}
        self.assertEqual(
            (named["Made-up studio"]["spent"], named["Made-up studio"]["left"]),
            ("80.00", "1120.00"),
        )
        got = self.call(self.ana, "get_budget", budget="Made-up studio")
        self.assertEqual([i["description"] for i in got["items"]], ["Made-up paint"])
        back = self.call(self.ana, "add_expense", id=saved["id"], budget="personal")
        self.assertEqual(back["item"]["budget"], "personal")
        self.assertEqual(self.personal(), D(80))
        with self.assertRaises(mcp.RpcError) as wrong:
            self.call(self.ana, "add_expense", description="Made-up", actual=5, budget="Nowhere")
        self.assertIn("Made-up studio", str(wrong.exception))
        gone = self.call(self.ana, "remove_named_budget", name="Made-up shop")
        self.assertEqual(gone["expenses_back_in_personal"], 0)

    def test_export_and_deleting_the_account(self):
        self.spend(50, "2026-12-03", bucket=self.shop)
        data = account_data.export(self.ana)
        self.assertEqual([b["name"] for b in data["named_budgets"]], ["Made-up shop"])
        self.ana.delete()
        self.assertFalse(Bucket.objects.exists())


class SecondLiveTestFixesTests(Base):
    """What the second test on the live site found. Everyone here is made up."""

    def call(self, user, tool, **arguments):
        out = mcp._tools_call(
            user, {"read", "write", "budget"}, {"name": tool, "arguments": arguments}, "mcp"
        )
        return json.loads(out["content"][0]["text"])

    def test_a_member_keeps_their_own_budget_for_a_group_trip(self):
        from travel import group

        from .factories import make_group_trip

        kit = make_user("kit")
        trip = make_group_trip(self.ana, "Made-up coast", members=[self.bo])
        self.spend(60, "2026-12-03", user=self.bo, trip=trip)
        self.client.force_login(self.bo)
        # Money names the trip and its link opens.
        by_trip = props(self.client, reverse("travel:money"))["by_trip"]
        self.assertEqual([(t["label"], t["actual"]) for t in by_trip], [("Made-up coast", "60.00")])
        self.assertEqual(self.client.get(by_trip[0]["url"]).status_code, 200)
        # The member sets a budget of their own for it, and sees it on the costs page.
        form = reverse("travel:budget") + f"?trip={trip.pk}"
        self.assertEqual(
            props(self.client, form)["back"], reverse("travel:group_costs", args=[trip.code])
        )
        self.client.post(form, {"total": "400", "lines": "[]"})
        card = props(self.client, reverse("travel:group_costs", args=[trip.code]))["budget"]
        self.assertEqual(
            (card["lines"][0]["amount"], card["lines"][0]["spent"]), ("400.00", "60.00")
        )
        # The organiser's is another: neither sees the other's.
        self.assertIsNone(budgets.status(self.ana, trip=trip))
        self.client.force_login(self.ana)
        mine = props(self.client, reverse("travel:group_costs", args=[trip.code]))["budget"]
        self.assertEqual(mine["lines"], [])
        # The connector takes the same trip for a member, and nobody else's.
        got = self.call(self.bo, "save_budget", trip_id=trip.pk, amount=450)
        self.assertEqual(got["budget"]["lines"][0]["budget"], "450.00")
        with self.assertRaises(mcp.RpcError):
            self.call(kit, "save_budget", trip_id=trip.pk, amount=10)
        self.client.force_login(kit)
        self.assertEqual(self.client.get(form).status_code, 404)
        self.assertEqual(
            self.client.get(reverse("travel:money") + f"?trip={trip.pk}").status_code, 404
        )
        # Leaving takes their budget for it along.
        group.leave(self.bo, trip)
        self.assertFalse(Budget.objects.filter(owner=self.bo, trip=trip).exists())
        self.client.force_login(self.bo)
        self.assertEqual(self.client.get(form).status_code, 404)

    def test_an_earlier_month_keeps_its_own_budget_and_spending(self):
        Budget.objects.create(
            owner=self.ana, amount=D(300), currency=self.cur, starts=dt.date(2026, 11, 1)
        )
        self.spend(120, "2026-11-10")
        self.spend(40, "2026-12-10")
        self.client.force_login(self.ana)
        now = props(self.client, reverse("travel:money"))["budget"]
        self.assertEqual(now["lines"][0]["spent"], "40.00")
        self.assertTrue(now["prev_url"].endswith("?month=2026-11"))
        self.assertNotIn("next_url", now)
        then = props(self.client, now["prev_url"])["budget"]
        self.assertEqual((then["lines"][0]["spent"], then["past"]), ("120.00", True))
        self.assertTrue(then["next_url"].endswith("?month=2026-12"))
        self.assertNotIn("prev_url", then)  # no budget before November
        # A month still to come is this month.
        later = props(self.client, reverse("travel:money") + "?month=2027-03")["budget"]
        self.assertEqual(later["lines"][0]["spent"], "40.00")

    def test_a_monthly_named_budget_lists_the_month_its_bar_is_about(self):
        shop = budgets.save_bucket(self.ana, name="Made-up shop", amount=500, period="month")
        self.spend(70, "2026-11-12", bucket=shop, description="Made-up shelf")
        self.spend(30, "2026-12-02", bucket=shop, description="Made-up paint")
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:money") + f"?budget={shop.pk}")
        self.assertEqual([r["description"] for r in page["rows"]], ["Made-up paint"])
        self.assertEqual(page["bucket"]["spent"], "30.00")
        before = props(self.client, page["bucket"]["prev_url"])
        self.assertEqual([r["description"] for r in before["rows"]], ["Made-up shelf"])
        self.assertEqual(before["bucket"]["spent"], "70.00")
        self.assertFalse(before["bucket"]["prev_url"])
        self.assertTrue(before["bucket"]["next_url"])

    def test_the_form_knows_which_own_category_counts_inside_another(self):
        self.spend(10, "2026-12-06", "food", own_category="Coffee")
        self.client.force_login(self.ana)
        self.assertEqual(props(self.client, reverse("travel:budget"))["inside"], {"coffee": "food"})

    def test_a_work_cost_stays_counted_in_a_named_budget_unless_said(self):
        from travel import work

        shop = budgets.save_bucket(self.ana, name="Made-up shop", amount=1500, period="month")
        cost = self.spend(1600, "2026-12-03", bucket=shop)
        work.set_work(self.ana, cost, True)
        cost.refresh_from_db()
        self.assertEqual((cost.is_work, cost.claim), (True, ""))
        self.assertEqual(budgets.bucket_status(self.ana, shop).spent, D(1600))
        saved = self.call(
            self.ana,
            "add_expense",
            description="Made-up desk",
            actual=200,
            currency=self.cur,
            date="2026-12-04",
            is_work=True,
            budget="Made-up shop",
        )
        self.assertEqual(Expense.objects.get(pk=saved["id"]).claim, "")
        # Outside such a budget, and in one that counts paid-back costs, as before.
        own = self.spend(20, "2026-12-05")
        work.set_work(self.ana, own, True)
        own.refresh_from_db()
        self.assertEqual(own.claim, "reimbursable")
        budgets.save_bucket(self.ana, bucket=shop, counts_back=True)
        other = self.spend(30, "2026-12-06", bucket=shop)
        work.set_work(self.ana, other, True)
        other.refresh_from_db()
        self.assertEqual(other.claim, "reimbursable")
        # The form is told which budgets leave paid-back costs out.
        budgets.save_bucket(self.ana, bucket=shop, counts_back=False)
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:expense_create"))
        self.assertEqual(page["budgets_without_back"], [str(shop.pk)])

    def test_yen_has_no_decimals(self):
        self.ana.profile.home_currency = "JPY"
        self.ana.profile.save()
        self.cur = "JPY"
        with self.assertRaises(budgets.BudgetError):
            budgets.save_all(self.ana, [("", "150000.50")])
        budgets.save_all(self.ana, [("", "150,000")])
        self.spend(1200, "2026-12-03")
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:money"))
        line = page["budget"]["lines"][0]
        self.assertEqual(
            (line["amount"], line["spent"], line["left"]), ("150,000", "1,200", "148,800")
        )
        self.assertEqual(page["totals"]["actual"], "1,200")
        self.assertEqual(page["rows"][0]["actual"], "1,200 JPY")
        with self.assertRaises(budgets.BudgetError):
            budgets.save_bucket(self.ana, name="Made-up shop", amount="99.5", currency="JPY")

    def test_the_expense_form_reads_an_amount_as_the_budget_forms_do(self):
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:expense_create"))
        self.assertEqual(page["form"]["fields"]["planned"]["label"], "Planned")
        sent = {
            "description": "Made-up sofa",
            "category": "other",
            "date": "2026-12-03",
            "actual": "1.500",
            "planned": "1 500,50",
            "currency": self.cur,
            "paid_by": self.ana.person.pk,
        }
        self.client.post(reverse("travel:expense_create"), sent)
        saved = Expense.objects.get(description="Made-up sofa")
        self.assertEqual((saved.actual, saved.planned), (D("1500"), D("1500.50")))

    def test_what_comes_back_is_one_figure_with_friends_in_the_list(self):
        kit = make_contact(self.ana, "Kit")
        self.spend(64, "2026-12-03", is_work=True, claim="reimbursable", work_for="Made-up Co")
        split = self.spend(100, "2026-12-04", paid_by=self.ana.person)
        split.split_with.set([kit])
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:money"))
        self.assertEqual(page["owed_back"]["total"], "114.00")
        self.assertEqual(page["totals"]["owed"], "114.00")
        listed = {b["name"]: b["total"] for b in page["owed_back"]["by"]}
        self.assertEqual(listed, {"Made-up Co": "64.00", "Friends, from split costs": "50.00"})

    def test_a_budget_that_counts_paid_back_costs_says_so_in_its_tile_too(self):
        shop = budgets.save_bucket(
            self.ana, name="Made-up shop", amount=500, period="month", counts_back=True
        )
        self.spend(40, "2026-12-03", bucket=shop, is_work=True, claim="reimbursable")
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:money") + f"?budget={shop.pk}")
        self.assertEqual((page["bucket"]["spent"], page["totals"]["actual"]), ("40.00", "40.00"))

    def test_home_and_money_say_the_same_about_what_comes_back(self):
        from travel import loans

        kit = make_contact(self.ana, "Kit")
        self.spend(64, "2026-12-03", is_work=True, claim="reimbursable", work_for="Made-up Co")
        self.spend(30, "2026-12-03", claim="reimbursable", back_from="Kit")
        split = self.spend(100, "2026-12-04", paid_by=self.ana.person)
        split.split_with.set([kit])
        loans.save(self.ana, to="Made-up Co", amount="20", currency=self.cur)
        self.client.force_login(self.ana)
        on_money = props(self.client, reverse("travel:money"))["totals"]["owed"]
        home = props(self.client, reverse("travel:dashboard"))
        self.assertEqual((on_money, home["totals"]["owed"]), ("164.00", "164.00"))
        # A friend's share to ask back is not called a work expense.
        texts = [a["text"] for a in home["actions"] if a["kind"] == "claim"]
        self.assertEqual(texts, ["To ask back, not work: 1", "1 work expense to claim"])

    def test_under_work_only_work_costs_are_owed_back(self):
        self.spend(64, "2026-12-03", is_work=True, claim="reimbursable", work_for="Made-up Co")
        self.spend(30, "2026-12-03", claim="reimbursable", back_from="Kit")
        self.client.force_login(self.ana)
        page = props(self.client, reverse("travel:money"))
        work = next(k for k in page["kinds"] if k["key"] == "work")
        self.assertEqual(work["owed"], "64.00")
        only = props(self.client, reverse("travel:money") + f"?year={page['year']}&kind=work")
        self.assertEqual(only["owed_back"]["total"], "64.00")
        self.assertEqual(len(only["owed_back"]["items"]), 1)

    def test_what_comes_back_is_read_as_typed_and_shown_in_a_text_box(self):
        from travel import forms_json
        from travel.forms import ExpenseForm

        described = forms_json.describe(ExpenseForm(user=self.ana))["fields"]
        for name in ("back_part", "back_got", "work_part", "charged"):
            self.assertNotEqual(described[name]["type"], "number", name)
        self.client.force_login(self.ana)
        cases = (
            ("12,50", "12.50"),
            ("12.50", "12.50"),
            ("1,200", "1200"),
            ("1.200", "1200"),
            ("1 200", "1200"),
            ("١٢٫٥٠", "12.50"),
        )
        for day, (typed, meant) in enumerate(cases, start=1):
            answer = self.client.post(
                reverse("travel:expense_create"),
                {
                    "description": f"Made-up cost {typed}",
                    "date": f"2026-11-{day * 3:02}",
                    "actual": "1500",
                    "currency": self.cur,
                    "category": "food",
                    "paid_by": self.ana.person.pk,
                    "claim": "reimbursable",
                    "back_from": "Kit",
                    "back_part": typed,
                },
            )
            self.assertEqual(answer.status_code, 302, typed)
            saved = Expense.objects.get(description=f"Made-up cost {typed}")
            self.assertEqual(saved.back_part, D(meant), typed)

    def test_making_it_work_keeps_the_part_that_comes_back(self):
        from travel import work

        def december():
            rows = money.rows_for(self.ana, dt.date(2026, 12, 1), dt.date(2026, 12, 31))
            return money.total(rows, self.cur)

        e = self.spend(1500, "2026-12-08", claim="reimbursable", back_from="Kit", back_part=1250)
        before = money.total(
            money.rows_for(self.ana, dt.date(2026, 12, 1), dt.date(2026, 12, 31)), self.cur
        )
        self.assertEqual((before.owed, before.actual), (D(1250), D(250)))
        work.set_work(self.ana, e, True)
        e.refresh_from_db()
        self.assertEqual((e.is_work, e.work_part), (True, D(1250)))
        after = money.total(
            money.rows_for(self.ana, dt.date(2026, 12, 1), dt.date(2026, 12, 31)), self.cur
        )
        self.assertEqual((after.owed, after.actual), (D(1250), D(250)))

    def test_the_months_card_counts_what_friends_still_owe(self):
        kit = make_contact(self.ana, "Kit")
        self.spend(1250, "2026-12-03", claim="reimbursable", back_from="Made-up Co")
        split = self.spend(60, "2026-12-04", paid_by=self.ana.person)
        split.split_with.set([kit])
        budgets.save_all(self.ana, [("", 3000)])
        state = budgets.status(self.ana, month=dt.date(2026, 12, 1))
        self.assertEqual(state.coming_back, D(1280))
        split.settled_with.set([kit])
        state = budgets.status(self.ana, month=dt.date(2026, 12, 1))
        self.assertEqual(state.coming_back, D(1250))

    def test_the_choice_for_others_starts_at_not_for_others(self):
        from travel.forms import ExpenseForm

        self.assertEqual(
            ExpenseForm(user=self.ana).fields["given"].choices[0], ("", "Not for others")
        )


class ThirdLiveTestFixesTests(Base):
    """Number boxes that dropped the comma, and a category off the list."""

    def test_a_line_whose_category_was_taken_off_can_change_and_go(self):
        money.keep_categories(self.ana, ["Test sport"])
        budgets.save_all(self.ana, [("", 1000), ("Test sport", 200)])
        done = mcp_money._save_expense_categories(self.ana, {"remove": ["Test sport"]})
        self.assertEqual(done["still_budgeted"], ["Test sport"])
        lines = lambda: {b.key: b.amount for b in budgets.monthly(self.ana)}  # noqa: E731
        budgets.save_all(self.ana, [("", 1000), ("Test sport", 250)])
        self.assertEqual(lines(), {"": D(1000), "Test sport": D(250)})
        budgets.save_all(self.ana, [("", 1200), ("Test sport", 250)])
        self.assertEqual(lines(), {"": D(1200), "Test sport": D(250)})
        budgets.save_line(self.ana, 260, category="test sport")
        self.assertEqual(lines()["Test sport"], D(260))
        self.assertTrue(budgets.remove_line(self.ana, "Test sport"))
        self.assertEqual(lines(), {"": D(1200)})
        with self.assertRaises(budgets.BudgetError):  # and now it is gone for good
            budgets.save_line(self.ana, 10, category="Test sport")

    def test_taking_a_category_off_says_its_budget_line_stays(self):
        money.keep_categories(self.ana, ["Test sport", "Coffee"])
        budgets.save_all(self.ana, [("Test sport", 200)])
        self.client.force_login(self.ana)
        for name, said in (("Coffee", False), ("Test sport", True)):
            answer = self.client.post(
                reverse("travel:money_categories"), {"do": "remove", "name": name}
            )
            told = [str(m) for m in get_messages(answer.wsgi_request)]
            self.assertEqual(any("still has a line" in m for m in told), said, told)

    def test_a_rate_and_hours_keep_their_decimals(self):
        from travel.forms import AmountField, RatioField

        for typed, meant in (
            ("0,85", "0.85"),
            ("0.85", "0.85"),
            ("1,085", "1.085"),
            ("18.234", "18.234"),
            ("7,5", "7.5"),
            ("٧٫٥", "7.5"),
            ("1.234,5", "1234.5"),
        ):
            self.assertEqual(RatioField().clean(typed), D(meant), typed)
        self.assertEqual(AmountField().clean(1234), D(1234))
        self.assertEqual(AmountField().clean(D("0.125")), D("0.125"))  # a number is no text
        with translation.override("es"):
            self.assertEqual(AmountField().prepare_value(D("1200.50")), "1.200,50")
            self.assertEqual(AmountField().prepare_value(D("1200.00")), "1.200")
            self.assertEqual(RatioField().prepare_value(D("0.850000")), "0,85")

    def test_a_fee_from_a_connected_assistant_is_read_the_same_way(self):
        self.assertEqual(
            flex.clean({"early_checkin_fee": "12,50"}), {"early_checkin_fee": D("12.50")}
        )
        self.assertEqual(flex.clean({"late_checkout_fee": 0}), {"late_checkout_fee": D("0.00")})

    def test_the_page_after_deleting_an_account_keeps_the_language(self):
        kit = make_user("kit")
        kit.profile.language = "es"
        kit.profile.save()
        self.client.force_login(kit)
        answer = self.client.post(
            reverse("travel:account_delete"),
            {"username": "kit"},
        )
        self.assertEqual(answer.status_code, 302)
        self.assertEqual(answer.cookies["django_language"].value, "es")

    def test_no_form_has_a_number_box_that_takes_decimals(self):
        from django import forms as django_forms

        from travel import forms, forms_bucket, forms_decide, forms_group

        for module in (forms, forms_bucket, forms_decide, forms_group):
            for form in vars(module).values():
                if not isinstance(form, type) or not issubclass(form, django_forms.BaseForm):
                    continue
                for name, field in getattr(form, "base_fields", {}).items():
                    if isinstance(field, django_forms.DecimalField):
                        self.assertNotIsInstance(
                            field.widget, django_forms.NumberInput, f"{form.__name__}.{name}"
                        )

    def test_the_part_already_back_is_not_called_still_to_come(self):
        self.spend(100, "2026-12-08", claim="reimbursable", back_from="Kit", back_got=40)
        rows = [r for r in self._items() if r["claim"]]
        self.assertEqual(
            {r["claim"] for r in rows}, {"Paid back", "To be paid back, not asked for yet"}
        )

    def _items(self):
        found = []

        def walk(value):
            if isinstance(value, dict):
                if "comes_back" in value and "claim" in value:
                    found.append(value)
                for v in value.values():
                    walk(v)
            elif isinstance(value, list):
                for v in value:
                    walk(v)

        self.client.force_login(self.ana)
        walk(props(self.client, reverse("travel:money") + "?month=2026-12"))
        return found


class WrittenAmountTests(Base):
    """A saved amount fills the form as other pages write it, and saves as it was."""

    BIG = {"en-gb": "2,000.00", "fr": "2\u202f000,00", "es": "2.000,00", "ar": "2,000.00"}
    ODD = {"en-gb": "1,234.50", "fr": "1\u202f234,50", "es": "1.234,50", "ar": "1,234.50"}

    def reopened(self, lang):
        self.ana.profile.language = lang
        self.ana.profile.save()
        self.client.force_login(self.ana)
        return pages.props(self.client, reverse("travel:budget"))

    def test_the_budget_form_in_every_language(self):
        budgets.save_all(self.ana, [("", 2000), ("food", D("1234.50"))])
        for lang in self.BIG:
            with self.subTest(lang):
                form = self.reopened(lang)
                self.assertEqual(form["total"], self.BIG[lang])
                self.assertEqual(form["lines"], [{"category": "food", "amount": self.ODD[lang]}])
                self.client.post(
                    reverse("travel:budget"),
                    {
                        "total": form["total"],
                        "currency": form["currency"],
                        "lines": json.dumps(form["lines"]),
                    },
                )
                saved = {b.key: b.amount for b in budgets.monthly(self.ana)}
                self.assertEqual(saved, {"": D(2000), "food": D("1234.50")})

    def test_a_currency_without_cents_loses_none_that_were_saved(self):
        self.assertEqual(amount_box(D("2000.00"), "JPY"), "2,000")
        self.assertEqual(amount_box(D("2000.50"), "JPY"), "2,000.50")
        self.assertEqual(amount_box(None), "")

    def test_a_named_budget_and_money_lent_too(self):
        bucket = Bucket.objects.create(
            owner=self.ana, name="Kiln", amount=D(2000), currency=self.cur
        )
        loan = loans.save(
            self.ana, to="Lian", amount="2000", currency="EUR", day="2026-12-01", note=""
        )
        for lang, said in self.BIG.items():
            with self.subTest(lang):
                self.reopened(lang)
                edit = reverse("travel:bucket_edit", args=[bucket.pk])
                self.assertEqual(pages.props(self.client, edit)["amount"], said)
                edit = reverse("travel:loan_edit", args=[loan.pk])
                self.assertEqual(pages.props(self.client, edit)["amount"], said)
                self.assertEqual(budgets.read_amount(said), D(2000))
