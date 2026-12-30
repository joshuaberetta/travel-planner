"""The connector tools. They exist only for people who are invited and gave the
app the "private_money" permission (travel/plug.py)."""

from django.db import transaction
from django.utils import timezone

from travel.mcp import DATE, DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _schema, _text

from . import checks, seal, worth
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


TOOLS = [
    Tool(
        name="get_net_worth",
        title="Net worth",
        description=(
            "The user's net worth: the accounts it is made of, the newest check with the worth of "
            "each account, and the totals of earlier ones, newest first. Amounts are in the "
            "user's main currency. change_not_put_in is the change less new_money: prices, "
            f"interest and exchange rates. Give check for one check in full. {PRIVATE}"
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
]
