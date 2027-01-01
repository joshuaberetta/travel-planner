"""The to-do list page: findings, travel details and the research agent."""

from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_http_methods, require_POST

from . import (
    agent,
    agent_rules,
    billing,
    clock,
    countries,
    findings,
    forms_json,
    handovers,
    pagedata,
    pagedata_decide,
    pagedata_group,
    stayprefs,
)
from .dates import write
from .forms import OwnStepForm, TravelDetailsForm
from .models import AgentRun, Finding, Profile, Trip
from .pages import render_page, url
from .services import ServiceError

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


def _briefs(stays, user) -> list:
    seen, out = set(), []
    for stay in stays:
        for brief in agent.briefs_for(stay.place, user):
            if brief.pk not in seen:
                seen.add(brief.pk)
                out.append(brief)
    return out


@login_required
def todo(request):
    user = request.user
    agent_rules.sync(user)  # cheap, so the list is never stale
    stays = agent.upcoming(user)
    every = list(findings.open_for(user))
    # Their own steps stand apart from what was worked out or looked up.
    rows = [f for f in every if not f.own]
    shown = {r["id"]: r for r in pagedata.finding_rows(user, rows, show_stay=True)}
    groups = [
        {
            "label": label,
            "items": [shown[f.pk] for f in rows if f.urgency == urgency],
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
            "own": [pagedata.finding_row(f, show_stay=True) for f in findings.own_open(user)],
            "groups": [g for g in groups if g["items"]],
            "closed": pagedata.finding_rows(user, list(closed), show_stay=True),
            "has_stays": bool(stays),
            "needs_nationality": bool(stays) and not user.profile.nationalities,
            "briefs": [pagedata.brief_row(b) for b in _briefs(stays, user)],
            "researched": agent.configured()
            and user.profile.agent_research
            and billing.has_feature(user, "agent"),
            # Where the last run stopped short, said in a line and not as to-dos.
            "not_reached": agent.not_reached(user),
            "no_notes": agent.no_notes(user),
            "group_tasks": pagedata_group.todo_rows(user),
            "handovers": handovers.rows(user) if billing.has_feature(user, "money") else [],
        },
        title=_("To do"),
    )


def _run_row(r, where=None) -> dict:
    return {
        "id": r.pk,
        # On the person's own clock, where anything tells which that is.
        "started": write(timezone.localtime(r.started, where), "j M Y H:i"),
        "status": r.get_status_display(),
        "ok": r.status == "ok",
        "findings": r.findings,
        "briefs": r.briefs,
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
            # Research on their trips only: a question to Vee is not a run of it.
            "runs": [
                _run_row(r, clock.zone(user))
                for r in AgentRun.objects.filter(user=user, purpose=AgentRun.Purpose.PLAN)[:5]
            ],
            "blocked": agent.blocked(user) or "",
            "agent_on": agent.configured(),
            "has_agent": billing.has_feature(user, "agent"),
            "research_on": user.profile.agent_research,
            "used": agent.usage(user)["percent"],  # a share, never money
            "matters": pagedata_decide.standing_card(user),
        },
        title=_("Travel details"),
        status=422 if form.is_bound else 200,
    )


@login_required
@require_http_methods(["GET", "POST"])
def stay_prefs(request):
    """What you look for in a place to stay: two short lists, yours alone."""
    user = request.user
    if request.method == "POST":
        which, do = request.POST.get("list", ""), request.POST.get("do")
        try:
            for line in request.POST.getlist("line")[: stayprefs.MOST]:
                done = stayprefs.change(
                    user,
                    which,
                    add=line if do == "add" else "",
                    remove=line if do == "remove" else "",
                )
                if done and do == "add":
                    messages.success(request, _("Added “%(name)s”.") % {"name": done})
                elif done:
                    messages.success(request, _("Took “%(name)s” off.") % {"name": done})
        except ServiceError as exc:
            messages.error(request, str(exc))
        return redirect("travel:stay_prefs")
    kept = stayprefs.prefs(user)
    lists = []
    for which, key in (("check", "must_check"), ("ask", "ask_for")):
        have = {k.casefold() for k in kept[key]}
        lists.append(
            {
                "list": which,
                "lines": kept[key],
                "suggested": [
                    str(s) for s in stayprefs.SUGGESTED[which] if str(s).casefold() not in have
                ],
            }
        )
    return render_page(
        request,
        "todo/StayPrefs",
        {"lists": lists, "request_text": stayprefs.request_text(user), "most": stayprefs.MOST},
        title=_("Places to stay"),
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
    elif agent.running(request.user):
        messages.info(request, _("Research on your trips is already going on."))
    elif reason := agent.busy(request.user):
        messages.info(request, reason)
    else:
        # Kept until it starts, so that the hourly job does it if it gets lost.
        Profile.objects.filter(user=request.user).update(agent_requested=True)
        agent.launch(request.user.pk)
        messages.success(
            request, _("Research has started. In a few minutes, findings go on your list.")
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


def _back(request, default="travel:todo"):
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    if nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()}, request.is_secure()):
        return nxt
    return default


def _step_page(request, form, heading, finding=None):
    if request.method == "POST" and form.is_valid():
        findings.save_own(
            request.user,
            title=form.cleaned_data["title"],
            due=form.cleaned_data["due"],
            detail=form.cleaned_data["detail"],
            finding=finding,
            **form.target(),
        )
        messages.success(request, _("Saved."))
        return redirect(_back(request))
    # Changing a step comes back to its own page, however it was opened.
    back = _back(request, url("todo_detail", finding.code) if finding else url("todo"))
    return render_page(
        request,
        "todo/Step",
        {
            "heading": heading,
            "form": forms_json.describe(form),
            "next": back,
            "delete": url("todo_delete", finding.pk) if finding else "",
            "list": url("todo"),
        },
        title=heading,
        status=422 if form.is_bound else 200,
    )


@login_required
def step_create(request):
    """A step of the user's own, with a day to do it by."""
    where = ""
    trip, stay = request.GET.get("trip", ""), request.GET.get("stay", "")
    if trip.isdigit() and Trip.objects.filter(owner=request.user, pot=False, pk=trip).exists():
        where = f"trip:{trip}"
    elif stay.isdigit() and agent_rules.my_stays(request.user).filter(pk=stay).exists():
        where = f"stay:{stay}"
    form = OwnStepForm(request.POST or None, user=request.user, initial={"where": where})
    return _step_page(request, form, _("Something of your own to do"))


def _own(request, pk) -> Finding:
    return get_object_or_404(Finding, pk=pk, user=request.user, source=Finding.Source.USER)


@login_required
def step_edit(request, pk):
    finding = _own(request, pk)
    where = (
        f"stay:{finding.stay_id}"
        if finding.stay_id
        else (f"trip:{finding.trip_id}" if finding.trip_id else "")
    )
    form = OwnStepForm(
        request.POST or None,
        user=request.user,
        initial={
            "title": finding.title,
            "due": finding.due,
            "detail": finding.detail,
            "where": where,
        },
    )
    return _step_page(request, form, _("Edit “%(title)s”") % {"title": finding.title}, finding)


@login_required
@require_POST
def step_delete(request, pk):
    finding = _own(request, pk)
    finding.delete()
    messages.success(request, _("Deleted “%(title)s”.") % {"title": finding.title})
    return redirect(_back(request))
