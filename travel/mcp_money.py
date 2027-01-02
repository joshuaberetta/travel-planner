"""Connector tools for trips, bookings and money (D5).

Trips use the `read` and `write` scopes like stays. Bookings and money need
the `budget` scope, which the user grants separately on the consent page,
so a connector can plan trips without seeing what anything cost.
"""

from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from . import (
    booking_types,
    budgets,
    flex,
    handovers,
    journeys,
    money,
    notify,
    partners,
    services,
    spending,
    stayprefs,
    trips,
    wallet,
)
from .forms import TripForm
from .mcp import (
    DATE,
    DRY_RUN,
    INVALID_PARAMS,
    RpcError,
    Tool,
    _booking_people,
    _form_data,
    _int,
    _run_write,
    _schema,
    _text,
    _window,
)
from .models import Booking, Expense, Stay
from .models_budget import Bucket
from .pages import url

BUDGET = "budget"


# --- Plain dicts -----------------------------------------------------------------


def booking_dict(b: Booking) -> dict:
    end, cancel = b.local_end, b.local_cancel_by
    documents = [{"id": f.pk, "name": f.name} for f in b.files.all()] if b.pk else []
    return {
        "id": b.pk,
        "kind": b.kind,
        "label": b.label,
        "title": b.title,
        "provider": b.provider,
        "reference": b.reference,
        "origin": b.origin,
        "destination": b.destination,
        "starts_at": b.local_start.isoformat(),
        "start_tz": b.start_tz,
        "ends_at": end.isoformat() if end else None,
        "end_tz": b.end_tz or (b.start_tz if end else ""),
        "seat": b.seat,
        "party_size": b.party_size,
        **(flex.values(b) if b.kind == Booking.Kind.LODGING else {}),
        **(
            {"stay_checks": stayprefs.report(b.owner, b)}
            if b.kind == Booking.Kind.LODGING and b.owner_id
            else {}
        ),
        "phone": b.phone,
        "where": b.where,
        "cost": str(b.cost) if b.cost is not None else None,
        "currency": b.currency,
        "link": b.link,
        "source": b.source,
        "trip_id": b.trip_id,
        "stay_id": b.stay_id,
        "notes": b.notes,
        "route": b.route,
        "travellers": [{"id": p.pk, "name": p.name} for p in b.people.all()] if b.pk else [],
        "legs": b.legs,
        "cancel_by": cancel.isoformat() if cancel else None,
        "refund": str(b.refund) if b.refund is not None else None,
        "has_ticket": bool(documents),
        # Tickets and confirmations on it; read one with get_booking_document.
        "documents": documents,
        "url": reverse("travel:booking_detail", args=[b.code]) if b.pk else None,
        **(wallet.for_connector("booking", b.code) if b.pk else {}),
    }


def _split(e) -> dict:
    """How a split cost is divided, in its currency: nothing when it is the
    user's alone."""
    others = list(e.split_with.all())
    s = money.split_of(e, others)
    if s is None or not e.actual:
        return {}
    cents = Decimal("0.01")
    lost = {p.pk for p in e.lost_with.all()}
    settled = {p.pk for p in e.settled_with.all()}
    out = {
        "mode": e.split_mode,
        "your_part": str(s.mine.quantize(cents)),
        "others": [
            {
                "id": p.pk,
                "name": p.name,
                "part": str(s.each[p.pk].quantize(cents)),
                "state": "not paying back"
                if p.pk in lost
                else "settled"
                if p.pk in settled
                else "open",
            }
            for p in others
        ],
    }
    if s.n_unnamed:
        out["not_named"] = {
            "people": s.n_unnamed,
            "part_each": str(s.unnamed.quantize(cents)),
            "paid_back": e.split_unnamed_back,
            "not_paying_back": e.split_unnamed_lost,
        }
    return {"split": out, "not_paying_back_ids": sorted(lost)}


def _given(e: Expense) -> dict:
    """What of it was for others, when said."""
    from . import given

    if not e.given:
        return {}
    return {
        "for_others": e.given,
        "for_others_amount": str(given.amount_of(e).quantize(given.CENT)),
    }


def expense_dict(e: Expense) -> dict:
    return {
        "id": e.pk,
        "description": e.description,
        "category": e.category,
        "own_category": e.own_category,
        "date": e.date.isoformat(),
        "planned": str(e.planned) if e.planned is not None else None,
        "actual": str(e.actual) if e.actual is not None else None,
        "currency": e.currency,
        "is_work": e.is_work,
        "claim": e.claim,
        **_back(e),
        "paid_by_id": e.paid_by_id,
        "split_with_ids": sorted(p.pk for p in e.split_with.all()),
        **_split(e),
        "trip_id": e.trip_id,
        "stay_id": e.stay_id,
        "booking_id": e.booking_id,
        "settled_with_ids": sorted(p.pk for p in e.settled_with.all()),
        "notes": e.notes,
        # The budget it is kept under: the personal one, or one of the user's own.
        "budget": e.bucket.name if e.bucket_id else "personal",
        **_given(e),
        "expense_kind": money.WORK if e.is_work else money.PERSONAL,
        "url": url("expense_detail", e.code) if e.pk else None,
        **work_details(e),
    }


def work_details(e: Expense) -> dict:
    """What a claim asks for, and the receipts: only what is filled in, plus
    a plain word when a work expense has no receipt."""
    out = {
        "work_for": e.work_for,
        "work_part": f"{e.work_part:.2f} {e.currency}" if e.is_work and e.work_part else "",
        "covers_from": e.covers_from.isoformat() if e.covers_from else "",
        "covers_to": e.covers_to.isoformat() if e.covers_to else "",
        "purpose": e.purpose,
        "work_event": e.work_event,
        "attendees": e.attendees,
        "charged": f"{Decimal(str(e.charged)):.2f} {e.charged_currency}" if e.charged else "",
        "rate": f"{Decimal(str(e.rate)).normalize():f}" if e.rate else "",
    }
    out = {k: v for k, v in out.items() if v}
    receipts = (
        [
            {"id": r.pk, "name": r.name, "size": r.size, "url": url("expense_receipt", r.pk)}
            for r in e.receipts.all()
        ]
        if e.pk
        else []
    )
    if receipts:
        out["receipts"] = receipts
    elif e.is_work:
        out["receipt"] = "none attached"
    return out


def _money(value):
    return str(value.quantize(Decimal("0.01"))) if value is not None else None


def _back(e) -> dict:
    """Where a cost that is paid back stands: only for one that is."""
    if not e.claim:
        return {}
    expected, got, owed, short = money.back_of(e)
    from . import work

    return {
        "comes_back": {
            "from": work.payer(e),
            "expected": f"{expected:.2f}",
            "paid_back_so_far": f"{got:.2f}",
            "still_owed": f"{owed:.2f}",
            # Expected and it did not come: the user's own spending after all.
            **({"not_coming": f"{short:.2f}"} if short else {}),
            **({"paid_back_on": e.back_date.isoformat()} if e.back_date else {}),
            "currency": e.currency,
        }
    }


def totals_dict(t: money.Totals) -> dict:
    return {
        "currency": t.currency,
        # Planned amounts on single expenses, added up: not a budget someone
        # set (get_budget has that).
        "planned": _money(t.planned),
        "spent": _money(t.actual),
        # Part of "spent": booked or paid for dates still to come.
        "spent_upcoming": _money(t.upcoming),
        "planned_left": _money(t.remaining),
        "over_planned": t.over_budget,
        # "spent" is these three: only yours, your share in shared pots, and
        # work costs that stay yours. Money that comes back is in none of them.
        "personal": _money(t.personal),
        "shared": _money(t.shared),
        "work": _money(t.work),
        # Costs someone pays back (an employer, an insurer, anyone): owed until
        # paid back. Not spending, and not income when it comes.
        "owed_back": _money(t.owed),
        "paid_back": _money(t.paid_back),
        "not_converted": t.not_converted,
        # Fixed categories by their key; ones the user made up by their name.
        "by_category": {
            k: {"budget": _money(v[0]), "spent": _money(v[1])} for k, v in t.by_category.items()
        },
    }


def trip_dict(user, summary: trips.Summary, scopes=(), detail=False) -> dict:
    data = {
        "id": summary.trip.pk,
        "title": summary.trip.title,
        "start": summary.start,
        "end": summary.end,
        "nights": summary.nights,
        "nights_approximate": summary.approximate,
        "places": summary.places,
        "countries": summary.countries,
        "stay_ids": [leg.stay.pk for leg in summary.legs],
        "event_ids": [e.pk for e in summary.loose_events],
    }
    if detail:
        data["notes"] = summary.trip.notes
        data["stays"] = [
            {
                "id": leg.stay.pk,
                "label": leg.stay.label,
                "start": leg.stay.start_date,
                "end": leg.stay.end_date,
                "free_days_before": leg.gap_before,
                "overlaps_previous": leg.overlap_before,
                "events": [{"id": e.pk, "title": e.title} for e in leg.events],
            }
            for leg in summary.legs
        ]
        if BUDGET in scopes:
            trip = summary.trip
            booked = list(trips.bookings(user, trip))
            data["bookings"] = [booking_dict(b) for b in booked]
            # The transport read as journeys: legs in order, waits, and what clashes.
            data["travel_days"] = journeys.travel_days(booked)
            rows = money.rows_for(user, trip=trip)
            data["budget"] = totals_dict(money.total(rows, user.profile.home_currency))
    return data


# --- Trips (read / write) ---------------------------------------------------------


def _list_trips(user, arguments: dict, channel="mcp") -> dict:
    upcoming, past = trips.list_trips(user)
    return {
        "upcoming": [trip_dict(user, s) for s in upcoming],
        "past": [
            trip_dict(user, s)
            for s in past[
                : 10 if _int(arguments, "past_limit") is None else _int(arguments, "past_limit")
            ]
        ],
        "stays_without_trip": [
            {
                "id": s.pk,
                "label": s.label,
                "start": s.start_date.isoformat(),
                "end": s.end_date.isoformat(),
            }
            for s in trips.loose_stays(user)[:20]
        ],
    }


def _shared_trip(user, arguments: dict):
    """A trip of someone else's that the user edits with them."""
    try:
        return partners.trip_of(user, _int(arguments, "id", required=True))
    except services.NotFound:
        return None


def _noted(user, trip) -> dict:
    own, rows = partners.note(user, trip), partners.with_whom(user, trip)
    out = {"own_note": own} if own else {}
    if rows:
        out["edited_together_with"] = [notify.display_name(r.partnership.other(user)) for r in rows]
    return out


def _their_trip(user, trip) -> dict:
    """A partner's trip: its name, notes and the stays edited together."""
    own = partners.note(user, trip)
    return {
        "id": trip.pk,
        "title": trip.title,
        "notes": trip.notes,
        "edited_together_with": [notify.display_name(trip.owner)],
        "can_edit": True,
        "stays": [services.stay_detail(user, s.pk) for s in partners.trip_stays(user, trip)],
        "note": "Only the stays that are edited together are listed. There may be others.",
        "url": url("partner_trip", trip.code),
        **({"own_note": own} if own else {}),
    }


def _save_their_trip(user, arguments: dict, trip, channel: str) -> dict:
    """Its title and notes, and which of the stays edited together are in it."""
    data = {"title": trip.title, "notes": trip.notes}
    data |= _form_data(arguments, ("title", "notes"))
    wanted = arguments.get("stay_ids")
    if wanted is not None and not (
        isinstance(wanted, list) and all(type(i) is int for i in wanted)
    ):
        raise RpcError(INVALID_PARAMS, "stay_ids must be a list of stay ids")

    @transaction.atomic
    def run(dry):
        saved = partners.save(user, partners.trip_form(user, trip, data), channel)
        if wanted is not None:
            there = {s.pk for s in partners.trip_stays(user, saved)}
            unknown = sorted(set(wanted) - there - {s.pk for s in partners.trip_picks(user, saved)})
            if unknown:
                raise services.ServiceError(
                    "Some stays can't go in this trip.",
                    {"stay_ids": [f"Not edited together, or not free: {unknown}"]},
                )
            for pk in sorted(there ^ set(wanted)):
                partners.move(user, saved, pk, pk not in there, channel)
        return {"dry_run": dry, "action": "update", "trip": _their_trip(user, saved)}

    return _run_write(arguments, run)


def _get_trip(user, arguments: dict, channel="mcp", scopes=()) -> dict:
    try:
        trip = trips.get_trip(user, _int(arguments, "id", required=True))
    except services.NotFound:
        theirs = _shared_trip(user, arguments)
        if theirs is not None:
            return _their_trip(user, theirs)
        raise RpcError(INVALID_PARAMS, "No trip of yours with that id") from None
    return _noted(user, trip) | trip_dict(user, trips.trip_summary(user, trip), scopes, detail=True)


def _delete_trip(user, arguments: dict, channel="mcp") -> dict:
    try:
        trip = trips.get_trip(user, _int(arguments, "id", required=True))
    except services.NotFound:
        raise RpcError(INVALID_PARAMS, "No trip of yours with that id") from None
    if trip.shared:
        raise services.ServiceError(
            "That is a group trip.",
            {"id": ["End it for everyone first (leave_group_trip), or hand it over."]},
        )
    stays = Stay.objects.filter(trip=trip).count()
    if arguments.get("dry_run"):
        return {
            "dry_run": True,
            "would": f"Delete the trip “{trip.title}” and its notes. Its {stays} stay(s) "
            "stay on the plan, no longer grouped. This can't be undone.",
        }
    title = trips.delete_trip(user, trip)
    return {"action": "delete", "trip": title, "stays_kept": stays}


def _save_trip(user, arguments: dict, channel="mcp") -> dict:
    trip = None
    if _int(arguments, "id") is not None:
        try:
            trip = trips.get_trip(user, _int(arguments, "id"))
        except services.NotFound:
            theirs = _shared_trip(user, arguments)
            if theirs is not None:
                return _save_their_trip(user, arguments, theirs, channel)
            raise RpcError(INVALID_PARAMS, "No trip of yours with that id") from None
    data = {"title": trip.title if trip else "", "notes": trip.notes if trip else ""}
    data |= _form_data(arguments, ("title", "notes"))
    stay_ids = arguments.get("stay_ids")
    if stay_ids is not None and not (
        isinstance(stay_ids, list) and all(isinstance(i, int) for i in stay_ids)
    ):
        raise RpcError(INVALID_PARAMS, "stay_ids must be a list of stay ids")

    @transaction.atomic
    def run(dry):
        saved = trips.save_trip(user, TripForm(data, instance=trip))
        added = removed = 0
        if stay_ids is not None:
            pickable = {s.pk for s in trips.candidates(user, saved)}
            unknown = sorted(set(stay_ids) - pickable)
            if unknown:
                raise services.ServiceError(
                    "Some stays can't go in this trip.",
                    {"stay_ids": [f"Not yours, or already in another trip: {unknown}"]},
                )
            added, removed = trips.set_stays(user, saved, stay_ids, channel)
        result = trip_dict(user, trips.trip_summary(user, saved), detail=True)
        return {
            "dry_run": dry,
            "action": "update" if trip else "create",
            "stays_added": added,
            "stays_removed": removed,
            "trip": {**result, "id": None if dry and not trip else saved.pk},
        }

    return _run_write(arguments, run)


# --- Bookings and money (budget) ---------------------------------------------------

BOOKING_ARGS = (
    "kind",
    "title",
    "provider",
    "reference",
    "origin",
    "destination",
    "starts_at",
    "start_tz",
    "ends_at",
    "end_tz",
    "seat",
    "party_size",
    "phone",
    *flex.FIELDS,
    "cost",
    "currency",
    "link",
    "source",
    "trip_id",
    "stay_id",
    "notes",
    "legs",
    "cancel_by",
    "refund",
)
EXPENSE_ARGS = (
    "description",
    "category",
    "own_category",
    "date",
    "planned",
    "actual",
    "currency",
    "covers_from",
    "covers_to",
    "is_work",
    "work_part",
    "work_for",
    "claim",
    "paid_back_by",
    "comes_back_part",
    "paid_back_so_far",
    "paid_back_on",
    "for_others",
    "for_others_amount",
    "at_table",
    "treated",
    "paid_by_id",
    "split_with_ids",
    "trip_id",
    "stay_id",
    "booking_id",
    "settled_with_ids",
    "not_paying_back_ids",
    "split_between",
    "split_mode",
    "split_parts",
    "unnamed_paid_back",
    "unnamed_not_paying_back",
    "notes",
    "purpose",
    "work_event",
    "attendees",
    "charged",
    "charged_currency",
    "rate",
)


def _amounts(data: dict) -> dict:
    for key in (
        "cost",
        "planned",
        "actual",
        "refund",
        "charged",
        "rate",
        "work_part",
        "back_part",
        "back_got",
    ):
        if isinstance(data.get(key), int | float):
            data[key] = str(data[key])
    return data


def _owned(user, model, arguments):
    pk = _int(arguments, "id")
    if pk is None:
        return None
    try:
        return services.get_editable(user, model, pk)
    except services.NotFound:
        name = model._meta.verbose_name
        raise RpcError(INVALID_PARAMS, f"No {name} of yours with id {pk}") from None


def _saved(obj, dry: bool, matched: bool = False) -> dict:
    change = obj.change
    created = change is not None and change.action == "create"
    as_dict = booking_dict if isinstance(obj, Booking) else expense_dict
    out = {
        "dry_run": dry,
        "action": change.action if change else "unchanged",
        "matched_existing": matched,
        "kind": services.kind_of(obj),
        "id": None if dry and created else obj.pk,
        "item": as_dict(obj),
        "changes": services.diff(change.before, change.after) if change else {},
        "change_id": None if dry or change is None else change.pk,
    }
    if dry and created:
        out["item"]["url"] = None  # there is no such page until it is saved
        out["item"].pop("wallet_cards", None)
    if isinstance(obj, Booking):
        out["warnings"] = journeys.clashes(obj)
    return out


def _partner_booking(user, arguments: dict, stay, channel) -> dict:
    """A booking added to a stay edited together: it becomes its owner's."""
    data = _form_data(arguments, BOOKING_ARGS)
    if "starts_at" not in data or "start_tz" not in data:
        raise RpcError(INVALID_PARAMS, "starts_at and start_tz are required for a new booking")
    data.pop("stay", None)
    allowed = set(partners.booking_form(user, stay).fields)
    asked = set(arguments) - {"stay_id", "dry_run", "as_new", *allowed}
    if asked:
        raise RpcError(INVALID_PARAMS, f"Only its owner can set {', '.join(sorted(asked))}")
    data = {k: v for k, v in data.items() if k in allowed}

    def run(dry):
        booking = partners.save(user, partners.booking_form(user, stay, data), channel)
        return {
            "dry_run": dry,
            "action": "create",
            "booking": services.shared_booking_dict(booking),
            "note": f"It is {notify.display_name(booking.owner)}'s booking now, who can change it.",
        }

    return _run_write(arguments, run)


def _add_booking(user, arguments: dict, channel="mcp") -> dict:
    if _int(arguments, "id") is None and _int(arguments, "stay_id") is not None:
        try:
            stay = partners.get_shared(user, Stay, arguments["stay_id"])
        except services.NotFound:
            pass
        else:
            return _partner_booking(user, arguments, stay, channel)
    existing = _owned(user, Booking, arguments)
    data = _amounts(_form_data(arguments, BOOKING_ARGS))
    if existing is None:
        if "starts_at" not in data or "start_tz" not in data:
            raise RpcError(INVALID_PARAMS, "starts_at and start_tz are required for a new booking")
        found, _reason, unclear = services.match_booking(user, data)
        if found is not None and not arguments.get("as_new"):
            existing = found
        elif unclear and not arguments.get("as_new"):
            ids = ", ".join(str(b.pk) for b in unclear)
            raise services.ServiceError(
                "Which booking is this?",
                {
                    "reference": [
                        f"This reference is already on saved booking(s) with id {ids}, and the "
                        "route can't be told apart from here. Give id to change one of "
                        "them, or as_new: true to add another leg."
                    ]
                },
            )
    data = _booking_people(user, arguments, data)
    if existing is None:
        data.setdefault("source", channel.removeprefix("mcp:"))

    def run(dry):
        booking = services.save_booking(user, data, existing, channel)
        if arguments.get("checks") is not None:
            stayprefs.record(booking, arguments["checks"])
        return _saved(booking, dry, existing is not None)

    return _run_write(arguments, run)


def _list_bookings(user, arguments: dict, channel="mcp") -> dict:
    start, end = _window(arguments)
    bookings = Booking.objects.filter(owner=user)
    kinds = ()
    if arguments.get("type"):
        if arguments["type"] not in booking_types.TYPES:
            raise RpcError(INVALID_PARAMS, f"type is one of {', '.join(booking_types.TYPES)}")
        kinds = booking_types.kinds(arguments["type"])
        bookings = bookings.filter(kind__in=kinds)
    if start:
        bookings = bookings.filter(starts_at__date__gte=start)
    if end:
        bookings = bookings.filter(starts_at__date__lte=end)
    if start is None and end is None:
        # Not over yet, by the rule of the bookings page: a hire to return tonight
        # still counts, and so does a dinner with no end that began an hour ago.
        bookings = bookings.filter(booking_types.not_over(timezone.now()))
    out = {"bookings": [booking_dict(b) for b in handovers.sort_bookings(bookings[:100])]}
    today = timezone.localdate()
    asked = (start is None or start <= today + timedelta(days=1)) and (end is None or end >= today)
    # The app's own assistant took tonight's check-in for part of a question
    # about March.
    if asked or not channel.startswith("assistant"):
        out["handovers"] = handovers.plain(user, kinds=kinds)
    return out


def _add_expense(user, arguments: dict, channel="mcp") -> dict:
    existing = _owned(user, Expense, arguments)
    ref = str(arguments.get("external_ref") or "").strip()[:200]
    matched = False
    if existing is None and ref:
        # The same reference twice is the same expense: update it, don't add another.
        existing = Expense.objects.filter(owner=user, external_ref=ref).order_by("pk").first()
        matched = existing is not None
    if "charged_amount" in arguments:
        arguments = {**arguments, "charged": arguments["charged_amount"]}
    if arguments.get("expense_kind") in (money.WORK, money.PERSONAL):
        # One step between only yours and work; a pot is set_expense_kind's.
        arguments = {**arguments, "is_work": arguments["expense_kind"] == money.WORK}
    elif arguments.get("expense_kind"):
        raise RpcError(
            INVALID_PARAMS,
            "expense_kind is personal or work here. To share an expense in a pot use "
            "set_expense_kind.",
        )
    if arguments.get("work_for"):
        from . import work

        # The name as the user already writes it, so it isn't kept twice.
        arguments = {**arguments, "work_for": work.name_for(user, arguments["work_for"])}
        if "is_work" not in arguments and (existing is None or not existing.is_work):
            arguments["is_work"] = True  # saying who it is for says it is work
    data = _amounts(_form_data(arguments, EXPENSE_ARGS))
    if "budget" in arguments and arguments["budget"] is not None:
        said = str(arguments["budget"]).strip()
        try:
            data["bucket"] = (
                "" if said.casefold() in ("", "personal") else budgets.get_bucket(user, said).pk
            )
        except services.ServiceError as exc:
            raise RpcError(INVALID_PARAMS, str(exc)) from exc
    if data.get("is_work") is False and "claim" not in data and existing is not None:
        data["claim"] = ""  # no longer work: nothing to claim
    reimbursable = False
    in_budget = data["bucket"] if "bucket" in data else (existing.bucket_id if existing else None)
    kept = bool(in_budget) and not Bucket.objects.filter(pk=in_budget, counts_back=True).exists()
    if (
        data.get("is_work")
        and "claim" not in data
        and not kept
        and (existing is None or not existing.is_work)
    ):
        # A work expense is paid back unless said otherwise: not your own spending.
        # In a named budget that leaves paid-back costs out, it stays counted there.
        data["claim"] = Expense.Claim.REIMBURSABLE
        reimbursable = True
    filled = []  # what was not said and filled in, for the answer
    if existing is None:
        booking = Booking.objects.filter(owner=user, pk=data.get("booking")).first()
        if booking is not None:
            # An expense for a booking is about that booking: its day, kind, trip and stay.
            data.setdefault("date", booking.local_start.date().isoformat())
            data.setdefault(
                "category", money.BOOKING_CATEGORY.get(booking.kind, Expense.Kind.TRANSPORT)
            )
            data.setdefault("currency", booking.currency or user.profile.home_currency)
            if booking.trip_id:
                data.setdefault("trip", booking.trip_id)
            if booking.stay_id:
                data.setdefault("stay", booking.stay_id)
        from . import pots

        if "date" not in data:
            data["date"] = timezone.localdate().isoformat()
            filled.append("today's date")
        if not data.get("currency"):
            # Not said: what people pay in where the user is staying that day.
            day = _day_of(data["date"])
            currency, country = pots.currency_on(user, day) if day else ("", "")
            if currency:
                filled.append(f"{currency}, the currency where you are staying ({country})")
            else:
                currency = user.profile.home_currency
                filled.append(f"{currency}, your home currency")
            data["currency"] = currency
        if not data.get("category"):
            guess = pots.guess_category(data.get("description"))
            data["category"] = guess or Expense.Kind.OTHER
            label = dict(Expense.Kind.choices)[data["category"]]
            filled.append(
                f"the category {str(label).lower()}"
                + (", from the words" if guess else ", as nothing said which")
            )
        data.setdefault("paid_by", user.person.pk)
        if reimbursable:
            filled.append("reimbursable, as work expenses are paid back unless said otherwise")
        same = [] if arguments.get("confirm_duplicate") else _same_expense(user, data)
        if same:
            return {
                "saved": False,
                **({"dry_run": True} if arguments.get("dry_run") else {}),
                "possible_duplicate": same,
                "note": "Nothing was saved: the same amount and currency is already recorded "
                "within a day of this one. Ask the user. If it is the same expense, leave it "
                "(for a booking's price, link it with booking_id instead of a second entry); "
                "if it is another, send this again with confirm_duplicate true.",
            }

    def run(dry):
        saved = services.save_expense(user, data, existing, channel)
        if ref and saved.external_ref != ref:
            saved.external_ref = ref
            saved.save(update_fields=["external_ref"])
        left = budgets.touched(user, saved) if saved.actual is not None else []
        # A new expense with no receipt: for the assistant, never a warning to show.
        bare = existing is None and saved.actual is not None and not dry
        return {
            **_saved(saved, dry, matched),
            **({"filled_in": filled} if filled else {}),
            **({"budgets_left": left} if left else {}),
            **({"receipts": "0; attach one if the user shared a photo or PDF"} if bare else {}),
        }

    return _run_write(arguments, run)


def _day_of(value):
    try:
        return value if isinstance(value, date) else date.fromisoformat(str(value))
    except ValueError:
        return None


def _same_expense(user, data: dict) -> list:
    """What already looks like this new expense: the same amount and currency
    within a day, among the user's own expenses, the pot costs they paid and
    their bookings' prices. Wherever it was entered first."""
    from datetime import timedelta
    from decimal import Decimal, InvalidOperation

    from .models_costs import TripCost

    day = _day_of(data.get("date"))
    try:
        amount = Decimal(str(data.get("actual") if data.get("actual") is not None else ""))
    except InvalidOperation:
        return []
    if day is None:
        return []
    code = str(data.get("currency") or "").upper()
    near = (day - timedelta(days=1), day + timedelta(days=1))
    found = [
        {
            "where": "your own expenses",
            "expense_id": e.pk,
            "description": e.description,
            "date": e.date.isoformat(),
        }
        for e in Expense.objects.filter(owner=user, actual=amount, currency=code, date__range=near)
    ]
    found += [
        {
            "where": f"the pot “{c.trip.title}”",
            "cost_id": c.pk,
            "description": c.description,
            "date": c.date.isoformat(),
        }
        for c in TripCost.objects.filter(
            trip__pot=True,
            deleted_at__isnull=True,
            is_payment=False,
            paid_by__user=user,
            amount=amount,
            currency=code,
            date__range=near,
        ).select_related("trip")
    ]
    if not data.get("booking"):
        for b in Booking.objects.filter(owner=user, cost=amount, currency=code):
            if near[0] <= b.local_start.date() <= near[1]:
                found.append(
                    {
                        "where": "your bookings",
                        "booking_id": b.pk,
                        "description": b.title,
                        "date": b.local_start.date().isoformat(),
                    }
                )
    return found


def _get_budget(user, arguments: dict, channel="mcp") -> dict:
    trip_id = _int(arguments, "trip_id")
    if _text(arguments, "budget"):
        # One of the user's own budgets by name: only what is kept in it.
        try:
            bucket = budgets.get_bucket(user, _text(arguments, "budget"))
        except services.ServiceError as exc:
            raise RpcError(INVALID_PARAMS, str(exc)) from exc
        from .mcp_budget import bucket_dict

        what, scope = {"bucket": bucket}, {"budget": bucket_dict(user, bucket)}
        set_budget = None
    elif trip_id is not None:
        try:
            trip = trips.get_trip(user, trip_id)
        except services.NotFound:
            raise RpcError(INVALID_PARAMS, "No trip of yours with that id") from None
        what, scope = {"trip": trip}, {"trip_id": trip.pk, "title": trip.title}
        set_budget = budgets.status(user, trip=trip)
    else:
        start, end = _window(arguments)
        year = _int(arguments, "year") or timezone.localdate().year
        start, end = start or date(year, 1, 1), end or date(year, 12, 31)
        by_use = arguments.get("by") == "used"
        what = {"start": start, "end": end, "by_use": by_use}
        scope = {"start": start, "end": end, **({"by": "used"} if by_use else {})}
        # The monthly budget, when what is asked for is one calendar month.
        whole_month = start.day == 1 and end == budgets._month_end(start)
        set_budget = budgets.status(user, month=start) if whole_month else None
    kind = arguments.get("kind")
    if kind and kind not in money.KINDS:
        raise RpcError(INVALID_PARAMS, "kind is personal, shared or work")
    found = spending.overview(user, **what, kind=kind or "")
    return {
        **scope,
        **({"kind": kind} if kind else {}),
        "totals": totals_dict(found.totals),
        # A budget that is set: see list_budgets. It is the budget, in place of the
        # planned amounts on single items in totals.budget.
        **({"budget_set": mcp_budget_state(set_budget)} if set_budget and not kind else {}),
        # To use again as own_category, spelled the same.
        "own_categories": money.own_categories(user),
        "items": [
            {
                "date": r.date,
                "description": r.description,
                "category": r.category,
                "own_category": r.own,
                "budget": _money(r.planned),
                "spent": _money(r.actual),
                "currency": r.currency,
                "your_share_in_home_currency": _money(
                    r.actual_home if r.actual_home is not None else r.planned_home
                ),
                "expense_kind": r.kind,
                "is_work": r.is_work,
                **({"part_of_one_payment": r.part} if r.part else {}),
                **({"is_for": [r.period[0], r.period[1]]} if r.period else {}),
                **(
                    {"paid": r.paid, "slice": f"{r.slice[0] + 1} of {r.slice[1]}"}
                    if r.slice
                    else {}
                ),
                "claim": r.claim,
                **({"owed_back": True} if r.owed_back else {}),
                **({"work_for": r.expense.work_for} if r.expense and r.expense.work_for else {}),
                **(
                    {"receipt": "none attached"}
                    if r.expense and r.is_work and not r.expense.receipts.all()
                    else {}
                ),
                "expense_id": r.expense.pk if r.expense else None,
                "booking_id": r.booking.pk if r.booking else None,
                **(
                    {"shared_pot": {"title": r.pot[0], "code": r.pot[1], "cost_id": r.pot[2]}}
                    if r.pot
                    else {}
                ),
                "converted": r.converted,
            }
            for r in found.rows
        ],
        "settle_up": [
            {
                "person": {"id": b.person.pk if b.person else None, "name": b.name},
                "they_owe_you": _money(b.amount) if b.owes_you else None,
                "you_owe_them": None if b.owes_you else _money(b.size),
                "expense_ids": b.expense_ids,
            }
            for b in found.balances
        ],
        "note": "Booking costs count as spending unless an expense is linked to the booking. "
        "settle_up covers shared expenses not yet settled, all years.",
    }


# --- Tool definitions ----------------------------------------------------------------

AMOUNT = {"type": ["number", "string"], "description": "Decimal amount, e.g. 189.50"}
TIME = {
    "type": "string",
    "description": "Local time where it happens, YYYY-MM-DDTHH:MM (or ISO with an offset)",
}
ZONE = {"type": "string", "description": "IANA time zone, e.g. Europe/Lisbon"}
STAY_CHECKS = {
    "type": "array",
    "description": (
        "For a place to stay: what was found on the things the user wants checked "
        "(places_to_stay.must_check in get_my_details), each with where it was read. "
        "Never a guess: leave one out until it has been looked up, and it shows as not "
        "checked yet. A check given again replaces the earlier one"
    ),
    "items": {
        "type": "object",
        "properties": {
            "what": {"type": "string", "description": "The line from must_check"},
            "found": {"type": "string", "description": "What was found, in a sentence or two"},
            "source": {"type": "string", "description": "http(s) link to where it was read"},
        },
        "required": ["what", "found", "source"],
    },
}
BOOKING_PROPS = {
    "kind": {
        "type": "string",
        "enum": [c for c, _ in Booking.Kind.choices],
        "description": (
            "restaurant: a table. experience: a class, tour or activity at a set time. "
            "ticket: a show or entry. For these three, put the place's name in title and its "
            "address in destination; they show on the timeline on their day, inside the stay"
        ),
    },
    "title": {"type": "string", "description": "e.g. flight number or hotel name"},
    "provider": {"type": "string"},
    "reference": {"type": "string", "description": "Confirmation code"},
    "origin": {"type": "string"},
    "destination": {"type": "string"},
    "starts_at": TIME,
    "start_tz": ZONE,
    "ends_at": TIME,
    "end_tz": {**ZONE, "description": "If different from start_tz"},
    "seat": {"type": "string", "description": "Seat or room"},
    "party_size": {"type": "integer", "description": "How many people, for a table or a class"},
    "phone": {"type": "string", "description": "The place's phone number"},
    "early_checkin": {
        "type": "string",
        "enum": ["yes", "no", "on_request", ""],
        "description": (
            "Lodging: whether arriving before check-in (starts_at) is possible. Empty while "
            "nobody has asked; never guess no"
        ),
    },
    "early_checkin_time": {"type": "string", "description": "From when, local: 12:00"},
    "early_checkin_fee": {**AMOUNT, "description": "In the booking's currency; 0 if free"},
    "late_checkout": {
        "type": "string",
        "enum": ["yes", "no", "on_request", ""],
        "description": "Lodging: whether leaving after checkout (ends_at) is possible",
    },
    "late_checkout_time": {"type": "string", "description": "Until when, local: 14:00"},
    "late_checkout_fee": {**AMOUNT, "description": "In the booking's currency; 0 if free"},
    "cost": AMOUNT,
    "currency": {"type": "string", "description": "ISO code, e.g. EUR"},
    "link": {
        "type": "string",
        "format": "uri",
        "description": "The manage-booking page. Only the user sees it, never a follower.",
    },
    "source": {"type": "string", "description": "Where it came from, e.g. 'Email from TAP'"},
    "trip_id": {"type": "integer"},
    "stay_id": {"type": "integer"},
    "notes": {"type": "string"},
    "traveller_ids": {
        "type": "array",
        "items": {"type": "integer"},
        "description": (
            "Everyone it is for, as person ids from list_people (the user's own included). "
            "Left out: the user alone"
        ),
    },
    "companion_ids": {
        "type": "array",
        "items": {"type": "integer"},
        "description": "Shorthand: the user and these people",
    },
    "legs": {
        "type": "array",
        "description": (
            "The parts of a journey sold as one ticket (a van, then a ferry), in order. "
            "Separate tickets are separate bookings"
        ),
        "items": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["flight", "train", "bus", "ferry", "transfer", "car", "other"],
                },
                "origin": {"type": "string"},
                "destination": {"type": "string"},
                "departs": {"type": "string", "description": "Local time, 08:30"},
                "arrives": {"type": "string", "description": "Local time, 09:15"},
            },
        },
    },
    "cancel_by": {
        **TIME,
        "description": "Free cancellation until this local time (in start_tz)",
    },
    "refund": {**AMOUNT, "description": "What comes back if cancelled by then (default: all)"},
}
EXPENSE_PROPS = {
    "external_ref": {
        "type": "string",
        "description": "Where it came from, such as an email's message id. The same "
        "reference again updates that expense instead of adding another.",
    },
    "description": {"type": "string"},
    "category": {"type": "string", "enum": [c for c, _ in Expense.Kind.choices]},
    "own_category": {
        "type": "string",
        "description": "A category of the user's own, such as Coffee or Alcohol (40 letters "
        "at most). It is made by using it, gets its own line in by_category, and is spelled "
        "as they spelled it before. Also give the fixed category it falls under, such as "
        "food. An empty string takes it off.",
    },
    "date": {**DATE, "description": "When paid, or the day it's for (default today)"},
    "planned": {**AMOUNT, "description": "Budget: what you expect to spend"},
    "actual": {**AMOUNT, "description": "What it cost"},
    "currency": {"type": "string", "description": "Default: your home currency"},
    "expense_kind": {
        "type": "string",
        "enum": ["personal", "work"],
        "description": "Only the user's own, or a work cost. The same as is_work. An "
        "expense shared in a pot is a pot cost (save_group_cost, set_expense_kind).",
    },
    "is_work": {"type": "boolean"},
    "work_part": {
        **AMOUNT,
        "description": "When only part of one payment was for work (a dinner for three, "
        "two of them colleagues): that part, in the expense's currency. Only it counts as "
        "work and as owed back; the rest is the user's own spending. Leave out when all "
        "of it is work.",
    },
    "covers_from": {
        **DATE,
        "description": "Paid ahead, or for a stretch of time (a month's rent, a year's "
        "subscription): the first day it is for. `date` stays the day it was paid.",
    },
    "covers_to": {**DATE, "description": "The last day it is for"},
    "claim": {
        "type": "string",
        "enum": [c for c, _ in Expense.Claim.choices],
        "description": "For a cost someone pays back, work or not (an employer, an "
        "insurer, a business of the user's own, a person): reimbursable (to come, not "
        "asked for yet; the default for a new work expense), claimed (asked for), "
        "reimbursed (paid back), or empty when it is not paid back. Anything paid back "
        "is shown as owed to the user, outside the spending totals, and is never income.",
    },
    "work_for": {
        "type": "string",
        "description": "Who a work cost is for: the employer, client or business, as the "
        "user names it. list_work_expenses gives the names in use; reuse one of those "
        "when it is the same, and ask before starting a new name.",
    },
    "paid_back_by": {
        "type": "string",
        "description": "For a cost that is paid back and is not work: who pays it back, as "
        "the user names them (an insurer, a business of their own, a person). A work cost "
        "uses work_for.",
    },
    "for_others": {
        "type": "string",
        "enum": ["", "treat", "gift", "donation"],
        "description": "The cost, or part of it, was spent on someone else: a treat (paying "
        "a shared bill), a gift or a donation. It stays the user's own spending in its "
        "normal category and counts once; this only adds up what they spend on others "
        "(get_for_others). Never owed back, and only the user sees it: the person treated "
        "is never told. Empty takes it away. Only when the user says so.",
    },
    "for_others_amount": {
        **AMOUNT,
        "description": "The part that was for others, in the expense's currency. Left out: "
        "all of it, or what at_table and treated work out.",
    },
    "at_table": {
        "type": "integer",
        "description": "For a treat on a shared bill: how many shared it, the user "
        "included. With treated.",
    },
    "treated": {
        "type": "integer",
        "description": "How many of them the user treated: their equal parts are the treat. "
        "A partner at the table may not count; ask who the user means.",
    },
    "comes_back_part": {
        **AMOUNT,
        "description": "If only part of a cost that is not work is paid back (a clinic bill "
        "of 200 with 150 covered), that part, in the expense's currency. The rest is the "
        "user's own spending. Left out: all of it.",
    },
    "paid_back_so_far": {
        **AMOUNT,
        "description": "What has come back so far, in the expense's currency. With claim "
        "reimbursed and less than expected, the rest counts as the user's own spending in "
        "the month of the cost. Only when the user says the money arrived.",
    },
    "paid_back_on": {**DATE, "description": "The day the money came back"},
    "purpose": {"type": "string", "description": "Business purpose, as a claim would say it"},
    "work_event": {"type": "string", "description": "The work trip or event it belongs to"},
    "attendees": {"type": "string", "description": "For a meal: who it was for"},
    "charged_amount": {
        **AMOUNT,
        "description": "What the card was charged, when paid in another currency",
    },
    "charged_currency": {"type": "string", "description": "Default: your home currency"},
    "rate": {**AMOUNT, "description": "The charged currency per one of the currency paid in"},
    "paid_by_id": {"type": "integer", "description": "Default: you"},
    "split_with_ids": {
        "type": "array",
        "items": {"type": "integer"},
        "description": "People sharing it (list_people), equally unless split_mode says "
        "otherwise. Totals count the user's own part; what the others owe shows as owed "
        "to the user (list_owed_to_me) until settled. Only the user sees it: for a list "
        "both see, use a shared pot. Don't also add the same cost to a pot.",
    },
    "split_between": {
        "type": "integer",
        "description": "For a quick split without names: how many share it, the user "
        "included (4 for the user and three others). People not named each take an equal "
        "part, and the user must be the one who paid. Names can be given too "
        "(split_with_ids); the rest stay unnamed.",
    },
    "split_mode": {
        "type": "string",
        "enum": ["equal", "shares", "percent", "amount"],
        "description": "How it is divided, as in a shared pot. Default equal. Any other "
        "needs split_parts, and everyone named.",
    },
    "split_parts": {
        "type": "object",
        "description": "For a split that isn't equal: each one's shares, percentage or "
        'amount, under me and each person\'s id, such as {"me": 2, "17": 1}. '
        "Percentages add up to 100 and amounts to the cost.",
    },
    "not_paying_back_ids": {
        "type": "array",
        "items": {"type": "integer"},
        "description": "People in the split who won't pay their part back: it counts as "
        "the user's own spending, in the month of the cost. Only when the user says so.",
    },
    "unnamed_paid_back": {
        "type": "integer",
        "description": "How many of the people not named have paid their part back",
    },
    "unnamed_not_paying_back": {
        "type": "integer",
        "description": "How many of the people not named won't pay their part back: "
        "those parts count as the user's own spending",
    },
    "trip_id": {"type": "integer"},
    "stay_id": {"type": "integer"},
    "booking_id": {
        "type": "integer",
        "description": "Link to a booking: then this expense counts instead of its cost",
    },
    "budget": {
        "type": "string",
        "description": "One of the user's own budgets by name, such as Business (see "
        "list_budgets): the expense then counts there and not in their personal spending, "
        "a trip's or the month's. personal puts it back. Left out: personal for a new "
        "expense, unchanged for an existing one.",
    },
    "settled_with_ids": {
        "type": "array",
        "items": {"type": "integer"},
        "description": "People who have squared up with you for this one",
    },
    "notes": {"type": "string"},
}


def _save_expense_categories(user, arguments: dict, channel="mcp") -> dict:
    def names(key):
        value = arguments.get(key) or []
        if not isinstance(value, list) or len(value) > money.MAX_OWN_CATEGORIES:
            raise RpcError(INVALID_PARAMS, f"{key} is a list of names")
        return [str(v) for v in value]

    done = money.keep_categories(user, names("add"), names("remove"))
    out = {**done, "own_categories": money.own_categories(user)}
    held = [name for name in done["removed"] if budgets.lines_for(user, name)]
    if held:
        out["still_budgeted"] = held
        out["hint"] = "These still have a budget line: ask whether it goes too (remove_budget)."
    return out


TOOLS = [
    Tool(
        name="list_trips",
        title="List trips",
        description=(
            "Your trips (private groupings of your stays), upcoming first, with "
            "dates, nights, places and stay ids, and the user's own stays from today on "
            "that are in no trip: save_trip groups them."
        ),
        input_schema=_schema({"past_limit": {"type": "integer", "minimum": 0, "maximum": 50}}),
        scope="read",
        run=_list_trips,
        read_only=True,
    ),
    Tool(
        name="get_trip",
        title="Get a trip",
        description=(
            "One trip: stays in order with gaps, events and notes; with money "
            "access also its bookings and budget."
        ),
        input_schema=_schema({"id": {"type": "integer"}}, ("id",)),
        scope="read",
        run=_get_trip,
        pass_scopes=True,
        read_only=True,
    ),
    Tool(
        name="save_trip",
        title="Create or change a trip",
        description=(
            "Create a trip (no id) or change one. stay_ids, if given, becomes "
            "exactly the trip's stays (your own stays not in another trip). "
            "Only you ever see trips, and a travel partner you edit one with; on a partner's "
            "trip, stay_ids are among the stays edited together. dry_run previews."
        ),
        input_schema=_schema(
            {
                "id": {"type": "integer"},
                "title": {"type": "string"},
                "notes": {"type": "string"},
                "stay_ids": {"type": "array", "items": {"type": "integer"}},
                "dry_run": DRY_RUN,
            }
        ),
        scope="write",
        run=_save_trip,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="delete_trip",
        title="Delete a trip",
        description=(
            "Delete one of the user's trips: the grouping and its notes go; its stays, "
            "bookings and expenses stay on the plan, no longer grouped. A group trip must "
            "be ended or handed over first. It can't be undone, so preview with dry_run "
            "and ask."
        ),
        input_schema=_schema(
            {"id": {"type": "integer"}, "dry_run": DRY_RUN},
            ("id",),
        ),
        scope="write",
        run=_delete_trip,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="list_bookings",
        title="List bookings",
        description=(
            "Your bookings (flights, trains, lodging...) with references and local "
            "times. Default: everything not over yet, so a hire still to return and a "
            "room still to check out of are included; or give start/end. type gives one "
            "sort only: stays (lodging), transport (flight, train, bus, ferry, "
            "transfer), car (car hire), restaurants, activities (experience, ticket) or "
            "other. `handovers` "
            "has what is due today and tomorrow where each happens (pick_up, return, "
            "check_in, check_out, depart, and table or activity with `until`), in order, "
            "with the booking's notes. wallet_cards, when there, are links that put the "
            "booking in Apple Wallet or Google Wallet: opened by the user, signed in, on "
            "their phone. After a change, opening it again replaces the card."
        ),
        input_schema=_schema(
            {
                "start": {**DATE, "description": "First day (YYYY-MM-DD)"},
                "end": {**DATE, "description": "Last day (YYYY-MM-DD)"},
                "type": {
                    "type": "string",
                    "enum": list(booking_types.TYPES),
                    "description": "Only bookings of this sort; leave out for all",
                },
            }
        ),
        scope=BUDGET,
        run=_list_bookings,
        read_only=True,
    ),
    Tool(
        name="add_booking",
        title="Add or change a booking",
        description=(
            "Save a booking. Times are local where they happen, with their time "
            "zone (a flight: start_tz where it departs, end_tz where it lands). "
            "A saved booking with the same reference and the same route is "
            "updated instead of added again, also when its time has changed "
            "(matched_existing says so); as_new adds another all the same. Give "
            "id to change one (id with kind alone changes just its kind). Kinds "
            "ferry and transfer cover boats, vans and taxis; restaurant is a table "
            "and experience a class, tour or activity at a set time during a stay: "
            "link those to the stay with stay_id. Say who it is for with "
            "traveller_ids. For lodging, checks records what was found on the things "
            "the user wants checked about a place to stay (get_my_details), each "
            "with its source; stay_checks in the answer shows what is still not "
            "checked. For bookings read from "
            "an email, prefer create_drafts so the user reviews first. dry_run "
            "previews. The answer's warnings name bookings it overlaps or "
            "connects tightly with: tell the user. With the stay_id of a travel partner's stay "
            "that is edited together, the booking becomes theirs, and no cost can be given."
        ),
        input_schema=_schema(
            {
                "id": {"type": "integer"},
                **BOOKING_PROPS,
                "checks": STAY_CHECKS,
                "as_new": {"type": "boolean", "default": False},
                "dry_run": DRY_RUN,
            }
        ),
        scope=BUDGET,
        run=_add_booking,
        read_only=False,
        idempotent=True,
        destructive=True,
    ),
    Tool(
        name="add_expense",
        title="Add or change a budget line or expense",
        description=(
            "Save a budget line (planned), an expense (actual) or both. Give id "
            "to change one. Booking costs already count as spending, so link "
            "with booking_id instead of entering a booking's cost twice. "
            "Where a budget is set (save_budget), the answer's budgets_left says what "
            "is left in each budget the expense counts against. "
            "When the user shares a photo or PDF of a receipt or a payment, also attach it "
            "to the expense, without asking first (add_expense_receipt for a small picture, "
            "get_receipt_upload_link for the original); if one receipt was split over "
            "several expenses, attach it to the main one. "
            "A quick entry is enough (“600 for dinner”): what is not said is filled in "
            "and listed in filled_in: today's date, the currency where the user is "
            "staying that day (else their home currency) and a category from the words. "
            "Nothing is saved when the same amount and currency is already there within "
            "a day (their expenses, pot costs they paid, a booking's price): the answer "
            "lists them in possible_duplicate; ask, then send again with "
            "confirm_duplicate true if it is another expense. dry_run previews."
        ),
        input_schema=_schema(
            {
                "id": {"type": "integer"},
                **EXPENSE_PROPS,
                "confirm_duplicate": {
                    "type": "boolean",
                    "description": "Save although one like it is already there",
                },
                "dry_run": DRY_RUN,
            }
        ),
        scope=BUDGET,
        run=_add_expense,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="get_budget",
        title="Budget and spending",
        description=(
            "Totals in the user's home currency (their share, at each day's ECB "
            "rate) and the items behind them: for a trip (trip_id), a year, or "
            "start/end. Every item is one of three kinds: personal (only the "
            "user's), shared (their share of a cost in a shared pot) or work; kind "
            "narrows to one. A work cost that is paid back is not spending: it is "
            "in owed_back until reimbursed, and outside spent and the breakdowns. "
            "by=used reads a year or start/end by when things are used, not paid: "
            "an expense with covers_from and covers_to (rent paid ahead, a year's "
            "subscription), and a place to stay over its nights, is spread per "
            "month over those days. For a trip with a budget, or one whole calendar "
            "month with one, budget_set has the budget with spent and left per line "
            "(save_budget sets one; list_budgets has them all). All of this is the "
            "personal view: an expense kept under one of the user's own budgets by "
            "name (Business) is not in it. budget (its name) gives that budget's "
            "items and totals instead."
        ),
        input_schema=_schema(
            {
                "budget": {"type": "string", "description": "One of the user's own, by name"},
                "trip_id": {"type": "integer"},
                "year": {"type": "integer"},
                "start": DATE,
                "end": DATE,
                "by": {"type": "string", "enum": ["paid", "used"], "description": "Default: paid"},
                "kind": {"type": "string", "enum": ["personal", "shared", "work"]},
            }
        ),
        scope=BUDGET,
        run=_get_budget,
        read_only=True,
    ),
    Tool(
        name="save_expense_categories",
        title="Expense categories of the user's own",
        description=(
            "Add names to, or take names off, the user's own list of expense "
            "categories (Coffee, Alcohol, Gifts), so they are offered before they "
            "are first used. The list is theirs alone. A name that matches a fixed "
            "category, or is there already, is skipped. Taking one off leaves the "
            "expenses that carry it unchanged, and a budget line for it "
            "(still_budgeted). An expense can also just use a new "
            "name in own_category without adding it here first."
        ),
        input_schema=_schema(
            {
                "add": {"type": "array", "items": {"type": "string"}},
                "remove": {"type": "array", "items": {"type": "string"}},
            }
        ),
        scope=BUDGET,
        run=_save_expense_categories,
        read_only=False,
        idempotent=True,
        destructive=True,
    ),
]


def mcp_budget_state(state):
    from .mcp_budget import state_dict

    return state_dict(state)
