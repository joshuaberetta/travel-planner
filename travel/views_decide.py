"""Undecided plans: decisions, their options, comparing and choosing, the
history of each, and the travel lines view. Private to the signed-in user."""

from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods, require_POST

from . import (
    access,
    decide,
    decide_research,
    decide_share,
    forms_json,
    notify,
    pagedata,
    paging,
    services,
)
from . import pagedata_decide as data
from .dates import short_date
from .forms_decide import DecisionForm, OptionForm, StopForm
from .language import comma
from .models_decide import Decision, Option, OptionStop, Weight
from .pages import render_page, url
from .views import _next, confirm_delete, plans_feed


def _mine(view):
    """Signed in, and `code` is one of the user's own decisions (else 404):
    the view gets the decision instead of the code."""

    @login_required
    @wraps(view)
    def wrapped(request, code, *args, **kwargs):
        try:
            decision = decide.get_decision(request.user, code)
        except services.NotFound as exc:
            raise Http404 from exc
        return view(request, decision, *args, **kwargs)

    return wrapped


def _said(request, exc: services.ServiceError) -> None:
    """Tell the user why something couldn't be done."""
    lines = [m for errs in exc.errors.values() for m in errs] or [str(exc)]
    messages.error(request, " ".join(lines))


def _back(request, decision, option=None):
    default = url("decision_detail", decision.code)
    if option is not None:
        default += f"?option={option.pk}"
    return redirect(_next(request, default))


# --- Lines ---------------------------------------------------------------------


@login_required
def lines(request):
    return render_page(request, "plans/Lines", {"feed": plans_feed(request)}, title=_("Lines"))


# --- Decisions -----------------------------------------------------------------


@login_required
def decisions(request):
    rows = list(decide.decisions(request.user).prefetch_related("options"))
    by = {s: [data.decision_card(d) for d in rows if d.status == s] for s in Decision.Status.values}
    return render_page(
        request,
        "decide/List",
        {
            "open": by["open"],
            "decided": by["decided"],
            "dropped": by["dropped"],
            "priorities": [data.priority_row(p) for p in decide.standing(request.user)],
            "shared": [
                {
                    "title": d.title,
                    "by": d.owner.person.name,
                    "dates": data.stretch(d),
                    "status_label": d.get_status_display(),
                    "url": url("decision_detail", d.code),
                }
                for d in access.shared_decisions(request.user).select_related("owner__person")
            ],
        },
        title=_("Decide"),
    )


def _decision_form(request, form, heading, cancel):
    return render_page(
        request,
        "decide/DecisionForm",
        {"heading": heading, "form": forms_json.describe(form), "cancel": cancel},
        title=heading,
        status=422 if form.is_bound else 200,
    )


@login_required
@require_http_methods(["GET", "POST"])
def decision_create(request):
    initial = {k: request.GET[k] for k in ("start_date", "end_date") if request.GET.get(k)}
    form = DecisionForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        decision = decide.create_decision(request.user, form)
        messages.success(request, _("Started. Now add the options you are weighing."))
        return redirect("travel:option_create", decision.code)
    return _decision_form(request, form, _("Something to decide"), url("decisions"))


@_mine
@require_http_methods(["GET", "POST"])
def decision_edit(request, decision):
    form = DecisionForm(request.POST or None, instance=decision)
    if request.method == "POST" and form.is_valid():
        decide.update_decision(request.user, form)
        messages.success(request, _("Saved."))
        return redirect("travel:decision_detail", decision.code)
    return _decision_form(
        request,
        form,
        _("Edit “%(title)s”") % {"title": decision.title},
        url("decision_detail", decision.code),
    )


@_mine
@require_http_methods(["GET", "POST"])
def decision_delete(request, decision):
    if request.method == "POST":
        title = decision.title
        decision.delete()
        messages.success(request, _("Deleted “%(title)s” and its options.") % {"title": title})
        return redirect("travel:decisions")
    warning = _("Its options, ratings and history go with it. Stays already made from it are kept.")
    return confirm_delete(
        request, decision, "decision", url("decision_detail", decision.code), warning
    )


def _decision_props(request, decision) -> dict:
    user = request.user
    options = decide.options_of(decision)
    live = [o for o in options if o.status != Option.Status.ASIDE]
    ctx = decide._Context(user, decision)
    before, after = ctx.before, ctx.after
    rows = []
    for o in options:
        row = data.option_row(decision, o)
        if o.status != Option.Status.ASIDE:
            row["checks"] = decide.checks(user, decision, o, ctx)
            is_open = decision.status == Decision.Status.OPEN
            row["orders"] = decide.orders(user, decision, o, ctx) if is_open else []
        rows.append(row)
    chosen = next((o for o in options if o.status == Option.Status.CHOSEN), None)
    kept = []
    if chosen is not None:
        untouched, changed = decide.made_stays(chosen)
        kept = [
            data.stay_end(s) for s in sorted([*untouched, *changed], key=lambda s: s.start_date)
        ]
    versions = list(decision.versions.all()[:8])
    return {
        "decision": data.decision_head(decision),
        "priorities": [data.priority_row(p) for p in decide.priorities_of(decision)],
        "suggested": [
            s
            for s in decide.SUGGESTED
            if s.lower() not in {p.label.lower() for p in decide.priorities_of(decision)}
        ],
        "options": rows,
        "ranking": decide.ranking(decision, live),
        "before": data.stay_end(before),
        "after": data.stay_end(after),
        "stays": kept,
        "history": [data.version_row(v) for v in versions],
        "versions": decision.versions.count(),
        "weights": data.WEIGHTS,
        "ratings": data.RATINGS,
        "me": pagedata.person(user.person),
        "has_nationality": bool(ctx.nationalities),
        "research": decide_research.for_page(user, decision),
        "together": {
            "url": url("decision_together", decision.code),
            "people": decision.shares.count(),
            "waiting": decision.suggestions.filter(status="open").count(),
        },
    }


@login_required
def decision_detail(request, code):
    """The owner's own page; for someone asked to compare, the little they
    are given; for anyone else it isn't there."""
    user = request.user
    try:
        decision = decide.get_decision(user, code)
    except services.NotFound:
        decision = _shared(request, code)
        return render_page(
            request,
            "decide/Shared",
            {
                "shared": decide_share.view(decision, user),
                "urls": {"do": url("decision_shared_do", decision.code), "back": url("decisions")},
            },
            title=decision.title,
        )
    return render_page(
        request, "decide/Decision", _decision_props(request, decision), title=decision.title
    )


def _shared(request, code):
    try:
        return decide_share.for_guest(request.user, code)
    except services.NotFound as exc:
        raise Http404 from exc


@login_required
@require_POST
def decision_shared_do(request, code):
    """What someone asked to compare can do: prefer, suggest, leave."""
    user, post = request.user, request.POST
    decision = _shared(request, code)
    do = post.get("do", "")
    try:
        if do == "prefer":
            decide_share.prefer(user, decision, post.get("option"), post.get("comment", ""))
        elif do == "unprefer":
            decide_share.unprefer(user, decision)
        elif do == "suggest":
            decide_share.suggest(user, decision, post.get("title", ""), post.get("note", ""))
            messages.success(request, _("Suggested. Only they can add it as an option."))
        elif do == "withdraw":
            decide_share.withdraw(user, decision, post.get("id"))
        elif do == "leave":
            decide_share.leave(user, decision)
            return redirect("travel:decisions")
    except services.NotFound as exc:
        raise Http404 from exc
    except services.ServiceError as exc:
        _said(request, exc)
    return redirect("travel:decision_detail", decision.code)


@_mine
@require_http_methods(["GET", "POST"])
def decision_together(request, decision):
    """Comparing with named people: who, exactly what they see, what they said."""
    user, post = request.user, request.POST
    if request.method == "POST":
        do = post.get("do", "")
        people = get_user_model().objects.filter(pk__in=[decide._int(x) for x in post.getlist("p")])
        try:
            if do == "invite":
                made = decide_share.share(user, decision, people)
                for row in made:
                    notify.decision_shared(row)
                if made:
                    messages.success(request, _("Shared. They find it under Decide."))
            elif do == "stop":
                decide_share.stop(user, decision, people.first() if post.getlist("p") else None)
                messages.success(request, _("Stopped. They can no longer open it."))
            elif do in ("take", "decline"):
                decide_share.answer(user, decision, post.get("id"), do == "take")
        except services.NotFound as exc:
            raise Http404 from exc
        except services.ServiceError as exc:
            _said(request, exc)
        return redirect("travel:decision_together", decision.code)
    return render_page(
        request,
        "decide/Together",
        {
            "decision": data.decision_head(decision),
            "preview": decide_share.view(decision),
            **decide_share.for_owner(decision),
            "can_ask": [
                {"id": u.pk, "name": u.person.name} for u in decide_share.invitable(user, decision)
            ],
            "most": decide_share.MAX_GUESTS,
            "url": url("decision_together", decision.code),
        },
        title=_("Compare together: %(title)s") % {"title": decision.title},
    )


@_mine
@require_POST
def decision_research(request, decision):
    """Ask the built-in agent to rate the open options on the ticked priorities."""
    try:
        decide_research.request(request.user, decision, request.POST.getlist("p"))
    except decide_research.ResearchError as exc:
        messages.error(request, str(exc))
    return redirect(url("decision_detail", decision.code) + "#research")


@_mine
def decision_compare(request, decision):
    props = _decision_props(request, decision)
    props["options"] = [o for o in props["options"] if o["status"] != Option.Status.ASIDE]
    return render_page(
        request, "decide/Compare", props, title=_("Compare: %(title)s") % {"title": decision.title}
    )


@_mine
@require_POST
def decision_action(request, decision, action):
    user = request.user
    try:
        if action == "drop":
            decide.drop(user, decision)
            messages.success(
                request, _("Dropped. It is kept under Decide if you pick it up again.")
            )
        elif action == "pick-up":
            decide.pick_up(user, decision)
        elif action == "reopen":
            result = decide.undo_choice(user, decision)
            n = result["removed"]
            text = _("Open again.")
            if n:
                text = ngettext(
                    "Open again. Removed the stay the choice made.",
                    "Open again. Removed the %(count)s stays the choice made.",
                    n,
                ) % {"count": n}
            if result["kept"]:
                names = comma(s.label for s in result["kept"])
                text += " " + _("Kept, because you changed it since: %(names)s.") % {"names": names}
            messages.success(request, text)
        elif action == "weights":
            for p in decide.priorities_of(decision):
                weight = request.POST.get(f"w_{p.pk}")
                if weight in Weight.values and weight != p.weight:
                    decide.set_priority(user, p, weight=weight)
            messages.success(request, _("Weights saved."))
        else:
            raise Http404
    except services.ServiceError as exc:
        _said(request, exc)
    return _back(request, decision)


# --- Options -------------------------------------------------------------------


def _option(request, decision, pk) -> Option:
    try:
        return decide.get_option(request.user, decision, pk)
    except services.NotFound as exc:
        raise Http404 from exc


def _option_page(request, decision, option, form, stop_form=None, status=200):
    props = {
        "decision": data.decision_head(decision),
        "form": forms_json.describe(form),
        "option": None,
        "stop_form": None,
        "cancel": url("decision_detail", decision.code),
    }
    if option is not None:
        props["option"] = data.option_row(decision, option, with_ratings=False)
        props["stop_form"] = forms_json.describe(stop_form or StopForm(prefix="stop"))
        props["cancel"] += f"?option={option.pk}"
    heading = (_("Edit “%(title)s”") % {"title": option.title}) if option else _("Add an option")
    return render_page(
        request, "decide/OptionForm", {**props, "heading": heading}, title=heading, status=status
    )


@_mine
@require_http_methods(["GET", "POST"])
def option_create(request, decision):
    form = OptionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            option = decide.save_option(request.user, decision, form)
        except services.ServiceError as exc:
            _said(request, exc)
            return redirect("travel:decision_detail", decision.code)
        messages.success(
            request, _("Added “%(title)s”. Now its stops, in order.") % {"title": option.title}
        )
        return redirect("travel:option_edit", decision.code, option.pk)
    return _option_page(request, decision, None, form, status=422 if form.is_bound else 200)


@_mine
@require_http_methods(["GET", "POST"])
def option_edit(request, decision, pk):
    option = _option(request, decision, pk)
    form = OptionForm(request.POST or None, instance=option)
    if request.method == "POST" and form.is_valid():
        decide.save_option(request.user, decision, form)
        messages.success(request, _("Saved."))
        return redirect(url("decision_detail", decision.code) + f"?option={option.pk}")
    return _option_page(request, decision, option, form, status=422 if form.is_bound else 200)


@_mine
@require_POST
def option_action(request, decision, pk, action):
    user, option = request.user, _option(request, decision, pk)
    target = option
    try:
        if action == "copy":
            target = decide.copy_option(user, option, request.POST.get("title", "").strip())
            messages.success(
                request,
                _("Copied as “%(title)s”. Change it to try a variant.") % {"title": target.title},
            )
            return redirect("travel:option_edit", decision.code, target.pk)
        if action == "choose":
            result = decide.choose(user, option, request.POST.get("reason", ""))
            n = len(result["stays"])
            text = ngettext(
                "Chosen: %(title)s. %(count)s tentative stay added.",
                "Chosen: %(title)s. %(count)s tentative stays added.",
                n,
            ) % {"title": option.title, "count": n}
            if result["warnings"]:
                text += " " + _("Some overlap with stays you already had: see the list of stays.")
            messages.success(request, text)
        elif action == "aside":
            decide.set_aside(user, option, request.POST.get("reason", ""))
            target = None
        elif action == "back":
            decide.bring_back(user, option)
        elif action == "delete":
            decide.delete_option(user, option)
            target = None
            messages.success(request, _("Removed “%(title)s”.") % {"title": option.title})
        elif action == "order":
            decide.apply_order(user, option, request.POST.get("ids", "").split(","))
            messages.success(request, _("Order changed."))
        else:
            raise Http404
    except services.ServiceError as exc:
        _said(request, exc)
    return _back(request, decision, target)


@_mine
@require_POST
def stop_add(request, decision, pk):
    option = _option(request, decision, pk)
    form = StopForm(request.POST, prefix="stop")
    if not form.is_valid():
        return _option_page(
            request, decision, option, OptionForm(instance=option), form, status=422
        )
    c = form.cleaned_data
    try:
        decide.add_stop(
            request.user,
            option,
            c["place"],
            c.get("nights"),
            c.get("start_date"),
            c.get("end_date"),
            c.get("pinned"),
        )
    except services.ServiceError as exc:
        _said(request, exc)
    return redirect("travel:option_edit", decision.code, option.pk)


@_mine
@require_POST
def stop_action(request, decision, pk, stop, action):
    option = _option(request, decision, pk)
    found = OptionStop.objects.filter(option=option, pk=stop).select_related("place").first()
    if found is None:
        raise Http404
    try:
        if action in ("up", "down"):
            decide.move_stop(request.user, found, action)
        elif action == "remove":
            decide.remove_stop(request.user, found)
        elif action == "nights":
            nights = decide._int(request.POST.get("nights"))
            decide.update_stop(
                request.user,
                found,
                nights if nights and 0 < nights <= 366 else None,
                found.start_date,
                found.end_date,
                found.pinned,
            )
        else:
            raise Http404
    except services.ServiceError as exc:
        _said(request, exc)
    return redirect(_next(request, url("option_edit", decision.code, option.pk)))


@_mine
@require_POST
def rating_save(request, decision, pk):
    option = _option(request, decision, pk)
    try:
        priority = decide.get_priority(request.user, request.POST.get("priority"))
        decide.save_rating(
            request.user,
            option,
            priority,
            request.POST.get("rating", ""),
            request.POST.get("note", ""),
        )
    except services.ServiceError as exc:
        _said(request, exc)
    return _back(request, decision, option)


# --- Priorities (standing ones, and a decision's own) --------------------------


@login_required
@require_POST
def priority_add(request):
    user = request.user
    try:
        code = request.POST.get("decision")
        decision = decide.get_decision(user, code) if code else None
        labels = request.POST.getlist("label")
        for label in [x for x in labels if x.strip()]:
            decide.add_priority(
                user,
                label,
                request.POST.get("weight") or Weight.IMPORTANT,
                request.POST.get("note", ""),
                decision,
            )
    except services.NotFound as exc:
        raise Http404 from exc
    except services.ServiceError as exc:
        _said(request, exc)
    return redirect(_next(request, url("todo_details")))


@login_required
@require_POST
def priority_action(request, pk, action):
    user = request.user
    try:
        priority = decide.get_priority(user, pk)
        if action == "remove":
            decide.remove_priority(user, priority)
        elif action == "set":
            decide.set_priority(
                user, priority, request.POST.get("weight"), request.POST.get("note")
            )
        else:
            raise Http404
    except services.NotFound as exc:
        raise Http404 from exc
    except services.ServiceError as exc:
        _said(request, exc)
    return redirect(_next(request, url("todo_details")))


# --- History -------------------------------------------------------------------


def _version(request, decision, number):
    try:
        return decide.get_version(request.user, decision, number)
    except services.NotFound as exc:
        raise Http404 from exc


@_mine
def decision_history(request, decision):
    versions = list(decision.versions.all())
    shown, pager = paging.cut(request, versions)
    return render_page(
        request,
        "decide/History",
        {
            "decision": data.decision_head(decision),
            "history": [data.version_row(v) for v in shown],
            "latest": versions[0].number if versions else 0,
            "pager": pager,
        },
        title=_("History: %(title)s") % {"title": decision.title},
    )


@_mine
def decision_version(request, decision, number):
    version = _version(request, decision, number)
    latest = decision.versions.first()
    return render_page(
        request,
        "decide/Version",
        {
            "decision": data.decision_head(decision),
            "version": data.version_row(version),
            "snapshot": version.snapshot,
            "changes": decide.changes_since(version.snapshot, decide.snapshot(decision)),
            "latest": latest is not None and latest.pk == version.pk,
            "weights": data.WEIGHTS,
            "ratings": data.RATINGS,
        },
        title=_("Version %(number)s: %(title)s")
        % {"number": version.number, "title": decision.title},
    )


@_mine
@require_POST
def version_restore(request, decision, number):
    version = _version(request, decision, number)
    result = decide.restore(request.user, decision, version)
    text = _("Restored the version of %(date)s.") % {"date": short_date(version.created)}
    if result["kept_choice"]:
        text += " " + _("Your choice and the stays made from it were left as they are.")
    messages.success(request, text)
    return redirect("travel:decision_detail", decision.code)
