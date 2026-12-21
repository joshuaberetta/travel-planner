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
        {"name": name, "url": url, "days": settings.INVITE_DAYS},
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


def unsubscribe_token(user) -> str:
    return signing.dumps(user.pk, salt=UNSUBSCRIBE_SALT)


def user_id_from_unsubscribe_token(token: str) -> int | None:
    try:
        return int(signing.loads(token, salt=UNSUBSCRIBE_SALT))
    except (signing.BadSignature, TypeError, ValueError):
        return None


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
