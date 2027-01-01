"""Insurance claims: what to collect, what is missing and by when.

Every function takes the user and reaches only what is theirs; someone else's
claim is "not found", never "not allowed". Vagemo never sends, emails or signs
a claim, and never says whether something is covered."""

import datetime as dt
import hashlib
import io
import json
import logging
import zipfile
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from . import claim_templates, vault
from .amounts import read_amount
from .claim_templates import CLAIM, PAYMENT, VISIT
from .dates import short_date
from .language import money_amount
from .models import Expense
from .models_claims import (
    Claim,
    ClaimFile,
    ClaimItem,
    ClaimLog,
    ClaimPayment,
    ClaimVisit,
    InsurancePolicy,
    PolicyPeriod,
)
from .services import NotFound, ServiceError

log = logging.getLogger(__name__)
__all__ = ["ClaimFile", "short_date"]

MAX_FILE = 10 * 1024 * 1024
MAX_CLAIM = 150 * 1024 * 1024
MAX_FILES = 60
MAX_PERIODS = 200
MISSING, INCOMPLETE, COMPLETE, SKIPPED = "missing", "incomplete", "complete", "skipped"


class ClaimError(ServiceError):
    pass


def _fail(message):
    raise ClaimError(message, {"__all__": [message]})


def _date(value, what) -> dt.date:
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value or "").strip())
    except (ValueError, TypeError):
        _fail(_("%(what)s needs a date.") % {"what": what})


def _amount(value, what="") -> Decimal:
    try:
        amount = value if isinstance(value, Decimal) else read_amount(value)
        if amount is None:
            raise InvalidOperation
    except InvalidOperation:
        _fail(_("%(what)s: that amount isn't a number.") % {"what": what or _("Amount")})
    if not amount.is_finite() or amount <= 0 or amount >= Decimal("10000000000"):
        _fail(_("%(what)s: that amount isn't a number.") % {"what": what or _("Amount")})
    return amount.quantize(Decimal("0.01"))


# --- The policy ---------------------------------------------------------------


def policy(user) -> InsurancePolicy | None:
    return InsurancePolicy.objects.filter(owner=user).first()


def save_policy(user, data: dict) -> InsurancePolicy:
    insurer = str(data.get("insurer") or "").strip()
    template = str(data.get("template") or "")
    if template not in claim_templates.TEMPLATES:
        template = claim_templates.DEFAULT
    chosen = claim_templates.get(template)
    insurer = insurer or chosen["insurer"]
    if not insurer:
        _fail(_("Say who the insurer is."))
    renews = str(data.get("renews_days") or "").strip()
    try:
        renews = int(renews) if renews else None
    except ValueError:
        _fail(_("The renewal needs a number of days."))
    if renews is not None and not 1 <= renews <= 366:
        _fail(_("The renewal needs a number of days."))
    mine = policy(user) or InsurancePolicy(owner=user)
    mine.template = template
    mine.insurer = insurer[:120]
    mine.plan = (str(data.get("plan") or "").strip() or chosen["plan"])[:120]
    mine.number = str(data.get("number") or "").strip()[:80]
    mine.contact = str(data.get("contact") or "").strip()[:200]
    mine.renews_days = renews
    mine.notes = str(data.get("notes") or "").strip()[:4000]
    mine.save()
    return mine


def add_period(user, start, end="", count=1) -> list[PolicyPeriod]:
    """Add a period, or several in a row for a policy that renews: with no
    end, each lasts the policy's renewal length."""
    mine = policy(user)
    if not mine:
        _fail(_("Add your policy first."))
    start = _date(start, _("The period"))
    try:
        count = max(1, min(int(count or 1), 60))
    except (TypeError, ValueError):
        count = 1
    if end:
        end = _date(end, _("The period"))
        if end < start:
            _fail(_("The period ends before it starts."))
        length = (end - start).days + 1
    elif mine.renews_days:
        length = mine.renews_days
    else:
        _fail(_("Say when the period ends, or how often the policy renews."))
    if mine.periods.count() + count > MAX_PERIODS:
        _fail(_("That is more periods than a policy can have here."))
    made = []
    for _i in range(count):
        last = start + dt.timedelta(days=length - 1)
        if mine.periods.filter(start__lte=last, end__gte=start).exists():
            _fail(_("That overlaps a period you already have."))
        made.append(PolicyPeriod.objects.create(policy=mine, start=start, end=last))
        start = last + dt.timedelta(days=1)
    return made


def remove_period(user, pk) -> None:
    PolicyPeriod.objects.filter(policy__owner=user, pk=_int(pk)).delete()


def period_for(mine, day):
    """The period a visit fell in, from the policy's periods."""
    if not mine:
        return None
    return next((p for p in mine.periods.all() if p.start <= day <= p.end), None)


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


# --- Claims -------------------------------------------------------------------


def get(user, code) -> Claim:
    try:
        return Claim.objects.select_related("policy").get(owner=user, code=str(code))
    except Claim.DoesNotExist:
        raise NotFound(_("No such claim.")) from None


def mine(user):
    return Claim.objects.filter(owner=user)


def save_claim(user, data: dict, claim: Claim | None = None) -> Claim:
    title = str(data.get("title") or "").strip()
    if not title:
        _fail(_("Give the claim a title, such as “Ankle, March”."))
    if claim is None:
        own = policy(user)
        template = own.template if own else claim_templates.DEFAULT
        claim = Claim(
            owner=user,
            policy=own,
            template=template,
            template_version=claim_templates.get(template)["version"],
        )
    claim.title = title[:120]
    claim.country = str(data.get("country") or "").strip().upper()[:2]
    claim.reference = str(data.get("reference") or "").strip()[:80]
    if "reminders_shown" in data:
        claim.reminders = bool(data.get("reminders"))
    claim.accident = bool(data.get("accident"))
    claim.hospital_stay = bool(data.get("hospital_stay"))
    claim.save()
    sync(claim)
    return claim


def set_status(user, claim: Claim, data: dict) -> Claim:
    status = str(data.get("status") or "")
    if status not in Claim.Status.values:
        _fail(_("Choose a status."))
    claim.status = status
    if "reply_by" in data:
        claim.reply_by = _date(data["reply_by"], _("Reply by")) if data["reply_by"] else None
    if "refused_on" in data:
        given = data["refused_on"]
        claim.refused_on = _date(given, _("Refused on")) if given else None
    if status == Claim.Status.REFUSED and not claim.refused_on:
        claim.refused_on = timezone.localdate()
    if status != Claim.Status.MORE_INFO and "reply_by" not in data:
        claim.reply_by = None
    for key, what in (("paid", _("Paid by the insurer")), ("refused", _("Refused"))):
        if key in data:
            setattr(claim, key, _amount(data[key], what) if str(data[key]).strip() else None)
    if "currency" in data:
        claim.currency = str(data["currency"] or "").strip().upper()[:3]
    if "appeals" in data:
        claim.appeals = max(0, min(_int(data["appeals"]), 9))
    if status not in Claim.OVER:
        claim.keep_files = None  # asked again if it closes again
    claim.save()
    return claim


def add_visit(user, claim: Claim, data: dict) -> ClaimVisit:
    provider = str(data.get("provider") or "").strip()
    if not provider:
        _fail(_("Say where you went."))
    kind = str(data.get("kind") or "")
    if kind not in ClaimVisit.Kind.values:
        kind = ClaimVisit.Kind.CLINIC
    if claim.visits.count() >= 40:
        _fail(_("That is more visits than one claim can hold."))
    visit = ClaimVisit.objects.create(
        claim=claim,
        kind=kind,
        provider=provider[:120],
        date=_date(data.get("date"), _("The visit")),
        tests=bool(data.get("tests")),
    )
    sync(claim)
    return visit


def remove_visit(user, claim: Claim, pk) -> None:
    claim.visits.filter(pk=_int(pk)).delete()  # its payments, items and files go with it
    sync(claim)


def add_payment(user, claim: Claim, data: dict) -> ClaimPayment:
    visit = claim.visits.filter(pk=_int(data.get("visit"))).first()
    if not visit:
        _fail(_("Choose the visit this was paid at."))
    currency = str(data.get("currency") or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        _fail(_("Give the currency as three letters, such as EUR."))
    expense = None
    if data.get("expense"):
        # Only ever one of the user's own; the expense is not told about the claim.
        expense = Expense.objects.filter(owner=user, code=str(data["expense"])).first()
    payment = ClaimPayment.objects.create(
        visit=visit,
        amount=_amount(data.get("amount")),
        currency=currency,
        paid_on=_date(data.get("paid_on") or visit.date, _("The payment")),
        expense=expense,
    )
    sync(claim)
    return payment


def remove_payment(user, claim: Claim, pk) -> None:
    ClaimPayment.objects.filter(visit__claim=claim, pk=_int(pk)).delete()
    sync(claim)


# --- The checklist ------------------------------------------------------------


# --- The expenses a claim is for ----------------------------------------------
#
# An expense knows nothing of the claim it is in. What a claim's progress
# means for the money is only ever offered to the owner, never done unasked.

SENT = (
    Claim.Status.SUBMITTED,
    Claim.Status.MORE_INFO,
    Claim.Status.APPROVED,
    Claim.Status.APPEALING,
    Claim.Status.PART_PAID,
)
COMING_BACK, NOT_COMING, PART_CAME = "coming_back", "not_coming_back", "part_paid"


def linked_expenses(claim: Claim) -> list:
    """The owner's own expenses this claim's payments point at, each once."""
    seen, out = set(), []
    for visit in claim.visits.prefetch_related("payments__expense"):
        for payment in visit.payments.all():
            e = payment.expense
            if e is not None and e.owner_id == claim.owner_id and e.pk not in seen:
                seen.add(e.pk)
                out.append(e)
    return out


def money_offers(claim: Claim) -> list[dict]:
    """What the claim's progress could change on its expenses, for the owner
    to take or leave. A work expense is left alone: that comes back from
    work, not from an insurer."""
    waiting = (Expense.Claim.REIMBURSABLE, Expense.Claim.CLAIMED)
    own = [e for e in linked_expenses(claim) if not e.is_work and e.actual]
    plain = [e for e in own if not e.claim]
    open_ = [e for e in own if e.claim in waiting]
    status, out = claim.status, []

    def offer(kind, text, button, expenses, can_apply=True):
        out.append(
            {
                "kind": kind,
                "text": text,
                "button": button,
                "can_apply": can_apply,
                "expenses": [
                    {
                        "id": e.pk,
                        "code": e.code,
                        "description": e.description,
                        "amount": f"{e.actual:.2f} {e.currency}",
                    }
                    for e in expenses
                ],
            }
        )

    if status in (Claim.Status.REFUSED, Claim.Status.WITHDRAWN) and open_:
        offer(
            NOT_COMING,
            _(
                "These are marked as coming back, and this claim won't pay them. Count "
                "them as your own spending, in the month of each cost?"
            ),
            _("Count as my own spending"),
            open_,
        )
    elif status == Claim.Status.PART_PAID and claim.paid is not None and open_:
        one = open_[0]
        if len(open_) == 1 and claim.currency in ("", one.currency):
            offer(
                PART_CAME,
                _(
                    "The insurer paid %(paid)s. Note that as paid back on this expense? "
                    "The rest then counts as your own spending, in the month of the cost."
                )
                % {"paid": f"{money_amount(claim.paid, one.currency)} {one.currency}"},
                _("Note what was paid"),
                open_,
            )
        else:
            offer(
                PART_CAME,
                _(
                    "The insurer paid part. Say on each expense what came back: the rest "
                    "then counts as your own spending."
                ),
                "",
                open_,
                can_apply=False,
            )
    elif status not in (Claim.Status.REFUSED, *Claim.OVER) and plain:
        offer(
            COMING_BACK,
            _(
                "These count as your own spending for now. Mark them as coming back from "
                "your insurance? They then show as owed to you and leave your spending."
            ),
            _("Mark as coming back"),
            plain,
        )
    return out


@transaction.atomic
def apply_money_offer(user, claim: Claim, kind, channel: str = "web") -> list:
    """Do what one offer says, at the owner's word. Each expense is changed
    as its own form would, and logged. Returns the expenses changed."""
    from . import money, services

    offered = next((o for o in money_offers(claim) if o["kind"] == kind), None)
    if offered is None or not offered["can_apply"]:
        _fail(_("There is nothing of that kind to change on this claim."))
    by_id = {e.pk: e for e in linked_expenses(claim)}
    changed = []
    for row in offered["expenses"]:
        e = by_id[row["id"]]
        if kind == COMING_BACK:
            sent = claim.status in SENT
            data = {
                "claim": Expense.Claim.CLAIMED if sent else Expense.Claim.REIMBURSABLE,
                "back_from": e.back_from or _("Insurance"),
            }
        elif kind == NOT_COMING:
            # What already came back stays; the rest is the owner's own.
            data = {"claim": Expense.Claim.REIMBURSED} if e.back_got else {"claim": ""}
        else:
            expected = money.back_of(e)[0]
            data = {
                "claim": Expense.Claim.REIMBURSED,
                "back_got": str(min(claim.paid, expected)),
                "back_date": timezone.localdate().isoformat(),
            }
        services.save_expense(user, data, e, channel=channel)
        changed.append(e)
    return changed


def _wanted(document: dict, claim: Claim, visit=None) -> bool:
    when = document["when"]
    if when == "always":
        return True
    if when == "accident":
        return claim.accident
    if when == "pharmacy":
        return visit.kind == ClaimVisit.Kind.PHARMACY
    if when == "treated":
        return visit.kind != ClaimVisit.Kind.PHARMACY
    if when == "tests":
        return visit.tests
    return False


def sync(claim: Claim) -> None:
    """Make the checklist match the claim's visits and payments. An item the
    claim no longer needs goes, unless a document was already added to it."""
    template = claim_templates.get(claim.template)
    want = set()
    visits = list(claim.visits.prefetch_related("payments"))
    for document in template["documents"]:
        if document["scope"] == CLAIM and _wanted(document, claim):
            want.add((document["kind"], None, None))
        for visit in visits:
            if document["scope"] == VISIT and _wanted(document, claim, visit):
                want.add((document["kind"], visit.pk, None))
            if document["scope"] == PAYMENT:
                for payment in visit.payments.all():
                    want.add((document["kind"], visit.pk, payment.pk))
    have = {}
    for item in claim.items.exclude(kind="").prefetch_related("files"):
        key = (item.kind, item.visit_id, item.payment_id)
        if key in want and key not in have:
            have[key] = item
        elif not item.files.all():
            item.delete()
    # In a steady order, so the list reads the same every time.
    rank = {document["kind"]: n for n, document in enumerate(template["documents"])}
    new = sorted(want - set(have), key=lambda k: (rank[k[0]], k[1] or 0, k[2] or 0))
    for kind, visit_pk, payment_pk in new:
        ClaimItem.objects.create(claim=claim, kind=kind, visit_id=visit_pk, payment_id=payment_pk)


def in_order(items, template) -> list:
    """Documents as the insurer's list has them, the user's own last."""
    rank = {document["kind"]: n for n, document in enumerate(template["documents"])}
    return sorted(items, key=lambda i: (rank.get(i.kind, len(rank)), i.pk))


def add_item(user, claim: Claim, label: str) -> ClaimItem:
    label = str(label or "").strip()
    if not label:
        _fail(_("Say what the document is."))
    return ClaimItem.objects.create(claim=claim, kind="", label=label[:120])


def _item(claim: Claim, pk) -> ClaimItem:
    item = claim.items.filter(pk=_int(pk)).first()
    if not item:
        raise NotFound(_("No such document."))
    return item


def skip_item(user, claim: Claim, pk, skipped=True) -> ClaimItem:
    item = _item(claim, pk)
    if not item.kind and skipped:
        delete_files(item.files.all())
        item.delete()
        return item
    item.skipped = bool(skipped)
    item.save(update_fields=["skipped"])
    return item


def answer_item(user, claim: Claim, pk, data: dict) -> ClaimItem:
    """Tick what a document says. Only yes or no is kept, never what it says."""
    item = _item(claim, pk)
    document = claim_templates.document(claim_templates.get(claim.template), item.kind) or {}
    old_date = item.document_date
    answers = {CURRENT: True} if item.answers.get(CURRENT) else {}
    for question in document.get("questions", []):
        given = data.get(question["key"])
        if given in ("yes", "no"):
            answers[question["key"]] = given == "yes"
    item.answers = answers
    if "document_date" in data:
        given = data["document_date"]
        item.document_date = _date(given, _("The document")) if given else None
        if item.document_date != old_date:
            answers.pop(CURRENT, None)  # a new date is a new report: asked again
            item.answers = answers
    item.save(update_fields=["answers", "document_date"])
    return item


CURRENT = "_current"  # the user said this report already takes the results into account


def _unchecked() -> str:
    return _("Not checked yet: tick what it says.")


def _outdated() -> str:
    return _(
        "This report is dated before the test results. Ask the doctor for an "
        "updated report that takes the results into account."
    )


def outdated(items) -> set:
    """Reports written before the results came back: they stay to sort out
    until a later one is given or the user says this one will do."""
    results = [i.document_date for i in items if i.kind == "results" and i.document_date]
    if not results:
        return set()
    return {
        i.pk
        for i in items
        if i.kind == "report"
        and i.document_date
        and i.document_date < max(results)
        and not i.answers.get(CURRENT)
    }


def report_current(user, claim: Claim, pk) -> ClaimItem:
    item = _item(claim, pk)
    item.answers = {**item.answers, CURRENT: True}
    item.save(update_fields=["answers"])
    return item


def state(
    item: ClaimItem, document: dict | None, files: int, stale: bool = False
) -> tuple[str, list[str]]:
    """Missing, incomplete or complete, and what is wrong in plain words."""
    if item.skipped:
        return SKIPPED, []
    if not files:
        return MISSING, []
    problems, unchecked = [], 0
    for question in (document or {}).get("questions", []):
        given = item.answers.get(question["key"])
        if given is False:
            problems.append(str(question["problem"]))
        elif given is None:
            unchecked += 1
    if unchecked:
        problems.append(_unchecked())
    if stale:
        problems.append(_outdated())
    return (INCOMPLETE if problems else COMPLETE), problems


def checklist(claim: Claim) -> dict:
    """The claim as its page shows it: visits with their documents, what is
    missing, the warnings and the dates."""
    template = claim_templates.get(claim.template)
    own = claim.policy
    visits = list(claim.visits.prefetch_related("payments__expense"))
    items = in_order(claim.items.prefetch_related("files"), template)
    by_visit, by_payment, whole = defaultdict(list), defaultdict(list), []
    counts = defaultdict(int)
    rows = {}
    stale = outdated(items)
    for item in items:
        document = claim_templates.document(template, item.kind)
        files = list(item.files.all())
        status, problems = state(item, document, len(files), item.pk in stale)
        counts[status] += 1
        row = {
            "id": item.pk,
            "kind": item.kind,
            "label": str(document["label"]) if document else item.label,
            "hint": str(document.get("hint", "")) if document else "",
            "own": not item.kind,
            "state": status,
            "problems": problems,
            "dated": bool(document and document.get("dated")),
            "date": item.document_date.isoformat() if item.document_date else "",
            "questions": [
                {
                    "key": question["key"],
                    "text": str(question["text"]),
                    "source": question["source"],
                    "answer": {True: "yes", False: "no"}.get(item.answers.get(question["key"]), ""),
                }
                for question in (document or {}).get("questions", [])
            ],
            "files": [file_row(f) for f in files],
            "prompts": [],
            "outdated": item.pk in stale and bool(files) and not item.skipped,
        }
        rows[item.pk] = (item, row)
        if item.payment_id:
            by_payment[item.payment_id].append(row)
        elif item.visit_id:
            by_visit[item.visit_id].append(row)
        else:
            whole.append(row)
    warnings, totals, deadlines = [], defaultdict(Decimal), []
    out = []
    for visit in visits:
        period = period_for(own, visit.date)
        if own and own.periods.all() and not period:
            warnings.append(
                _("The visit on %(date)s falls outside every period of your policy.")
                % {"date": _day(visit.date)}
            )
        payments = []
        for payment in visit.payments.all():
            totals[payment.currency] += payment.amount
            payments.append(
                {
                    "id": payment.pk,
                    "amount": f"{payment.amount:.2f}",
                    # As the reader writes amounts; "amount" stays plain for the connector.
                    "shown": money_amount(payment.amount, payment.currency),
                    "currency": payment.currency,
                    "paid_on": _day(payment.paid_on),
                    "expense": payment.expense.description if payment.expense else "",
                    "items": by_payment.get(payment.pk, []),
                }
            )
        out.append(
            {
                "id": visit.pk,
                "kind": visit.kind,
                "kind_label": visit.get_kind_display(),
                "provider": visit.provider,
                "date": _day(visit.date),
                "iso": visit.date.isoformat(),
                "tests": visit.tests,
                "outside": bool(own and own.periods.all() and not period),
                "items": by_visit.get(visit.pk, []),
                "payments": payments,
            }
        )
    by = claim_by(claim, visits, template)
    if by:
        deadlines.append(
            {
                "what": _("Last day to claim"),
                "date": _day(by),
                "iso": by.isoformat(),
                "note": _(
                    "Earliest possible deadline: counted from the end of the period the "
                    "visit fell in. Check your policy."
                ),
            }
        )
    if claim.reply_by:
        deadlines.append(
            {
                "what": _("Reply to the insurer by"),
                "date": _day(claim.reply_by),
                "iso": claim.reply_by.isoformat(),
                "note": "",
            }
        )
    appeal = appeal_by(claim, template)
    if appeal:
        left = max(0, (template["appeals"] or 0) - claim.appeals)
        deadlines.append(
            {
                "what": _("Appeal by"),
                "date": _day(appeal),
                "iso": appeal.isoformat(),
                "note": _("Appeals left: %(count)s.") % {"count": left},
            }
        )
    if claim.hospital_stay:
        warnings.append(_("For a hospital stay, tell the insurer before you are discharged."))
    if not own:
        warnings.append(_("Add your policy to see the last day to claim."))
    return {
        "visits": out,
        "whole": whole,
        "counts": {key: counts[key] for key in (MISSING, INCOMPLETE, COMPLETE, SKIPPED)},
        "missing": missing(claim, rows),
        "warnings": warnings,
        "deadlines": deadlines,
        "claimed": [
            {"currency": currency, "amount": f"{amount:.2f}"}
            for currency, amount in sorted(totals.items())
        ],
    }


def missing(claim: Claim, rows=None) -> list[str]:
    """What still stands between the claim and sending it, in plain words."""
    if rows is None:
        template = claim_templates.get(claim.template)
        rows = {}
        items = in_order(claim.items.prefetch_related("files"), template)
        stale = outdated(items)
        for item in items:
            document = claim_templates.document(template, item.kind)
            status, problems = state(item, document, len(item.files.all()), item.pk in stale)
            label = str(document["label"]) if document else item.label
            rows[item.pk] = (item, {"state": status, "problems": problems, "label": label})
    visits = {v.pk: v for v in claim.visits.all()}
    paid = {p.pk: (v, p) for v in visits.values() for p in v.payments.all()}
    lines = []
    for item, row in rows.values():
        if row["state"] not in (MISSING, INCOMPLETE):
            continue
        where = visits.get(item.visit_id)
        who = f"{where.provider}: " if where else ""
        if item.payment_id in paid and len(paid[item.payment_id][0].payments.all()) > 1:
            # Two payments at one place each need their own papers: say which.
            visit, payment = paid[item.payment_id]
            who = _("%(provider)s, the payment of %(amount)s %(currency)s on %(date)s: ") % {
                "provider": visit.provider,
                "amount": money_amount(payment.amount, payment.currency),
                "currency": payment.currency,
                "date": _day(payment.paid_on),
            }
        if row["state"] == MISSING:
            lines.append(_("%(who)s%(what)s missing.") % {"who": who, "what": row["label"]})
        else:
            for problem in row["problems"]:
                if problem == _unchecked():
                    problem = _("%(what)s: not checked yet.") % {"what": row["label"]}
                lines.append(f"{who}{problem}")
    if not visits:
        lines.append(_("Add the visits this claim is for."))
    # The same line twice (two payments alike) is said once, with a count.
    counted = {}
    for line in lines:
        counted[line] = counted.get(line, 0) + 1
    return [
        line if n == 1 else _("%(line)s (%(count)s times)") % {"line": line, "count": n}
        for line, n in counted.items()
    ]


def claim_by(claim: Claim, visits=None, template=None):
    """The last day to claim: so many days after the period the visit fell
    in ends. With several visits it is the earliest of them."""
    template = template or claim_templates.get(claim.template)
    days = template["claim_within_days"]
    if not days or not claim.policy:
        return None
    ends = [
        period.end
        for visit in (visits if visits is not None else claim.visits.all())
        if (period := period_for(claim.policy, visit.date))
    ]
    return min(ends) + dt.timedelta(days=days) if ends else None


def appeal_by(claim: Claim, template=None):
    template = template or claim_templates.get(claim.template)
    days = template["appeal_within_days"]
    if not days or not claim.refused_on:
        return None
    if claim.status not in (Claim.Status.REFUSED, Claim.Status.APPEALING, Claim.Status.PART_PAID):
        return None
    return claim.refused_on + dt.timedelta(days=days)


def _day(day: dt.date) -> str:
    return short_date(day)


# --- Files --------------------------------------------------------------------

KINDS = (
    ("application/pdf", ".pdf"),
    ("image/jpeg", ".jpg"),
    ("image/png", ".png"),
    ("image/webp", ".webp"),
    ("image/heic", ".heic"),
)
HEIC_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"heif")
SHOWN = ("image/jpeg", "image/png", "image/webp")  # a browser can show these in the page


def sniff(data: bytes) -> str:
    """What the file is, from its first bytes and never from its name."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:8] == b"ftyp" and data[8:12] in HEIC_BRANDS:
        return "image/heic"
    return ""


def add_file(user, target, name: str, data: bytes) -> ClaimFile:
    """Keep an original exactly as it came, encrypted. `target` is a claim's
    item, or the user's policy for its wording."""
    if not data:
        _fail(_("That file is empty."))
    if len(data) > MAX_FILE:
        _fail(_("That file is over 10 MB. Try a smaller one."))
    media_type = sniff(data)
    if not media_type:
        _fail(_("A document can be a PDF, or a JPEG, PNG, WebP or HEIC picture."))
    item = target if isinstance(target, ClaimItem) else None
    if item is not None:
        if item.claim.owner_id != user.pk:
            raise NotFound(_("No such document."))
        files = ClaimFile.objects.filter(item__claim=item.claim)
        if files.count() >= MAX_FILES:
            _fail(_("That is more files than one claim can hold."))
        if sum(files.values_list("size", flat=True)) + len(data) > MAX_CLAIM:
            _fail(_("That would take this claim over 150 MB."))
    name = " ".join(str(name or "").replace("/", " ").replace("\\", " ").split())[-200:]
    stored = ClaimFile(
        owner=user,
        item=item,
        name=name or _("document"),
        media_type=media_type,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )
    stored.blob.save("x", ContentFile(vault.seal(data)), save=True)
    if item is not None and item.skipped:
        item.skipped = False
        item.save(update_fields=["skipped"])
    return stored


def set_wording(user, name: str, data: bytes) -> ClaimFile:
    own = policy(user)
    if not own:
        _fail(_("Add your policy first."))
    old = own.wording
    stored = add_file(user, own, name, data)
    own.wording = stored
    own.save(update_fields=["wording"])
    if old:
        old.delete()
    return stored


def get_file(user, code) -> ClaimFile:
    try:
        return ClaimFile.objects.get(owner=user, code=str(code))
    except ClaimFile.DoesNotExist:
        raise NotFound(_("No such document.")) from None


def read_file(stored: ClaimFile) -> bytes:
    with stored.blob.open("rb") as f:
        return vault.unseal(f.read())


def remove_file(user, code) -> None:
    get_file(user, code).delete()  # the stored copy goes with the row (see signals)


def delete_files(files) -> int:
    count = 0
    for stored in list(files):
        stored.delete()
        count += 1
    return count


def file_row(stored: ClaimFile) -> dict:
    from django.urls import reverse

    return {
        "code": stored.code,
        "name": stored.name,
        "size": stored.size,
        "picture": stored.media_type in SHOWN,
        "url": reverse("travel:claim_file", args=[stored.code]),
    }


# --- The log, closing, deleting and export ------------------------------------


def add_log(user, claim: Claim, data: dict) -> ClaimLog:
    kind = str(data.get("kind") or "")
    if kind not in ClaimLog.Kind.values:
        kind = ClaimLog.Kind.NOTE
    return ClaimLog.objects.create(
        claim=claim,
        kind=kind,
        date=_date(data.get("date") or timezone.localdate(), _("The entry")),
        text=str(data.get("text") or "").strip()[:300],
    )


def remove_log(user, claim: Claim, pk) -> None:
    claim.log.filter(pk=_int(pk)).delete()


def keep_or_delete(user, claim: Claim, keep: bool) -> int:
    """The answer to "keep or delete its files?" once a claim is over."""
    removed = 0 if keep else delete_files(ClaimFile.objects.filter(item__claim=claim))
    claim.keep_files = bool(keep)
    claim.save(update_fields=["keep_files"])
    return removed


@transaction.atomic
def delete_claim(user, claim: Claim) -> None:
    """The claim, its log and every file of it, at once. Nothing brings it
    back: claims are not in the change history."""
    from . import health_consent

    delete_files(ClaimFile.objects.filter(item__claim=claim))
    owner = claim.owner
    claim.delete()
    left = Claim.objects.filter(owner=owner).count()
    health_consent.withdraw_if_none_left(owner, health_consent.CLAIMS, left)


def delete_policy(user) -> None:
    own = policy(user)
    if own:
        if own.wording:
            own.wording.delete()
        own.delete()  # claims stay, without a policy


def as_data(claim: Claim) -> dict:
    """The claim in full, for its owner's own export."""
    return {
        "title": claim.title,
        "status": claim.status,
        "country": claim.country,
        "reference": claim.reference,
        "accident": claim.accident,
        "hospital_stay": claim.hospital_stay,
        "template": claim.template,
        "template_version": claim.template_version,
        "paid": str(claim.paid) if claim.paid is not None else None,
        "refused": str(claim.refused) if claim.refused is not None else None,
        "currency": claim.currency,
        "reply_by": claim.reply_by.isoformat() if claim.reply_by else None,
        "refused_on": claim.refused_on.isoformat() if claim.refused_on else None,
        "appeals": claim.appeals,
        "created": claim.created.isoformat(),
        "visits": [
            {
                "kind": v.kind,
                "provider": v.provider,
                "date": v.date.isoformat(),
                "tests": v.tests,
                "payments": [
                    {
                        "amount": str(p.amount),
                        "currency": p.currency,
                        "paid_on": p.paid_on.isoformat(),
                    }
                    for p in v.payments.all()
                ],
            }
            for v in claim.visits.prefetch_related("payments")
        ],
        "documents": [
            {
                "kind": i.kind or i.label,
                "skipped": i.skipped,
                "answers": i.answers,
                "document_date": i.document_date.isoformat() if i.document_date else None,
                "files": [
                    {"name": f.name, "size": f.size, "sha256": f.sha256} for f in i.files.all()
                ],
            }
            for i in claim.items.prefetch_related("files")
        ],
        "log": [
            {"kind": entry.kind, "date": entry.date.isoformat(), "text": entry.text}
            for entry in claim.log.all()
        ],
    }


def export_for(user) -> dict:
    """For the account's own data file: everything but the files themselves."""
    own = policy(user)
    return {
        "insurance_policy": {
            "insurer": own.insurer,
            "plan": own.plan,
            "number": own.number,
            "contact": own.contact,
            "renews_days": own.renews_days,
            "notes": own.notes,
            "periods": [[p.start.isoformat(), p.end.isoformat()] for p in own.periods.all()],
        }
        if own
        else None,
        "insurance_claims": [as_data(claim) for claim in mine(user)],
    }


def export_zip(user, claim: Claim) -> bytes:
    """One download: the claim, its log and its files, unchanged."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("claim.json", json.dumps(as_data(claim), indent=1, ensure_ascii=False))
        number = 0
        for stored in ClaimFile.objects.filter(item__claim=claim).order_by("pk"):
            number += 1
            try:
                data = read_file(stored)
            except (vault.Unreadable, FileNotFoundError):
                log.error("claim file %s could not be read for export", stored.pk)
                continue
            ext = dict(KINDS).get(stored.media_type, "")
            base = stored.name.rsplit(".", 1)[0] if "." in stored.name else stored.name
            archive.writestr(f"files/{number:02d} {base}{ext}", data)
    return out.getvalue()
