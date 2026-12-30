"""The connector tools. They exist only for people who are invited and gave the
app the "private_money" permission (travel/plug.py)."""

from travel.mcp import DATE, DRY_RUN, INVALID_PARAMS, RpcError, Tool, _schema, _text

from . import seal, worth
from .models import Holding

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
    return {
        "accounts": [worth.as_data(h) for h in worth.holdings(user)],
        "home_currency": user.profile.home_currency,
        "url": "/worth/",
    }


def _flag(arguments: dict, key: str) -> bool | None:
    value = arguments.get(key)
    if value is not None and not isinstance(value, bool):
        raise RpcError(INVALID_PARAMS, f"{key} is true or false")
    return value


def _save_account(user, arguments: dict, channel: str = "mcp") -> dict:
    from django.db import transaction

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


TOOLS = [
    Tool(
        name="get_net_worth",
        title="Net worth",
        description=(
            "The accounts whose totals make up the user's net worth, each with its currency, "
            f"kind and whether it counts towards their freedom goal. {PRIVATE}"
        ),
        input_schema=_schema({}),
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
]
