"""Data for the People, Sharing, Overlaps and Drafts pages (see travel/pages.py).

Only what each page shows is sent: the browser can read everything in a
page's data, so anything a follower must not see is left out here.
"""

from django.core.exceptions import FieldDoesNotExist
from django.utils.timesince import timeuntil
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import countries, overlaps
from .access import Level
from .dates import format_dates
from .pagedata import dates, day, known_match_row, person, stay_ref
from .pages import url


def follow_row(follow, other, i_follow_ids, together=frozenset()) -> dict:
    """A follow from the viewer's side; `other` is the user at the far end, and
    `together` the ids of those the viewer is on a group trip with."""
    return {
        "id": follow.pk,
        "person": person(other.person),
        "username": other.username,
        "level": follow.level,
        "level_name": follow.level_name,
        "url": url("person_detail", other.person.code),
        "known_url": url("known_edit", other.person.pk),
        "remove_url": url("follow_remove", follow.pk),
        "approve_url": url("follow_approve", follow.pk),
        "level_url": url("follow_set_level", follow.pk),
        "block_url": url("person_block", other.pk),
        "together": other.pk in together,
        "follow_back_url": None if other.pk in i_follow_ids else url("follow_back", other.pk),
    }


def contact_row(contact, based: str = "") -> dict:
    return {
        **person(contact),
        "stays": contact.stay_count,
        "based": based,
        "linked": contact.linked_user.person.name if contact.linked_user_id else "",
        "add_stay_url": url("stay_create") + f"?person={contact.pk}",
        "url": url("person_detail", contact.code),
        "edit_url": url("contact_edit", contact.pk),
        "known_url": url("known_edit", contact.pk),
        "delete_url": url("contact_delete", contact.pk),
    }


def known_place_label(kp, *, short=False) -> str:
    place = kp.place
    if kp.scope == "country":
        return (
            "anywhere"
            if short
            else _("%(country)s (anywhere)") % {"country": countries.name(place.country)}
        )
    name = place.city or place.name
    return name if short or not place.country else f"{name}, {place.country}"


def known_place_dates(kp) -> str:
    """'from 1 Mar 2026', 'until 12 Jan 2027', or both; empty when always."""
    start, end = day(kp.from_date), day(kp.until_date)
    if start and end:
        return _("%(start)s to %(end)s") % {"start": start, "end": end}
    if start:
        return _("from %(start)s") % {"start": start}
    return _("until %(end)s") % {"end": end} if end else ""


def known_by_country(known_places) -> list:
    """[{country, people: [{name, where, url}]}], in the order given."""
    groups: dict[str, list] = {}
    for kp in known_places:
        country = countries.name(kp.place.country) if kp.place.country else _("Other")
        groups.setdefault(str(country), []).append(
            {
                "name": kp.known.person.name,
                "where": known_place_label(kp, short=True),
                "dates": known_place_dates(kp),
                "url": url("person_detail", kp.known.person.code),
            }
        )
    return [{"country": c, "people": people} for c, people in groups.items()]


def preview_row(row) -> dict:
    """One of the owner's stays as a follower sees it (travel.sharing.preview)."""
    level = row["level"]
    stay = row["stay"]
    return {
        "stay": stay_ref(stay),
        "level": level.name.lower() if level else None,
        "level_label": _(level.name.title()) if level else "",
        "shown": row["shown"],
        "full": bool(level) and level >= Level.FULL,
        "events": [e.title for e in row["events"]],
    }


def overlap_row(o) -> dict:
    """An overlap, with the friend's stay named only as far as `o.level` allows
    (`o.their_label` is set by the view)."""
    if o.kind == "near_dates":
        apart = timeuntil(o.end_date, o.start_date)
        when = _("%(start)s → %(end)s (%(time)s apart)") % {
            "start": day(o.start_date, "j M"),
            "end": day(o.end_date, "j M"),
            "time": apart,
        }
    else:
        when = format_dates(o.start_date, o.end_date)
    return {
        "id": o.pk,
        "kind": o.kind,
        "kind_label": overlaps.kind_text(o),
        "possible": o.possible,
        "new": o.is_new,
        "start": o.start_date.isoformat(),
        "month": day(o.start_date, "F Y"),
        "when": when,
        "distance": (_("%(distance_km)s km apart") % {"distance_km": o.distance_km})
        if o.distance_km
        else _("same place"),
        "mine": {**stay_ref(o.my_stay), "dates": dates(o.my_stay)},
        "theirs": {
            "label": o.their_label,
            "url": url("stay_detail", o.their_stay.code),
            "dates": dates(o.their_stay),
        },
    }


def together_row(o) -> dict:
    return {
        "id": o.pk,
        "person": person(o.their_stay.person),
        "label": o.their_label,
        "dates": format_dates(o.start_date, o.end_date),
    }


def known_trip(stay, matches, actions) -> dict:
    return {
        "stay": {**stay_ref(stay), "dates": dates(stay)},
        "matches": [known_match_row(m, actions) for m in matches],
    }


def _clock(text, zone: str = ""):
    """A time written as text, on the clock of its zone where that is known."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    try:
        at = datetime.fromisoformat(str(text or ""))
    except ValueError:
        return None
    try:
        return at.replace(tzinfo=ZoneInfo(zone)) if zone and at.tzinfo is None else at
    except (KeyError, ValueError):
        return at


def _times(start, end) -> str:
    """ "Sat 5 Feb 2028, 12:00 WET → 15:00 EST": each end on its own clock,
    with its zone's short name, as a booking's card has it."""
    from .dates import write
    from .language import current

    def one(at, fmt):
        return write(at, fmt + (" T" if at.tzinfo else ""))

    if start is None:
        return "?"
    out = one(start, "D j M Y, H:i")
    if end is not None:
        arrow = " ← " if current() == "ar" else " → "
        out += arrow + one(end, "H:i" if end.date() == start.date() else "D j M, H:i")
    return out


def _saved_when(kind: str, item) -> str:
    """When a saved stay, event or booking is, as its own page says it."""
    if kind == "booking":
        return _times(item.local_start, item.local_end)
    precision = getattr(item, "date_precision", "exact")
    return format_dates(item.start_date, item.end_date, precision)


def _draft_when(d: dict) -> str:
    """A draft's dates as a person reads them: a booking's times each on the
    clock where it happens, a date range for the rest."""
    from datetime import date

    fields = d["fields"]
    if d["kind"] == "booking":
        zone = str(fields.get("start_tz") or "")
        start = _clock(fields.get("starts_at"), zone)
        end = _clock(fields.get("ends_at"), str(fields.get("end_tz") or "") or zone)
        return _times(start, end)
    try:
        start = date.fromisoformat(str(d["start"]))
        end = date.fromisoformat(str(d["end"] or d["start"]))
    except ValueError:
        return f"{d['start'] or '?'} – {d['end'] or '?'}"
    return format_dates(start, end, fields.get("date_precision") or "exact")


def _draft_details(d: dict) -> list[dict]:
    """What else a draft would save, as label and value: who travels, the
    cost, each leg, the last day to cancel."""
    from datetime import datetime

    from .dates import write
    from .models import Person, Status, Stay

    fields, out = d["fields"], []

    def add(label, value):
        if value not in (None, "", []):
            out.append({"label": label, "value": str(value)})

    if d["kind"] == "booking":
        add(_("Reference"), fields.get("reference"))
        add(_("With"), fields.get("provider"))
        ids = [i for i in fields.get("people") or [] if str(i).isdigit()]
        names = dict(Person.objects.filter(pk__in=ids).values_list("pk", "name"))
        add(_("Travellers"), ", ".join(names[int(i)] for i in ids if int(i) in names))
        if fields.get("cost") not in (None, ""):
            add(_("Cost"), f"{fields['cost']} {fields.get('currency') or ''}".strip())
        if fields.get("refund") not in (None, ""):
            add(
                _("Refund if cancelled"),
                f"{fields['refund']} {fields.get('currency') or ''}".strip(),
            )
        for n, leg in enumerate(fields.get("legs") or [], start=1):
            if not isinstance(leg, dict):
                continue
            route = " → ".join(x for x in (leg.get("origin"), leg.get("destination")) if x)
            times = " – ".join(str(x)[-5:] for x in (leg.get("departs"), leg.get("arrives")) if x)
            add(_("Leg %(n)s") % {"n": n}, ", ".join(x for x in (route, times) if x))
        if fields.get("cancel_by"):
            try:
                by = write(datetime.fromisoformat(str(fields["cancel_by"])), "D j M Y, H:i")
            except ValueError:
                by = str(fields["cancel_by"])
            add(_("Cancel by"), by)
        add(_("Seat or room"), fields.get("seat"))
    else:
        ids = [i for i in fields.get("companions") or [] if str(i).isdigit()]
        names = Person.objects.filter(pk__in=ids).values_list("name", flat=True)
        add(_("With"), ", ".join(names))
        status = fields.get("status")
        add(_("Status"), "" if status == Status.CONFIRMED else _choice(Stay, "status", status))
    add(_("Notes"), fields.get("notes"))
    return out


def draft_row(d: dict) -> dict:
    """A draft (travel.drafts.as_dict) as the inbox shows it."""
    from . import services

    match, fields = d["match"], d["fields"]
    model = services.LOGGED[d["kind"]]
    saved = model.objects.filter(pk=match["id"]).first() if match else None
    zones = {"starts_at": str(fields.get("start_tz") or getattr(saved, "start_tz", "") or "")}
    zones["cancel_by"] = zones["starts_at"]
    zones["ends_at"] = (
        str(fields.get("end_tz") or getattr(saved, "end_tz", "") or "") or zones["starts_at"]
    )
    possible = [
        {"id": row["id"], "label": row["label"], "when": _saved_when(d["kind"], item)}
        for row in d.get("possible_matches") or []
        if (item := model.objects.filter(pk=row["id"]).first()) is not None
    ]
    problems = d["problems"] or {}
    return {
        "id": d["id"],
        "kind": d["kind"],
        "heading": d["title"] or d["place"] or _("Untitled"),
        "place": d["place"],
        "when": _draft_when(d),
        "details": _draft_details(d),
        "warnings": d.get("warnings") or [],
        "source": d["source"],
        "external_ref": d["external_ref"],
        "match": match
        and {
            "label": match["label"],
            "when": _saved_when(d["kind"], saved) if saved else "",
            "reason": _("same reference")
            if match["reason"] in ("external_ref", "reference", "reference_route")
            else _("chosen")
            if match["reason"] == "chosen"
            else _("same dates and place"),
            "changes": [
                {
                    "field": field,
                    "label": _field_label(model, field),
                    "old": _shown(_choice(model, field, pair[0]), zones.get(field, "")),
                    "new": _shown(_choice(model, field, pair[1]), zones.get(field, "")),
                }
                for field, pair in match["would_change"].items()
            ],
        },
        # Saved bookings this may be a change to: the page asks, where the
        # connector's wording of the same question would only puzzle.
        "possible": possible,
        "possible_why": next((r.get("why", "") for r in d.get("possible_matches") or []), ""),
        "problems": [
            m for key, msgs in problems.items() if not (key == "match" and possible) for m in msgs
        ],
        "confirm_url": url("draft_confirm", d["id"]),
        "discard_url": url("draft_discard", d["id"]),
    }


# Fields whose own label on the form says less than these do in a list of changes.
FIELD_LABELS = {
    "start_tz": _l("Time zone at the start"),
    "end_tz": _l("Time zone at the end"),
    "legs": _l("Parts of the journey"),
    "people": _l("Travellers"),
    "companions": _l("With"),
    "cancel_by": _l("Cancel by"),
    "refund": _l("Refund if cancelled"),
    "place": _l("Place"),
    "start_date": _l("First day"),
    "end_date": _l("Last day"),
}


def _field_label(model, field: str) -> str:
    """A field's name as the forms say it, not as the database does."""
    if field in FIELD_LABELS:
        return str(FIELD_LABELS[field])
    try:
        label = str(model._meta.get_field(field).verbose_name)
    except Exception:  # noqa: BLE001 - a key that is no field: say it as it is
        label = field.replace("_", " ")
    return label[:1].upper() + label[1:]


def _choice(model, field: str, value):
    """A value chosen from a list as the form says it; any other as it is."""
    try:
        said = dict(model._meta.get_field(field).flatchoices)
        return str(said.get(value, value)) if value else value
    except (FieldDoesNotExist, AttributeError, TypeError):  # no field, no list, or many values
        return value


def _shown(value, zone: str = "") -> str:
    """A changed value as a person reads it: times on the clock of their zone."""
    import re
    from datetime import date
    from zoneinfo import ZoneInfo

    from .dates import write

    if value in (None, "", []):
        return "–"
    text = str(value)
    if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        return write(date.fromisoformat(text), "D j M Y")
    if re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d", text):
        at = _clock(text)
        if at is not None:
            try:
                at = at.astimezone(ZoneInfo(zone)) if zone and at.tzinfo else at
            except (KeyError, ValueError):
                pass
            return write(at, "D j M Y, H:i" + (" T" if at.tzinfo else ""))
    return text
