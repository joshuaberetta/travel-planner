"""Undecided plans as data for the React pages and the Plans views."""

from django.utils import timezone

from . import decide, said
from .dates import format_dates, write
from .models_decide import Decision, Option, Rating, Weight
from .pages import url
from .present import place_dict

WEIGHTS = [list(c) for c in Weight.choices]
RATINGS = [list(c) for c in Rating.choices]


def priority_row(p) -> dict:
    return {"id": p.pk, "label": p.label, "weight": p.weight, "note": p.note}


def standing_card(user) -> dict:
    """The "What matters to you" card on Travel details."""
    have = list(decide.standing(user))
    taken = {p.label.lower() for p in have}
    return {
        "priorities": [priority_row(p) for p in have],
        "suggested": [s for s in decide.SUGGESTED if s.lower() not in taken],
        "weights": WEIGHTS,
    }


def stay_end(stay) -> dict | None:
    if stay is None:
        return None
    return {
        "id": stay.pk,
        "title": stay.label,
        "place": place_dict(stay.place),
        "start": stay.start_date.isoformat(),
        "end": stay.end_date.isoformat(),
        "dates": format_dates(stay.start_date, stay.end_date, stay.date_precision),
        "url": url("stay_detail", stay.code),
    }


def stop_rows(decision, option) -> list[dict]:
    return [
        {
            "id": leg.stop.pk,
            "place": place_dict(leg.place),
            "nights": leg.nights,
            "given_nights": leg.stop.nights,
            "pinned": leg.stop.pinned,
            "start": leg.start.isoformat(),
            "end": leg.end.isoformat(),
            "dates": format_dates(leg.start, leg.end),
        }
        for leg in decide.schedule(decision, option.stops.all())
    ]


def option_row(decision, option, with_ratings=True) -> dict:
    row = {
        "id": option.pk,
        "title": option.title,
        "notes": option.notes,
        "status": option.status,
        "reason": option.reason,
        "cost": str(option.cost) if option.cost is not None else None,
        "based_on": (
            {"id": option.based_on_id, "title": option.based_on.title}
            if option.based_on_id
            else None
        ),
        "stops": stop_rows(decision, option),
        "edit": url("option_edit", decision.code, option.pk),
    }
    if with_ratings:
        row["ratings"] = {
            str(r.priority_id): {
                "rating": r.rating,
                "note": r.note,
                "by": r.by,
                "sources": r.sources,
                "checked": write(timezone.localtime(r.checked_at), "j M Y"),
            }
            for r in option.ratings.all()
        }
    return row


def stretch(decision) -> str:
    return format_dates(decision.start_date, decision.end_date)


def decision_head(decision) -> dict:
    return {
        "code": decision.code,
        "title": decision.title,
        "status": decision.status,
        "status_label": decision.get_status_display(),
        "start": decision.start_date.isoformat(),
        "end": decision.end_date.isoformat(),
        "dates": stretch(decision),
        "nights": decision.nights,
        "budget": str(decision.budget) if decision.budget is not None else None,
        "currency": decision.budget_currency,
        "max_flight_hours": decide.hours(decision.max_flight_hours),
        "notes": decision.notes,
        "url": url("decision_detail", decision.code),
    }


def decision_card(decision) -> dict:
    options = list(decision.options.all())
    chosen = next((o for o in options if o.status == Option.Status.CHOSEN), None)
    return {
        **decision_head(decision),
        "options": [o.title for o in options if o.status != Option.Status.ASIDE],
        "aside": sum(1 for o in options if o.status == Option.Status.ASIDE),
        "chosen": chosen.title if chosen else None,
    }


def version_row(v) -> dict:
    return {
        "number": v.number,
        "summary": said.show(v.summary),
        "by": v.by,
        "when": write(timezone.localtime(v.updated), "j M Y, H:i"),
        "url": url("decision_version", v.decision.code, v.number),
    }


def feed_decisions(user) -> list[dict]:
    """The owner's undecided (and decided) stretches for the timeline, lines
    and map: each option's route with the dates it would have. Only ever the
    signed-in user's own; nobody else's feed carries these."""
    out = []
    qs = (
        Decision.objects.filter(owner=user)
        .exclude(status=Decision.Status.DROPPED)
        .prefetch_related("options__stops__place", "options__based_on")
    )
    for d in qs:
        before, after = decide.around(user, d)
        options = [option_row(d, o, with_ratings=False) for o in d.options.all()]
        if not options:
            continue
        out.append(
            {
                **decision_head(d),
                "person": user.person.pk,
                "before": before.pk if before else None,
                "after": after.pk if after else None,
                "options": options,
            }
        )
    return out
