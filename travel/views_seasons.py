"""Where next: places that suit a stretch of dates, from the season bank,
and putting the ones you like into an undecided plan."""

from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from . import decide, seasons, services
from .pagedata_decide import decision_head
from .pages import render_page, url


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _flag(value) -> bool | None:
    return {"1": True, "0": False}.get(value)


@login_required
@require_http_methods(["GET", "POST"])
def ideas(request):
    user = request.user
    q = request.POST if request.method == "POST" else request.GET
    decision = None
    if q.get("decision"):
        try:
            decision = decide.get_decision(user, q["decision"])
        except services.NotFound:
            decision = None
    gaps = seasons.gaps(user)
    start, end = _date(q.get("start", "")), _date(q.get("end", ""))
    if decision is not None:
        start, end = decision.start_date, decision.end_date
    elif not (start and end) and gaps:
        start, end = _date(gaps[0]["start"]), _date(gaps[0]["end"])
    elif not (start and end):
        first = (timezone.localdate().replace(day=1) + timedelta(days=62)).replace(day=1)
        start, end = first, first + timedelta(days=13)
    if end < start:
        start, end = end, start

    if request.method == "POST":
        try:
            picks = [seasons.find(pk) for pk in request.POST.getlist("place")]
            if decision is not None:
                for d in picks:
                    seasons.add_option(user, decision, d)
                messages.success(
                    request,
                    (_("Added to weigh: %(count)s.") % {"count": len(picks)})
                    if picks
                    else _("Nothing chosen."),
                )
            else:
                decision = seasons.start_decision(user, start, end, picks)
                messages.success(request, _("Here they are, side by side. Add more, or rate them."))
            return redirect(url("decision_detail", decision.code))
        except services.ServiceError as exc:
            messages.error(request, str(exc))
            return redirect(request.get_full_path())

    known = seasons.wishes(user, decision)
    tags = q.getlist("tag") if "tag" in q or "asked" in q else None
    found = seasons.suggest(
        user, start, end,
        tags=tags,
        cheap=_flag(q.get("cheap")) if "asked" in q else None,
        quiet=_flag(q.get("quiet")) if "asked" in q else None,
        new_only=q.get("new") == "1",
        decision=decision,
        limit=9,
    )  # fmt: skip
    taken = {o.title.casefold() for o in decision.options.all()} if decision else set()
    for p in found["places"]:
        p["taken"] = p["name"].casefold() in taken
    return render_page(
        request,
        "plans/Ideas",
        {
            **found,
            "new_only": q.get("new") == "1",
            "from_you": bool(known["tags"] or known["cheap"] or known["quiet"])
            and "asked" not in q,
            "tags": [{"key": k, "label": v} for k, v in seasons.TAGS.items()],
            "gaps": gaps,
            "decision": decision_head(decision) if decision else None,
            "max_picks": seasons.MAX_PICKS,
            "urls": {"self": url("ideas"), "details": url("todo_details")},
        },
        title=_("Where next"),
    )
