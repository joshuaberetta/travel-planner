"""Group trips (milestone H): who may do what, and the actions themselves.

Every rule about a group trip is here, and every view, page and connector
tool asks here. A trip is a group trip once `Trip.shared` is set; the people
on it are `TripMember` rows with status "joined".

    organiser  everything, including members, roles and other people's items.
               One: the trip's owner
    co_organiser  what the organiser can do, except what makes it the owner's
               trip: handing it over, ending it, and who is a co-organiser
    member     take part: route, tasks, ideas, votes, feed, own bookings
    viewer     read only (and their own settings: mute, block, report, leave)
    invited    nothing but the invitation itself, until they accept
    left       nothing
    stranger   nothing: the trip doesn't exist for them

Members never see the owner's private trip: its notes, stays, bookings that
aren't marked as shared, costs, expenses or budget lines. A shared booking
shows when, where and the reference, never the cost.
"""

import logging
import re
import statistics
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import ngettext

from . import billing, limits, notify, services, vee, wall
from .dates import precision_after
from .language import amount, speaking
from .mail import send_mail
from .models import Booking, Event, Expense, Follow, Place, Stay, Trip
from .models_budget import Budget
from .models_group import (
    MAX_MEMBERS,
    Block,
    MessageReport,
    TripIdea,
    TripMember,
    TripMessage,
    TripStop,
    TripTask,
    new_token,
)

log = logging.getLogger(__name__)

Role = TripMember.Role
Status = TripMember.Status
RUNS = (Role.ORGANISER, Role.CO_ORGANISER)  # who runs a trip or pot
TRANSPORT = (Booking.Kind.FLIGHT, Booking.Kind.TRAIN, Booking.Kind.BUS, Booking.Kind.CAR)

# What the "before you share" screen lists. The page shows exactly these.
MEMBERS_SEE = [
    _l("The trip's title"),
    _l("The route: the stops you add here, with their dates and notes"),
    _l("Tasks, ideas and votes, and the feed"),
    _l("Who is on the trip, and which stops each person joins"),
    _l("Bookings that someone marks as shared: when, where and the reference"),
    _l("A budget only if its owner shares it; otherwise just a range for the group"),
]
MEMBERS_NEVER_SEE = [
    _l("Your notes on this trip"),
    _l("Your own stays and events (unless a follower could see them anyway)"),
    _l("What anything cost, your expenses and your budget lines"),
    _l("Bookings you haven't marked as shared"),
    _l("Anything else in your account"),
]


_ONLY_OWNER = _l("Only the trip's organiser chooses the co-organisers.")


class GroupError(Exception):
    """An action that can't be done; the message is for the person."""


class Denied(GroupError):
    """Not allowed at this person's role."""


# --- Who may do what ---------------------------------------------------------


def membership(user, trip) -> TripMember | None:
    """The user's joined membership of a group trip, or None."""
    if not user.is_authenticated or not trip.shared:
        return None
    cache = trip.__dict__.setdefault("_memberships", {})
    if user.pk not in cache:
        cache[user.pk] = TripMember.objects.filter(
            trip=trip, user=user, status=Status.JOINED
        ).first()
    return cache[user.pk]


def _forget(trip):
    trip.__dict__.pop("_memberships", None)


def role(user, trip) -> str | None:
    """ "organiser", "co_organiser", "member", "viewer", or None for everyone else (invited
    but not joined, left, removed, strangers, and any trip that isn't shared)."""
    member = membership(user, trip)
    return member.role if member else None


def can_view(user, trip) -> bool:
    return role(user, trip) is not None


def can_post(user, trip) -> bool:
    """Take part: write in the feed, add tasks and ideas, vote, join stops,
    share own bookings."""
    return role(user, trip) in (*RUNS, Role.MEMBER)


def can_edit_route(user, trip) -> bool:
    """Add a stop. Changing or removing one: `can_change_stop`."""
    return can_post(user, trip)


def can_manage(user, trip) -> bool:
    """Members, roles and other people's items: the organiser and co-organisers."""
    return role(user, trip) in RUNS


def is_owner(user, trip) -> bool:
    """Hand over, end, choose co-organisers: the one whose trip it is."""
    return trip.owner_id == user.pk and role(user, trip) == Role.ORGANISER


def can_change_stop(user, stop) -> bool:
    """Whoever runs the trip, or the member who added it."""
    r = role(user, stop.trip)
    return r in RUNS or (r == Role.MEMBER and stop.added_by_id == user.pk)


def can_change_task(user, task) -> bool:
    """Edit or delete: whoever runs the trip, or the member who made it."""
    r = role(user, task.trip)
    return r in RUNS or (r == Role.MEMBER and task.created_by_id == user.pk)


def can_change_idea(user, idea) -> bool:
    r = role(user, idea.trip)
    return r in RUNS or (r == Role.MEMBER and idea.added_by_id == user.pk)


def can_delete_message(user, message) -> bool:
    """Your own message, or any message if you run the trip."""
    r = role(user, message.trip)
    if r is None or message.kind != TripMessage.Kind.MESSAGE:
        return False
    return r in RUNS or message.author_id == user.pk


def can_start(user, trip) -> bool:
    return (
        user.is_authenticated
        and trip.owner_id == user.pk
        and not trip.shared
        and billing.has_feature(user, "group_trips")
    )


def _need(ok: bool, message=None):
    if not ok:
        raise Denied(message or _("You can't do that on this trip."))


# --- Reading -----------------------------------------------------------------


def get_trip(user, code) -> Trip:
    """A group trip the user is on, or services.NotFound."""
    trip = Trip.objects.filter(shared=True, **services.by_ref(code)).first()
    if trip is None or not can_view(user, trip):
        raise services.NotFound(_("No such trip."))
    return trip


def joined(trip):
    return (
        TripMember.objects.filter(trip=trip, status=Status.JOINED)
        .select_related("user__person")
        .order_by("joined_at", "pk")
    )


def participants(trip):
    """Joined people who travel: organisers and members, not viewers."""
    return joined(trip).exclude(role=Role.VIEWER)


def pending(trip):
    return TripMember.objects.filter(trip=trip, status=Status.INVITED).select_related(
        "user__person"
    )


def my_trips(user):
    """Group trips the user is on, newest first."""
    return (
        Trip.objects.filter(
            shared=True, pot=False, members__user=user, members__status=Status.JOINED
        )
        .distinct()
        .order_by("-updated")
    )


def _sent_to(user) -> Q:
    """Invitations made for this account, or sent to an address they have
    confirmed is theirs."""
    from allauth.account.models import EmailAddress

    known = EmailAddress.objects.filter(user=user, verified=True).values_list("email", flat=True)
    mine = [e.lower() for e in known if e]
    return Q(user=user) | Q(user__isnull=True, email__in=mine)


def invitations(user):
    """Invitations waiting for this person. One from someone they blocked, or
    who blocked them, isn't there; nor one to such a person's trip."""
    apart = wall.unreachable_ids(user)
    return (
        TripMember.objects.filter(_sent_to(user), status=Status.INVITED, trip__shared=True)
        .filter(wall.side(user, "trip__owner"))
        .exclude(invited_by__in=apart)
        .exclude(trip__owner__in=apart)
        .select_related("trip", "invited_by__person")
        .order_by("-created")
    )


def blocked_by(user) -> set[int]:
    return set(Block.objects.filter(blocked=user).values_list("blocker_id", flat=True))


def blocked_ids(user) -> set[int]:
    return set(Block.objects.filter(blocker=user).values_list("blocked_id", flat=True))


def feed(user, trip, limit: int | None = 80):
    """(top-level messages, replies by parent id), newest last, without what
    people the user has blocked wrote."""
    _need(can_view(user, trip))
    hidden = blocked_ids(user)
    base = (
        TripMessage.objects.filter(trip=trip)
        .select_related("author__person")
        .exclude(kind=TripMessage.Kind.MESSAGE, author_id__in=hidden)
    )
    top = base.filter(parent__isnull=True).order_by("-created", "-pk")
    if limit:
        top = top[:limit]
    top = list(reversed(top))
    replies: dict[int, list] = {}
    for r in base.filter(parent_id__in=[m.pk for m in top]).order_by("created", "pk"):
        replies.setdefault(r.parent_id, []).append(r)
    # A deleted message with nothing under it has nothing left to show.
    top = [m for m in top if not m.deleted_at or replies.get(m.pk)]
    return top, replies


def unread(user, trip) -> int:
    member = membership(user, trip)
    if member is None:
        return 0
    qs = TripMessage.objects.filter(
        trip=trip, kind=TripMessage.Kind.MESSAGE, deleted_at__isnull=True
    ).exclude(author=user)
    hidden = blocked_ids(user)
    if hidden:
        qs = qs.exclude(author_id__in=hidden)
    if member.seen_at:
        qs = qs.filter(created__gt=member.seen_at)
    return qs.count()


def mark_seen(user, trip):
    TripMember.objects.filter(trip=trip, user=user, status=Status.JOINED).update(
        seen_at=timezone.now()
    )


def shared_bookings(trip):
    """Bookings that people still on the trip have shared with it."""
    users = joined(trip).values_list("user_id", flat=True)
    return (
        Booking.objects.filter(trip=trip, shared_with_group=True, owner_id__in=users)
        .select_related("owner__person")
        .prefetch_related("travellers")
        .order_by("starts_at", "pk")
    )


def missing(trip) -> dict:
    """Who has no transport and who has no bed among the shared bookings.
    A booking with nobody named is for everyone."""
    people = list(participants(trip))
    ids = {m.pk for m in people}
    have = {"transport": set(), "bed": set()}
    for b in shared_bookings(trip):
        key = "bed" if b.kind == Booking.Kind.LODGING else "transport"
        if b.kind != Booking.Kind.LODGING and b.kind not in TRANSPORT:
            continue
        named = {t.pk for t in b.travellers.all()} & ids
        have[key] |= named or ids
    return {key: [m for m in people if m.pk not in have[key]] for key in have}


def budget_summary(trip) -> dict:
    """What the group may know about budgets: the ones people chose to share,
    by name, and a range across everyone's that names nobody. The range is
    left out when it would give a private amount away (fewer than three
    amounts, unless all of them are shared anyway)."""
    people = list(participants(trip))
    out = {"shared": [], "range": None, "levels": None, "given": 0, "of": len(people)}
    for m in people:
        if m.budget_shared == TripMember.BudgetShared.AMOUNT and m.budget_amount is not None:
            out["shared"].append((m, f"{amount(m.budget_amount, 0)} {m.budget_currency}".strip()))
        elif m.budget_shared and m.budget_level:
            out["shared"].append((m, m.get_budget_level_display()))
    with_amount = [m for m in people if m.budget_amount is not None and m.budget_currency]
    out["given"] = len({m.pk for m in people if m.budget_amount is not None or m.budget_level})
    if with_amount:
        currencies = [m.budget_currency for m in with_amount]
        currency = max(set(currencies), key=currencies.count)
        rows = [m for m in with_amount if m.budget_currency == currency]
        all_open = all(m.budget_shared == TripMember.BudgetShared.AMOUNT for m in rows)
        if len(rows) >= 3 or all_open:
            values = sorted(m.budget_amount for m in rows)
            out["range"] = {
                "low": values[0],
                "typical": statistics.median_low(values),
                "currency": currency,
                "count": len(values),
            }
    with_level = [m for m in people if m.budget_level]
    if with_level and (len(with_level) >= 3 or all(m.budget_shared for m in with_level)):
        out["levels"] = {
            label: sum(1 for m in with_level if m.budget_level == value)
            for value, label in TripMember.BudgetLevel.choices
            if value
        }
    return out


def tasks_for(user):
    """Open tasks assigned to the user on group trips they are still on."""
    return (
        TripTask.objects.filter(
            assignee=user,
            done_at__isnull=True,
            trip__shared=True,
            trip__members__user=user,
            trip__members__status=Status.JOINED,
        )
        .select_related("trip")
        .distinct()
    )


def stop_dates(stop) -> str:
    from .dates import format_dates

    if not stop.start_date:
        return ""
    return format_dates(stop.start_date, stop.end_date or stop.start_date, stop.date_precision)


def span(trip):
    """(first day, last day) of the route, or (None, None)."""
    days = [d for s in trip.stops.all() for d in (s.start_date, s.end_date) if d]
    return (min(days), max(days)) if days else (None, None)


# --- Feed --------------------------------------------------------------------

MENTION = re.compile(r"(?<![\w@])@([\w.-]{2,40})")


_VEE = ContextVar("vee", default=False)


@contextmanager
def by_vee():
    """What is done meanwhile, Vee does for the person who asked."""
    token = _VEE.set(True)
    try:
        yield
    finally:
        _VEE.reset(token)


def note(trip, user, text: str) -> TripMessage:
    """A change note in the feed: "<name> <text>", or "Vee <text>"."""
    if _VEE.get():
        user, text = None, f"Vee {text}"
    return TripMessage.objects.create(
        trip=trip, author=user, kind=TripMessage.Kind.CHANGE, body=text[:4000]
    )


def handles(trip) -> dict:
    """What can follow an @ in this trip: each member's username, and their
    first name when only one member has it."""
    members = list(joined(trip))
    out = {m.user.get_username().lower(): m for m in members}
    firsts: dict[str, list] = {}
    for m in members:
        first = notify.display_name(m.user).split()[0].lower()
        firsts.setdefault(first, []).append(m)
    for first, who in firsts.items():
        if len(who) == 1:
            out.setdefault(first, who[0])
    return out


def post(user, trip, body: str, parent: TripMessage | None = None) -> TripMessage:
    _need(can_post(user, trip), _("View-only members can't write in the feed."))
    body = (body or "").strip()
    if not body:
        raise GroupError(_("Write something first."))
    if len(body) > 4000:
        raise GroupError(_("That's too long: 4,000 characters at most."))
    if parent is not None:
        if parent.trip_id != trip.pk or parent.kind != TripMessage.Kind.MESSAGE:
            raise GroupError(_("That message isn't in this trip."))
        parent = parent.parent or parent  # replies are one level deep
    message = TripMessage.objects.create(trip=trip, author=user, body=body, parent=parent)
    known = handles(trip)
    mentioned = {}
    for name in MENTION.findall(body):
        member = known.get(name.lower().rstrip(".-"))
        if member and member.user_id != user.pk:
            mentioned[member.user_id] = member
    if mentioned:
        message.mentions.set([m.user for m in mentioned.values()])
        for member in mentioned.values():
            _mention_email(member, message)
    _tell_of(message, mentioned)
    Trip.objects.filter(pk=trip.pk).update(updated=timezone.now())
    return message


def delete_message(user, message):
    _need(can_delete_message(user, message))
    if message.deleted_at:
        return
    message.body = ""
    message.deleted_at = timezone.now()
    message.deleted_by = user
    message.save(update_fields=["body", "deleted_at", "deleted_by"])
    message.mentions.clear()


def report(user, message, reason: str = ""):
    """Any joined member, viewers too, can report a message to the site."""
    _need(can_view(user, message.trip))
    if message.author_id == user.pk:
        raise GroupError(_("That's your own message. You can delete it instead."))
    MessageReport.objects.get_or_create(
        message=message, reporter=user, defaults={"reason": (reason or "")[:300]}
    )
    log.warning("Message %s on trip %s was reported", message.pk, message.trip_id)


@transaction.atomic
def block(user, other):
    """`user` stops seeing what `other` writes, on every trip, `other` can no
    longer invite or follow them, and neither sees the other's own plans any
    more. An invitation still open between the two is withdrawn. What is on a
    trip they share stays seen by everyone there. `other` isn't told."""
    from . import following, lists, partners

    if other.pk == user.pk:
        raise GroupError(_("You can't block yourself."))
    Block.objects.get_or_create(blocker=user, blocked=other)
    following.part(user, other)
    partners.part(user, other)
    lists.part(user, other)
    _withdraw(user, other)
    _withdraw(other, user)


def _withdraw(host, guest):
    """Take back the open invitations from one person, or to their trips and
    pots, to another, and what Vee wrote about them."""
    # Locked: one being accepted right now is either joined first, and stays,
    # or gone.
    rows = TripMember.objects.select_for_update(of=("self",)).filter(
        Q(invited_by=host) | Q(trip__owner=host), _sent_to(guest), status=Status.INVITED
    )
    for member in rows.select_related("trip"):
        path = reverse("travel:group_join", args=[member.token])
        vee.unsay(guest, path, limits.no_addresses(member.trip.title))
        member.delete()


def blocked_people(user):
    from django.contrib.auth import get_user_model

    blocked = get_user_model().objects.filter(blocked_by__blocker=user)
    return blocked.select_related("person").order_by("person__name")


def together_ids(user) -> set[int]:
    """Everyone on a group trip or in a pot with this user now."""
    trips = TripMember.objects.filter(user=user, status=Status.JOINED).values("trip_id")
    return set(
        TripMember.objects.filter(trip__in=trips, status=Status.JOINED, user__isnull=False)
        .exclude(user=user)
        .values_list("user_id", flat=True)
    )


def together(user, other) -> bool:
    return other.pk in together_ids(user)


def unblock(user, other):
    """A follow that the block ended doesn't come back."""
    Block.objects.filter(blocker=user, blocked=other).delete()


def set_muted(user, trip, muted: bool):
    _need(can_view(user, trip))
    TripMember.objects.filter(trip=trip, user=user, status=Status.JOINED).update(muted=muted)
    _forget(trip)


def trip_url(trip, tab: str = "") -> str:
    path = reverse("travel:group_trip", args=[trip.code])
    return notify.site_url(path + (f"?tab={tab}" if tab else ""))


def _email(to: str, subject: str, template: str, context: dict) -> bool:
    if not to:
        return False
    try:
        send_mail(
            settings.EMAIL_SUBJECT_PREFIX + subject,
            render_to_string(template, {"site": settings.SITE_NAME, **context}),
            None,
            [to],
        )
    except Exception:  # noqa: BLE001 - email trouble must not block the action
        # The subject holds people's names and trip titles: the template says enough.
        log.exception("Could not send a group email (%s)", template)
        return False
    return True


def _to_thread(user, trip, text: str, tab: str, once: str) -> None:
    """News from a trip as a message from Vee. The caller has set the language."""
    page = reverse("travel:group_trip", args=[trip.code]) + f"?tab={tab}"
    ref = f"group trip {trip.code}"
    vee.write(
        user, "group", text, links=[vee.link(trip.title, page, icon="case", ref=ref)], once=once
    )


def _hearers(trip, but=()):
    """Who hears of what is new on a trip: joined, and not muted."""
    return [m for m in joined(trip) if not m.muted and m.user_id not in but]


def _tell_of(message, mentioned) -> None:
    """The first message of a day on a trip is news to the others; what
    follows is there when they open it. What was written isn't repeated."""
    author = message.author_id
    deaf = set(Block.objects.filter(blocked=author).values_list("blocker_id", flat=True))
    name, trip = notify.display_name(message.author), message.trip
    for member in _hearers(trip, {author, *mentioned, *deaf}):
        with speaking(member.user):
            text = _("%(name)s wrote in %(title)s") % {"name": name, "title": trip.title}
            _to_thread(member.user, trip, text, "feed", f"feed {trip.pk} {timezone.localdate()}")


def tell_of_proposals(trip, proposals, may, but=()) -> None:
    """Vee proposed changes to a trip: news to who can approve one of them."""
    for member in _hearers(trip, but):
        mine = [p for p in proposals if can_post(member.user, trip) and may(member.user, p)]
        if not mine:
            continue
        with speaking(member.user):
            text = ngettext(
                "%(count)s change to %(title)s waits for a yes: %(what)s",
                "%(count)s changes to %(title)s wait for a yes. The first: %(what)s",
                len(mine),
            ) % {"count": len(mine), "title": trip.title, "what": mine[0].summary}
            _to_thread(member.user, trip, text, "feed", f"proposal {mine[0].pk}")


def _mention_email(member, message) -> bool:
    """Tell someone they were mentioned, unless they muted the trip or have
    blocked the writer."""
    if member.muted:
        return False
    if Block.objects.filter(blocker=member.user, blocked=message.author).exists():
        return False
    name = notify.display_name(message.author)
    with speaking(member.user):
        subject = _("%(name)s mentioned you in %(title)s") % {
            "name": name,
            "title": message.trip.title,
        }
        _to_thread(member.user, message.trip, subject, "feed", once=f"mention {message.pk}")
        return _email(
            member.user.email,
            subject,
            "travel/email/group_mention.txt",
            {
                "to": member.user,
                "name": name,
                "trip": message.trip,
                "body": message.body,
                "url": trip_url(message.trip, "feed"),
            },
        )


# --- Starting, inviting, joining, leaving -------------------------------------


@transaction.atomic
def start(user, trip, copy_stays: bool = True) -> Trip:
    """Turn the owner's private trip into a group trip. With `copy_stays`,
    the owner's own stays in the trip become the first stops (place and
    dates only) and stay linked to them."""
    if trip.owner_id != user.pk:
        raise Denied(_("Only the trip's owner can share it."))
    if trip.shared:
        return trip
    if not billing.has_feature(user, "group_trips"):
        raise Denied(_("Starting a group trip is part of Plus."))
    trip.shared = True
    trip.save(update_fields=["shared", "updated"])
    _forget(trip)
    me, _new = TripMember.objects.update_or_create(
        trip=trip,
        user=user,
        defaults={
            "role": Role.ORGANISER,
            "status": Status.JOINED,
            "joined_at": timezone.now(),
            "seen_at": timezone.now(),
        },
    )
    if copy_stays and not trip.stops.exists():
        stays = Stay.objects.filter(trip=trip, person__user=user).order_by("start_date", "pk")
        for position, stay in enumerate(stays):
            stop = TripStop.objects.create(
                trip=trip,
                place=stay.place,
                position=position,
                start_date=stay.start_date,
                end_date=stay.end_date,
                date_precision=stay.date_precision,
                added_by=user,
            )
            Stay.objects.filter(pk=stay.pk).update(trip_stop=stop)
    if not trip.messages.exists():
        note(trip, user, "started the group trip")
    return trip


@transaction.atomic
def stop_sharing(user, trip):
    """Make the trip private again. Members lose access at once; what was
    written stays stored, and comes back if the trip is shared again."""
    _need(is_owner(user, trip), _("Only the organiser can end a group trip."))
    _release_bookings(Booking.objects.filter(trip=trip).exclude(owner=user))
    Stay.objects.filter(trip_stop__trip=trip).exclude(person__user=user).update(trip_stop=None)
    trip.shared = False
    trip.save(update_fields=["shared", "updated"])
    _forget(trip)


def _release_bookings(bookings):
    for b in bookings:
        b.travellers.clear()
    bookings.update(trip=None, shared_with_group=False)


def _room(trip):
    used = TripMember.objects.filter(trip=trip).exclude(status=Status.LEFT).count()
    if used >= MAX_MEMBERS:
        raise GroupError(
            _("A group trip can have %(max)s people at most, invitations included.")
            % {"max": MAX_MEMBERS}
        )


def _known(user) -> set[int]:
    """Those they follow or who follow them (approved), and haven't blocked them."""
    approved = Follow.Status.APPROVED
    ids = set(
        Follow.objects.filter(follower=user, status=approved).values_list("followed_id", flat=True)
    ) | set(
        Follow.objects.filter(followed=user, status=approved).values_list("follower_id", flat=True)
    )
    return ids - blocked_by(user)


def knows_someone(user) -> bool:
    return bool(_known(user))


def invitable(user, trip):
    """People whoever runs the trip can pick: those they know (`_known`) who
    aren't already on the trip or invited, with no block between them and its owner."""
    from django.contrib.auth import get_user_model

    ids = _known(user) - set(
        TripMember.objects.filter(trip=trip, user__isnull=False)
        .exclude(status=Status.LEFT)
        .values_list("user_id", flat=True)
    )
    ids -= wall.unreachable_ids(trip.owner)
    return (
        get_user_model()
        .objects.filter(wall.side(user), pk__in=ids)
        .select_related("person")
        .order_by("username")
    )


def _check_role(value: str) -> str:
    if value not in (Role.MEMBER, Role.VIEWER):
        raise GroupError(_("Invite someone as a member or as view-only."))
    return value


@transaction.atomic
def invite_user(user, trip, target, as_role: str = Role.MEMBER) -> TripMember:
    _need(can_manage(user, trip), _("Only an organiser can invite people."))
    _check_role(as_role)
    if not invitable(user, trip).filter(pk=target.pk).exists():
        # The same answer whether they're a stranger, already here or have
        # blocked the organiser.
        raise GroupError(_("You can't invite that person."))
    _room(trip)
    member, _new = TripMember.objects.update_or_create(
        trip=trip,
        user=target,
        defaults={
            "role": as_role,
            "status": Status.INVITED,
            "invited_by": user,
            "token": new_token(),
            "joined_at": None,
        },
    )
    _invite_email(member, target.email)
    return member


@transaction.atomic
def invite_email(user, trip, email: str, as_role: str = Role.MEMBER) -> TripMember:
    _need(can_manage(user, trip), _("Only an organiser can invite people."))
    _check_role(as_role)
    email = (email or "").strip().lower()
    if not email:
        raise GroupError(_("Give an email address."))
    if wall.is_test(user) or wall.test_address(email):
        # A made-up account never writes to an address, which could be anyone's;
        # and nobody real invites a made-up one.
        raise GroupError(_("You can't invite that person."))
    _room(trip)
    if not limits.mail_allowed(user, email):
        raise GroupError(_("That's a lot of invitations for one day. Try again tomorrow."))
    member = TripMember.objects.filter(
        trip=trip, user__isnull=True, email__iexact=email, status=Status.INVITED
    ).first()
    if member is None:
        member = TripMember(trip=trip, email=email, status=Status.INVITED)
    member.role, member.invited_by, member.token = as_role, user, new_token()
    member.save()
    _invite_email(member, email)
    return member


@transaction.atomic
def invite_link(user, trip, as_role: str = Role.MEMBER) -> TripMember:
    """An invitation with no address: a link the organiser passes on
    themselves, in a chat or a message. It works once, like the emailed
    ones, and whoever opens it can make an account to join."""
    _need(can_manage(user, trip), _("Only an organiser can invite people."))
    _check_role(as_role)
    if wall.is_test(user):
        # Said on the page, not as a refusal: the person did nothing wrong.
        raise GroupError(_("A test account can't make a link for others to join."))
    _room(trip)
    return TripMember.objects.create(
        trip=trip, role=as_role, status=Status.INVITED, invited_by=user, token=new_token()
    )


SESSION_KEY = "travel_group_invite"


def open_invitation(token: str) -> TripMember | None:
    """An invitation someone who isn't signed in may look at: one sent to an
    address or passed on as a link, never one made for an existing account."""
    if not token:
        return None
    return (
        TripMember.objects.filter(
            wall.real("trip__owner"),  # a visitor is a real person
            token=token,
            status=Status.INVITED,
            trip__shared=True,
            user__isnull=True,
        )
        .select_related("trip", "invited_by__person")
        .first()
    )


def from_session(request) -> TripMember | None:
    """The invitation this visitor opened before signing up or in."""
    return open_invitation(request.session.get(SESSION_KEY, ""))


def join_url(member) -> str:
    return notify.site_url(reverse("travel:group_join", args=[member.token]))


def _invite_email(member, to: str) -> bool:
    # Names and titles are the inviter's words, sent to someone who didn't ask:
    # no web address in them becomes a link in the site's own email.
    name = limits.no_addresses(notify.display_name(member.invited_by))
    title = limits.no_addresses(member.trip.title)
    # By email alone, their language isn't known: the inviter's is the best guess.
    pot = member.trip.pot
    with speaking(member.user) if member.user_id else nullcontext():
        subject = (
            _("%(name)s invited you to share costs in %(title)s")
            if pot
            else _("%(name)s invited you to plan %(title)s")
        ) % {"name": name, "title": title}
        if member.user_id:
            page = reverse("travel:group_join", args=[member.token])
            vee.write(member.user, "people", subject, links=[vee.link(title, page, icon="case")])
        return _email(
            to,
            subject,
            "travel/email/pot_invite.txt" if pot else "travel/email/group_invite.txt",
            {
                "name": name,
                "trip": {"title": title},
                "role": member.get_role_display(),
                "view_only": member.role == Role.VIEWER,
                "url": join_url(member),
            },
        )


def find_invitation(user, token: str) -> TripMember | None:
    """The invitation behind a link, if this person may use it: it is still
    open, the trip is still shared, and it wasn't sent to someone else's
    account."""
    return _usable(user, TripMember.objects.all(), token)


def _usable(user, rows, token: str) -> TripMember | None:
    member = (
        rows.filter(token=token, status=Status.INVITED, trip__shared=True)
        .select_related("trip", "invited_by__person")
        .first()
    )
    if member is None or (member.user_id and member.user_id != user.pk):
        return None
    if not wall.same_side(user, member.trip.owner):
        return None  # a trip stays on one side of the wall
    if {member.invited_by_id, member.trip.owner_id} & wall.unreachable_ids(user):
        return None  # a block either way: as if it had been withdrawn
    return member


@transaction.atomic
def accept(user, member) -> TripMember:
    # Looked up again and locked: it may have been withdrawn since.
    rows = TripMember.objects.select_for_update(of=("self",))
    member = _usable(user, rows, member.token)
    if member is None:
        raise Denied(_("That invitation is no longer open."))
    trip = member.trip
    mine = TripMember.objects.filter(trip=trip, user=user).exclude(pk=member.pk).first()
    if mine is not None:
        if mine.status == Status.JOINED:
            member.delete()
            return mine
        # They were here before: keep that row (their messages hang off the
        # user, not the row) and drop the emailed one.
        mine.role, mine.invited_by = member.role, member.invited_by
        member.delete()
        member = mine
    member.user = user
    member.status = Status.JOINED
    member.joined_at = timezone.now()
    member.seen_at = timezone.now()
    member.token = new_token()  # the link works once
    member.save()
    _forget(trip)
    note(trip, user, "joined the trip")
    return member


def decline(user, member):
    if find_invitation(user, member.token) is None:
        raise Denied(_("That invitation is no longer open."))
    member.delete()


def cancel_invitation(user, member):
    _need(can_manage(user, member.trip))
    if member.status != Status.INVITED:
        raise GroupError(_("They have already joined."))
    member.delete()


def _take_out(member):
    """Someone leaves or is removed: their private things go with them."""
    trip, user = member.trip, member.user
    _release_bookings(Booking.objects.filter(trip=trip, owner=user))
    Stay.objects.filter(trip_stop__trip=trip, person__user=user).update(trip_stop=None)
    TripTask.objects.filter(trip=trip, assignee=user, done_at__isnull=True).update(assignee=None)
    for stop in member.stops.all():
        stop.people.remove(member)
    for b in member.bookings.all():
        b.travellers.remove(member)
    member.status = Status.LEFT
    # Their own budget for this trip goes with them.
    Budget.objects.filter(owner=user, trip=trip).delete()
    member.budget_amount = None
    member.budget_currency = member.budget_level = member.budget_shared = ""
    member.join_start = member.join_end = None
    member.token = new_token()
    member.save()
    _forget(trip)


@transaction.atomic
def leave(user, trip):
    member = membership(user, trip)
    _need(member is not None)
    if member.role == Role.ORGANISER and trip.owner_id == user.pk:
        raise GroupError(
            _("You organise this trip. Hand it over to someone first, or end the group trip.")
        )
    _take_out(member)
    note(trip, user, "left the trip")


@transaction.atomic
def remove(user, trip, member):
    _need(can_manage(user, trip), _("Only an organiser can remove people."))
    if member.trip_id != trip.pk or member.status != Status.JOINED:
        raise GroupError(_("They aren't on this trip."))
    if member.user_id == user.pk or member.user_id == trip.owner_id:
        raise GroupError(_("You can't remove the organiser."))
    _need(member.role != Role.CO_ORGANISER or is_owner(user, trip), _ONLY_OWNER)
    _take_out(member)
    note(trip, user, f"removed {notify.display_name(member.user)} from the trip")


@transaction.atomic
def set_role(user, trip, member, new_role: str):
    _need(can_manage(user, trip), _("Only an organiser can change roles."))
    if new_role != Role.CO_ORGANISER:
        _check_role(new_role)
    if member.trip_id != trip.pk or member.status == Status.LEFT:
        raise GroupError(_("They aren't on this trip."))
    if member.user_id == trip.owner_id:
        raise GroupError(_("To change the organiser, hand the trip over."))
    _need(Role.CO_ORGANISER not in (member.role, new_role) or is_owner(user, trip), _ONLY_OWNER)
    if new_role == member.role:
        return
    if new_role == Role.CO_ORGANISER and member.status != Status.JOINED:
        raise GroupError(_("Pick someone who has joined the trip."))
    member.role = new_role
    member.save(update_fields=["role"])
    _forget(trip)
    if new_role == Role.CO_ORGANISER:
        said = note(trip, user, f"made {notify.display_name(member.user)} a co-organiser")
        transaction.on_commit(lambda: _co_organiser_email(member, user, said))


def _co_organiser_email(member, by, said) -> None:
    """Tell them they run the trip too, and what that means."""
    trip = member.trip
    name = notify.display_name(by)
    with speaking(member.user):
        subject = _("%(name)s made you a co-organiser of %(title)s") % {
            "name": name,
            "title": trip.title,
        }
        if member.user_id in blocked_by(by):
            return  # the member list shows it
        _to_thread(member.user, trip, subject, "route", once=f"co-organiser {said.pk}")
        if member.muted:
            return
        _email(
            member.user.email,
            subject,
            "travel/email/group_co_organiser.txt",
            {"to": member.user, "name": name, "trip": trip, "url": trip_url(trip)},
        )


def heirs(trip, user):
    """Who a trip can pass to when its owner goes: co-organisers first, then
    whoever joined first."""
    rows = joined(trip).exclude(user=user).exclude(user__isnull=True)
    return sorted(rows, key=lambda m: m.role != Role.CO_ORGANISER)  # keeps their order


@transaction.atomic
def hand_over(user, trip, member):
    """Give the trip to another joined member: they become its organiser and
    owner. The old owner stays on as a member, and their private things
    (their stays, events, expenses and unshared bookings) leave the trip but
    stay in their own plan."""
    _need(is_owner(user, trip), _("Only the organiser can do that."))
    if member.trip_id != trip.pk or member.status != Status.JOINED or member.user_id == user.pk:
        raise GroupError(_("Pick someone who has joined the trip."))
    _pass_to(user, trip, member)
    note(trip, user, f"handed the trip over to {notify.display_name(member.user)}")


def _pass_to(user, trip, member):
    """The trip becomes the member's: the old owner's private things leave it."""
    Stay.objects.filter(trip=trip, person__user=user).update(trip=None)
    Stay.objects.filter(trip=trip, person__owner=user).update(trip=None)
    Event.objects.filter(trip=trip).filter(Q(person__user=user) | Q(person__owner=user)).update(
        trip=None
    )
    Expense.objects.filter(trip=trip, owner=user).update(trip=None)
    Booking.objects.filter(trip=trip, owner=user, shared_with_group=False).update(trip=None)
    trip.overrides.all().delete()  # the old owner's follower levels for this trip
    trip.owner = member.user
    trip.notes = ""  # the old owner's private notes don't travel
    trip.save(update_fields=["owner", "notes", "updated"])
    TripMember.objects.filter(trip=trip, user=user).update(role=Role.MEMBER)
    member.role = Role.ORGANISER
    member.save(update_fields=["role"])
    _forget(trip)


# --- Route -------------------------------------------------------------------


def _next_position(trip) -> int:
    last = trip.stops.order_by("-position").values_list("position", flat=True).first()
    return 0 if last is None else last + 1


@transaction.atomic
def add_stop(user, trip, place, start=None, end=None, precision="exact", notes="") -> TripStop:
    _need(can_edit_route(user, trip), _("View-only members can't change the route."))
    stop = TripStop.objects.create(
        trip=trip,
        place=place,
        position=_next_position(trip),
        start_date=start,
        end_date=end or start,
        date_precision=precision or "exact",
        notes=notes,
        added_by=user,
    )
    note(trip, user, f"added a stop: {place.city or place.name}")
    return stop


def save_stop(user, form) -> TripStop:
    """Save a valid forms_group.StopForm (new or edited)."""
    stop = form.instance
    new = stop.pk is None
    _need(can_edit_route(user, stop.trip) if new else can_change_stop(user, stop))
    with transaction.atomic():
        if new:
            stop.position = _next_position(stop.trip)
            stop.added_by = user
        stop = form.save()
        where = stop.place.city or stop.place.name
        note(stop.trip, user, f"added a stop: {where}" if new else f"changed the stop {where}")
    return stop


@transaction.atomic
def change_stop(user, stop, place=None, dates=None, notes=None) -> TripStop:
    """Change a stop's place, its dates (`dates` is start and end, or two
    Nones for "not known yet") or its notes. Whatever is None stays."""
    _need(can_change_stop(user, stop))
    if place is not None:
        stop.place = place
    if dates is not None:
        stop.start_date, stop.end_date = dates
        stop.date_precision = precision_after(stop.date_precision, *dates)
    if notes is not None:
        stop.notes = notes
    stop.save()
    note(stop.trip, user, f"changed the stop {stop.place.city or stop.place.name}")
    return stop


@transaction.atomic
def delete_stop(user, stop):
    _need(
        can_change_stop(user, stop), _("Only an organiser or whoever added a stop can remove it.")
    )
    where = stop.place.city or stop.place.name
    Stay.objects.filter(trip_stop=stop).update(trip_stop=None)
    trip = stop.trip
    stop.delete()
    note(trip, user, f"removed the stop {where}")


@transaction.atomic
def move_stop(user, stop, direction: str):
    """Move a stop one place "up" or "down" the route. Organiser only: it
    changes everyone's order."""
    _need(can_manage(user, stop.trip), _("Only an organiser can reorder the route."))
    stops = list(stop.trip.stops.all())
    i = next(n for n, s in enumerate(stops) if s.pk == stop.pk)
    j = i - 1 if direction == "up" else i + 1
    if not 0 <= j < len(stops):
        return
    stops[i], stops[j] = stops[j], stops[i]
    for position, s in enumerate(stops):
        if s.position != position:
            TripStop.objects.filter(pk=s.pk).update(position=position)


def going(stop, people=None) -> list:
    """The members going to a stop: those named, or every participant."""
    people = list(participants(stop.trip)) if people is None else people
    named = {m.pk for m in stop.people.all()}
    return [m for m in people if m.pk in named] if named else people


@transaction.atomic
def set_going(user, stop, is_going: bool):
    """Join a stop or sit it out. Only ever changes the person's own name."""
    trip = stop.trip
    _need(can_post(user, trip), _("View-only members don't join stops."))
    me = membership(user, trip)
    everyone = list(participants(trip))
    current = {m.pk for m in going(stop, everyone)}
    if is_going:
        current.add(me.pk)
    else:
        current.discard(me.pk)
        if not current:
            raise GroupError(_("Someone has to be going. Remove the stop instead."))
    if current == {m.pk for m in everyone}:
        stop.people.clear()  # nobody named means everyone
    else:
        stop.people.set(current)


def my_stays(user):
    """The user's own stays that could be their part of a stop."""
    since = timezone.localdate() - timedelta(days=30)
    return (
        Stay.objects.filter(person__user=user, end_date__gte=since)
        .select_related("place")
        .order_by("start_date")
    )


@transaction.atomic
def link_stay(user, stop, stay):
    """Say that one of the user's own stays is their part of this stop.
    `stay=None` unlinks theirs."""
    _need(can_post(user, stop.trip))
    Stay.objects.filter(trip_stop=stop, person__user=user).update(trip_stop=None)
    if stay is None:
        return
    if stay.person.user_id != user.pk:
        raise Denied(_("That isn't your stay."))
    Stay.objects.filter(pk=stay.pk).update(trip_stop=stop)


@transaction.atomic
def stay_from_stop(user, stop) -> Stay:
    """Make the user's own stay from a stop (same place and dates), linked to
    it, so their timeline shows their part. It is theirs alone: private until
    they change it, and edited like any other stay."""
    _need(can_post(user, stop.trip))
    if not stop.start_date:
        raise GroupError(_("This stop has no dates yet. Give it dates first."))
    if Stay.objects.filter(trip_stop=stop, person__user=user).exists():
        raise GroupError(_("You already have a stay for this stop."))
    data = services.with_model_defaults(
        Stay,
        {
            "person": user.person.pk,
            "place_id": stop.place_id,
            "start_date": stop.start_date,
            "end_date": stop.end_date or stop.start_date,
            "date_precision": stop.date_precision,
        },
    )
    stay = services.save_stay(user, data)
    Stay.objects.filter(pk=stay.pk).update(trip_stop=stop)
    return stay


# --- Tasks -------------------------------------------------------------------


def save_task(user, form) -> TripTask:
    """Save a valid forms_group.TaskForm (new or edited)."""
    task = form.instance
    new = task.pk is None
    _need(can_post(user, task.trip) if new else can_change_task(user, task))
    if new:
        task.created_by = user
    task = form.save()
    if new:
        whose = task.assignee or (user if _VEE.get() else None)
        who = f" for {notify.display_name(whose)}" if whose else ""
        note(task.trip, user, f"added a task{who}: {task.title}")
    return task


def toggle_task(user, task, done: bool):
    """Any organiser or member can tick a task off, or undo that."""
    _need(can_post(user, task.trip), _("View-only members can't tick tasks."))
    if done == bool(task.done_at):
        return
    task.done_at = timezone.now() if done else None
    task.done_by = user if done else None
    task.save(update_fields=["done_at", "done_by"])
    if done:
        note(task.trip, user, f"finished: {task.title}")


def delete_task(user, task):
    _need(
        can_change_task(user, task), _("Only an organiser or whoever added a task can delete it.")
    )
    task.delete()


# --- Ideas and votes ---------------------------------------------------------


def save_idea(user, form) -> TripIdea:
    idea = form.instance
    _need(can_post(user, idea.trip), _("View-only members can't suggest ideas."))
    idea.added_by = user
    with transaction.atomic():
        idea = form.save()
        idea.voters.add(user)  # you back your own idea
        note(idea.trip, user, f"suggested: {idea.title}")
    return idea


def vote(user, idea, on: bool):
    _need(can_post(user, idea.trip), _("View-only members can't vote."))
    if idea.status != TripIdea.Status.OPEN:
        raise GroupError(_("Voting on that idea is closed."))
    (idea.voters.add if on else idea.voters.remove)(user)


@transaction.atomic
def accept_idea(user, idea) -> TripStop:
    """The organiser turns an idea with a place into a stop."""
    _need(can_manage(user, idea.trip), _("Only an organiser can add an idea to the route."))
    if idea.status != TripIdea.Status.OPEN:
        raise GroupError(_("That idea is already decided."))
    if idea.place_id is None:
        raise GroupError(_("That idea has no place. Add the stop by hand."))
    stop = TripStop.objects.create(
        trip=idea.trip,
        place=idea.place,
        position=_next_position(idea.trip),
        notes=idea.notes,
        added_by=user,
    )
    idea.status = TripIdea.Status.ACCEPTED
    idea.save(update_fields=["status"])
    note(idea.trip, user, f"added “{idea.title}” to the route")
    return stop


def drop_idea(user, idea):
    """The organiser drops any idea; a member can withdraw their own."""
    _need(can_change_idea(user, idea), _("Only an organiser can drop someone else's idea."))
    if idea.status == TripIdea.Status.ACCEPTED:
        raise GroupError(_("That idea is already on the route."))
    idea.status = TripIdea.Status.DROPPED
    idea.save(update_fields=["status"])


def reopen_idea(user, idea):
    _need(can_manage(user, idea.trip))
    if idea.status == TripIdea.Status.DROPPED:
        idea.status = TripIdea.Status.OPEN
        idea.save(update_fields=["status"])


def ideas(trip):
    return (
        TripIdea.objects.filter(trip=trip)
        .select_related("place", "added_by__person")
        .prefetch_related("voters")
        .annotate(votes=Count("voters"))
        .order_by("-votes", "created")
    )


# --- Bookings and budgets ----------------------------------------------------


def shareable_bookings(user, trip):
    """The user's own bookings they could show the group: not yet in another
    trip, and not long past."""
    since = timezone.now() - timedelta(days=2)
    return (
        Booking.objects.filter(owner=user, starts_at__gte=since)
        .filter(Q(trip__isnull=True) | Q(trip=trip))
        .exclude(trip=trip, shared_with_group=True)
        .order_by("starts_at")
    )


@transaction.atomic
def share_booking(user, trip, booking, member_ids=()):
    """Show one of the user's own bookings to the group, and say who it is
    for (nobody named: everyone). Members see when, where and the reference;
    the cost stays with its owner."""
    _need(can_post(user, trip), _("View-only members can't share bookings."))
    if booking.owner_id != user.pk:
        raise Denied(_("That isn't your booking."))
    if booking.trip_id not in (None, trip.pk):
        raise GroupError(
            _("That booking is in another trip of yours. Take it out of that one first.")
        )
    who = list(participants(trip).filter(pk__in=[int(i) for i in member_ids]))
    Booking.objects.filter(pk=booking.pk).update(trip=trip, shared_with_group=True)
    booking.travellers.set(who)
    note(trip, user, f"shared a booking: {booking.label}")


@transaction.atomic
def unshare_booking(user, trip, booking):
    """Its owner hides a booking from the group again. It stays theirs."""
    if booking.owner_id != user.pk or booking.trip_id != trip.pk:
        raise Denied(_("That isn't your booking."))
    _need(can_view(user, trip))
    booking.travellers.clear()
    keep = trip if trip.owner_id == user.pk else None
    Booking.objects.filter(pk=booking.pk).update(shared_with_group=False, trip=keep)


def clean_booking_sharing(booking):
    """After a booking is saved from the booking form: sharing only means
    something on a group trip its owner is on, and travellers must be people
    on that trip."""
    trip = booking.trip
    ok = trip is not None and trip.shared and can_post(booking.owner, trip)
    if not ok:
        if booking.shared_with_group or booking.travellers.exists():
            Booking.objects.filter(pk=booking.pk).update(shared_with_group=False)
            booking.travellers.clear()
        if trip is not None and trip.owner_id != booking.owner_id:
            Booking.objects.filter(pk=booking.pk).update(trip=None)
        return
    allowed = set(participants(trip).values_list("pk", flat=True))
    for member in booking.travellers.all():
        if member.pk not in allowed:
            booking.travellers.remove(member)


# --- Export, connector, demo -------------------------------------------------


def export_for(user) -> dict:
    """The user's part of group trips, for the account export: where they
    are or were a member (with their own budget and settings), and what they
    wrote, were given to do, suggested and voted for. Other people's
    messages are theirs, and aren't included."""

    def when(value):
        return value.isoformat() if value else None

    memberships = TripMember.objects.filter(user=user).select_related("trip")
    return {
        "memberships": [
            {
                "trip": m.trip.title,
                "role": m.role,
                "status": m.status,
                "invited": when(m.created),
                "joined": when(m.joined_at),
                "join_start": when(m.join_start),
                "join_end": when(m.join_end),
                "budget_amount": str(m.budget_amount) if m.budget_amount is not None else None,
                "budget_currency": m.budget_currency,
                "budget_level": m.budget_level,
                "budget_shared": m.budget_shared,
                "muted": m.muted,
                "assistant_ok": m.assistant_ok,
            }
            for m in memberships
        ],
        "messages": [
            {
                "trip": m.trip.title,
                "kind": m.kind,
                "body": m.body,
                "reply_to": m.parent_id,
                "id": m.pk,
                "written": when(m.created),
                "deleted": when(m.deleted_at),
            }
            for m in TripMessage.objects.filter(author=user).select_related("trip")
        ],
        "tasks": [
            {
                "trip": t.trip.title,
                "title": t.title,
                "notes": t.notes,
                "due": when(t.due),
                "done": when(t.done_at),
                "assigned_to_me": t.assignee_id == user.pk,
                "added_by_me": t.created_by_id == user.pk,
            }
            for t in TripTask.objects.filter(Q(assignee=user) | Q(created_by=user))
            .select_related("trip")
            .distinct()
        ],
        "ideas": [
            {
                "trip": i.trip.title,
                "title": i.title,
                "notes": i.notes,
                "place": str(i.place) if i.place_id else "",
                "status": i.status,
                "suggested_by_me": i.added_by_id == user.pk,
                "voted_for": user.pk in {v.pk for v in i.voters.all()},
            }
            for i in TripIdea.objects.filter(Q(added_by=user) | Q(voters=user))
            .select_related("trip", "place")
            .prefetch_related("voters")
            .distinct()
        ],
        "stops_added": [
            {"trip": s.trip.title, "place": str(s.place), "notes": s.notes}
            for s in TripStop.objects.filter(added_by=user).select_related("trip", "place")
        ],
        "blocked": [
            b.blocked.get_username()
            for b in Block.objects.filter(blocker=user).select_related("blocked")
        ],
        "reports_made": [
            {"message": r.message_id, "reason": r.reason, "made": when(r.created)}
            for r in MessageReport.objects.filter(reporter=user)
        ],
    }


def trip_dict(user, trip) -> dict:
    """A group trip as the user may see it, for the connector. Costs never
    appear; budgets only where their owner shared them."""
    me = membership(user, trip)
    _need(me is not None)
    people = list(joined(trip))
    everyone = [m for m in people if m.role != Role.VIEWER]
    top, replies = feed(user, trip, limit=30)

    def name(u):
        return notify.display_name(u) if u else ""

    budgets = budget_summary(trip)
    lacking = missing(trip)
    return {
        "code": trip.code,
        "title": trip.title,
        "url": trip_url(trip),
        "your_role": me.role,
        "members": [
            {
                "name": name(m.user),
                "role": m.role,
                "you": m.user_id == user.pk,
                "from": m.join_start.isoformat() if m.join_start else None,
                "until": m.join_end.isoformat() if m.join_end else None,
            }
            for m in people
        ],
        "invited": pending(trip).count() if me.role in RUNS else None,
        "route": [
            {
                "id": s.pk,
                "place": str(s.place),
                "dates": stop_dates(s),
                "start": s.start_date.isoformat() if s.start_date else None,
                "end": s.end_date.isoformat() if s.end_date else None,
                "notes": s.notes,
                "going": [name(m.user) for m in going(s, everyone)],
                "url": reverse("travel:group_stop", args=[trip.code, s.pk]),
            }
            for s in trip.stops.select_related("place").prefetch_related("people")
        ],
        "tasks": [
            {
                "id": t.pk,
                "title": t.title,
                "notes": t.notes,
                "assignee": name(t.assignee),
                "yours": t.assignee_id == user.pk,
                "due": t.due.isoformat() if t.due else None,
                "done": bool(t.done_at),
                "url": reverse("travel:group_task", args=[trip.code, t.pk]),
            }
            for t in trip.tasks.select_related("assignee__person")
        ],
        "ideas": [
            {
                "id": i.pk,
                "title": i.title,
                "notes": i.notes,
                "place": str(i.place) if i.place_id else "",
                "status": i.status,
                "votes": i.votes,
                "by": name(i.added_by),
            }
            for i in ideas(trip)
        ],
        "shared_bookings": [
            {
                **services.shared_booking_dict(b),
                "booked_by": name(b.owner),
                "for": [name(t.user) for t in b.travellers.all()] or "everyone",
            }
            for b in shared_bookings(trip)
        ],
        "no_transport_yet": [name(m.user) for m in lacking["transport"]],
        "no_bed_yet": [name(m.user) for m in lacking["bed"]],
        "budgets_shared": [{"name": name(m.user), "budget": text} for m, text in budgets["shared"]],
        "budget_range": (
            {
                "comfortable_for_everyone": str(budgets["range"]["low"]),
                "typical": str(budgets["range"]["typical"]),
                "currency": budgets["range"]["currency"],
            }
            if budgets["range"]
            else None
        ),
        "recent_feed": [
            {
                "id": m.pk,
                "by": name(m.author),
                "kind": m.kind,
                "text": "" if m.deleted_at else m.body,
                "at": m.created.isoformat(),
                "replies": [
                    {"by": name(r.author), "text": r.body, "at": r.created.isoformat()}
                    for r in replies.get(m.pk, [])
                    if not r.deleted_at
                ],
            }
            for m in top
        ],
    }


DEMO_TITLE = "Morocco in March"


def seed_demo(organiser="maya", others=("ines", "tomas")):
    """A group trip for the demo data: `organiser` plans Morocco with
    `others` (usernames). Safe to run twice. Returns the trip, or None when
    the organiser doesn't exist."""
    from datetime import date

    from django.contrib.auth import get_user_model

    users = get_user_model().objects
    owner = users.filter(username=organiser).first()
    if owner is None:
        return None
    trip = Trip.objects.filter(owner=owner, title=DEMO_TITLE).first()
    if trip is not None and trip.shared:
        return trip
    trip = trip or Trip.objects.create(owner=owner, title=DEMO_TITLE)
    trip.shared = True
    trip.save()
    now = timezone.now()
    year = timezone.localdate().year + 1
    TripMember.objects.update_or_create(
        trip=trip,
        user=owner,
        defaults={"role": Role.ORGANISER, "status": Status.JOINED, "joined_at": now},
    )
    friends = []
    for n, username in enumerate(others):
        friend = users.filter(username=username).first()
        if friend is None:
            continue
        friends.append(friend)
        TripMember.objects.update_or_create(
            trip=trip,
            user=friend,
            defaults={
                "role": Role.MEMBER,
                "status": Status.JOINED,
                "joined_at": now,
                "invited_by": owner,
                "budget_level": ["middle", "budget"][n % 2],
                "budget_shared": "level" if n == 0 else "",
            },
        )

    def place(name, lat, lng):
        found = Place.objects.filter(name=name, country="MA").first()
        return found or Place.objects.create(
            name=name, city=name, country="MA", lat=lat, lng=lng, source="seed"
        )

    route = [
        ("Marrakesh", 31.6295, -7.9811, date(year, 3, 6), date(year, 3, 10), "exact", ""),
        (
            "Essaouira",
            31.5085,
            -9.7595,
            date(year, 3, 10),
            date(year, 3, 13),
            "about",
            "Wind and fish.",
        ),
        ("Fes", 34.0181, -5.0078, date(year, 3, 13), date(year, 3, 17), "about", ""),
    ]
    stops = []
    for position, (name, lat, lng, start, end, precision, notes) in enumerate(route):
        stops.append(
            TripStop.objects.create(
                trip=trip,
                place=place(name, lat, lng),
                position=position,
                start_date=start,
                end_date=end,
                date_precision=precision,
                notes=notes,
                added_by=owner,
            )
        )
    first = friends[0] if friends else owner
    last = friends[-1] if friends else owner
    if len(friends) > 1:  # the last friend comes for Marrakesh only
        member = TripMember.objects.get(trip=trip, user=last)
        others_going = TripMember.objects.filter(trip=trip).exclude(pk=member.pk)
        for stop in stops[1:]:
            stop.people.set(others_going)
    TripTask.objects.create(
        trip=trip,
        title="Book the riad in Marrakesh",
        assignee=owner,
        due=date(year, 1, 20),
        created_by=owner,
    )
    TripTask.objects.create(
        trip=trip,
        title="Find the train times to Fes",
        assignee=first,
        due=date(year, 2, 1),
        created_by=owner,
    )
    TripTask.objects.create(
        trip=trip,
        title="Check passports run past September",
        created_by=owner,
        done_at=now,
        done_by=last,
    )
    idea = TripIdea.objects.create(
        trip=trip,
        title="A night in the Agafay desert",
        notes="An hour from Marrakesh, camp under the stars.",
        place=place("Agafay", 31.4333, -8.2333),
        added_by=first,
    )
    idea.voters.set([owner, first])
    cook = TripIdea.objects.create(
        trip=trip, title="Cooking class on the first morning", added_by=last
    )
    cook.voters.set([last])
    note(trip, owner, "started the group trip")
    note(trip, owner, "added a stop: Marrakesh")
    TripMessage.objects.create(
        trip=trip,
        author=owner,
        body="Flights are cheapest on the Thursday. Shall we all aim for the 6th?",
    )
    said = TripMessage.objects.create(
        trip=trip,
        author=first,
        body=f"Works for me. @{owner.get_username()} can you share the riad link?",
    )
    said.mentions.set([owner])
    TripMessage.objects.create(trip=trip, author=owner, parent=said, body="Will do tonight.")
    if not Booking.objects.filter(owner=owner, trip=trip).exists():
        booking = Booking.objects.create(
            owner=owner,
            trip=trip,
            kind=Booking.Kind.LODGING,
            title="Riad Dar Zellij",
            provider="Booked direct",
            reference="RDZ-4471",
            starts_at=now.replace(year=year, month=3, day=6, hour=14, minute=0),
            ends_at=now.replace(year=year, month=3, day=10, hour=10, minute=0),
            start_tz="Africa/Casablanca",
            cost=640,
            currency="EUR",
            shared_with_group=True,
        )
        booking.travellers.set(TripMember.objects.filter(trip=trip, user__in=[owner, first]))
    return trip
