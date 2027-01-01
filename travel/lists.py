"""Shared lists of adventures: who is on one, and what each may do.

    mine(user)                 lists the user owns or is on
    invitations(user)          lists the user was asked onto and hasn't answered
    get(user, code)            one the user is on, or NotFound
    invite / answer / leave    the owner asks someone; they say yes or no; they go
    add_idea / add_adventure   anyone on the list adds an idea, or one of their own
    vote / comment             one vote a person an idea; short comments
    plan(user, idea, ...)      make the idea a group trip

Who sees a list: its owner and the people on it, and nobody else: not a
follower at any level, and not someone asked until they say yes (they see
its name and who asked). Never someone either side has blocked: their ideas
and comments are left out for each other.

Adding one of your adventures copies its title, where, months, length, link
and whether it is a micro or grand one. Its notes, tags, who would join and
research stay where they were, and the adventure itself is shown to nobody
new. Someone who leaves, or is taken off, takes their ideas, votes and
comments with them.
"""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from . import billing, bucket, group, services, wall
from .models import Follow, Trip, TripMember
from .models_bucket import Adventure
from .models_group import new_token
from .models_lists import AdventureList, ListComment, ListIdea, ListMember, ListVote

MAX_LISTS = 30  # owned by one person
MAX_MEMBERS = 30
MAX_IDEAS = 100
MAX_COMMENTS = 50  # on one idea
SIZES = [s.value for s in Adventure.Size]
IN, INVITED = ListMember.Status.IN, ListMember.Status.INVITED
REMOVED = ListMember.Status.REMOVED
SESSION_KEY = "travel_list_link"


class ListError(Exception):
    """What a list refuses. `field` names the form field it is about."""

    def __init__(self, message, field: str = ""):
        super().__init__(message)
        self.field = field


def _gone():
    return services.NotFound(_("No such list."))


def _one_line(text, most: int) -> str:
    return " ".join((text or "").split())[:most]


# --- Who sees what -------------------------------------------------------------


def mine(user):
    on = ListMember.objects.filter(user=user, status=IN).values("shared_list_id")
    return (
        AdventureList.objects.filter(Q(owner=user) | Q(pk__in=on))
        .exclude(owner_id__in=bucket.blocked_ids(user))
        .select_related("owner__person")
        .distinct()
    )


def invitations(user):
    return (
        ListMember.objects.filter(user=user, status=INVITED)
        .exclude(shared_list__owner_id__in=bucket.blocked_ids(user))
        .select_related("shared_list__owner__person", "invited_by__person")
    )


def is_on(user, shared_list) -> bool:
    return mine(user).filter(pk=shared_list.pk).exists()


def get(user, code) -> AdventureList:
    found = mine(user).filter(code=code).first()
    # The same answer for one that isn't there and one the user isn't on.
    if found is None:
        raise _gone()
    return found


def get_mine(user, code) -> AdventureList:
    found = get(user, code)
    if found.owner_id != user.pk:
        raise _gone()
    return found


def people(shared_list, viewer) -> list[dict]:
    """Everyone on the list as the viewer sees them: the owner first. The
    owner also sees who was asked and hasn't answered."""
    blocked = bucket.blocked_ids(viewer)
    own = shared_list.owner_id == viewer.pk
    rows = [{"user": shared_list.owner, "status": "owner"}]
    for m in shared_list.members.exclude(status=REMOVED).select_related("user__person"):
        if m.user_id in blocked or (m.status == INVITED and not own):
            continue
        rows.append({"user": m.user, "status": m.status})
    return rows


def member_ids(shared_list) -> set[int]:
    return {shared_list.owner_id} | set(
        shared_list.members.filter(status=IN).values_list("user_id", flat=True)
    )


def ideas(shared_list, viewer) -> list[ListIdea]:
    blocked = bucket.blocked_ids(viewer)
    return list(
        shared_list.ideas.exclude(added_by_id__in=blocked)
        .select_related("added_by__person", "trip")
        .prefetch_related("votes__user__person", "comments__user__person")
    )


def get_idea(user, pk) -> ListIdea:
    idea = ListIdea.objects.filter(pk=pk).select_related("shared_list", "trip").first()
    if (
        idea is None
        or not is_on(user, idea.shared_list)
        or idea.added_by_id in bucket.blocked_ids(user)
    ):
        raise services.NotFound(_("No such idea."))
    return idea


def comments(idea, viewer) -> list[ListComment]:
    blocked = bucket.blocked_ids(viewer)
    return [c for c in idea.comments.all() if c.user_id not in blocked]


def voters(idea, viewer) -> list:
    blocked = bucket.blocked_ids(viewer)
    return [v.user for v in idea.votes.all() if v.user_id not in blocked]


def trip_for(idea, viewer) -> Trip | None:
    """The group trip an idea became, for someone who may open it."""
    if idea.trip_id and group.role(viewer, idea.trip):
        return idea.trip
    return None


def trip_invitation(idea, viewer) -> str:
    """The token of the viewer's open invitation to the group trip an idea
    became, or nothing."""
    if not idea.trip_id:
        return ""
    row = TripMember.objects.filter(
        trip_id=idea.trip_id, user=viewer, status=TripMember.Status.INVITED
    ).first()
    return row.token if row and row.token else ""


# --- The list itself -----------------------------------------------------------


def create(user, name: str, note: str = "") -> AdventureList:
    name = _one_line(name, 80)
    if not name:
        raise ListError(_("Give the list a name."))
    if AdventureList.objects.filter(owner=user).count() >= MAX_LISTS:
        raise ListError(_("You can keep %(max)s shared lists at most.") % {"max": MAX_LISTS})
    return AdventureList.objects.create(owner=user, name=name, note=_one_line(note, 300))


def rename(user, shared_list, name: str, note: str | None = None) -> AdventureList:
    if shared_list.owner_id != user.pk:
        raise _gone()
    name = _one_line(name, 80)
    if not name:
        raise ListError(_("Give the list a name."))
    shared_list.name = name
    if note is not None:
        shared_list.note = _one_line(note, 300)
    shared_list.save(update_fields=["name", "note"])
    return shared_list


def delete(user, shared_list) -> None:
    if shared_list.owner_id != user.pk:
        raise _gone()
    shared_list.delete()


# --- People --------------------------------------------------------------------


def invitable(user, shared_list):
    """People the owner can ask: those they follow or who follow them
    (approved), and anyone they took off this list, however that person came.
    Not those on the list or asked already, and nobody blocked either way."""
    approved = Follow.Status.APPROVED
    ids = set(
        Follow.objects.filter(follower=user, status=approved).values_list("followed_id", flat=True)
    ) | set(
        Follow.objects.filter(followed=user, status=approved).values_list("follower_id", flat=True)
    )
    ids -= set(shared_list.members.exclude(status=REMOVED).values_list("user_id", flat=True))
    ids |= set(shared_list.members.filter(status=REMOVED).values_list("user_id", flat=True))
    ids -= bucket.blocked_ids(user)
    ids.discard(shared_list.owner_id)
    return get_user_model().objects.filter(pk__in=ids).select_related("person").order_by("username")


@transaction.atomic
def invite(user, shared_list, target) -> ListMember:
    if shared_list.owner_id != user.pk:
        raise _gone()
    if not invitable(user, shared_list).filter(pk=target.pk).exists():
        # The same answer for a stranger, someone already asked and someone
        # who has blocked the owner.
        raise ListError(_("You can't invite that person."))
    if _size(shared_list) >= MAX_MEMBERS:
        raise ListError(_("A list can have %(max)s people at most.") % {"max": MAX_MEMBERS})
    # Someone taken off earlier can be asked back by name. Until they say yes
    # they are remembered as taken off, in case the invitation goes again.
    row = shared_list.members.filter(user=target).first()
    if row is None:
        row = ListMember(shared_list=shared_list, user=target)
    else:
        row.taken_off_before = True
    row.status, row.invited_by, row.answered_at = INVITED, user, None
    row.save()
    return row


def _size(shared_list) -> int:
    """How many people a list counts, the owner and those asked included."""
    return shared_list.members.exclude(status=REMOVED).count() + 1


def _clear(shared_list, user_id: int, taken_off: bool = False) -> None:
    """Take someone's part of a list away with them. Someone the owner took
    off stays on record, so the invite link they had doesn't bring them back."""
    ListIdea.objects.filter(shared_list=shared_list, added_by_id=user_id).delete()
    ListVote.objects.filter(idea__shared_list=shared_list, user_id=user_id).delete()
    ListComment.objects.filter(idea__shared_list=shared_list, user_id=user_id).delete()
    rows = shared_list.members.filter(user_id=user_id)
    if taken_off:
        rows.filter(Q(status=IN) | Q(taken_off_before=True)).update(
            status=REMOVED, answered_at=timezone.now(), taken_off_before=False
        )
        rows.exclude(status=REMOVED).delete()
    else:
        rows.delete()


@transaction.atomic
def answer(user, shared_list_id: int, joining: bool) -> AdventureList | None:
    """Say yes or no to an invitation. No takes the invitation away."""
    row = invitations(user).filter(shared_list_id=shared_list_id).first()
    if row is None:
        raise _gone()
    if not joining:
        # Saying no takes the invitation away; whoever was taken off before
        # is where they were, and the old link stays closed to them.
        _clear(row.shared_list, user.pk, taken_off=True)
        return None
    row.status, row.answered_at, row.taken_off_before = IN, timezone.now(), False
    row.save(update_fields=["status", "answered_at", "taken_off_before"])
    return row.shared_list


@transaction.atomic
def leave(user, shared_list) -> None:
    if shared_list.owner_id == user.pk:
        raise ListError(_("It's your list: delete it instead."))
    if not is_on(user, shared_list):
        raise _gone()
    _clear(shared_list, user.pk)


@transaction.atomic
def remove_person(user, shared_list, target_id: int) -> None:
    """The owner takes someone off: an invitation, or a member and their part.
    A member taken off can't come back with the invite link; the owner can
    ask them again by name."""
    if shared_list.owner_id != user.pk:
        raise _gone()
    if target_id == user.pk:
        raise ListError(_("It's your list: delete it instead."))
    _clear(shared_list, target_id, taken_off=True)


def part(user, other) -> None:
    """One of two people has blocked the other: neither stays on a list the
    other keeps, or the owner could no longer see them to take them off."""
    for owner, member in ((user, other), (other, user)):
        for shared_list in AdventureList.objects.filter(owner=owner, members__user=member):
            _clear(shared_list, member.pk, taken_off=True)


# --- An invite link ------------------------------------------------------------
# For sending in a chat: whoever opens it sees the list's name and whose it
# is, and can join once signed in; someone new makes an account first.


def share_link(user, shared_list) -> str:
    if shared_list.owner_id != user.pk:
        raise _gone()
    if not shared_list.share_token:
        shared_list.share_token = new_token()
        shared_list.save(update_fields=["share_token"])
    return shared_list.share_token


def stop_link(user, shared_list) -> None:
    """Turn the link off. One made later is a new link; the old one stays dead."""
    if shared_list.owner_id != user.pk:
        raise _gone()
    shared_list.share_token = None
    shared_list.save(update_fields=["share_token"])


def by_link(token: str) -> AdventureList | None:
    if not token:
        return None
    return AdventureList.objects.filter(share_token=token).select_related("owner__person").first()


def from_session(request) -> AdventureList | None:
    """The list whose link this visitor opened before signing up or in."""
    found = by_link(request.session.get(SESSION_KEY, ""))
    # A made-up account's link never brings in someone new: they would be real.
    return None if found is None or wall.is_test(found.owner) else found


def link_for(viewer, token: str) -> AdventureList | None:
    """The list behind a link, if this person (or visitor) may open it: never
    across a block, nor across the wall between made-up accounts and real
    people, and never for someone the owner took off the list."""
    found = by_link(token)
    if found is None or not wall.same_side(viewer, found.owner):
        return None
    if viewer is None:
        return found
    if found.owner_id in bucket.blocked_ids(viewer):
        return None
    if found.members.filter(user=viewer, status=REMOVED).exists():
        return None
    return found


@transaction.atomic
def join_by_link(user, shared_list) -> ListMember | None:
    """Someone who opened the link joins. Returns their row, for telling the
    owner; nothing for the owner or for someone on the list already."""
    if shared_list.owner_id == user.pk:
        return None
    row = shared_list.members.filter(user=user).first()
    if row is not None and row.status == IN:
        return None
    if row is not None and row.status == REMOVED:
        raise _gone()
    if row is None:
        if _size(shared_list) >= MAX_MEMBERS:
            raise ListError(_("That list has enough people for now."))
        row = ListMember(shared_list=shared_list, user=user, invited_by=shared_list.owner)
    row.status, row.answered_at, row.taken_off_before = IN, timezone.now(), False
    row.save()
    return row


# --- Ideas ---------------------------------------------------------------------


def _months(value) -> str:
    out = []
    for m in value or []:
        if str(m).isdigit() and 1 <= int(m) <= 12 and int(m) not in out:
            out.append(int(m))
    return ",".join(str(m) for m in out)


def _days(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        n = int(value)
    except (TypeError, ValueError) as exc:
        raise ListError(_("Give the length as a number of days.")) from exc
    if not 1 <= n <= 3650:
        raise ListError(_("Give the length as a number of days."))
    return n


def _link(value: str) -> str:
    link = (value or "").strip()
    if not link:
        return ""
    if not link.startswith(("https://", "http://")) or len(link) > 200 or " " in link:
        raise ListError(_("The link should start with https://."), field="link")
    return link


def _fields(data: dict) -> dict:
    """An idea's own fields from what a form or the connector sent."""
    title = _one_line(data.get("title"), 200)
    if not title:
        raise ListError(_("Say what the idea is."), field="title")
    days, days_max = _days(data.get("days")), _days(data.get("days_max"))
    if days and days_max and days_max < days:
        days, days_max = days_max, days
    size = data.get("size") or ""
    if size not in ("", *SIZES):
        raise ListError(_("That is neither a micro nor a grand adventure."))
    return {
        "title": title,
        "where": _one_line(data.get("where"), 200),
        "months": _months(data.get("months")),
        "days": days,
        "days_max": days_max if days else None,
        "size": size,
        "link": _link(data.get("link")),
        "note": _one_line(data.get("note"), 300),
    }


def _room(shared_list) -> None:
    if shared_list.ideas.count() >= MAX_IDEAS:
        raise ListError(_("A list can have %(max)s ideas at most.") % {"max": MAX_IDEAS})


@transaction.atomic
def add_idea(user, shared_list, data: dict) -> ListIdea:
    if not is_on(user, shared_list):
        raise _gone()
    _room(shared_list)
    return ListIdea.objects.create(shared_list=shared_list, added_by=user, **_fields(data))


@transaction.atomic
def add_adventure(user, shared_list, adventure, note: str = "") -> ListIdea:
    """Put one of the user's own adventures on the list: a copy of its title,
    where, months, length, link and size."""
    if not is_on(user, shared_list):
        raise _gone()
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    if shared_list.ideas.filter(adventure=adventure).exists():
        raise ListError(_("That one is on the list already."))
    _room(shared_list)
    return ListIdea.objects.create(
        shared_list=shared_list,
        added_by=user,
        adventure=adventure,
        title=adventure.title,
        where=bucket.where(adventure)[:200],
        months=",".join(str(m) for m in adventure.good_months),
        days=adventure.days,
        days_max=adventure.days_max,
        size=adventure.size,
        link=adventure.link[:200],
        note=_one_line(note, 300),
    )


def addable(user, shared_list):
    """The user's own adventures that aren't on the list yet."""
    there = shared_list.ideas.filter(added_by=user).values("adventure_id")
    return (
        Adventure.objects.filter(owner=user)
        .exclude(status=Adventure.Status.DONE)
        .exclude(pk__in=[row["adventure_id"] for row in there if row["adventure_id"]])
        .order_by("title")
    )


def change_idea(user, idea, data: dict) -> ListIdea:
    """Only whoever added an idea changes it."""
    if idea.added_by_id != user.pk:
        raise ListError(_("Only the person who added an idea can change it."))
    for key, value in _fields(data).items():
        setattr(idea, key, value)
    idea.save()
    return idea


def remove_idea(user, idea) -> None:
    """Whoever added it, or the list's owner."""
    if user.pk not in (idea.added_by_id, idea.shared_list.owner_id):
        raise ListError(_("Only the person who added an idea, or the list's owner, can remove it."))
    idea.delete()


def vote(user, idea, on: bool) -> bool:
    """One vote a person an idea. Returns whether anything changed."""
    if on:
        return ListVote.objects.get_or_create(idea=idea, user=user)[1]
    return bool(ListVote.objects.filter(idea=idea, user=user).delete()[0])


def comment(user, idea, text: str) -> ListComment:
    text = _one_line(text, 300)
    if not text:
        raise ListError(_("Write something first."))
    if idea.comments.count() >= MAX_COMMENTS:
        raise ListError(_("That idea has enough comments: start a trip to carry on."))
    return ListComment.objects.create(idea=idea, user=user, text=text)


def remove_comment(user, idea, comment_id: int) -> None:
    """Whoever wrote it, or the list's owner."""
    row = idea.comments.filter(pk=comment_id).first()
    if row is None or user.pk not in (row.user_id, idea.shared_list.owner_id):
        raise services.NotFound(_("No such comment."))
    row.delete()


# --- Making an idea a group trip -------------------------------------------------


def askable(user, idea):
    """The people on the list whom the user could ask onto a group trip of
    theirs: those they are connected to, as for any group trip."""
    ids = (member_ids(idea.shared_list) & group._known(user)) - {user.pk} - bucket.blocked_ids(user)
    return list(
        get_user_model().objects.filter(pk__in=ids).select_related("person").order_by("username")
    )


@transaction.atomic
def plan(user, idea, usernames=()) -> tuple[Trip, list, list[str]]:
    """Make an idea a group trip that the user organises, and ask the people
    named onto it. Returns the trip, those asked and those who couldn't be."""
    if not is_on(user, idea.shared_list):
        raise _gone()
    if idea.trip_id:
        raise ListError(_("This one is a group trip already."))
    if not billing.has_feature(user, "group_trips"):
        raise ListError(_("Starting a group trip is part of Plus."))
    on = member_ids(idea.shared_list)
    wanted = list(
        get_user_model()
        .objects.filter(username__in=list(usernames), pk__in=on)
        .exclude(pk=user.pk)
        .select_related("person")
    )
    missing = sorted(set(usernames) - {u.username for u in wanted})
    if missing:
        raise ListError(_("Not on this list: %(names)s.") % {"names": ", ".join(missing)})
    trip = Trip.objects.create(owner=user, title=idea.title)
    group.start(user, trip)
    source = idea.adventure if idea.adventure_id and idea.adventure.owner_id == user.pk else None
    if source is not None:
        for place in source.places:
            group.add_stop(user, trip, place)
    # What the list showed of the idea goes where the whole group reads it,
    # and nothing else does.
    seen = [
        _("From the shared list “%(name)s”: %(title)s")
        % {"name": idea.shared_list.name, "title": idea.title}
    ]
    if idea.where:
        seen.append(_("Where: %(where)s") % {"where": idea.where})
    seen += [x for x in (idea.note, idea.link) if x]
    if len(seen) > 1:
        group.post(user, trip, "\n\n".join(seen))
    asked, left_out = [], []
    for target in wanted:
        try:
            group.invite_user(user, trip, target)
        except group.GroupError:
            left_out.append(target.username)  # not connected to the organiser
            continue
        asked.append(target)
    idea.trip = trip
    idea.save(update_fields=["trip"])
    return trip, asked, left_out


# --- For the export ------------------------------------------------------------


def export_for(user) -> dict:
    def idea_row(i):
        return {
            "list": i.shared_list.name,
            "title": i.title,
            "where": i.where,
            "months": i.month_list,
            "days": i.days,
            "days_max": i.days_max,
            "kind": i.size,
            "link": i.link,
            "note": i.note,
            "added": i.created.isoformat(),
        }

    return {
        "lists": [
            {"name": s.name, "note": s.note, "created": s.created.isoformat()}
            for s in AdventureList.objects.filter(owner=user)
        ],
        "on_lists": [
            {"name": m.shared_list.name, "status": m.status, "since": m.created.isoformat()}
            for m in ListMember.objects.filter(user=user).select_related("shared_list")
        ],
        "ideas": [
            idea_row(i)
            for i in ListIdea.objects.filter(added_by=user).select_related("shared_list")
        ],
        "votes": [
            {"list": v.idea.shared_list.name, "idea": v.idea.title, "at": v.created.isoformat()}
            for v in ListVote.objects.filter(user=user).select_related("idea__shared_list")
        ],
        "comments": [
            {
                "list": c.idea.shared_list.name,
                "idea": c.idea.title,
                "text": c.text,
                "at": c.created.isoformat(),
            }
            for c in ListComment.objects.filter(user=user).select_related("idea__shared_list")
        ],
    }
