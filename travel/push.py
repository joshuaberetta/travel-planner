"""Notifications on a phone or browser (web push), next to the emails.

Someone turns them on per device, in their profile; the browser hands over an
address at its own push service and we keep it (PushSubscription). A push
goes out with the email it belongs to, never by itself, and each kind can
be switched off.

The key pair that signs them needs no setting up: it is made from the site's
secret key, the same in every process and after every release. A pair set as
VAPID_PRIVATE_KEY (`python manage.py push_keys` prints one) is used instead.
The private key stays in here: never log it or put it in an answer.

A push says no more than the email's subject line, since it shows on a lock
screen.
"""

import base64
import functools
import hmac
import json
import logging
import re
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import limits, wall
from .models_push import PushSubscription
from .services import ServiceError

log = logging.getLogger(__name__)
KINDS = {
    "people": _l("Follow requests, tips and invitations"),
    "overlaps": _l("New overlaps with friends"),
    "friends": _l("Friends arriving near you"),
    "trips": _l("The day before a trip"),
    "claims": _l("Insurance claim dates"),
    "office": "Waiting list and partner enquiries",  # the owner's alone, in English as /office/ is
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


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _pair(key) -> tuple[str, str]:
    """(public, private) as browsers and the sender take them."""
    public = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return _b64(public), _b64(key.private_numbers().private_value.to_bytes(32, "big"))


def _given(private: str):
    """The key somebody set: 32 bytes, or a whole DER key, in base64url."""
    raw = base64.urlsafe_b64decode(private + "=" * (-len(private) % 4))
    if len(raw) == 32:
        return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())
    key = serialization.load_der_private_key(raw, password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.curve.name != "secp256r1":
        raise ValueError("not a P-256 key")
    return key


# The number of points on P-256: a private key is from 1 up to one less.
_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


@functools.lru_cache(maxsize=4)
def _keys(private: str, public: str, secret: str) -> tuple[str, str]:
    if private:
        try:
            pair = _pair(_given(private))
        except Exception:  # noqa: BLE001 - said without the key or what is wrong inside it
            log.error("VAPID_PRIVATE_KEY can't be read; using the key made from the secret key")
        else:
            if public and public.rstrip("=") != pair[0]:
                log.warning("VAPID_PUBLIC_KEY isn't the private key's; using the one that is")
            return pair
    wide = b"".join(
        hmac.digest(secret.encode(), b"vagemo-web-push:%d" % n, "sha256") for n in (1, 2)
    )
    number = int.from_bytes(wide, "big") % (_ORDER - 1) + 1
    return _pair(ec.derive_private_key(number, ec.SECP256R1()))


def keys() -> tuple[str, str]:
    """(public, private). The public one always belongs to the private one."""
    return _keys(
        settings.VAPID_PRIVATE_KEY.strip(), settings.VAPID_PUBLIC_KEY.strip(), settings.SECRET_KEY
    )


def public_key() -> str:
    return keys()[0]


_MAILBOX = re.compile(r"[^@\s<>\"',;]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


def subject() -> str:
    """Where a push service can reach us. Apple refuses a push when this isn't
    a proper mailto: or https: address."""
    given = settings.VAPID_SUBJECT.strip()
    if given.startswith("https://"):
        return given
    for text in (
        given.removeprefix("mailto:"),
        settings.CONTACT_EMAIL,
        settings.DEFAULT_FROM_EMAIL,
    ):
        if found := _MAILBOX.search(text):
            return "mailto:" + found[0]
    return "https://" + (urlsplit(settings.SITE_URL).hostname or "localhost")


def _known_service(endpoint: str) -> bool:
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == s or (s.startswith(".") and host.endswith(s)) for s in SERVICES
    )


def subscribe(user, data: dict, device: str = "") -> PushSubscription:
    keys = data.get("keys") if isinstance(data.get("keys"), dict) else {}
    endpoint, p256dh, auth = str(data.get("endpoint") or ""), keys.get("p256dh"), keys.get("auth")
    if not (isinstance(p256dh, str) and isinstance(auth, str) and 0 < len(endpoint) <= 1000):
        raise ServiceError("That isn't a push subscription.")
    if len(p256dh) > 200 or len(auth) > 100 or not _known_service(endpoint):
        raise ServiceError("That isn't a push subscription.")
    mine = PushSubscription.objects.filter(user=user)
    # The same device under its address from before (the key changed).
    before = data.get("replaces")
    if isinstance(before, str) and before != endpoint:
        mine.filter(endpoint=before).delete()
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


def is_on(user, endpoint) -> bool:
    """Does this device get this person's notifications? Asked by the device,
    which can't tell by itself that its address died or is someone else's."""
    return PushSubscription.objects.filter(user=user, endpoint=str(endpoint or "")).exists()


def kinds(user) -> dict:
    """The kinds this person can be told about: claims only if invited to
    them, and what comes in through the homepage only the site's owner."""
    from . import leads, switches

    off = set()
    if not switches.on(user, "claims"):
        off.add("claims")
    if not leads.owns(user):
        off.add("office")
    return {k: v for k, v in KINDS.items() if k not in off}


def set_kinds(user, on) -> list[str]:
    on = set(on if isinstance(on, (list, tuple, set)) else [])
    asked, off = kinds(user), set(user.profile.push_off or [])
    # A kind that wasn't shown keeps what it was.
    user.profile.push_off = sorted(k for k in KINDS if (k not in on if k in asked else k in off))
    user.profile.save(update_fields=["push_off"])
    return user.profile.push_off


def state(user) -> dict:
    """For the profile page."""
    off = set(user.profile.push_off or [])
    return {
        "key": public_key(),
        "devices": user.push_subscriptions.count(),
        "kinds": [
            {"id": k, "label": str(label), "on": k not in off} for k, label in kinds(user).items()
        ],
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
            vapid_private_key=keys()[1],
            vapid_claims={"sub": subject()},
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
    if wall.in_background():
        return 0
    try:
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


def test(user, endpoint) -> None:
    """One push to the device that asks for it, whatever its owner has
    switched off. Raises ServiceError with what went wrong."""
    sub = PushSubscription.objects.filter(user=user, endpoint=str(endpoint or "")).first()
    if sub is None:
        raise ServiceError(_("Notifications aren't on for this device. Turn them on again."))
    if not limits.push_test_allowed(user):
        raise ServiceError(_("That's enough tests for now. Try again in an hour."))
    title = _("Test from %(site)s") % {"site": settings.SITE_NAME}
    body = _("Notifications work on this device.")
    status = _post(
        sub, json.dumps({"title": title, "body": body, "url": "/profile/#phone", "tag": "test"})
    )
    if 200 <= status < 300:
        PushSubscription.objects.filter(pk=sub.pk).update(last_sent=timezone.now())
        return
    log.warning("Test push to subscription %s answered %s", sub.pk, status)
    if status in (404, 410):
        sub.delete()
        raise ServiceError(_("Notifications aren't on for this device. Turn them on again."))
    if not status:
        raise ServiceError(_("The push service didn't answer. Try again in a moment."))
    raise ServiceError(
        _("The push service refused the notification (code %(code)s).") % {"code": status}
    )
