"""Data for the Money page (frontend/src/app/pages/money/Money.tsx), as plain
dicts. The figures come from travel/spending.py: nothing is added up here."""

from dataclasses import dataclass
from datetime import date

from django.utils import timezone
from django.utils.translation import gettext as _

from . import budgets, costs, given, group, money, pagedata, pagedata_group, pots, spending, work
from .dates import write
from .models import Expense
from .models_budget import Bucket
from .pages import url


@dataclass
class Asked:
    """What the address asks to see (views_money._asked)."""

    year: int
    month: date | None = None
    trip: object = None
    bucket: Bucket | None = None
    claim: str = ""
    given: bool = False
    kind: str = ""
    by_use: bool = False

    @property
    def plain(self) -> bool:
        """Money itself: a year of everything."""
        return not (self.trip or self.claim or self.bucket or self.given)

    @property
    def monthly(self) -> bool:
        return bool(self.bucket and self.bucket.period == Bucket.Period.MONTH and not self.claim)

    @property
    def days(self) -> tuple:
        """The first and last day of it. No days: whenever it was."""
        if self.monthly:  # the list is the month its bar is about
            first = budgets.month_of(self.month)
            return first, budgets._month_end(first)
        if self.plain or self.given:
            return date(self.year, 1, 1), date(self.year, 12, 31)
        return None, None

    @property
    def url(self) -> str:
        if self.bucket:
            return url("money") + f"?budget={self.bucket.pk}"
        if self.trip:
            return url("money") + f"?trip={self.trip.pk}"
        return url("money") + ("?given=1&" if self.given else "?") + f"year={self.year}"


def heading(user, asked: Asked, found) -> dict:
    """What the page is about, and the ways to another year or reading of it."""
    this_year = timezone.localdate().year
    trip, bucket, plain = asked.trip, asked.bucket, asked.plain
    years = spending.years(user) | {this_year, asked.year}
    own_year = f"{url('money')}?year={asked.year}"
    add = f"?budget={bucket.pk}" if bucket else f"?trip={trip.pk}" if trip else ""
    return {
        # Nothing entered in any year: what the page is for, and where to start.
        "empty": (
            plain and not asked.kind and not asked.month and not found.rows and years == {this_year}
        ),
        "trip": (
            {"id": trip.pk, "title": trip.title, "url": budgets.trip_url(user, trip)}
            if trip
            else None
        ),
        "claim": Expense.Claim(asked.claim).label if asked.claim else "",
        "given_only": asked.given,
        "year": asked.year,
        "years": sorted(years),
        "by": (
            {
                "now": "used" if asked.by_use else "paid",
                "paid_url": f"{own_year}&by=paid",
                "used_url": f"{own_year}&by=used",
            }
            if plain
            else None
        ),
        "home": user.profile.home_currency,
        "kind": asked.kind,
        "kinds": _kinds(asked, found) if not asked.claim else [],
        "bucket_new_url": url("bucket_new"),
        "add_url": url("expense_create") + add,
    }


def _kinds(asked: Asked, found) -> list:
    """Everything, or one of the three kinds, each with what it came to."""
    totals, here = found.all_totals, asked.url
    return [
        {"key": "", "label": _("All"), "spent": pagedata.amount(totals.actual), "url": here},
        *(
            {
                "key": key,
                "label": label,
                "spent": pagedata.amount(getattr(totals, key)),
                # Work that is paid back isn't spending: say what is owed.
                "owed": (
                    pagedata.amount(found.work_owed)
                    if key == money.WORK and found.work_owed
                    else ""
                ),
                "url": f"{here}&kind={key}",
            }
            for key, label in (
                (money.PERSONAL, _("Only mine")),
                (money.SHARED, _("Shared")),
                (money.WORK, _("Work")),
            )
        ),
    ]


def figures(user, asked: Asked, found, owed) -> dict:
    """The cards: totals, the budgets set, what was for others, the charts."""
    home, trip, bucket = user.profile.home_currency, asked.trip, asked.bucket
    plain, now = asked.plain, asked.year == timezone.localdate().year
    cards = pagedata.totals_card(found.totals, home)
    if trip and not asked.kind:
        cards = budgets.in_totals(cards, user, trip)
    if plain and not asked.kind:
        # One figure for what comes back, here and under "Owed to you": work
        # and other claims, money lent, and what friends owe from splits.
        cards["owed"] = pagedata.amount(owed.total) if owed.total else ""
    if bucket and bucket.counts_back:
        # This budget counts costs that are paid back: so does its "spent".
        cards["actual"] = pagedata.amount(found.totals.actual + found.back)
    return {
        "totals": cards,
        # This month's budget, or the trip's: not for a past year or a claim list.
        "budget": (
            budgets.card(user, trip, asked.month)
            if trip or (plain and (now or asked.month))
            else None
        ),
        # One named budget's page; and on Money itself, the named budgets there are.
        "bucket": (
            next(iter(budgets.bucket_cards_for(user, [bucket], asked.month)), None)
            if bucket and not asked.claim
            else None
        ),
        "buckets": budgets.bucket_cards(user) if plain and now else [],
        "given": _given(user, home, asked.year) if plain or asked.given else None,
        "charts": _charts(found.rows, asked.year if plain else None),
    }


def owed_back(found, owed, back: str) -> dict:
    """What is still to come back, each cost to claim, and by whom."""
    paid_back = found.all_totals.paid_back
    return {
        "by": _owed_by(owed),
        "total": pagedata.amount(owed.total),
        "paid_back": pagedata.amount(paid_back) if paid_back else "",
        "mark_url": url("work_mark"),
        "back": back,
        "items": [_claim(r) for r in owed.claims],
    }


def _claim(r) -> dict:
    return {
        "id": r.expense.pk,
        "date": write(r.date, "j M"),
        "description": r.description,
        "amount": f"{pagedata.amount(r.actual, r.currency)} {r.currency}",
        "claimed": r.claim == Expense.Claim.CLAIMED,
        "status": r.expense.get_claim_display(),
        # Part of it is back already: what is shown is what is left.
        "got": (
            f"{pagedata.amount(money.back_of(r.expense)[1], r.currency)} {r.currency}"
            if money.back_of(r.expense)[1]
            else ""
        ),
        "work_for": work.payer(r.expense),
        "is_work": r.expense.is_work,
        "details": " · ".join(x for x in (r.expense.work_event, r.expense.purpose) if x),
        "receipts": len(r.expense.receipts.all()),
        "url": url("expense_detail", r.expense.code),
        "edit_url": url("expense_edit", r.expense.code),
    }


def friends(asked: Asked, found) -> dict:
    """Who owes whom from split costs. Only on Money itself."""
    if not asked.plain:
        return {"balances": [], "balances_missing": 0, "split_owed": "", "split_owing": ""}
    owed, owing = spending.split_owed(found.balances), spending.split_owing(found.balances)
    return {
        "balances": [
            {
                "person": b.name,
                "owes_you": b.owes_you,
                "size": pagedata.amount(b.size),
                "items": len(b.expense_ids),
                "what": b.expense.description if b.expense else "",
                "settle_url": url("settle", b.person.pk) if b.person else "",
                "edit_url": url("expense_edit", b.expense.code) if b.expense else "",
            }
            for b in found.balances
        ],
        "balances_missing": found.balances_missing,
        "split_owed": pagedata.amount(owed) if owed else "",
        "split_owing": pagedata.amount(owing) if owing else "",
    }


def _note(r) -> str:
    """What a row is a part of, when it isn't the whole payment."""
    said = []
    if r.part and r.expense:
        whole = f"{pagedata.amount(r.expense.actual, r.currency)} {r.currency}"
        said.append(
            _("the work part of %(whole)s") % {"whole": whole}
            if r.part == money.WORK
            else _("the rest of %(whole)s, not for work") % {"whole": whole}
        )
    if r.period:
        days = {"from": write(r.period[0], "j M"), "to": write(r.period[1], "j M Y")}
        if r.slice and r.expense:  # a booking doesn't say when it was paid
            days["paid"] = write(r.paid, "j M Y")
            said.append(_("for %(from)s to %(to)s, paid %(paid)s") % days)
        else:
            said.append(_("for %(from)s to %(to)s") % days)
    return ", ".join(str(s) for s in said)


def row(r, asked: Asked) -> dict:
    home_value = r.actual_home if r.actual_home is not None else r.planned_home
    for_others = (
        given.amount_of(r.expense)
        if r.expense and r.expense.given and not r.claim and r.expense.actual
        else None
    )
    if asked.given and for_others is not None and home_value is not None and r.share:
        # In the list of what was for others, the figure is that part.
        home_value = home_value / r.share * for_others / r.expense.actual
    return {
        "given_part": (
            f"{pagedata.amount(for_others, r.currency)} {r.currency}"
            if for_others is not None
            else ""
        ),
        "key": (
            (f"p{r.pot[2]}" if r.pot else f"e{r.expense.pk}" if r.expense else f"b{r.booking.pk}")
            + (f"-{r.part}" if r.part else "")
            + (f"-{r.slice[0]}" if r.slice else "")
        ),
        "note": _note(r),
        "pot": (
            {"title": r.pot[0], "url": url("group_costs", r.pot[1]) if r.pot[1] else ""}
            if r.pot
            else None
        ),
        "date": write(r.date, "j M"),
        "description": r.description,
        "is_work": r.is_work,
        "kind": r.kind,
        "comes_back": r.comes_back,
        "owed": r.owed_back,
        "claim": str(Expense.Claim(r.claim).label) if r.claim and r.expense else "",
        # What of it was for others: the part first, then what it cost.
        "given": (
            _("%(kind)s: %(part)s of %(cost)s")
            % {
                "kind": r.expense.get_given_display(),
                "part": pagedata.amount(given.amount_of(r.expense), r.currency),
                "cost": pagedata.amount(r.expense.actual, r.currency),
            }
            if r.expense and r.expense.given and not r.claim and r.expense.actual
            else ""
        ),
        "work_for": r.expense.work_for if r.expense else "",
        "no_receipt": bool(r.expense and r.is_work and not r.expense.receipts.all()),
        "receipts": len(r.expense.receipts.all()) if r.expense else 0,
        "kind_url": url("expense_kind", r.expense.code) if r.expense else None,
        "from_booking": bool(r.booking),
        "upcoming": r.date > timezone.localdate(),
        "people": r.others + 1 if r.others else 0,
        "category": r.category_label,
        "planned": f"{pagedata.amount(r.planned, r.currency)} {r.currency}"
        if r.planned is not None
        else "",
        "actual": f"{pagedata.amount(r.actual, r.currency)} {r.currency}"
        if r.actual is not None
        else "",
        "converted": r.converted,
        "share": pagedata.amount(home_value) if r.converted else "",
        "url": (
            url("expense_detail", r.expense.code)
            if r.expense
            else url("booking_detail", r.booking.code)
            if r.booking
            else url("group_cost", r.pot[1], r.pot[2])
            if r.pot and r.pot[1]
            else None
        ),
        "edit_url": url("expense_edit", r.expense.code) if r.expense else None,
        "booking_url": url("booking_detail", r.booking.code) if r.booking else None,
        "track_url": (url("expense_create") + f"?booking={r.booking.pk}" if r.booking else None),
    }


def breakdowns(user, asked: Asked, found) -> dict:
    """Per category; on Money itself also per month and per trip."""
    totals, titles = found.totals, budgets.trip_titles(user) if asked.plain else {}

    def pair(label, values, link=None) -> dict:
        return {
            "label": label,
            "planned": pagedata.amount(values[0]) if values[0] else "",
            "actual": pagedata.amount(values[1]),
            "url": link,
        }

    by_category = totals.by_category
    own = sorted(set(by_category) - set(Expense.Kind.values), key=str.casefold)
    by_trip = sorted(
        ((titles.get(pk, _("No trip")), pk, v) for pk, v in totals.by_trip.items()),
        key=lambda t: (t[1] is None, t[0]),
    )
    return {
        "categories": [
            *(pair(label, by_category[k]) for k, label in Expense.Kind.choices if k in by_category),
            # Then the ones they made up, by name.
            *(pair(key, by_category[key]) for key in own),
        ],
        "months": [pair(write(month, "F"), v) for month, v in sorted(totals.by_month.items())]
        if asked.plain
        else [],
        "by_trip": [
            pair(title, v, f"{url('money')}?trip={pk}" if pk in titles else None)
            for title, pk, v in by_trip
        ]
        if asked.plain
        else [],
    }


def pots_card(user) -> dict:
    """The shared pots: the user's, those they are asked into, those that ended."""
    from .views_costs import ended_debts

    return {
        "list": [
            {
                "title": p.title,
                "url": url("group_costs", p.code),
                "people": [costs.name(m) for m in costs.people(p)],
            }
            for p in pots.my_pots(user)
        ],
        "invitations": [
            pagedata_group.invitation(m) for m in group.invitations(user) if m.trip.pot
        ],
        "ended": ended_debts(user),
        "can_start": pots.can_start(user),
        "new_url": url("pot_new"),
        "pricing": url("pricing"),
    }


def lent(states) -> dict:
    """Money lent, as Money shows it: what is still owed of each loan."""
    return {
        "new_url": url("loan_new"),
        "open": [_loan_row(s) for s in states if s.left > 0],
        "done": [_loan_row(s) for s in states if s.left <= 0],
    }


def _loan_row(s) -> dict:
    loan = s.loan
    return {
        "id": loan.pk,
        "to": loan.to,
        "date": write(loan.date, "j M Y"),
        "amount": f"{pagedata.amount(loan.amount)} {loan.currency}",
        "back": f"{pagedata.amount(s.back)} {loan.currency}" if s.back else "",
        "left": f"{pagedata.amount(s.left)} {loan.currency}",
        "written_off": loan.written_off,
        "note": loan.note,
        "url": url("loan_detail", loan.code),
    }


def _given(user, home, year) -> dict | None:
    """The quiet line on Money: what was spent on others. Nothing to show,
    no line."""
    sums = given.totals(user, home, year)
    if not sums["year_total"]:
        return None
    labels = dict(Expense.Given.choices)
    return {
        "month": pagedata.amount(sums["month_total"], home)
        if sums["month_total"] is not None
        else "",
        "year": pagedata.amount(sums["year_total"], home),
        "kinds": [
            {"label": str(labels[kind]), "total": pagedata.amount(value, home)}
            for kind, value in sums["year"].items()
            if value
        ],
        "url": url("money") + f"?given=1&year={year}",
    }


def _owed_by(owed) -> list:
    """What is owed back, per employer, client, business or person: only
    worth showing when there is more than one."""
    if len(owed.by) + bool(owed.friends) < 2:
        return []
    ordered = sorted(owed.by.items(), key=lambda kv: (kv[0] == "", -kv[1]))
    out = [{"name": name, "total": pagedata.amount(total)} for name, total in ordered]
    if owed.friends:
        # What friends owe from split costs: in the total, so in the list.
        out.append(
            {
                "name": str(_("Friends, from split costs")),
                "total": pagedata.amount(owed.friends),
            }
        )
    return out


def _charts(rows, year) -> dict:
    """Numbers for the page's two charts: spending per month split by kind,
    and per category. Money that comes back is not spending, so not here."""
    months: dict = {}
    if year:
        months = {date(year, m, 1): dict.fromkeys(money.KINDS, 0.0) for m in range(1, 13)}
    categories: dict = {}
    for r in rows:
        if r.comes_back or not r.converted or not r.actual_home:
            continue
        month = months.setdefault(r.date.replace(day=1), dict.fromkeys(money.KINDS, 0.0))
        month[r.kind] += float(r.actual_home)
        categories[r.category_key] = categories.get(r.category_key, 0.0) + float(r.actual_home)
    labels = dict(Expense.Kind.choices)
    return {
        "months": [
            {
                "label": write(m, "M"),
                "name": write(m, "F Y"),
                **{k: round(v, 2) for k, v in s.items()},
            }
            for m, s in sorted(months.items())
        ],
        "categories": [
            {"label": str(labels.get(key, key)), "value": round(value, 2)}
            for key, value in sorted(categories.items(), key=lambda kv: -kv[1])
        ],
    }
