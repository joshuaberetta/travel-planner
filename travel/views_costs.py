"""Shared costs on a group trip: the page, the form, receipts and exports.
Who may do what is decided in travel/costs.py."""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods

from . import costs, group, pagedata
from .language import amount
from .models import Expense
from .models_costs import MAX_RECEIPTS, TripCost, TripReceipt
from .pages import render_page, url
from .views_group import _trip

SPLITS = [[value, label] for value, label in TripCost.Split.choices]


def _money(value) -> str:
    return amount(value)


def _cost_row(cost, known, user) -> dict:
    return {
        "id": cost.pk,
        "payment": cost.is_payment,
        "description": cost.description,
        "amount": _money(cost.amount),
        "currency": cost.currency,
        "date": pagedata.day(cost.date),
        "category": "" if cost.is_payment else cost.get_category_display(),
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
            {"id": r.pk, "url": url("group_receipt", cost.trip.code, r.pk)}
            for r in cost.receipts.all()
        ],
        "can_change": costs.can_change(user, cost),
        "edit_url": (
            url("group_cost_edit", cost.trip.code, cost.pk) if not cost.is_payment else None
        ),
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
            "paid_by": cost.paid_by_id,
            "split": cost.split,
            "parts": {
                s.member_id: "" if s.weight is None else f"{s.weight.normalize():f}"
                for s in cost.shares.all()
            },
            "notes": cost.notes,
        }
    else:
        last = TripCost.objects.filter(trip=trip, is_payment=False).first()
        values = {
            "description": "",
            "amount": "",
            "currency": last.currency
            if last
            else getattr(user.profile, "home_currency", "") or "EUR",
            "date": date.today().isoformat(),
            "category": Expense.Kind.OTHER,
            "paid_by": me,
            "split": TripCost.Split.EQUAL,
            "parts": {pk: "" for pk in people},
            "notes": "",
        }
    return {
        "values": {**values, "parts": {str(k): v for k, v in values["parts"].items()}},
        "people": [
            {"id": m.pk, "name": costs.name(m), "you": m.user_id == user.pk}
            for m in people.values()
        ],
        "splits": SPLITS,
        "categories": [[v, label] for v, label in Expense.Kind.choices],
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
        "paid_by": int(paid_by) if paid_by.isdigit() else None,
        "split": post.get("split", ""),
        "parts": parts,
        "notes": post.get("notes", ""),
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
    can_add = costs.can_add(user, trip)
    here = url("group_costs", trip.code)
    return {
        "trip": {"code": trip.code, "title": trip.title},
        "can_add": can_add,
        "locked": not costs.enabled(trip),
        "can_post": group.can_post(user, trip),
        "spent": [
            {"amount": _money(v), "currency": c} for c, v in costs.totals(trip, rows).items()
        ],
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
                        "value": str(v),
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
        "costs": [_cost_row(c, known, user) for c in rows],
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
            try:
                cost = costs.save_cost(request.user, trip, posted)
            except costs.CostError as exc:
                props = _page_props(
                    request, trip, _form(trip, request.user, posted=posted), [str(exc)]
                )
                return render_page(
                    request,
                    "group/Costs",
                    props,
                    title=_("Costs · %(trip)s") % {"trip": trip.title},
                    status=422,
                )
            for problem in _receipts(request, cost):
                messages.error(request, problem)
            messages.success(request, _("Added “%(title)s”.") % {"title": cost.description})
        elif do == "delete":
            cost = _cost(trip, request.POST.get("id"))
            costs.delete_cost(request.user, cost)
            messages.success(request, _("Deleted “%(title)s”.") % {"title": cost.description})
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
    if cost.is_payment or not costs.can_change(user, cost):
        raise PermissionDenied(_("Only the person who added it, or an organiser, can change it."))
    back = url("group_costs", trip.code)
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
