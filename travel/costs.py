"""Shared costs on a group trip: adding them, splitting them, who owes whom.

Every joined member of the trip sees its costs. Organisers and members add
them; the person who added one, or an organiser, changes or deletes it.
View-only members only read. The feature is on when the trip's organiser has
the plan for it (billing "group_costs").

Money stays in the currency it was paid in. Balances are kept per currency
and never converted, so nothing depends on an exchange rate.
"""

import csv
import io
from collections import defaultdict
from datetime import date as Date
from decimal import ROUND_DOWN, Decimal, InvalidOperation

from django.core.files.base import ContentFile
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from . import billing, group, notify, receipts
from .amounts import read_amount
from .language import amount as show
from .models_costs import MAX_RECEIPTS, TripCost, TripCostShare, TripReceipt
from .models_group import TripMember

CENT = Decimal("0.01")
MAX_UPLOAD = 10 * 1024 * 1024
MAX_SIDE = 2000
Split = TripCost.Split


class CostError(group.GroupError):
    """The cost can't be saved as given; the message says why."""


# --- Who may ------------------------------------------------------------------


def enabled(trip) -> bool:
    return billing.has_feature(trip.owner, "group_costs")


def can_add(user, trip) -> bool:
    return group.can_post(user, trip) and enabled(trip)


def can_change(user, cost) -> bool:
    if not can_add(user, cost.trip):
        return False
    if cost.trip.pot:
        # A pot is kept by all its members: any of them fixes any entry, and
        # the pot shows who changed what (see `changes`).
        return True
    return cost.created_by_id == user.pk or group.can_manage(user, cost.trip)


def _need(ok: bool, message=None):
    if not ok:
        raise group.Denied(message or _("You can't do that on this trip."))


# --- Reading ------------------------------------------------------------------


def name(member) -> str:
    return notify.display_name(member.user) if member.user_id else _("Someone who left")


def people(trip) -> list:
    """Who a cost can be paid by or split with: joined organisers and members."""
    return list(group.participants(trip))


def everyone(trip) -> dict:
    """Members by id, with those who left but still appear in costs."""
    return {m.pk: m for m in TripMember.objects.filter(trip=trip).select_related("user__person")}


def costs(trip):
    return (
        TripCost.objects.filter(trip=trip, deleted_at__isnull=True)
        .select_related("label", "trip")
        .prefetch_related("shares", "receipts")
    )


def balances(trip, rows=None) -> dict:
    """Per currency, each member's balance: above zero they are owed money,
    below zero they owe. A currency where everyone is square is left out."""
    net: dict = defaultdict(lambda: defaultdict(Decimal))
    for cost in costs(trip) if rows is None else rows:
        net[cost.currency][cost.paid_by_id] += cost.amount
        for share in cost.shares.all():
            net[cost.currency][share.member_id] -= share.amount
    return {
        currency: {m: v for m, v in by.items() if v}
        for currency, by in sorted(net.items())
        if any(by.values())
    }


def settle(net: dict) -> list:
    """The fewest payments that square a currency: [(from, to, amount)]."""
    owes = sorted(((m, -v) for m, v in net.items() if v < 0), key=lambda x: (-x[1], x[0]))
    owed = sorted(((m, v) for m, v in net.items() if v > 0), key=lambda x: (-x[1], x[0]))
    out, i, j = [], 0, 0
    while i < len(owes) and j < len(owed):
        (debtor, debt), (creditor, credit) = owes[i], owed[j]
        pay = min(debt, credit)
        out.append((debtor, creditor, pay))
        owes[i], owed[j] = (debtor, debt - pay), (creditor, credit - pay)
        if owes[i][1] == 0:
            i += 1
        if owed[j][1] == 0:
            j += 1
    return out


def totals(trip, rows=None) -> dict:
    """What was spent per currency, payments between members left out."""
    out: dict = defaultdict(Decimal)
    for cost in costs(trip) if rows is None else rows:
        if not cost.is_payment:
            out[cost.currency] += cost.amount
    return dict(sorted(out.items()))


# --- Splitting ----------------------------------------------------------------


def _decimal(value, what: str) -> Decimal:
    try:
        number = Decimal(str(value).strip().replace(",", "."))
    except (InvalidOperation, AttributeError):
        raise CostError(_("%(what)s needs a number.") % {"what": what}) from None
    if not number.is_finite():
        raise CostError(_("%(what)s needs a number.") % {"what": what})
    return number


def _part(value, mode: str) -> Decimal:
    """One person's part. An amount is read as amounts are typed ("1,000" is
    a thousand); shares and percentages stay plain numbers."""
    if mode == Split.AMOUNT and isinstance(value, str) and value.strip():
        read = read_amount(value)
        if read is None:
            raise CostError(_("%(what)s needs a number.") % {"what": _("Each part")})
        return read
    return _decimal(value if value not in (None, "") else 0, _("Each part"))


def split(amount: Decimal, mode: str, parts: dict) -> dict:
    """Divide `amount` between the members in `parts` ({member id: value}).
    The value is ignored for an equal split, and is shares, a percentage or
    an amount otherwise. Returns {member id: amount}, adding up exactly:
    cents left over by rounding go to the largest remainders first."""
    if mode not in Split.values:
        raise CostError(_("Split equally, by shares, by percentage or by amount."))
    if not parts:
        raise CostError(_("Choose at least one person to split it with."))
    if mode == Split.EQUAL:
        weights = {m: Decimal(1) for m in parts}
    else:
        weights = {m: _part(v, mode) for m, v in parts.items()}
        if any(w < 0 for w in weights.values()):
            raise CostError(_("A part can't be less than zero."))
        weights = {m: w for m, w in weights.items() if w > 0}
        if not weights:
            raise CostError(_("Give at least one person a part."))
    total = sum(weights.values())
    if mode == Split.AMOUNT:
        if total != amount:
            gap = amount - total
            text = (
                _("The amounts add up to %(total)s, which is %(gap)s short of %(amount)s.")
                if gap > 0
                else _("The amounts add up to %(total)s, which is %(gap)s over %(amount)s.")
            )
            raise CostError(
                text % {"total": show(total), "gap": show(abs(gap)), "amount": show(amount)}
            )
        return {m: w.quantize(CENT) for m, w in weights.items()}
    if mode == Split.PERCENT and abs(total - 100) > CENT:
        raise CostError(
            _("The percentages add up to %(total)s, not 100.") % {"total": f"{total.normalize():f}"}
        )
    exact = {m: amount * w / total for m, w in weights.items()}
    out = {m: v.quantize(CENT, rounding=ROUND_DOWN) for m, v in exact.items()}
    left = int((amount - sum(out.values())) / CENT)
    order = sorted(exact, key=lambda m: (out[m] - exact[m], list(exact).index(m)))
    for m in order[:left]:
        out[m] += CENT
    return out


# --- Writing ------------------------------------------------------------------


def _currency(value) -> str:
    code = str(value or "").strip().upper()
    if not (len(code) == 3 and code.isalpha() and code.isascii()):
        raise CostError(_("Use the three-letter currency code, e.g. EUR."))
    return code


def _amount(value) -> Decimal:
    if isinstance(value, str):
        # As people type it in any of the app's languages: "1.500" and
        # "1 500" are fifteen hundred, as on the expense and budget forms.
        read = read_amount(value)
        if read is None:
            raise CostError(_("%(what)s needs a number.") % {"what": _("The amount")})
        value = read
    amount = _decimal(value, _("The amount"))
    if amount <= 0:
        raise CostError(_("The amount must be more than zero."))
    if amount != amount.quantize(CENT):
        raise CostError(_("The amount can have two decimals at most."))
    if amount >= Decimal("10000000000"):
        raise CostError(_("That amount is too large."))
    return amount


def _day(value) -> Date:
    if isinstance(value, Date):
        return value
    if not value:
        return timezone.localdate()
    try:
        return Date.fromisoformat(str(value))
    except ValueError:
        raise CostError(_("Give the date as YYYY-MM-DD.")) from None


def _label(trip, value):
    """One of this pot's trip labels, by id; nothing for none."""
    if value in (None, "", 0, "0"):
        return None
    from .models_costs import PotLabel

    try:
        return PotLabel.objects.get(trip=trip, pk=int(getattr(value, "pk", value)))
    except (PotLabel.DoesNotExist, TypeError, ValueError):
        raise CostError(_("No such trip label in this pot.")) from None


def _member(trip, value, what: str, allowed: dict):
    try:
        return allowed[int(value)]
    except (KeyError, TypeError, ValueError):
        raise CostError(
            _("%(what)s must be someone travelling on this trip.") % {"what": what}
        ) from None


@transaction.atomic
def save_cost(user, trip, data: dict, cost: TripCost | None = None) -> TripCost:
    """Add a cost, or change `cost`. `data`: description, amount, currency,
    date, category, paid_by (member id), split (mode), parts ({member id:
    value}), notes. People who have left can stay on a cost they were on."""
    if cost is None:
        _need(can_add(user, trip), _why_not(user, trip))
    else:
        _need(
            can_change(user, cost),
            _("Only the person who added it, or an organiser, can change it."),
        )
        if cost.is_payment:
            raise CostError(_("A payment can't be changed; delete it and record it again."))
    allowed = {m.pk: m for m in people(trip)}
    if cost is not None:
        known = everyone(trip)
        for pk in [cost.paid_by_id, *(s.member_id for s in cost.shares.all())]:
            allowed.setdefault(pk, known[pk])
    description = str(data.get("description") or "").strip()[:200]
    if not description:
        raise CostError(_("Say what it was for."))
    amount = _amount(data.get("amount"))
    category = data.get("category") or TripCost._meta.get_field("category").default
    if category not in dict(TripCost._meta.get_field("category").choices):
        raise CostError(_("No such category."))
    from . import money

    own = data.get("own_category", cost.own_category if cost else "")
    if own and money.fixed_category(own):
        category = money.fixed_category(own)
    own = money.clean_own_category(user, own)
    payer = _member(trip, data.get("paid_by"), _("Whoever paid"), allowed)
    mode = data.get("split") or Split.EQUAL
    parts = {
        _member(trip, m, _("Everyone it's split with"), allowed).pk: v
        for m, v in (data.get("parts") or {}).items()
    }
    owed = split(amount, mode, parts)
    fields = {
        "description": description,
        "amount": amount,
        "currency": _currency(data.get("currency")),
        "date": _day(data.get("date")),
        "category": category,
        "own_category": own,
        "paid_by": payer,
        "split": mode,
        "notes": str(data.get("notes") or "").strip()[:2000],
    }
    if "label" in data:
        fields["label"] = _label(trip, data["label"])
    if data.get("external_ref"):
        fields["external_ref"] = str(data["external_ref"]).strip()[:200]
    if "booking" in data:
        fields["booking"] = data["booking"]
    if "charged" in data:
        fields["charged"], fields["charged_currency"] = data["charged"] or (None, "")
    new = cost is None
    was = None if new else f"{cost.amount:,.2f} {cost.currency}"
    if new:
        cost = TripCost.objects.create(trip=trip, created_by=user, **fields)
    else:
        for key, value in fields.items():
            setattr(cost, key, value)
        cost.save()
        cost.shares.all().delete()
    TripCostShare.objects.bulk_create(
        TripCostShare(
            cost=cost,
            member_id=m,
            amount=value,
            weight=None if mode == Split.EQUAL else _part(parts[m], mode),
        )
        for m, value in owed.items()
    )
    what = f"{cost.description}, {cost.amount:,.2f} {cost.currency}"
    if not new and was != f"{cost.amount:,.2f} {cost.currency}":
        what += f" (was {was})"
    group.note(trip, user, f"added a cost: {what}" if new else f"changed a cost: {what}")
    return cost


def _why_not(user, trip) -> str:
    if group.can_post(user, trip) and not enabled(trip):
        return _("Shared costs are part of Plus, and this trip's organiser isn't on it.")
    return _("You can't add costs to this trip.")


@transaction.atomic
def record_payment(user, trip, payer_id, receiver_id, amount, currency, day=None) -> TripCost:
    """One member paid another back. Either of the two, or an organiser, records it."""
    _need(can_add(user, trip), _why_not(user, trip))
    # Someone only invited has paid nothing and is owed nothing; someone who
    # left can still settle what the costs say.
    took_part = (
        {m.pk for m in people(trip)}
        | set(TripCost.objects.filter(trip=trip).values_list("paid_by_id", flat=True))
        | set(TripCostShare.objects.filter(cost__trip=trip).values_list("member_id", flat=True))
    )
    known = {pk: m for pk, m in everyone(trip).items() if pk in took_part}
    payer = _member(trip, payer_id, _("Whoever paid"), known)
    receiver = _member(trip, receiver_id, _("Whoever was paid"), known)
    if payer.pk == receiver.pk:
        raise CostError(_("A payment goes from one person to another."))
    if user.pk not in (payer.user_id, receiver.user_id) and not group.can_manage(user, trip):
        raise group.Denied(_("Record payments you made or received yourself."))
    amount = _amount(amount)
    cost = TripCost.objects.create(
        trip=trip,
        created_by=user,
        description=_("%(payer)s paid %(receiver)s")
        % {"payer": name(payer), "receiver": name(receiver)},
        amount=amount,
        currency=_currency(currency),
        date=_day(day),
        paid_by=payer,
        split=Split.AMOUNT,
        is_payment=True,
    )
    TripCostShare.objects.create(cost=cost, member=receiver, amount=amount, weight=amount)
    group.note(trip, user, f"recorded a payment: {cost.description}, {amount:,.2f} {cost.currency}")
    return cost


@transaction.atomic
def delete_cost(user, cost):
    _need(
        can_change(user, cost), _("Only the person who added it, or an organiser, can delete it.")
    )
    what = f"{cost.description}, {cost.amount:,.2f} {cost.currency}"
    kind = "payment" if cost.is_payment else "cost"
    if cost.trip.pot:
        # Kept, so it can be put back (`restore_cost`): out of every list and total.
        cost.deleted_at, cost.deleted_by = timezone.now(), user
        cost.save(update_fields=["deleted_at", "deleted_by", "updated"])
        group.note(cost.trip, user, f"removed a {kind}: {what}")
        return
    for receipt in cost.receipts.all():
        receipt.delete()  # one by one, so each file goes too (see signals)
    cost.delete()
    group.note(cost.trip, user, f"deleted a {kind}: {what}")


def removed(trip, limit: int = 10):
    """A pot's removed costs that can still be put back, the latest first."""
    return (
        TripCost.objects.filter(trip=trip, deleted_at__isnull=False)
        .select_related("label", "deleted_by__person")
        .prefetch_related("shares", "receipts")
        .order_by("-deleted_at")[:limit]
    )


@transaction.atomic
def restore_cost(user, trip, pk) -> TripCost:
    """Put a removed cost back as it was. Any member who can add costs can."""
    _need(can_add(user, trip), _why_not(user, trip))
    try:
        cost = TripCost.objects.get(trip=trip, pk=int(pk), deleted_at__isnull=False)
    except (TripCost.DoesNotExist, TypeError, ValueError):
        raise CostError(_("No removed cost like that to put back.")) from None
    if cost.booking_id:
        # Its booking may have gone into a pot again meanwhile: one cost per booking.
        again = TripCost.objects.filter(
            booking_id=cost.booking_id, trip__pot=True, deleted_at__isnull=True
        )
        _need(not again.exists(), _("Its booking is in a pot again. Remove that cost first."))
    cost.deleted_at = cost.deleted_by = None
    cost.save(update_fields=["deleted_at", "deleted_by", "updated"])
    kind = "payment" if cost.is_payment else "cost"
    what = f"{cost.description}, {cost.amount:,.2f} {cost.currency}"
    group.note(trip, user, f"put back a {kind}: {what}")
    return cost


def changes(trip, limit: int = 20) -> list:
    """Who changed what, the latest first: the change notes of the feed."""
    from .models_group import TripMessage

    notes = (
        TripMessage.objects.filter(trip=trip, kind=TripMessage.Kind.CHANGE)
        .select_related("author__person")
        .order_by("-created", "-pk")[:limit]
    )
    return [
        {
            "who": notify.display_name(n.author) if n.author_id else _("Someone who left"),
            "what": n.body,
            "when": n.created,
        }
        for n in notes
    ]


def duplicates(trip, amount: Decimal, currency: str, day: Date, exclude=None) -> list:
    """Costs that look like the same one: the same amount and currency within
    a day of `day`, whoever added them."""
    from datetime import timedelta

    found = costs(trip).filter(
        is_payment=False,
        amount=amount,
        currency=currency,
        date__gte=day - timedelta(days=1),
        date__lte=day + timedelta(days=1),
    )
    if exclude is not None:
        found = found.exclude(pk=exclude.pk)
    return list(found)


def own_booking(user, trip, pk, cost=None):
    """The user's own saved booking with a price, to put in a pot: its price
    is then shared there, and counts in their budget as their share."""
    from .models import Booking

    _need(trip.pot, _("Only a shared pot takes a booking."))
    try:
        booking = Booking.objects.get(owner=user, pk=int(pk))
    except (Booking.DoesNotExist, TypeError, ValueError):
        raise CostError(_("No booking of yours like that.")) from None
    _need(
        booking.cost is not None and bool(booking.currency),
        _("That booking has no price yet. Add its cost and currency first."),
    )
    already = TripCost.objects.filter(
        booking=booking, trip__pot=True, deleted_at__isnull=True
    ).exclude(pk=cost.pk if cost else None)
    there = already.select_related("trip").first()
    if there is not None:
        raise CostError(
            _("That booking is already in “%(pot)s”. Change that cost, or remove it first.")
            % {"pot": there.trip.title}
        )
    return booking


def booking_fields(booking) -> dict:
    """What a pot cost takes from a booking when nothing else is said."""
    from . import money

    return {
        "description": booking.label,
        "amount": booking.cost,
        "currency": booking.currency,
        "date": booking.local_start.date(),
        "category": money.BOOKING_CATEGORY.get(booking.kind, "transport"),
    }


def bookings_to_add(user, limit: int = 12) -> list:
    """The user's bookings with a price that are in no pot and have no
    expense of their own, the latest first."""
    from .models import Booking

    return list(
        Booking.objects.filter(owner=user, cost__isnull=False)
        .exclude(currency="")
        .exclude(expenses__isnull=False)
        .exclude(pot_costs__in=TripCost.objects.filter(trip__pot=True, deleted_at__isnull=True))
        .order_by("-starts_at")[:limit]
    )


def by_ref(trip, ref: str) -> TripCost | None:
    ref = str(ref or "").strip()[:200]
    return costs(trip).filter(external_ref=ref).first() if ref else None


# --- Receipts -----------------------------------------------------------------


def receipt_shown(receipt, address: str) -> dict:
    """A receipt's picture as a page shows it, with its size to keep its room."""
    name = f"receipt-{receipt.pk}.jpg"
    row = {"url": address, "name": name, "pdf": False}
    if receipt.width and receipt.height:
        row |= {"width": receipt.width, "height": receipt.height}
    return row


def add_receipt(user, cost, upload) -> TripReceipt:
    """Keep a photo of a receipt. Whatever is uploaded is decoded and saved
    again as a JPEG of at most 2000 pixels a side, which drops anything that
    isn't the picture: location and camera details, or a file posing as one."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    _need(
        can_change(user, cost),
        _("Only the person who added it, or an organiser, can add receipts."),
    )
    if cost.receipts.count() >= MAX_RECEIPTS:
        raise CostError(_("A cost can have %(max)s receipts at most.") % {"max": MAX_RECEIPTS})
    if upload.size > MAX_UPLOAD:
        raise CostError(_("That picture is over 10 MB. Try a smaller one."))
    try:
        with Image.open(upload) as opened:
            if opened.format not in ("JPEG", "PNG", "WEBP", "MPO"):
                raise CostError(_("Receipts can be JPEG, PNG or WebP pictures."))
            if opened.width * opened.height > receipts.MAX_PIXELS:
                # A small file can unpack to gigabytes: refused before it is decoded.
                raise CostError(_("That picture is too large. Try a smaller one."))
            picture = ImageOps.exif_transpose(opened).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise CostError(
            _("That file isn't a picture we can read. Use a JPEG, PNG or WebP.")
        ) from None
    picture.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=82, optimize=True)
    receipt = TripReceipt(cost=cost, added_by=user, width=picture.width, height=picture.height)
    receipt.image.save("receipt.jpg", ContentFile(out.getvalue()), save=True)
    return receipt


def delete_receipt(user, receipt):
    _need(
        can_change(user, receipt.cost),
        _("Only the person who added it, or an organiser, can do that."),
    )
    receipt.delete()


# --- Export -------------------------------------------------------------------


def _safe(text: str) -> str:
    """Text for a spreadsheet cell: never read as a formula."""
    text = str(text)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def table(user, trip) -> tuple[list, list]:
    """The trip's costs as (headings, rows), oldest first, with one column
    per person for their part. Amounts are numbers."""
    _need(group.can_view(user, trip))
    rows = sorted(costs(trip), key=lambda c: (c.date, c.pk))
    known = everyone(trip)
    involved = {c.paid_by_id for c in rows} | {s.member_id for c in rows for s in c.shares.all()}
    columns = [m for pk, m in known.items() if pk in involved]
    head = [
        _("Date"),
        _("Description"),
        _("Type"),
        _("Category"),
        _("Amount"),
        _("Currency"),
        _("Paid by"),
        _("Split"),
    ]
    head += [(_("%(name)s's part") % {"name": name(m)}) for m in columns] + [
        _("Receipts"),
        _("Notes"),
    ]
    body = []
    for cost in rows:
        parts = {s.member_id: s.amount for s in cost.shares.all()}
        body.append(
            [
                cost.date,
                _safe(cost.description),
                _("Payment") if cost.is_payment else _("Cost"),
                "" if cost.is_payment else cost.own_category or cost.get_category_display(),
                cost.amount,
                cost.currency,
                _safe(name(known[cost.paid_by_id])),
                "" if cost.is_payment else cost.get_split_display(),
                *[parts.get(m.pk, "") for m in columns],
                len(cost.receipts.all()),
                _safe(cost.notes),
            ]
        )
    return head, body


def balance_table(trip) -> tuple[list, list]:
    known = everyone(trip)
    body = []
    for currency, net in balances(trip).items():
        for member, value in sorted(net.items(), key=lambda x: -x[1]):
            body.append(
                [
                    _safe(name(known[member])),
                    value,
                    currency,
                    _("is owed") if value > 0 else _("owes"),
                ]
            )
    return [_("Person"), _("Balance"), _("Currency"), ""], body


def as_csv(user, trip) -> str:
    head, body = table(user, trip)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(head)
    for row in body:
        writer.writerow([c.isoformat() if isinstance(c, Date) else c for c in row])
    return "\ufeff" + out.getvalue()  # the mark makes Excel read it as UTF-8


def as_xlsx(user, trip) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    head, body = table(user, trip)
    book = Workbook()
    sheet = book.active
    sheet.title = _("Costs")
    for title, (h, rows) in ((_("Costs"), (head, body)), (_("Balances"), balance_table(trip))):
        if title != _("Costs"):
            sheet = book.create_sheet(title)
        sheet.append(h)
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for row in rows:
            sheet.append(row)
        sheet.freeze_panes = "A2"
        for i, heading in enumerate(h, start=1):
            longest = max([len(str(heading)), *(len(str(r[i - 1])) for r in rows)], default=8)
            sheet.column_dimensions[sheet.cell(row=1, column=i).column_letter].width = min(
                longest + 2, 48
            )
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


# --- For the connector, the export and the demo --------------------------------


def cost_dict(cost, known: dict) -> dict:
    return {
        "id": cost.pk,
        "type": "payment" if cost.is_payment else "cost",
        "description": cost.description,
        "amount": str(cost.amount),
        "currency": cost.currency,
        "date": cost.date.isoformat(),
        "category": "" if cost.is_payment else cost.category,
        "own_category": cost.own_category,
        **(
            {"charged": f"{cost.charged} {cost.charged_currency}"}
            if cost.charged and cost.charged_currency
            else {}
        ),
        "paid_by": name(known[cost.paid_by_id]),
        "split": "" if cost.is_payment else cost.split,
        "parts": [
            {"who": name(known[s.member_id]), "member_id": s.member_id, "amount": str(s.amount)}
            for s in cost.shares.all()
        ],
        "receipts": len(cost.receipts.all()),
        "notes": cost.notes,
        **({"label": cost.label.name} if cost.label_id else {}),
        **(
            {}
            if cost.deleted_at
            else {"url": reverse("travel:group_cost", args=[cost.trip.code, cost.pk])}
        ),
    }


def summary(user, trip) -> dict:
    """Everything the connector shows: people, costs, balances, how to settle."""
    _need(group.can_view(user, trip))
    rows = list(costs(trip))
    known = everyone(trip)
    net = balances(trip, rows)
    if trip.pot:
        from . import pots  # a pot has one balance, in its own currency

        net = pots.balances(trip, rows)
    return {
        "enabled": enabled(trip),
        "can_add": can_add(user, trip),
        "people": [
            {
                "member_id": m.pk,
                "name": name(m),
                "username": m.user.username,
                "you": m.user_id == user.pk,
            }
            for m in people(trip)
        ],
        "spent": {c: str(v) for c, v in totals(trip, rows).items()},
        "balances": [
            {"who": name(known[m]), "member_id": m, "balance": str(v), "currency": c}
            for c, by in net.items()
            for m, v in sorted(by.items(), key=lambda x: -x[1])
        ],
        "to_settle": [
            {
                "from": name(known[a]),
                "from_member_id": a,
                "to": name(known[b]),
                "to_member_id": b,
                "amount": str(v),
                "currency": c,
            }
            for c, by in net.items()
            for a, b, v in settle(by)
        ],
        "costs": [cost_dict(c, known) for c in rows],
    }


def export_for(user) -> list:
    """For the account export: the costs of the user's group trips that they
    paid, added or have a part in."""
    mine = TripMember.objects.filter(user=user).values_list("pk", flat=True)
    rows = (
        TripCost.objects.filter(trip__members__in=mine)
        .filter(_mine(user, mine))
        .distinct()
        .select_related("trip")
        .prefetch_related("shares", "receipts")
    )
    out = []
    for cost in rows:
        known = everyone(cost.trip)
        out.append(
            {
                "trip": cost.trip.title,
                **cost_dict(cost, known),
                **({"removed": True} if cost.deleted_at else {}),
            }
        )
    return out


def _mine(user, mine):
    from django.db.models import Q

    return Q(created_by=user) | Q(paid_by__in=mine) | Q(shares__member__in=mine)


def seed_demo(trip):
    """A few made-up costs for the demo's group trip."""
    if trip is None or TripCost.objects.filter(trip=trip).exists():
        return
    members = people(trip)
    if len(members) < 3:
        return
    a, b, c = members[:3]
    start = group.span(trip)[0] or Date.today()
    everyone_in = {m.pk: None for m in (a, b, c)}
    rows = [
        (a, "Riad in Marrakesh, 4 nights", "540.00", "EUR", 0, "lodging", Split.EQUAL, everyone_in),
        (b, "Dinner at the night market", "620.00", "MAD", 1, "food", Split.EQUAL, everyone_in),
        (c, "Bus to Essaouira", "360.00", "MAD", 4, "transport", Split.EQUAL, everyone_in),
        (
            a,
            "Surf lessons",
            "150.00",
            "EUR",
            5,
            "activities",
            Split.AMOUNT,
            {a.pk: "50", b.pk: "100"},
        ),
        (
            b,
            "Car hire and fuel",
            "210.00",
            "EUR",
            7,
            "transport",
            Split.PERCENT,
            {a.pk: "40", b.pk: "40", c.pk: "20"},
        ),
    ]
    from datetime import timedelta

    for payer, what, amount, currency, day, category, mode, parts in rows:
        save_cost(
            payer.user,
            trip,
            {
                "description": what,
                "amount": amount,
                "currency": currency,
                "date": start + timedelta(days=day),
                "category": category,
                "paid_by": payer.pk,
                "split": mode,
                "parts": parts,
            },
        )
