"""Budgets for the connector: the user's own, under the budget scope.

A budget is a figure for a trip or for every month, overall or for one
category. The counting rules are in travel.budgets and are the same on the
screens: the user's own share; work costs that are paid back stay out; a
category of the user's own counts inside the one it is filed under; planned
amounts on single expenses are not added on top of a budget."""

from datetime import date

from . import budgets, services, trips
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _run_write, _schema, _text
from .mcp_money import BUDGET

RULES = (
    "Spent is the user's own share. Work costs that are paid back are left out. A month is "
    "read by the days things are for; a trip counts everything on it, whenever paid. A "
    "category of the user's own counts inside the category it is filed under, once overall. "
    "Planned amounts on single expenses are not added to a budget."
)


def _run(fn):
    try:
        return fn()
    except services.ServiceError as exc:
        raise RpcError(INVALID_PARAMS, str(exc)) from exc


def _trip(user, arguments):
    trip_id = _int(arguments, "trip_id")
    if trip_id is None:
        return None
    try:
        return trips.get_trip(user, trip_id)
    except services.NotFound:
        raise RpcError(INVALID_PARAMS, "No trip of yours with that id") from None


def state_dict(state: budgets.Status | None) -> dict | None:
    """A budget against what was spent, as the connector gives it."""
    if state is None:
        return None
    return {
        **(
            {"trip_id": state.trip.pk, "trip": state.trip.title}
            if state.trip
            else {"month": state.month.strftime("%Y-%m")}
        ),
        "currency": state.currency,
        "lines": [
            {
                "for": "everything else" if line.rest else (line.label or "everything"),
                **({"category": line.key} if line.key else {}),
                "budget": str(line.amount),
                "spent": str(line.spent),
                "booked_for_days_to_come": str(line.booked),
                "left": str(line.left),
                **({"over": True} if line.over else {}),
                **({"nearly_used": True} if line.near else {}),
                **({"counted_inside": line.inside} if line.inside else {}),
            }
            for line in state.lines
        ],
        **(
            {"days_left": state.days_left, "about_a_day_left": str(state.per_day)}
            if state.per_day
            else {}
        ),
        **({"left_out_no_rate": state.not_converted} if state.not_converted else {}),
    }


def _list(user, arguments, channel="mcp") -> dict:
    month = None
    if _text(arguments, "month"):
        try:
            month = date.fromisoformat(_text(arguments, "month") + "-01")
        except ValueError:
            raise RpcError(INVALID_PARAMS, "month is YYYY-MM") from None
    return {
        "monthly": state_dict(budgets.status(user, month=month)),
        "trips": [state_dict(budgets.status(user, trip=trip)) for trip in budgets.trips_with(user)],
        "rules": RULES,
    }


def _save(user, arguments, channel="mcp") -> dict:
    trip = _trip(user, arguments)
    if arguments.get("amount") is None:
        raise RpcError(INVALID_PARAMS, "amount is required")

    def run(dry):
        budgets.save_line(
            user,
            arguments["amount"],
            _text(arguments, "currency"),
            _text(arguments, "category"),
            trip,
        )
        return {"dry_run": dry, "budget": state_dict(budgets.status(user, trip=trip))}

    return _run(lambda: _run_write(arguments, run))


def _remove(user, arguments, channel="mcp") -> dict:
    trip = _trip(user, arguments)

    def run(dry):
        if arguments.get("all"):
            removed = bool(budgets.for_trip(user, trip) if trip else budgets.monthly(user))
            budgets.save_all(user, [], trip=trip)
        else:
            removed = budgets.remove_line(user, _text(arguments, "category"), trip)
        return {
            "dry_run": dry,
            "removed": removed,
            "budget": state_dict(budgets.status(user, trip=trip)),
        }

    return _run(lambda: _run_write(arguments, run))


TRIP = {"type": "integer", "description": "A trip's id, for that trip's budget. None: monthly"}
CATEGORY = {
    "type": "string",
    "description": "A fixed category (transport, lodging, food, groceries, fees, insurance, "
    "activities, health, shopping, other) or one of the user's own, such as Coffee. "
    "None: the overall budget",
}

TOOLS = [
    Tool(
        name="list_budgets",
        title="Budgets and what is left",
        description="The user's budgets against what was spent: this month's (or month, as "
        "YYYY-MM) and each trip's, overall and per category, with spent, booked for days to "
        "come and left. " + RULES,
        input_schema=_schema({"month": {"type": "string", "description": "YYYY-MM"}}),
        scope=BUDGET,
        run=_list,
    ),
    Tool(
        name="save_budget",
        title="Set a budget",
        description="Set one budget line: the overall figure, or one category's, for every "
        "month or for one trip (trip_id). Sending it again changes it. A monthly change "
        "counts from this month; earlier months keep what they had. dry_run previews.",
        input_schema=_schema(
            {
                "amount": {"type": "number"},
                "currency": {"type": "string", "description": "Default: the home currency"},
                "category": CATEGORY,
                "trip_id": TRIP,
                "dry_run": DRY_RUN,
            },
            ("amount",),
        ),
        scope=BUDGET,
        run=_save,
        read_only=False,
        idempotent=True,
    ),
    Tool(
        name="remove_budget",
        title="Remove a budget",
        description="Remove one budget line (the overall one with no category), or with all "
        "the whole budget, monthly or of one trip. No expense is touched. A monthly line "
        "stops with this month. dry_run previews.",
        input_schema=_schema(
            {
                "category": CATEGORY,
                "trip_id": TRIP,
                "all": {"type": "boolean"},
                "dry_run": DRY_RUN,
            }
        ),
        scope=BUDGET,
        run=_remove,
        read_only=False,
        destructive=True,
        idempotent=True,
    ),
]
