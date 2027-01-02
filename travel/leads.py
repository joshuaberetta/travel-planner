"""The people and businesses who wrote through the homepage: the waiting list
(NewsletterSubscriber) and travel businesses that want to be a partner
(ProviderLead). For the site's owner alone, who sees and manages them at
/office/joining/ and is told of each new one in the app as well as by email.

Nothing here writes to anyone by itself. The one email it can send is an
invitation, to one person, when the owner presses the button for them or
approves a proposal that names them.

What they typed is other people's text, and their addresses are personal:
neither goes into a log, a push or a message from Vee, which the model reads.
"""

import logging
import secrets
from datetime import timedelta

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Case, Exists, OuterRef, Q, Value, When
from django.utils import timezone, translation

from . import invites, limits, notify, office, push, vee, wall
from .language import ENGLISH, known
from .models import Invite, NewsletterSubscriber, ProviderLead
from .pages import url
from .services import NotFound, ServiceError

log = logging.getLogger(__name__)
PAGE = 50
KIND = "office"  # of the notification, in push.KINDS
AGAIN_AFTER = timedelta(minutes=10)

WAITLIST = {
    "waiting": "Waiting",
    "unconfirmed": "Address not confirmed",
    "invited": "Invited",
    "joined": "Joined",
    "aside": "Set aside",
    "stopped": "Asked for no more emails",
}
PARTNERS = {"new": "New", "contacted": "Contacted", "closed": "Closed"}


def owns(user) -> bool:
    return bool(office.allowed(user) and user.is_superuser)


def _need(user) -> None:
    if not owns(user):
        raise NotFound("No such page.")


def _pk(raw) -> int:
    try:
        return int(raw)
    except (TypeError, ValueError):
        raise ServiceError("There is no entry with that id.") from None


# --- The waiting list ---------------------------------------------------------


def waitlist():
    """Everyone on the list, each with their `status`."""
    accounts = get_user_model().objects.filter(wall.real(), email__iexact=OuterRef("email"))
    addresses = EmailAddress.objects.filter(email__iexact=OuterRef("email"), verified=True)
    mine = Invite.objects.filter(subscriber=OuterRef("pk"))
    used = mine.filter(accepted_at__isnull=False)
    return NewsletterSubscriber.objects.annotate(
        status=Case(
            When(Exists(used) | Exists(accounts) | Exists(addresses), then=Value("joined")),
            When(set_aside_at__isnull=False, then=Value("aside")),
            When(unsubscribed_at__isnull=False, then=Value("stopped")),
            When(Exists(mine), then=Value("invited")),
            When(confirmed_at__isnull=True, then=Value("unconfirmed")),
            default=Value("waiting"),
        )
    ).order_by("-created", "-pk")


def _day(when) -> str | None:
    return timezone.localtime(when).date().isoformat() if when else None


def _expires(invite):
    return invite.created + timedelta(days=settings.INVITE_DAYS)


def _person(s, invite) -> dict:
    return {
        "id": s.pk,
        "email": s.email,
        "joined_list": _day(s.created),
        "confirmed": _day(s.confirmed_at),
        "typed_in": s.typed_in,
        "gets_newsletter": bool(s.confirmed_at and not s.unsubscribed_at),
        "language": dict(settings.LANGUAGES)[notify.language_of(s.language)],
        "source": " · ".join(x for x in (s.source, s.campaign) if x),
        "status": s.status,
        "status_label": WAITLIST[s.status],
        "invited": _day(invite.created) if invite else None,
        "link_until": _day(_expires(invite)) if invite and not invite.accepted_at else None,
        "link_expired": bool(
            invite and not invite.accepted_at and _expires(invite) < timezone.now()
        ),
    }


def _count(rows) -> dict:
    return {key: rows.filter(status=key).count() for key in WAITLIST}


def _part(rows, page) -> tuple[list, dict]:
    total, page = rows.count(), max(page or 1, 1)
    first = (page - 1) * PAGE
    return list(rows[first : first + PAGE]), {
        "total": total,
        "page": page,
        "next_page": page + 1 if first + PAGE < total else None,
    }


def people(status: str = "", q: str = "", page: int = 1, only: int | None = None) -> dict:
    rows = waitlist()
    if only:
        rows = rows.filter(pk=only)
    if status in WAITLIST:
        rows = rows.filter(status=status)
    if q := " ".join(str(q or "").split())[:100]:
        rows = rows.filter(email__icontains=q)
    found, pages = _part(rows, page)
    last = {}
    for invite in Invite.objects.filter(subscriber__in=found).order_by("created"):
        last[invite.subscriber_id] = invite
    return {"people": [_person(s, last.get(s.pk)) for s in found], **pages}


def find_person(pk) -> NewsletterSubscriber:
    found = waitlist().filter(pk=_pk(pk)).first()
    if found is None:
        raise ServiceError("There is no one on the waiting list with that id.")
    return found


def can_invite(person, again: bool) -> None:
    """Raises, in words, when this person can't be sent an invitation."""
    why = {
        "joined": "They already have an account.",
        "aside": "They are set aside. Put them back on the list first.",
        "stopped": "They asked for no more emails.",
        "unconfirmed": "They haven't confirmed that the address is theirs, so it gets no email.",
    }.get(person.status)
    if why:
        raise ServiceError(why)
    if not invites.invites_enabled():
        raise ServiceError("Invitations are off: signing up isn't by invitation at the moment.")
    if wall.test_address(person.email):
        raise ServiceError("That address belongs to a test account.")
    if person.status == "invited" and not again:
        raise ServiceError("They have already been invited. To send another, choose Invite again.")


def _address(raw) -> str:
    email = str(raw or "").strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        raise ServiceError("That isn't an email address.") from None
    if len(email) > 254:
        raise ServiceError("That address is too long.")
    return email


def _language(raw) -> str:
    if raw and not known(raw):
        raise ServiceError(f"language is one of: {', '.join(dict(settings.LANGUAGES))}.")
    return known(raw) or ENGLISH


def _unasked(person) -> None:
    """Someone the owner vouches for needn't have confirmed the address first."""
    if person.status == "unconfirmed":
        person.status = "waiting"


def typed(email, language: str = "") -> NewsletterSubscriber:
    """The entry for an address the owner typed: theirs on the list, or a new
    one, not saved. Raises when they can't be invited."""
    email, language = _address(email), _language(language)
    person = waitlist().filter(email__iexact=email).first()
    if person is None:
        person = NewsletterSubscriber(email=email, language=language, typed_in=True)
        has_one = get_user_model().objects.filter(wall.real(), email__iexact=email).exists() or (
            EmailAddress.objects.filter(email__iexact=email, verified=True).exists()
        )
        person.status = "joined" if has_one else "waiting"
    _unasked(person)
    can_invite(person, False)
    return person


def invite_address(by, email, language: str = "") -> str:
    """Invite someone by their address, whether or not they are on the list.
    The link makes an account and nothing else."""
    _need(by)
    with transaction.atomic():
        person = typed(email, language)
        if person.pk is None:
            # Pressed twice, the second finds the first one's entry, and waits for it.
            person, _new = NewsletterSubscriber.objects.get_or_create(
                email=person.email, defaults={"language": person.language, "typed_in": True}
            )
        return invite(by, person.pk, typed_address=True)


def invite(by, pk, again: bool = False, typed_address: bool = False) -> str:
    """Email one person on the list a link to make an account. A second one
    has to be asked for as such; it replaces the link in the first."""
    _need(by)
    with transaction.atomic():
        # One at a time, so that two presses can't both be the first.
        NewsletterSubscriber.objects.select_for_update().filter(pk=_pk(pk)).first()
        person = find_person(pk)
        if typed_address:
            _unasked(person)
        can_invite(person, again)
        token, now = secrets.token_urlsafe(24), timezone.now()
        sent = Invite.objects.filter(subscriber=person).order_by("-created").first()
        if sent is None:
            sent = Invite(inviter=by, email=person.email, subscriber=person)
        elif now - sent.created < AGAIN_AFTER:
            raise ServiceError("They were sent an invitation a few minutes ago.")
        sent.token_hash, sent.created = invites.hashed(token), now
        sent.save()
        if not notify.waitlist_invite(person, token):
            raise ServiceError("The email could not be sent, so nothing has changed. Try again.")
    log.info("waiting list invite id=%s subscriber=%s by user=%s", sent.pk, person.pk, by.pk)
    return f"Invited {person.email}. The link works once, for {settings.INVITE_DAYS} days."


def set_person(by, pk, status: str) -> str:
    """Set someone aside, or put them back. Sends nothing, deletes nothing."""
    _need(by)
    person = find_person(pk)
    if status not in ("aside", "waiting"):
        raise ServiceError("status is aside or waiting.")
    NewsletterSubscriber.objects.filter(pk=person.pk).update(
        set_aside_at=(person.set_aside_at or timezone.now()) if status == "aside" else None
    )
    log.info("waiting list subscriber=%s %s by user=%s", person.pk, status, by.pk)
    if status == "aside":
        said = f"Set {person.email} aside. They hear nothing of it."
        if person.status == "invited":
            said += " The link they were sent doesn't work until you put them back."
        if person.confirmed_at and not person.unsubscribed_at:
            said += " They still get the newsletter."
        return said
    return f"Put {person.email} back on the list."


# --- Businesses that want to be a partner -------------------------------------


def _partners():
    return ProviderLead.objects.annotate(
        status=Case(
            When(closed_at__isnull=False, then=Value("closed")),
            When(contacted_at__isnull=False, then=Value("contacted")),
            default=Value("new"),
        )
    ).order_by("-created", "-pk")


def partners(status: str = "", q: str = "", page: int = 1, only: int | None = None) -> dict:
    rows = _partners()
    if only:
        rows = rows.filter(pk=only)
    if status in PARTNERS:
        rows = rows.filter(status=status)
    if q := " ".join(str(q or "").split())[:100]:
        rows = rows.filter(Q(business__icontains=q) | Q(email__icontains=q) | Q(where__icontains=q))
    found, pages = _part(rows, page)
    return {
        "partners": [
            {
                "id": r.pk,
                "business": r.business,
                "kind": r.get_kind_display(),
                "email": r.email,
                "website": r.website,
                "where": r.where,
                "note": r.note,
                "written": _day(r.created),
                "status": r.status,
                "status_label": PARTNERS[r.status],
                "contacted": _day(r.contacted_at),
                "closed": _day(r.closed_at),
            }
            for r in found
        ],
        **pages,
    }


def set_partner(by, pk, status: str) -> str:
    """Record where things stand with a business. Writes to nobody."""
    _need(by)
    if status not in PARTNERS:
        raise ServiceError(f"status is one of: {', '.join(PARTNERS)}.")
    lead = ProviderLead.objects.filter(pk=_pk(pk)).first()
    if lead is None:
        raise ServiceError("There is no business with that id.")
    now = timezone.now()
    if status == "new":
        lead.contacted_at = lead.closed_at = None
    elif status == "contacted":
        lead.contacted_at, lead.closed_at = lead.contacted_at or now, None
    else:
        lead.closed_at = lead.closed_at or now
    lead.save(update_fields=["contacted_at", "closed_at"])
    log.info("partner lead=%s %s by user=%s", lead.pk, status, by.pk)
    return f"{lead.business}: {PARTNERS[status].lower()}."


def counts() -> dict:
    """What waits for the owner, for the back office's first page."""
    return {
        "waiting": waitlist().filter(status="waiting").count(),
        "partners": _partners().filter(status="new").count(),
        "url": url("office_joining"),
    }


def page(get) -> dict:
    """Both lists, as /office/joining/ shows them."""

    def number(key):
        raw = get.get(key, "")
        return int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 10 else None

    w, p, q = number("w"), number("p"), get.get("q", "").strip()[:100]
    status, stage = get.get("status", ""), get.get("stage", "")
    return {
        "waitlist": None
        if p
        else people(status, q, number("page") or 1, w) | {"counts": _count(waitlist())},
        "partner": None if w else partners(stage, q, number("more") or 1, p),
        "q": q,
        "status": status if status in WAITLIST else "",
        "stage": stage if stage in PARTNERS else "",
        "statuses": WAITLIST,
        "stages": PARTNERS,
        "one": bool(w or p),
        "invites_on": invites.invites_enabled(),
        "days": settings.INVITE_DAYS,
        "languages": [list(pair) for pair in settings.LANGUAGES],
        "urls": {"office": url("office"), "all": url("office_joining")},
    }


# --- Telling the owner --------------------------------------------------------


def _tell(what: str, pk: int, text: str, title: str) -> None:
    """In the app and on their devices, next to the email. Says that there is
    something, never who: it shows on a lock screen and Vee's model reads it."""
    if limits.office_told(what):
        return
    to = f"{url('office_joining')}?{what[0]}={pk}"
    with translation.override(ENGLISH):  # as the back office is
        for user in get_user_model().objects.filter(is_superuser=True, is_active=True):
            if owns(user):
                links = [vee.link(title, to, icon="inbox")]
                vee.write(user, KIND, text, links=links, once=f"{what}-{pk}")
                push.tell(user, KIND, text, to)


def joined_list(subscriber) -> None:
    _tell("waitlist", subscriber.pk, "Someone joined the waiting list", "Waiting list")


def made_account(subscriber) -> None:
    _tell(
        "waitlist-in",
        subscriber.pk,
        "Someone you invited made their account",
        "Waiting list",
    )


def partner_wrote(lead) -> None:
    _tell("partner", lead.pk, "A business asked about being a partner", "Partner enquiry")
