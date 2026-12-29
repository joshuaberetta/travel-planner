"""Budgets for the connector: the user's own, under the budget scope.

A budget is a figure for a trip or for every month, overall or for one
category. The counting rules are in travel.budgets and are the same on the
screens: the user's own share; work costs that are paid back stay out; a
category of the user's own counts inside the one it is filed under; planned
amounts on single expenses are not added on top of a budget."""

from datetime import date

from . import budgets, services
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _run_write, _schema, _text
from .mcp_money import BUDGET

RULES = (
    "Spent is the user's own share. Work costs that are paid back are left out. A month is "
    "read by the days things are for; a trip counts everything on it, whenever paid. A "
    "category of the user's own counts inside the category it is filed under, once overall. "
    "Planned amounts on single expenses are not added to a budget."
)


NAMED_RULE = (
    "An expense kept under one of the user's own budgets by name (Business, Wedding) counts "
    "there and nowhere else: not in the monthly budget, a trip's or the personal totals."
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
        return budgets.trip_for(user, trip_id)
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
        # Paid in this stretch and still to come back: counted nowhere above.
        **({"coming_back_not_counted": str(state.coming_back)} if state.coming_back else {}),
    }


def bucket_dict(user, bucket, month=None) -> dict:
    """One of the user's own budgets by name, against what was spent in it."""
    line = budgets.bucket_status(user, bucket, month)
    monthly = bucket.period == bucket.Period.MONTH
    return {
        "id": bucket.pk,
        "name": bucket.name,
        "for": "every month" if monthly else "one total",
        "currency": bucket.currency,
        "budget": str(bucket.amount) if bucket.amount is not None else None,
        "spent": str(line.spent),
        "booked_for_days_to_come": str(line.booked),
        **({"left": str(line.left)} if bucket.amount is not None else {}),
        **({"over": True} if bucket.amount and line.over else {}),
        **({"nearly_used": True} if bucket.amount and line.near else {}),
        **({"closed": True} if bucket.closed else {}),
        # Costs kept here that are paid back to the user: a business's own
        # costs. Counted in `spent` only when the budget says so.
        "counts_paid_back_costs": bucket.counts_back,
        **(
            {
                "paid_back_costs": str(line.back),
                "paid_back_costs_are": "counted in spent" if bucket.counts_back else "not counted",
            }
            if line.back
            else {}
        ),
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
        # Budgets of the user's own by name, beside the personal one above.
        "named": [bucket_dict(user, b, month) for b in budgets.buckets(user, closed=True)],
        "rules": RULES + " " + NAMED_RULE,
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


def _save_named(user, arguments, channel="mcp") -> dict:
    name = _text(arguments, "name")
    if not name:
        raise RpcError(INVALID_PARAMS, "name is required")

    def run(dry):
        from .models_budget import Bucket

        bucket = Bucket.objects.filter(owner=user, name__iexact=" ".join(name.split())).first()
        before = bucket_dict(user, bucket) if bucket else None
        amount = arguments.get("amount")
        saved = budgets.save_bucket(
            user,
            name=_text(arguments, "new_name") or (None if bucket else name),
            period=_text(arguments, "period") or None,
            amount="" if arguments.get("no_amount") else amount,
            currency=_text(arguments, "currency") or None,
            bucket=bucket,
            closed=arguments.get("closed"),
            counts_back=arguments.get("count_paid_back_costs"),
        )
        return {
            "dry_run": dry,
            "action": "changed" if bucket else "added",
            **({"before": before} if before else {}),
            "budget": bucket_dict(user, saved),
        }

    return _run(lambda: _run_write(arguments, run))


def _remove_named(user, arguments, channel="mcp") -> dict:
    def run(dry):
        bucket = budgets.get_bucket(user, _text(arguments, "name"))
        was = bucket_dict(user, bucket)
        moved = budgets.remove_bucket(user, bucket)
        return {"dry_run": dry, "removed": was, "expenses_back_in_personal": moved}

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
        read_only=True,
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
        destructive=True,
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
    Tool(
        name="save_named_budget",
        title="Add or change a budget by name",
        description="A budget of the user's own beside the personal one, such as Business or "
        "Wedding: a figure for every month (period month) or one total (period total), or no "
        "figure, only a place to keep those costs apart. The same name changes it: only "
        "what is sent changes, and the answer says what it was before. Put an expense in it "
        "with budget on add_expense or update_item. " + NAMED_RULE + " Only the user sees "
        "it. closed true keeps it and its costs but offers it nowhere. dry_run previews.",
        input_schema=_schema(
            {
                "name": {"type": "string", "description": "40 letters at most"},
                "new_name": {"type": "string"},
                "period": {"type": "string", "enum": ["month", "total"]},
                "amount": {"type": "number"},
                "no_amount": {"type": "boolean", "description": "Take the figure away"},
                "currency": {"type": "string", "description": "Default: the home currency"},
                "closed": {"type": "boolean"},
                "count_paid_back_costs": {
                    "type": "boolean",
                    "description": "For a business's budget: also count the costs kept "
                    "here that are paid back to the user, since they are the business's "
                    "own costs. They still never count as the user's personal spending. "
                    "Default false.",
                },
                "dry_run": DRY_RUN,
            },
            ("name",),
        ),
        scope=BUDGET,
        run=_save_named,
        read_only=False,
        idempotent=True,
        destructive=True,
    ),
    Tool(
        name="remove_named_budget",
        title="Remove a budget by name",
        description="Remove one of the user's own budgets by name. Its expenses are kept "
        "and count in the personal budget again; the answer says how many. To keep them "
        "apart but stop using it, close it with save_named_budget instead. dry_run previews.",
        input_schema=_schema({"name": {"type": "string"}, "dry_run": DRY_RUN}, ("name",)),
        scope=BUDGET,
        run=_remove_named,
        read_only=False,
        destructive=True,
        idempotent=True,
    ),
]
