"""Emails to users. Plain text, short, with a link back to the app.

Sending must never break the action that triggered it: failures are logged.
"""

import logging

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMessage, send_mail
from django.template.loader import render_to_string
from django.urls import reverse

log = logging.getLogger(__name__)


def _send(to_user, subject, template, context, request):
    if not to_user.email:
        return False
    context = {
        **context,
        "to": to_user,
        "people_url": request.build_absolute_uri(reverse("travel:people")),
    }
    body = render_to_string(template, context)
    try:
        send_mail(
            settings.EMAIL_SUBJECT_PREFIX + subject,
            body,
            None,
            [to_user.email],
        )
    except Exception:  # noqa: BLE001 - email trouble must not block the action
        log.exception("Could not send %r to user %s", subject, to_user.pk)
        return False
    return True


def invite(invite, token, request):
    name = display_name(invite.inviter)
    url = request.build_absolute_uri(reverse("travel:invite_accept", args=[token]))
    body = render_to_string(
        "travel/email/invite.txt",
        {
            "name": name,
            "url": url,
            "days": settings.INVITE_DAYS,
            "stays": invite.contact.stays.count() if invite.contact_id else 0,
        },
    )
    try:
        send_mail(
            settings.EMAIL_SUBJECT_PREFIX + f"{name} invited you to share travel plans",
            body,
            None,
            [invite.email],
        )
    except Exception:  # noqa: BLE001 - email trouble must not block the action
        log.exception("Could not send invite %s", invite.pk)
        return False
    return True


def invite_accepted(invite, user, request):
    name = display_name(user)
    return _send(
        invite.inviter,
        f"{name} joined from your invite",
        "travel/email/invite_accepted.txt",
        {"name": name, "username": user.get_username()},
        request,
    )


def display_name(user) -> str:
    person = getattr(user, "person", None)
    return person.name if person else user.get_username()


def follow_requested(follow, request):
    name = display_name(follow.follower)
    return _send(
        follow.followed,
        f"{name} wants to follow your travel plans",
        "travel/email/follow_requested.txt",
        {"follow": follow, "name": name},
        request,
    )


def follow_approved(follow, request):
    name = display_name(follow.followed)
    return _send(
        follow.follower,
        f"{name} approved your follow request",
        "travel/email/follow_approved.txt",
        {"follow": follow, "name": name},
        request,
    )


# --- Overlap emails (sent from cron jobs, so no request) ----------------------

UNSUBSCRIBE_SALT = "travel.overlap-emails.unsubscribe"


UNSUBSCRIBE_KINDS = ("overlaps", "reach_out", "agent")


def unsubscribe_token(user, kind: str = "overlaps") -> str:
    return signing.dumps({"u": user.pk, "k": kind}, salt=UNSUBSCRIBE_SALT)


def read_unsubscribe_token(token: str) -> tuple[int, str] | None:
    """(user id, kind) from a token, or None if it was tampered with."""
    try:
        data = signing.loads(token, salt=UNSUBSCRIBE_SALT)
        user_id, kind = int(data["u"]), data["k"]
    except (signing.BadSignature, TypeError, ValueError, KeyError):
        return None
    return (user_id, kind) if kind in UNSUBSCRIBE_KINDS else None


def user_id_from_unsubscribe_token(token: str) -> int | None:
    found = read_unsubscribe_token(token)
    return found[0] if found else None


def site_url(path: str) -> str:
    return settings.SITE_URL + path


def overlaps_email(user, items, digest: bool) -> bool:
    """One email listing overlaps. `items` are dicts from
    travel.notifications.describe(); the caller has already trimmed them to
    what the user may see."""
    if not user.email or not items:
        return False
    unsubscribe = site_url(reverse("travel:unsubscribe", args=[unsubscribe_token(user)]))
    names = sorted({i["friend"] for i in items})
    who = names[0] if len(names) == 1 else f"{len(names)} friends"
    if digest:
        subject = f"This week: {len(items)} new overlap{'s' if len(items) != 1 else ''}"
    elif len(items) == 1:
        subject = f"You'll overlap with {who} in {items[0]['place']}"
    else:
        subject = f"{len(items)} new overlaps with {who}"
    body = render_to_string(
        "travel/email/overlaps.txt",
        {
            "to": user,
            "items": items,
            "digest": digest,
            "overlaps_url": site_url(reverse("travel:overlaps")),
            "profile_url": site_url(reverse("travel:profile")),
            "unsubscribe_url": unsubscribe,
        },
    )
    message = EmailMessage(
        settings.EMAIL_SUBJECT_PREFIX + subject,
        body,
        None,
        [user.email],
        headers={
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
    try:
        message.send()
    except Exception:  # noqa: BLE001 - one failure must not stop the batch
        log.exception("Could not send overlap email to user %s", user.pk)
        return False
    return True


def reach_out_email(user, matches) -> bool:
    """Reminder to get in touch with people the user knows near upcoming
    stays. Private: about the user's own notes only."""
    if not user.email or not matches:
        return False
    unsubscribe = site_url(
        reverse("travel:unsubscribe", args=[unsubscribe_token(user, "reach_out")])
    )
    names = sorted({m.known.person.name for m in matches})
    places = sorted({m.stay.place.city or m.stay.place.name for m in matches})
    subject = (
        f"Reach out to {names[0]} before {places[0]}?"
        if len(names) == 1
        else f"{len(names)} people you know near your next trips"
    )
    body = render_to_string(
        "travel/email/reach_out.txt",
        {
            "to": user,
            "matches": matches,
            "overlaps_url": site_url(reverse("travel:overlaps")),
            "profile_url": site_url(reverse("travel:profile")),
            "unsubscribe_url": unsubscribe,
        },
    )
    message = EmailMessage(
        settings.EMAIL_SUBJECT_PREFIX + subject,
        body,
        None,
        [user.email],
        headers={
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
    try:
        message.send()
    except Exception:  # noqa: BLE001 - one failure must not stop the batch
        log.exception("Could not send reach-out reminder to user %s", user.pk)
        return False
    return True


def findings_email(user, items, digest: bool, more: int = 0) -> bool:
    """The user's own to-do findings: urgent ones as they come, the rest in
    a weekly digest. Private to the user."""
    if not user.email or not items:
        return False
    unsubscribe = site_url(reverse("travel:unsubscribe", args=[unsubscribe_token(user, "agent")]))
    if digest:
        total = len(items) + more
        subject = f"Before your trips: {total} thing{'s' if total != 1 else ''} to check"
    elif len(items) == 1:
        subject = f"Urgent: {items[0].title}"
    else:
        subject = f"{len(items)} urgent things before your trips"
    body = render_to_string(
        "travel/email/findings.txt",
        {
            "to": user,
            "items": items,
            "digest": digest,
            "more": more,
            "todo_url": site_url(reverse("travel:todo")),
            "unsubscribe_url": unsubscribe,
        },
    )
    message = EmailMessage(
        settings.EMAIL_SUBJECT_PREFIX + subject,
        body,
        None,
        [user.email],
        headers={
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
    try:
        message.send()
    except Exception:  # noqa: BLE001 - one failure must not stop the batch
        log.exception("Could not send findings email to user %s", user.pk)
        return False
    return True


# --- Waiting list and new accounts --------------------------------------------

NEWSLETTER_SALT = "newsletter-confirm"
NEWSLETTER_CONFIRM_DAYS = 30


def newsletter_token(subscriber) -> str:
    return signing.dumps(subscriber.pk, salt=NEWSLETTER_SALT)


def newsletter_subscriber_pk(token: str) -> int | None:
    try:
        return signing.loads(
            token, salt=NEWSLETTER_SALT, max_age=NEWSLETTER_CONFIRM_DAYS * 24 * 3600
        )
    except signing.BadSignature:
        return None


def newsletter_confirm(subscriber) -> bool:
    """The one email someone gets for leaving their address: confirm, or
    hear nothing more."""
    url = settings.SITE_URL + reverse(
        "travel:newsletter_confirm", args=[newsletter_token(subscriber)]
    )
    body = render_to_string(
        "travel/email/newsletter_confirm.txt",
        {"url": url, "days": NEWSLETTER_CONFIRM_DAYS, "site": settings.SITE_NAME},
    )
    try:
        send_mail(
            settings.EMAIL_SUBJECT_PREFIX + "Confirm you'd like updates",
            body,
            None,
            [subscriber.email],
        )
    except Exception:  # noqa: BLE001
        log.exception("Could not send newsletter confirmation %s", subscriber.pk)
        return False
    return True


NEWSLETTER_OUT_SALT = "newsletter-unsubscribe"


def newsletter_unsubscribe_token(subscriber) -> str:
    return signing.dumps(subscriber.pk, salt=NEWSLETTER_OUT_SALT)


def newsletter_unsubscribe_pk(token: str) -> int | None:
    try:
        return signing.loads(token, salt=NEWSLETTER_OUT_SALT)
    except signing.BadSignature:
        return None


def newsletter_issue(subscriber, month: str, places: list[dict]) -> bool:
    """One newsletter: a few places at their best in the month ahead."""
    unsubscribe = settings.SITE_URL + reverse(
        "travel:newsletter_unsubscribe", args=[newsletter_unsubscribe_token(subscriber)]
    )
    body = render_to_string(
        "travel/email/newsletter.txt",
        {
            "month": month,
            "places": places,
            "site": settings.SITE_NAME,
            "home": settings.HOME_URL,
            "unsubscribe_url": unsubscribe,
        },
    )
    names = ", ".join(p["name"] for p in places[:2])
    try:
        EmailMessage(
            f"{settings.EMAIL_SUBJECT_PREFIX}Where to go in {month}: {names} and more",
            body,
            None,
            [subscriber.email],
            headers={
                "List-Unsubscribe": f"<{unsubscribe}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            },
        ).send()
    except Exception:  # noqa: BLE001
        log.exception("Could not send the newsletter to %s", subscriber.pk)
        return False
    return True


def signup_alert(subject: str, lines: list[str]) -> bool:
    """Tell the site owner (SIGNUP_ALERTS_TO) about a new waiting-list entry
    or account."""
    if not settings.SIGNUP_ALERTS_TO:
        return False
    try:
        send_mail(
            settings.EMAIL_SUBJECT_PREFIX + subject,
            "\n".join(lines) + "\n",
            None,
            settings.SIGNUP_ALERTS_TO,
        )
    except Exception:  # noqa: BLE001
        log.exception("Could not send signup alert %r", subject)
        return False
    return True


# --- Tips (travel/tips.py) ----------------------------------------------------


def _plain(to_user, subject: str, template: str, context: dict) -> bool:
    """An email outside a web request (the connector sends these too)."""
    if not to_user.email:
        return False
    body = render_to_string(template, {**context, "to": to_user})
    try:
        send_mail(settings.EMAIL_SUBJECT_PREFIX + subject, body, None, [to_user.email])
    except Exception:  # noqa: BLE001 - email trouble must not block the action
        log.exception("Could not send %r to user %s", subject, to_user.pk)
        return False
    return True


def tip_asked(req) -> bool:
    from . import countries

    name, where = display_name(req.asker), countries.name(req.country)
    return _plain(
        req.asked,
        f"{name} asks what you'd recommend in {where}",
        "travel/email/tip_asked.txt",
        {
            "name": name,
            "where": f"{req.city}, {where}" if req.city else where,
            "message": req.message,
            "url": site_url(reverse("travel:history_friends")),
        },
    )


def tip_answered(tip) -> bool:
    from . import countries

    name, where = display_name(tip.author), countries.name(tip.country)
    return _plain(
        tip.request.asker,
        f"{name} answered about {where}",
        "travel/email/tip_answered.txt",
        {
            "name": name,
            "where": where,
            "tip": tip,
            "url": site_url(reverse("travel:history_friends")),
        },
    )
