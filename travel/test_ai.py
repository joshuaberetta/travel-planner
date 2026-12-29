"""AI for the made-up test accounts: a switch of its own and a small budget.

Off unless the person who runs the site turns it on in the back office, and
off again by itself a day later: the time it ends is stored and compared, so
no job has to run. It counts only while the test accounts themselves are on.

What the test accounts spend is kept in TestSpend as well as on their runs,
because a reset deletes the accounts with their runs and must not hand back
money already spent. agent.over_limit is the one place that asks whether a
run may start; it asks here for a test account.
"""

from decimal import Decimal

from django.conf import settings
from django.db.models import F
from django.utils import timezone
from django.utils.translation import gettext as _

from .models_testset import TestSpend, TestSwitch

HOURS = 24


def until():
    """When AI for the test accounts ends, or None while it is off."""
    row = TestSwitch.objects.filter(pk=1, on=True, ai_until__gt=timezone.now()).first()
    return row.ai_until if row else None


def is_on() -> bool:
    return until() is not None


def budget() -> Decimal:
    return max(Decimal(str(settings.AGENT_TEST_MONTHLY_BUDGET_USD)), Decimal("0"))


def _month(when=None):
    return (when or timezone.now()).date().replace(day=1)


def spent() -> Decimal:
    """What every test account together has cost this month, resets included."""
    row = TestSpend.objects.filter(month=_month()).first()
    return row.usd if row else Decimal("0")


def left() -> Decimal:
    return max(budget() - spent(), Decimal("0"))


def add(run) -> None:
    """Count a finished run of a test account."""
    month = _month(run.started)
    TestSpend.objects.get_or_create(month=month)
    TestSpend.objects.filter(month=month).update(usd=F("usd") + run.cost_usd)


def refusal() -> str:
    """Why no test account may start a run now, or ""."""
    if not is_on():
        return _("AI is off for test accounts. It is turned on in the back office.")
    if left() <= 0:
        return _("The test accounts' AI budget for this month is used up.")
    return ""


def state() -> dict:
    ends = until()
    return {
        "on": ends is not None,
        "until": ends.isoformat(timespec="minutes") if ends else None,
        "available": settings.AGENT_ENABLED and budget() > 0,
        "spent_usd": f"{spent():.2f}",
        "budget_usd": f"{budget():.2f}",
    }
