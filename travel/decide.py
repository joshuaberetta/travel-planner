"""Undecided plans: weighing options (milestone L).

A decision is an open stretch of time with a question; its options are
routes to compare. Everything here is the owner's alone, and none of it
needs AI: the checks are arithmetic on dates and distances, the ratings are
typed in (or saved by the traveller's own assistant through the connector).

The shape is a tree with one trunk: an option branches off the plan at the
last fixed stay before the stretch and joins it again at the next one.
Choosing an option makes it the trunk (its stops become ordinary stays); the
others are kept, set aside. Every change saves a version, in one line of
history per decision, and any version can be put back.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import permutations

from django.db import transaction
from django.db.models import Q
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import ngettext

from . import access, agent_rules, known, plan_checks, services
from .dates import format_dates
from .geo import distance_km
from .language import ENGLISH
from .language import amount as show
from .models import Category, KnownPlace, Place, Status, Stay, Visibility
from .models_decide import (
    Decision,
    DecisionVersion,
    Option,
    OptionRating,
    OptionStop,
    Priority,
    Rating,
    Weight,
)
from .overlaps import NEARBY_KM
from .services import NotFound, ServiceError

# "Accessibility" means two different things, so it is two suggestions.
SUGGESTED = [
    _l("Getting around without a car"),
    _l("Hiking nearby"),
    _l("Easy remote work"),
    _l("Easy to walk around"),
    _l("Step-free access"),
    _l("Good food"),
    _l("Warm weather"),
    _l("Low cost"),
    _l("Few tourists"),
    _l("Direct flights"),
]
MAX_PRIORITIES = 20
MAX_OPTIONS = 12
MAX_STOPS = 12
MAX_VERSIONS = 200
COLLAPSE = timedelta(minutes=2)  # edits by one author this close together are one version
ORDER_STOPS = (2, 6)  # how many free stops an order comparison takes
FLIGHT_KMH, FLIGHT_EXTRA_H = 800, 0.75  # a rough flight: cruising speed, plus up and down

WEIGHT_POINTS = {Weight.MUST: 3, Weight.IMPORTANT: 2, Weight.NICE: 1, Weight.SKIP: 0}
RATING_POINTS = {Rating.STRONG: 1.0, Rating.FINE: 0.5, Rating.WEAK: 0.0, Rating.UNKNOWN: 0.0}


# --- Lookups -------------------------------------------------------------------


def decisions(user):
    return Decision.objects.filter(owner=user)


def get_decision(user, ref) -> Decision:
    """The user's own decision, by code or number. Anyone else's reads as
    not there."""
    found = decisions(user).filter(**services.by_ref(ref)).first()
    if found is None:
        raise NotFound(_("No such decision."))
    return found


def get_option(user, decision: Decision, pk) -> Option:
    found = decision.options.filter(pk=_int(pk)).first() if decision.owner_id == user.pk else None
    if found is None:
        raise NotFound(_("No such option."))
    return found


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def options_of(decision: Decision) -> list[Option]:
    return list(
        decision.options.prefetch_related("stops__place", "ratings").select_related("based_on")
    )


# --- Priorities ----------------------------------------------------------------


def english(display) -> str:
    """A choice's label for the history, which is kept in English (said.py)."""
    with translation.override(ENGLISH):
        return display().lower()


def standing(user):
    """What matters to the user in general: the list a new decision starts from."""
    return Priority.objects.filter(user=user, decision=None)


def priorities_of(decision: Decision) -> list[Priority]:
    return list(decision.priorities.all())


def add_priority(
    user, label: str, weight: str = Weight.IMPORTANT, note: str = "", decision=None, by="you"
):
    label = " ".join((label or "").split())[:80]
    if not label:
        raise ServiceError(
            _("Say what matters."), {"label": [_("Say what matters, in a few words.")]}
        )
    if weight not in Weight.values:
        raise ServiceError(_("Unknown weight."), {"weight": [_("Pick one of the weights.")]})
    if decision is not None and decision.owner_id != user.pk:
        raise NotFound(_("No such decision."))
    same = Priority.objects.filter(user=user, decision=decision, label__iexact=label).first()
    if same is not None:
        return same
    mine = Priority.objects.filter(user=user, decision=decision)
    if mine.count() >= MAX_PRIORITIES:
        raise ServiceError(
            _("Too many."),
            {"label": [_("%(max)s is the most. Remove one first.") % {"max": MAX_PRIORITIES}]},
        )
    priority = Priority.objects.create(
        user=user,
        decision=decision,
        label=label,
        weight=weight,
        note=(note or "").strip()[:200],
        position=mine.count(),
    )
    if decision is not None:
        record(decision, f"Added “{label}” to what matters", by)
    return priority


def get_priority(user, pk) -> Priority:
    found = Priority.objects.filter(user=user, pk=_int(pk)).select_related("decision").first()
    if found is None:
        raise NotFound(_("No such priority."))
    return found


def set_priority(user, priority: Priority, weight=None, note=None, by="you") -> Priority:
    if priority.user_id != user.pk:
        raise NotFound(_("No such priority."))
    if weight is not None:
        if weight not in Weight.values:
            raise ServiceError(_("Unknown weight."), {"weight": [_("Pick one of the weights.")]})
        priority.weight = weight
    if note is not None:
        priority.note = note.strip()[:200]
    priority.save()
    if priority.decision_id:
        record(
            priority.decision,
            f"“{priority.label}” is now: {english(priority.get_weight_display)}",
            by,
        )
    return priority


def remove_priority(user, priority: Priority, by="you") -> None:
    if priority.user_id != user.pk:
        raise NotFound(_("No such priority."))
    decision, label = priority.decision, priority.label
    priority.delete()
    if decision is not None:
        record(decision, f"Removed “{label}” from what matters", by)


# --- Decisions -----------------------------------------------------------------


def create_decision(user, form, by="you", channel="web") -> Decision:
    """Save a new decision from a valid form. It starts with a copy of the
    user's standing priorities, which it can then change for itself."""
    with transaction.atomic():
        decision = form.save(commit=False)
        decision.owner = user
        decision.save()
        for p in standing(user):
            Priority.objects.create(
                user=user,
                decision=decision,
                label=p.label,
                weight=p.weight,
                note=p.note,
                position=p.position,
            )
        record(decision, "Started", by)
    return decision


def update_decision(user, form, by="you") -> Decision:
    decision = form.save()
    record(decision, "Changed the question or its limits", by)
    return decision


def drop(user, decision: Decision, by="you") -> None:
    """Stop weighing it. Nothing is deleted; it can be picked up again."""
    if decision.status == Decision.Status.DECIDED:
        raise ServiceError(_("Already decided."), {"__all__": [_("Undo the choice first.")]})
    decision.status = Decision.Status.DROPPED
    decision.save(update_fields=["status", "updated"])
    record(decision, "Dropped", by)


def pick_up(user, decision: Decision, by="you") -> None:
    if decision.status == Decision.Status.DROPPED:
        decision.status = Decision.Status.OPEN
        decision.save(update_fields=["status", "updated"])
        record(decision, "Picked up again", by)


# --- Options and their stops ---------------------------------------------------


def save_option(user, decision: Decision, form, by="you", channel="web") -> Option:
    new = form.instance.pk is None
    if new and decision.options.count() >= MAX_OPTIONS:
        raise ServiceError(
            _("Too many options."),
            {"__all__": [_("%(max)s options is the most.") % {"max": MAX_OPTIONS}]},
        )
    option = form.save(commit=False)
    option.decision = decision
    if new:
        option.position = decision.options.count()
        option.added_via = channel[:40]
    option.save()
    record(
        decision, f"Added the option “{option.title}”" if new else f"Edited “{option.title}”", by
    )
    return option


def copy_option(user, option: Option, title: str = "", by="you") -> Option:
    """A variant to try: the same stops and ratings under a new name. It
    remembers what it was copied from (the first one, if that was a copy too)."""
    decision = option.decision
    if decision.options.count() >= MAX_OPTIONS:
        raise ServiceError(
            _("Too many options."),
            {"__all__": [_("%(max)s options is the most.") % {"max": MAX_OPTIONS}]},
        )
    with transaction.atomic():
        clone = Option.objects.create(
            decision=decision,
            title=(title or _("%(title)s (variant)") % {"title": option.title})[:200],
            notes=option.notes,
            cost=option.cost,
            position=decision.options.count(),
            based_on=option.based_on or option,
        )
        for s in option.stops.all():
            OptionStop.objects.create(
                option=clone,
                place=s.place,
                position=s.position,
                nights=s.nights,
                start_date=s.start_date,
                end_date=s.end_date,
                pinned=s.pinned,
            )
        for r in option.ratings.all():
            OptionRating.objects.create(
                option=clone,
                priority=r.priority,
                rating=r.rating,
                note=r.note,
                sources=r.sources,
                by=r.by,
            )
        record(decision, f"Copied “{option.title}” as “{clone.title}”", by)
    return clone


def delete_option(user, option: Option, by="you") -> None:
    if option.status == Option.Status.CHOSEN:
        raise ServiceError(_("It was chosen."), {"__all__": [_("Undo the choice first.")]})
    decision, title = option.decision, option.title
    option.delete()
    record(decision, f"Removed the option “{title}”", by)


def add_stop(
    user, option: Option, place: Place, nights=None, start=None, end=None, pinned=False, by="you"
) -> OptionStop:
    if option.stops.count() >= MAX_STOPS:
        raise ServiceError(
            _("Too many stops."),
            {"__all__": [_("%(max)s stops is the most.") % {"max": MAX_STOPS}]},
        )
    if start and end and end < start:
        raise ServiceError(_("Dates."), {"end_date": [_("The end is before the start.")]})
    stop = OptionStop.objects.create(
        option=option,
        place=place,
        position=option.stops.count(),
        nights=nights,
        start_date=start,
        end_date=end,
        pinned=bool(pinned and start),
    )
    record(option.decision, f"Added {place.name} to “{option.title}”", by)
    return stop


def update_stop(user, stop: OptionStop, nights, start, end, pinned, by="you") -> OptionStop:
    if start and end and end < start:
        raise ServiceError(_("Dates."), {"end_date": [_("The end is before the start.")]})
    stop.nights, stop.start_date, stop.end_date = nights, start, end
    stop.pinned = bool(pinned and start)
    stop.save()
    record(stop.option.decision, f"Changed {stop.place.name} in “{stop.option.title}”", by)
    return stop


def remove_stop(user, stop: OptionStop, by="you") -> None:
    option, name = stop.option, stop.place.name
    stop.delete()
    _renumber(option)
    record(option.decision, f"Removed {name} from “{option.title}”", by)


def move_stop(user, stop: OptionStop, direction: str, by="you") -> None:
    option = stop.option
    stops = list(option.stops.all())
    i = next(n for n, s in enumerate(stops) if s.pk == stop.pk)
    j = i - 1 if direction == "up" else i + 1
    if not 0 <= j < len(stops):
        return
    other = stops[j]
    stops[i], stops[j] = stops[j], stops[i]
    for n, s in enumerate(stops):
        if s.position != n:
            s.position = n
            s.save(update_fields=["position"])
    where = "before" if direction == "up" else "after"
    record(
        option.decision,
        f"Moved {stop.place.name} {where} {other.place.name} in “{option.title}”",
        by,
    )


def _renumber(option: Option) -> None:
    for n, s in enumerate(option.stops.all()):
        if s.position != n:
            s.position = n
            s.save(update_fields=["position"])


def set_aside(user, option: Option, reason: str = "", by="you") -> None:
    if option.status == Option.Status.CHOSEN:
        raise ServiceError(_("It was chosen."), {"__all__": [_("Undo the choice first.")]})
    option.status = Option.Status.ASIDE
    option.reason = (reason or "").strip()[:300]
    option.save(update_fields=["status", "reason"])
    record(option.decision, f"Set “{option.title}” aside", by)


def bring_back(user, option: Option, by="you") -> None:
    """An option that was set aside is in the running again. If another was
    chosen meanwhile, undo that choice first (`undo_choice`)."""
    if option.status != Option.Status.ASIDE:
        return
    if option.decision.status == Decision.Status.DECIDED:
        raise ServiceError(
            _("Already decided."),
            {"__all__": [_("Undo the choice first, then bring this one back.")]},
        )
    option.status = Option.Status.OPEN
    option.reason = ""
    option.save(update_fields=["status", "reason"])
    record(option.decision, f"Brought “{option.title}” back", by)


def save_rating(
    user, option: Option, priority: Priority, rating: str, note="", sources=None, by="you"
) -> tuple[OptionRating, bool]:
    """Rate an option on one priority. Returns (rating, saved): a rating the
    traveller set themselves is never overwritten by anyone else."""
    if rating not in Rating.values:
        raise ServiceError(
            _("Unknown rating."), {"rating": [_("Pick strong, fine, weak or unknown.")]}
        )
    if priority.decision_id != option.decision_id:
        raise ServiceError(
            _("Not on this decision."), {"priority": [_("Not one of its priorities.")]}
        )
    current = OptionRating.objects.filter(option=option, priority=priority).first()
    if current is not None and current.by == "you" and by != "you":
        return current, False
    values = {
        "rating": rating,
        "note": (note or "").strip()[:400],
        "sources": _sources(sources),
        "by": by[:40],
    }
    if current is None:
        current = OptionRating.objects.create(option=option, priority=priority, **values)
    else:
        for k, v in values.items():
            setattr(current, k, v)
        current.save()
    word = english(current.get_rating_display)
    record(option.decision, f"Rated “{option.title}” {word} on “{priority.label}”", by)
    return current, True


def _sources(sources) -> list:
    out = []
    for s in sources or []:
        if isinstance(s, dict) and str(s.get("url", "")).startswith(("http://", "https://")):
            out.append({"title": str(s.get("title") or "")[:200], "url": str(s["url"])[:500]})
    return out[:6]


# --- Dates: where each stop falls ----------------------------------------------


@dataclass
class Leg:
    """One stop of an option with the dates it would have."""

    stop: OptionStop
    start: date
    end: date

    @property
    def place(self):
        return self.stop.place

    @property
    def nights(self) -> int:
        return (self.end - self.start).days


def schedule(decision: Decision, stops) -> list[Leg]:
    """Dates for an option's stops, in order from the start of the stretch.
    A stop pinned to dates keeps them. Stops without a number of nights share
    what is left of the time evenly."""
    stops = list(stops)
    total = decision.nights or (decision.end_date - decision.start_date).days
    given = sum(_nights(s) or 0 for s in stops)
    loose = [s for s in stops if _nights(s) is None]
    share = max(1, (total - given) // len(loose)) if loose else 0
    legs, cursor = [], decision.start_date
    for s in stops:
        nights = _nights(s)
        if nights is None:
            nights = share
        start = s.start_date if s.pinned and s.start_date else cursor
        end = s.end_date if s.pinned and s.start_date and s.end_date else start + timedelta(nights)
        legs.append(Leg(s, start, end))
        cursor = end
    return legs


def _nights(stop) -> int | None:
    if stop.pinned and stop.start_date and stop.end_date:
        return (stop.end_date - stop.start_date).days
    return stop.nights


def around(user, decision: Decision) -> tuple[Stay | None, Stay | None]:
    """The fixed stays an option hangs between: the user's last stay that
    starts before the stretch (the one that ends latest) and the first one
    that starts after it."""
    mine = Stay.objects.filter(person=user.person).select_related("place")
    before = mine.filter(start_date__lt=decision.start_date).order_by("-end_date", "-pk").first()
    after = mine.filter(start_date__gte=decision.end_date).order_by("start_date", "pk").first()
    return before, after


# --- Checks: "if you chose this" -----------------------------------------------


class _Context:
    """What the checks for one user read, fetched once for all options."""

    def __init__(self, user, decision: Decision, today: date | None = None):
        self.user, self.decision = user, decision
        self.today = today or timezone.localdate()
        self.before, self.after = around(user, decision)
        self.radius = getattr(getattr(user, "profile", None), "overlap_radius_km", 50)
        g = access.grants(user)
        window = timedelta(days=60)
        self.theirs = [
            s
            for s in access.with_levels(
                user,
                access.visible_stays(user, g)
                .filter(
                    Q(person__user_id__in=list(g.follows)) | Q(person__owner=user),
                    end_date__gte=decision.start_date - window,
                    start_date__lte=decision.end_date + window,
                )
                .select_related("place", "person"),
                g,
            )
            if s.level >= access.Level.LOCATION
        ]
        self.known = list(
            KnownPlace.objects.filter(
                known__in=known.known_people(user).filter(muted=False)
            ).select_related("known__person", "place")
        )
        # The stays this decision's own choice made are the choice, not a clash with it.
        made = [
            row.get("id")
            for rows in decision.options.values_list("made_stays", flat=True)
            for row in rows or []
        ]
        self.mine = list(
            Stay.objects.filter(
                person=user.person,
                end_date__gte=decision.start_date - timedelta(agent_rules.WINDOW + 400),
            )
            .exclude(pk__in=made)
            .select_related("place")
        )
        profile = getattr(user, "profile", None)
        self.nationalities = profile.nationality_codes if profile else []


def _as_stays(user, legs) -> list[Stay]:
    """The option's stops as stays that are never saved: what the plan would
    hold if it were chosen."""
    return [
        Stay(
            person=user.person,
            place=leg.place,
            start_date=leg.start,
            end_date=leg.end,
            status=Status.TENTATIVE,
        )
        for leg in legs
    ]


def _route_km(ctx: _Context, places) -> int:
    points = [ctx.before.place] if ctx.before else []
    points += list(places)
    if ctx.after:
        points.append(ctx.after.place)
    return round(sum(distance_km(a, b) for a, b in zip(points, points[1:], strict=False)))


def _longest_hop(ctx: _Context, places) -> tuple[int, str]:
    points = ([ctx.before.place] if ctx.before else []) + list(places)
    if ctx.after:
        points.append(ctx.after.place)
    best = (0, "")
    for a, b in zip(points, points[1:], strict=False):
        km = round(distance_km(a, b))
        if km > best[0]:
            best = (km, f"{a.name} to {b.name}")
    return best


def schengen_days(ctx: _Context, hypothetical) -> dict | None:
    """The 90/180 count as if the option were chosen: the most days in the
    Schengen area in any 180-day window that touches the option's dates.
    None when the rule doesn't apply or the option stays outside the area.
    Read-only: the real findings on the to-do list are not touched."""
    # Without a nationality nobody can say the rule applies: not checked, never a count.
    if not ctx.nationalities or agent_rules.FREE_MOVEMENT & set(ctx.nationalities):
        return None
    if not any(s.place.country in agent_rules.SCHENGEN for s in hypothetical):
        return None
    inside = set()
    for s in [*ctx.mine, *hypothetical]:
        if s.place.country in agent_rules.SCHENGEN:
            inside.update(agent_rules._days(s))
    first = min(s.start_date for s in hypothetical)
    last = max(s.end_date for s in hypothetical)
    worst, worst_day = 0, None
    span = timedelta(agent_rules.WINDOW - 1)
    for d in sorted(x for x in inside if first <= x <= last + span):
        used = sum(1 for x in inside if d - span <= x <= d)
        if used > worst:
            worst, worst_day = used, d
    return {
        "days": worst,
        "limit": agent_rules.LIMIT,
        "over": worst > agent_rules.LIMIT,
        "close": agent_rules.WARN_AT <= worst <= agent_rules.LIMIT,
        "by": worst_day.isoformat() if worst_day else None,
        "known_nationality": bool(ctx.nationalities),
    }


def _meetings(ctx: _Context, hypothetical) -> tuple[list[dict], int]:
    """Who the user would be near, and how many days in all: people whose
    plans they can see, then people they know who live there."""
    rows, days, seen = [], 0, set()
    for mine in hypothetical:
        for theirs in ctx.theirs:
            start = max(mine.start_date, theirs.start_date)
            end = min(mine.end_date, theirs.end_date)
            if start > end:
                continue
            km = distance_km(mine.place, theirs.place)
            if km > NEARBY_KM:
                continue
            near = km <= ctx.radius
            if near:
                days += (end - start).days + 1
            rows.append(
                {
                    "name": theirs.person.name,
                    "colour": theirs.person.colour,
                    "place": mine.place.name,
                    "where": "here" if near else "nearby",
                    "km": round(km),
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "dates": format_dates(start, end),
                    "kind": "plans",
                }
            )
            seen.add((theirs.person_id, mine.place.pk))
        best = {}
        for kp in ctx.known:
            hit = known._compare(mine, kp, ctx.radius)
            if hit is None or (kp.known.person_id, mine.place.pk) in seen:
                continue
            where, km = hit
            current = best.get(kp.known_id)
            if current is None or known.ORDER[where] < known.ORDER[current[0]]:
                best[kp.known_id] = (where, km, kp)
        for where, km, kp in best.values():
            rows.append(
                {
                    "name": kp.known.person.name,
                    "colour": kp.known.person.colour,
                    "place": mine.place.name,
                    "where": where,
                    "km": km,
                    "start": mine.start_date.isoformat(),
                    "end": mine.end_date.isoformat(),
                    "dates": format_dates(mine.start_date, mine.end_date),
                    "kind": "lives",
                }
            )
    rows.sort(key=lambda r: (r["start"], r["name"]))
    return rows, days


def _clashes(ctx: _Context, hypothetical) -> list[dict]:
    found = []
    for h in hypothetical:
        for real in ctx.mine:
            problem = plan_checks.compare(h, real)
            if problem:
                found.append(
                    {
                        "kind": problem["kind"],
                        "nights": problem["shared_nights"],
                        "place": h.place.name,
                        "with": real.label,
                        "dates": format_dates(real.start_date, real.end_date),
                    }
                )
    return found


def checks(user, decision: Decision, option: Option, ctx: _Context | None = None) -> dict:
    """What choosing this option would mean, worked out from the plan as it
    is. Nothing is saved and nothing leaves the server."""
    ctx = ctx or _Context(user, decision)
    legs = schedule(decision, option.stops.all())
    hypothetical = _as_stays(user, legs)
    places = [leg.place for leg in legs]
    people, days = _meetings(ctx, hypothetical)
    hop_km, hop = _longest_hop(ctx, places)
    hop_hours = round(hop_km / FLIGHT_KMH + FLIGHT_EXTRA_H, 1) if hop_km > 300 else None
    nights = sum(leg.nights for leg in legs)
    wanted = decision.nights or (decision.end_date - decision.start_date).days
    last = legs[-1].end if legs else None
    return {
        "nights": nights,
        "wanted_nights": wanted,
        "ends": last.isoformat() if last else None,
        "runs_over": bool(last and last > decision.end_date),
        "km": _route_km(ctx, places) if places else 0,
        "countries": sorted({p.country for p in places if p.country}),
        "schengen": schengen_days(ctx, hypothetical) if hypothetical else None,
        "people": people,
        "friend_days": days,
        "clashes": _clashes(ctx, hypothetical),
        "cost": str(option.cost) if option.cost is not None else None,
        "over_budget": bool(
            option.cost is not None
            and decision.budget is not None
            and option.cost > decision.budget
        ),
        "longest_hop": {"km": hop_km, "between": hop, "hours": hop_hours} if hop_km else None,
        "over_flight": bool(
            hop_hours and decision.max_flight_hours and hop_hours > decision.max_flight_hours
        ),
    }


def all_checks(user, decision: Decision, options) -> dict[int, dict]:
    ctx = _Context(user, decision)
    return {o.pk: checks(user, decision, o, ctx) for o in options}


# --- Ranking -------------------------------------------------------------------


def rank(priorities, ratings: dict[int, dict[int, str]]) -> list[dict]:
    """Options in order of fit, by plain arithmetic on the ratings.

    `priorities` is [(id, label, weight)], `ratings` {option id: {priority
    id: rating}}. The rules: "unknown" never counts as good; a must-have
    rated weak is said out loud and puts the option below every option
    without one, whatever else it scores; and the answer is in words, not a
    number that looks more exact than it is. The same rules run in the
    browser (frontend/src/app/components/CompareRank.ts)."""
    rows = []
    for option_id, mine in ratings.items():
        points, breaks, catches, unknown, known_count = 0.0, [], [], [], 0
        for pid, label, weight in priorities:
            if weight == Weight.SKIP:
                continue
            rating = mine.get(pid, Rating.UNKNOWN)
            points += WEIGHT_POINTS[weight] * RATING_POINTS[rating]
            if rating == Rating.UNKNOWN:
                unknown.append(label)
                if weight == Weight.MUST:
                    catches.append(_("%(label)s: not known yet") % {"label": label})
                continue
            known_count += 1
            if rating == Rating.WEAK and weight == Weight.MUST:
                breaks.append(label)
            elif rating == Rating.WEAK and weight == Weight.IMPORTANT:
                catches.append(_("%(label)s: weak") % {"label": label})
        rows.append(
            {
                "option": option_id,
                "points": points,
                "breaks": breaks,
                "catches": catches,
                "unknown": unknown,
                "rated": known_count,
            }
        )
    rows.sort(key=lambda r: (bool(r["breaks"]), -r["points"], len(r["unknown"])))
    led = False
    for r in rows:
        if r["breaks"]:
            r["verdict"] = "Breaks a must-have"
        elif not r["rated"]:
            r["verdict"] = "Not rated yet"
        elif len(r["catches"]) == 1:
            r["verdict"] = "One catch"
        elif r["catches"]:
            r["verdict"] = f"{len(r['catches'])} catches"
        elif not led:
            r["verdict"], led = "Fits best", True
        else:
            r["verdict"] = "Fits well"
    return rows


def ranking(decision: Decision, options) -> list[dict]:
    priorities = [(p.pk, p.label, p.weight) for p in priorities_of(decision)]
    ratings = {o.pk: {r.priority_id: r.rating for r in o.ratings.all()} for o in options}
    return rank(priorities, ratings)


# --- The order of stops --------------------------------------------------------


def orders(user, decision: Decision, option: Option, ctx: _Context | None = None) -> list[dict]:
    """Up to three orders of the option's stops that really differ: the
    shortest way round, the one with the most days near friends, and the
    order as it is. Pinned stops stay where they are. Empty when there is
    nothing to compare (fewer than two free stops, or more than six)."""
    stops = list(option.stops.all())
    free = [i for i, s in enumerate(stops) if not s.pinned]
    if not ORDER_STOPS[0] <= len(free) <= ORDER_STOPS[1]:
        return []
    ctx = ctx or _Context(user, decision)
    scored = []
    for perm in permutations(free):
        order = list(stops)
        for slot, source in zip(free, perm, strict=True):
            order[slot] = stops[source]
        legs = schedule(decision, order)
        km = _route_km(ctx, [leg.place for leg in legs])
        _places, days = _meetings(ctx, _as_stays(user, legs))
        scored.append({"ids": [s.pk for s in order], "names": [s.place.name for s in order],
                       "km": km, "friend_days": days})  # fmt: skip
    current = scored[0]  # permutations() starts with the order as it is
    shortest = min(scored, key=lambda r: (r["km"], -r["friend_days"]))
    friendliest = max(scored, key=lambda r: (r["friend_days"], -r["km"]))
    out = []

    def add(row, reason):
        if all(row["ids"] != o["ids"] for o in out):
            out.append({**row, "reason": reason, "current": row["ids"] == current["ids"]})

    saved = current["km"] - shortest["km"]
    if saved > max(50, current["km"] * 0.03):
        add(
            shortest,
            _("Shortest way round: %(saved)s km less travel than now.") % {"saved": show(saved, 0)},
        )
    gained = friendliest["friend_days"] - current["friend_days"]
    if gained > 0:
        extra = friendliest["km"] - shortest["km"]
        if extra > 50:
            text = ngettext(
                "%(count)s more day near friends (%(km)s km more than the shortest).",
                "%(count)s more days near friends (%(km)s km more than the shortest).",
                gained,
            )
        else:
            text = ngettext(
                "%(count)s more day near friends.", "%(count)s more days near friends.", gained
            )
        add(friendliest, text % {"count": gained, "km": show(extra, 0)})
    if out:
        why = _("The order as it is.")
        if current["ids"] == shortest["ids"]:
            why = _("The order as it is: already the shortest.")
        add(current, why)
    return out[:3]


def apply_order(user, option: Option, ids, by="you") -> None:
    stops = {s.pk: s for s in option.stops.all()}
    ids = [_int(i) for i in ids]
    if sorted(ids) != sorted(stops):
        raise ServiceError(
            _("Not this option's stops."), {"__all__": [_("The stops have changed.")]}
        )
    for n, pk in enumerate(ids):
        if stops[pk].position != n:
            stops[pk].position = n
            stops[pk].save(update_fields=["position"])
    names = " → ".join(stops[pk].place.name for pk in ids)
    record(option.decision, f"Reordered “{option.title}”: {names}"[:300], by)


# --- Choosing ------------------------------------------------------------------


def choose(user, option: Option, reason: str = "", channel: str = "web", by="you") -> dict:
    """Make this option the plan: each stop becomes an ordinary stay
    (tentative, private), saved the way every stay is saved, so it is logged
    and can be undone. The other options are kept, set aside. Returns the
    stays and any clashes with what was already planned."""
    decision = option.decision
    if decision.owner_id != user.pk:
        raise NotFound(_("No such decision."))
    if decision.status == Decision.Status.DECIDED:
        raise ServiceError(_("Already decided."), {"__all__": [_("Undo the choice first.")]})
    legs = schedule(decision, option.stops.all())
    if not legs:
        raise ServiceError(
            _("No stops."), {"__all__": [_("Add at least one stop before choosing.")]}
        )
    made, warnings = [], []
    with transaction.atomic():
        for leg in legs:
            stay = services.save_stay(
                user,
                services.with_model_defaults(
                    Stay,
                    {
                        "person": user.person.pk,
                        "place_id": leg.place.pk,
                        "start_date": leg.start.isoformat(),
                        "end_date": leg.end.isoformat(),
                        "status": Status.TENTATIVE,
                        "visibility": Visibility.PRIVATE,
                        "category": Category.PERSONAL,
                    },
                ),
                channel=channel,
            )
            made.append(stay)
        for stay in made:
            warnings += plan_checks.issues_for_stay(stay)
        option.status = Option.Status.CHOSEN
        option.reason = (reason or "").strip()[:300]
        option.made_stays = [{"id": s.pk, "was": services.snapshot(s)} for s in made]
        option.save(update_fields=["status", "reason", "made_stays"])
        decision.options.filter(status=Option.Status.OPEN).exclude(pk=option.pk).update(
            status=Option.Status.ASIDE
        )
        decision.status = Decision.Status.DECIDED
        decision.save(update_fields=["status", "updated"])
        record(decision, f"Chose “{option.title}”", by)
    return {"stays": made, "warnings": _unique(warnings)}


def _unique(warnings) -> list:
    seen, out = set(), []
    for w in warnings:
        key = (w["kind"], tuple(sorted(s["id"] for s in w["stays"])))
        if key not in seen:
            seen.add(key)
            out.append(w)
    return out


def made_stays(option: Option) -> tuple[list[Stay], list[Stay]]:
    """(untouched, changed) stays made when the option was chosen. Ones the
    user has since deleted are in neither."""
    was = {row["id"]: row["was"] for row in option.made_stays or []}
    untouched, changed = [], []
    for stay in Stay.objects.filter(pk__in=was).select_related("place"):
        (untouched if services.snapshot(stay) == was[stay.pk] else changed).append(stay)
    return untouched, changed


def undo_choice(user, decision: Decision, channel: str = "web", by="you") -> dict:
    """Open the question again. Stays made from the choice are removed while
    they are as they were made; one the user has changed since (dates, a
    booking's worth of detail) is theirs now and is left, and named."""
    if decision.owner_id != user.pk:
        raise NotFound(_("No such decision."))
    chosen = decision.options.filter(status=Option.Status.CHOSEN).first()
    if decision.status != Decision.Status.DECIDED or chosen is None:
        raise ServiceError(_("Not decided."), {"__all__": [_("Nothing was chosen.")]})
    untouched, changed = made_stays(chosen)
    with transaction.atomic():
        for stay in untouched:
            services.delete(user, stay, channel)
        chosen.made_stays = []
        chosen.status = Option.Status.OPEN
        chosen.reason = ""
        chosen.save(update_fields=["made_stays", "status", "reason"])
        # The others were set aside by the choice, not by the traveller: back in the running.
        decision.options.filter(status=Option.Status.ASIDE, reason="").update(
            status=Option.Status.OPEN
        )
        decision.status = Decision.Status.OPEN
        decision.save(update_fields=["status", "updated"])
        record(decision, f"Opened the question again (was “{chosen.title}”)", by)
    return {"removed": len(untouched), "kept": changed}


# --- Version history -----------------------------------------------------------


def hours(value) -> int | float | None:
    """A limit in hours as plain data: 7 or 7.5."""
    if value is None:
        return None
    return int(value) if value == int(value) else float(value)


def snapshot(decision: Decision) -> dict:
    """The whole decision as plain data."""
    return {
        "title": decision.title,
        "start_date": decision.start_date.isoformat(),
        "end_date": decision.end_date.isoformat(),
        "nights": decision.nights,
        "budget": str(decision.budget) if decision.budget is not None else None,
        "budget_currency": decision.budget_currency,
        "max_flight_hours": hours(decision.max_flight_hours),
        "notes": decision.notes,
        "status": decision.status,
        "priorities": [
            {
                "id": p.pk,
                "label": p.label,
                "weight": p.weight,
                "note": p.note,
                "position": p.position,
            }
            for p in decision.priorities.all()
        ],
        "options": [
            {
                "id": o.pk,
                "title": o.title,
                "notes": o.notes,
                "status": o.status,
                "reason": o.reason,
                "cost": str(o.cost) if o.cost is not None else None,
                "position": o.position,
                "based_on": o.based_on_id,
                "stops": [
                    {
                        "place_id": s.place_id,
                        "place": s.place.name,
                        "country": s.place.country,
                        "lat": s.place.lat,
                        "lng": s.place.lng,
                        "nights": s.nights,
                        "start_date": s.start_date.isoformat() if s.start_date else None,
                        "end_date": s.end_date.isoformat() if s.end_date else None,
                        "pinned": s.pinned,
                    }
                    for s in o.stops.select_related("place")
                ],
                "ratings": [
                    {
                        "priority": r.priority.label,
                        "rating": r.rating,
                        "note": r.note,
                        "sources": r.sources,
                        "by": r.by,
                    }
                    for r in o.ratings.select_related("priority")
                ],
            }
            for o in decision.options.all()
        ],
    }


def record(decision: Decision, summary: str, by: str = "you") -> DecisionVersion:
    """Save a version after a change. Changes by the same author within a
    couple of minutes become one version, so a burst of small edits doesn't
    flood the history; only the newest MAX_VERSIONS are kept."""
    by, summary = (by or "you")[:40], summary[:300]
    snap = snapshot(decision)
    last = decision.versions.first()
    if last is not None and last.by == by and timezone.now() - last.updated < COLLAPSE:
        if summary not in last.summary:
            last.summary = f"{last.summary}; {summary[0].lower()}{summary[1:]}"[:300]
        last.snapshot = snap
        last.save(update_fields=["summary", "snapshot", "updated"])
        return last
    version = DecisionVersion.objects.create(
        decision=decision,
        number=(last.number + 1) if last else 1,
        by=by,
        summary=summary,
        snapshot=snap,
    )
    old = list(decision.versions.values_list("pk", flat=True)[MAX_VERSIONS:])
    if old:
        DecisionVersion.objects.filter(pk__in=old).delete()
    return version


def get_version(user, decision: Decision, number) -> DecisionVersion:
    found = (
        decision.versions.filter(number=_int(number)).first()
        if decision.owner_id == user.pk
        else None
    )
    if found is None:
        raise NotFound(_("No such version."))
    return found


def changes_since(then: dict, now: dict) -> list[str]:
    """What is different now from a version, in sentences: options and stops
    added, removed and moved."""
    out = []
    if then.get("title") != now.get("title"):
        out.append(_("The question was “%(title)s”.") % {"title": then.get("title")})
    if (then.get("start_date"), then.get("end_date")) != (
        now.get("start_date"),
        now.get("end_date"),
    ):
        out.append(_("The dates of the stretch have changed."))
    old = {o["id"]: o for o in then.get("options", [])}
    new = {o["id"]: o for o in now.get("options", [])}
    for pk, o in new.items():
        if pk not in old:
            out.append(_("“%(title)s” was added since.") % {"title": o["title"]})
    for pk, o in old.items():
        if pk not in new:
            out.append(_("“%(title)s” was removed since.") % {"title": o["title"]})
            continue
        n = new[pk]
        if o["title"] != n["title"]:
            out.append(
                _("“%(title)s” is now called “%(new)s”.") % {"title": o["title"], "new": n["title"]}
            )
        if o["status"] != n["status"]:
            words = dict(Option.Status.choices)
            was, now_ = words[o["status"]].lower(), words[n["status"]].lower()
            out.append(
                _("“%(title)s” was %(was)s, now %(now)s.")
                % {"title": n["title"], "was": was, "now": now_}
            )
        was = [s["place"] for s in o["stops"]]
        is_ = [s["place"] for s in n["stops"]]
        for place in [p for p in is_ if p not in was]:
            out.append(
                _("%(place)s was added to “%(title)s” since.")
                % {"place": place, "title": n["title"]}
            )
        for place in [p for p in was if p not in is_]:
            out.append(
                _("%(place)s was removed from “%(title)s” since.")
                % {"place": place, "title": n["title"]}
            )
        if sorted(was) == sorted(is_) and was != is_:
            out.append(
                _("The order of “%(title)s” was %(places)s.")
                % {"title": n["title"], "places": " → ".join(was)}
            )
        if {(r["priority"], r["rating"]) for r in o["ratings"]} != {
            (r["priority"], r["rating"]) for r in n["ratings"]
        }:
            out.append(_("The ratings of “%(title)s” have changed.") % {"title": n["title"]})
    then_p = {(p["label"], p["weight"]) for p in then.get("priorities", [])}
    now_p = {(p["label"], p["weight"]) for p in now.get("priorities", [])}
    if then_p != now_p:
        out.append(_("What matters, or how much, has changed."))
    return out


def restore(user, decision: Decision, version: DecisionVersion, by="you") -> dict:
    """Put the decision's options, stops, ratings and priorities back as
    they were in a version. This adds a new version, so the state being
    replaced is not lost either. Real stays are never touched: if an option
    has been chosen and its stays exist, the choice stands as it is."""
    if decision.owner_id != user.pk or version.decision_id != decision.pk:
        raise NotFound(_("No such version."))
    snap = version.snapshot
    chosen = decision.options.filter(status=Option.Status.CHOSEN).first()
    keep_choice = chosen is not None and any(made_stays(chosen))
    with transaction.atomic():
        decision.title = snap.get("title") or decision.title
        decision.notes = snap.get("notes") or ""
        decision.budget_currency = snap.get("budget_currency") or ""
        decision.nights = snap.get("nights")
        longest = snap.get("max_flight_hours")
        decision.max_flight_hours = Decimal(str(longest)) if longest is not None else None
        decision.start_date = date.fromisoformat(snap["start_date"])
        decision.end_date = date.fromisoformat(snap["end_date"])
        decision.budget = Decimal(snap["budget"]) if snap.get("budget") else None

        # Priorities: the same rows where they still exist, so ratings keep pointing at them.
        current = {p.pk: p for p in decision.priorities.all()}
        by_label, kept = {}, set()
        for row in snap.get("priorities", []):
            p = current.get(row["id"]) or Priority(user=user, decision=decision)
            p.label, p.weight, p.note, p.position = (
                row["label"], row["weight"], row["note"], row["position"])  # fmt: skip
            p.save()
            kept.add(p.pk)
            by_label[p.label] = p
        decision.priorities.exclude(pk__in=kept).delete()

        existing = {o.pk: o for o in decision.options.all()}
        remade, kept = {}, set()
        for row in snap.get("options", []):
            o = existing.get(row["id"]) or Option(decision=decision)
            o.title, o.notes, o.position = row["title"], row["notes"], row["position"]
            o.cost = Decimal(row["cost"]) if row.get("cost") else None
            if keep_choice:
                # The choice stands: an option that comes back does so set aside.
                if o.pk is None:
                    o.status = Option.Status.ASIDE
            else:
                was_chosen = row["status"] == Option.Status.CHOSEN
                o.status = Option.Status.OPEN if was_chosen else row["status"]
                o.reason = "" if was_chosen else row.get("reason", "")
                o.made_stays = []
            o.save()
            kept.add(o.pk)
            remade[row["id"]] = o
            o.stops.all().delete()
            places = Place.objects.in_bulk([s["place_id"] for s in row["stops"]])
            n = 0
            for s in row["stops"]:
                if s["place_id"] not in places:
                    continue
                OptionStop.objects.create(
                    option=o,
                    place=places[s["place_id"]],
                    position=n,
                    nights=s["nights"],
                    start_date=date.fromisoformat(s["start_date"]) if s["start_date"] else None,
                    end_date=date.fromisoformat(s["end_date"]) if s["end_date"] else None,
                    pinned=s["pinned"],
                )
                n += 1
            o.ratings.all().delete()
            for r in row["ratings"]:
                if r["priority"] in by_label:
                    OptionRating.objects.create(
                        option=o,
                        priority=by_label[r["priority"]],
                        rating=r["rating"],
                        note=r["note"],
                        sources=r["sources"],
                        by=r["by"],
                    )
        for row in snap.get("options", []):
            parent = remade.get(row.get("based_on"))
            if remade[row["id"]].based_on_id != (parent.pk if parent else None):
                remade[row["id"]].based_on = parent
                remade[row["id"]].save(update_fields=["based_on"])
        gone = decision.options.exclude(pk__in=kept)
        if keep_choice:
            gone = gone.exclude(status=Option.Status.CHOSEN)
        gone.delete()
        if not keep_choice:
            dropped = snap.get("status") == Decision.Status.DROPPED
            decision.status = Decision.Status.DROPPED if dropped else Decision.Status.OPEN
        decision.save()
        # A restore is always its own version, never folded into the edit before it.
        _apart(decision)
        record(decision, f"Restored the version of {version.created:%-d %b %Y}", by)
    return {"kept_choice": keep_choice}


# --- Export and demo -----------------------------------------------------------


def export_for(user) -> dict:
    """Everything of the user's in this part of the app, for the account export."""
    return {
        "priorities": [
            {"label": p.label, "weight": p.weight, "note": p.note} for p in standing(user)
        ],
        "decisions": [
            {
                **snapshot(d),
                "code": d.code,
                "created": d.created.isoformat(),
                "versions": [
                    {
                        "number": v.number,
                        "created": v.created.isoformat(),
                        "by": v.by,
                        "summary": v.summary,
                        "snapshot": v.snapshot,
                    }
                    for v in d.versions.all()
                ],
            }
            for d in decisions(user)
        ],
    }


DEMO_PLACES = {
    "bologna": ("Bologna", "Bologna", "IT", 44.4949, 11.3426),
    "dolomites": ("Ortisei", "Ortisei", "IT", 46.5740, 11.6720),
    "turin": ("Turin", "Turin", "IT", 45.0703, 7.6869),
    "valencia": ("Valencia", "Valencia", "ES", 39.4699, -0.3763),
    "granada": ("Granada", "Granada", "ES", 37.1773, -3.5986),
    "san sebastian": ("San Sebastián", "San Sebastián", "ES", 43.3183, -1.9812),
    "medellin": ("Medellín", "Medellín", "CO", 6.2442, -75.5812),
    "salento": ("Salento", "Salento", "CO", 4.6373, -75.5703),
    "cartagena": ("Cartagena", "Cartagena", "CO", 10.3910, -75.4794),
}
DEMO_PRIORITIES = [
    ("Getting around without a car", Weight.MUST, "Trains and buses, no hire car"),
    ("Hiking nearby", Weight.IMPORTANT, "Day hikes from where I stay"),
    ("Easy remote work", Weight.IMPORTANT, "Good wifi, a desk, European hours"),
    ("Easy to walk around", Weight.NICE, ""),
    ("Low cost", Weight.NICE, ""),
]
S, F, WK, U = Rating.STRONG, Rating.FINE, Rating.WEAK, Rating.UNKNOWN
DEMO_OPTIONS = [
    (
        "Italy",
        "Bologna as a base, two weeks in the Dolomites, Turin to finish.",
        Decimal("4200"),
        [("bologna", 20), ("dolomites", 14), ("turin", 18)],
        [
            (S, "Fast trains between all three; buses up the valleys."),
            (S, "Val Gardena trails from the door."),
            (F, "Fine in the cities; patchy wifi in the mountains."),
            (S, ""),
            (F, "Mountain weeks in August are dear."),
        ],
    ),
    (
        "Spain",
        "Valencia by the sea, Granada for the Sierra Nevada, San Sebastián to cool off.",
        Decimal("3600"),
        [("valencia", 22), ("granada", 14), ("san sebastian", 16)],
        [
            (S, "High-speed rail, and all three are walkable."),
            (F, "Sierra Nevada from Granada; less from Valencia."),
            (S, "Lots of co-working, same time zone as work."),
            (S, ""),
            (S, ""),
        ],
    ),
    (
        "Colombia",
        "Medellín, the coffee hills around Salento, then the coast.",
        Decimal("5200"),
        [("medellin", 24), ("salento", 12), ("cartagena", 14)],
        [
            (WK, "Fine inside Medellín; between places it is flights or long buses."),
            (S, "Cocora valley."),
            (F, "Six or seven hours behind the team."),
            (U, ""),
            (F, "Cheap to live, dear to get to."),
        ],
    ),
]


def seed_demo(user, year: int | None = None) -> Decision:
    """A made-up decision to look at: "August and September: where?" with three
    routes, priorities and ratings. Replaces the one it made before."""
    year = year or timezone.localdate().year + 1
    title = "August and September: where?"
    with transaction.atomic():
        decisions(user).filter(title=title).delete()
        standing(user).delete()
        for n, (label, weight, note) in enumerate(DEMO_PRIORITIES):
            Priority.objects.create(user=user, label=label, weight=weight, note=note, position=n)
        decision = Decision.objects.create(
            owner=user,
            title=title,
            start_date=date(year, 8, 4),
            end_date=date(year, 9, 27),
            budget=Decimal("4500"),
            budget_currency="EUR",
            max_flight_hours=14,
            notes="After Tbilisi, before Japan. Working most weekdays.",
        )
        priorities = [
            Priority.objects.create(
                user=user, decision=decision, label=label, weight=weight, note=note, position=n
            )
            for n, (label, weight, note) in enumerate(DEMO_PRIORITIES)
        ]
        record(decision, "Started")
        made = {}
        for n, (name, notes, cost, stops, ratings) in enumerate(DEMO_OPTIONS):
            option = Option.objects.create(
                decision=decision, title=name, notes=notes, cost=cost, position=n
            )
            made[name] = option
            for i, (key, nights) in enumerate(stops):
                pname, city, country, lat, lng = DEMO_PLACES[key]
                place = Place.objects.filter(name=pname, country=country).first()
                if place is None:
                    place = Place.objects.create(
                        name=pname, city=city, country=country, lat=lat, lng=lng, source="seed"
                    )
                OptionStop.objects.create(option=option, place=place, position=i, nights=nights)
            for priority, (rating, note) in zip(priorities, ratings, strict=True):
                if rating != U:
                    OptionRating.objects.create(
                        option=option, priority=priority, rating=rating, note=note
                    )
        _apart(decision)
        record(decision, "Added Italy, Spain and Colombia, with ratings")
        _apart(decision)
        variant = copy_option(user, made["Italy"], "Italy, Dolomites first")
        stops = list(variant.stops.all())
        move_stop(user, stops[1], "up")
        _apart(decision)
        set_aside(user, made["Colombia"], "Too far for six weeks, and no trains between places.")
        bring_back(user, made["Colombia"])
    return decision


def _apart(decision: Decision) -> None:
    """Age the latest version, so the next change starts a new one."""
    last = decision.versions.first()
    if last is not None:
        DecisionVersion.objects.filter(pk=last.pk).update(updated=timezone.now() - COLLAPSE * 2)
