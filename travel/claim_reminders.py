"""Reminders of a claim's dates, by email and on the phone: 14, 7 and 2 days
before, and once on the day.

A reminder says only that an insurance claim has a date coming. It never
names the claim, a clinic, a condition or an amount, carries no attachment,
and links to the list of claims, not to one of them."""

import datetime as dt
import logging

from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from . import claims, notify, push, switches
from .language import speaking
from .models_claims import Claim, ClaimReminder

log = logging.getLogger(__name__)

BEFORE = (14, 7, 2, 0)
CLAIM_BY, REPLY_BY, APPEAL_BY = "claim_by", "reply_by", "appeal_by"
S = Claim.Status


def dates(claim: Claim) -> list[tuple[str, dt.date]]:
    """The dates still ahead of this claim, for where it stands now."""
    found = []
    if claim.status in (S.COLLECTING, S.READY):
        by = claims.claim_by(claim)
        if by:
            found.append((CLAIM_BY, by))
    if claim.status == S.MORE_INFO and claim.reply_by:
        found.append((REPLY_BY, claim.reply_by))
    appeal = claims.appeal_by(claim)
    if appeal:
        found.append((APPEAL_BY, appeal))
    return found


def words(claim: Claim, what: str, due: dt.date) -> str:
    day = date_format(due, "j F")
    if what == REPLY_BY:
        return _("An insurance claim needs an answer by %(date)s") % {"date": day}
    if what == APPEAL_BY:
        return _("An insurance claim can be appealed until %(date)s") % {"date": day}
    if claims.missing(claim):
        return _("An insurance claim needs a document by %(date)s") % {"date": day}
    return _("An insurance claim is ready and needs sending by %(date)s") % {"date": day}


def send(today: dt.date | None = None) -> int:
    """Send what is due today. Each goes once: it is recorded before it is
    sent, so a failed send is not retried into someone's inbox twice."""
    today = today or timezone.localdate()
    sent = 0
    open_claims = (
        Claim.objects.filter(reminders=True, owner__is_active=True)
        .exclude(status__in=Claim.OVER)
        .select_related("owner__profile", "policy")
    )
    for claim in open_claims:
        if not switches.on(claim.owner, "claims"):
            continue  # its page is closed to them
        for what, due in dates(claim):
            days = (due - today).days
            if days not in BEFORE:
                continue
            _row, new = ClaimReminder.objects.get_or_create(
                claim=claim, what=what, due=due, days=days
            )
            if not new:
                continue
            user = claim.owner
            with speaking(user):
                subject = words(claim, what, due)
                path = reverse("travel:claims")
                push.tell(user, "claims", subject, path)
                if user.email:
                    body = "\n\n".join(
                        [
                            subject + ".",
                            notify.site_url(path),
                            _(
                                "You can turn these reminders off on the claim. This email "
                                "leaves the details out on purpose."
                            ),
                        ]
                    )
                    notify._to_address(user.email, subject, body + "\n")
            log.info("claim reminder claim=%s what=%s days=%s", claim.pk, what, days)
            sent += 1
    return sent
