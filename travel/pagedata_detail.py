"""Data for the read-only page of one item: a booking, an event, a cost, a
step, a person, money lent, and what a group trip holds (travel/views_detail.py).

Each page is a title and a list of facts, in the order they help on the way.
A fact with nothing in it is left out, so an empty field never shows. Who may
open a page is decided in the view; what is in it is trimmed here to what that
person already sees elsewhere in the app.
"""

import re

from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import ngettext, pgettext

from . import (
    access,
    booking_files,
    costs,
    countries,
    given,
    group,
    handovers,
    money,
    notify,
    pots,
    receipts,
    vaccine_checks,
    visa_checks,
    work,
)
from . import pagedata_people as people_data
from .access import Level
from .dates import current, format_dates, write
from .models import Booking
from .pagedata import BOOKING_ICONS, amount, booking_row, dates, day
from .pages import url
from .starred import maps_search

WHEN = "D j M Y, H:i T"
PHONE = re.compile(r"^\+?[\d\s().-]{6,}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def fact(label, value, kind: str = "text", **more) -> dict | None:
    """One line of the page, or nothing when there is nothing to say."""
    return {"label": str(label), "kind": kind, "value": value, **more} if value else None


def where(label, value: str, town=None) -> dict | None:
    """An address, opening in maps. `town`: a place in the town it is in, said
    to maps as well where the address leaves the town out."""
    asked = [value]
    for part in (town.city, countries.name(town.country)) if town else ():
        if part and part.lower() not in ", ".join(asked).lower():
            asked.append(part)
    return fact(label, value, "map", url=maps_search(", ".join(asked)) if value else "")


def at(place) -> dict | None:
    """One of our places, opening in maps by its name."""
    if place is None:
        return None
    return where(_("Where"), str(place)) | {"url": where("", place.name, place)["url"]}


def links(label, items) -> dict | None:
    return fact(label, [i for i in items if i], "links")


def page(title: str, facts, *, back: dict, edit: str | None = None, **more) -> dict:
    return {
        "title": title,
        "kicker": "",
        "icon": "",
        "lede": "",
        "pills": [],
        "back": back,
        "edit": edit,
        "delete": None,
        "block": None,
        "actions": [],
        # Who else a link to this page opens for: nobody, or those who see the item anyway.
        "only_you": True,
        **more,
        "facts": [f for f in facts if f],
    }


# In Arabic a sum reads from the right, its number first, whatever stands around
# it: without this mark, a line holding only "20 EUR" is laid out from the left.
RTL_MARK = "\u200f"


def _rtl(text: str) -> str:
    return RTL_MARK + text if text and current() == "ar" else text


def _sum(value, currency: str) -> str:
    return _rtl(f"{amount(value, currency)} {currency}") if value is not None else ""


def _share(name, value, currency: str) -> str:
    """One person's part of a cost."""
    return _rtl(f"{name}: {_sum(value, currency)}")


def _trip_link(trip, user) -> dict:
    """A trip as a link; someone else's is a group trip the user is on."""
    name = "trip_detail" if trip.owner_id == user.pk else "group_trip"
    return {"label": trip.title, "url": url(name, trip.code)}


def _stay_link(stay, user) -> dict | None:
    """A stay the user may open, called what they may know it as."""
    level = access.level_for(user, stay)
    if level < Level.LOCATION:
        return None
    label = stay.label if level >= Level.DETAILS else stay.place.city or stay.place.name
    return {"label": label, "url": url("stay_detail", stay.code)}


# --- A booking -------------------------------------------------------------------

# What a booking's start and end are called, by kind; otherwise "Starts" and "Ends".
START = {"car": handovers.PICK_UP, "lodging": handovers.CHECK_IN}


def booking_ends(b) -> tuple:
    """What this kind of booking calls its start and its end."""
    if b.kind in Booking.TRANSPORT:
        return _("Departs"), _("Arrives")
    if b.kind in START:
        return handovers.LABELS[START[b.kind]], handovers.LABELS[handovers.ENDS[b.kind]]
    return _("Starts"), _("Ends")


def _booking_times(b) -> list:
    start, end = booking_ends(b)
    return [
        fact(start, write(b.local_start, WHEN)),
        fact(end, write(b.local_end, WHEN) if b.ends_at else ""),
    ]


def _booking_places(b, town) -> list:
    if b.kind in (*Booking.TRANSPORT, Booking.Kind.CAR):
        return [
            where(pgettext("place", "From"), b.origin),
            where(pgettext("place", "To"), b.destination),
        ]
    return [where(_("Where"), b.destination or b.origin, town)]


def booking(b, user, sight: str) -> dict:
    """`sight` is access.booking_sight: "owner", "follower" (Full on its stay)
    or "member" (shared with their group trip). Only the owner sees the cost,
    the phone number, who it is for, the file and the link, which often lets
    whoever holds it change the booking; a member of the group trip doesn't see
    the notes either."""
    owner, member = sight == access.OWNER, sight == access.MEMBER
    row = booking_row(b, readonly=not owner)
    facts = [
        *_booking_times(b),
        fact(_("Reference"), b.reference, "copy"),
        # A member of the group trip may not see the stay it is in.
        *_booking_places(b, b.stay.place if b.stay_id and not member else None),
        fact(
            _("Legs"),
            [f"{leg['route']} · {leg['when']}".strip(" ·") for leg in row["legs"]],
            "lines",
        )
        if not member
        else None,
        fact(_("Seat or room"), b.seat),
        fact(_("Booked with"), b.provider if b.provider != b.name else ""),
    ]
    if owner:
        facts += [
            fact(_("Phone"), b.phone, "phone"),
            fact(_("How many people"), str(b.party_size or "")),
            fact(_("Who it's for"), ", ".join(row["people"])),
            fact(_("Tickets and documents"), booking_files.shown(b), "documents"),
            fact(_("Free cancellation until"), row["cancel_by"]),
            fact(_("Refund if cancelled by then"), _sum(b.refund, b.currency)),
            fact(_("Cost"), _sum(b.cost, b.currency)),
            links(_("In your spending"), [expense_link(e) for e in b.expenses.all()]),
            fact(_("Where it comes from"), b.source),
        ]
    elif not member and b.stay_id:
        facts.append(fact(_("Tickets and documents"), booking_files.shown(b, user), "documents"))
    if member:
        facts += [
            fact(_("Booked by"), notify.display_name(b.owner)),
            fact(
                _("Who it's for"),
                ", ".join(notify.display_name(t.user) for t in b.travellers.all() if t.user_id)
                or _("Everyone"),
            ),
        ]
    else:
        facts += [
            fact(_("Arriving and leaving"), row["stay_times"], "lines"),
            fact(_("Website"), row["link"], "out"),
            fact(_("Notes"), b.notes, "prose"),
            links(
                _("Stay"),
                [_stay_link(b.stay, user) if b.stay_id else None],
            ),
        ]
    if b.trip_id and (owner or member):
        facts.append(links(_("Trip"), [_trip_link(b.trip, user)]))
    due, bookings = row["due"], {"label": _("Bookings"), "url": url("bookings")}
    if member:
        back = {"label": b.trip.title, "url": url("group_trip", b.trip.code) + "?tab=bookings"}
    elif b.stay_id:
        back = _stay_link(b.stay, user) or bookings
    elif b.trip_id:
        back = _trip_link(b.trip, user)
    else:
        back = bookings
    more = {}
    if owner:
        more = {
            "edit": url("booking_edit", b.code),
            "delete": {
                "url": url("booking_delete", b.code),
                "ask": _("Delete this booking?"),
                "next": back["url"],
            },
            "stay_checks": row["stay_checks"],
        }
        if b.cost is not None and not b.expenses.all():
            more["actions"] = [{"label": _("Track the cost"), "url": row["track_url"]}]
    return page(
        b.label,
        facts,
        back=back,
        kicker=b.get_kind_display(),
        icon=BOOKING_ICONS.get(b.kind, "•"),
        lede=due["text"] if due else "",
        only_you=owner and not b.stay_id and not b.shared_with_group,
        **more,
    )


# --- An event --------------------------------------------------------------------


SHOWN = 8  # followers named before the rest are a number


def _seen_by(viewers) -> list[str]:
    """Who an event opens for, by name, and who reads its notes too."""
    if not viewers:
        return [_("Only you")]
    names = [
        _("%(name)s, with your notes") % {"name": notify.display_name(f.follower)}
        if level >= Level.FULL
        else notify.display_name(f.follower)
        for f, level in viewers[:SHOWN]
    ]
    more = len(viewers) - len(names)
    if more:
        names.append(ngettext("and %(n)s more", "and %(n)s more", more) % {"n": more})
    return names


def event(e, user, level: Level) -> dict:
    owner = level == Level.OWNER
    stay = _stay_link(e.stay, user) if e.stay_id else None
    place = e.effective_place
    viewers = access.event_viewers(e) if owner else []
    back = stay or {"label": _("All stays"), "url": url("stay_list")}
    more = {}
    if owner or access.can_work(user, e):
        more = {
            "edit": url("event_edit", e.code),
            "delete": {
                "url": url("event_delete", e.code),
                "ask": _("Delete this event?"),
                "next": back["url"],
            },
        }
    return page(
        e.title,
        [
            fact(_("When"), dates(e)),
            at(place),
            fact(
                _("Who"),
                ", ".join([e.person.name, *(c.name for c in access.along(user, e))])
                if stay is None
                else e.person.name,
            ),
            fact(_("Website"), e.link, "out"),
            fact(_("Notes"), e.notes, "prose") if level >= Level.FULL else None,
            links(_("Stay"), [stay]),
            links(_("Trip"), [_trip_link(e.trip, user)]) if owner and e.trip_id else None,
            fact(_("Only me"), _("Hidden from everyone else, whoever sees the stay."))
            if owner and e.only_me
            else None,
            fact(_("Who sees this"), _seen_by(viewers), "lines") if owner else None,
        ],
        back=back,
        kicker=e.get_category_display(),
        only_you=owner and not viewers,
        **more,
    )


# --- A cost ----------------------------------------------------------------------


def expense_link(e) -> dict:
    return {"label": e.description, "url": url("expense_detail", e.code)}


def _split_lines(e) -> list[str]:
    split = money.split_of(e)
    if split is None or not e.actual:
        return []
    lost = {p.pk for p in e.lost_with.all()}
    settled = {p.pk for p in e.settled_with.all()}
    out = [_share(_("You"), split.mine, e.currency)]
    for p in e.split_with.all():
        line = _share(p.name, split.each[p.pk], e.currency)
        if p.pk in lost:
            line += f" ({_('won’t pay back')})"
        elif p.pk in settled:
            line += f" ({_('settled')})"
        out.append(line)
    if split.n_unnamed:
        out.append(
            _("%(count)s not named: %(amount)s each")
            % {"count": split.n_unnamed, "amount": _sum(split.unnamed, e.currency)}
        )
    return out


def expense(e, user) -> dict:
    expected, got, owed, _short = money.back_of(e)
    trip = e.trip or (e.stay.trip if e.stay_id else None)
    edit = url("expense_edit", e.code)
    back = {"label": _("Money"), "url": url("money") + f"?year={e.date.year}"}
    if e.bucket_id:
        back = {"label": e.bucket.name, "url": url("money") + f"?budget={e.bucket_id}"}
    elif trip:
        back = {"label": _("Money"), "url": url("money") + f"?trip={trip.pk}"}
    part_for_others = given.amount_of(e) if e.given and e.actual else None
    return page(
        e.description,
        [
            fact(_("Spent"), _sum(e.actual, e.currency), "big"),
            fact(_("Budget"), _sum(e.planned, e.currency)),
            fact(
                _("Card charged"),
                _sum(e.charged, e.charged_currency) if e.charged and e.charged_currency else "",
            ),
            fact(_("Date"), day(e.date, "D j M Y")),
            fact(
                _("It is for"),
                format_dates(e.covers_from, e.covers_to) if e.covers_from and e.covers_to else "",
            ),
            fact(_("Category"), e.own_category or e.get_category_display()),
            fact(_("Kept in"), e.bucket.name if e.bucket_id else ""),
            fact(_("Work for"), e.work_for if e.is_work else ""),
            fact(_("Of which for work"), _sum(e.work_part, e.currency) if e.is_work else ""),
            fact(_("Business purpose"), e.purpose),
            fact(_("Work trip or event"), e.work_event),
            fact(_("Who was there"), e.attendees),
            fact(_("Paid back to you"), e.get_claim_display() if e.claim else ""),
            fact(_("Paid back by"), work.payer(e) if e.claim else ""),
            fact(_("Paid back so far"), _sum(got, e.currency) if got else ""),
            fact(_("Still owed to you"), _sum(owed, e.currency) if owed else ""),
            fact(_("Paid back on"), day(e.back_date) if e.claim else ""),
            fact(_("Paid by"), e.paid_by.name if e.paid_by_id else ""),
            fact(_("Split"), _split_lines(e), "lines"),
            fact(
                _("For others"),
                f"{e.get_given_display()} · {_sum(part_for_others, e.currency)}"
                if part_for_others
                else e.get_given_display()
                if e.given
                else "",
            ),
            fact(
                _("Receipts"),
                [receipts.shown(r, url("expense_receipt", r.pk)) for r in e.receipts.all()],
                "receipts",
            ),
            fact(_("Notes"), e.notes, "prose"),
            links(
                _("Booking"),
                [{"label": e.booking.label, "url": url("booking_detail", e.booking.code)}]
                if e.booking_id
                else [],
            ),
            links(_("Stay"), [_stay_link(e.stay, user)] if e.stay_id else []),
            links(_("Trip"), [_trip_link(trip, user)] if trip else []),
        ],
        back=back,
        edit=edit,
        delete={
            "url": url("expense_delete", e.code),
            "ask": _("Delete this expense?"),
            "next": back["url"],
        },
        kicker=_("Expense"),
        pills=[_("Work")] if e.is_work else [],
    )


# --- Something to do --------------------------------------------------------------


def todo(f, user) -> dict:
    here, back = url("todo_detail", f.code), {"label": _("To do"), "url": url("todo")}

    def act(label, action):
        return {"label": label, "post": url("finding_action", f.pk, action), "next": here}

    actions = (
        [act(_("Done"), "done"), *([] if f.own else [act(_("Not relevant"), "dismiss")])]
        if f.state == f.State.OPEN
        else [act(_("Put back"), "reopen")]
    )
    visas = visa_checks.remarks(user, [f]).get(f.pk, {})
    mine = visas or vaccine_checks.remarks(user, [f]).get(f.pk, {})
    kept = (_("From your visas"), _("Visas"), "visas")
    if not visas:
        kept = (_("From your vaccinations"), _("Vaccinations"), "vaccines")
    if f.source == f.Source.RULES:
        # Nobody looked anything up: don't call it checked.
        origin = _("Worked out from your plan on %(day)s") % {"day": day(f.checked_at)}
    else:
        origin = _("%(source)s, checked %(day)s") % {
            "source": f.get_source_display(),
            "day": day(f.checked_at),
        }
    return page(
        mine.get("title") or f.title,
        [
            fact(_("By"), day(f.due, "D j M Y"), late=f.overdue and f.state == f.State.OPEN),
            fact(_("Your note") if f.own else _("Why"), f.detail, "prose"),
            fact(
                kept[0],
                [f"{r['name']}: {r['says']}" for r in mine.get("health", ())],
                "lines",
            ),
            links("", [{"label": kept[1], "url": url(kept[2])}] if mine else []),
            links(_("Stay"), [_stay_link(f.stay, user)] if f.stay_id else []),
            links(_("Trip"), [_trip_link(f.trip, user)] if f.trip_id else []),
            fact(
                _("Sources"),
                [
                    {"label": s.get("title") or s.get("url", ""), "url": s.get("url", "")}
                    for s in f.sources
                ],
                "sources",
            ),
            None if f.own else fact(_("Where it comes from"), origin),
        ],
        back=back,
        edit=url("todo_edit", f.pk) if f.own else None,
        delete={
            "url": url("todo_delete", f.pk),
            "ask": _("Delete this step?"),
            "next": back["url"],
        }
        if f.own
        else None,
        actions=actions,
        kicker=_("Your own step") if f.own else f.get_kind_display(),
        pills=[f.get_state_display()] if f.state != f.State.OPEN else [],
    )


# --- A person --------------------------------------------------------------------


def _reach(text: str) -> dict | None:
    kind = "phone" if PHONE.match(text) else "email" if EMAIL.match(text) else "prose"
    return fact(_("How to reach them"), text, kind)


def person(p, user, record, stays) -> dict:
    """The user's own page on a contact, or on someone they follow: what they
    noted, and the stays of theirs the user can see. Nobody else opens it."""
    contact = p.owner_id == user.pk
    based = []
    for kp in record.places.select_related("place") if record else []:
        more = " · ".join(x for x in (people_data.known_place_dates(kp), kp.note) if x)
        label = people_data.known_place_label(kp)
        based.append(f"{label} ({more})" if more else label)
    linked = p.linked_user.person.name if contact and p.linked_user_id else ""
    notes = [
        fact(_("Where they're based"), based, "lines"),
        *(
            [
                _reach(record.reach_out),
                fact(_("How you know them"), record.how_known),
                fact(_("Last met"), day(record.last_met, "M Y")),
                fact(
                    _("Could you stay with them?"),
                    record.get_can_host_display() if record.can_host else "",
                ),
                fact(_("Tags"), ", ".join(record.tag_list)),
                fact(_("Reminders"), _("None for them") if record.muted else ""),
            ]
            if record
            else []
        ),
    ]
    facts = [
        *notes,
        fact(_("Notes"), p.notes if contact else "", "prose"),
        fact(
            _("Nationalities"),
            ", ".join(str(countries.name(c)) for c in p.nationality_codes) if contact else "",
        ),
        fact(_("Has an account"), linked),
        links(
            _("Their stays"),
            [
                {
                    "label": s.label if s.level >= Level.DETAILS else s.place.city or s.place.name,
                    "url": url("stay_detail", s.code),
                    "note": dates(s),
                }
                for s in stays
            ],
        ),
    ]
    known = url("known_edit", p.pk)
    # On the contact's page, and on the page of the account it is linked to.
    record = p if contact else user.contacts.filter(linked_user=p.user_id).first()
    share = url("contact_share", record.pk) if record and record.linked_user_id else ""
    return page(
        p.name,
        facts,
        back={"label": _("People"), "url": url("people")},
        edit=url("contact_edit", p.pk) if contact else known,
        block=None
        if contact
        else {
            "url": url("person_block", p.user_id),
            "name": p.name,
            "together": group.together(user, p.user),
        },
        actions=[
            *([{"label": _("Share plans"), "url": share}] if share else []),
            *([{"label": _("Where they're based"), "url": known}] if contact else []),
            *(
                [{"label": _("+ Stay"), "url": url("stay_create") + f"?person={p.pk}"}]
                if contact
                else []
            ),
        ],
        delete=None,
        confirm_delete=url("contact_delete", p.pk) if contact else None,
        kicker=_("Your contact") if contact else _("You follow them"),
        colour=p.colour,
        empty=_("Nothing noted yet."),
    )


# --- Money lent ------------------------------------------------------------------


def loan(state) -> dict:
    x = state.loan
    return page(
        x.to,
        [
            fact(_("Still owed to you"), _sum(state.left, x.currency) if state.left else "", "big"),
            fact(_("Lent"), _sum(x.amount, x.currency)),
            fact(_("Day it was lent"), day(x.date, "D j M Y")),
            fact(
                _("Paid back"),
                [
                    " · ".join(v for v in (_sum(r.amount, x.currency), day(r.date), r.note) if v)
                    for r in x.repayments.all()
                ],
                "lines",
            ),
            fact(_("Note"), x.note, "prose"),
        ],
        back={"label": _("Money"), "url": url("money")},
        edit=url("loan_edit", x.pk),
        delete={
            "url": url("loan_edit", x.pk),
            "data": {"do": "remove"},
            "ask": _("Remove this loan and its repayments?"),
            "next": url("money"),
        },
        kicker=_("Money lent"),
        lede=_("Marked as not coming back.")
        if x.written_off
        else _("All of it is back.")
        if not state.left
        else "",
    )


# --- On a group trip --------------------------------------------------------------

REMOVE = {
    "stop": _l("Remove this stop for everyone?"),
    "task": _l("Remove this task for everyone?"),
}


def _group_page(trip, tab, title, facts, **more) -> dict:
    return page(
        title,
        facts,
        back={"label": trip.title, "url": url("group_trip", trip.code) + f"?tab={tab}"},
        only_you=False,
        **more,
    )


def _remove(trip, kind: str, item, ask) -> dict:
    """Taking a stop or a task off the trip, as its edit form does."""
    here = url("group_trip", trip.code)
    return {
        "url": here,
        "data": {"do": f"{kind}_delete", "id": item.pk},
        "ask": str(ask),
        "next": f"{here}?tab={'route' if kind == 'stop' else 'tasks'}",
    }


def group_stop(trip, s, user) -> dict:
    change = group.can_change_stop(user, s)
    going = group.going(s)
    everyone = len(going) == group.participants(trip).count()
    names = _("Everyone") if everyone else ", ".join(notify.display_name(m.user) for m in going)
    return _group_page(
        trip,
        "route",
        s.place.city or s.place.name,
        [
            fact(_("When"), group.stop_dates(s)),
            at(s.place),
            fact(_("Going"), names),
            fact(_("Notes"), s.notes, "prose"),
            fact(_("Added by"), notify.display_name(s.added_by) if s.added_by_id else ""),
        ],
        edit=url("group_stop_edit", trip.code, s.pk) if change else None,
        delete=_remove(trip, "stop", s, REMOVE["stop"]) if change else None,
        kicker=_("A stop on the trip"),
    )


def group_task(trip, x, user) -> dict:
    done, change = "", group.can_change_task(user, x)
    tick = {
        "label": _("Not done after all") if x.done_at else _("Done"),
        "post": url("group_trip", trip.code),
        "data": {"do": "task_done", "id": x.pk, "done": 0 if x.done_at else 1},
        "next": url("group_task", trip.code, x.pk),
    }
    if x.done_at:
        by = notify.display_name(x.done_by) if x.done_by_id else ""
        done = " · ".join(v for v in (day(x.done_at), by) if v)
    return _group_page(
        trip,
        "tasks",
        x.title,
        [
            fact(_("By"), day(x.due, "D j M Y")),
            fact(_("Who does it"), notify.display_name(x.assignee) if x.assignee_id else ""),
            fact(_("Done"), done),
            fact(_("Notes"), x.notes, "prose"),
        ],
        edit=url("group_task_edit", trip.code, x.pk) if change else None,
        delete=_remove(trip, "task", x, REMOVE["task"]) if change else None,
        actions=[tick] if group.can_post(user, trip) else [],
        kicker=_("A task for the trip"),
        pills=[_("Done")] if x.done_at else [],
        empty=_("Nobody has it yet, and no day is set."),
    )


def _in_pot(trip, cost) -> dict | None:
    """What a cost in another currency counts as in the pot's own."""
    if not trip.pot:
        return None
    if cost.currency == pots.currency(trip):
        return None
    counted = pots.count(trip, costs.costs(trip))
    value = counted.of(cost, cost.amount)
    said = _sum(value, counted.currency)
    if value is None:
        said = _("no rate yet")
    elif cost.pk in counted.rough:
        said = _("about %(amount)s") % {"amount": said}
    return fact(_("In the pot"), said)


def group_cost(trip, cost, user) -> dict:
    """A shared cost: all of it is there for everyone on the trip or in the pot."""
    known = costs.everyone(trip)

    def who(member_id) -> str:
        m = known[member_id]
        return _("You") if m.user_id == user.pk else costs.name(m)

    change = costs.can_change(user, cost)
    return page(
        cost.description or _("Payment"),
        [
            fact(_("Amount"), _sum(cost.amount, cost.currency), "big"),
            _in_pot(trip, cost),
            fact(
                _("Card charged"),
                _sum(cost.charged, cost.charged_currency)
                if cost.charged and cost.charged_currency
                else "",
            ),
            fact(_("Date"), day(cost.date, "D j M Y")),
            fact(_("Paid by"), who(cost.paid_by_id)),
            fact(
                _("Paid to") if cost.is_payment else _("Split"),
                [_share(who(s.member_id), s.amount, cost.currency) for s in cost.shares.all()],
                "lines",
            ),
            None
            if cost.is_payment
            else fact(_("Category"), cost.own_category or cost.get_category_display()),
            fact(_("Label"), cost.label.name if cost.label_id else ""),
            fact(
                _("Receipts"),
                [
                    costs.receipt_shown(r, url("group_receipt", trip.code, r.pk))
                    for r in cost.receipts.all()
                ],
                "receipts",
            ),
            fact(_("Notes"), cost.notes, "prose"),
        ],
        back={"label": trip.title, "url": url("group_costs", trip.code)},
        edit=url("group_cost_edit", trip.code, cost.pk) if change and not cost.is_payment else None,
        delete={
            "url": url("group_costs", trip.code),
            "data": {"do": "delete", "id": cost.pk},
            "ask": (
                _("Remove “%(what)s”? It can be put back.") if trip.pot else _("Delete “%(what)s”?")
            )
            % {"what": cost.description or _("Payment")},
            "next": url("group_costs", trip.code),
        }
        if change
        else None,
        kicker=_("Payment") if cost.is_payment else _("Shared cost"),
        only_you=False,
    )
