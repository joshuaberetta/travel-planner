"""Data for the app's pages, as plain dicts and lists (see travel/pages.py).

What a viewer may see of someone else's plans is decided here by the same
levels as everywhere else (travel.access.Level), so a page can't show more
than the feed or the connector would.
"""

from django.utils import timezone
from django.utils.translation import gettext as _

from . import (
    access,
    countries,
    flex,
    handovers,
    journeys,
    present,
    stayprefs,
    vaccine_checks,
    visa_checks,
)
from .access import Level
from .dates import format_dates, write
from .language import current, money_amount
from .models import FollowLevel
from .pages import url

BOOKING_ICONS = journeys.ICONS


def person(p) -> dict:
    return {"id": p.pk, "name": p.name, "colour": p.colour}


def dates(obj) -> str:
    return format_dates(obj.start_date, obj.end_date, getattr(obj, "date_precision", "exact"))


def day(d, fmt="j M Y") -> str:
    return write(d, fmt) if d else ""


def stay_ref(stay) -> dict:
    """A link to one of the viewer's own stays."""
    return {
        "label": stay.label,
        "url": url("stay_detail", stay.code),
        "start": day(stay.start_date),
    }


def stay_row(stay, user) -> dict:
    """A stay for the list, trimmed to `stay.level`."""
    level = stay.level
    row = {
        "id": stay.pk,
        "person": person(stay.person),
        "year": stay.start_date.year,
        "start": stay.start_date.isoformat(),
        "end": stay.end_date.isoformat(),
        "dates": dates(stay),
        "nights": None if stay.date_precision == "month" else stay.nights,
        "about": stay.date_precision == "about",
        "level": level.name.lower(),
        "overlap": False,
        "where": None,
        "country": "",
        "status": None,
        "status_label": "",
        "url": None,
        "title": "",
        "category": "hidden",
        "category_label": "",
        "place": None,
        "companions": [],
        "companion_ids": [],
        "events": [],
        "shared": False,
        "people_only": False,
        "edit_url": None,
        "delete_url": None,
    }
    if level >= Level.LOCATION:
        row.update(
            where=stay.place.city or stay.place.name,
            country=stay.place.country,
            status=stay.status,
            status_label=stay.get_status_display(),
            url=url("stay_detail", stay.code),
            place=present.place_dict(stay.place, coarse=level < Level.DETAILS),
        )
    if level >= Level.DETAILS:
        row.update(
            title=stay.title,
            category=stay.category,
            category_label=stay.get_category_display(),
            companions=[c.name for c in access.along(user, stay)],
            companion_ids=[c.pk for c in access.along(user, stay)],
            # One kept to its owner isn't there for anyone else, not even as a number.
            events=[
                {"title": e.title, "dates": dates(e)}
                for e in stay.events.all()
                if access.level_for(user, e) >= Level.DETAILS
            ]
            if level < Level.OWNER
            else [{"title": e.title, "dates": dates(e)} for e in stay.events.all()],
        )
    if level == Level.OWNER:
        row.update(
            shared=stay.visibility == "friends",
            people_only=stay.visibility == "people",
            edit_url=url("stay_edit", stay.code),
            delete_url=url("stay_delete", stay.code),
        )
    return row


def event_row(event, editable: bool, *, full: bool = True, stay=None) -> dict:
    place = event.place
    return {
        "id": event.pk,
        "title": event.title,
        "url": url("event_detail", event.code),
        "link": event.link,
        "dates": dates(event),
        "person": person(event.person),
        "place": place.name if place and (stay is None or place != stay.place) else "",
        "category": event.category,
        "category_label": event.get_category_display(),
        "notes": event.notes if full else "",
        "only_me": event.only_me,  # only its owner has it on a page at all
        "edit_url": url("event_edit", event.code) if editable else None,
        "delete_url": url("event_delete", event.code) if editable else None,
    }


def _lodging_place(b) -> str:
    """Where a place to stay is, when its name doesn't already say."""
    if b.kind != "lodging":
        return ""
    where = b.destination or b.origin
    return "" if where.casefold() in b.name.casefold() else where


def booking_row(b, *, readonly: bool = False, context: bool = False) -> dict:
    """Times show on the clock where they happen, with the zone's short name."""
    start, end = b.local_start, b.local_end
    when = write(start, "D j M Y, H:i T")
    if end:
        same_day = end.date() == start.date()
        when += (" ← " if current() == "ar" else " → ") + write(
            end, "H:i T" if same_day else "D j M, H:i T"
        )
    row = {
        "id": b.pk,
        "kind": b.kind,
        "kind_label": b.get_kind_display(),
        "icon": BOOKING_ICONS.get(b.kind, "•"),
        "label": b.label,
        "url": url("booking_detail", b.code),
        "name": b.name,
        "route": b.route,
        "reference": b.reference,
        "when": when,
        # Who it is for is the owner's business: a follower sees the booking, not the names.
        "people": [] if readonly else [p.name for p in b.people.all()],
        "legs": [
            {
                "icon": BOOKING_ICONS.get(leg["kind"], "•"),
                "route": " → ".join(x for x in (leg.get("origin"), leg.get("destination")) if x),
                "when": " – ".join(x[-5:] for x in (leg.get("departs"), leg.get("arrives")) if x),
            }
            for leg in b.legs
        ],
        "cancel_by": None,
        "ticket_url": None,
        "provider": b.provider if b.provider and b.title else "",
        "seat": b.seat,
        "where": b.where or _lodging_place(b),
        # A hire or a room that has started: what ends it, and when.
        "due": None if readonly else handovers.due(b),
        "party_size": b.party_size,
        "stay_times": flex.lines(b, b.currency, fees=not readonly) if b.kind == "lodging" else [],
        # What its owner wanted checked about the place: theirs alone.
        "stay_checks": (
            stayprefs.report(b.owner, b) if b.kind == "lodging" and not readonly else []
        ),
        "phone": "" if readonly else b.phone,
        # Whoever holds the manage link can often change or cancel: its owner's alone.
        "link": "" if readonly else b.link,
        "notes": b.notes,
        "cost": None,
        "edit_url": None,
        "track_url": None,
        "stay": None,
        "trip": None,
    }
    if not readonly:
        row["edit_url"] = url("booking_edit", b.code)
        if files := list(b.files.all()):
            # One opens at once, at a gate; of several its page shows which is which.
            row["ticket_url"] = (
                url("booking_file", files[0].pk)
                if len(files) == 1
                else url("booking_detail", b.code) + "#receipts"
            )
        if b.cancel_by:
            row["cancel_by"] = write(b.local_cancel_by, "D j M Y, H:i T")
            row["cancel_ahead"] = b.cancel_by > timezone.now()
        if b.cost is not None:
            row["cost"] = f"{money_amount(b.cost, b.currency)} {b.currency}"
            row["track_url"] = url("expense_create") + f"?booking={b.pk}"
    if context:
        if b.stay:
            row["stay"] = {"label": b.stay.label, "url": url("stay_detail", b.stay.code)}
        if b.trip:
            # Someone else's trip is a group trip they are on: its own page is the group's.
            page = "trip_detail" if b.trip.owner_id == b.owner_id else "group_trip"
            row["trip"] = {"label": b.trip.title, "url": url(page, b.trip.code)}
    return row


def finding_rows(user, found, *, show_stay: bool = False) -> list[dict]:
    """The user's own to-dos, for their own eyes: with what their vaccinations
    and visas say to the ones about those. Never for anyone else or for an assistant."""
    more = vaccine_checks.remarks(user, found) | visa_checks.remarks(user, found)
    return [finding_row(f, show_stay=show_stay) | more.get(f.pk, {}) for f in found]


def finding_row(f, *, show_stay: bool = False) -> dict:
    return {
        "id": f.pk,
        "title": f.title,
        "url": url("todo_detail", f.code),
        "detail": f.detail,
        "urgency": f.urgency,
        "state": f.state,
        "kind": f.get_kind_display(),
        "source": f.get_source_display(),
        "checked": day(f.checked_at),
        "due": f.due.isoformat() if f.due else None,
        "due_day": day(f.due, "j"),
        "due_month": day(f.due, "M"),
        "due_label": day(f.due),
        "overdue": f.overdue,
        "sources": [{"title": s.get("title", ""), "url": s.get("url", "")} for s in f.sources],
        "stay": stay_ref(f.stay) if show_stay and f.stay else None,
        "own": f.own,
        "trip": {"label": f.trip.title, "url": url("trip_detail", f.trip.code)}
        if show_stay and f.own and f.trip and not f.stay
        else None,
        "urls": {
            "done": url("finding_action", f.pk, "done"),
            "dismiss": url("finding_action", f.pk, "dismiss"),
            "reopen": url("finding_action", f.pk, "reopen"),
            "edit": url("todo_edit", f.pk) if f.own else "",
        },
    }


def brief_row(b) -> dict:
    return {
        "id": b.pk,
        "title": f"{b.city}, {b.country}"
        if b.city
        else _("%(country)s (country)") % {"country": countries.name(b.country)},
        "checked": day(b.checked_at, "M Y"),
        "summary": b.summary,
        "on_the_side": b.on_the_side,
        "by": b.get_researched_by_display().lower(),
        "sources": [{"title": s.get("title", ""), "url": s.get("url", "")} for s in b.sources],
    }


def known_match_row(m, actions) -> dict:
    if m.where == "here":
        where = (
            (_("%(distance_km)s km away") % {"distance_km": m.distance_km})
            if m.distance_km
            else _("same place")
        )
    elif m.where == "nearby":
        where = _("nearby, %(distance_km)s km") % {"distance_km": m.distance_km}
    else:
        where = _("same country")
    reach = m.reach
    from . import known

    away = ""
    if m.away:
        if m.away_in:
            values = {"place": m.away_in}
            away = (
                _("away then, in %(place)s") % values
                if m.away == "all"
                else _("away for part of it, in %(place)s") % values
            )
        else:
            away = _("away then") if m.away == "all" else _("away for part of it")
    host = m.known.can_host
    # A base that starts or ends while the owner is there: say when.
    base, stay, note = m.place, m.stay, m.place.note
    if base.until_date and base.until_date < stay.end_date:
        until = _("there until %(day)s") % {"day": day(base.until_date, "j M")}
        note = f"{until} · {note}" if note else until
    if base.from_date and base.from_date > stay.start_date:
        since = _("there from %(day)s") % {"day": day(base.from_date, "j M")}
        note = f"{since} · {note}" if note else since
    today = timezone.localdate()
    remind = m.remind_on
    return {
        "id": m.known.pk,
        "person": person(m.known.person),
        "where": where,
        "away": away,
        "host": m.known.get_can_host_display() if host else "",
        "drafts": [
            {"label": _("To meet up"), "text": known.draft(m)},
            *([{"label": _("To ask to stay"), "text": known.draft(m, True)}] if host else []),
        ],
        "note": note,
        "last_met": day(m.known.last_met, "M Y"),
        "tags": m.known.tag_list,
        "reach_out": m.known.reach_out,
        "status": m.status,
        "status_label": reach.get_status_display() if reach else "",
        "snoozed": day(reach.snooze_until, "j M") if reach and reach.snooze_until else "",
        "remind": day(remind, "j M" if remind.year == today.year else "j M Y"),
        "remind_due": remind <= today,
        "actions": [{"action": a, "label": label} for a, label in actions],
        "action_url": url("reach_out_action", m.stay.code, m.known.pk),
        "notes_url": url("person_detail", m.known.person.code),
        "stay": stay_ref(m.stay),
    }


def stay_page(stay, user) -> dict:
    """The facts on a stay's own page, trimmed to `stay.level`."""
    level = stay.level
    details = level >= Level.DETAILS
    label = present.place_label(stay.place)
    place = present.place_dict(stay.place, coarse=not details)
    data = {
        "id": stay.pk,
        "level": level.name.lower(),
        "heading": stay.label
        if details
        else _("%(name)s in %(place)s") % {"name": stay.person.name, "place": label},
        "person": person(stay.person),
        "companions": [c.name for c in access.along(user, stay)] if details else [],
        "where": str(stay.place) if details else label,
        "dates": dates(stay),
        "nights": None if stay.date_precision == "month" else stay.nights,
        "approximate": stay.dates_are_approximate,
        "category": stay.category if details else None,
        "category_label": stay.get_category_display() if details else "",
        "status": stay.status,
        "status_label": stay.get_status_display(),
        "notes": stay.notes if level >= Level.FULL else "",
        "map": {
            "lat": place["lat"],
            "lng": place["lng"],
            "zoom": 1000 if details else 3.5,  # the town, or only the part of the world
            "label": stay.place.name if details else label,
            "country": stay.place.country,
        },
        "trip": None,
        "visibility": "",
        "seen_by": None,
        "has_group_levels": False,
    }
    if level == Level.OWNER:
        if stay.trip:
            data["trip"] = {"label": stay.trip.title, "url": url("trip_detail", stay.trip.code)}
        data["visibility"] = stay.get_visibility_display()
        if stay.visibility == "people":
            data["seen_by"] = [
                {"name": f.follower.person.name, "level": str(FollowLevel[level.name].label)}
                for f, level in access.event_viewers(stay)
            ]
        data["has_group_levels"] = stay.overrides.exists()
    return data


def today() -> str:
    return timezone.localdate().isoformat()


# --- Dashboard, trips and money ---------------------------------------------


def amount(value, currency: str = "") -> str:
    """A sum of money with thousands separators and two decimals, or none
    in a currency that has no smaller unit (yen)."""
    return "" if value is None else money_amount(value, currency)


def totals_card(totals, home: str) -> dict:
    """The row of money cards: spent, what work owes and, where single
    expenses carry a planned amount, those added up. A budget someone set
    has its own card (budgets.card)."""
    return {
        "home": home,
        "planned": amount(totals.planned, home),
        "actual": amount(totals.actual, home),
        "has_planned": bool(totals.planned),
        "over_planned": totals.over_budget,
        "over": amount(totals.over, home),
        "remaining": amount(totals.remaining, home),
        "owed": amount(totals.owed, home) if totals.owed else "",
        "upcoming": amount(totals.upcoming, home) if totals.upcoming else "",
        "not_converted": totals.not_converted,
    }


def trip_span(summary) -> str:
    if not summary.start:
        return ""
    return f"{day(summary.start)} – {day(summary.end)}"


def trip_card(summary) -> dict:
    return {
        "id": summary.trip.pk,
        "title": summary.trip.title,
        "url": url("trip_detail", summary.trip.code),
        "dates": trip_span(summary),
        "stays": len(summary.legs),
        "nights": summary.nights,
        "approximate": summary.approximate,
        "places": summary.places,
    }


def action_row(a, today) -> dict:
    days = (a.when - today).days if a.when else None
    return {
        "kind": a.kind,
        "text": a.text,
        "url": a.url,
        "amount": a.amount,
        "offer": {"text": a.offer[0], "url": a.offer[1]} if a.offer else None,
        "when": day(a.when),
        "days": days,
    }
