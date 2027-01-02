"""Data for the group trip pages (frontend/src/app/pages/group), as plain
dicts. Everything here is for one viewer at their role: what they may see
and do is asked of travel.group, never worked out again here."""

from django.utils import timezone
from django.utils.translation import gettext as _

from . import (
    billing,
    forms_json,
    group,
    group_assistant,
    notify,
    packing,
    pagedata,
    said,
    services,
    switches,
)
from .dates import format_dates, write
from .language import amount
from .models import Stay
from .models_group import TripIdea, TripMember, TripMessage
from .pages import url

Role = TripMember.Role


def _name(user) -> str:
    return notify.display_name(user) if user else _("Someone who left")


def _person(user) -> dict | None:
    if user is None:
        return None
    return {"id": user.pk, "name": _name(user), "colour": user.person.colour}


def _words(message) -> str:
    """What someone wrote, or what the app noted for them in our language."""
    return said.show(message.body) if message.kind == "change" else message.body


def _when(moment) -> str:
    local = timezone.localtime(moment)
    today = timezone.localdate()
    if local.date() == today:
        return write(local, "H:i")
    return write(local, "j M, H:i" if local.year == today.year else "j M Y, H:i")


def part(member) -> str:
    """ "from 6 Mar", "until 10 Mar" or "6–10 Mar 2027" for someone joining
    part of the trip."""
    if member.join_start and member.join_end:
        return format_dates(member.join_start, member.join_end)
    if member.join_start:
        return _("from %(date)s") % {"date": pagedata.day(member.join_start, "j M")}
    if member.join_end:
        return _("until %(date)s") % {"date": pagedata.day(member.join_end, "j M")}
    return ""


def member_row(member, viewer, blocked=frozenset()) -> dict:
    user = member.user
    return {
        "id": member.pk,
        "user": user.pk,
        "name": _name(user),
        "colour": user.person.colour,
        "handle": user.get_username(),
        "role": member.role,
        "role_label": member.get_role_display(),
        "you": user.pk == viewer.pk,
        "part": part(member),
        "blocked": user.pk in blocked,
    }


def trip_dates(trip) -> str:
    start, end = group.span(trip)
    return f"{pagedata.day(start)} – {pagedata.day(end)}" if start else ""


def card(trip, user) -> dict:
    """A group trip on the Trips page."""
    people = list(group.joined(trip))
    me = next(m for m in people if m.user_id == user.pk)
    stops = [s.place.city or s.place.name for s in trip.stops.select_related("place")]
    return {
        "id": trip.pk,
        "title": trip.title,
        "url": url("group_trip", trip.code),
        "dates": trip_dates(trip),
        "places": stops,
        "role": me.role,
        "role_label": me.get_role_display(),
        "members": [{"name": _name(m.user), "colour": m.user.person.colour} for m in people],
        "unread": group.unread(user, trip),
    }


def invitation(member) -> dict:
    return {
        "trip": member.trip.title,
        "pot": member.trip.pot,
        "by": _name(member.invited_by) if member.invited_by_id else "",
        "role_label": member.get_role_display(),
        "url": url("group_join", member.token),
    }


def task_row(task, user, today) -> dict:
    return {
        "id": task.pk,
        "title": task.title,
        "notes": task.notes,
        "assignee": _person(task.assignee) if task.assignee_id else None,
        "mine": task.assignee_id == user.pk,
        "due": pagedata.day(task.due, "j M") if task.due else "",
        "overdue": bool(task.due and not task.done_at and task.due < today),
        "done": bool(task.done_at),
        "done_by": _name(task.done_by) if task.done_at and task.done_by_id else "",
        "url": url("group_task", task.trip.code, task.pk),
        "edit_url": (
            url("group_task_edit", task.trip.code, task.pk)
            if group.can_change_task(user, task)
            else None
        ),
    }


def todo_rows(user) -> list:
    """Open tasks given to the user on their group trips, for the To do page."""
    today = timezone.localdate()
    return [
        {
            "id": t.pk,
            "title": t.title,
            "trip": t.trip.title,
            "url": url("group_trip", t.trip.code) + "?tab=tasks",
            "page": url("group_task", t.trip.code, t.pk),
            "action": url("group_trip", t.trip.code),
            "due": pagedata.day(t.due, "j M") if t.due else "",
            "overdue": bool(t.due and t.due < today),
        }
        for t in group.tasks_for(user)
    ]


def _message(m, user, can_post, organiser, reported, here) -> dict:
    """`here` has everyone on it now, by id: "trip", or "pot" on a pot."""
    deleted = bool(m.deleted_at)
    is_message = m.kind == TripMessage.Kind.MESSAGE
    mine = m.author_id == user.pk
    return {
        "id": m.pk,
        "kind": m.kind,
        "author": _person(m.author),
        # Its words name Vee already.
        "vee": m.author_id is None and m.kind == "change" and m.body.startswith("Vee "),
        "mine": mine,
        "body": "" if deleted else _words(m),
        "deleted": deleted,
        "when": _when(m.created),
        "can_delete": is_message and not deleted and (mine or organiser),
        "can_report": is_message and not deleted and not mine and m.pk not in reported,
        "reported": m.pk in reported,
        "together": here.get(m.author_id, ""),
        "can_reply": is_message and can_post and m.parent_id is None,
        "replies": [],
        "ask": None,
    }


def booking_row(b, user) -> dict:
    """A shared booking as the group sees it: never its cost, link or notes."""
    data = services.shared_booking_dict(b)
    row = pagedata.booking_row(b, readonly=True)
    mine = b.owner_id == user.pk
    return {
        "id": b.pk,
        "kind": data["kind"],
        "icon": row["icon"],
        "title": data["title"],
        "provider": data["provider"] if data["provider"] != data["title"] else "",
        "reference": data["reference"],
        "when": row["when"],
        "seat": data["seat"],
        "by": _name(b.owner),
        "for": [_name(t.user) for t in b.travellers.all() if t.user_id],
        "mine": mine,
        "url": url("booking_detail", b.code),
        "edit_url": url("booking_edit", b.code) if mine else None,
    }


def page(request, trip, bound=None) -> dict:
    """Everything the group trip page shows. `bound` holds a form that was
    posted and didn't pass, under its name, so its errors show."""
    from .forms_group import IdeaForm, MessageForm, StopForm, TaskForm

    user = request.user
    bound = bound or {}
    me = group.membership(user, trip)
    organiser = me.role == Role.ORGANISER
    can_post = group.can_post(user, trip)
    blocked = group.blocked_ids(user)
    people = list(group.joined(trip))
    everyone = [m for m in people if m.role != Role.VIEWER]
    today = timezone.localdate()

    my_linked = {
        s.trip_stop_id: s
        for s in Stay.objects.filter(trip_stop__trip=trip, person__user=user).select_related(
            "place"
        )
    }
    stops = []
    for s in trip.stops.select_related("place", "added_by__person").prefetch_related("people"):
        s.trip = trip
        going = group.going(s, everyone)
        mine = my_linked.get(s.pk)
        stops.append(
            {
                "id": s.pk,
                "place": s.place.city or s.place.name,
                "where": str(s.place),
                "country": s.place.country,
                "lat": s.place.lat,
                "lng": s.place.lng,
                "dates": group.stop_dates(s),
                "rough": s.date_precision != "exact",
                "notes": s.notes,
                "going": [m.pk for m in going],
                "everyone": len(going) == len(everyone),
                "me_going": any(m.pk == me.pk for m in going),
                "by": _name(s.added_by) if s.added_by_id else "",
                "url": url("group_stop", trip.code, s.pk),
                "edit_url": (
                    url("group_stop_edit", trip.code, s.pk)
                    if group.can_change_stop(user, s)
                    else None
                ),
                "my_stay": (
                    {"label": mine.label, "url": url("stay_detail", mine.code)} if mine else None
                ),
                "has_dates": bool(s.start_date),
            }
        )

    tasks = []
    for t in trip.tasks.select_related("assignee__person", "done_by__person"):
        t.trip = trip
        tasks.append(task_row(t, user, today))

    ideas = []
    for i in group.ideas(trip):
        i.trip = trip
        is_open = i.status == TripIdea.Status.OPEN
        ideas.append(
            {
                "id": i.pk,
                "title": i.title,
                "notes": i.notes,
                "place": str(i.place) if i.place_id else "",
                "status": i.status,
                "status_label": i.get_status_display(),
                "votes": i.votes,
                "voted": user.pk in {v.pk for v in i.voters.all()},
                "by": _name(i.added_by) if i.added_by_id else "",
                "can_vote": can_post and is_open,
                "can_accept": organiser and is_open and bool(i.place_id),
                "can_drop": is_open and group.can_change_idea(user, i),
                "can_reopen": organiser and i.status == TripIdea.Status.DROPPED,
            }
        )

    top, replies = group.feed(user, trip)
    ids = [m.pk for m in top] + [r.pk for rs in replies.values() for r in rs]
    reported = set(
        user_reports(user).filter(message_id__in=ids).values_list("message_id", flat=True)
    )
    here = dict.fromkeys((m.user_id for m in people), "pot" if trip.pot else "trip")
    messages = []
    for m in top:
        row = _message(m, user, can_post, organiser, reported, here)
        row["replies"] = [
            _message(r, user, can_post, organiser, reported, here)
            for r in replies.get(m.pk, [])
            if not r.deleted_at
        ]
        messages.append(row)
    answers = [r for row in messages for r in row["replies"] if r["kind"] == TripMessage.Kind.BOT]
    hung = group_assistant.rows(user, trip, [r["id"] for r in answers])
    for r in answers:
        r["ask"] = hung.get(r["id"])

    lacking = group.missing(trip)
    budgets = group.budget_summary(trip)
    has_money = billing.has_feature(user, "money")
    mine_budget = ""
    if me.budget_amount is not None:
        mine_budget = f"{amount(me.budget_amount, 0)} {me.budget_currency}".strip()
    elif me.budget_level:
        mine_budget = me.get_budget_level_display()

    def form(name, cls):
        return forms_json.describe(bound.get(name) or cls(trip=trip))

    here = url("group_trip", trip.code)
    return {
        "trip": {
            "code": trip.code,
            "title": trip.title,
            "dates": trip_dates(trip),
            "private_url": url("trip_detail", trip.code) if trip.owner_id == user.pk else None,
        },
        "me": {
            "member": me.pk,
            "role": me.role,
            "role_label": me.get_role_display(),
            "can_post": can_post,
            "can_manage": organiser,
            "muted": me.muted,
        },
        "members": [member_row(m, user, blocked) for m in people],
        "invited": group.pending(trip).count(),
        "stops": stops,
        "my_stays": (
            [
                {"id": s.pk, "label": f"{s.label} · {pagedata.dates(s)}"}
                for s in group.my_stays(user)[:40]
            ]
            if can_post
            else []
        ),
        "tasks": tasks,
        "ideas": ideas,
        "bookings": {
            "shared": [booking_row(b, user) for b in group.shared_bookings(trip)],
            "mine": (
                [
                    {
                        "id": b.pk,
                        "label": b.label,
                        "when": pagedata.booking_row(b, readonly=True)["when"],
                    }
                    for b in group.shareable_bookings(user, trip)[:30]
                ]
                if can_post
                else []
            ),
            "no_transport": [_name(m.user) for m in lacking["transport"]],
            "no_bed": [_name(m.user) for m in lacking["bed"]],
            "add_url": url("booking_create") if has_money and can_post else None,
            "money_url": url("money") if has_money else None,
        },
        "budgets": {
            "shared": [{"name": _name(m.user), "text": text} for m, text in budgets["shared"]],
            "range": (
                {
                    "low": amount(budgets["range"]["low"], 0),
                    "typical": amount(budgets["range"]["typical"], 0),
                    "currency": budgets["range"]["currency"],
                    "count": budgets["range"]["count"],
                }
                if budgets["range"]
                else None
            ),
            "levels": budgets["levels"],
            "given": budgets["given"],
            "of": budgets["of"],
            "mine": mine_budget,
        },
        "feed": {
            "messages": messages,
            "unread": group.unread(user, trip),
            "assistant": group_assistant.for_page(user, trip),
        },
        "forms": (
            {
                "stop": form("stop", StopForm),
                "task": form("task", TaskForm),
                "idea": form("idea", IdeaForm),
                "msg": forms_json.describe(bound.get("msg") or MessageForm()),
            }
            if can_post
            else None
        ),
        # The viewer's own lists: nobody else on the trip is told of them.
        "packing": packing.card(user, trip=trip) if switches.on(user, "packing") else None,
        "urls": {
            "self": here,
            "people": url("group_people", trip.code),
            "me": url("group_me", trip.code),
            "costs": url("group_costs", trip.code),
        },
        "tab": bound_tab(request, bound),
    }


TABS = ("route", "tasks", "ideas", "bookings", "feed")
FORM_TABS = {"stop": "route", "task": "tasks", "idea": "ideas", "msg": "feed"}


def bound_tab(request, bound) -> str:
    for name in bound:
        return FORM_TABS.get(name, "route")
    tab = request.GET.get("tab", "")
    return tab if tab in TABS else "route"


def user_reports(user):
    from .models_group import MessageReport

    return MessageReport.objects.filter(reporter=user)


def people_page(request, trip, form=None) -> dict:
    user = request.user
    me = group.membership(user, trip)
    organiser = me.role == Role.ORGANISER
    blocked = group.blocked_ids(user)
    waiting = list(group.pending(trip))
    debts = []
    if trip.pot and trip.owner_id == user.pk:
        from . import views_costs

        debts = views_costs.open_debts(trip)  # named before the pot is ended
    return {
        "trip": {"code": trip.code, "title": trip.title, "pot": trip.pot, "debts": debts},
        "me": {
            "member": me.pk,
            "role": me.role,
            "can_manage": organiser,
            "owner": trip.owner_id == user.pk,
        },
        "members": [member_row(m, user, blocked) for m in group.joined(trip)],
        # Who is invited is the organiser's business; others see how many.
        "pending": (
            [
                {
                    "id": m.pk,
                    "name": _name(m.user)
                    if m.user_id
                    else (m.email or _("Whoever opens the link")),
                    "role_label": m.get_role_display(),
                    "by_email": not m.user_id and bool(m.email),
                    # The organiser can pass the link on themselves; it works once.
                    "link": None if m.user_id else group.join_url(m),
                }
                for m in waiting
            ]
            if organiser
            else None
        ),
        "pending_count": len(waiting),
        "room": group.MAX_MEMBERS - len(waiting) - group.joined(trip).count(),
        "max": group.MAX_MEMBERS,
        "form": forms_json.describe(form) if form is not None else None,
        "urls": {
            "trip": url("group_trip", trip.code),
            "me": url("group_me", trip.code),
            "self": url("group_people", trip.code),
        },
    }
