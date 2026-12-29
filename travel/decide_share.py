"""Comparing a decision's options with named people.

The owner asks people they know to look at ONE decision. A guest sees its
question, dates, options and routes, says which they would go for (with a
short why) and can put an option forward. Only the owner adds, changes,
removes or chooses options, and choosing makes stays for the owner alone.

`view` is the whole of what a guest is ever given, and the owner is shown
the same thing before asking anyone. Who may see it is decided in
travel/access.py (`decision_role`).
"""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext as _

from . import access, decide, wall
from .dates import format_dates
from .geo import distance_km
from .models import Change, Follow
from .models_decide import (
    Decision,
    DecisionShare,
    Option,
    OptionPreference,
    OptionSuggestion,
)
from .services import NotFound, ServiceError

LOGGED_AS = "preference"  # in the log of changes; the item is the decision
MAX_GUESTS = 12
MAX_OPEN_SUGGESTIONS = 5  # per guest, per decision


class ShareError(ServiceError):
    pass


def _fail(message):
    raise ShareError(message, {"__all__": [message]})


# --- Who -----------------------------------------------------------------------


def for_guest(user, ref) -> Decision:
    """Someone else's decision this user was asked to compare, by code.
    Anything else reads as not there."""
    found = access.shared_decisions(user).filter(code=str(ref)).first()
    if found is None:
        raise NotFound(_("No such decision."))
    return found


def guests(decision: Decision) -> list:
    return [s.user for s in decision.shares.select_related("user__person")]


def invitable(owner, decision: Decision):
    """People the owner can ask: those they follow or who follow them
    (approved), not asked already, and not blocked either way."""
    approved = Follow.Status.APPROVED
    ids = set(
        Follow.objects.filter(follower=owner, status=approved).values_list("followed_id", flat=True)
    ) | set(
        Follow.objects.filter(followed=owner, status=approved).values_list("follower_id", flat=True)
    )
    ids -= set(decision.shares.values_list("user_id", flat=True))
    ids -= wall.unreachable_ids(owner)
    ids.discard(owner.pk)
    return get_user_model().objects.filter(pk__in=ids).select_related("person").order_by("username")


def _owned(owner, decision: Decision) -> None:
    if access.decision_role(owner, decision) != access.OWNER:
        raise NotFound(_("No such decision."))


@transaction.atomic
def share(owner, decision: Decision, people) -> list[DecisionShare]:
    """Ask these people to compare. The same refusal for a stranger, someone
    asked already and someone who blocked the owner."""
    _owned(owner, decision)
    people = list(people)
    empty = next((o for o in _shown_options(decision) if not o.stops.exists()), None)
    if empty is not None:
        _fail(_("Add a stop first: “%(option)s” has none.") % {"option": empty.title})
    if not people:
        _fail(_("Choose who to compare with."))
    for person in people:
        if not access.can_compare_with(owner, person):
            _fail(_("You can't compare with that person."))
    asked = set(decision.shares.values_list("user_id", flat=True))
    new = [p for p in people if p.pk not in asked]
    if len(asked) + len(new) > MAX_GUESTS:
        _fail(_("You can compare with %(max)s people at most.") % {"max": MAX_GUESTS})
    return [DecisionShare.objects.create(decision=decision, user=p) for p in new]


def _forget(decision: Decision, users) -> None:
    """What these people said on the decision goes with their access, and with
    it what their own log of changes says of its options."""
    Change.objects.filter(user__in=users, kind=LOGGED_AS, item_id=decision.pk).delete()
    OptionPreference.objects.filter(option__decision=decision, user__in=users).delete()
    OptionSuggestion.objects.filter(
        decision=decision, by__in=users, status=OptionSuggestion.Status.OPEN
    ).delete()


@transaction.atomic
def stop(owner, decision: Decision, person=None) -> int:
    """Stop comparing, with one person or with everyone. At once: the next
    thing they open reads as not there."""
    _owned(owner, decision)
    rows = decision.shares.all()
    if person is not None:
        rows = rows.filter(user=person)
    users = list(rows.values_list("user_id", flat=True))
    _forget(decision, users)
    rows.delete()
    return len(users)


@transaction.atomic
def leave(user, decision: Decision) -> None:
    for_guest(user, decision.code)
    _forget(decision, [user.pk])
    decision.shares.filter(user=user).delete()


# --- What a guest says -----------------------------------------------------------


def _open(decision: Decision) -> None:
    if decision.status != Decision.Status.OPEN:
        _fail(_("This is no longer being decided."))


def _shown_options(decision: Decision) -> list[Option]:
    return [o for o in decide.options_of(decision) if o.status != Option.Status.ASIDE]


@transaction.atomic
def prefer(
    user, decision: Decision, option_pk, comment: str = "", channel: str = "web"
) -> OptionPreference:
    """One preference a person: saying it for another option moves it."""
    for_guest(user, decision.code)
    _open(decision)
    option = next((o for o in _shown_options(decision) if str(o.pk) == str(option_pk)), None)
    if option is None:
        raise NotFound(_("No such option."))
    before = _said(user, decision)
    OptionPreference.objects.filter(option__decision=decision, user=user).exclude(
        option=option
    ).delete()
    found, _made = OptionPreference.objects.update_or_create(
        option=option, user=user, defaults={"comment": " ".join(str(comment or "").split())[:200]}
    )
    _log(user, decision, channel, before, option.title)
    return found


@transaction.atomic
def unprefer(user, decision: Decision, channel: str = "web") -> None:
    for_guest(user, decision.code)
    held = OptionPreference.objects.filter(option__decision=decision, user=user)
    before, title = _said(user, decision), held.values_list("option__title", flat=True).first()
    held.delete()
    _log(user, decision, channel, before, title or "")


def _said(user, decision: Decision) -> dict | None:
    row = OptionPreference.objects.filter(option__decision=decision, user=user).first()
    return {"option": row.option_id, "comment": row.comment} if row else None


def _log(user, decision: Decision, channel: str, before, label: str) -> None:
    after = _said(user, decision)
    if after == before:
        return
    action = Change.Action.UPDATE if before and after else None
    Change.objects.create(
        user=user,
        channel=channel[:80],
        action=action or (Change.Action.CREATE if after else Change.Action.DELETE),
        kind=LOGGED_AS,
        item_id=decision.pk,
        label=label[:300],
        before=before,
        after=after,
    )


def undo(user, change: Change, channel: str = "web") -> dict:
    """Back to what they said before, for services.undo, which has checked
    that it is their latest change here. Refused like any other when they are
    no longer asked, or it is decided."""
    decision = access.shared_decisions(user).filter(pk=change.item_id).first()
    if decision is None:
        _fail(_("No such decision."))
    if change.before is None:
        unprefer(user, decision, channel)
    else:
        prefer(user, decision, change.before["option"], change.before["comment"], channel)
    return {"undone": change.action, "kind": change.kind, "id": decision.pk}


def suggest(user, decision: Decision, title: str, note: str = "") -> OptionSuggestion:
    for_guest(user, decision.code)
    _open(decision)
    title = " ".join(str(title or "").split())[:200]
    if not title:
        _fail(_("Say what you would suggest."))
    waiting = decision.suggestions.filter(by=user, status=OptionSuggestion.Status.OPEN)
    if waiting.count() >= MAX_OPEN_SUGGESTIONS:
        _fail(_("You have suggestions waiting here already."))
    return OptionSuggestion.objects.create(
        decision=decision, by=user, title=title, note=" ".join(str(note or "").split())[:300]
    )


def withdraw(user, decision: Decision, pk) -> None:
    for_guest(user, decision.code)
    decision.suggestions.filter(
        by=user, pk=decide._int(pk), status=OptionSuggestion.Status.OPEN
    ).delete()


@transaction.atomic
def answer(owner, decision: Decision, pk, take: bool, channel: str = "web") -> OptionSuggestion:
    """The owner makes a suggestion an option of theirs, or doesn't."""
    _owned(owner, decision)
    found = decision.suggestions.filter(
        pk=decide._int(pk), status=OptionSuggestion.Status.OPEN
    ).first()
    if found is None:
        raise NotFound(_("No such suggestion."))
    if take:
        if decision.options.count() >= decide.MAX_OPTIONS:
            _fail(_("This decision has as many options as it can hold."))
        last = decision.options.order_by("-position").first()
        found.option = Option.objects.create(
            decision=decision,
            title=found.title,
            position=(last.position + 1) if last else 0,
            added_via=channel,
        )
        found.status = OptionSuggestion.Status.TAKEN
        decide.record(decision, f"Added “{found.title}”, suggested by a guest")
    else:
        found.status = OptionSuggestion.Status.DECLINED
    found.save()
    return found


# --- What is shown ---------------------------------------------------------------


def _place(place) -> dict:
    return {"name": place.name, "country": place.country}


def _option(decision: Decision, option: Option) -> dict:
    """An option as a guest sees it: its name and its route. The distance is
    between its own stops only, never from the owner's other stays."""
    legs = decide.schedule(decision, option.stops.all())
    places = [leg.place for leg in legs]
    return {
        "id": option.pk,
        "title": option.title,
        "chosen": option.status == Option.Status.CHOSEN,
        "stops": [
            {
                "place": _place(leg.place),
                "nights": leg.nights,
                "start": leg.start.isoformat(),
                "end": leg.end.isoformat(),
                "dates": format_dates(leg.start, leg.end),
            }
            for leg in legs
        ],
        "nights": sum(leg.nights for leg in legs),
        "countries": sorted({p.country for p in places if p.country}),
        "km": round(sum(distance_km(a, b) for a, b in zip(places, places[1:], strict=False))),
    }


def _for_you(viewer, decision: Decision, options) -> dict[int, dict]:
    """What each option would mean for the viewer, from the viewer's own
    plans, follows and nationality only: never the owner's."""
    ctx = decide._Context(viewer, decision)
    out = {}
    for option in options:
        legs = decide.schedule(decision, option.stops.all())
        mine = decide._as_stays(viewer, legs)
        people, days = decide._meetings(ctx, mine)
        out[option.pk] = {
            "clashes": decide._clashes(ctx, mine),
            "schengen": decide.schengen_days(ctx, mine) if mine else None,
            "people": people,
            "friend_days": days,
        }
    return out


def waiting(user) -> list[Decision]:
    """Open decisions the user was asked about and hasn't answered."""
    return list(
        access.shared_decisions(user)
        .filter(status=Decision.Status.OPEN)
        .exclude(options__preferences__user=user)
        .select_related("owner__person")
        .distinct()
    )


def view(decision: Decision, viewer=None) -> dict:
    """Everything a guest is given, and nothing else. With no viewer it is
    the owner's preview of exactly that."""
    options = _shown_options(decision)
    mine = None
    # A guest is never told how many others answered: that says others were asked.
    if viewer is not None:
        mine = OptionPreference.objects.filter(option__in=options, user=viewer).first()
    yours = _for_you(viewer, decision, options) if viewer is not None else {}
    rows = []
    for option in options:
        row = _option(decision, option)
        if viewer is not None:
            row["for_you"] = yours[option.pk]
        rows.append(row)
    return {
        "code": decision.code,
        "title": decision.title,
        "by": decision.owner.person.name,
        "status": decision.status,
        "status_label": str(decision.get_status_display()),
        "start": decision.start_date.isoformat(),
        "end": decision.end_date.isoformat(),
        "dates": format_dates(decision.start_date, decision.end_date),
        "nights": decision.nights,
        "options": rows,
        "your_preference": (
            {"option_id": mine.option_id, "comment": mine.comment} if mine else None
        ),
        "your_suggestions": [
            {
                "id": s.pk,
                "title": s.title,
                "note": s.note,
                "status": s.status,
                "status_label": str(s.get_status_display()),
            }
            for s in (decision.suggestions.filter(by=viewer) if viewer is not None else [])
        ],
    }


def for_owner(decision: Decision) -> dict:
    """What the owner sees of the comparing: who, what each said, what was
    put forward."""
    said = OptionPreference.objects.filter(option__decision=decision).select_related(
        "user__person", "option"
    )
    return {
        "with": [
            {"id": u.pk, "name": u.person.name, "colour": u.person.colour} for u in guests(decision)
        ],
        "preferences": [
            {
                "option_id": p.option_id,
                "option": p.option.title,
                "name": p.user.person.name,
                "comment": p.comment,
            }
            for p in said
        ],
        "suggestions": [
            {
                "id": s.pk,
                "title": s.title,
                "note": s.note,
                "by": s.by.person.name,
                "status": s.status,
                "status_label": str(s.get_status_display()),
            }
            for s in decision.suggestions.select_related("by__person")
        ],
    }


# --- Export ----------------------------------------------------------------------


def export_for(user) -> dict:
    """The comparing in the account export: who the user asked and what was
    said on their decisions, and what they said on other people's."""
    own = Decision.objects.filter(owner=user).filter(
        Q(shares__isnull=False) | Q(suggestions__isnull=False)
    )
    return {
        "compared_with_others": [
            {"decision": d.title, "code": d.code, **for_owner(d)} for d in own.distinct()
        ],
        "asked_to_compare": [
            {
                "decision": d.title,
                "preference": next(
                    (
                        {"option": p.option.title, "comment": p.comment}
                        for p in OptionPreference.objects.filter(
                            option__decision=d, user=user
                        ).select_related("option")
                    ),
                    None,
                ),
                "suggestions": [
                    {"title": s.title, "note": s.note, "status": s.status}
                    for s in d.suggestions.filter(by=user)
                ],
            }
            for d in access.shared_decisions(user)
        ],
    }
