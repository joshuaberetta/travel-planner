"""The Money page and the connector's money tools, word for word.

Everything they say about the demo accounts (and some more made-up costs) is
kept in data/spending.json. They all read one summary (travel/spending.py), so
a change there that moves a figure anywhere shows up here. When a change is
meant, write the file again and read what changed in the diff:

    SPENDING_WRITE=1 python manage.py test travel.tests.test_spending
"""

import datetime as dt
import itertools
import json
import os
import re
from decimal import Decimal as D
from io import StringIO
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from travel import budgets, costs, group, loans, mcp, money, pots
from travel.codes import ALPHABET, LENGTH
from travel.models import Booking, Expense, Trip

from . import pages
from .factories import make_contact
from .test_budgets import at

KEPT = Path(__file__).parent / "data" / "spending.json"
TODAY = dt.date(2027, 3, 20)
# Ids differ from one database to the next: each is numbered as it turns up.
ID_KEY = re.compile(r"(^|_)ids?$")
ID_IN_TEXT = re.compile(r"((?:trip|budget|booking)=|/(?:settle|budgets|costs)/)(\d+)\b")
ROW_KEY = re.compile(r"^([ebp])(\d+)(.*)$")


def rates(day):
    """Made-up rates that differ from day to day. None for SEK."""
    return {"USD": D("1.1") + D(day.day) / 1000, "MAD": D("10.7"), "GBP": D("0.85")}


def steady(data):
    """The same data with every id replaced by its place among the ids that
    stand in the same spot: an expense and a booking can have the same one."""
    seen = {}

    def number(where, pk):
        known = seen.setdefault(where, {})
        return f"#{known.setdefault(str(pk), len(known) + 1)}"

    def walk(value, where=()):
        key = where[-1] if where else ""
        if isinstance(value, dict):
            return {k: walk(v, (*where, k)) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v, where) for v in value]
        if ID_KEY.search(key) and isinstance(value, int):
            return number(where, value)
        if isinstance(value, str):
            row = ROW_KEY.match(value) if key == "key" else None
            if row:
                return f"{row[1]}{number((*where, row[1]), row[2])}{row[3]}"
            return ID_IN_TEXT.sub(lambda m: m[1] + number((*where, m[1]), m[2]), value)
        return value

    return {key: walk(data[key], (key,)) for key in sorted(data)}


class SameFiguresTests(TestCase):
    maxDiff = 4000

    def setUp(self):
        cache.clear()
        # Codes in links, in turn instead of at random.
        in_turn = map("".join, itertools.product(ALPHABET, repeat=LENGTH))
        for patch in (
            at(TODAY),
            mock.patch.object(money, "_fetch", side_effect=rates),
            mock.patch("travel.codes.new_code", side_effect=in_turn),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        call_command("seed_demo", stdout=StringIO())
        self.maya, self.tomas = (User.objects.get(username=u) for u in ("maya", "tomas"))
        self.more_costs()

    def spend(self, what, amount, day, category="other", currency="EUR", split=(), **more):
        made = Expense.objects.create(
            owner=self.maya,
            description=what,
            date=dt.date.fromisoformat(day),
            actual=D(amount),
            currency=currency,
            category=category,
            paid_by=more.pop("paid_by", self.maya.person),
            **more,
        )
        made.split_with.set(split)
        return made

    def more_costs(self):
        """One of everything the page can show. All of it is made up."""
        maya = self.maya
        kit, sam = make_contact(maya, "Kit"), make_contact(maya, "Sam")
        trip = Booking.objects.filter(owner=maya, trip__isnull=False, cost__gt=0).first().trip
        studio = budgets.save_bucket(maya, "Studio", "month", "300", counts_back=True)
        bike = budgets.save_bucket(maya, "New bike", "total", "900")
        budgets.save_all(maya, [("", "2500"), ("Lodging", "1400")], trip=trip)
        spend = self.spend
        spend("Groceries", "42.10", "2027-03-02", "groceries")
        spend("Coffee beans", "12.50", "2027-03-03", "food", own_category="Coffee")
        budgets.save_all(maya, [("", "1500"), ("Eating out", "300"), ("Coffee", "40")])
        spend("Concert, still to come", "55", "2027-04-10", "activities")
        spend("Museum pass", "30", "2027-02-11", "activities", "USD", planned=D(25), trip=trip)
        spend("Night bus, no rate", "220", "2027-02-12", "transport", "SEK")
        spend("Card said another sum", "80", "2027-02-13", "shopping", "USD",
              charged=D("75.20"), charged_currency="EUR")  # fmt: skip
        spend("Rent paid ahead", "1200", "2027-01-05", "lodging",
              covers_from=dt.date(2027, 1, 10), covers_to=dt.date(2027, 4, 9))  # fmt: skip
        spend("A year of maps", "60", "2026-11-20", covers_from=dt.date(2026, 11, 20),
              covers_to=dt.date(2027, 11, 19))  # fmt: skip
        # Shared with people: they owe, it is settled, it is lost, it is owed by her.
        spend("Dinner for three", "90", "2027-03-05", "food", split=[kit, sam])
        spend("Taxi", "24", "2027-03-06", "transport", split=[kit]).settled_with.set([kit])
        spend("Tickets never paid back", "50", "2027-03-07", "activities", split=[sam]
              ).lost_with.set([sam])  # fmt: skip
        spend("Kit paid for lunch", "36", "2027-03-08", "food", split=[maya.person], paid_by=kit)
        spend("Boat with two others", "75", "2027-03-09", "activities", split_unnamed=2,
              split_unnamed_back=1)  # fmt: skip
        spend("Kayaks, no rate", "300", "2027-03-09", "activities", "SEK", split=[sam])
        # For others.
        spend("Lunch for friends", "64", "2027-03-10", "food", given="treat",
              given_amount=D(48))  # fmt: skip
        spend("Birthday book", "18", "2027-02-10", "shopping", given="gift")
        spend("Animal shelter", "25", "2026-12-10", given="donation")
        # Work, and what comes back.
        claim = {"is_work": True, "work_for": "Made-up press"}
        spend("Train to the fair", "140", "2027-02-20", "transport", claim="reimbursable",
              work_event="Spring fair", purpose="To see printers", **claim)  # fmt: skip
        spend("Fair hotel", "310", "2026-10-02", "lodging", claim="claimed",
              back_got=D(100), **claim)  # fmt: skip
        spend("Old work lunch", "22", "2027-01-20", "food", claim="reimbursed", **claim)
        spend("Dinner, half of it work", "70", "2027-02-21", "food", "USD",
              work_part=D(35), claim="reimbursable", **claim)  # fmt: skip
        spend("Notebook that stays mine", "9", "2027-02-22", "shopping", **claim)
        spend("Clinic", "120", "2027-02-23", "health", claim="claimed",
              back_from="Made-up insurer", back_part=D(90))  # fmt: skip
        spend("Work cab, no rate", "400", "2027-02-24", "transport", "SEK",
              claim="reimbursable", **claim)  # fmt: skip
        # Under budgets of their own.
        spend("Printer ink", "48", "2027-03-11", bucket=studio)
        spend("Paper, paid back", "31", "2027-03-12", bucket=studio, claim="reimbursable",
              back_from="Made-up press")  # fmt: skip
        spend("Ink last month", "44", "2027-02-11", bucket=studio)
        spend("Wheels", "260", "2026-12-28", bucket=bike)
        for n in range(1, 29):  # more than one page of rows
            spend(f"Lunch {n}", str(5 + n), f"2027-02-{n:02d}", "food")
        # Lent, in a pot, and in a pot that has ended.
        loan = loans.save(maya, to="Made-up press", amount="500", day="2027-01-15")
        loans.repay(maya, loan, "150", "2027-02-15")
        loans.save(maya, to="Sam", amount="80", currency="USD", day="2026-12-15")
        gone = loans.save(maya, to="Kit", amount="20", day="2026-12-16")
        loans.write_off(maya, gone)
        for name, ended in (("Flat", False), ("Old flat", True)):
            self.pot(name, ended)
        self.trip, self.studio, self.bike = trip, studio, bike

    def pot(self, name, ended):
        pot = pots.create(self.maya, name)
        group.accept(self.tomas, group.invite_user(self.maya, pot, self.tomas))
        members = {m.user_id: m.pk for m in costs.people(pot)}
        for who, amount, day in ((self.maya, "60", 1), (self.tomas, "25", 2)):
            costs.save_cost(
                who,
                pot,
                {
                    "description": f"{name}: cleaning {day}",
                    "amount": amount,
                    "currency": "EUR",
                    "date": dt.date(2027, 3, day),
                    "category": "other",
                    "paid_by": members[who.pk],
                    "split": "equal",
                    "parts": dict.fromkeys(members.values()),
                },
            )
        if ended:
            Trip.objects.filter(pk=pot.pk).update(shared=False)

    def views(self) -> dict:
        trip = f"trip={self.trip.pk}"
        studio, bike = f"budget={self.studio.pk}", f"budget={self.bike.pk}"
        return {
            "the year": "by=paid",
            "the year, page 2": "by=paid&page=2",
            "last year": "year=2026&by=paid",
            "a year with nothing": "year=2020&by=paid",
            "the year, work": "by=paid&kind=work",
            "the year, shared": "by=paid&kind=shared",
            "the year, only mine": "by=paid&kind=personal",
            "spread": "by=used",
            "spread, last year": "year=2026&by=used",
            "spread, work": "by=used&kind=work",
            "a month": "month=2027-02&by=paid",
            "one trip": trip,
            "one trip, only mine": f"{trip}&kind=personal",
            "a monthly budget": studio,
            "a monthly budget, last month": f"{studio}&month=2027-02",
            "a budget in all": bike,
            "to claim": "claim=reimbursable",
            "asked for": "claim=claimed",
            "for others": "given=1",
            "for others, last year": "given=1&year=2026",
            # Two at once: one of them wins.
            "a claim and a budget": f"{studio}&claim=reimbursable&kind=work",
            "a claim and a trip": f"{trip}&claim=claimed",
            "a trip and a budget": f"{trip}&{studio}&month=2027-02&by=used",
            "for others, a kind": "given=1&kind=personal&by=used",
        }

    def tools(self) -> dict:
        budget = {
            "the year": {},
            "last year": {"year": 2026},
            "spread": {"by": "used"},
            "a month": {"start": "2027-02-01", "end": "2027-02-28"},
            "some days": {"start": "2027-02-10", "end": "2027-03-05", "kind": "personal"},
            "work": {"kind": "work"},
            "one trip": {"trip_id": self.trip.pk},
            "a monthly budget": {"budget": "Studio"},
            "a budget in all": {"budget": "New bike"},
        }
        return {
            **{f"get_budget, {k}": ("get_budget", v) for k, v in budget.items()},
            "list_owed_to_me": ("list_owed_to_me", {}),
        }

    def call(self, user, tool, arguments):
        out = mcp._tools_call(
            user, {"read", "budget"}, {"name": tool, "arguments": arguments}, "mcp"
        )
        return json.loads(out["content"][0]["text"])

    def everything(self) -> dict:
        out = {}
        money_url = reverse("travel:money")
        self.client.force_login(self.maya)
        for name, query in self.views().items():
            out[f"maya: {name}"] = pages.props(self.client, f"{money_url}?{query}")
        for name, (tool, arguments) in self.tools().items():
            out[f"maya: {name}"] = self.call(self.maya, tool, arguments)
        self.client.force_login(self.tomas)
        for name in ("the year", "spread", "to claim", "for others"):
            out[f"tomas: {name}"] = pages.props(self.client, f"{money_url}?{self.views()[name]}")
        for name in ("get_budget, the year", "list_owed_to_me"):
            out[f"tomas: {name}"] = self.call(self.tomas, *self.tools()[name])
        return {name: steady(data) for name, data in out.items()}

    def test_every_view_says_what_it_said(self):
        got = self.everything()
        if os.environ.get("SPENDING_WRITE"):
            KEPT.write_text(json.dumps(got, ensure_ascii=False, indent=0) + "\n", "utf-8")
        kept = json.loads(KEPT.read_text("utf-8"))
        self.assertEqual(list(got), list(kept))
        for name, data in got.items():
            with self.subTest(name):
                self.assertEqual(data, kept[name])
                # Also the order of what is inside: a table is drawn as it comes.
                self.assertEqual(json.dumps(data), json.dumps(kept[name]))
