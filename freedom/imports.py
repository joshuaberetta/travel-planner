"""Earlier months in one go, from the user's own list or spreadsheet.

Two steps. `look` works everything out and saves nothing: each day's own total
stands next to the sum made here. `save` writes exactly what was looked at (the
token says so), or nothing at all. `undo` takes it all out again."""

import csv
import io
import json
import re
import time
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.translation import gettext as _

from travel import money
from travel.amounts import ARABIC_DIGITS, GROUPING, read_amount
from travel.currencies import CURRENCIES

from . import checks, seal, worth
from .checks import CENT, text
from .models import Check, CheckValue, Holding, Import
from .worth import WorthError

CLOSE = Decimal(1)  # a difference up to this is rounding
LONGEST = 500_000  # characters in one paste
MOST_ROWS = 20_000
PATIENCE = 15  # seconds spent on fetching old exchange rates in one go
Kind, Source = Holding.Kind, CheckValue.Source

# Headings, in the languages of the app.
HEADINGS = {
    "date": "date day jour fecha día dia التاريخ اليوم",
    "account": "account holding name compte nom cuenta nombre الحساب الاسم",
    "value": "value worth valeur valor القيمة",
    "amount": "amount montant importe المبلغ",
    "total": "total net_worth sum patrimoine_net patrimonio_neto المجموع الإجمالي",
    "new_money": "put_in new_money versé aportado المُضاف",
    "note": "note notes nota ملاحظة",
}
MEANS = {w.replace("_", " "): key for key, words in HEADINGS.items() for w in words.split()}


@dataclass
class Row:
    """What one account was worth on one day, as written. `value` is in the
    main currency and `amount` in the account's own: one of them is enough."""

    day: object
    account: str
    value: object = None
    amount: object = None


@dataclass
class Sheet:
    rows: list[Row] = field(default_factory=list)
    # By day, as written: its own total, what was put in, a note.
    days: dict = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)


@dataclass
class Line:
    holding: Holding
    amount: Decimal
    value: Decimal
    source: str
    rate: Decimal | None = None

    @property
    def worth(self) -> Decimal:
        return -self.value if self.holding.kind == Kind.DEBT else self.value


@dataclass
class Day:
    date: date
    lines: list[Line] = field(default_factory=list)
    given: Decimal | None = None
    new_money: Decimal | None = None
    note: str = ""

    @property
    def sum(self) -> Decimal:
        return sum((x.worth for x in self.lines), Decimal(0))

    @property
    def difference(self) -> Decimal | None:
        return None if self.given is None else self.sum - self.given

    @property
    def off(self) -> bool:
        return self.difference is not None and abs(self.difference) > CLOSE


@dataclass
class Preview:
    currency: str
    days: list[Day]
    new: list[Holding]  # accounts that would be added
    unknown: list[str]  # names nobody said anything about yet
    problems: list[str]
    token: str = ""

    @property
    def off(self) -> list[Day]:
        return [d for d in self.days if d.off]


# --- Reading a paste ------------------------------------------------------------


def _cells(pasted: str) -> list[list[str]]:
    first = pasted.lstrip("\ufeff\r\n").split("\n", 1)[0]
    mark = next((m for m in ("\t", ";") if m in first), ",")
    rows = csv.reader(io.StringIO(pasted.lstrip("\ufeff\r\n")), delimiter=mark)
    try:
        found = [[" ".join(c.split()) for c in row] for row in rows]
    except csv.Error:
        raise WorthError(_("This couldn't be read as rows and columns.")) from None
    return [row for row in found if any(row)]


def _parts(value: str) -> tuple | None:
    """Three numbers of a day written with dots, dashes or strokes."""
    found = re.fullmatch(r"(\d{1,4})([./-])(\d{1,2})\2(\d{2,4})", value.translate(ARABIC_DIGITS))
    return (int(found[1]), int(found[3]), int(found[4]), found[2]) if found else None


def _days(written: list[str]) -> dict[str, date | None]:
    """Each day as a date. 03/04/2025 is only read when another day in the same
    list shows whether the month comes first; otherwise it stays unread."""
    parts = {w: _parts(w) for w in written}
    slashed = [p for p in parts.values() if p and p[0] < 1000 and p[3] != "."]
    day_first = any(p[0] > 12 for p in slashed)
    month_first = any(p[1] > 12 for p in slashed)
    out = {}
    for w, p in parts.items():
        out[w] = None
        if not p:
            continue
        a, b, c, mark = p
        if a >= 1000:
            order = (a, b, c)
        elif c < 1000:
            continue
        elif mark == "." or (day_first and not month_first):
            order = (c, b, a)
        elif month_first and not day_first:
            order = (c, a, b)
        else:
            continue
        try:
            out[w] = date(*order)
        except ValueError:
            pass
    return out


def parse(pasted: str, own: bool = False) -> Sheet:
    """A paste from a spreadsheet: a row for each day with a column for each
    account, or a row for each account and day (date, account, value). `own`:
    figures without a heading of their own are in each account's currency."""
    if len(pasted) > LONGEST:
        raise WorthError(_("That is too much for one go. Do it in parts."))
    table = _cells(pasted)
    if len(table) < 2:
        raise WorthError(_("Paste the headings and at least one row."))
    head = [MEANS.get(c.casefold(), "") for c in table[0]]
    if "date" not in head:
        if head[0] or table[0][0]:
            raise WorthError(_("The first line needs the headings, with one called Date."))
        head[0] = "date"
    seen = [h for h in head if h]
    if len(seen) != len(set(seen)):
        raise WorthError(_("Two columns have the same heading."))
    at = {h: n for n, h in enumerate(head) if h}
    long = "account" in at and ("value" in at or "amount" in at)
    sheet = Sheet()
    if long:
        if spare := [c for c, h in zip(table[0], head, strict=True) if c and not h]:
            sheet.problems.append(
                _("These columns aren't known: %(names)s. Take them out.")
                % {"names": ", ".join(spare)}
            )
        accounts = {}
    else:
        accounts = {n: c for n, c in enumerate(table[0]) if c and n not in at.values()}
        # "Value" or "Note" can be an account's column only under another name.
        for word in ("account", "value", "amount"):
            if word in at:
                accounts[at[word]] = table[0][at[word]]
    get = lambda row, key: row[at[key]] if key in at and at[key] < len(row) else ""  # noqa: E731
    dates = _days([get(row, "date") for row in table[1:]])
    for n, row in enumerate(table[1:], 2):
        written = get(row, "date")
        if not (day := dates.get(written)):
            sheet.problems.append(
                _("Line %(n)s: write the day as year-month-day, such as 2026-03-14.") % {"n": n}
            )
            continue
        name = get(row, "account") if long else ""
        if long and MEANS.get(name.casefold()) == "total":
            _about(sheet, day, "total", get(row, "value") or get(row, "amount"))
            continue
        for key in ("total", "new_money", "note"):
            _about(sheet, day, key, get(row, key))
        if long:
            sheet.rows.append(Row(day, name, get(row, "value"), get(row, "amount")))
        for column, name in accounts.items():
            if column < len(row) and row[column]:
                cell = {"amount" if own else "value": row[column]}
                sheet.rows.append(Row(day, name, **cell))
    return sheet


def _about(sheet: Sheet, day: date, key: str, written) -> None:
    if str(written or "").strip() in ("", "-", "–", "—"):
        return
    known = sheet.days.setdefault(day, {})
    if key in known and str(known[key]) != str(written):
        sheet.problems.append(
            _("%(day)s has two different totals, notes or amounts put in.") % {"day": day}
        )
    known.setdefault(key, written)


def number(written) -> Decimal | None:
    """A figure as spreadsheets write it: "€ 1,234.50", "CHF 1'234.50",
    "(1,500)", "-1500", "10234.56789"."""
    if isinstance(written, (int, float, Decimal)) and not isinstance(written, bool):
        written = f"{Decimal(str(written)):.2f}"
    t = str(written).translate(ARABIC_DIGITS).strip()
    t = re.sub(r"^([-\u2212(]?)\s*(?:[A-Za-z]{1,3}\s?[$€£¥]?|[^\w\s.,()\u2212-]{1,2})\s*", r"\1", t)
    t = re.sub(r"\s*(?:[A-Za-z]{3}|[$€£¥₣₹])(\)?)$", r"\1", t).strip()
    minus = t[:1] in ("-", "\u2212") or (t[:1] == "(" and t[-1:] == ")")
    t = t.strip("-\u2212() ")
    found = read_amount(t)
    if found is None:
        # More decimals than money has: the sheet's own sums.
        for sign in GROUPING:
            t = t.replace(sign, "")
        for thousands, point in ((",", "."), (".", ",")):
            shape = rf"(?:\d+|\d{{1,3}}(?:\{thousands}\d{{3}})+)\{point}\d{{3,}}"
            if re.fullmatch(shape, t):
                found = Decimal(t.replace(thousands, "").replace(point, "."))
    if found is None or found >= checks.LARGEST:
        return None
    return (-found if minus else found).quantize(CENT)


# --- Working it out --------------------------------------------------------------


def _new(user, name: str, said: dict, main: str) -> Holding:
    kind = said.get("kind") or Kind.INVESTED
    currency = str(said.get("currency") or main).strip().upper()
    if kind not in Kind.values:
        raise WorthError(_("Choose a kind from the list."))
    if currency not in CURRENCIES:
        raise WorthError(_("Choose a currency from the list."))
    counts = said.get("counts")
    return Holding(
        owner=user,
        name=" ".join(name.split())[:80],
        currency=currency,
        kind=kind,
        counts=kind == Kind.INVESTED if counts is None else bool(counts),
        locked_until=worth._day(said.get("locked_until")),
        closed=bool(said.get("closed")),
    )


def look(user, sheet: Sheet, accounts: dict[str, dict]) -> Preview:
    """What saving would do. `accounts` says, by name, what a new account is:
    kind, currency, counts, locked_until, closed; or `skip` for a column that
    is no account. An account that exists goes by its name or its code."""
    main = user.profile.home_currency
    problems = list(sheet.problems)
    if len(sheet.rows) > MOST_ROWS:
        raise WorthError(_("That is too much for one go. Do it in parts."))
    said = {" ".join(k.split()).casefold(): v for k, v in accounts.items()}
    held = worth.holdings(user)
    known = {h.code: h for h in held} | {h.name.casefold(): h for h in held}
    new, unknown, days, memo = {}, {}, {}, {}
    started, today = time.monotonic(), timezone.localdate()

    def wrong(row, what):
        problems.append(f"{row.day}, {row.account}: {what}")

    for row in sheet.rows:
        name = " ".join(str(row.account or "").split())
        key = name.casefold()
        if not key:
            problems.append(_("%(day)s: a figure has no account.") % {"day": row.day})
            continue
        if said.get(key, {}).get("skip"):
            continue
        holding = known.get(name) or known.get(key) or new.get(key)
        if holding is None:
            if key not in said:
                unknown.setdefault(key, name)
                continue
            holding = new[key] = _new(user, name, said[key], main)
        figures = {}
        for part in ("value", "amount"):
            written = getattr(row, part)
            if written is None or str(written).strip() in ("", "-", "–", "—"):
                continue
            figures[part] = number(written)
        if not figures:
            continue
        if None in figures.values():
            wrong(row, _("Write an amount, such as 250."))
            continue
        if holding.kind == Kind.DEBT:  # lists have debts with a minus and without
            figures = {k: abs(v) for k, v in figures.items()}
        day = days.setdefault(row.day, Day(row.day))
        if any(x.holding is holding for x in day.lines):
            wrong(row, _("It is there twice for that day."))
            continue
        value, amount = figures.get("value"), figures.get("amount")
        line = Line(holding, amount, value, Source.IMPORTED)
        if holding.currency == main:
            if None not in (value, amount) and value != amount:
                wrong(row, _("It has two figures in the same currency."))
                continue
            line.amount = line.value = amount if value is None else value
            line.source = Source.SAME
        elif value is None or amount is None:
            if (holding.currency, row.day) not in memo and time.monotonic() - started > PATIENCE:
                raise WorthError(
                    _("Exchange rates for these days are still being fetched. Look again.")
                )
            rate, near = money.convert_marked(Decimal(1), holding.currency, main, row.day, memo)
            if not rate:
                wrong(
                    row,
                    _("There is no rate for that day. Give both %(own)s and %(main)s.")
                    % {"own": holding.currency, "main": main},
                )
                continue
            if value is None:
                line.value = (amount * rate).quantize(CENT)
                line.source = Source.NEAR if near else Source.DAY
            else:
                line.amount = (value / rate).quantize(CENT)
            line.rate = rate.quantize(Decimal("1e-10"))
        day.lines.append(line)

    for at, about in sheet.days.items():
        if at not in days:
            if "total" in about or "new_money" in about:
                problems.append(_("%(day)s has no figures of accounts.") % {"day": at})
            continue
        for key, name in (("total", "given"), ("new_money", "new_money")):
            if about.get(key) is not None:
                setattr(days[at], name, found := number(about[key]))
                if found is None:
                    problems.append(f"{at}: " + _("Write an amount, such as 250."))
        days[at].note = " ".join(str(about.get("note") or "").split())[:300]
    taken = set(Check.objects.filter(owner=user).values_list("date", flat=True))
    for at in sorted(days):
        if at > today:
            problems.append(f"{at}: " + _("That day hasn't come yet."))
        elif at in taken:
            problems.append(f"{at}: " + _("There is a check for that day already."))
    if len(taken) + len(days) > checks.MOST:
        problems.append(_("That is as many checks as fit."))
    if len(held) + len(new) > worth.MOST:
        problems.append(_("That is as many accounts as fit."))
    if not days and not unknown and not problems:
        problems.append(_("There are no figures in this."))
    out = Preview(
        currency=main,
        days=[days[at] for at in sorted(days) if days[at].lines],
        new=list(new.values()),
        unknown=list(unknown.values()),
        problems=problems,
    )
    if not problems and not unknown:
        out.token = _token(user, out)
    return out


def _token(user, preview: Preview) -> str:
    """Stands for all of it: with one figure changed it is another one."""
    said = [
        preview.currency,
        [
            [h.name, h.currency, h.kind, h.counts, str(h.locked_until), h.closed]
            for h in preview.new
        ],
        [
            [
                str(d.date),
                text(d.given),
                text(d.new_money),
                d.note,
                [
                    [x.holding.code or x.holding.name, text(x.amount), text(x.value), x.source]
                    for x in d.lines
                ],
            ]
            for d in preview.days
        ],
    ]
    return salted_hmac("freedom.import", f"{user.pk}:{json.dumps(said)}").hexdigest()[:32]


class NotAsSeen(WorthError):
    pass


@transaction.atomic
def save(user, sheet: Sheet, accounts: dict, token: str, accept: bool = False) -> Import:
    """All of it, or nothing. Only what a preview showed is saved."""
    seal.before_saving()
    get_user_model().objects.select_for_update().get(pk=user.pk)
    found = look(user, sheet, accounts)
    if found.problems or found.unknown:
        raise WorthError(_("Something needs a look first. Nothing was saved."))
    if not token or not constant_time_compare(token, found.token):
        raise NotAsSeen(_("This isn't what the preview showed. Look at it again."))
    if found.off and not accept:
        raise NotAsSeen(_("Some totals differ. Say that this is all right, or change the figures."))
    batch = Import.objects.create(owner=user)
    after = max((h.position for h in worth.holdings(user)), default=0)
    for n, holding in enumerate(found.new, 1):
        holding.position, holding.import_of = after + n, batch
        holding.save()
    rows = []
    for day in found.days:
        check = Check.objects.create(
            owner=user,
            date=day.date,
            currency=found.currency,
            new_money=day.new_money,
            note=day.note,
            given_total=day.given,
            import_of=batch,
        )
        rows += [
            CheckValue(
                check_of=check,
                holding=x.holding,
                amount=x.amount,
                value=x.value,
                rate=x.rate,
                rate_source=x.source,
            )
            for x in day.lines
        ]
    CheckValue.objects.bulk_create(rows, batch_size=500)
    return batch


# --- Taking it back --------------------------------------------------------------


def held(user) -> list[dict]:
    """The imports that still have checks, newest first."""
    out = {}
    rows = Check.objects.filter(owner=user, import_of__isnull=False).order_by("date")
    for code, made, day in rows.values_list("import_of__code", "import_of__created", "date"):
        one = out.setdefault(code, {"code": code, "made": made, "first": day, "checks": 0})
        one["last"], one["checks"] = day, one["checks"] + 1
    return sorted(out.values(), key=lambda x: x["made"], reverse=True)


@transaction.atomic
def undo(user, code) -> dict:
    """Take out all checks of one import, and the accounts that came with it
    unless another check has them."""
    batch = Import.objects.filter(owner=user, code=str(code or "")).first()
    if batch is None:
        raise WorthError(_("No import of yours with that code."))
    mine = Check.objects.filter(owner=user, import_of=batch)
    out = {"checks": mine.count(), "accounts": 0}
    mine.delete()
    for holding in Holding.objects.filter(owner=user, import_of=batch):
        if not worth.used(holding):
            holding.delete()
            out["accounts"] += 1
    batch.delete()
    return out
