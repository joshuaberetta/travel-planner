"""Notifications on a phone or browser (web push), next to the emails.

Someone turns them on per device, in their profile; the browser hands over an
address at its own push service and we keep it (PushSubscription). A push
goes out with the email it belongs to, never by itself, and each kind can
be switched off. Off entirely until VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY
are set (`python manage.py push_keys` makes a pair).

A push says no more than the email's subject line, since it shows on a lock
screen.
"""

import json
import logging
from urllib.parse import urlsplit

from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext_lazy as _l

from .models_push import PushSubscription
from .services import ServiceError

log = logging.getLogger(__name__)
KINDS = {
    "people": _l("Follow requests, tips and invitations"),
    "overlaps": _l("New overlaps with friends"),
    "friends": _l("Friends arriving near you"),
    "trips": _l("The day before a trip"),
    "claims": _l("Insurance claim dates"),
}
MOST_DEVICES = 10
# The push services browsers use. An address anywhere else is refused, so
# nobody can make this server write to a host of their choosing.
SERVICES = (
    "fcm.googleapis.com",
    ".push.services.mozilla.com",
    ".push.apple.com",
    ".notify.windows.com",
)


def configured() -> bool:
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def _known_service(endpoint: str) -> bool:
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == s or (s.startswith(".") and host.endswith(s)) for s in SERVICES
    )


def subscribe(user, data: dict, device: str = "") -> PushSubscription:
    keys = data.get("keys") if isinstance(data.get("keys"), dict) else {}
    endpoint, p256dh, auth = str(data.get("endpoint") or ""), keys.get("p256dh"), keys.get("auth")
    if not configured():
        raise ServiceError("Notifications aren't set up on this server.")
    if not (isinstance(p256dh, str) and isinstance(auth, str) and 0 < len(endpoint) <= 1000):
        raise ServiceError("That isn't a push subscription.")
    if len(p256dh) > 200 or len(auth) > 100 or not _known_service(endpoint):
        raise ServiceError("That isn't a push subscription.")
    mine = PushSubscription.objects.filter(user=user)
    if not mine.filter(endpoint=endpoint).exists() and mine.count() >= MOST_DEVICES:
        raise ServiceError("That's a lot of devices. Turn notifications off on one first.")
    # A device belongs to whoever signed in on it last.
    sub, _made = PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={"user": user, "p256dh": p256dh, "auth": auth, "device": device[:120]},
    )
    return sub


def unsubscribe(user, endpoint) -> None:
    PushSubscription.objects.filter(user=user, endpoint=str(endpoint or "")).delete()


def set_kinds(user, on) -> list[str]:
    on = set(on if isinstance(on, (list, tuple, set)) else [])
    user.profile.push_off = sorted(k for k in KINDS if k not in on)
    user.profile.save(update_fields=["push_off"])
    return user.profile.push_off


def state(user) -> dict | None:
    """For the profile page, or None when the server has no keys."""
    if not configured():
        return None
    off = set(user.profile.push_off or [])
    return {
        "key": settings.VAPID_PUBLIC_KEY,
        "devices": user.push_subscriptions.count(),
        "kinds": [{"id": k, "label": str(label), "on": k not in off} for k, label in KINDS.items()],
    }


def _post(sub: PushSubscription, payload: str) -> int:
    """Send one push. Returns the push service's status, or 0 on no answer."""
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info={
                "endpoint": sub.endpoint,
                "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
            },
            data=payload,
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            ttl=24 * 3600,
            timeout=5,
        )
    except WebPushException as exc:
        return getattr(exc.response, "status_code", 0) or 0
    except Exception:  # noqa: BLE001 - a push must never break what caused it
        log.exception("Push to subscription %s failed", sub.pk)
        return 0
    return 201


def tell(user, kind: str, title: str, url: str = "", body: str = "") -> int:
    """Push to every device of `user` that wants this kind. Returns how many
    went. Never raises."""
    try:
        if not configured():
            return 0
        subs = list(PushSubscription.objects.filter(user=user))
        if not subs:
            return 0
        from .models import Profile  # read now: the caller's copy may be old

        off = Profile.objects.filter(user=user).values_list("push_off", flat=True).first()
        if kind in (off or []):
            return 0
        payload = json.dumps(
            {"title": title[:120], "body": body[:200], "url": url or "/", "tag": kind}
        )
        sent = 0
        for sub in subs:
            status = _post(sub, payload)
            if status in (404, 410):  # the device is gone
                sub.delete()
            elif 200 <= status < 300:
                sent += 1
                PushSubscription.objects.filter(pk=sub.pk).update(last_sent=timezone.now())
            else:
                log.warning("Push to subscription %s answered %s", sub.pk, status)
        return sent
    except Exception:  # noqa: BLE001
        log.exception("Push to user %s failed", user.pk)
        return 0
