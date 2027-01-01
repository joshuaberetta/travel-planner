"""Shared costs on a group trip: the page, the form, receipts and exports.
Who may do what is decided in travel/costs.py."""

from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from django.views.decorators.http import require_GET, require_http_methods

from . import budgets, costs, group, lookalike, money, pagedata, paging, pots
from .currencies import CURRENCIES
from .dates import format_dates
from .language import amount
from .models import Expense
from .models_costs import MAX_RECEIPTS, TripCost, TripReceipt
from .pages import render_page, url
from .views_group import _trip

SPLITS = [[value, label] for value, label in TripCost.Split.choices]


def _money(value) -> str:
    return amount(value)


def _in_pot(cost, counted) -> dict:
    """What a cost in another currency comes to in the pot's own, for its row."""
    if counted is None or cost.currency == counted.currency:
        return {}
    value = counted.of(cost, cost.amount)
    if value is None:
        return {"no_rate": True}
    return {
        "in_pot": f"{amount(value)} {counted.currency}",
        "rough": cost.pk in counted.rough,
    }


def _cost_row(cost, known, user) -> dict:
    return {
        "id": cost.pk,
        "payment": cost.is_payment,
        "description": cost.description,
        "amount": _money(cost.amount),
        "currency": cost.currency,
        "date": pagedata.day(cost.date),
        "category": "" if cost.is_payment else cost.own_category or cost.get_category_display(),
        "paid_by": costs.name(known[cost.paid_by_id]),
        "paid_by_you": known[cost.paid_by_id].user_id == user.pk,
        "split": "" if cost.is_payment else cost.get_split_display(),
        "parts": [
            {
                "name": costs.name(known[s.member_id]),
                "you": known[s.member_id].user_id == user.pk,
                "amount": _money(s.amount),
            }
            for s in cost.shares.all()
        ],
        "notes": cost.notes,
        "receipts": [
            {"id": r.pk, **costs.receipt_shown(r, url("group_receipt", cost.trip.code, r.pk))}
            for r in cost.receipts.all()
        ],
        "label": cost.label.name if cost.label_id else "",
        "can_change": costs.can_change(user, cost),
        "mine": bool(
            cost.trip.pot and not cost.is_payment and known[cost.paid_by_id].user_id == user.pk
        ),
        "edit_url": (
            url("group_cost_edit", cost.trip.code, cost.pk) if not cost.is_payment else None
        ),
        "url": url("group_cost", cost.trip.code, cost.pk),
    }


def _form(trip, user, cost=None, posted=None) -> dict:
    """What the cost form starts with: a new cost, one being changed, or what
    was just posted and didn't pass."""
    people = {m.pk: m for m in costs.people(trip)}
    if cost is not None:
        known = costs.everyone(trip)
        for pk in [cost.paid_by_id, *(s.member_id for s in cost.shares.all())]:
            people.setdefault(pk, known[pk])
    me = next((m.pk for m in people.values() if m.user_id == user.pk), None)
    if posted is not None:
        values = posted
    elif cost is not None:
        values = {
            "description": cost.description,
            "amount": str(cost.amount),
            "currency": cost.currency,
            "date": cost.date.isoformat(),
            "category": cost.category,
            "own_category": cost.own_category,
            "paid_by": cost.paid_by_id,
            "split": cost.split,
            "parts": {
                s.member_id: "" if s.weight is None else f"{s.weight.normalize():f}"
                for s in cost.shares.all()
            },
            "notes": cost.notes,
            "label": cost.label_id or "",
        }
    else:
        # What this person last paid in here, else the pot's or their own currency:
        # never what someone else happened to use last.
        last = costs.costs(trip).filter(is_payment=False, created_by=user).first()
        today = timezone.localdate()
        values = {
            "description": "",
            "amount": "",
            "currency": last.currency
            if last
            else (pots.currency(trip) if trip.pot else "")
            or getattr(user.profile, "home_currency", "")
            or "EUR",
            "date": today.isoformat(),
            "category": Expense.Kind.OTHER,
            "own_category": "",
            "paid_by": me,
            "split": TripCost.Split.EQUAL,
            "parts": {pk: "" for pk in people},
            "notes": "",
            "label": getattr(pots.label_for(trip, today), "pk", "") if trip.pot else "",
        }
    return {
        "values": {**values, "parts": {str(k): v for k, v in values["parts"].items()}},
        "people": [
            {"id": m.pk, "name": costs.name(m), "you": m.user_id == user.pk}
            for m in people.values()
        ],
        "splits": SPLITS,
        "labels": [[label.pk, label.name] for label in pots.labels(trip)] if trip.pot else None,
        "categories": [[v, label] for v, label in Expense.Kind.choices],
        "own_categories": money.own_categories(user),
        "max_receipts": MAX_RECEIPTS,
    }


def _posted(request) -> dict:
    """The cost form as posted: parts are the ticked people (in_<id>) with
    their value (part_<id>)."""
    post = request.POST
    parts = {}
    for key in post:
        if key.startswith("in_") and key[3:].isdigit():
            parts[int(key[3:])] = post.get(f"part_{key[3:]}", "").strip()
    paid_by = post.get("paid_by", "")
    return {
        "description": post.get("description", ""),
        "amount": post.get("amount", ""),
        "currency": post.get("currency", ""),
        "date": post.get("date", ""),
        "category": post.get("category", ""),
        "own_category": post.get("own_category", ""),
        "paid_by": int(paid_by) if paid_by.isdigit() else None,
        "split": post.get("split", ""),
        "parts": parts,
        "notes": post.get("notes", ""),
        **({"label": post.get("label", "")} if "label" in post else {}),
    }


def _money_by(by: dict) -> list:
    return [{"amount": _money(v), "currency": c} for c, v in by.items()]


def _pot_props(request, trip, rows, counted) -> dict:
    """What a pot's page adds: spending this month, this year and by trip
    label, the labels, and the group trips whose costs could be moved in."""
    today = timezone.localdate()
    totals = pots.totals(rows, counted)
    counts: dict = {}
    for c in rows:
        if not c.is_payment:
            counts[c.label_id] = counts.get(c.label_id, 0) + 1
    names = {label.name: label for label in pots.labels(trip)}
    by_label = [
        {
            "name": name or _("No trip"),
            "dates": (
                format_dates(names[name].start_date, names[name].end_date)
                if name and names[name].start_date and names[name].end_date
                else ""
            ),
            "spent": _money_by(by),
        }
        for name, by in sorted(totals["by_label"].items(), key=lambda x: (x[0] == "", x[0]))
    ]
    can_post = group.can_post(request.user, trip)
    return {
        "month": _money_by(totals["by_month"].get(today.strftime("%Y-%m"), {})),
        "year": _money_by(totals["by_year"].get(str(today.year), {})),
        "year_name": today.year,
        "currency": counted.currency,
        "currencies": sorted(CURRENCIES),
        "rough": bool(counted.rough),
        "left_out": [
            {
                "id": c["id"],
                "description": c["description"],
                "amount": f"{_money(Decimal(c['amount']))} {c['currency']}",
            }
            for c in pots.left_out(counted)
        ],
        "by_label": by_label,
        "labels": [
            {
                "id": label.pk,
                "name": label.name,
                "start": label.start_date.isoformat() if label.start_date else "",
                "end": label.end_date.isoformat() if label.end_date else "",
            }
            for label in names.values()
        ],
        "can_label": can_post,
        "people": [costs.name(m) for m in costs.people(trip)],
        "waiting": group.pending(trip).count(),
        "move_from": (
            [
                {"code": t.code, "title": t.title}
                for t in group.my_trips(request.user)
                if group.can_manage(request.user, t) and t.costs.exists()
            ]
            if costs.can_add(request.user, trip)
            else []
        ),
        "bookings": (
            [
                {
                    "id": b.pk,
                    "label": b.label,
                    "price": f"{_money(b.cost)} {b.currency}",
                    "date": pagedata.day(b.local_start.date(), "j M Y"),
                }
                for b in costs.bookings_to_add(request.user)
            ]
            if costs.can_add(request.user, trip)
            else []
        ),
        "removed": (
            [
                {
                    "id": c.pk,
                    "description": c.description,
                    "amount": _money(c.amount),
                    "currency": c.currency,
                    "by": costs.notify.display_name(c.deleted_by) if c.deleted_by_id else "",
                }
                for c in costs.removed(trip, 5)
            ]
            if costs.can_add(request.user, trip)
            else []
        ),
        "changes": [
            {"who": c["who"], "what": c["what"], "when": pagedata.day(c["when"].date(), "j M")}
            for c in costs.changes(trip, 12)
        ],
        "urls": {"people": url("group_people", trip.code), "money": url("money")},
    }


def _receipts(request, cost) -> list:
    """Keep the uploaded receipts; returns what couldn't be kept and why."""
    problems = []
    for upload in request.FILES.getlist("receipts"):
        try:
            costs.add_receipt(request.user, cost, upload)
        except group.GroupError as exc:
            problems.append(f"{upload.name}: {exc}")
    return problems


def _page_props(request, trip, form=None, errors=()) -> dict:
    user = request.user
    rows = list(costs.costs(trip))
    known = costs.everyone(trip)
    net = costs.balances(trip, rows)
    spent = costs.totals(trip, rows)
    counted = None
    if trip.pot:
        # One balance and one total, in the pot's currency.
        counted = pots.count(trip, rows)
        net = pots.balances(trip, rows, counted)
        spent = pots.totals(rows, counted)["spent"]
    can_add = costs.can_add(user, trip)
    here = url("group_costs", trip.code)
    # Balances and totals above come from every cost; the list shows a page.
    shown, pager = paging.cut(request, rows, anchor="all-costs")
    return {
        "trip": {"code": trip.code, "title": trip.title},
        # The viewer's own budget for this trip: theirs alone, organiser or not.
        "budget": None
        if trip.pot or not group.membership(user, trip)
        else budgets.card(user, trip),
        "pot": _pot_props(request, trip, rows, counted) if trip.pot else None,
        "can_add": can_add,
        "locked": not costs.enabled(trip),
        "can_post": group.can_post(user, trip),
        "spent": [{"amount": _money(v), "currency": c} for c, v in spent.items()],
        "balances": [
            {
                "currency": currency,
                "people": [
                    {
                        "name": costs.name(known[m]),
                        "you": known[m].user_id == user.pk,
                        "amount": _money(abs(v)),
                        "owed": v > 0,
                    }
                    for m, v in sorted(by.items(), key=lambda x: -x[1])
                ],
                "settle": [
                    {
                        "from": costs.name(known[a]),
                        "from_id": a,
                        "to": costs.name(known[b]),
                        "to_id": b,
                        "amount": _money(v),
                        "value": _money(v),  # read back as amounts are typed
                        "mine": user.pk in (known[a].user_id, known[b].user_id),
                        "can_record": can_add
                        and (
                            user.pk in (known[a].user_id, known[b].user_id)
                            or group.can_manage(user, trip)
                        ),
                    }
                    for a, b, v in costs.settle(by)
                ],
            }
            for currency, by in net.items()
        ],
        "costs": [{**_cost_row(c, known, user), **_in_pot(c, counted)} for c in shown],
        "costs_total": len(rows),
        "pager": pager,
        "form": (form or _form(trip, user)) if can_add else None,
        "errors": list(errors),
        "urls": {
            "self": here,
            "trip": url("group_trip", trip.code),
            "csv": url("group_costs_export", trip.code, "csv"),
            "xlsx": url("group_costs_export", trip.code, "xlsx"),
            "pricing": url("pricing"),
        },
    }


def _cost(trip, pk) -> TripCost:
    try:
        return costs.costs(trip).get(pk=int(pk))
    except (TripCost.DoesNotExist, TypeError, ValueError) as exc:
        raise Http404 from exc


@login_required
@require_http_methods(["GET", "POST"])
def group_costs(request, code):
    trip = _trip(request, code)
    here = url("group_costs", trip.code)
    if request.method == "GET":
        return render_page(
            request,
            "group/Costs",
            _page_props(request, trip),
            title=_("Costs · %(trip)s") % {"trip": trip.title},
        )
    do = request.POST.get("do", "")
    try:
        if do == "add":
            posted = _posted(request)
            if posted["category"] in ("", Expense.Kind.OTHER):
                # Left on "Other": file it by its words, as a quick entry is.
                posted["category"] = pots.guess_category(posted["description"]) or "other"
            same = (
                []
                if request.POST.get("confirm_duplicate")
                else lookalike.lines(
                    request.user, posted["amount"], posted["currency"], posted["date"], trip
                )
            )
            try:
                if same:
                    raise costs.CostError("")  # ask first: nothing is saved
                cost = costs.save_cost(request.user, trip, posted)
            except costs.CostError as exc:
                props = _page_props(
                    request,
                    trip,
                    _form(trip, request.user, posted=posted),
                    [str(exc)] if str(exc) else [],
                )
                props["duplicate"] = same
                return render_page(
                    request,
                    "group/Costs",
                    props,
                    title=_("Costs · %(trip)s") % {"trip": trip.title},
                    status=422,
                )
            for problem in _receipts(request, cost):
                messages.error(request, problem)
            messages.success(
                request, pgettext("a cost", "Added “%(title)s”.") % {"title": cost.description}
            )
        elif do == "delete":
            cost = _cost(trip, request.POST.get("id"))
            costs.delete_cost(request.user, cost)
            messages.success(
                request,
                (
                    _("Removed “%(title)s”. You can put it back below.")
                    if trip.pot
                    else _("Deleted “%(title)s”.")
                )
                % {"title": cost.description},
            )
        elif do == "payment":
            post = request.POST
            costs.record_payment(
                request.user,
                trip,
                post.get("from"),
                post.get("to"),
                post.get("amount"),
                post.get("currency"),
            )
            messages.success(request, _("Payment recorded."))
        elif do == "currency" and trip.pot:
            code = pots.set_currency(request.user, trip, request.POST.get("currency"))
            messages.success(
                request, _("The balance and totals are now in %(code)s.") % {"code": code}
            )
        elif do == "mine" and trip.pot:
            # Not a shared cost after all: whoever paid keeps it as their own.
            from . import money, services, work

            kind = money.WORK if request.POST.get("kind") == money.WORK else money.PERSONAL
            cost = costs.costs(trip).filter(pk=request.POST.get("id") or 0).first()
            try:
                work.from_pot(request.user, trip, cost, kind, channel="web")
            except services.ServiceError as exc:
                messages.error(request, str(exc))
            else:
                messages.success(
                    request,
                    _(
                        "“%(title)s” is out of the pot and in your own money as a work "
                        "expense. The others no longer see it."
                    )
                    % {"title": cost.description}
                    if kind == money.WORK
                    else _(
                        "“%(title)s” is out of the pot and in your own money. The others "
                        "no longer see it."
                    )
                    % {"title": cost.description},
                )
        elif do == "restore" and trip.pot:
            cost = costs.restore_cost(request.user, trip, request.POST.get("id"))
            messages.success(request, _("Put “%(title)s” back.") % {"title": cost.description})
        elif do == "label" and trip.pot:
            post = request.POST
            label = pots.save_label(
                request.user, trip, post.get("name"), post.get("start"), post.get("end")
            )
            messages.success(request, _("Added the label “%(name)s”.") % {"name": label.name})
        elif do == "booking" and trip.pot:
            booking = costs.own_booking(request.user, trip, request.POST.get("id"))
            cost = costs.save_cost(
                request.user,
                trip,
                {
                    **costs.booking_fields(booking),
                    "booking": booking,
                    "label": pots.label_for(trip, booking.local_start.date()),
                    "paid_by": group.membership(request.user, trip).pk,
                    "split": "equal",
                    "parts": {m.pk: None for m in costs.people(trip)},
                },
            )
            messages.success(
                request,
                _("Added “%(title)s”, split equally. Your own budget now counts your share.")
                % {"title": cost.description},
            )
        elif do == "move" and trip.pot:
            source = _trip(request, request.POST.get("from", ""))
            moved = pots.move_costs(request.user, source, trip)
            messages.success(
                request,
                _("Moved %(n)s costs here, under “%(label)s”.")
                % {"n": moved["costs"], "label": moved["label"]},
            )
        else:
            raise Http404
    except group.Denied as exc:
        raise PermissionDenied(str(exc)) from exc
    except group.GroupError as exc:
        messages.error(request, str(exc))
    return redirect(here)


@login_required
@require_http_methods(["GET", "POST"])
def group_cost_edit(request, code, pk):
    trip = _trip(request, code)
    cost = _cost(trip, pk)
    user = request.user
    back = url("group_cost", trip.code, cost.pk)
    if cost.is_payment or not costs.can_change(user, cost):
        if request.method == "POST":
            raise PermissionDenied
        messages.info(
            request,
            _("A payment can't be changed.")
            if cost.is_payment
            else _("Only whoever added it, or an organiser, can change this."),
        )
        return redirect(back)
    here = url("group_cost_edit", trip.code, cost.pk)
    form, errors, status = None, [], 200
    if request.method == "POST":
        try:
            if request.POST.get("do") == "receipt_delete":
                receipt = TripReceipt.objects.filter(
                    cost=cost, pk=request.POST.get("id") or 0
                ).first()
                if receipt is None:
                    raise Http404
                costs.delete_receipt(user, receipt)
                return redirect(here)
            posted = _posted(request)
            try:
                costs.save_cost(user, trip, posted, cost)
            except costs.CostError as exc:
                form, errors, status = _form(trip, user, cost, posted), [str(exc)], 422
            else:
                problems = _receipts(request, cost)
                for problem in problems:
                    messages.error(request, problem)
                messages.success(request, _("Saved “%(title)s”.") % {"title": cost.description})
                return redirect(here if problems else back)
        except group.Denied as exc:
            raise PermissionDenied(str(exc)) from exc
    known = costs.everyone(trip)
    return render_page(
        request,
        "group/CostEdit",
        {
            "trip": {"code": trip.code, "title": trip.title},
            "cost": _cost_row(costs.costs(trip).get(pk=cost.pk), known, user),
            "form": form or _form(trip, user, cost),
            "errors": errors,
            "urls": {"self": here, "back": back},
        },
        title=f"{cost.description} · {trip.title}",
        status=status,
    )


@login_required
@require_GET
def group_receipt(request, code, pk):
    """A receipt's picture, for the trip's members only."""
    trip = _trip(request, code)
    receipt = TripReceipt.objects.filter(cost__trip=trip, pk=pk).first()
    if receipt is None or not receipt.image:
        raise Http404
    try:
        response = FileResponse(receipt.image.open("rb"), content_type="image/jpeg")
    except FileNotFoundError as exc:
        raise Http404 from exc
    response["Cache-Control"] = "private, max-age=3600"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = f'inline; filename="receipt-{receipt.pk}.jpg"'
    return response


@login_required
@require_GET
def group_costs_export(request, code, kind):
    trip = _trip(request, code)
    name = f"{slugify(trip.title) or 'trip'}-costs"
    if kind == "csv":
        response = HttpResponse(
            costs.as_csv(request.user, trip), content_type="text/csv; charset=utf-8"
        )
    elif kind == "xlsx":
        response = HttpResponse(
            costs.as_xlsx(request.user, trip),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    else:
        raise Http404
    response["Content-Disposition"] = f'attachment; filename="{name}.{kind}"'
    return response


@login_required
@require_http_methods(["POST"])
def pot_new(request):
    """Start a shared pot, then go and invite the others."""
    try:
        pot = pots.create(request.user, request.POST.get("name", ""))
    except group.Denied as exc:
        raise PermissionDenied(str(exc)) from exc
    except group.GroupError as exc:
        messages.error(request, str(exc))
        return redirect(url("money"))
    messages.success(
        request, _("Started “%(name)s”. Invite who you share it with.") % {"name": pot}
    )
    return redirect(url("group_people", pot.code))


def open_debts(trip) -> list[str]:
    """Who still owes whom in a pot, in words: named before a pot is ended,
    since ending it takes the balance off everyone's page."""
    rows = list(costs.costs(trip))
    known = costs.everyone(trip)
    net = pots.balances(trip, rows, pots.count(trip, rows))
    return [
        _("%(from)s owes %(to)s %(amount)s %(currency)s")
        % {
            "from": costs.name(known[a]),
            "to": costs.name(known[b]),
            "amount": _money(v),
            "currency": currency,
        }
        for currency, by in net.items()
        for a, b, v in costs.settle(by)
    ]


def ended_debts(user) -> list[dict]:
    """What this person still owes or is owed in pots that have ended. Ending
    a pot takes its page away from everyone, so without this the balance was
    nowhere. Only their own lines: nobody sees what two others owe each other."""
    from .models import Trip

    ended = Trip.objects.filter(
        pot=True, shared=False, members__user=user, members__status=pots.Status.JOINED
    ).distinct()
    out = []
    for trip in ended:
        rows = list(costs.costs(trip))
        if not rows:
            continue
        known = costs.everyone(trip)
        me = next((pk for pk, m in known.items() if m.user_id == user.pk), None)
        net = pots.balances(trip, rows, pots.count(trip, rows))
        lines = []
        for currency, by in net.items():
            for a, b, v in costs.settle(by):
                money_ = {"amount": _money(v), "currency": currency}
                if a == me:
                    lines.append(
                        _("You owe %(to)s %(amount)s %(currency)s")
                        % {"to": costs.name(known[b]), **money_}
                    )
                elif b == me:
                    lines.append(
                        _("%(from)s owes you %(amount)s %(currency)s")
                        % {"from": costs.name(known[a]), **money_}
                    )
        if lines:
            out.append({"title": trip.title, "lines": lines})
    return out
