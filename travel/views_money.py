"""Budgets and expenses (D3): owner-only money pages."""

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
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
    chat_files,
    costs,
    forms_json,
    given,
    loans,
    lookalike,
    money,
    pagedata,
    pagedata_money,
    paging,
    pots,
    receipts,
    services,
    spending,
    work,
)
from .currencies import CURRENCIES
from .dates import write
from .language import amount_box
from .models import Booking, Expense, Stay, Trip
from .models_budget import Bucket, Loan
from .pages import render_page, url
from .views import confirm_delete


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@login_required
@billing.requires("money")
def money_overview(request):
    user = request.user
    asked = _asked(request)
    found = spending.overview(
        user,
        *asked.days,
        trip=asked.trip,
        bucket=asked.bucket,
        by_use=asked.by_use or asked.monthly,
        claim=asked.claim,
        given=asked.given,
        kind=asked.kind,
    )
    # On Money itself: everything still owed, also from earlier years.
    owed = (
        spending.owed(user, found.balances, only_work=asked.kind == money.WORK)
        if asked.plain
        else spending.owed_in(found)
    )
    # The list itself: newest first, a page at a time. Everything above it is
    # worked out from the whole year.
    shown, pager = paging.cut(request, found.rows[::-1], anchor="items")
    return render_page(
        request,
        "money/Money",
        {
            **pagedata_money.heading(user, asked, found),
            **pagedata_money.figures(user, asked, found, owed),
            "owed_back": pagedata_money.owed_back(found, owed, request.get_full_path()),
            **pagedata_money.friends(asked, found),
            "rows": [pagedata_money.row(r, asked) for r in shown],
            "pager": pager,
            **pagedata_money.breakdowns(user, asked, found),
            # Only on Money itself.
            "lent": pagedata_money.lent(owed.lent) if asked.plain else None,
            "pots": pagedata_money.pots_card(user) if asked.plain else None,
        },
        title=_("Money"),
    )


def _asked(request) -> pagedata_money.Asked:
    """What the address asks to see: a year, a trip, a named budget, a claim
    state or what was for others. Only the user's own, or not found."""
    user, get = request.user, request.GET
    trip = bucket = None
    if _int(get.get("trip")):
        try:
            trip = budgets.trip_for(user, _int(get["trip"]))
        except services.NotFound as exc:
            raise Http404 from exc
    # One of the user's own budgets by name ("Business"): only what is kept in it.
    if _int(get.get("budget")) and trip is None:
        bucket = Bucket.objects.filter(owner=user, pk=_int(get["budget"])).first()
        if bucket is None:
            raise Http404
    # Another month's budget (?month=2026-11): never one still to come.
    month = budgets.month_from(get.get("month"))
    if month is not None and (month >= budgets.month_of() or trip):
        month = None
    claim = get.get("claim")
    if claim not in (Expense.Claim.REIMBURSABLE, Expense.Claim.CLAIMED):
        claim = ""
    # Two ways to read a year: by the day each thing was paid, or spread over
    # the days it is for (rent paid ahead, a year's subscription). The choice
    # is remembered.
    if get.get("by") in ("paid", "used"):
        request.session["money_by"] = get["by"]
    kind = get.get("kind")
    asked = pagedata_money.Asked(
        year=_int(get.get("year")) or (month or timezone.localdate()).year,
        month=month,
        trip=trip,
        bucket=bucket,
        claim=claim,
        # Only what was spent on others, in a year (travel/given.py).
        given=get.get("given") == "1" and not (claim or trip or bucket or month),
        kind=kind if kind in money.KINDS and not claim else "",
    )
    asked.by_use = asked.plain and request.session.get("money_by") == "used"
    return asked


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


def _form_page(request, form, title, expense=None, sent=None, offer=None):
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
            chat_files.follow(request, sent, offer, saved)
            # A changed cost goes back to its own page; a new one to the list it joins.
            return redirect(url("expense_detail", saved.code) if expense else _back(saved))
    return render_page(
        request,
        "money/ExpenseForm",
        {
            "heading": title,
            "duplicate": same,
            # A file sent to Vee that goes on it when it is saved.
            "with_file": chat_files.waiting_row(sent),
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
                        {"id": r.pk, **receipts.shown(r, url("expense_receipt", r.pk))}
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
    sent, offer, said = chat_files.initial(request.user, request.GET)
    form = services.expense_form(request.user, data, initial={**_initial(request), **said})
    return _form_page(request, form, _("New expense"), sent=sent, offer=offer)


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
