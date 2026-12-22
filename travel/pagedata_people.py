"""Data for the People, Sharing, Overlaps and Drafts pages (see travel/pages.py).

Only what each page shows is sent: the browser can read everything in a
page's data, so anything a follower must not see is left out here.
"""

from django.utils.timesince import timeuntil
from django.utils.translation import gettext as _

from . import countries
from .access import Level
from .dates import format_dates
from .pagedata import dates, day, known_match_row, person, stay_ref
from .pages import url


def follow_row(follow, other, i_follow_ids) -> dict:
    """A follow from the viewer's side; `other` is the user at the far end."""
    return {
        "id": follow.pk,
        "person": person(other.person),
        "username": other.username,
        "level": follow.level,
        "level_name": follow.level_name,
        "known_url": url("known_edit", other.person.pk),
        "remove_url": url("follow_remove", follow.pk),
        "approve_url": url("follow_approve", follow.pk),
        "level_url": url("follow_set_level", follow.pk),
        "follow_back_url": None if other.pk in i_follow_ids else url("follow_back", other.pk),
    }


def contact_row(contact) -> dict:
    return {
        **person(contact),
        "stays": contact.stay_count,
        "add_stay_url": url("stay_create") + f"?person={contact.pk}",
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


def known_by_country(known_places) -> list:
    """[{country, people: [{name, where, url}]}], in the order given."""
    groups: dict[str, list] = {}
    for kp in known_places:
        groups.setdefault(kp.place.country or _("Other"), []).append(
            {
                "name": kp.known.person.name,
                "where": known_place_label(kp, short=True),
                "url": url("known_edit", kp.known.person_id),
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
        "kind_label": o.get_kind_display(),
        "possible": o.possible,
        "new": o.is_new,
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


def draft_row(d: dict) -> dict:
    """A draft (travel.drafts.as_dict) as the inbox shows it."""
    match = d["match"]
    return {
        "id": d["id"],
        "kind": d["kind"],
        "heading": d["title"] or d["place"] or _("Untitled"),
        "place": d["place"],
        "start": d["start"] or "?",
        "end": d["end"] or "?",
        "source": d["source"],
        "external_ref": d["external_ref"],
        "match": match
        and {
            "label": match["label"],
            "start": match["start"],
            "end": match["end"],
            "reason": _("same reference")
            if match["reason"] == "external_ref"
            else _("same dates and place"),
            "changes": [
                {"field": field, "old": _shown(pair[0]), "new": _shown(pair[1])}
                for field, pair in match["would_change"].items()
            ],
        },
        "problems": [m for msgs in (d["problems"] or {}).values() for m in msgs],
        "confirm_url": url("draft_confirm", d["id"]),
        "discard_url": url("draft_discard", d["id"]),
    }


def _shown(value) -> str:
    return "–" if value in (None, "", []) else str(value)
