"""Emails to users. Plain text, short, with a link back to the app.

Sending must never break the action that triggered it: failures are logged.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail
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
