"""The bucket list: adventures for someday, who would join, and turning one
into a trip.

    mine(user)                the user's own adventures
    from_friends(viewer)      other people's that the viewer may see
    get(user, code)           one of either, or NotFound
    invite / answer           the owner asks a friend; a friend says yes or no
    fits(user, adventure)     open stretches in the user's plans that suit it
    plan(user, adventure)     make the trip (a group trip with those who are in)

Who sees an adventure: its owner; anyone the owner invited to it; and, once
the owner opens it to friends, the people the owner lets follow them at
Location level or above. Never someone either side has blocked. Those who
see it also see who would join. A trip made from it is the owner's own:
nobody else sees it unless it is a group trip they are invited to.
"""

import logging
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from . import billing, countries, group, services, wall
from .models import Follow, FollowLevel, Status, Stay, Trip
from .models_bucket import Adventure, AdventureInterest, AdventurePlace
from .models_group import new_token
from .models_social import Tip

log = logging.getLogger(__name__)

MAX_ADVENTURES = 200
MAX_PEOPLE = 30  # invited or interested, on one adventure
HORIZON = 730  # days ahead to look for room
SEES = (FollowLevel.LOCATION, FollowLevel.DETAILS, FollowLevel.FULL)

Interest = AdventureInterest.Status
Open = Adventure.Status


class BucketError(Exception):
    pass


def blocked_ids(user) -> set[int]:
    return wall.unreachable_ids(user)


# --- Who sees what -------------------------------------------------------------


def mine(user):
    return (
        Adventure.objects.filter(owner=user)
        .select_related("place", "trip")
        .prefetch_related("interests__user__person", "adventure_places__place", "starred_places")
    )


def _opened_to(viewer) -> set[int]:
    """Owners whose open adventures the viewer may see."""
    return set(
        Follow.objects.filter(
            follower=viewer, status=Follow.Status.APPROVED, level__in=SEES
        ).values_list("followed_id", flat=True)
    )


def from_friends(viewer):
    """Other people's adventures the viewer may see, not yet done."""
    invited = AdventureInterest.objects.filter(user=viewer).values("adventure_id")
    return (
        Adventure.objects.filter(
            Q(openness=Adventure.Openness.FRIENDS, owner_id__in=_opened_to(viewer))
            | Q(pk__in=invited)
        )
        .exclude(owner=viewer)
        .exclude(owner_id__in=blocked_ids(viewer))
        .exclude(status=Open.DONE)
        .select_related("place", "owner__person")
        .prefetch_related("interests__user__person", "adventure_places__place")
    )


def invitations(viewer):
    """Adventures the viewer was invited to and hasn't answered."""
    return from_friends(viewer).filter(interests__user=viewer, interests__status=Interest.INVITED)


def can_see(viewer, adventure) -> bool:
    if adventure.owner_id == viewer.pk:
        return True
    return from_friends(viewer).filter(pk=adventure.pk).exists()


def get(user, code) -> Adventure:
    adventure = (
        Adventure.objects.filter(code=code).select_related("place", "trip", "owner__person").first()
    )
    # The same answer for one that isn't there and one the user may not see.
    if adventure is None or not can_see(user, adventure):
        raise services.NotFound(_("No such adventure."))
    return adventure


def get_mine(user, code) -> Adventure:
    adventure = get(user, code)
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    return adventure


def audience(owner) -> int:
    """How many people see the owner's open adventures."""
    ids = set(
        Follow.objects.filter(
            followed=owner, status=Follow.Status.APPROVED, level__in=SEES
        ).values_list("follower_id", flat=True)
    )
    return len(ids - blocked_ids(owner))


def people(adventure, viewer) -> list[AdventureInterest]:
    """Who is on an adventure, as the viewer may know it: the owner sees
    everyone asked, others see those who would join and themselves."""
    blocked = blocked_ids(viewer)
    rows = [i for i in adventure.interests.all() if i.user_id not in blocked]
    if adventure.owner_id == viewer.pk:
        return [i for i in rows if i.status != Interest.DECLINED]
    return [i for i in rows if i.status == Interest.IN or i.user_id == viewer.pk]


def my_answer(adventure, viewer) -> str:
    for i in adventure.interests.all():
        if i.user_id == viewer.pk:
            return i.status
    return ""


# --- The owner's changes -------------------------------------------------------


def save(user, form) -> Adventure:
    adventure = form.save(commit=False)
    if adventure.pk is None:
        if Adventure.objects.filter(owner=user).count() >= MAX_ADVENTURES:
            raise BucketError(
                _("You can keep %(max)s adventures at most.") % {"max": MAX_ADVENTURES}
            )
        adventure.owner = user
    elif adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    adventure.tags = ", ".join(as_spelled(user, adventure.tag_list, but=adventure))
    adventure.save()
    places = getattr(form, "extra_places", None)
    if places is not None:
        set_more_places(adventure, places)
    return adventure


def set_more_places(adventure, places) -> None:
    """Make the places after the first exactly these, in this order."""
    seen, rows = {adventure.place_id}, []
    for place in places:
        if place.pk not in seen:
            seen.add(place.pk)
            rows.append(AdventurePlace(adventure=adventure, place=place, order=len(rows) + 1))
    adventure.adventure_places.all().delete()
    AdventurePlace.objects.bulk_create(rows)


def where(adventure) -> str:
    """Where it is, in words: its places in order, or its region."""
    names = [p.name for p in adventure.places]
    if adventure.region and adventure.region not in names:
        return f"{adventure.region}: {' → '.join(names)}" if names else adventure.region
    return " → ".join(names)


def named(place: str, country: str = "") -> str:
    """A place nobody could find, as the region: its name and country."""
    land = countries.name(country) if country else ""
    return (f"{place}, {land}" if land and land.casefold() != place.casefold() else place)[:120]


# --- Tags: the owner's own, and the two ready-made ones --------------------------

MAX_TAGS = 8  # on one adventure
TAG_LENGTH = 30
SIZES = [s.value for s in Adventure.Size]


def tidy_tags(names) -> list[str]:
    """Tag names as they are stored: trimmed, once each whatever the capitals."""
    seen, out = set(), []
    for name in names:
        name = " ".join(str(name).replace(",", " ").split())[:TAG_LENGTH].strip()
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append(name)
    if len(out) > MAX_TAGS:
        raise BucketError(_("An adventure takes %(n)s tags at most.") % {"n": MAX_TAGS})
    return out


def spellings(user, but=None) -> dict[str, str]:
    """How each of the user's tags is written, by its name without capitals.
    One tag written two ways on older adventures is shown the way most of
    them have it (the oldest, when it is a tie). `but` leaves one adventure
    out: the one being saved."""
    seen: dict[str, dict[str, int]] = {}
    rows = Adventure.objects.filter(owner=user).exclude(tags="").only("tags").order_by("pk")
    for a in rows:
        if but is not None and a.pk == but.pk:
            continue
        for tag in a.tag_list:
            ways = seen.setdefault(tag.casefold(), {})
            ways[tag] = ways.get(tag, 0) + 1
    return {key: max(ways, key=ways.get) for key, ways in seen.items()}


def as_spelled(user, names, but=None) -> list[str]:
    """These tags, each written as the user already has it."""
    known = spellings(user, but=but)
    return [known.get(name.casefold(), name) for name in names]


def shown_tags(user, adventure) -> list[str]:
    """An adventure's tags as its owner sees them everywhere: one spelling
    for each, on the cards as on the filter."""
    known = user.__dict__.get("_tag_spellings")
    if known is None:
        known = user.__dict__["_tag_spellings"] = spellings(user)
    return [known.get(t.casefold(), t) for t in adventure.tag_list]


def tag_counts(user) -> list[dict]:
    """Every tag on the user's own adventures with how many carry it, most used first."""
    count: dict[str, int] = {}
    shown = spellings(user)
    for a in Adventure.objects.filter(owner=user).exclude(tags="").only("tags"):
        for tag in a.tag_list:
            count[tag.casefold()] = count.get(tag.casefold(), 0) + 1
    return [
        {"name": shown[k], "count": count[k]} for k in sorted(count, key=lambda k: (-count[k], k))
    ]


def tags_of(user) -> list[str]:
    return [t["name"] for t in tag_counts(user)]


def size_counts(user) -> dict[str, int]:
    rows = Adventure.objects.filter(owner=user).exclude(size="").values_list("size", flat=True)
    count = dict.fromkeys(SIZES, 0)
    for size in rows:
        if size in count:
            count[size] += 1
    return count


def has_tags(adventure, tags, size: str = "") -> bool:
    """Whether it carries every one of these tags, and is of this size if one is given."""
    own = {t.casefold() for t in adventure.tag_list}
    return all(t.casefold() in own for t in tags) and (not size or adventure.size == size)


def retag(user, adventure, add=(), remove=(), size=None) -> bool:
    """Put tags on one of the user's adventures and take others off; `size`
    sets the ready-made one ("" for neither, None to leave it). Says whether
    anything changed."""
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    if size is not None and size not in ("", *SIZES):
        raise BucketError(_("That is not one of the two."))
    gone = {t.casefold() for t in tidy_tags_loose(remove)}
    kept = [t for t in adventure.tag_list if t.casefold() not in gone]
    tags = ", ".join(tidy_tags([*kept, *as_spelled(user, tidy_tags_loose(add))]))
    new_size = adventure.size if size is None else size
    if tags == adventure.tags and new_size == adventure.size:
        return False
    adventure.tags, adventure.size = tags, new_size
    adventure.save(update_fields=["tags", "size", "updated"])
    return True


def tidy_tags_loose(names) -> list[str]:
    """As tidy_tags, for a list that is not one adventure's: any number of them."""
    out = []
    for name in names:
        out += tidy_tags([name])
    return out


def rename_tag(user, old: str, new: str) -> int:
    """Give a tag another name on every adventure of the user's that has it,
    or take it off them all when `new` is empty. An adventure that already has
    the new one keeps it once. No adventure is deleted. Says how many changed."""
    old = " ".join(old.split()).casefold()
    (new,) = tidy_tags([new]) or [""]
    if new and new.casefold() != old:
        # Joining another tag: that one's spelling stays.
        (new,) = as_spelled(user, [new])
    changed = 0
    for a in Adventure.objects.filter(owner=user).exclude(tags=""):
        tags = a.tag_list
        if old not in [t.casefold() for t in tags]:
            continue
        swapped = [new if t.casefold() == old else t for t in tags]
        a.tags = ", ".join(tidy_tags(swapped))
        a.save(update_fields=["tags", "updated"])
        changed += 1
    return changed


MAX_STARRED = 40


def starred_of(user, adventure) -> list:
    """The starred places the owner linked to it, for the owner alone: anyone
    else who may see the adventure gets none."""
    if adventure.owner_id != user.pk:
        return []
    return [t for t in adventure.starred_places.all() if t.author_id == user.pk]


def link_starred(user, adventure, add=(), remove=()) -> tuple[list, list]:
    """Link the user's own starred places to their own adventure, and unlink
    others. Nothing moves or is copied. Says which were added and which taken
    off; an id that isn't one of the user's places is refused."""
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    add, remove = _ids(add), _ids(remove)
    own = {t.pk: t for t in Tip.objects.filter(author=user, pk__in={*add, *remove})}
    if any(pk not in own for pk in add):
        raise BucketError(_("That isn't one of your starred places."))
    there = set(adventure.starred_places.values_list("pk", flat=True))
    new = [own[pk] for pk in add if pk not in there]
    gone = [own[pk] for pk in remove if pk in there and pk in own]
    if len(there) + len(new) - len(gone) > MAX_STARRED:
        raise BucketError(
            _("An adventure takes %(n)s starred places at most.") % {"n": MAX_STARRED}
        )
    adventure.starred_places.add(*new)
    adventure.starred_places.remove(*gone)
    return new, gone


def _ids(values) -> list[int]:
    out = []
    for value in values or ():
        try:
            pk = int(value)
        except (TypeError, ValueError) as exc:
            raise BucketError(_("That isn't one of your starred places.")) from exc
        if pk not in out:
            out.append(pk)
    return out


def set_done(user, adventure, done: bool) -> Adventure:
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    if done:
        adventure.status = Open.DONE
    else:
        adventure.status = Open.PLANNED if adventure.trip_id else Open.SOMEDAY
    adventure.save(update_fields=["status", "updated"])
    return adventure


def invitable(user, adventure):
    """People the owner can ask: those they follow or who follow them
    (approved), not asked already, and not blocked either way."""
    approved = Follow.Status.APPROVED
    ids = set(
        Follow.objects.filter(follower=user, status=approved).values_list("followed_id", flat=True)
    ) | set(
        Follow.objects.filter(followed=user, status=approved).values_list("follower_id", flat=True)
    )
    ids -= set(adventure.interests.values_list("user_id", flat=True))
    ids -= blocked_ids(user)
    return get_user_model().objects.filter(pk__in=ids).select_related("person").order_by("username")


@transaction.atomic
def invite(user, adventure, target) -> AdventureInterest:
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    if not invitable(user, adventure).filter(pk=target.pk).exists():
        # The same answer for a stranger, someone already asked and someone
        # who has blocked the owner.
        raise BucketError(_("You can't invite that person."))
    if adventure.interests.count() >= MAX_PEOPLE:
        raise BucketError(_("An adventure can have %(max)s people at most.") % {"max": MAX_PEOPLE})
    return AdventureInterest.objects.create(
        adventure=adventure, user=target, status=Interest.INVITED, invited_by=user
    )


# --- An invite link ------------------------------------------------------------
# For sending in a chat: whoever opens it sees the adventure's title, place and
# months, and can say they'd join, making an account first if they have none.

SESSION_KEY = "travel_adventure_link"


def share_link(user, adventure) -> str:
    """The adventure's invite link, made the first time it is asked for."""
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    if adventure.status == Open.DONE:
        raise BucketError(_("That one is done already."))
    if not adventure.share_token:
        adventure.share_token = new_token()
        adventure.save(update_fields=["share_token"])
    return adventure.share_token


def stop_link(user, adventure) -> None:
    """Turn the link off. One made later is a new link; the old one stays dead."""
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    adventure.share_token = None
    adventure.save(update_fields=["share_token"])


def by_link(token: str) -> Adventure | None:
    if not token:
        return None
    return (
        Adventure.objects.filter(share_token=token)
        .exclude(status=Open.DONE)
        .select_related("place", "owner__person")
        .first()
    )


def from_session(request) -> Adventure | None:
    """The adventure whose link this visitor opened before signing up or in."""
    found = by_link(request.session.get(SESSION_KEY, ""))
    # A made-up account's link never brings in someone new: they would be real.
    return None if found is None or wall.is_test(found.owner) else found


def link_for(viewer, token: str) -> Adventure | None:
    """The adventure behind a link, if this person (or visitor) may open it:
    never across the wall between made-up accounts and real people."""
    found = by_link(token)
    return found if found is not None and wall.same_side(viewer, found.owner) else None


@transaction.atomic
def join_by_link(user, adventure, note: str = "") -> tuple[AdventureInterest, bool]:
    """Someone who opened the link says they'd join. From then on they see the
    adventure, as if the owner had asked them. Returns the row and whether the
    owner should hear of it."""
    if adventure.owner_id == user.pk:
        raise BucketError(_("It's your own adventure."))
    if adventure.owner_id in blocked_ids(user):
        raise services.NotFound(_("No such adventure."))
    row = adventure.interests.filter(user=user).first()
    if row is None:
        if adventure.interests.count() >= MAX_PEOPLE:
            raise BucketError(_("That one has enough people for now."))
        row = AdventureInterest(adventure=adventure, user=user, invited_by=adventure.owner)
    tell = row.status != Interest.IN or row.pk is None
    row.status, row.answered_at = Interest.IN, timezone.now()
    row.note = " ".join((note or "").split())[:200] or row.note
    row.save()
    return row, tell


def remove_person(user, adventure, target_id: int):
    """The owner takes someone off: an invitation, or an offer to join."""
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    adventure.interests.filter(user_id=target_id).delete()


# --- A friend's answer ---------------------------------------------------------


@transaction.atomic
def answer(user, adventure, joining: bool, note: str = "") -> tuple[AdventureInterest | None, bool]:
    """Say you'd join, or that you wouldn't. Returns the row (None when an
    uninvited offer is taken back) and whether the owner should hear of it."""
    if adventure.owner_id == user.pk:
        raise BucketError(_("It's your own adventure."))
    if not can_see(user, adventure):
        raise services.NotFound(_("No such adventure."))
    if adventure.status == Open.DONE:
        raise BucketError(_("That one is done already."))
    row = adventure.interests.filter(user=user).first()
    note = " ".join((note or "").split())[:200]
    if not joining:
        if row is None:
            return None, False
        if row.invited_by_id is None:
            row.delete()  # an offer nobody asked for: just take it back
            return None, False
        row.status, row.note, row.answered_at = Interest.DECLINED, "", timezone.now()
        row.save()
        return row, False
    if row is None:
        if adventure.interests.count() >= MAX_PEOPLE:
            raise BucketError(_("That one has enough people for now."))
        row = AdventureInterest(adventure=adventure, user=user)
    tell = row.status != Interest.IN or row.pk is None
    row.status, row.note, row.answered_at = Interest.IN, note, timezone.now()
    row.save()
    return row, tell


# --- Where it could fit --------------------------------------------------------


def _busy(user, start: date, end: date) -> list[tuple[date, date, str]]:
    """The user's confirmed and tentative stays in a span, merged where they
    touch. Ideas don't count: they're no firmer than the adventure."""
    stays = (
        Stay.objects.filter(
            Q(person__user=user) | Q(companions__user=user),
            status__in=(Status.CONFIRMED, Status.TENTATIVE),
            end_date__gte=start,
            start_date__lte=end,
        )
        .distinct()
        .select_related("place")
        .order_by("start_date", "end_date")
    )
    out: list[list] = []
    for s in stays:
        if out and s.start_date <= out[-1][1]:
            if s.end_date > out[-1][1]:
                out[-1][1], out[-1][3] = s.end_date, s.place.name
        else:
            out.append([s.start_date, s.end_date, s.place.name, s.place.name])
    return [(a, b, first, last) for a, b, first, last in out]


def _seasons(months: list[int], start: date, end: date) -> list[tuple[date, date]]:
    """The runs of days in start..end that fall in the given months."""
    if not months:
        return [(start, end)]
    wanted, out, day = set(months), [], start
    while day <= end:
        first_next = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
        last = min(first_next - timedelta(days=1), end)
        if day.month in wanted:
            if out and out[-1][1] + timedelta(days=1) == day:
                out[-1] = (out[-1][0], last)
            else:
                out.append((day, last))
        day = first_next
    return out


def fits(user, adventure, today: date | None = None, most: int = 3) -> list[dict]:
    """Stretches in the user's plans with room for the adventure: long enough,
    in a month that suits it, and in its year if it has one. Soonest first."""
    today = today or timezone.localdate()
    start, end = today + timedelta(days=14), today + timedelta(days=HORIZON)
    if adventure.year:
        start, end = max(start, date(adventure.year, 1, 1)), min(end, date(adventure.year, 12, 31))
    if end <= start:
        return []
    if adventure.trip_id:
        return []  # already a trip: its dates are the trip's to decide
    if not adventure.days:
        return []  # no length, no way to tell which stretch is long enough: see needs_length
    need = adventure.days
    busy = _busy(user, start, end)
    free, cursor, after = [], start, ""
    for a, b, first, last in busy:
        if a > cursor:
            free.append((cursor, a, after, first))
        if b >= cursor:
            cursor, after = b, last
    if cursor < end:
        free.append((cursor, end, after, ""))
    out = []
    for a, b, after, before in free:
        for s, e in _seasons(adventure.good_months, a, b):
            if (e - s).days >= need:
                out.append(
                    {
                        "start": s,
                        "end": e,
                        "days": (e - s).days,
                        "after": after if s == a else "",
                        "before": before if e == b else "",
                    }
                )
    return out[:most]


def needs_length(adventure) -> bool:
    """No dates are suggested for want of a length, and nothing else."""
    return not adventure.days and adventure.status == Open.SOMEDAY and not adventure.trip_id


# --- Making it a trip ----------------------------------------------------------


def joiners(adventure):
    return [i for i in adventure.interests.all() if i.status == Interest.IN]


@transaction.atomic
def plan(
    user,
    adventure,
    start: date | None = None,
    end: date | None = None,
    together: bool = False,
    channel: str = "web",
) -> tuple[Trip, list]:
    """Turn an adventure into a trip of the owner's. With dates and a place
    it gets a first, tentative stay. With `together` it becomes a group trip
    and everyone who said they'd join is invited to it. Returns the trip and
    the people invited."""
    if adventure.owner_id != user.pk:
        raise services.NotFound(_("No such adventure."))
    if adventure.trip_id:
        raise BucketError(_("This one is a trip already."))
    if bool(start) != bool(end):
        raise BucketError(_("Give both dates, or neither."))
    if start and end < start:
        raise BucketError(_("The end is before the start."))
    if start and not adventure.place_id:
        if adventure.region:
            raise BucketError(
                _(
                    "This one has a region and no place, and a stay needs a place: name "
                    "a place in %(region)s to put it on dates, or make the trip without dates."
                )
                % {"region": adventure.region}
            )
        raise BucketError(_("Give the adventure a place before putting it on dates."))
    if together and not billing.has_feature(user, "group_trips"):
        raise BucketError(_("Starting a group trip is part of Plus."))
    trip = Trip.objects.create(owner=user, title=adventure.title, notes=adventure.notes)
    trip.planned_stays = []
    if start:
        # One tentative stay for each place, in order, the nights shared out
        # evenly (the first places get the odd ones).
        places = adventure.places
        nights = (end - start).days
        if nights < len(places) - 1:
            raise BucketError(
                _("%(places)s places don't fit in %(nights)s nights: give a longer stretch.")
                % {"places": len(places), "nights": nights}
            )
        each, extra = divmod(nights, len(places))
        day = start
        for n, place in enumerate(places):
            until = end if n == len(places) - 1 else day + timedelta(days=each + (n < extra))
            data = services.with_model_defaults(
                Stay,
                {
                    "person": user.person.pk,
                    "place_id": place.pk,
                    "title": adventure.title,
                    "start_date": day,
                    "end_date": until,
                    "date_precision": "about",
                    "status": Status.TENTATIVE,
                    "trip": trip.pk,
                },
            )
            trip.planned_stays.append(services.save_stay(user, data, channel=channel))
            day = until
    invited = []
    if together:
        group.start(user, trip)
        if adventure.place_id and not trip.stops.exists():
            for place in adventure.places:
                group.add_stop(user, trip, place)
        for interest in joiners(adventure):
            try:
                group.invite_user(user, trip, interest.user)
            except group.GroupError:
                continue  # no longer connected, or the trip is full
            invited.append(interest.user)
    adventure.trip, adventure.status = trip, Open.PLANNED
    adventure.save(update_fields=["trip", "status", "updated"])
    return trip, invited


# --- For the page, the connector and the export ----------------------------------


def export_for(user) -> dict:
    return {
        "adventures": [
            {
                "title": a.title,
                "notes": a.notes,
                "link": a.link,
                "place": str(a.place) if a.place_id else "",
                "places": [str(p) for p in a.places],
                "region": a.region,
                "months": a.month_list,
                "season": a.season,
                "days": a.days,
                "days_max": a.days_max,
                "tags": a.tag_list,
                "size": a.size,
                "starred_places": [t.title for t in starred_of(user, a)],
                "year": a.year,
                "openness": a.openness,
                "status": a.status,
                "trip": a.trip.title if a.trip_id else "",
                "created": a.created.isoformat(),
                "people": [
                    {"user": i.user.username, "status": i.status, "note": i.note}
                    for i in a.interests.all()
                ],
                "research": getattr(a, "research", None) and a.research.data or None,
            }
            for a in mine(user).select_related("research")
        ],
        "asked_for_ideas": [
            {"text": i.text, "reply": i.reply, "options": i.options, "at": i.created.isoformat()}
            for i in user.idea_requests.all()
        ],
        "would_join": [
            {
                "adventure": i.adventure.title,
                "of": i.adventure.owner.username,
                "status": i.status,
                "note": i.note,
            }
            for i in AdventureInterest.objects.filter(user=user).select_related("adventure__owner")
        ],
    }
