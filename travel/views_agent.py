"""The to-do list page: findings, travel details and the research agent."""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_POST

from . import (
    agent,
    agent_rules,
    billing,
    countries,
    findings,
    forms_json,
    pagedata,
    pagedata_decide,
    pagedata_group,
)
from .dates import write
from .forms import TravelDetailsForm
from .models import AgentRun, Finding, Profile
from .pages import render_page

ACTIONS = {
    "done": Finding.State.DONE,
    "dismiss": Finding.State.DISMISSED,
    "reopen": Finding.State.OPEN,
}
GROUPS = [
    (Finding.Urgency.URGENT, _l("Do now")),
    (Finding.Urgency.SOON, _l("Do soon")),
    (Finding.Urgency.INFO, _l("Good to know")),
]


def _briefs(stays) -> list:
    seen, out = set(), []
    for stay in stays:
        for brief in agent.briefs_for(stay.place):
            if brief.pk not in seen:
                seen.add(brief.pk)
                out.append(brief)
    return out


@login_required
def todo(request):
    user = request.user
    agent_rules.sync(user)  # cheap, so the list is never stale
    stays = agent.upcoming(user)
    rows = list(findings.open_for(user))
    groups = [
        {
            "label": label,
            "items": [
                pagedata.finding_row(f, show_stay=True) for f in rows if f.urgency == urgency
            ],
        }
        for urgency, label in GROUPS
    ]
    closed = (
        Finding.objects.filter(user=user)
        .exclude(state=Finding.State.OPEN)
        .select_related("stay")
        .order_by("-updated")[:10]
    )
    return render_page(
        request,
        "todo/Todo",
        {
            "open_count": len(rows),
            "groups": [g for g in groups if g["items"]],
            "closed": [pagedata.finding_row(f, show_stay=True) for f in closed],
            "has_stays": bool(stays),
            "needs_nationality": bool(stays) and not user.profile.nationalities,
            "briefs": [pagedata.brief_row(b) for b in _briefs(stays)],
            "agent_on": agent.configured(),
            "group_tasks": pagedata_group.todo_rows(user),
        },
        title=_("To do"),
    )


def _run_row(r) -> dict:
    return {
        "id": r.pk,
        "started": write(timezone.localtime(r.started), "j M Y H:i"),
        "status": r.get_status_display(),
        "ok": r.status == "ok",
        "findings": r.findings,
        "briefs": r.briefs,
        "cost": f"{r.cost_usd:.2f}",
        "error": r.error[:120],
    }


def _details_page(request, form):
    user = request.user
    return render_page(
        request,
        "todo/Details",
        {
            "form": forms_json.describe(form),
            # A date for each passport, offered once there are two or more.
            "passports": [
                {"code": c, "name": countries.name(c), "expires": d.isoformat() if d else ""}
                for c, d in (
                    (c, user.profile.passport_expiries.get(c))
                    for c in user.profile.nationality_codes
                )
                for d in [date.fromisoformat(d) if d else None]
            ],
            "runs": [_run_row(r) for r in AgentRun.objects.filter(user=user)[:5]],
            "blocked": agent.blocked(user) or "",
            "agent_on": agent.configured(),
            "has_agent": billing.has_feature(user, "agent"),
            "research_on": user.profile.agent_research,
            "spent": f"{agent.spent_this_month(user):.2f}",
            "budget": f"{agent.monthly_budget(user):.2f}",
            "matters": pagedata_decide.standing_card(user),
        },
        title=_("Travel details"),
        status=422 if form.is_bound else 200,
    )


@login_required
def details(request):
    if request.method != "POST":
        return _details_page(request, TravelDetailsForm(instance=request.user.profile))
    form = TravelDetailsForm(request.POST, instance=request.user.profile)
    if not form.is_valid():
        return _details_page(request, form)
    if form.cleaned_data["agent_research"] and not billing.has_feature(request.user, "agent"):
        form.instance.agent_research = False
        messages.info(request, _("Research by the agent is part of Plus; your details are saved."))
    form.save()
    messages.success(request, _("Travel details saved."))
    return redirect("travel:todo_details")


@login_required
@require_POST
def research_now(request):
    reason = agent.blocked(request.user)
    if reason:
        messages.error(request, reason)
    elif not agent.upcoming(request.user):
        messages.info(request, _("Nothing to research: add an upcoming stay first."))
    else:
        Profile.objects.filter(user=request.user).update(agent_requested=True)
        messages.success(
            request, _("Asked for research. It runs within the hour; findings go on your list.")
        )
    return redirect("travel:todo_details")


@login_required
@require_POST
def finding_action(request, pk, action):
    finding = get_object_or_404(Finding, pk=pk, user=request.user)
    if action not in ACTIONS:
        return redirect("travel:todo")
    finding.state = ACTIONS[action]
    finding.save(update_fields=["state", "updated"])
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()}, request.is_secure()):
        return redirect(nxt)
    return redirect("travel:todo")
