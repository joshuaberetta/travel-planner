"""Overlap emails: immediate (from check_overlaps) or a weekly digest
(send_digests). Each overlap is announced once, and again only after it
changes materially (overlaps.sync clears notified_at)."""

from django.utils import timezone

from . import access, known, notify, present
from .dates import format_dates
from .models import Overlap


def describe(user, overlap, levels) -> dict | None:
    """What the email may say about one overlap, or None if the viewer may no
    longer see it at Location level."""
    theirs = overlap.their_stay
    level = access.level_for(user, theirs, levels)
    if level < access.Level.LOCATION:
        return None
    if overlap.kind == Overlap.Kind.NEAR_DATES:
        days = (overlap.end_date - overlap.start_date).days
        when = (
            f"{overlap.start_date:%-d %b} and {overlap.end_date:%-d %b} "
            f"({days} day{'s' if days != 1 else ''} apart)"
        )
    else:
        when = format_dates(overlap.start_date, overlap.end_date)
    return {
        "friend": theirs.person.name,
        "kind": overlap.get_kind_display(),
        "place": present.place_label(theirs.place),
        "title": theirs.label if level >= access.Level.DETAILS else "",
        "when": when,
        "distance_km": overlap.distance_km,
        "possible": overlap.possible,
        "mine": overlap.my_stay.label,
    }


def pending(user):
    return (
        Overlap.objects.filter(viewer=user, together=False, notified_at__isnull=True)
        .select_related("my_stay__place", "their_stay__place", "their_stay__person")
        .order_by("start_date")
    )


def send_pending(user, digest: bool) -> int:
    """Email the user's unannounced overlaps. Returns how many were sent;
    marks them announced only if the email went out."""
    rows = list(pending(user))
    if not rows:
        return 0
    levels = access.followed_levels(user)
    items = []
    for o in rows:
        item = describe(user, o, levels)
        if item is not None:
            items.append(item)
    sent = notify.overlaps_email(user, items, digest=digest) if items else True
    if sent:
        Overlap.objects.filter(pk__in=[o.pk for o in rows]).update(notified_at=timezone.now())
        return len(items)
    return 0


def wants(user, setting) -> bool:
    profile = getattr(user, "profile", None)
    return bool(user.email) and profile is not None and profile.overlap_emails == setting


def send_reach_out_reminders(user) -> int:
    """Email reminders that are due for people the user knows near upcoming
    stays; each (person, stay) once."""
    if not user.email or user.profile.reach_out_weeks == 0:
        # A per-person lead time still counts only if reminders are on.
        return 0
    matches = known.due(user)
    if not matches or not notify.reach_out_email(user, matches):
        return 0
    now = timezone.now()
    for m in matches:
        known.record(m, reminded_at=now)
    return len(matches)
