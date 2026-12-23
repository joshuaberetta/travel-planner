"""The back office: what an agent proposes, and a person decides.

An agent (through the connector's "office" tools) can read figures and open
reports and can propose an action. It can never carry one out on a customer:
a proposal waits here until someone allowed to run the site approves or
declines it, and their name stays on it. A few kinds the app then does
itself; the rest are approved as "go ahead" and marked done by whoever does
them.
"""

import logging

from django.db import transaction
from django.utils import timezone

from .models import Happening, HappeningReport, Proposal
from .models_bucket import Adventure, AdventureReport
from .services import NotFound, ServiceError

log = logging.getLogger(__name__)
Kind, Status = Proposal.Kind, Proposal.Status
# Kinds the app carries out itself on approval, with the argument each needs.
BY_APP = {
    Kind.HIDE_EVENT: "event",
    Kind.KEEP_EVENT: "event",
    Kind.FEATURE_EVENT: "event",
    Kind.CLAIM_EVENT: "event",
    Kind.BLOCK_ADVENTURE: "adventure",
    Kind.KEEP_ADVENTURE: "adventure",
}
MOST_WAITING = 50


def allowed(user) -> bool:
    """Who may run the site: superusers, and staff given the permission to
    change proposals in the admin."""
    return bool(
        user.is_authenticated
        and user.is_active
        and (user.is_superuser or (user.is_staff and user.has_perm("travel.change_proposal")))
    )


def _short(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _target(kind: str, payload: dict):
    """The event or adventure a proposal is about, or None for other kinds."""
    what = BY_APP.get(kind)
    if what is None:
        return None
    model = Happening if what == "event" else Adventure
    try:
        return model.objects.get(pk=int(payload.get("id")))
    except (TypeError, ValueError, model.DoesNotExist):
        raise ServiceError(f"There is no {what} with that id.") from None


def propose(user, kind: str, title: str, detail: str = "", payload=None, agent: str = ""):
    """Put something in the queue. Changes nothing else."""
    if kind not in Kind.values:
        raise ServiceError(f"kind must be one of {', '.join(Kind.values)}.")
    title = _short(title, 160)
    if len(title) < 5:
        raise ServiceError("Say in a few words what you propose.")
    payload = payload if isinstance(payload, dict) else {}
    _target(kind, payload)
    if kind == Kind.FEATURE_EVENT:
        from datetime import date

        try:
            until = date.fromisoformat(str(payload.get("until")))
        except ValueError:
            raise ServiceError("Give until as a date, YYYY-MM-DD.") from None
        if until < timezone.localdate():
            raise ServiceError("until is in the past.")
    if Proposal.objects.filter(status=Status.WAITING).count() >= MOST_WAITING:
        raise ServiceError("The queue is full. Wait until some are decided.")
    p = Proposal.objects.create(
        kind=kind,
        title=title,
        detail=str(detail or "").strip()[:4000],
        payload=payload,
        proposed_by=user,
        agent=_short(agent, 60),
    )
    from django.conf import settings
    from django.urls import reverse

    from . import notify

    notify.signup_alert(
        f"Waiting for your decision: {p.title}",
        [
            f"{p.get_kind_display()}, from {p.agent or 'an agent'}.",
            "",
            settings.SITE_URL.rstrip("/") + reverse("travel:office"),
        ],
    )
    return p


def _one(pk) -> Proposal:
    try:
        return Proposal.objects.get(pk=int(pk))
    except (TypeError, ValueError, Proposal.DoesNotExist):
        raise NotFound("No such proposal.") from None


def _carry_out(p: Proposal) -> str:
    target, now = _target(p.kind, p.payload), timezone.now()
    if p.kind in (Kind.HIDE_EVENT, Kind.KEEP_EVENT):
        hide = p.kind == Kind.HIDE_EVENT
        Happening.objects.filter(pk=target.pk).update(hidden=hide)
        HappeningReport.objects.filter(happening=target, resolved_at=None).update(resolved_at=now)
        return "Taken off What's on." if hide else "Kept on What's on; reports closed."
    if p.kind == Kind.CLAIM_EVENT:
        from . import providers

        return providers.give(target, p.payload.get("provider"))
    if p.kind == Kind.FEATURE_EVENT:
        Happening.objects.filter(pk=target.pk).update(featured_until=p.payload["until"])
        return f"Featured until {p.payload['until']}."
    block = p.kind == Kind.BLOCK_ADVENTURE
    Adventure.objects.filter(pk=target.pk).update(community_blocked=block)
    AdventureReport.objects.filter(adventure=target, resolved_at=None).update(resolved_at=now)
    return "Taken off the community page." if block else "Kept on the community page."


@transaction.atomic
def decide(user, pk, approve: bool, note: str = "") -> Proposal:
    if not allowed(user):
        raise NotFound("No such proposal.")
    p = Proposal.objects.select_for_update().get(pk=_one(pk).pk)
    if p.status != Status.WAITING:
        raise ServiceError("That one has already been decided.")
    p.decided_by, p.decided_at, p.note = user, timezone.now(), _short(note, 300)
    if not approve:
        p.status = Status.DECLINED
    elif p.kind in BY_APP:
        p.result, p.status = _carry_out(p), Status.DONE
    else:
        p.status = Status.APPROVED  # someone, or the agent, now does it
    p.save()
    log.info("proposal %s %s by user=%s", p.pk, p.status, user.pk)
    return p


def done(user, pk, result: str) -> Proposal:
    """An approved proposal the app doesn't do itself has been carried out."""
    p = _one(pk)
    if p.status != Status.APPROVED:
        raise ServiceError("Only an approved proposal can be marked done.")
    p.status, p.result = Status.DONE, _short(result, 400) or "Done."
    p.save(update_fields=["status", "result"])
    return p


def row(p: Proposal) -> dict:
    return {
        "id": p.pk,
        "kind": p.kind,
        "kind_label": p.get_kind_display(),
        "title": p.title,
        "detail": p.detail,
        "payload": p.payload,
        "status": p.status,
        "status_label": p.get_status_display(),
        "agent": p.agent,
        "by_app": p.kind in BY_APP,
        "created": p.created.date().isoformat(),
        "decided": p.decided_at.date().isoformat() if p.decided_at else None,
        "decided_by": p.decided_by.get_username() if p.decided_by_id else "",
        "note": p.note,
        "result": p.result,
    }


def queue() -> dict:
    waiting = Proposal.objects.filter(status=Status.WAITING).order_by("created")
    to_do = Proposal.objects.filter(status=Status.APPROVED).order_by("decided_at")
    decided = Proposal.objects.filter(status__in=[Status.DONE, Status.DECLINED])
    return {
        "waiting": [row(p) for p in waiting],
        "to_do": [row(p) for p in to_do],
        "decided": [row(p) for p in decided.order_by("-decided_at")[:20]],
    }


def reports() -> dict:
    """Open reports, grouped by what was reported, for someone to weigh."""
    events, adventures = {}, {}
    for r in HappeningReport.objects.filter(resolved_at=None).select_related("happening"):
        h = r.happening
        entry = events.setdefault(
            h.pk,
            {
                "id": h.pk,
                "title": h.title,
                "summary": h.summary,
                "kind": h.kind,
                "city": h.city,
                "starts": h.starts.isoformat(),
                "url": h.url,
                "organiser": h.organiser,
                "hidden": h.hidden,
                "reports": 0,
            },
        )
        entry["reports"] += 1
    for r in AdventureReport.objects.filter(resolved_at=None).select_related("adventure"):
        a = r.adventure
        entry = adventures.setdefault(
            a.pk,
            {"id": a.pk, "title": a.title, "blocked": a.community_blocked, "reasons": []},
        )
        if r.reason:
            entry["reasons"].append(r.reason)
        entry["reports"] = entry.get("reports", 0) + 1
    return {"events": list(events.values()), "adventures": list(adventures.values())}
