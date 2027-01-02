"""Packing lists: everything that reads or changes one.

Every function takes the user first and looks only among their own lists, so a
list someone else made answers as one that isn't there. What a list is for (a
trip or a stay) is named only while the user may still open it."""

import re

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from . import access, group, switches
from .dates import short_date
from .models import Change, Stay, Trip
from .models_packing import PackingItem, PackingList
from .pages import url
from .services import NotFound, ServiceError

Group = PackingItem.Group
MAX_LISTS, MAX_ITEMS, MAX_QUANTITY = 200, 300, 999
MAX_NAME = PackingList._meta.get_field("name").max_length
MAX_ITEM_NAME = PackingItem._meta.get_field("name").max_length
# In the log of changes, which only its owner reads. Only what is deleted is logged.
LIST, ITEM = "packing", "pack_item"
LOGGED = (LIST, ITEM)
BASICS = "basics"  # in place of a list's code: start from the short starter list


class PackingError(ServiceError):
    def __init__(self, message):
        super().__init__(str(message), {"__all__": [str(message)]})


def basics() -> list[tuple[str, str]]:
    """The starter list, in the reader's language. Offered, never added by itself."""
    return [
        (_("T-shirts"), Group.CLOTHES),
        (_("Underwear"), Group.CLOTHES),
        (_("Socks"), Group.CLOTHES),
        (_("Something warm"), Group.CLOTHES),
        (_("Rain jacket"), Group.CLOTHES),
        (_("Toothbrush and toothpaste"), Group.TOILETRIES),
        (_("Sunscreen"), Group.TOILETRIES),
        (_("Passport or ID"), Group.DOCUMENTS),
        (_("Bank cards"), Group.DOCUMENTS),
        (_("Phone charger"), Group.ELECTRONICS),
        (_("Plug adapter"), Group.ELECTRONICS),
        (_("Water bottle"), Group.OTHER),
    ]


# --- What a list can be for ----------------------------------------------------


def trips_for(user):
    """The user's own trips and the group trips they are on. Never a pot."""
    on = group.my_trips(user).values("pk")
    return Trip.objects.filter(Q(owner=user) | Q(pk__in=on), pot=False).order_by("-pk")


def stays_for(user):
    return Stay.objects.filter(person__in=access.editable_people(user)).select_related("place")


def _target(user, trip=None, stay=None) -> dict:
    """{"trip", "stay"} as the list keeps them, from ids the user gave."""
    if trip and stay:
        raise PackingError(_("A list is for a trip or for a stay, not both."))
    found = {"trip": None, "stay": None}
    for key, pk, rows in (("trip", trip, trips_for), ("stay", stay, stays_for)):
        if pk:
            found[key] = rows(user).filter(pk=pk).first()
            if found[key] is None:
                raise NotFound(_("No such trip.") if key == "trip" else _("No such stay."))
    return found


def _trip_url(user, trip) -> str:
    return url("trip_detail" if trip.owner_id == user.pk else "group_trip", trip.code)


def _for(user, rows) -> dict:
    """What each list is for, by its id: two queries however many lists."""
    trips = trips_for(user).in_bulk({r.trip_id for r in rows if r.trip_id})
    stays = stays_for(user).in_bulk({r.stay_id for r in rows if r.stay_id})
    out = {}
    for r in rows:
        trip, stay = trips.get(r.trip_id), stays.get(r.stay_id)
        if trip:
            out[r.pk] = {
                "kind": "trip",
                "id": trip.pk,
                "label": trip.title,
                "url": _trip_url(user, trip),
            }
        elif stay:
            out[r.pk] = {
                "kind": "stay",
                "id": stay.pk,
                "label": stay.label,
                "url": url("stay_detail", stay.code),
            }
    return out


# --- Reading -------------------------------------------------------------------


def _mine(user):
    return PackingList.objects.filter(owner=user).annotate(
        total=Count("items"), packed=Count("items", filter=Q(items__packed=True))
    )


def get(user, code) -> PackingList:
    found = _mine(user).filter(code=str(code)).first()
    if found is None:
        raise NotFound(_("No such packing list."))
    return found


def heads(user, rows=None) -> list[dict]:
    """Lists with how far they are, without their items."""
    rows = list(_mine(user) if rows is None else rows)
    whats = _for(user, rows)
    return [
        {
            "code": r.code,
            "name": r.name,
            "template": r.template,
            "for": whats.get(r.pk),
            "items": r.total,
            "packed": r.packed,
            "made": short_date(timezone.localtime(r.created)),
            "url": url("packing_list", r.code),
        }
        for r in rows
    ]


def full(user, code) -> dict:
    found = get(user, code)
    return {**heads(user, [found])[0], "rows": [_row(i) for i in found.items.all()]}


def _row(item) -> dict:
    return {
        "id": item.pk,
        "name": item.name,
        "quantity": item.quantity,
        "group": item.group,
        "packed": item.packed,
    }


def card(user, trip=None, stay=None) -> dict:
    """The lists for one trip or stay, for that page."""
    rows = _mine(user).filter(template=False, **({"trip": trip} if trip else {"stay": stay}))
    return {
        "lists": heads(user, rows),
        "make": url("packing"),
        "for": f"trip:{trip.pk}" if trip else f"stay:{stay.pk}",
    }


def stays_behind(user, trip=None, stay=None) -> str:
    """For the page that asks before deleting a trip or stay: its lists aren't
    deleted with it. Nothing for who has no list for it, or has them switched off."""
    if not switches.on(user, "packing"):
        return ""
    for_it = {"trip": trip} if trip else {"stay": stay}
    count = PackingList.objects.filter(owner=user, template=False, **for_it).count()
    if not count:
        return ""
    return ngettext(
        "Its packing list stays, under Packing lists.",
        "Its packing lists stay, under Packing lists.",
        count,
    )


# --- Changing ------------------------------------------------------------------


def _name(value, most: int) -> str:
    name = " ".join(str(value or "").split())
    if not name:
        raise PackingError(_("Give it a name."))
    if len(name) > most:
        raise PackingError(
            _("That name is too long: use up to %(most)d characters.") % {"most": most}
        )
    return name


def _quantity(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 0
    if isinstance(value, bool) or not 0 < number <= MAX_QUANTITY:
        raise PackingError(_("Use a whole number from 1 to %(most)d.") % {"most": MAX_QUANTITY})
    return number


def _group(value) -> str:
    if value not in Group.values:
        raise PackingError(_("There is no such group."))
    return value


# "x3" at the end, after a space or as the whole line; "×3" also right after a word.
_TIMES = re.compile(r"^(?P<name>.*?)(?:(?:^|\s)[xX]|\s?×)(?P<gap>\s?)(?P<many>[-−+]?\d[\d.,٫٬]*)$")


def in_one_line(text) -> dict:
    """ "Socks x3" typed in one line: the name and how many. An amount that
    can't be one is refused, not made part of the name; "Paper 21 x 29.7" and
    "Lens X 1.5" are names."""
    text = " ".join(str(text or "").split())
    found = _TIMES.match(text)
    if not found:
        return {"name": text}
    name, many = found["name"].strip(), found["many"]
    if many.isdecimal() and 0 < int(many) <= MAX_QUANTITY:
        return {"name": name, "quantity": int(many)}
    size = re.search(r"(^|\s)[\d.,]+$", name)
    if found["gap"] and (size or "X" in text[len(name) :]):
        return {"name": text}
    return {"name": name, "quantity": many}


@transaction.atomic
def create(user, name="", *, trip=None, stay=None, start="", template=False) -> PackingList:
    """A new list. `start`: the code of a list of theirs to copy, unticked, or BASICS."""
    if PackingList.objects.filter(owner=user).count() >= MAX_LISTS:
        raise PackingError(_("That's the most lists you can have. Delete one first."))
    target = _target(user, trip, stay)
    source = get(user, start) if start and start != BASICS else None
    if not name:
        if target["trip"]:
            name = target["trip"].title
        elif target["stay"]:
            name = target["stay"].label
        elif source:
            name = source.name
        name = str(name)[:80]
    made = PackingList.objects.create(
        owner=user, name=_name(name, 80), template=bool(template), **target
    )
    if source:
        rows = [(i.name, i.quantity, i.group) for i in source.items.all()]
    else:
        rows = [(n, None, g) for n, g in basics()] if start == BASICS else []
    PackingItem.objects.bulk_create(
        PackingItem(packing_list=made, name=n, quantity=q, group=g) for n, q, g in rows
    )
    return made


def change(user, code, *, name=None, trip=None, stay=None, unlink=False) -> PackingList:
    found = get(user, code)
    if name is not None:
        found.name = _name(name, 80)
    if trip or stay or unlink:
        target = _target(user, trip, stay)
        found.trip, found.stay = target["trip"], target["stay"]
    found.save()
    return found


@transaction.atomic
def delete(user, code, channel: str = "web") -> str:
    found = get(user, code)
    before = {
        "name": found.name,
        "template": found.template,
        "trip": found.trip_id,
        "stay": found.stay_id,
        "code": found.code,
        "items": [{k: v for k, v in _row(i).items() if k != "id"} for i in found.items.all()],
    }
    _log(user, channel, LIST, found.pk, found.name, before)
    found.delete()
    return found.name


def _log(user, channel, kind, pk, label, before=None) -> Change:
    """Deleted, with what puts it back; or put back, without `before`."""
    return Change.objects.create(
        user=user,
        channel=channel[:80],
        action=Change.Action.DELETE if before else Change.Action.CREATE,
        kind=kind,
        item_id=pk,
        label=label[:300],
        before=before,
    )


def undo(user, change: Change, channel: str = "web") -> dict:
    """Put back a deleted list or item, for services.undo."""
    before = change.before
    if change.action != Change.Action.DELETE or not before:
        raise NotFound(_("No such change."))
    if change.kind == ITEM:
        [made] = add(user, before["list"], [before])
        if before["packed"]:
            tick(user, before["list"], [made.pk], True)
    else:
        target = {}
        for key, rows in (("trip", trips_for), ("stay", stays_for)):
            if before[key] and rows(user).filter(pk=before[key]).exists():
                target[key] = before[key]
        made = create(user, before["name"], template=before["template"], **target)
        PackingItem.objects.bulk_create(
            PackingItem(packing_list=made, **row) for row in before["items"]
        )
        if not PackingList.objects.filter(code=before["code"]).exists():
            made.code = before["code"]  # its old address, so links to it work again
            made.save(update_fields=["code"])
    _log(user, channel, change.kind, made.pk, change.label)
    return {"undone": change.action, "kind": change.kind, "id": made.pk}


def _touch(found) -> None:
    found.save(update_fields=["updated"])


@transaction.atomic
def add(user, code, rows: list[dict]) -> list[PackingItem]:
    """Items at the end of a list: [{"name", "quantity", "group"}]."""
    found = get(user, code)
    if found.total + len(rows) > MAX_ITEMS:
        raise PackingError(_("A list holds up to %(most)d things.") % {"most": MAX_ITEMS})
    made = [
        PackingItem.objects.create(
            packing_list=found,
            name=_name(r.get("name"), 120),
            quantity=_quantity(r.get("quantity")),
            group=_group(r.get("group") or Group.OTHER),
        )
        for r in rows
    ]
    _touch(found)
    return made


def _items(found, ids):
    """Items of this list by id; one that isn't on it stops the whole change."""
    ids = set(ids)
    rows = found.items.filter(pk__in=ids)
    if rows.count() != len(ids):
        raise NotFound(_("That isn't on this list any more."))
    return rows


@transaction.atomic
def tick(user, code, ids, packed: bool) -> None:
    found = get(user, code)
    if found.template:
        raise PackingError(_("Nothing is ticked on a template."))
    _items(found, ids).update(packed=packed)
    _touch(found)


@transaction.atomic
def untick_all(user, code) -> None:
    found = get(user, code)
    found.items.update(packed=False)
    _touch(found)


@transaction.atomic
def change_item(user, code, pk, given: dict) -> None:
    """Only what is in `given` changes."""
    found = get(user, code)
    item = _items(found, [pk]).get()
    if "name" in given:
        item.name = _name(given["name"], 120)
    if "quantity" in given:
        item.quantity = _quantity(given["quantity"])
    if "group" in given:
        item.group = _group(given["group"])
    item.save()
    _touch(found)


@transaction.atomic
def remove(user, code, ids, channel: str = "web") -> list[Change]:
    """Take items off a list. Returns what undoes each."""
    found = get(user, code)
    rows = _items(found, ids)
    logged = [
        _log(user, channel, ITEM, i.pk, f"{i.name} ({found.name})", {**_row(i), "list": found.code})
        for i in rows
    ]
    rows.delete()
    _touch(found)
    return logged


def export_for(user) -> list[dict]:
    whats = {h["code"]: h["for"] for h in heads(user)}
    return [
        {
            "name": found.name,
            "template": found.template,
            "for": whats[found.code]["label"] if whats[found.code] else "",
            "made": found.created,
            "items": [
                {"name": i.name, "quantity": i.quantity, "group": i.group, "packed": i.packed}
                for i in found.items.all()
            ],
        }
        for found in PackingList.objects.filter(owner=user).prefetch_related("items")
    ]
