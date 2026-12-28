"""Everything a user has in the app, as JSON (export), and deleting it all
(milestone F2)."""

from django.conf import settings
from django.core import serializers
from django.db import transaction
from django.db.models import Q
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from . import (
    bucket,
    budgets,
    claims,
    costs,
    decide,
    decide_share,
    group,
    history,
    loans,
    notes,
    now,
    tips,
)
from .models import (
    AgentRun,
    Audience,
    Booking,
    Change,
    Draft,
    Event,
    Expense,
    Finding,
    Follow,
    KnownPerson,
    KnownPlace,
    Person,
    Place,
    ReachOut,
    ShareOverride,
    Stay,
    StayPermit,
    Subscription,
    Trip,
)

# Secrets that stay out of the file even though they're the user's own.
SECRET_FIELDS = {"calendar_key"}


def _rows(qs) -> list[dict]:
    rows = serializers.serialize("python", qs)
    for row in rows:
        for key in SECRET_FIELDS & set(row["fields"]):
            del row["fields"][key]
    return [{"model": r["model"].split(".")[-1], "id": r["pk"], **r["fields"]} for r in rows]


def export(user) -> dict:
    people = Person.objects.filter(Q(user=user) | Q(owner=user))
    stays = Stay.objects.filter(person__in=people)
    events = Event.objects.filter(person__in=people)
    known = KnownPerson.objects.filter(owner=user)
    place_ids = set(stays.values_list("place_id", flat=True)) | set(
        events.exclude(place=None).values_list("place_id", flat=True)
    )
    place_ids |= set(KnownPlace.objects.filter(known__in=known).values_list("place_id", flat=True))
    if user.profile.home_base_id:
        place_ids.add(user.profile.home_base_id)
    return {
        "exported_at": timezone.now().isoformat(),
        "account": {
            "username": user.username,
            "email": user.email,
            "date_joined": user.date_joined.isoformat(),
        },
        "profile": _rows([user.profile])[0],
        "people": _rows(people),
        "places": _rows(Place.objects.filter(pk__in=place_ids)),
        "stays": _rows(stays),
        "events": _rows(events),
        "trips": _rows(Trip.objects.filter(owner=user)),
        "bookings": _rows(Booking.objects.filter(owner=user)),
        "expenses": _rows(Expense.objects.filter(owner=user)),
        "following": [
            {"user": f.followed.username, "status": f.status, "level": f.level}
            for f in Follow.objects.filter(follower=user).select_related("followed")
        ],
        "followers": [
            {"user": f.follower.username, "status": f.status, "level": f.level}
            for f in Follow.objects.filter(followed=user).select_related("follower")
        ],
        "groups": [
            {"name": g.name, "members": [m.follower.username for m in g.members.all()]}
            for g in Audience.objects.filter(owner=user).prefetch_related("members__follower")
        ],
        "group_levels": _rows(ShareOverride.objects.filter(audience__owner=user)),
        "people_i_know": _rows(known),
        "people_i_know_places": _rows(KnownPlace.objects.filter(known__in=known)),
        "reach_outs": _rows(ReachOut.objects.filter(known__in=known)),
        "drafts": _rows(Draft.objects.filter(user=user)),
        "change_history": _rows(Change.objects.filter(user=user)),
        "subscription": _rows(Subscription.objects.filter(user=user)),
        "to_do": _rows(Finding.objects.filter(user=user)),
        "stay_limits": _rows(StayPermit.objects.filter(owner=user)),
        "research_runs": _rows(AgentRun.objects.filter(user=user)),
        "group_trips": group.export_for(user),
        "undecided_plans": decide.export_for(user),
        "comparing_options_together": decide_share.export_for(user),
        "travel_history": history.export_for(user),
        "group_costs": costs.export_for(user),
        "current_city": now.export_for(user),
        **tips.export_for(user),
        **notes.export_for(user),
        "bucket_list": bucket.export_for(user),
        **claims.export_for(user),
        **budgets.export_for(user),
        **loans.export_for(user),
    }


@transaction.atomic
def delete_account(user) -> None:
    """Delete the user and everything of theirs: plans, contacts, trips,
    money, follows, tokens. Shared places stay (they hold no personal data).

    A group trip they organise is not taken from the others: it passes to
    the member who joined first, and is only deleted if nobody else is on it.
    Shared costs they paid or had a share of stay with the others, under
    "Someone who left". That holds for a pot or group trip they have ended
    too: it stays ended, and passes to the member who joined first, so what
    the others spent and owe each other there does not change. And a cost
    someone privately split with them stays split, the same way."""
    from .models_costs import TripCost

    for trip in Trip.objects.filter(owner=user, shared=True):
        heir = group.joined(trip).exclude(user=user).first()
        if heir is not None:
            group.hand_over(user, trip, heir)
    for trip in Trip.objects.filter(owner=user, shared=False):
        heir = group.joined(trip).exclude(user=user).exclude(user__isnull=True).first()
        if heir is not None and TripCost.objects.filter(trip=trip).exists():
            group._pass_to(user, trip, heir)
    _keep_shared_costs(user)
    _keep_splits(user)
    user.delete()


LEFT_COLOUR = "#7d7767"  # graphite: nobody's choice, and not theirs
SPLIT_LISTS = ("split_with", "settled_with", "lost_with")


def _keep_splits(user) -> None:
    """A cost someone else keeps, split with this person or paid by them, is
    that other person's own record: it stays split as it was. In the person's
    place comes a stand-in that belongs to its owner and reads "Someone who
    left", without their name. One for each owner, so what they owe there
    adds up as before, and two people who left stay two."""
    me = user.person
    named = Q(paid_by=me)
    for field in SPLIT_LISTS:
        named |= Q(**{field: me})
    expenses = Expense.objects.filter(named).exclude(owner=user).select_related("owner").distinct()
    stand_ins: dict[int, Person] = {}
    for e in expenses:
        if e.owner_id not in stand_ins:
            with translation.override(e.owner.profile.language or settings.LANGUAGE_CODE):
                name = _("Someone who left")
            stand_ins[e.owner_id] = Person.objects.create(
                owner=e.owner, name=name, colour=LEFT_COLOUR, left=True
            )
        other = stand_ins[e.owner_id]
        for field in SPLIT_LISTS:
            people = getattr(e, field)
            if people.filter(pk=me.pk).exists():
                people.add(other)
                people.remove(me)
        changes = {}
        if e.paid_by_id == me.pk:
            changes["paid_by"] = other
        if str(me.pk) in (e.split_parts or {}):
            changes["split_parts"] = _swapped(e.split_parts, me.pk, other.pk)
        if changes:
            Expense.objects.filter(pk=e.pk).update(**changes)
    # The owners' own logs too, so an earlier change can still be undone.
    for change in Change.objects.filter(user_id__in=list(stand_ins), kind="expense"):
        other = stand_ins[change.user_id]
        before = _in_log(change.before, me.pk, other.pk)
        after = _in_log(change.after, me.pk, other.pk)
        if (before, after) != (change.before, change.after):
            Change.objects.filter(pk=change.pk).update(before=before, after=after)


def _swapped(parts: dict, old: int, new: int) -> dict:
    return {str(new) if k == str(old) else k: v for k, v in parts.items()}


def _in_log(values: dict | None, old: int, new: int) -> dict | None:
    if not values:
        return values
    out = dict(values)
    for field in SPLIT_LISTS:
        if isinstance(out.get(field), list):
            out[field] = [new if pk == old else pk for pk in out[field]]
    if out.get("paid_by") == old:
        out["paid_by"] = new
    if isinstance(out.get("split_parts"), dict):
        out["split_parts"] = _swapped(out["split_parts"], old, new)
    return out


def _keep_shared_costs(user) -> None:
    """What was paid and owed in a pot or group trip belongs to everyone in
    it: one person leaving the site must not change what the others owe each
    other. So where the person paid a cost or has a share, their place stays,
    with no account behind it, and reads "Someone who left". Nothing that
    names them is kept."""
    from .models_group import TripMember

    left = TripMember.Status.LEFT
    for member in (
        TripMember.objects.filter(user=user)  # also where the pot or trip has ended
        .exclude(trip__owner=user)  # theirs alone by now: it goes with them
        .filter(Q(costs_paid__isnull=False) | Q(cost_shares__isnull=False))
        .distinct()
    ):
        if member.status == TripMember.Status.JOINED:
            group._take_out(member)
        member.user = None
        member.email = ""
        member.status = left
        member.muted = True
        member.save()
