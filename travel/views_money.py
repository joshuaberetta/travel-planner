"""Budgets and expenses (D3): owner-only money pages."""

import json
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models.functions import ExtractYear
from django.http import FileResponse, Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods, require_POST

from . import (
    billing,
    budgets,
    costs,
    forms_json,
    given,
    group,
    loans,
    lookalike,
    money,
    pagedata,
    pagedata_group,
    paging,
    pots,
    receipts,
    services,
    work,
)
from .currencies import CURRENCIES
from .dates import write
from .language import amount_box
from .models import Booking, Expense, Stay, Trip
from .models_budget import Bucket, Loan
from .pages import render_page, url
from .views import confirm_delete
from .views_costs import ended_debts


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@login_required
@billing.requires("money")
def money_overview(request):
    user = request.user
    home = user.profile.home_currency
    trip = None
    if _int(request.GET.get("trip")):
        try:
            trip = budgets.trip_for(user, _int(request.GET["trip"]))
        except services.NotFound as exc:
            raise Http404 from exc
    # One of the user's own budgets by name ("Business"): only what is kept in it.
    bucket = None
    if _int(request.GET.get("budget")) and trip is None:
        bucket = Bucket.objects.filter(owner=user, pk=_int(request.GET["budget"])).first()
        if bucket is None:
            raise Http404
    today = timezone.localdate()
    this_year = today.year
    # Another month's budget (?month=2026-11): never one still to come.
    month = budgets.month_from(request.GET.get("month"))
    if month is not None and (month >= budgets.month_of() or trip):
        month = None
    year = _int(request.GET.get("year")) or (month.year if month else this_year)
    claim = request.GET.get("claim")
    if claim not in (Expense.Claim.REIMBURSABLE, Expense.Claim.CLAIMED):
        claim = None
    # Two ways to read a year: by the day each thing was paid, or spread over
    # the days it is for (rent paid ahead, a year's subscription). The choice
    # is remembered.
    if request.GET.get("by") in ("paid", "used"):
        request.session["money_by"] = request.GET["by"]
    # Only what was spent on others, in a year (travel/given.py).
    only_given = request.GET.get("given") == "1" and not (claim or trip or bucket or month)
    by_use = (
        request.session.get("money_by") == "used"
        and not claim
        and not trip
        and not bucket
        and not only_given
    )
    if only_given:
        rows = money.expense_rows(given.expenses(user, date(year, 1, 1), date(year, 12, 31)))
        rows.sort(key=lambda r: (r.date, r.description))
    elif claim:
        rows = money.expense_rows(Expense.objects.filter(owner=user, claim=claim), only_work=True)
    elif bucket and bucket.period == Bucket.Period.MONTH:
        # A monthly one: the list is the month its bar is about.
        first = budgets.month_of(month)
        rows = money.rows_for(user, first, budgets._month_end(first), by_use=True, bucket=bucket)
    elif bucket:
        rows = money.rows_for(user, bucket=bucket)
    elif trip:
        rows = money.rows_for(user, trip=trip)
    else:
        rows = money.rows_for(user, date(year, 1, 1), date(year, 12, 31), by_use=by_use)
    # Totals of everything first, for the three kinds; then the one asked for.
    all_totals = money.total(rows, home)
    # Under Work, only what is for work: a friend's share to ask back is not.
    work_owed = money.total([r for r in rows if r.is_work and r.owed_back], home).owed
    kind = request.GET.get("kind")
    kind = kind if kind in money.KINDS and not claim else ""
    here = url("money") + (
        f"?budget={bucket.pk}"
        if bucket
        else f"?trip={trip.pk}"
        if trip
        else f"?given=1&year={year}"
        if only_given
        else f"?year={year}"
    )
    rows = money.of_kind(rows, kind)
    totals = money.total(rows, home) if kind else all_totals
    years = set(
        Expense.objects.filter(owner=user)
        .annotate(y=ExtractYear("date"))
        .values_list("y", flat=True)
        .distinct()
    )
    years |= {b.local_start.year for b in Booking.objects.filter(owner=user, cost__isnull=False)}
    for first, last in Expense.objects.filter(owner=user, covers_to__isnull=False).values_list(
        "covers_from", "covers_to"
    ):
        years |= set(range(first.year, last.year + 1))
    years |= {this_year, year}
    titles = budgets.trip_titles(user)
    owed, owed_missing = money.balances(user, home)
    split_owed = sum((b.amount for b in owed if b.owes_you), 0)
    split_owing = sum((b.size for b in owed if not b.owes_you), 0)

    def amount(value, currency=home) -> str:
        return pagedata.amount(value, currency)

    def note(r) -> str:
        """What a row is a part of, when it isn't the whole payment."""
        said = []
        if r.part and r.expense:
            whole = f"{amount(r.expense.actual, r.currency)} {r.currency}"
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

    def row(r) -> dict:
        home_value = r.actual_home if r.actual_home is not None else r.planned_home
        for_others = (
            given.amount_of(r.expense)
            if r.expense and r.expense.given and not r.claim and r.expense.actual
            else None
        )
        if only_given and for_others is not None and home_value is not None and r.share:
            # In the list of what was for others, the figure is that part.
            home_value = home_value / r.share * for_others / r.expense.actual
        return {
            "given_part": (
                f"{amount(for_others, r.currency)} {r.currency}" if for_others is not None else ""
            ),
            "key": (
                (
                    f"p{r.pot[2]}"
                    if r.pot
                    else f"e{r.expense.pk}"
                    if r.expense
                    else f"b{r.booking.pk}"
                )
                + (f"-{r.part}" if r.part else "")
                + (f"-{r.slice[0]}" if r.slice else "")
            ),
            "note": note(r),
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
                    "part": amount(given.amount_of(r.expense), r.currency),
                    "cost": amount(r.expense.actual, r.currency),
                }
                if r.expense and r.expense.given and not r.claim and r.expense.actual
                else ""
            ),
            "work_for": r.expense.work_for if r.expense else "",
            "no_receipt": bool(r.expense and r.is_work and not r.expense.receipts.all()),
            "receipts": len(r.expense.receipts.all()) if r.expense else 0,
            "kind_url": url("expense_kind", r.expense.code) if r.expense else None,
            "from_booking": bool(r.booking),
            "upcoming": r.date > today,
            "people": r.others + 1 if r.others else 0,
            "category": r.category_label,
            "planned": f"{amount(r.planned, r.currency)} {r.currency}"
            if r.planned is not None
            else "",
            "actual": f"{amount(r.actual, r.currency)} {r.currency}"
            if r.actual is not None
            else "",
            "converted": r.converted,
            "share": amount(home_value) if r.converted else "",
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
            "track_url": (
                url("expense_create") + f"?booking={r.booking.pk}" if r.booking else None
            ),
        }

    fixed = set(Expense.Kind.values)

    def pair(label, values, link=None) -> dict:
        return {
            "label": label,
            "planned": amount(values[0]) if values[0] else "",
            "actual": amount(values[1]),
            "url": link,
        }

    by_trip = sorted(
        ((titles.get(pk, _("No trip")), pk, v) for pk, v in totals.by_trip.items()),
        key=lambda t: (t[1] is None, t[0]),
    )
    plain = not trip and not claim and not bucket and not only_given
    # Spread over months, an expense is still one thing to claim.
    to_claim, seen = [], set()
    for r in rows:
        if r.owed_back and r.expense and r.expense.pk not in seen:
            seen.add(r.expense.pk)
            to_claim.append(r.whole or r)
    owed_rows, owed_totals = rows, all_totals
    lent = loans.states(user) if plain and kind != money.WORK else []
    lent_left = sum((s.left_home or 0 for s in lent), 0)
    if plain:
        # On Money itself: everything still owed, also from earlier years.
        to_claim, owed_totals = money.owed(user, home)
        if kind == money.WORK:
            to_claim = [r for r in to_claim if r.is_work]
            owed_totals = money.total(to_claim, home)
        owed_rows = to_claim
    # One figure for what comes back, in the tile and under "Owed to you":
    # work and other claims, money lent, and what friends owe from splits.
    friends = split_owed if plain and kind != money.WORK else 0
    owed_total = owed_totals.owed + lent_left + friends
    cards = (
        budgets.in_totals(pagedata.totals_card(totals, home), user, trip)
        if trip and not kind
        else pagedata.totals_card(totals, home)
    )
    if plain and not kind:
        cards["owed"] = amount(owed_total) if owed_total else ""
    if bucket and bucket.counts_back:
        # This budget counts costs that are paid back: so does its "spent".
        back = sum(
            (r.actual_home for r in rows if r.converted and r.comes_back and r.actual_home), 0
        )
        cards["actual"] = amount(totals.actual + back)
    # The list itself: newest first, a page at a time. Everything above it is
    # worked out from the whole year.
    shown, pager = paging.cut(request, rows[::-1], anchor="items")
    return render_page(
        request,
        "money/Money",
        {
            # Nothing entered in any year: what the page is for, and where to start.
            "empty": plain and not kind and not month and not rows and years == {this_year},
            "trip": (
                {"id": trip.pk, "title": trip.title, "url": budgets.trip_url(user, trip)}
                if trip
                else None
            ),
            "claim": Expense.Claim(claim).label if claim else "",
            "given_only": only_given,
            "given": _given(user, home, year) if plain or only_given else None,
            # One named budget's page; and on Money itself, the named budgets there are.
            "bucket": (
                next((c for c in budgets.bucket_cards_for(user, [bucket], month)), None)
                if bucket and not claim
                else None
            ),
            "buckets": budgets.bucket_cards(user) if plain and year == this_year else [],
            "bucket_new_url": url("bucket_new"),
            "year": year,
            "years": sorted(years),
            "by": (
                {
                    "now": "used" if by_use else "paid",
                    "paid_url": f"{url('money')}?year={year}&by=paid",
                    "used_url": f"{url('money')}?year={year}&by=used",
                }
                if plain
                else None
            ),
            "home": home,
            "totals": cards,
            # This month's budget, or the trip's: not for a past year or a claim list.
            "budget": (
                budgets.card(user, trip, month)
                if trip or (plain and (year == this_year or month))
                else None
            ),
            "kind": kind,
            "kinds": (
                [
                    {"key": "", "label": _("All"), "spent": amount(all_totals.actual), "url": here},
                    *(
                        {
                            "key": key,
                            "label": label,
                            "spent": amount(getattr(all_totals, key)),
                            # Work that is paid back isn't spending: say what is owed.
                            "owed": (amount(work_owed) if key == money.WORK and work_owed else ""),
                            "url": f"{here}&kind={key}",
                        }
                        for key, label in (
                            (money.PERSONAL, _("Only mine")),
                            (money.SHARED, _("Shared")),
                            (money.WORK, _("Work")),
                        )
                    ),
                ]
                if not claim
                else []
            ),
            "charts": _charts(rows, year if plain else None),
            "owed_back": {
                "by": _owed_by(owed_rows, lent, friends),
                "total": amount(owed_total),
                "paid_back": amount(all_totals.paid_back) if all_totals.paid_back else "",
                "mark_url": url("work_mark"),
                "back": request.get_full_path(),
                "items": [
                    {
                        "id": r.expense.pk,
                        "date": write(r.date, "j M"),
                        "description": r.description,
                        "amount": f"{amount(r.actual, r.currency)} {r.currency}",
                        "claimed": r.claim == Expense.Claim.CLAIMED,
                        "status": r.expense.get_claim_display(),
                        # Part of it is back already: what is shown is what is left.
                        "got": (
                            f"{amount(money.back_of(r.expense)[1], r.currency)} {r.currency}"
                            if money.back_of(r.expense)[1]
                            else ""
                        ),
                        "work_for": work.payer(r.expense),
                        "is_work": r.expense.is_work,
                        "details": " · ".join(
                            x for x in (r.expense.work_event, r.expense.purpose) if x
                        ),
                        "receipts": len(r.expense.receipts.all()),
                        "url": url("expense_detail", r.expense.code),
                        "edit_url": url("expense_edit", r.expense.code),
                    }
                    for r in to_claim
                ],
            },
            "lent": _lent(lent) if plain else None,
            "add_url": url("expense_create")
            + (f"?budget={bucket.pk}" if bucket else f"?trip={trip.pk}" if trip else ""),
            "pots": (
                {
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
                if plain
                else None
            ),
            "balances": [
                {
                    "person": b.name,
                    "owes_you": b.owes_you,
                    "size": amount(b.size),
                    "items": len(b.expense_ids),
                    "what": b.expense.description if b.expense else "",
                    "settle_url": url("settle", b.person.pk) if b.person else "",
                    "edit_url": url("expense_edit", b.expense.code) if b.expense else "",
                }
                for b in owed
            ]
            if plain
            else [],
            "balances_missing": owed_missing if plain else 0,
            "split_owed": amount(split_owed) if plain and split_owed else "",
            "split_owing": amount(split_owing) if plain and split_owing else "",
            "rows": [row(r) for r in shown],
            "pager": pager,
            "categories": [
                *[
                    pair(label, totals.by_category[key])
                    for key, label in Expense.Kind.choices
                    if key in totals.by_category
                ],
                # Then the ones they made up, by name.
                *[
                    pair(key, totals.by_category[key])
                    for key in sorted(set(totals.by_category) - fixed, key=str.casefold)
                ],
            ],
            "months": [pair(write(month, "F"), v) for month, v in sorted(totals.by_month.items())]
            if plain
            else [],
            "by_trip": [
                pair(title, v, f"{url('money')}?trip={pk}" if pk in titles else None)
                for title, pk, v in by_trip
            ]
            if plain
            else [],
        },
        title=_("Money"),
    )


def _lent(states) -> dict:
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


def _owed_by(rows, lent=(), friends=0) -> list:
    """What is owed back, per employer, client, business or person: only
    worth showing when there is more than one. A cost paid for a business
    and money lent to it stand under the one name."""
    sums: dict = {}
    for s in lent:
        if s.left_home:
            sums[s.loan.to] = sums.get(s.loan.to, 0) + s.left_home
    for r in rows:
        if r.owed_back and r.expense and r.converted:
            name = work.payer(r.expense)
            sums[name] = sums.get(name, 0) + (r.actual_home or 0)
    if len(sums) + bool(friends) < 2:
        return []
    ordered = sorted(sums.items(), key=lambda kv: (kv[0] == "", -kv[1]))
    out = [{"name": name, "total": pagedata.amount(total)} for name, total in ordered]
    if friends:
        # What friends owe from split costs: in the total, so in the list.
        out.append({"name": str(_("Friends, from split costs")), "total": pagedata.amount(friends)})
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


def _next(request) -> str:
    """Where a form asked to go back to, if that is a page of ours."""
    back = request.POST.get("next") or ""
    safe = back.startswith("/") and url_has_allowed_host_and_scheme(back, allowed_hosts=None)
    return back if safe else ""


def _get(request, pk):
    try:
        return services.get_editable(request.user, Expense, pk)
    except services.NotFound as exc:
        raise Http404 from exc


def _back(expense):
    trip_id = expense.trip_id or (expense.stay.trip_id if expense.stay_id else None)
    if trip_id:
        return reverse("travel:money") + f"?trip={trip_id}"
    return reverse("travel:money") + f"?year={expense.date.year}"


def _form_page(request, form, title, expense=None):
    same = []
    if request.method == "POST":
        if expense is None and not request.POST.get("confirm_duplicate") and form.is_valid():
            # Entered already? Ask before there are two.
            data = form.cleaned_data
            if data.get("actual") is not None:
                same = lookalike.lines(
                    request.user,
                    data["actual"],
                    data.get("currency"),
                    data.get("date"),
                    booking=data.get("booking"),
                )
        try:
            if same:
                raise services.ServiceError("looks entered already")
            saved = services.save_form(request.user, form, channel="web")
        except services.ServiceError:
            pass  # the form shows its errors
        else:
            messages.success(request, _("Saved “%(saved)s”.") % {"saved": saved})
            # A changed cost goes back to its own page; a new one to the list it joins.
            return redirect(url("expense_detail", saved.code) if expense else _back(saved))
    return render_page(
        request,
        "money/ExpenseForm",
        {
            "heading": title,
            "duplicate": same,
            "form": forms_json.describe(form),
            "cancel": url("expense_detail", expense.code) if expense else url("money"),
            "delete_url": url("expense_delete", expense.code) if expense else None,
            "work_for_names": work.names(request.user),
            "own_categories": money.own_categories(request.user),
            # Whoever pays as a rule: only someone else is worth opening the fold for.
            "me": str(request.user.person.pk),
            # Named budgets that leave paid-back costs out: the form says so.
            "budgets_without_back": [
                str(pk)
                for pk in Bucket.objects.filter(owner=request.user, counts_back=False).values_list(
                    "pk", flat=True
                )
            ],
            # Parts that won't come back can be counted as a treat, in one press.
            "treat_url": (
                url("expense_treat", expense.code)
                if expense and not expense.given and given.lost_part(expense) > 0
                else ""
            ),
            # What counts for others as it stands: also when the split says it.
            "given_part": (
                f"{pagedata.amount(given.amount_of(expense), expense.currency)} {expense.currency}"
                if expense and expense.given and expense.actual and not expense.claim
                else ""
            ),
            "receipts": (
                {
                    "upload": url("expense_receipts", expense.code),
                    "max": receipts.MAX_RECEIPTS,
                    "is_work": expense.is_work,
                    "list": [
                        {"id": r.pk, "name": r.name, "url": url("expense_receipt", r.pk)}
                        for r in expense.receipts.all()
                    ],
                }
                if expense
                else None
            ),
            "kind": (
                {
                    "now": money.WORK if expense.is_work else money.PERSONAL,
                    "back": bool(expense.claim),
                    "split": money.split_of(expense) is not None,
                    "url": url("expense_kind", expense.code),
                    "budget": expense.bucket.name if expense.bucket_id else "",
                    "pots": [{"code": p.code, "title": p.title} for p in pots.my_pots(request.user)]
                    if expense.actual is not None
                    else [],
                }
                if expense
                else None
            ),
        },
        title=title,
        status=422 if form.is_bound else 200,
    )


def _initial(request) -> dict:
    """Prefill from ?trip=, ?stay= or ?booking=."""
    user, get, initial = request.user, request.GET, {"date": timezone.localdate()}
    if (
        _int(get.get("trip"))
        and Trip.objects.filter(owner=user, pot=False, pk=_int(get["trip"])).exists()
    ):
        initial["trip"] = _int(get["trip"])
    if (
        _int(get.get("budget"))
        and Bucket.objects.filter(owner=user, closed=False, pk=_int(get["budget"])).exists()
    ):
        initial["bucket"] = _int(get["budget"])
    if _int(get.get("stay")):
        try:
            stay = services.get_editable(user, Stay, _int(get["stay"]))
        except services.NotFound:
            stay = None
        if stay:
            initial.update(
                stay=stay.pk,
                trip=stay.trip_id,
                date=stay.start_date,
                is_work=stay.category == "work",
            )
    if _int(get.get("booking")):
        b = Booking.objects.filter(owner=user, pk=_int(get["booking"])).first()
        if b:
            initial.update(
                booking=b.pk,
                description=b.label,
                category=money.BOOKING_CATEGORY.get(b.kind, Expense.Kind.TRANSPORT),
                date=b.local_start.date(),
                actual=b.cost,
                stay=b.stay_id,
                trip=b.trip_id or (b.stay.trip_id if b.stay_id else None),
                is_work=bool(b.stay_id and b.stay.category == "work"),
            )
            if b.currency:
                initial["currency"] = b.currency
    return initial


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def expense_create(request):
    data = request.POST.copy() if request.method == "POST" else None
    if data is not None and data.get("category") in ("", Expense.Kind.OTHER):
        # Left on "Other": file it by its words ("dinner", "groceries").
        data["category"] = pots.guess_category(data.get("description")) or Expense.Kind.OTHER
    form = services.expense_form(request.user, data, initial=_initial(request))
    return _form_page(request, form, _("New expense"))


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def expense_edit(request, pk):
    expense = _get(request, pk)
    form = services.expense_form(request.user, request.POST or None, instance=expense)
    return _form_page(request, form, _("Edit %(expense)s") % {"expense": expense}, expense)


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def expense_delete(request, pk):
    expense = _get(request, pk)
    if request.method == "POST":
        back = _back(expense)
        label = services.delete(request.user, expense, channel="web")
        messages.success(request, _("Deleted “%(label)s”.") % {"label": label})
        return redirect(back)
    return confirm_delete(request, expense, "expense", url("expense_detail", expense.code))


@login_required
@billing.requires("money")
@require_POST
def settle(request, person_pk):
    """Mark this person settled on every open shared expense (logged). With
    `lost`, what they owe won't be paid back: it becomes the user's own
    spending, in the month of each cost."""
    owed, _rest = money.balances(request.user, request.user.profile.home_currency)
    lost = bool(request.POST.get("lost"))
    mine = [b for b in owed if b.person and b.person.pk == person_pk and (b.owes_you or not lost)]
    if not mine:
        raise Http404
    field = "lost_with" if lost else "settled_with"
    ids = {pk for b in mine for pk in b.expense_ids}
    for expense in Expense.objects.filter(owner=request.user, pk__in=ids):
        now = [p.pk for p in getattr(expense, field).all()] + [person_pk]
        services.save_expense(request.user, {field: now}, expense, channel="web")
    name = mine[0].person.name
    messages.success(
        request,
        _("Noted: %(name)s won't pay that back. It counts as your own spending now.")
        % {"name": name}
        if lost
        else _("Settled up with %(name)s.") % {"name": name},
    )
    return redirect("travel:money")


@login_required
@billing.requires("money")
@require_POST
def expense_treat(request, pk):
    """The parts that won't be paid back were a treat: say so, in one press."""
    expense = _get(request, pk)
    if given.make_treat(request.user, expense):
        messages.success(request, _("Counted as a treat. Your totals stay as they were."))
    return redirect("travel:expense_edit", expense.code)


@login_required
@billing.requires("money")
@require_POST
def expense_kind(request, pk):
    """One step between the three kinds: only yours, work, or shared in a pot."""
    expense = _get(request, pk)
    kind = request.POST.get("kind")
    try:
        if kind == money.SHARED:
            pot = pots.get_pot(request.user, request.POST.get("pot") or "")
            work.to_pot(request.user, expense, pot, channel="web")
            messages.success(
                request,
                _("Moved “%(what)s” into “%(pot)s”, split equally. Everyone there sees it now.")
                % {"what": expense.description, "pot": pot.title},
            )
            return redirect("travel:group_costs", pot.code)
        if kind not in (money.WORK, money.PERSONAL):
            raise Http404
        work.set_work(request.user, expense, kind == money.WORK, channel="web")
    except (services.ServiceError, costs.CostError) as exc:
        messages.error(request, str(exc))
        return redirect("travel:expense_edit", expense.code)
    messages.success(
        request,
        (
            _(
                "“%(what)s” is a work expense now: %(part)s %(currency)s of it is owed back, "
                "and the rest stays in your spending."
            )
            if expense.work_part and expense.work_part != expense.actual
            else _("“%(what)s” is a work expense now: owed back, and out of your spending.")
        )
        % {
            "what": expense.description,
            "part": pagedata.amount(expense.work_part or 0, expense.currency),
            "currency": expense.currency,
        }
        if kind == money.WORK
        else _("“%(what)s” is only yours now, and counts in your spending.")
        % {"what": expense.description},
    )
    return redirect(_next(request) or _back(expense))


@login_required
@billing.requires("money")
@require_POST
def work_mark(request):
    """Mark several costs that are paid back as asked for, or as paid back."""
    status = request.POST.get("status")
    back = _next(request) or reverse("travel:money")
    if status not in (Expense.Claim.CLAIMED, Expense.Claim.REIMBURSED):
        raise Http404
    ids = [_int(v) for v in request.POST.getlist("ids")]
    chosen = list(Expense.objects.filter(owner=request.user, pk__in=[i for i in ids if i]))
    if not chosen:
        messages.error(request, _("Tick the expenses to mark first."))
        return redirect(back)
    try:
        changed = work.mark(
            request.user,
            chosen,
            status,
            channel="web",
            # The day the money came, for the record: today unless said.
            on=timezone.localdate() if status == Expense.Claim.REIMBURSED else None,
        )
    except services.ServiceError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    messages.success(
        request,
        ngettext(
            "Marked %(count)s expense as %(status)s.",
            "Marked %(count)s expenses as %(status)s.",
            len(changed),
        )
        % {"count": len(changed), "status": Expense.Claim(status).label.lower()},
    )
    return redirect(back)


@login_required
@billing.requires("money")
@require_POST
def expense_receipts(request, pk):
    """Attach receipts to one of your own expenses, or take one away."""
    expense = _get(request, pk)
    back = redirect("travel:expense_edit", expense.code)
    try:
        if request.POST.get("remove"):
            name = receipts.remove(request.user, request.POST["remove"])
            messages.success(request, _("Removed “%(name)s”.") % {"name": name})
            return back
        uploads = request.FILES.getlist("receipts")
        if not uploads:
            messages.error(request, _("Choose a file to attach."))
            return back
        for upload in uploads:
            if upload.size > receipts.MAX_BYTES:
                raise receipts.ReceiptError(_("That file is over 10 MB. Try a smaller one."))
            receipts.add(request.user, expense, upload.name, upload.read())
    except services.ServiceError as exc:
        messages.error(request, str(exc))
        return back
    messages.success(
        request,
        ngettext("Attached %(count)s receipt.", "Attached %(count)s receipts.", len(uploads))
        % {"count": len(uploads)},
    )
    return back


@login_required
@billing.requires("money")
def expense_receipt(request, pk):
    """A receipt's file, for the expense's owner only."""
    try:
        receipt = receipts.get(request.user, pk)
    except services.NotFound as exc:
        raise Http404 from exc
    kind = receipts.media_type(receipt)
    try:
        response = FileResponse(
            receipt.file.open("rb"),
            content_type=kind,
            # A PDF is only ever handed over as a download, never shown in the page.
            as_attachment=kind == "application/pdf",
            filename=receipt.name,
        )
    except FileNotFoundError as exc:
        raise Http404 from exc
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@login_required
@require_http_methods(["GET", "POST"])
def categories(request):
    """The user's own expense categories: add one before using it, or take
    one off the list."""
    user = request.user
    if request.method == "POST":
        add = [request.POST.get("name", "")] if request.POST.get("do") == "add" else []
        remove = [request.POST.get("name", "")] if request.POST.get("do") == "remove" else []
        done = money.keep_categories(user, add, remove)
        if done["added"]:
            messages.success(request, _("Added “%(name)s”.") % {"name": done["added"][0]})
        elif done["removed"]:
            name = done["removed"][0]
            messages.success(request, _("Took “%(name)s” off.") % {"name": name})
            if budgets.lines_for(user, name):
                messages.info(
                    request,
                    _(
                        "“%(name)s” still has a line in a budget. It stays there until you "
                        "remove it on the budget's page."
                    )
                    % {"name": name},
                )
        elif add:
            messages.info(request, _("That one is there already."))
        return redirect("travel:money_categories")
    used, kept = money.in_use(user), set(user.profile.expense_categories or [])
    return render_page(
        request,
        "money/Categories",
        {
            "fixed": [str(label) for _key, label in Expense.Kind.choices],
            "own": [
                {"name": name, "used": name in used, "kept": name in kept}
                for name in money.own_categories(user)
            ],
            "back": url("money"),
        },
        title=_("Your categories"),
    )


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def loan_edit(request, pk=None):
    """Money lent to a business of the user's own or to a person: add one,
    change it, and say what has come back."""
    user = request.user
    loan = None
    if pk is not None:
        loan = Loan.objects.filter(owner=user, pk=pk).first()
        if loan is None:
            raise Http404
    if request.method == "POST":
        post, do = request.POST, request.POST.get("do", "save")
        try:
            if do == "remove" and loan:
                loan.delete()
                messages.success(request, _("Removed. It was never counted as spending."))
                return redirect(url("money"))
            if do == "repay" and loan:
                loans.repay(user, loan, post.get("amount", ""), post.get("date"), post.get("note"))
                messages.success(request, _("Noted as paid back."))
            elif do == "undo" and loan:
                loans.take_back(user, loan, _int(post.get("repayment")))
                messages.success(request, _("Repayment removed."))
            elif do in ("write_off", "restore") and loan:
                loans.write_off(user, loan, do == "write_off")
                messages.success(
                    request,
                    _("Marked as not coming back. It is no longer owed to you.")
                    if do == "write_off"
                    else _("Owed to you again."),
                )
            else:
                loan = loans.save(
                    user,
                    to=post.get("to", ""),
                    amount=post.get("amount", ""),
                    currency=post.get("currency", ""),
                    day=post.get("date", ""),
                    note=post.get("note", ""),
                    loan=loan,
                )
                messages.success(request, _("Saved."))
        except services.ServiceError as exc:
            messages.error(request, str(exc))
            return redirect(request.get_full_path())
        return redirect(url("loan_detail", loan.code))
    home = user.profile.home_currency
    now = loans.state(loan, home) if loan else None
    return render_page(
        request,
        "money/Loan",
        {
            "back": url("loan_detail", loan.code) if loan else url("money"),
            "is_new": loan is None,
            "to": loan.to if loan else "",
            "amount": amount_box(loan.amount, loan.currency) if loan else "",
            "currency": loan.currency if loan else home,
            "date": (loan.date if loan else timezone.localdate()).isoformat(),
            "today": timezone.localdate().isoformat(),
            "note": loan.note if loan else "",
            "written_off": bool(loan and loan.written_off),
            "left": f"{pagedata.amount(now.left)} {loan.currency}" if loan else "",
            "owed": bool(loan and now.left > 0),
            "currencies": sorted(CURRENCIES),
            "names": sorted({*work.names(user), *(s.loan.to for s in loans.states(user))}),
            "repayments": [
                {
                    "id": r.pk,
                    "amount": f"{pagedata.amount(r.amount)} {loan.currency}",
                    "date": write(r.date, "j M Y"),
                    "note": r.note,
                }
                for r in (loan.repayments.all() if loan else [])
            ],
        },
        title=loan.to if loan else _("Money lent"),
    )


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def bucket_edit(request, pk=None):
    """Add or change a budget of the user's own, by name: "Business",
    "Wedding". Beside the personal one; an expense is in one of them."""
    user = request.user
    bucket = None
    if pk is not None:
        bucket = Bucket.objects.filter(owner=user, pk=pk).first()
        if bucket is None:
            raise Http404
    if request.method == "POST":
        post = request.POST
        try:
            if post.get("do") == "remove" and bucket:
                held = budgets.remove_bucket(user, bucket)
                messages.success(
                    request,
                    ngettext(
                        "Budget removed. Its %(n)s expense is in your personal budget again.",
                        "Budget removed. Its %(n)s expenses are in your personal budget again.",
                        held,
                    )
                    % {"n": held}
                    if held
                    else _("Budget removed."),
                )
                return redirect(url("money"))
            saved = budgets.save_bucket(
                user,
                name=post.get("name", ""),
                period=post.get("period", ""),
                amount=post.get("amount", ""),
                currency=post.get("currency", ""),
                bucket=bucket,
                closed=(post.get("closed") == "on") if bucket else None,
                counts_back=post.get("counts_back") == "on",
            )
        except services.ServiceError as exc:
            messages.error(request, str(exc))
            return redirect(request.get_full_path())
        messages.success(request, _("Budget saved."))
        return redirect(url("money") if saved.closed else url("money") + f"?budget={saved.pk}")
    home = user.profile.home_currency
    return render_page(
        request,
        "money/Bucket",
        {
            "back": url("money") + (f"?budget={bucket.pk}" if bucket else ""),
            "is_new": bucket is None,
            "name": bucket.name if bucket else "",
            "period": bucket.period if bucket else Bucket.Period.MONTH,
            "amount": (
                amount_box(bucket.amount, bucket.currency) if bucket and bucket.amount else ""
            ),
            "currency": bucket.currency if bucket else home,
            "closed": bool(bucket and bucket.closed),
            "counts_back": bool(bucket and bucket.counts_back),
            "expenses": Expense.objects.filter(owner=user, bucket=bucket).count() if bucket else 0,
            "currencies": sorted(CURRENCIES),
            "closed_ones": [
                {"name": b.name, "url": url("bucket_edit", b.pk)}
                for b in budgets.buckets(user, closed=True)
                if b.closed and (bucket is None or b.pk != bucket.pk)
            ],
        },
        title=bucket.name if bucket else _("Another budget"),
    )


@login_required
@billing.requires("money")
@require_http_methods(["GET", "POST"])
def budget(request):
    """Set the budget: for every month, or for one trip (?trip=). A total,
    and a line for each category that should have its own."""
    user = request.user
    trip = None
    if _int(request.GET.get("trip")):
        try:
            trip = budgets.trip_for(user, _int(request.GET["trip"]))
        except services.NotFound as exc:
            raise Http404 from exc
    back = url("money")
    if trip:
        # A member's own budget for a group trip is reached from its costs.
        mine = trip.owner_id == user.pk
        back = url("trip_detail", trip.code) if mine else url("group_costs", trip.code)
    if request.method == "POST":
        try:
            if request.POST.get("do") == "remove":
                budgets.save_all(user, [], trip=trip)
                messages.success(request, _("Budget removed."))
                return redirect(back)
            try:
                sent = json.loads(request.POST.get("lines") or "[]")
                lines = [(str(row["category"]), row["amount"]) for row in sent]
            except (ValueError, TypeError, KeyError):
                lines = []
            lines.append(("", request.POST.get("total", "")))
            given = any(str(amount or "").strip() for _name, amount in lines)
            had = bool(budgets.for_trip(user, trip) if trip else budgets.monthly(user))
            if not given and not had:
                raise budgets.BudgetError(_("Type an amount first."))
            budgets.save_all(user, lines, request.POST.get("currency", ""), trip)
            if not given:
                messages.success(request, _("Budget removed."))
                return redirect(back)
        except services.ServiceError as exc:
            messages.error(request, str(exc))
            return redirect(request.get_full_path())
        messages.success(request, _("Budget saved."))
        return redirect(back)
    home = user.profile.home_currency
    have = budgets.for_trip(user, trip) if trip else budgets.monthly(user)
    currency = have[0].currency if have else home
    amount = pagedata.amount

    fixed = [{"value": key, "label": str(label)} for key, label in Expense.Kind.choices]
    own = [{"value": name, "label": name} for name in money.own_categories(user)]
    if trip:
        start = budgets.suggest_trip(user, trip, currency)
        suggest = {"": start} if start else {}
        hint = _("What you had planned for this trip adds up to %(amount)s %(currency)s.")
    else:
        suggest = budgets.suggest_monthly(user, currency)
        hint = _("Your last few months came to about %(amount)s %(currency)s a month.")
    copies = []
    for other in budgets.trips_with(user) if trip else []:
        if other.pk == trip.pk:
            continue
        theirs = budgets.for_trip(user, other)
        copies.append(
            {
                "title": other.title,
                "currency": theirs[0].currency,
                "total": next((amount_box(b.amount, b.currency) for b in theirs if not b.key), ""),
                "lines": [
                    {"category": b.key, "amount": amount_box(b.amount, b.currency)}
                    for b in theirs
                    if b.key
                ],
            }
        )
    return render_page(
        request,
        "money/Budget",
        {
            "trip": trip.title if trip else "",
            "month": write(budgets.month_of(), "F"),
            "currency": currency,
            "currencies": sorted(CURRENCIES),
            "total": next((amount_box(b.amount, b.currency) for b in have if not b.key), ""),
            "lines": [
                {"category": b.key, "amount": amount_box(b.amount, b.currency)}
                for b in have
                if b.key
            ],
            "categories": fixed + own,
            # One of the user's own counts inside its fixed category when that has a line.
            "inside": budgets.parents(user),
            "suggest": {k: amount_box(v, currency) for k, v in suggest.items() if v is not None},
            "hint": (
                hint % {"amount": amount(suggest[""]), "currency": currency}
                if suggest.get("")
                else ""
            ),
            "copies": copies[:8],
            "has": bool(have),
            "back": back,
        },
        title=_("Trip budget") if trip else _("Monthly budget"),
    )
