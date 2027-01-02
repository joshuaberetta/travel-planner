"""Who may see and edit what, and how much. Every view goes through here:
web pages, the JSON feed, overlaps, the calendar feed and the connector all
ask `level_for`, so no channel can show more than another.

Rules (private by default):
- You see and edit your own Person and the contacts you own: everything.
- You see another user's stays only if you follow them (approved). How much
  depends on the level they gave you:
    BUSY      that they are away on those dates; no place, title or category
    LOCATION  also the place (city, country) and status
    DETAILS   also title, category, events and companions
    FULL      also notes and bookings (not what they cost)
  A stay counts only if they marked it for followers, except:
- Groups: the owner can put followers in groups ("Family") and set a level
  for a group on one stay, event or trip, from Hidden to Full. That level
  replaces the member's own for that item, up or down, whether or not the
  item is marked for followers. A stay's own setting beats its trip's; in
  several groups, the highest level wins.
- A stay, or an event on its own, can be for "the people on it" only: its
  companions who follow the owner (approved) see it, at the level the owner
  gave them or a group of theirs; nobody else sees anything of it, whatever
  levels are set for groups on it or its trip. A companion can be the owner's
  contact linked to an account: that account is then on it. A contact without
  an account gives nobody access. Nothing of this is stored, so taking someone
  off, unlinking, ending the follow or a block ends it at once.
- Unconfirmed stays (tentative, idea) can be capped for followers
  (Profile.rough_level); a group's level on the item is not capped.
- Events are shown to followers only at DETAILS level or above, never above
  their stay's level. One its owner keeps to themself (`Event.only_me`) is
  shown to nobody else.
- Travel partners (two people who both agreed) may edit the stays and trips
  their owner chose to edit together, one by one. Such a stay reads as FULL to
  the partner, with its events, whether or not they follow the owner; `can_work`
  says what they may change. They never see costs, and a booking's documents
  only one by one as the owner shares them. Nothing else of the owner's opens,
  and ending the partnership, or a block, ends it at once.
- Visibility settings, money and contacts (people without accounts) are never
  shown to anyone else.
- Undecided plans (decisions) are their owner's alone, except one the owner
  compares with named people (`decision_role`). A guest sees that decision's
  question, dates, options and routes (`decide_share.view` is the whole
  list), may say which they prefer and suggest one, and changes nothing
  else. Never shown to a guest: budgets, costs, notes, priorities and
  ratings, research, history, set-aside options, the owner's other plans,
  or who else was asked. A block either way, or the row gone, ends it.
"""

from dataclasses import dataclass, field
from enum import IntEnum, nonmember

from django.db.models import F, Q, QuerySet

from .models import (
    Block,
    EditedTogether,
    Event,
    Follow,
    Person,
    Profile,
    ShareOverride,
    Status,
    Stay,
    Trip,
    Visibility,
)


class Level(IntEnum):
    NONE = 0
    BUSY = 1
    LOCATION = 2
    DETAILS = 3
    FULL = 4
    OWNER = 5

    # Templates get the class as `L`; stop Django calling it.
    do_not_call_in_templates = nonmember(True)


NAMED = {
    "hidden": Level.NONE,
    "busy": Level.BUSY,
    "location": Level.LOCATION,
    "details": Level.DETAILS,
    "full": Level.FULL,
}


@dataclass
class Grants:
    """Everything that decides what one viewer sees: their approved follows
    and the group levels set on items for groups they're in. Load once per
    request with `grants(user)` and pass it around when checking many items."""

    follows: dict[int, Level] = field(default_factory=dict)  # owner's user id → level
    stays: dict[int, Level] = field(default_factory=dict)
    events: dict[int, Level] = field(default_factory=dict)
    trips: dict[int, Level] = field(default_factory=dict)
    caps: dict[int, Level] = field(default_factory=dict)  # owner → cap on rough stays
    on_stays: set[int] = field(default_factory=set)  # others' stays the viewer is on
    on_events: set[int] = field(default_factory=set)
    together: set[int] = field(default_factory=set)  # partners' stays the viewer may edit

    def stay_level(self, owner_id, stay_id, visibility, status, trip_id) -> Level:
        if stay_id in self.together:
            return Level.FULL
        if owner_id not in self.follows:
            return Level.NONE
        if visibility == Visibility.PEOPLE and stay_id not in self.on_stays:
            return Level.NONE
        if stay_id in self.stays:
            return self.stays[stay_id]
        if trip_id is not None and trip_id in self.trips:
            return self.trips[trip_id]
        if visibility == Visibility.PRIVATE:
            return Level.NONE
        level = self.follows[owner_id]
        if status != Status.CONFIRMED and owner_id in self.caps:
            level = min(level, self.caps[owner_id])
        return level

    def event_level(
        self, owner_id, event_id, stay_level, visibility, trip_id, stay_id=None, only_me=False
    ) -> Level:
        """`stay_level` is the level of the event's stay, or None for an
        event on its own."""
        if only_me:
            return Level.NONE
        if stay_id in self.together:
            # Hidden from a group they are in, it is hidden from them.
            return Level.NONE if self.events.get(event_id) == Level.NONE else Level.FULL
        if owner_id not in self.follows:
            return Level.NONE
        if stay_level is not None:
            level = min(self.events.get(event_id, stay_level), stay_level)
        elif visibility == Visibility.PEOPLE and event_id not in self.on_events:
            level = Level.NONE
        elif event_id in self.events:
            level = self.events[event_id]
        elif trip_id is not None and trip_id in self.trips:
            level = self.trips[trip_id]
        elif visibility != Visibility.PRIVATE:
            level = self.follows[owner_id]
        else:
            level = Level.NONE
        return level if level >= Level.DETAILS else Level.NONE


def grants(user) -> Grants:
    if not user.is_authenticated:
        return Grants()
    # A block ends the follows between two people (group.block). Leaving them
    # out here too means a row that slipped through can't show anything.
    apart = _apart(user)
    follows = Follow.objects.filter(follower=user, status=Follow.Status.APPROVED)
    rows = follows.exclude(followed_id__in=apart).values_list("followed_id", "level")
    g = Grants(follows={uid: NAMED[level] for uid, level in rows})
    g.together = set(
        together_rows(user)
        .filter(stay__isnull=False)
        .exclude(_by(apart))
        .values_list("stay_id", flat=True)
    )
    if not g.follows:
        return g
    # Group levels for groups this viewer is in. A group only ever holds its
    # owner's followers; checking it here too means a bad row can't leak.
    overrides = ShareOverride.objects.filter(
        audience__members__follower=user,
        audience__members__status=Follow.Status.APPROVED,
        audience__members__followed=F("audience__owner"),
    ).values_list("stay_id", "event_id", "trip_id", "level")
    for stay_id, event_id, trip_id, name in overrides:
        target, key = (
            (g.stays, stay_id)
            if stay_id
            else (g.events, event_id)
            if event_id
            else (g.trips, trip_id)
        )
        target[key] = max(target.get(key, Level.NONE), NAMED[name])
    caps = Profile.objects.filter(user_id__in=list(g.follows)).exclude(rough_level="")
    g.caps = {uid: NAMED[name] for uid, name in caps.values_list("user_id", "rough_level")}
    g.on_stays = set(_names(Stay, user).values_list("pk", flat=True))
    g.on_events = set(_names(Event, user).values_list("pk", flat=True))
    return g


def together_rows(user) -> QuerySet[EditedTogether]:
    """What other people opened to this user to edit together."""
    return EditedTogether.objects.filter(
        Q(partnership__asker=user) | Q(partnership__asked=user),
        partnership__accepted__isnull=False,
    ).exclude(Q(stay__person__user=user) | Q(trip__owner=user))


def _by(people) -> Q:
    return Q(partnership__asker__in=people) | Q(partnership__asked__in=people)


def _apart(user) -> set[int]:
    """Everyone with a block between them and this user, either way."""
    blocks = Block.objects.filter(Q(blocker=user) | Q(blocked=user))
    return {x for pair in blocks.values_list("blocker_id", "blocked_id") for x in pair} - {user.pk}


def can_work(user, obj, g: Grants | None = None) -> bool:
    """Whether `user` may edit another person's stay, event or trip with them."""
    if not user.is_authenticated or can_edit(user, obj):
        return False
    if isinstance(obj, Trip):
        return together_rows(user).filter(trip=obj).exclude(_by(_apart(user))).exists()
    stay_id = obj.pk if isinstance(obj, Stay) else obj.stay_id
    g = g or grants(user)
    return stay_id in g.together and level_for(user, obj, g) >= Level.FULL


def _names(model, user) -> QuerySet:
    """Other users' stays or events that have this account on them: as the
    person they follow, or through the owner's own contact linked to it."""
    return model.objects.filter(
        Q(companions__user=user)
        | Q(companions__linked_user=user, companions__owner=F("person__user"))
    ).distinct()


def along(user, item) -> list[Person]:
    """Who else is on a stay or event, as `user` may read it. Someone who is on
    it through the owner's private contact reads their own name there, never
    the contact's."""
    out = []
    for person in item.companions.all():
        if person.linked_user_id and person.linked_user_id == user.pk != person.owner_id:
            person = user.person
        if person not in out:
            out.append(person)
    return out


def with_me(user) -> QuerySet[Stay]:
    """Other people's stays the user is on and may read at Details or above.
    Being named on a stay doesn't show it by itself."""
    named = _names(Stay, user).exclude(person__user=user)
    if not named.exists():
        return Stay.objects.none()
    g = grants(user)
    levels = {s.pk: level_for(user, s, g) for s in named.select_related("person")}
    return Stay.objects.filter(pk__in=[k for k, v in levels.items() if v >= Level.DETAILS])


def stays_on(person) -> QuerySet[Stay]:
    """Every stay that is this person's: their own, and those they are on. For
    someone with an account, only what they may see themselves."""
    if person.user_id:
        mine = Q(person=person) | Q(pk__in=with_me(person.user).values("pk"))
    else:
        mine = Q(person=person) | Q(companions=person)
    return Stay.objects.filter(mine).distinct()


def followed_levels(user) -> dict[int, Level]:
    """{user id: Level} for everyone `user` follows with an approved follow:
    their own level, before any group levels."""
    return grants(user).follows


def editable_people(user) -> QuerySet[Person]:
    if not user.is_authenticated:
        return Person.objects.none()
    return Person.objects.filter(Q(user=user) | Q(owner=user, left=False))


def _mine(user) -> Q:
    return Q(person__user=user) | Q(person__owner=user)


def visible_stays(user, g: Grants | None = None) -> QuerySet[Stay]:
    if not user.is_authenticated:
        return Stay.objects.none()
    g = g or grants(user)
    rows = Stay.objects.filter(
        Q(person__user_id__in=list(g.follows)) | Q(pk__in=g.together)
    ).values_list("pk", "person__user_id", "visibility", "status", "trip_id")
    ids = [
        pk for pk, owner, vis, status, trip in rows if g.stay_level(owner, pk, vis, status, trip)
    ]
    return Stay.objects.filter(_mine(user) | Q(pk__in=ids)).select_related("person", "place")


def visible_events(user, g: Grants | None = None) -> QuerySet[Event]:
    if not user.is_authenticated:
        return Event.objects.none()
    g = g or grants(user)
    rows = Event.objects.filter(
        Q(person__user_id__in=list(g.follows)) | Q(stay__in=g.together), only_me=False
    ).values_list(
        "pk",
        "person__user_id",
        "visibility",
        "trip_id",
        "stay_id",
        "stay__visibility",
        "stay__status",
        "stay__trip_id",
    )
    ids = []
    for pk, owner, vis, trip, stay, s_vis, s_status, s_trip in rows:
        stay_level = g.stay_level(owner, stay, s_vis, s_status, s_trip) if stay else None
        if g.event_level(owner, pk, stay_level, vis, trip, stay) > Level.NONE:
            ids.append(pk)
    return Event.objects.filter(_mine(user) | Q(pk__in=ids)).select_related(
        "person", "place", "stay__place"
    )


def visible_people(user) -> QuerySet[Person]:
    """People whose name may appear in filters and pickers: yourself, your
    contacts, and users you follow (approved)."""
    if not user.is_authenticated:
        return Person.objects.none()
    return Person.objects.filter(
        Q(user=user) | Q(owner=user, left=False) | Q(user_id__in=list(followed_levels(user)))
    )


def can_edit(user, obj) -> bool:
    if hasattr(obj, "owner_id") and not isinstance(obj, Person):  # trips, bookings
        return user.is_authenticated and obj.owner_id == user.id
    person = obj if isinstance(obj, Person) else obj.person
    return user.is_authenticated and (person.user_id == user.id or person.owner_id == user.id)


def level_for(user, obj, g: Grants | None = None) -> Level:
    """How much `user` may see of a stay or event. Pass `g` (from grants)
    when checking many objects."""
    if can_edit(user, obj):
        return Level.OWNER
    g = g or grants(user)
    owner = obj.person.user_id
    stay = obj if isinstance(obj, Stay) else obj.stay
    stay_level = (
        g.stay_level(owner, stay.pk, stay.visibility, stay.status, stay.trip_id) if stay else None
    )
    if isinstance(obj, Stay):
        return stay_level
    return g.event_level(
        owner, obj.pk, stay_level, obj.visibility, obj.trip_id, obj.stay_id, obj.only_me
    )


@dataclass
class Partner:
    """A travel partner among the people a stay opens for, read like a Follow."""

    follower: object


def _partners_on(item, but=()) -> list[Partner]:
    """The partners who edit this stay, or this event's stay, with its owner."""
    stay_id = item.pk if isinstance(item, Stay) else item.stay_id
    if stay_id is None:
        return []
    rows = EditedTogether.objects.filter(stay=stay_id, partnership__accepted__isnull=False)
    rows = rows.select_related("partnership__asker__person", "partnership__asked__person")
    owner = item.person.user or item.person.owner
    partners = [row.partnership.other(owner) for row in rows]
    return [Partner(p) for p in partners if p.pk not in but]


def viewers(obj) -> dict[int, Level]:
    """{user id: level} for every follower and partner who sees a stay or event,
    asked from the owner's side with the same rules as `level_for`."""
    owner = obj.person.user_id
    rows = []
    if owner is not None:  # a contact's plans are their keeper's alone, but for a partner
        rows = list(
            Follow.objects.filter(followed_id=owner, status=Follow.Status.APPROVED).select_related(
                "follower"
            )
        )
    rows += _partners_on(obj, {f.follower_id for f in rows})
    seen = {f.follower.pk: level_for(f.follower, obj) for f in rows}
    return {pk: level for pk, level in seen.items() if level > Level.NONE}


def event_viewers(item) -> list[tuple[Follow, Level]]:
    """Every follower and partner an event or a stay opens for, and how much of
    it each sees: the same rules as `level_for`, asked from the owner's side."""
    owner = item.person.user_id
    least = Level.DETAILS if isinstance(item, Event) else Level.BUSY
    follows = []
    if owner is not None:  # a contact's plans are their keeper's alone, but for a partner
        rows = Follow.objects.filter(followed_id=owner, status=Follow.Status.APPROVED)
        follows = list(rows.select_related("follower__person").order_by("follower__person__name"))
    follows += _partners_on(item, {f.follower_id for f in follows})
    out = []
    for follow in follows:
        level = level_for(follow.follower, item)
        if level >= least:
            out.append((follow, level))
    return out


def with_levels(user, items, g: Grants | None = None):
    """Attach `.level` to each stay or event, for templates and serializers.
    Returns a list."""
    g = g or grants(user)
    items = list(items)
    for item in items:
        item.level = level_for(user, item, g)
    return items


# --- Decisions compared with named people ----------------------------------------

OWNER, GUEST = "owner", "guest"


def decision_role(user, decision) -> str | None:
    """What `user` is to a decision: its owner, a guest the owner compares
    it with, or nobody (None: it reads as not there)."""
    from . import wall

    if not user.is_authenticated:
        return None
    if decision.owner_id == user.pk:
        return OWNER
    if decision.owner_id in wall.unreachable_ids(user):
        return None
    return GUEST if decision.shares.filter(user=user).exists() else None


def shared_decisions(user):
    """Other people's decisions this user was asked to compare."""
    from . import wall
    from .models_decide import Decision

    if not user.is_authenticated:
        return Decision.objects.none()
    return (
        Decision.objects.filter(shares__user=user)
        .exclude(owner=user)
        .exclude(owner_id__in=wall.unreachable_ids(user))
    )


def can_compare_with(owner, other) -> bool:
    """Whether the owner may ask this person: someone they follow or who
    follows them (approved), on the same side of the wall, no block."""
    from . import wall

    if other.pk == owner.pk or other.pk in wall.unreachable_ids(owner):
        return False
    approved = Follow.Status.APPROVED
    return Follow.objects.filter(
        Q(follower=owner, followed=other) | Q(follower=other, followed=owner), status=approved
    ).exists()


# How someone may see a booking.
OWNER, FOLLOWER, MEMBER = "owner", "follower", "member"


def booking_sight(user, booking) -> str:
    """How `user` sees this booking: as its owner, as a follower with Full on
    the stay it is for, or as a member of the group trip it is shared with.
    Empty when they don't."""
    if not user.is_authenticated:
        return ""
    if booking.owner_id == user.pk:
        return OWNER
    stay = booking.stay
    if stay and stay.person.user_id == booking.owner_id and level_for(user, stay) >= Level.FULL:
        return FOLLOWER
    from . import group  # here: it imports modules that import this one

    trip = booking.trip
    if (
        trip
        and trip.shared
        and group.can_view(user, trip)
        and group.shared_bookings(trip).filter(pk=booking.pk).exists()
    ):
        return MEMBER
    return ""
