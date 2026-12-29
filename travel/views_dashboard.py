"""The private dashboard (D4)."""

from datetime import date

from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.utils.translation import gettext as _

from . import (
    agent_rules,
    assistant,
    billing,
    budgets,
    dashboard,
    findings,
    handovers,
    loans,
    money,
    pagedata,
    vee,
    whatson,
)
from .models import Status
from .pages import render_page, shown, url


@login_required
def dashboard_view(request):
    user = request.user
    home = user.profile.home_currency
    today = timezone.localdate()
    year = today.year
    # Bookings come with the plan; the money parts also need their switch.
    has_money = billing.has_feature(user, "money")
    on = shown(request)
    money_on = has_money and "money" in on
    agent_rules.sync(user)  # cheap, so the to-dos are never stale
    todo = list(findings.open_for(user))
    props = {
        "home": home,
        "year": year,
        "has_money": has_money,
        "todo": [pagedata.finding_row(f, show_stay=True) for f in todo[:3]],
        "todo_count": len(todo),
        "next_stay": None,
        "bookings": None,
        "trip_budgets": [],
        "totals": None,
    }
    # Joint stays count too; ideas don't.
    stay = agent_rules.my_stays(user, today).exclude(status=Status.IDEA).first()
    if stay:
        place = stay.place
        props["next_stay"] = {
            "label": stay.label,
            "url": url("stay_detail", stay.code),
            "where": (place.city or place.name) + (f", {place.country}" if place.country else ""),
            "dates": pagedata.dates(stay),
            "days": (stay.start_date - today).days,
        }
    props["on"] = [
        {
            "id": h.pk,
            "title": h.title,
            "kind": h.kind,
            "city": spot.city,
            "starts": max(h.starts, spot.start).isoformat(),
            "venue": h.venue,
            "by": h.added_by.person.name if h.is_meetup and h.added_by_id else "",
        }
        for spot, h in (whatson.soon(user, today) if "whats_on" in on else ())
    ]
    props["on_url"] = url("whats_on")
    props["name_hint"] = dashboard.name_hint(user)
    actions = dashboard.actions(user)
    if has_money:
        props["handovers"] = handovers.rows(user)
        props["bookings"] = [
            pagedata.booking_row(b, context=True) for b in dashboard.upcoming_bookings(user)
        ]
    if money_on:
        props["trip_budgets"] = [
            {
                "title": t["summary"].trip.title,
                "url": url("trip_detail", t["summary"].trip.code),
                "dates": pagedata.trip_span(t["summary"]),
                "planned": pagedata.amount(t["totals"].planned) if t["totals"].planned else "",
                "actual": pagedata.amount(t["totals"].actual),
                "budget_set": t["set"],
                "over_budget": t["set"] and t["totals"].over_budget,
                "not_converted": t["totals"].not_converted,
            }
            for t in dashboard.trip_budgets(user)
        ]
        props["budget_lines"] = budgets.brief(user)
        props["totals"] = pagedata.totals_card(
            money.total(money.rows_for(user, date(year, 1, 1), date(year, 12, 31)), home), home
        )
        # The same figure as on Money: also splits, loans and earlier years.
        back = loans.coming_back(user, home)
        props["totals"]["owed"] = pagedata.amount(back, home) if back else ""
    if not money_on:
        actions = [a for a in actions if a.kind not in MONEY_ACTIONS]
    if not has_money:  # booking somewhere to stay needs bookings
        actions = [a for a in actions if a.kind != "lodging"]
    props["actions"] = [pagedata.action_row(a, today) for a in actions]
    props["all_clear"] = [] if actions else dashboard.all_clear(user, money_on)
    props["vee"] = vee.latest(user) if assistant.usable(user) else None
    props["first_steps"] = dashboard.first_steps(user)
    return render_page(request, "Dashboard", props, title=_("Dashboard"))


MONEY_ACTIONS = {"claim", "chase", "settle", "over_budget"}
