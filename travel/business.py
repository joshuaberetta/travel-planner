"""How the business is doing, from the app's own records.

One set of counts for the owner's Business page, the weekly email and
whatever agent reads `manage.py business_report --json`. Counts only: no
names, emails or places leave here, so the figures can be handed to an
agent or a buyer as they are.
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Count, Sum
from django.utils import timezone

from . import campaign, wall
from .models import (
    Adventure,
    AffiliateClick,
    AgentRun,
    BusinessWeek,
    FeaturePurchase,
    Follow,
    Happening,
    HappeningGoing,
    OnboardingEmail,
    Profile,
    Proposal,
    Provider,
    ProviderLead,
    Stay,
    Subscription,
    TeamLead,
)

PAYING = (Subscription.Status.ACTIVE, Subscription.Status.TRIALING)


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def _counted(model, field: str) -> dict:
    """How many rows have each value of a choice field, every choice listed."""
    found = dict(model.objects.values_list(field).annotate(n=Count("pk")).values_list(field, "n"))
    return {value: found.get(value, 0) for value, _label in model._meta.get_field(field).choices}


def metrics(now=None) -> dict:
    now = now or timezone.now()
    week, fortnight, month = (now - timedelta(days=d) for d in (7, 14, 30))
    # Made-up test accounts are in none of these figures (see wall.py).
    users = get_user_model().objects.filter(wall.real(), is_active=True)
    new = users.filter(date_joined__gte=week)
    recent = users.filter(date_joined__gte=month)
    # Activation is judged on accounts a week old, so each had its seven days.
    cohort = users.filter(date_joined__gte=fortnight, date_joined__lt=week)
    started = cohort.filter(person__stays__isnull=False) | cohort.filter(adventures__isnull=False)
    older = users.filter(date_joined__lt=month)
    active = users.filter(last_login__gte=month).count()
    paying = Subscription.objects.filter(wall.real("user"), status__in=PAYING).count()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    cost = AgentRun.objects.filter(wall.real("user"), started__gte=month_start).aggregate(
        s=Sum("cost_usd")
    )["s"]
    cost = cost or Decimal(0)
    via = dict.fromkeys(Profile.Via.values, 0)
    for how in Profile.objects.filter(user__in=recent).values_list("joined_via", flat=True):
        via[how] = via.get(how, 0) + 1
    people = Happening.objects.filter(
        wall.real("added_by"), by=Happening.By.PERSON, created__gte=month
    )
    return {
        "as_of": now.date().isoformat(),
        "accounts": users.count(),
        "new_week": new.count(),
        "new_week_before": users.filter(date_joined__gte=fortnight, date_joined__lt=week).count(),
        "activation_cohort": cohort.count(),
        "activated": started.distinct().count(),
        "activation": _share(started.distinct().count(), cohort.count()),
        "active_month": active,
        "older_accounts": older.count(),
        "came_back_week": older.filter(last_login__gte=week).count(),
        "came_back": _share(older.filter(last_login__gte=week).count(), older.count()),
        "new_month": recent.count(),
        "joined_via": via,
        "by_link": _share(sum(n for k, n in via.items() if k), recent.count()),
        "paying": paying,
        "paying_share": _share(paying, active),
        "past_due": Subscription.objects.filter(status=Subscription.Status.PAST_DUE).count(),
        "research_usd_month": float(round(cost, 2)),
        "research_usd_per_payer": float(round(cost / paying, 2)) if paying else None,
        "stays_month": Stay.objects.filter(wall.real("person__user"), created__gte=month).count(),
        "adventures_month": Adventure.objects.filter(
            wall.real("owner"), created__gte=month
        ).count(),
        "follows_month": Follow.objects.filter(wall.real("follower"), created__gte=month).count(),
        "meetups_month": people.filter(kind=Happening.Kind.MEETUP).count(),
        "meetup_joins_month": HappeningGoing.objects.filter(
            wall.real("user"), created__gte=month
        ).count(),
        "events_added_month": people.exclude(kind=Happening.Kind.MEETUP).count(),
        "events_organiser_month": people.exclude(organiser="").count(),
        "events_found_month": Happening.objects.filter(
            by=Happening.By.AGENT, created__gte=month
        ).count(),
        "featured_now": Happening.objects.filter(featured_until__gte=now.date()).count(),
        "partner_clicks_month": AffiliateClick.objects.filter(
            wall.real("user"), created__gte=month
        ).count(),
        "partner_clickers_month": AffiliateClick.objects.filter(
            wall.real("user"), created__gte=month
        )
        .values("user")
        .distinct()
        .count(),
        "onboarding_emails_month": OnboardingEmail.objects.filter(sent__gte=month).count(),
        "proposals_waiting": Proposal.objects.filter(status=Proposal.Status.WAITING).count(),
        "provider_leads_month": ProviderLead.objects.filter(created__gte=month).count(),
        # Companies that asked about the Team plan, in all: how many of each
        # kind and size. Counts only, never who.
        "team_leads": TeamLead.objects.count(),
        "team_leads_by_kind": _counted(TeamLead, "kind"),
        "team_leads_by_size": _counted(TeamLead, "size"),
        "providers": Provider.objects.count(),
        "provider_events": Happening.objects.filter(
            provider__isnull=False, ends__gte=now.date()
        ).count(),
        "feature_sales_month": FeaturePurchase.objects.filter(created__gte=month).count(),
        "feature_revenue_month": float(
            FeaturePurchase.objects.filter(created__gte=month).aggregate(s=Sum("amount"))["s"] or 0
        ),
        "funnel": campaign.funnel(now),
        "waiting_list_sources": campaign.waiting_list(now),
    }


def keep(now=None) -> BusinessWeek:
    """Store this week's figures (Monday's date is the key), so there is a
    history to look back over and to show a buyer."""
    now = now or timezone.now()
    monday = now.date() - timedelta(days=now.weekday())
    row, _ = BusinessWeek.objects.update_or_create(week=monday, defaults={"figures": metrics(now)})
    return row


def history(most: int = 26) -> list[dict]:
    rows = list(BusinessWeek.objects.order_by("-week")[:most])
    return [{"week": r.week.isoformat(), **r.figures} for r in reversed(rows)]


def _pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.0f}%"


def text(m: dict) -> str:
    """The weekly email, in plain words."""
    via = ", ".join(f"{n} by {k} link" for k, n in m["joined_via"].items() if k and n) or "none"
    per = m["research_usd_per_payer"]
    lines = [
        f"Week to {m['as_of']}",
        "",
        f"New accounts: {m['new_week']} (the week before: {m['new_week_before']})",
        f"Activated: {m['activated']} of {m['activation_cohort']} accounts a week old "
        f"added a stay or an adventure ({_pct(m['activation'])})",
        f"Active in the last 30 days: {m['active_month']} of {m['accounts']} accounts",
        f"Came back this week: {m['came_back_week']} of {m['older_accounts']} accounts "
        f"older than a month ({_pct(m['came_back'])})",
        f"Signed up through a link, last 30 days: {_pct(m['by_link'])} ({via})",
        "",
        f"Paying: {m['paying']} ({_pct(m['paying_share'])} of active); "
        f"payment due: {m['past_due']}",
        f"Research cost this month: ${m['research_usd_month']:.2f}"
        + (f" (${per:.2f} per paying account)" if per is not None else ""),
        "",
        "Last 30 days:",
        f"  Stays added: {m['stays_month']}; adventures: {m['adventures_month']}; "
        f"follows: {m['follows_month']}",
        f"  Meetups hosted: {m['meetups_month']}; people who joined one: {m['meetup_joins_month']}",
        f"  Events added by people: {m['events_added_month']} "
        f"({m['events_organiser_month']} by their organiser); found by research: "
        f"{m['events_found_month']}",
        f"  Partner links followed: {m['partner_clicks_month']} "
        f"by {m['partner_clickers_month']} people",
        f"  Waiting for your decision in the back office: {m['proposals_waiting']}",
        f"  Provider leads: {m['provider_leads_month']}; featured events now: {m['featured_now']}",
        f"  Team plan interest: {m['team_leads']} in all; by kind "
        + ", ".join(f"{k} {v}" for k, v in m["team_leads_by_kind"].items())
        + "; by size "
        + ", ".join(f"{k} {v}" for k, v in m["team_leads_by_size"].items()),
        f"  Providers: {m['providers']} with {m['provider_events']} events coming up; "
        f"featuring sold: {m['feature_sales_month']} ({m['feature_revenue_month']:.2f})",
        "",
        "Signups in the last 90 days, by what brought them "
        "(signed up / added a plan / followed someone / paying):",
        *[
            f"  {r['source']}{' · ' + r['campaign'] if r['campaign'] else ''}: "
            f"{r['signups']} / {r['started']} / {r['followed']} / {r['paying']}"
            for r in m["funnel"][:8]
        ],
    ]
    return "\n".join(lines) + "\n"
