"""The to-do list page: findings, travel details and the research agent."""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import agent, agent_rules, billing, findings
from .forms import TravelDetailsForm
from .models import AgentRun, Finding, Profile

ACTIONS = {
    "done": Finding.State.DONE,
    "dismiss": Finding.State.DISMISSED,
    "reopen": Finding.State.OPEN,
}
GROUPS = [
    (Finding.Urgency.URGENT, "Do now"),
    (Finding.Urgency.SOON, "Do soon"),
    (Finding.Urgency.INFO, "Good to know"),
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
        {"label": label, "items": [f for f in rows if f.urgency == urgency]}
        for urgency, label in GROUPS
    ]
    return render(
        request,
        "travel/todo.html",
        {
            "open": rows,
            "groups": [g for g in groups if g["items"]],
            "closed": Finding.objects.filter(user=user)
            .exclude(state=Finding.State.OPEN)
            .select_related("stay")
            .order_by("-updated")[:10],
            "stays": stays,
            "briefs": _briefs(stays),
            "agent_on": agent.configured(),
        },
    )


def _details_page(request, form):
    user = request.user
    return render(
        request,
        "travel/todo_details.html",
        {
            "form": form,
            "runs": AgentRun.objects.filter(user=user)[:5],
            "blocked": agent.blocked(user),
            "agent_on": agent.configured(),
            "has_agent": billing.has_feature(user, "agent"),
            "spent": agent.spent_this_month(user),
            "budget": settings.AGENT_MONTHLY_BUDGET_USD,
        },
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
        messages.info(request, "Research by the agent is part of Plus; your details are saved.")
    form.save()
    messages.success(request, "Travel details saved.")
    return redirect("travel:todo_details")


@login_required
@require_POST
def research_now(request):
    reason = agent.blocked(request.user)
    if reason:
        messages.error(request, reason)
    elif not agent.upcoming(request.user):
        messages.info(request, "Nothing to research: add an upcoming stay first.")
    else:
        Profile.objects.filter(user=request.user).update(agent_requested=True)
        messages.success(
            request, "Asked for research. It runs within the hour; findings go on your list."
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
