import json
from datetime import date, timedelta
from decimal import Decimal

from django.test import SimpleTestCase

from freedom import checks, goal, living
from freedom.models import Goal, GoalTarget
from travel.models import ExchangeRate, Expense
from travel.models_budget import Bucket, Budget
from travel.tests import pages

from .base import Base
from .test_checks import DEC, NOV, Money

D = Decimal


class SumTests(SimpleTestCase):
    def test_when_it_is_reached(self):
        for yearly, months in ((0, 20), (4, 19), (7, 18)):
            self.assertEqual(goal.reach(D(10000), D(500), D(20000), D(yearly)), months)
        self.assertEqual(goal.reach(D(20000), D(0), D(20000), D(0)), 0)
        self.assertEqual(goal.reach(D(0), D(1), D(600), D(0)), 600)
        self.assertIsNone(goal.reach(D(0), D(1), D(601), D(0)))
        self.assertIsNone(goal.reach(D(10000), D(10), D(20000), D(-5)))  # it shrinks

    def test_the_monthly_amount_needed_gets_there_and_a_cent_less_does_not(self):
        self.assertEqual(goal.needed(D(10000), D(20000), D(0), 20), D(500))
        self.assertEqual(goal.needed(D(10000), D(20000), D(50), 24), 0)
        self.assertIsNone(goal.needed(D(1), D(2), D(4), 0))
        for yearly in (D(-3), D(4), D(7)):
            each = goal.needed(D(10000), D(50000), yearly, 60)
            self.assertAlmostEqual(
                [*goal.path(D(10000), each, yearly, 60)][-1], D(50000), delta=D("0.5")
            )

    def test_months_on_the_calendar(self):
        self.assertEqual(goal.later(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(goal.whole_months(date(2026, 1, 31), date(2026, 2, 28)), 1)
        self.assertEqual(goal.whole_months(date(2026, 12, 20), date(2028, 12, 19)), 23)


class GoalTests(Money):
    """What counts on the newest check: 10,800 in funds and 1,000 of pension."""

    FORM = {"amount": "20.000", "monthly": "500", "low": "0", "high": "4 %"}

    def test_set_it_on_the_page_and_see_it(self):
        self.two()
        r = self.client.post("/worth/goal/", self.FORM | {"share": "3,5", "income": "3000"})
        self.assertRedirects(r, "/worth/", fetch_redirect_response=False)
        g = pages.props(self.client, "/worth/")["goal"]
        counts = g["have"]
        self.assertEqual(counts, float(goal.counted(checks.history(self.robin)[-1])))
        low = goal.reach(D(str(counts)), D(500), D(20000), D(0))
        self.assertEqual((g["ways"][0]["months"], g["pays"]), (low, 58.33))
        self.assertEqual((g["line"][0]["date"], g["line"][1]["low"]), (str(NOV), counts))
        self.assertEqual((g["age"], g["target_label"], g["left_by_budget"]), (0, "", None))
        form = pages.props(self.client, "/worth/goal/")["values"]
        self.assertEqual((form["low"], form["high"], form["share"]), ("0", "4", "3.5"))

    def test_what_is_wrong_is_said_at_its_line_and_nothing_is_saved(self):
        bad = {"amount": "", "monthly": "-1", "low": "5", "high": "2", "target_date": "2026-12-01"}
        r = self.client.post("/worth/goal/", bad, HTTP_X_PAGE="1")
        self.assertEqual(r.status_code, 422)
        self.assertEqual(
            set(r.json()["props"]["wrong"]), {"amount", "monthly", "high", "target_date"}
        )
        self.client.post("/worth/goal/", self.FORM | {"low": "-60"})
        self.assertFalse(Goal.objects.exists())

    def test_a_change_of_target_is_kept_and_one_goal_is_open(self):
        first = goal.save(self.robin, **self.FORM)
        GoalTarget.objects.update(date=NOV)
        self.assertEqual(goal.save(self.robin, monthly="600").pk, first.pk)
        self.assertEqual(GoalTarget.objects.count(), 1)
        goal.save(self.robin, amount="30000")
        self.assertEqual([t.amount for t in goal.targets(first)], [D(20000), D(30000)])
        goal.close(self.robin)
        self.assertIsNone(goal.current(self.robin))
        self.assertNotEqual(goal.save(self.robin, **self.FORM).pk, first.pk)
        self.client.post("/worth/goal/", {"do": "remove", "id": first.pk})
        self.assertEqual(Goal.objects.count(), 1)

    def test_nobody_elses_closed_goal_can_be_deleted(self):
        goal.save(self.robin, **self.FORM)
        goal.close(self.robin)
        pk = Goal.objects.get().pk
        with self.assertRaises(goal.WorthError):
            goal.remove(self.kit, pk)
        self.assertEqual(Goal.objects.count(), 1)

    def test_an_old_check_is_called_old(self):
        day = date(2026, 11, 10)
        ExchangeRate.objects.create(date=day, currency="CHF", per_euro=D("0.9"))
        checks.save(self.robin, day, self.given("10000", "900", "0", "0"))
        goal.save(self.robin, **self.FORM)
        self.assertTrue(goal.standing(self.robin).age == 45 and not goal.standing(self.robin).old)
        checks.Check.objects.update(date=date(2026, 11, 9))
        self.assertTrue(goal.standing(self.robin).old)

    def test_the_check_is_asked_for_from_the_first_sunday(self):
        self.assertFalse(goal.check_is_due(self.robin))  # nothing to go on yet
        checks.save(self.robin, NOV, self.given("10000", "900", "0", "0"))
        self.assertTrue(pages.props(self.client, "/worth/")["check_due"])
        checks.save(self.robin, DEC, self.given("10000", "900", "0", "0"))
        self.assertFalse(goal.check_is_due(self.robin))

    def test_the_tools(self):
        self.two()
        self.assertIsNone(self.data(self.robin, "get_freedom_goal")["goal"])
        said = {"amount": 20000, "monthly_amount": 500, "low_return": -1, "high_return": 4}
        seen = self.data(self.robin, "save_freedom_goal", **said, dry_run=True)
        self.assertTrue(seen["dry_run"] and seen["goal"]["at_each_return"][1]["reached"])
        self.assertFalse(Goal.objects.exists())
        self.data(self.robin, "save_freedom_goal", **said, target_date="2028-12-31")
        found = self.data(self.robin, "get_freedom_goal")["goal"]
        self.assertEqual(found["at_each_return"][0]["yearly_return_after_inflation"], "-1.00")
        self.assertTrue(found["at_each_return"][0]["needed_each_month_for_target_date"])
        self.data(self.robin, "save_freedom_goal", target_date="")
        self.assertIsNone(self.data(self.robin, "get_freedom_goal")["goal"]["target_date"])
        self.assertIn(
            "high_return", str(self.call(self.robin, "save_freedom_goal", high_return=-9))
        )
        self.data(self.robin, "save_freedom_goal", close=True)
        self.assertIsNone(self.data(self.robin, "get_freedom_goal")["goal"])


class LivingTests(Base):
    TODAY = date(2026, 12, 25)

    def spend(self, day, amount, **kw):
        return Expense.objects.create(
            owner=self.robin,
            description="Rent",
            actual=D(amount),
            currency="EUR",
            date=day,
            **kw,
        )

    def test_the_average_needs_three_whole_months_and_leaves_out_what_is_not_theirs(self):
        self.spend(date(2026, 10, 3), 1000)
        self.spend(date(2026, 11, 3), 1200)
        found = living.spending(self.robin, "EUR", self.TODAY)
        self.assertEqual((found.average, found.months, found.last), (None, 2, D(1200)))
        self.spend(date(2026, 9, 3), 800)
        self.spend(date(2026, 12, 3), 9999)  # this month isn't over
        self.spend(date(2026, 11, 4), 777, claim="reimbursable")
        self.spend(
            date(2026, 11, 5), 555, bucket=Bucket.objects.create(owner=self.robin, name="Wedding")
        )
        found = living.spending(self.robin, "EUR", self.TODAY)
        self.assertEqual((found.average, found.months, found.last), (D(1000), 3, D(1200)))

    def test_the_overall_budget_comes_first_and_what_is_typed_before_it(self):
        for month in (9, 10, 11):
            self.spend(date(2026, month, 3), 1000)
        goal.save(self.robin, amount="20000", monthly="0", low="0", high="0", income="3000")
        where = lambda: (lambda s: (s.living, s.living_from))(goal.standing(self.robin))  # noqa: E731
        self.assertEqual(where(), (D(1000), "spending"))
        line = {"owner": self.robin, "currency": "EUR", "starts": self.TODAY - timedelta(days=60)}
        Budget.objects.create(**line, amount=D(400), category="food")
        self.assertEqual(where()[1], "spending")  # one category is not a life
        Budget.objects.create(**line, amount=D(1800))
        self.assertEqual(where(), (D(1800), "budget"))
        found = goal.standing(self.robin)
        self.assertEqual((found.left_by_budget, found.left_last_month), (D(1200), D(2000)))
        goal.save(self.robin, living="1500")
        self.assertEqual(where(), (D(1500), "typed"))
        self.assertEqual(goal.standing(self.robin).left_by_living, D(1500))

    def test_what_is_earned_less_the_cost_typed_with_no_budget_and_no_spending(self):
        goal.save(self.robin, amount="20000", monthly="0", low="0", high="0", income="3000")
        found = goal.standing(self.robin)
        left = (found.left_by_living, found.left_by_budget, found.left_last_month)
        self.assertEqual(left, (None, None, None))  # the page then says what is missing
        goal.save(self.robin, living="1900.50")
        self.assertEqual(goal.standing(self.robin).left_by_living, D("1099.50"))
        shown = pages.props(self.client, "/worth/")["goal"]
        self.assertEqual((shown["left_by_living"], shown["left_by_budget"]), (1099.5, None))
        read = self.data(self.robin, "get_freedom_goal")
        self.assertIn('"left_to_put_in_by_typed_cost_of_living": "1099.50"', json.dumps(read))
