"""Group trips (H): the pages and actions. What anyone may see or do is
decided in travel/group.py; these views only ask it and show the answer.

Someone who isn't on a trip gets "not found", as if it didn't exist. Someone
on it who tries what their role doesn't allow gets 403.
"""

from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from . import (
    billing,
    codes,
    forms_json,
    group,
    group_assistant,
    pagedata_detail,
    pagedata_group,
    pots,
    services,
    trips,
)
from .forms_group import IdeaForm, InviteForm, MeForm, MessageForm, StartForm, StopForm, TaskForm
from .models import Booking, Stay, TripAsk, TripProposal
from .models_group import TripIdea, TripMember, TripMessage, TripStop, TripTask
from .pages import render_page, url
from .views import _next


def _trip(request, code):
    try:
        if not codes.is_code(code):  # links use codes, never numbers
            raise services.NotFound(_("No such trip."))
        return group.get_trip(request.user, code)
    except services.NotFound as exc:
        raise Http404 from exc


def _one(model, trip, pk, **extra):
    """An item of this trip by id, or 404: ids from other trips never match."""
    try:
        return model.objects.get(pk=int(pk), trip=trip, **extra)
    except (model.DoesNotExist, TypeError, ValueError) as exc:
        raise Http404 from exc


def _page(request, trip, bound=None):
    return render_page(
        request,
        "group/Trip",
        pagedata_group.page(request, trip, bound),
        title=trip.title,
        status=422 if bound else 200,
    )


# --- Actions posted to the trip page -----------------------------------------
# Each takes (request, trip) and returns the tab to show next, or a bound
# form that didn't pass as {name: form}.


def _stop_add(request, trip):
    form = StopForm(request.POST, trip=trip)
    if not group.can_edit_route(request.user, trip):
        raise group.Denied
    if not form.is_valid():
        return {"stop": form}
    group.save_stop(request.user, form)
    return "route"


def _stop(request, trip):
    return _one(TripStop, trip, request.POST.get("id"))


def _stop_delete(request, trip):
    group.delete_stop(request.user, _stop(request, trip))
    return "route"


def _stop_move(request, trip):
    group.move_stop(request.user, _stop(request, trip), request.POST.get("direction", ""))
    return "route"


def _stop_going(request, trip):
    group.set_going(request.user, _stop(request, trip), request.POST.get("going") == "1")
    return "route"


def _stop_link(request, trip):
    stop = _stop(request, trip)
    stay_id = request.POST.get("stay")
    stay = None
    if stay_id:
        try:
            stay = Stay.objects.get(pk=int(stay_id), person__user=request.user)
        except (Stay.DoesNotExist, ValueError) as exc:
            raise Http404 from exc
    group.link_stay(request.user, stop, stay)
    return "route"


def _stop_stay(request, trip):
    stay = group.stay_from_stop(request.user, _stop(request, trip))
    messages.success(
        request,
        _("Added “%(label)s” to your own plan. Only you see it for now.") % {"label": stay.label},
    )
    return "route"


def _task_add(request, trip):
    form = TaskForm(request.POST, trip=trip)
    if not group.can_post(request.user, trip):
        raise group.Denied
    if not form.is_valid():
        return {"task": form}
    group.save_task(request.user, form)
    return "tasks"


def _task(request, trip):
    return _one(TripTask, trip, request.POST.get("id"))


def _task_done(request, trip):
    group.toggle_task(request.user, _task(request, trip), request.POST.get("done") != "0")
    return "tasks"


def _task_delete(request, trip):
    group.delete_task(request.user, _task(request, trip))
    return "tasks"


def _idea_add(request, trip):
    form = IdeaForm(request.POST, trip=trip)
    if not group.can_post(request.user, trip):
        raise group.Denied
    if not form.is_valid():
        return {"idea": form}
    group.save_idea(request.user, form)
    return "ideas"


def _idea(request, trip):
    return _one(TripIdea, trip, request.POST.get("id"))


def _idea_vote(request, trip):
    group.vote(request.user, _idea(request, trip), request.POST.get("on") != "0")
    return "ideas"


def _idea_accept(request, trip):
    stop = group.accept_idea(request.user, _idea(request, trip))
    messages.success(
        request,
        _("%(city)s is on the route. Give it dates.")
        % {"city": stop.place.city or stop.place.name},
    )
    return "route"


def _idea_drop(request, trip):
    group.drop_idea(request.user, _idea(request, trip))
    return "ideas"


def _idea_reopen(request, trip):
    group.reopen_idea(request.user, _idea(request, trip))
    return "ideas"


def _message(request, trip):
    return _one(TripMessage, trip, request.POST.get("id"))


def _post(request, trip):
    form = MessageForm(request.POST)
    if not group.can_post(request.user, trip):
        raise group.Denied
    if not form.is_valid():
        return {"msg": form}
    parent = None
    if form.cleaned_data["parent"]:
        parent = _one(TripMessage, trip, form.cleaned_data["parent"])
    message = group.post(request.user, trip, form.cleaned_data["body"], parent)
    group.mark_seen(request.user, trip)
    if group_assistant.called(message.body):
        try:
            group_assistant.ask(request.user, trip, message)
        except group.GroupError as exc:
            # The message is posted all the same; only they are told why
            # no answer is coming.
            messages.info(request, str(exc))
    return "feed"


def _proposal(request, trip):
    found = TripProposal.objects.filter(ask__trip=trip, pk=request.POST.get("id") or 0).first()
    if found is None:
        raise Http404
    return found


def _proposal_approve(request, trip):
    group_assistant.decide(request.user, _proposal(request, trip), True)
    return "feed"


def _proposal_decline(request, trip):
    group_assistant.decide(request.user, _proposal(request, trip), False)
    return "feed"


def _assistant_undo(request, trip):
    asked = TripAsk.objects.filter(trip=trip, pk=request.POST.get("id") or 0).first()
    if asked is None:
        raise Http404
    try:
        index = int(request.POST.get("n", ""))
    except ValueError:
        raise Http404 from None
    group_assistant.undo(request.user, asked, index)
    return "feed"


def _assistant_switch(request, trip):
    group_assistant.set_on(request.user, trip, request.POST.get("on") == "1")
    return "feed"


def _assistant_agree(request, trip):
    group_assistant.set_agreed(request.user, trip, request.POST.get("on") == "1")
    return "feed"


def _message_delete(request, trip):
    group.delete_message(request.user, _message(request, trip))
    return "feed"


def _message_report(request, trip):
    group.report(request.user, _message(request, trip), request.POST.get("reason", ""))
    messages.success(request, _("Reported. We'll look at it. You can also block the person."))
    return "feed"


def _member(request, trip, **extra):
    return _one(TripMember, trip, request.POST.get("id"), **extra)


def _block(request, trip):
    """Block (or unblock) someone on this trip: a member by id, or the writer
    of a message, who may have left since."""
    if request.POST.get("message"):
        other = _one(TripMessage, trip, request.POST.get("message")).author
        if other is None:
            raise Http404
    else:
        other = _member(request, trip, user__isnull=False).user
    if request.POST.get("on") == "0":
        group.unblock(request.user, other)
    else:
        group.block(request.user, other)
        messages.success(
            request, _("Blocked. You won't see what they write, and they aren't told.")
        )
    return "feed"


def _mute(request, trip):
    group.set_muted(request.user, trip, request.POST.get("on") != "0")
    return "feed"


def _booking(request, trip):
    try:
        return Booking.objects.get(pk=int(request.POST.get("id")), owner=request.user)
    except (Booking.DoesNotExist, TypeError, ValueError) as exc:
        raise Http404 from exc


def _booking_share(request, trip):
    group.share_booking(request.user, trip, _booking(request, trip), request.POST.getlist("for"))
    return "bookings"


def _booking_unshare(request, trip):
    group.unshare_booking(request.user, trip, _booking(request, trip))
    return "bookings"


def _member_remove(request, trip):
    group.remove(request.user, trip, _member(request, trip))
    return "people"


def _member_role(request, trip):
    group.set_role(request.user, trip, _member(request, trip), request.POST.get("role", ""))
    return "people"


def _member_link(request, trip):
    role = request.POST.get("role") or "member"
    group.invite_link(request.user, trip, role)
    messages.success(request, _("Link made. Copy it below and send it yourself; it works once."))
    return "people"


def _member_cancel(request, trip):
    group.cancel_invitation(request.user, _member(request, trip))
    return "people"


def _hand_over(request, trip):
    member = _member(request, trip)
    group.hand_over(request.user, trip, member)
    messages.success(
        request,
        _("%(name)s organises “%(trip)s” now.") % {"name": member.user.person.name, "trip": trip},
    )
    return "people"


ACTIONS = {
    "stop_add": _stop_add,
    "stop_delete": _stop_delete,
    "stop_move": _stop_move,
    "stop_going": _stop_going,
    "stop_link": _stop_link,
    "stop_stay": _stop_stay,
    "task_add": _task_add,
    "task_done": _task_done,
    "task_delete": _task_delete,
    "idea_add": _idea_add,
    "idea_vote": _idea_vote,
    "idea_accept": _idea_accept,
    "idea_drop": _idea_drop,
    "idea_reopen": _idea_reopen,
    "post": _post,
    "proposal_approve": _proposal_approve,
    "proposal_decline": _proposal_decline,
    "assistant_undo": _assistant_undo,
    "assistant_switch": _assistant_switch,
    "assistant_agree": _assistant_agree,
    "message_delete": _message_delete,
    "message_report": _message_report,
    "block": _block,
    "mute": _mute,
    "booking_share": _booking_share,
    "booking_unshare": _booking_unshare,
    "member_remove": _member_remove,
    "member_role": _member_role,
    "member_cancel": _member_cancel,
    "member_link": _member_link,
    "hand_over": _hand_over,
}


IN_FEED = ("post", "proposal_", "assistant_", "message_")  # actions of the Feed tab


def _run(request, fn, *args):
    """Run an action. Returns its result, or None after showing why not."""
    try:
        return fn(request, *args)
    except group.Denied as exc:
        raise PermissionDenied(str(exc)) from exc
    except group.GroupError as exc:
        messages.error(request, str(exc))
    except services.ServiceError as exc:
        problems = "; ".join(m for msgs in exc.errors.values() for m in msgs) or str(exc)
        messages.error(request, problems)
    return None


@login_required
@require_http_methods(["GET", "POST"])
def group_trip(request, code):
    trip = _trip(request, code)
    here = url("group_trip", trip.code)
    if trip.pot and request.method == "GET":
        return redirect(url("group_costs", trip.code))
    if request.method == "GET":
        if request.GET.get("tab") == "feed":
            group.mark_seen(request.user, trip)
        return _page(request, trip)
    do = request.POST.get("do", "")
    if do == "leave":
        if _run(request, lambda r: group.leave(r.user, trip) or True):
            messages.success(request, _("You left “%(trip)s”.") % {"trip": trip})
            return redirect("travel:trips")
        return redirect(url("group_people", trip.code))
    if do == "stop_sharing":
        was_pot = trip.pot
        if _run(request, lambda r: group.stop_sharing(r.user, trip) or True):
            if was_pot:
                # A pot has no trip page to go back to: back to Money, and said plainly.
                messages.success(
                    request,
                    _("The pot “%(trip)s” has ended. Nobody else can open it.") % {"trip": trip},
                )
                return redirect("travel:money")
            messages.success(
                request, _("“%(trip)s” is private again. Nobody else can open it.") % {"trip": trip}
            )
            return redirect("travel:trip_detail", trip.code)
        return redirect(url("group_people", trip.code))
    action = ACTIONS.get(do)
    if action is None:
        raise Http404
    result = _run(request, action, trip)
    if isinstance(result, dict):
        return _page(request, trip, result)
    if result == "people":
        return redirect(url("group_people", trip.code))
    if result is None and do.startswith(IN_FEED):
        result = "feed"  # refused: stay where the button was
    fallback = f"{here}?tab={result}" if result else here
    return redirect(_next(request, fallback))


@login_required
@require_http_methods(["GET", "POST"])
def group_people(request, code):
    """Who is on the trip. The organiser invites and manages from here."""
    trip = _trip(request, code)
    user = request.user
    manage = group.can_manage(user, trip)
    form = InviteForm(request.POST or None, user=user, trip=trip) if manage else None
    if request.method == "POST":
        if not manage:
            raise PermissionDenied
        if form.is_valid():
            role = form.cleaned_data["role"]

            def invite(r):
                if form.target is not None:
                    return group.invite_user(user, trip, form.target, role)
                return group.invite_email(user, trip, form.cleaned_data["email"], role)

            member = _run(request, invite)
            if member is not None:
                who = member.user.person.name if member.user_id else member.email
                messages.success(
                    request, _("Invited %(who)s. They'll get an email with a link.") % {"who": who}
                )
            return redirect(url("group_people", trip.code))
    return render_page(
        request,
        "group/People",
        pagedata_group.people_page(request, trip, form),
        title=_("People on %(trip)s") % {"trip": trip},
        status=422 if form is not None and form.is_bound else 200,
    )


def _cannot_change(request, page: str):
    """An edit link opened by someone on the trip who may only read the item:
    the item's own page, saying who can change it."""
    if request.method == "POST":
        raise PermissionDenied
    messages.info(request, _("Only whoever added it, or an organiser, can change this."))
    return redirect(page)


def _item_form(request, trip, form, heading, kind, item, save):
    here = url(f"group_{kind}", trip.code, item.pk)
    if request.method == "POST" and form.is_valid():
        if _run(request, lambda r: save(r.user, form)) is not None:
            return redirect(here)
    return render_page(
        request,
        "group/ItemForm",
        {
            "heading": heading,
            "kind": kind,
            "form": forms_json.describe(form),
            "cancel": here,
            "delete": {
                "to": url("group_trip", trip.code),
                "do": f"{kind}_delete",
                "id": item.pk,
                "ask": str(pagedata_detail.REMOVE[kind]),
            },
        },
        title=heading,
        status=422 if form.is_bound else 200,
    )


@login_required
@require_http_methods(["GET", "POST"])
def stop_edit(request, code, pk):
    trip = _trip(request, code)
    stop = _one(TripStop, trip, pk)
    stop.trip = trip
    if not group.can_change_stop(request.user, stop):
        return _cannot_change(request, url("group_stop", trip.code, stop.pk))
    form = StopForm(request.POST or None, instance=stop, trip=trip)
    return _item_form(
        request,
        trip,
        form,
        _("Edit the stop %(name)s") % {"name": stop.place.name},
        "stop",
        stop,
        group.save_stop,
    )


@login_required
@require_http_methods(["GET", "POST"])
def task_edit(request, code, pk):
    trip = _trip(request, code)
    task = _one(TripTask, trip, pk)
    task.trip = trip
    if not group.can_change_task(request.user, task):
        return _cannot_change(request, url("group_task", trip.code, task.pk))
    form = TaskForm(request.POST or None, instance=task, trip=trip)
    return _item_form(request, trip, form, _("Edit the task"), "task", task, group.save_task)


@login_required
@require_http_methods(["GET", "POST"])
def me(request, code):
    """My own part of the trip: dates, budget, emails."""
    trip = _trip(request, code)
    member = group.membership(request.user, trip)
    form = MeForm(request.POST or None, instance=member)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Saved."))
        return redirect(url("group_trip", trip.code))
    return render_page(
        request,
        "group/Me",
        {
            "trip": {"title": trip.title, "url": url("group_trip", trip.code)},
            "form": forms_json.describe(form),
            "role_label": member.get_role_display(),
            "travels": member.role != TripMember.Role.VIEWER,
            "assistant": trip.assistant_on and group_assistant.available(trip),
        },
        title=_("Your part of %(trip)s") % {"trip": trip},
        status=422 if form.is_bound else 200,
    )


@login_required
@require_http_methods(["GET", "POST"])
def start(request, code):
    """The step before a trip becomes a group trip: exactly what members
    will see, and what they won't."""
    try:
        trip = trips.get_trip(request.user, code)
    except services.NotFound as exc:
        raise Http404 from exc
    if trip.shared:
        return redirect("travel:group_trip", trip.code)
    allowed = billing.has_feature(request.user, "group_trips")
    form = StartForm(request.POST or None)
    if request.method == "POST":
        if not allowed:
            messages.info(request, _("Plus includes starting group trips."))
            return redirect("travel:pricing")
        if form.is_valid():
            group.start(request.user, trip, form.cleaned_data["copy_stays"])
            messages.success(request, _("This is a group trip now. Invite the others."))
            return redirect("travel:group_people", trip.code)
    stays = Stay.objects.filter(trip=trip, person__user=request.user).select_related("place")
    return render_page(
        request,
        "group/Start",
        {
            "trip": {"title": trip.title, "url": url("trip_detail", trip.code)},
            "sees": group.MEMBERS_SEE,
            "never": group.MEMBERS_NEVER_SEE,
            "stays": [s.place.city or s.place.name for s in stays.order_by("start_date")],
            "has_notes": bool(trip.notes),
            "allowed": allowed,
            "max": group.MAX_MEMBERS,
            "form": forms_json.describe(form),
        },
        title=_("Share %(trip)s") % {"trip": trip},
        status=422 if form.is_bound else 200,
    )


@require_http_methods(["GET", "POST"])
def join(request, token):
    """An invitation's link. Shows only the trip's title and who invited,
    until the person accepts. Someone without an account can open it too:
    it is their way in, and they come back here once signed up."""
    here = reverse("travel:group_join", args=[token])
    guest = not request.user.is_authenticated
    if guest:
        member = group.open_invitation(token)
        if member is None:
            # It may be one made for an account: sign in to find out.
            return redirect_to_login(here)
        request.session[group.SESSION_KEY] = token
        if request.method == "POST":
            return redirect_to_login(here)
    else:
        member = group.find_invitation(request.user, token)
    if member is None:
        return render_page(
            request, "group/Join", {"invitation": None}, title=_("Invitation"), status=404
        )
    trip = member.trip
    if request.method == "POST":
        request.session.pop(group.SESSION_KEY, None)
        if request.POST.get("answer") == "decline":
            group.decline(request.user, member)
            messages.info(request, _("Declined the invitation to “%(trip)s”.") % {"trip": trip})
            return redirect("travel:trips")
        try:
            joined = group.accept(request.user, member)
        except group.GroupError as exc:
            messages.error(request, str(exc))
            return redirect("travel:trips")
        if request.POST.get("assistant_ok") == "1":
            group_assistant.set_agreed(request.user, joined.trip, True)
        messages.success(
            request,
            (_("You're in “%(trip)s”.") if trip.pot else _("You're on “%(trip)s”."))
            % {"trip": trip},
        )
        return redirect("travel:group_trip", trip.code)
    return render_page(
        request,
        "group/Join",
        {
            "invitation": {
                "trip": trip.title,
                "by": member.invited_by.person.name if member.invited_by_id else "",
                "role": member.role,
                "role_label": member.get_role_display(),
                "members": group.joined(trip).count(),
                "sees": pots.MEMBERS_SEE if trip.pot else group.MEMBERS_SEE,
                "pot": trip.pot,
                "assistant": (
                    not trip.pot and trip.assistant_on and group_assistant.available(trip)
                ),
            },
            "guest": {
                "signup": f"{reverse('account_signup')}?{urlencode({'next': here})}",
                "login": f"{reverse('account_login')}?{urlencode({'next': here})}",
                "can_sign_up": settings.SIGNUP_MODE != "closed",
            }
            if guest
            else None,
        },
        title=_("Join %(trip)s") % {"trip": trip},
    )
