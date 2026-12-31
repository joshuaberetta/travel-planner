"""The connector tools. They exist only for people who are invited and gave the
app the "private_money" permission (travel/plug.py)."""

from django.db import transaction
from django.utils import timezone

from travel.mcp import DATE, DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _schema, _text

from . import checks, goal, imports, seal, worth
from .models import Check, Holding

SCOPE = "private_money"
PRIVATE = (
    "The figures are private to the user: never put them in notes, trips, messages, boards or "
    "anything others can see."
)


def _open() -> None:
    if not seal.key_fits():
        raise seal.CannotOpen(
            "What is stored can't be read with the server's present key, so nothing is shown and "
            "nothing can be saved. The person who runs the site has to put the right key back."
        )


def _get(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    history = checks.history(user)
    if code := _text(arguments, "check"):
        one = next((s for s in history if s.check.code == code), None)
        if one is None:
            raise worth.WorthError("No check of theirs with that code.")
        return {"check": checks.as_data(one), "url": f"/worth/check/{code}/"}
    most = min(max(_int(arguments, "limit") or 24, 1), checks.MOST)
    newest = history[-1] if history else None
    return {
        "accounts": [worth.as_data(h) for h in worth.holdings(user)],
        "home_currency": user.profile.home_currency,
        "newest_check": checks.as_data(newest) if newest else None,
        "days_since_newest": (timezone.localdate() - newest.check.date).days if newest else None,
        "earlier_checks": [checks.as_data(s, values=False) for s in history[-2 : -2 - most : -1]],
        "checks": len(history),
        "this_months_check_is_due": goal.check_is_due(user),
        "imports": [
            {
                "code": x["code"],
                "made": timezone.localdate(x["made"]).isoformat(),
                "first": x["first"].isoformat(),
                "last": x["last"].isoformat(),
                "checks": x["checks"],
            }
            for x in imports.held(user)
        ],
        "url": "/worth/",
    }


def _flag(arguments: dict, key: str) -> bool | None:
    value = arguments.get(key)
    if value is not None and not isinstance(value, bool):
        raise RpcError(INVALID_PARAMS, f"{key} is true or false")
    return value


def _save_account(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    given = {
        key: _text(arguments, key)
        for key in ("name", "currency", "kind", "locked_until")
        if arguments.get(key) is not None
    }
    with transaction.atomic():
        saved = worth.save(
            user,
            **given,
            counts=_flag(arguments, "counts_towards_goal"),
            closed=_flag(arguments, "closed"),
            code=_text(arguments, "code"),
        )
        data = worth.as_data(saved)
        if arguments.get("dry_run"):
            transaction.set_rollback(True)
            if not arguments.get("code"):
                data.pop("code")
            return {"dry_run": True, "account": data}
    return {"account": data, "url": "/worth/"}


def _given(arguments: dict) -> dict:
    """The lines of a check by account code, from `values` and `leave_out`."""
    out, rows = {}, arguments.get("values") or []
    if not isinstance(rows, list):
        raise RpcError(INVALID_PARAMS, "values is a list")
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("account"), str):
            raise RpcError(INVALID_PARAMS, "Each of values has an account (its code) and an amount")
        if row["account"] in out:
            raise RpcError(INVALID_PARAMS, f"Account {row['account']} is in values twice")
        out[row["account"]] = checks.Given(row.get("amount"), row.get("value"))
    for code in arguments.get("leave_out") or []:
        if code in out:
            raise RpcError(INVALID_PARAMS, f"Account {code} is in values and in leave_out")
        out[str(code)] = checks.Given(left_out=True)
    return out


def _save_check(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    day = _text(arguments, "date")
    dry = bool(arguments.get("dry_run"))
    names = {h.code: h.name for h in worth.holdings(user)}
    with transaction.atomic():
        there = Check.objects.filter(owner=user, date=day).first() if checks.is_day(day) else None
        try:
            saved = checks.save(
                user,
                day,
                _given(arguments),
                new_money=arguments.get("new_money"),
                note=_text(arguments, "note") if arguments.get("note") is not None else None,
                code=there.code if there else "",
            )
        except checks.Problems as exc:
            lines = [
                f"{names.get(line, line)} ({line}): {what}" if line in names else what
                for line, what in exc.by_line.items()
            ]
            raise worth.WorthError(" ".join(lines)) from None
        data = checks.as_data(next(s for s in checks.history(user) if s.check == saved))
        if dry:
            transaction.set_rollback(True)
            if there is None:
                data.pop("code")
    return {
        **({"dry_run": True} if dry else {}),
        "changes_a_check_that_exists": there is not None,
        "check": data,
        "url": "/worth/" if dry else f"/worth/check/{saved.code}/",
    }


def _delete_check(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    code = _text(arguments, "check")
    found = checks.get(user, code)
    out = {"date": found.date.isoformat(), "check": code}
    if arguments.get("dry_run"):
        return {"dry_run": True, "would_delete": out}
    checks.remove(user, code)
    return {"deleted": out}


def _sheet(arguments: dict) -> tuple[imports.Sheet, dict]:
    """`rows`, `days` and `accounts`, as the importer takes them."""
    sheet, accounts = imports.Sheet(), {}
    lists = {k: arguments.get(k) or [] for k in ("rows", "days", "accounts")}
    for key, rows in lists.items():
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise RpcError(INVALID_PARAMS, f"{key} is a list of objects")
    for r in lists["rows"]:
        sheet.rows.append(
            imports.Row(_date(r), str(r.get("account") or ""), r.get("value"), r.get("amount"))
        )
    for r in lists["days"]:
        for key in ("total", "new_money", "note"):
            if r.get(key) is not None:
                imports._about(sheet, _date(r), key, r[key])
    for r in lists["accounts"]:
        if not str(r.get("name") or "").strip():
            raise RpcError(INVALID_PARAMS, "Each of accounts has a name")
        accounts[str(r["name"])] = {
            "kind": r.get("kind"),
            "currency": r.get("currency"),
            "counts": _flag(r, "counts_towards_goal"),
            "locked_until": r.get("locked_until"),
            "closed": _flag(r, "closed"),
        }
    return sheet, accounts


def _date(row: dict):
    if not (day := worth._day(row.get("date"))):
        raise worth.WorthError("Every row needs a date, such as 2026-03-14.")
    return day


def _import(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    sheet, accounts = _sheet(arguments)
    if not arguments.get("dry_run"):
        if not _text(arguments, "preview"):
            raise worth.WorthError(
                "Call this with dry_run first, show the user what it says, and send the preview "
                "it gives once they say yes. Nothing was saved."
            )
        made = imports.save(
            user,
            sheet,
            accounts,
            _text(arguments, "preview"),
            bool(_flag(arguments, "accept_differences")),
        )
        mine = next(x for x in imports.held(user) if x["code"] == made.code)
        return {"import": made.code, "checks": mine["checks"], "url": "/worth/"}
    found = imports.look(user, sheet, accounts)
    return {
        "dry_run": True,
        "preview": found.token or None,
        "currency": found.currency,
        "problems": found.problems[:40],
        "problems_count": len(found.problems),
        # Ask the user what these are, and send them in `accounts`.
        "accounts_nobody_described": found.unknown,
        "accounts_to_add": [
            {k: v for k, v in worth.as_data(h).items() if k != "code"} for h in found.new
        ],
        "days_that_differ": [d.date.isoformat() for d in found.off],
        "days_without_own_total": sum(d.given is None for d in found.days),
        "days": [
            {
                "date": d.date.isoformat(),
                "own_total": checks.text(d.given),
                "vagemo_total": checks.text(d.sum),
                "difference": checks.text(d.difference),
                "accounts": len(d.lines),
            }
            for d in found.days
        ],
    }


def _undo_import(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    code = _text(arguments, "import")
    if arguments.get("dry_run"):
        mine = next((x for x in imports.held(user) if x["code"] == code), None)
        if mine is None:
            raise worth.WorthError("No import of theirs with that code.")
        return {"dry_run": True, "would_delete_checks": mine["checks"]}
    return {"deleted": imports.undo(user, code), "url": "/worth/"}


def _get_goal(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    found = goal.standing(user)
    return {"goal": goal.as_data(found) if found else None, "url": "/worth/"}


def _save_goal(user, arguments: dict, channel: str = "mcp") -> dict:
    _open()
    dry = bool(arguments.get("dry_run"))
    names = {
        "amount": "amount", "target_date": "target_date", "monthly_amount": "monthly",
        "low_return": "low", "high_return": "high", "yearly_share_taken_out": "share",
        "cost_of_living": "living", "monthly_income": "income",
    }  # fmt: skip
    given = {field: arguments[k] for k, field in names.items() if arguments.get(k) is not None}
    with transaction.atomic():
        if _flag(arguments, "close"):
            if given:
                raise RpcError(INVALID_PARAMS, "close goes alone")
            goal.close(user)
            data = {"closed": True}
        else:
            try:
                saved = goal.save(user, **given)
            except checks.Problems as exc:
                words = {field: k for k, field in names.items()}
                raise worth.WorthError(
                    " ".join(f"{words.get(k, k)}: {what}" for k, what in exc.by_line.items())
                ) from None
            data = {"goal": goal.as_data(goal.standing(user, goal=saved))}
        if dry:
            transaction.set_rollback(True)
    return {**({"dry_run": True} if dry else {}), **data, "url": "/worth/"}


FIGURE = {"type": ["string", "number"]}

TOOLS = [
    Tool(
        name="get_net_worth",
        title="Net worth",
        description=(
            "The user's net worth: the accounts it is made of, the newest check with the worth of "
            "each account, and the totals of earlier ones, newest first. Amounts are in the "
            "user's main currency. change_not_put_in is the change less new_money: prices, "
            "interest and exchange rates. It is empty, with change_not_put_in_reason, when the "
            "two checks don't hold the same accounts. Give check for one check in full. "
            f"{PRIVATE}"
        ),
        input_schema=_schema(
            {
                "check": {"type": "string", "description": "The code of one check"},
                "limit": {"type": "integer", "minimum": 1, "maximum": checks.MOST, "default": 24},
            }
        ),
        scope=SCOPE,
        run=_get,
        read_only=True,
    ),
    Tool(
        name="save_net_worth_account",
        title="Add or change a net worth account",
        description=(
            "Add an account to the user's net worth, or change one (give its code from "
            "get_net_worth; only what you give changes). kind: invested, locked (such as a "
            "pension), cash, owed (money owed to the user) or debt. Closed ones stay in earlier "
            "months. Never store an account number or a login. A broker's total is usually "
            f"already after its loan, so don't add that loan as a debt. {PRIVATE}"
        ),
        input_schema=_schema(
            {
                "code": {"type": "string", "description": "To change one; leave out to add"},
                "name": {"type": "string"},
                "currency": {"type": "string", "description": "Three letters, such as EUR"},
                "kind": {"type": "string", "enum": list(Holding.Kind.values)},
                "counts_towards_goal": {
                    "type": "boolean",
                    "description": "Yes for invested unless said otherwise, no for the rest",
                },
                "locked_until": DATE,
                "closed": {"type": "boolean"},
                "dry_run": DRY_RUN,
            }
        ),
        scope=SCOPE,
        run=_save_account,
        read_only=False,
        destructive=True,
        idempotent=False,
    ),
    Tool(
        name="save_net_worth_check",
        title="Save a net worth check",
        description=(
            "Record what the user's accounts were worth on one day, usually once a month. For a "
            "new day every open account needs an amount, or goes in leave_out when the user says "
            "so: never invent or repeat a missing amount, ask for it. For a day that has a check, "
            "only the accounts you give change. Amounts are in the account's own currency; what "
            "is owed on a debt is written without a minus. Vagemo uses the day's exchange rate; "
            "give value (in the main currency) only when the user gave one or there is no rate. "
            "new_money is what was put in since the check before, less what was taken out, only "
            "if the user says. A broker's total is usually already after its loan, so don't add "
            f"that loan as a debt. Preview with dry_run and show the total first. {PRIVATE}"
        ),
        input_schema=_schema(
            {
                "date": DATE,
                "values": {
                    "type": "array",
                    "items": _schema(
                        {
                            "account": {"type": "string", "description": "Its code"},
                            "amount": {"type": ["string", "number"]},
                            "value": {
                                "type": ["string", "number"],
                                "description": "Its worth in the main currency, if typed",
                            },
                        },
                        ("account", "amount"),
                    ),
                },
                "leave_out": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Codes of accounts that are not in this check",
                },
                "new_money": {"type": ["string", "number"]},
                "note": {"type": "string"},
                "dry_run": DRY_RUN,
            },
            ("date",),
        ),
        scope=SCOPE,
        run=_save_check,
        read_only=False,
        destructive=True,
        idempotent=True,
    ),
    Tool(
        name="delete_net_worth_check",
        title="Delete a net worth check",
        description=(
            "Delete one check with all its totals. It can't be undone: preview with dry_run and "
            "ask the user first."
        ),
        input_schema=_schema({"check": {"type": "string"}, "dry_run": DRY_RUN}, ("check",)),
        scope=SCOPE,
        run=_delete_check,
        read_only=False,
        destructive=True,
        idempotent=False,
    ),
    Tool(
        name="import_net_worth",
        title="Add earlier months to net worth",
        description=(
            "Put in many earlier checks in one go, from the user's own list or spreadsheet. "
            "First call it with dry_run: it saves nothing and shows the user's own total next to "
            "the sum Vagemo makes for each day. Show the user the days that differ and what "
            "accounts would be added, and ask. Only after their yes, call it again with the same "
            "rows, days and accounts, and the preview code the dry run gave. Days that differ by "
            "more than 1 stop it unless the user accepts them (accept_differences). Copy figures "
            "as they are; never fill a gap or correct one yourself. All is saved, or nothing; "
            f"undo_net_worth_import takes it out again. {PRIVATE}"
        ),
        input_schema=_schema(
            {
                "rows": {
                    "type": "array",
                    "description": "One for each account and day",
                    "items": _schema(
                        {
                            "date": DATE,
                            "account": {
                                "type": "string",
                                "description": "The code or name of one, or the name of a new one",
                            },
                            "value": {**FIGURE, "description": "Worth in the main currency"},
                            "amount": {
                                **FIGURE,
                                "description": "In the account's own currency. Give either or both",
                            },
                        },
                        ("date", "account"),
                    ),
                },
                "days": {
                    "type": "array",
                    "description": "What the list says of a whole day",
                    "items": _schema(
                        {
                            "date": DATE,
                            "total": {
                                **FIGURE,
                                "description": "The user's own total, in the main currency",
                            },
                            "new_money": {
                                **FIGURE,
                                "description": "Put in since the day before in the list",
                            },
                            "note": {"type": "string"},
                        },
                        ("date",),
                    ),
                },
                "accounts": {
                    "type": "array",
                    "description": "What each new account is, as the user says",
                    "items": _schema(
                        {
                            "name": {"type": "string"},
                            "kind": {"type": "string", "enum": list(Holding.Kind.values)},
                            "currency": {"type": "string"},
                            "counts_towards_goal": {"type": "boolean"},
                            "locked_until": DATE,
                            "closed": {"type": "boolean"},
                        },
                        ("name", "kind", "currency"),
                    ),
                },
                "preview": {"type": "string", "description": "From the dry run the user saw"},
                "accept_differences": {
                    "type": "boolean",
                    "description": "Only when the user saw the differences and said yes",
                },
                "dry_run": DRY_RUN,
            },
            ("rows",),
        ),
        scope=SCOPE,
        run=_import,
        read_only=False,
        destructive=False,
        idempotent=False,
    ),
    Tool(
        name="undo_net_worth_import",
        title="Take out an import of net worth",
        description=(
            "Delete every check of one import (its code is in get_net_worth), also those changed "
            "since, and the accounts it added that no other check has. It can't be undone: "
            "preview with dry_run and ask the user first."
        ),
        input_schema=_schema({"import": {"type": "string"}, "dry_run": DRY_RUN}, ("import",)),
        scope=SCOPE,
        run=_undo_import,
        read_only=False,
        destructive=True,
        idempotent=False,
    ),
    Tool(
        name="get_freedom_goal",
        title="Freedom goal",
        description=(
            "The amount the user wants to have one day, what counts towards it now (from the "
            "newest net worth check), when it could be reached at their low and at their high "
            "yearly return, what each month would need for their target date, and what the target "
            "would pay a month next to what their life costs. All in today's money: returns are "
            "after inflation. Say the range and never one date, and don't give financial advice. "
            f"Say so when the check is old. {PRIVATE}"
        ),
        input_schema=_schema({}),
        scope=SCOPE,
        run=_get_goal,
        read_only=True,
    ),
    Tool(
        name="save_freedom_goal",
        title="Set the freedom goal",
        description=(
            "Set the user's freedom goal, or change it: only what you give changes. A new one "
            "needs amount, monthly_amount, low_return and high_return, all as the user says: "
            "never choose a return or a share for them. Empty text clears target_date, "
            "yearly_share_taken_out, cost_of_living or monthly_income; without a cost_of_living "
            "Vagemo takes their monthly budget, or else their average spending. close puts the "
            f"goal aside so that another can start. Preview with dry_run first. {PRIVATE}"
        ),
        input_schema=_schema(
            {
                "amount": {**FIGURE, "description": "The target, in the main currency"},
                "monthly_amount": {**FIGURE, "description": "What they plan to put in a month"},
                "target_date": DATE,
                "low_return": {**FIGURE, "description": "Percent a year after inflation"},
                "high_return": {**FIGURE, "description": "Percent a year after inflation"},
                "yearly_share_taken_out": {
                    **FIGURE,
                    "description": "Percent of it they would live on each year",
                },
                "cost_of_living": {**FIGURE, "description": "A month"},
                "monthly_income": {**FIGURE, "description": "A month, after tax"},
                "close": {"type": "boolean"},
                "dry_run": DRY_RUN,
            }
        ),
        scope=SCOPE,
        run=_save_goal,
        read_only=False,
        destructive=True,
        idempotent=True,
    ),
]
