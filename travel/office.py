"""The back office: what an agent proposes, and a person decides.

An agent (through the connector's "office" tools) can read figures and open
reports and can propose an action. It can never carry one out on a customer:
a proposal waits here until someone allowed to run the site approves or
declines it, and their name stays on it. A few kinds the app then does
itself; the rest are approved as "go ahead" and marked done by whoever does
them.
"""

import logging

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import wall
from .models import (
    Happening,
    HappeningReport,
    NewsletterSubscriber,
    Proposal,
    SiteLimits,
    Subscription,
)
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
    Kind.SUSPEND: "account",
    Kind.RESTORE: "account",
    Kind.CANCEL_PLAN: "account",
    Kind.REFUND_PAYMENT: "account",
    Kind.NEWSLETTER: "newsletter",
    Kind.WAITLIST_INVITE: "waitlist",
}
OWNERS = {Kind.WAITLIST_INVITE}  # seen and decided by the site's owner alone
SUBJECT, BODY = (5, 120), (40, 8000)
MOST_WAITING = 50


def allowed(user) -> bool:
    """Who may run the site: superusers, and staff given the permission to
    change proposals in the admin."""
    return bool(
        user.is_authenticated
        and user.is_active
        and not wall.is_test(user)  # a made-up account runs nothing, whatever its flags
        and (user.is_superuser or (user.is_staff and user.has_perm("travel.change_proposal")))
    )


def _short(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _target(kind: str, payload: dict):
    """The event or adventure a proposal is about, or None for other kinds."""
    what = BY_APP.get(kind)
    if what is None:
        return None
    if what == "newsletter":
        return issue(payload)
    if what == "account":
        return account(payload.get("username"))
    if what == "waitlist":
        from . import leads

        if payload.get("email"):
            return leads.typed(payload["email"], payload.get("language"))
        return leads.find_person(payload.get("id"))
    model = Happening if what == "event" else Adventure
    try:
        return model.objects.get(pk=int(payload.get("id")))
    except (TypeError, ValueError, model.DoesNotExist):
        raise ServiceError(f"There is no {what} with that id.") from None


def account(username):
    """An account by username or email, suspended ones included."""
    who = str(username or "").strip()
    users = get_user_model().objects.select_related("profile")
    found = (
        users.filter(username__iexact=who).first() or users.filter(email__iexact=who).first()
        if who
        else None
    )
    if found is None:
        raise ServiceError("There is no account with that username.")
    return found


def issue(payload: dict) -> dict:
    """A newsletter's subject and body, checked, with any translations."""

    def one(part, where: str) -> dict:
        part = part if isinstance(part, dict) else {}
        subject, body = _short(part.get("subject"), 200), str(part.get("body") or "").strip()
        if not SUBJECT[0] <= len(subject) <= SUBJECT[1]:
            raise ServiceError(
                f"{where}: give a subject of {SUBJECT[0]} to {SUBJECT[1]} characters."
            )
        if not BODY[0] <= len(body) <= BODY[1]:
            raise ServiceError(f"{where}: give the body, {BODY[0]} to {BODY[1]} characters.")
        return {"subject": subject, "body": body}

    from .language import ENGLISH, known

    out = one(payload, "payload")
    out["translations"] = {}
    translations = payload.get("translations")
    for code, part in (translations if isinstance(translations, dict) else {}).items():
        if not known(code) or code == ENGLISH:
            raise ServiceError(f"translations: {code!r} is not a language the site has.")
        out["translations"][code] = one(part, f"translations.{code}")
    return out


def readers():
    return NewsletterSubscriber.objects.filter(
        confirmed_at__isnull=False, unsubscribed_at__isnull=True
    )


def propose(user, kind: str, title: str, detail: str = "", payload=None, agent: str = ""):
    """Put something in the queue. Changes nothing else."""
    if kind not in Kind.values:
        raise ServiceError(f"kind must be one of {', '.join(Kind.values)}.")
    title = _short(title, 160)
    if len(title) < 5:
        raise ServiceError("Say in a few words what you propose.")
    payload = payload if isinstance(payload, dict) else {}
    if kind in OWNERS and not user.is_superuser:
        raise ServiceError("Only the site's owner can have that proposed.")
    target = _target(kind, payload)
    if kind == Kind.WAITLIST_INVITE:
        from . import leads

        leads.can_invite(target, payload.get("again") is True)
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


def suspend(by, target, yes: bool = True) -> str:
    """Switch an account off or back on. Off: they are signed out, can't sign
    in, and their assistant and calendar feed stop. Nothing is deleted, and a
    subscription keeps billing until it is cancelled."""
    if yes and (target.is_staff or target.is_superuser or target == by):
        raise ServiceError("That account runs the site; change it in the admin.")
    get_user_model().objects.filter(pk=target.pk).update(is_active=not yes)
    log.info("account %s %s by user=%s", target.pk, "suspended" if yes else "restored", by.pk)
    if not yes:
        return f"{target.get_username()} can sign in again."
    paying = Subscription.objects.filter(user=target, status__in=_paid()).exists()
    return f"{target.get_username()} is suspended." + (
        " Their subscription is still running: cancel it too if it should stop." if paying else ""
    )


def _paid():
    from . import billing

    return billing.PAID


def free_access(by, target, yes: bool) -> str:
    target.profile.complimentary = yes
    target.profile.save(update_fields=["complimentary"])
    log.info("account %s complimentary=%s by user=%s", target.pk, yes, by.pk)
    name = target.get_username()
    return (
        f"{name} has every paid feature for free." if yes else f"{name} is back on their own plan."
    )


MOST_EVENTS = 500  # the most the events limit can be set to


def event_limit(by, raw, target=None) -> str:
    """Set how many events and meetups a person may have coming up: for
    everyone, or for one account (empty there means the site's own number)."""
    raw = str(raw or "").strip()
    if not raw and target is not None:
        number = None
    elif raw.isdigit() and 1 <= int(raw) <= MOST_EVENTS:
        number = int(raw)
    else:
        raise ServiceError(f"Give a number from 1 to {MOST_EVENTS}.")
    if target is None:
        limits = SiteLimits.now()
        limits.events_open = number
        limits.save()
        log.info("events limit for everyone=%s by user=%s", number, by.pk)
        return f"Everyone can now have {number} events and meetups coming up."
    target.profile.events_open = number
    target.profile.save(update_fields=["events_open"])
    log.info("events limit for account %s=%s by user=%s", target.pk, number, by.pk)
    name = target.get_username()
    if number is None:
        return f"{name} is back on the limit for everyone."
    return f"{name} can now have {number} events and meetups coming up."


def limits() -> dict:
    return {"events_open": SiteLimits.now().events_open, "most_events": MOST_EVENTS}


def invite(by, target, key, yes: bool) -> str:
    """Open a feature that is by invitation to one account, or close it."""
    from . import switches

    return switches.invite(by, target, str(key or ""), yes)


def _money(p: Proposal, target) -> str:
    from . import billing

    sub = Subscription.objects.filter(user=target).first()
    if sub is None or not sub.paddle_subscription_id:
        raise ServiceError(f"{target.get_username()} has no subscription in Paddle.")
    try:
        if p.kind == Kind.CANCEL_PLAN:
            return billing.cancel(sub, now=bool(p.payload.get("now")))
        return billing.refund_last(sub, p.title)
    except billing.PaddleError as exc:
        raise ServiceError(str(exc)) from exc


def send_issue(p: Proposal) -> str:
    from . import notify

    letter, sent, to = issue(p.payload), 0, list(readers())
    for subscriber in to:
        if notify.newsletter_written(subscriber, letter):
            sent += 1
    return f"Sent to {sent} of {len(to)} confirmed addresses."


def test_issue(user, pk) -> str:
    """Send the newsletter in a waiting proposal to the person deciding."""
    from . import notify

    if not allowed(user):
        raise NotFound("No such proposal.")
    p = _one(pk)
    if p.kind != Kind.NEWSLETTER or not user.email:
        raise ServiceError("Only a newsletter can be tried, and your account needs an email.")
    if not notify.newsletter_test(user.email, issue(p.payload)):
        raise ServiceError("The test could not be sent.")
    return f"Test sent to {user.email}."


def _carry_out(p: Proposal, by=None) -> str:
    target, now = _target(p.kind, p.payload), timezone.now()
    if p.kind == Kind.NEWSLETTER:
        return send_issue(p)
    if p.kind == Kind.WAITLIST_INVITE:
        from . import leads

        if p.payload.get("email"):
            return leads.invite_address(by, p.payload["email"], p.payload.get("language"))
        return leads.invite(by, target.pk, p.payload.get("again") is True)
    if p.kind in (Kind.SUSPEND, Kind.RESTORE):
        return suspend(by, target, p.kind == Kind.SUSPEND)
    if p.kind in (Kind.CANCEL_PLAN, Kind.REFUND_PAYMENT):
        return _money(p, target)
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
    if p.kind in OWNERS and not user.is_superuser:
        raise NotFound("No such proposal.")
    if p.status != Status.WAITING:
        raise ServiceError("That one has already been decided.")
    p.decided_by, p.decided_at, p.note = user, timezone.now(), _short(note, 300)
    if not approve:
        p.status = Status.DECLINED
    elif p.kind in BY_APP:
        p.result, p.status = _carry_out(p, user), Status.DONE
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


def _recipient(p: Proposal) -> str:
    """Who approving this emails: from the list itself, whatever the agent wrote."""
    if p.kind != Kind.WAITLIST_INVITE or p.status != Status.WAITING:
        return ""
    from . import leads

    if p.payload.get("email"):
        return str(p.payload["email"]).strip().lower()
    try:
        return leads.find_person(p.payload.get("id")).email
    except ServiceError:
        return ""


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
        "readers": readers().count()
        if p.kind == Kind.NEWSLETTER and p.status == Status.WAITING
        else None,
        "recipient": _recipient(p),
        "created": p.created.date().isoformat(),
        "decided": p.decided_at.date().isoformat() if p.decided_at else None,
        "decided_by": p.decided_by.get_username() if p.decided_by_id else "",
        "note": p.note,
        "result": p.result,
    }


def queue(by) -> dict:
    shown = Proposal.objects.all()
    if not by.is_superuser:
        shown = shown.exclude(kind__in=OWNERS)
    waiting = shown.filter(status=Status.WAITING).order_by("created")
    to_do = shown.filter(status=Status.APPROVED).order_by("decided_at")
    decided = shown.filter(status__in=[Status.DONE, Status.DECLINED])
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


def accounts(q: str, by=None) -> list[dict]:
    """Accounts matching a username, email or name, for the people who run
    the site. Plan and sign-in facts only: never plans or places.
    The features by invitation are for the site's owner (`by`) alone."""
    from . import billing, switches

    q = _short(q, 100)
    if len(q) < 2:
        return []
    found = (
        get_user_model()
        .objects.filter(
            wall.real(),  # the made-up ones have their own part of the page
            Q(username__icontains=q) | Q(email__icontains=q) | Q(person__name__icontains=q),
        )
        .select_related("profile", "person")
        .order_by("-date_joined")
        .distinct()[:20]
    )
    subs = {s.user_id: s for s in Subscription.objects.filter(user__in=found)}
    rows = []
    for u in found:
        sub = subs.get(u.pk)
        rows.append(
            {
                "username": u.get_username(),
                "name": u.person.name if hasattr(u, "person") else "",
                "email": u.email,
                "joined": u.date_joined.date().isoformat(),
                "last_signed_in": u.last_login.date().isoformat() if u.last_login else None,
                "plan": billing.LABELS[billing.plan(u)],
                "free_access": u.profile.complimentary,
                "events_open": u.profile.events_open,
                "invited": [
                    {
                        "key": key,
                        "label": label,
                        "on": key in switches.invited(u),
                    }
                    for key, label in switches.invitable().items()
                    if by is not None and by.is_superuser
                ],
                "subscription": sub.get_status_display() if sub else "",
                "renews_or_ends": sub.current_period_end.date().isoformat()
                if sub and sub.current_period_end
                else None,
                "source": u.profile.source,
                "suspended": not u.is_active,
                "runs_site": u.is_staff or u.is_superuser,
            }
        )
    return rows
