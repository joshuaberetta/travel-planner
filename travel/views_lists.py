"""Shared lists of adventures. The rules are in travel/lists.py."""

from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods

from . import billing, bucket, group, lists, notify, services
from .models_bucket import Adventure
from .pages import render_page, url

SIZE_NAMES = dict(Adventure.Size.choices)


def _who(user) -> dict:
    return {"name": user.person.name, "username": user.username, "colour": user.person.colour}


def _list(request, code, mine=False):
    try:
        return (lists.get_mine if mine else lists.get)(request.user, code)
    except services.NotFound as exc:
        raise Http404 from exc


def _row(shared_list, user) -> dict:
    return {
        "code": shared_list.code,
        "name": shared_list.name,
        "note": shared_list.note,
        "own": shared_list.owner_id == user.pk,
        "owner": _who(shared_list.owner),
        "people": len(lists.member_ids(shared_list) - bucket.blocked_ids(user)),
        "ideas": len(lists.ideas(shared_list, user)),
        "url": url("adventure_list", shared_list.code),
    }


def idea_row(idea, user, own_list: bool) -> dict:
    trip = lists.trip_for(idea, user)
    voters = lists.voters(idea, user)
    return {
        "id": idea.pk,
        "title": idea.title,
        "where": idea.where,
        "months": idea.month_list,
        "days": idea.days,
        "days_max": idea.days_max,
        "size": idea.size,
        "link": idea.link,
        "note": idea.note,
        "by": _who(idea.added_by),
        "mine": idea.added_by_id == user.pk,
        "can_remove": own_list or idea.added_by_id == user.pk,
        "votes": len(voters),
        "voted": any(v.pk == user.pk for v in voters),
        "voters": [v.person.name for v in voters],
        "comments": [
            {
                "id": c.pk,
                "by": _who(c.user),
                "text": c.text,
                "can_remove": own_list or c.user_id == user.pk,
            }
            for c in lists.comments(idea, user)
        ],
        "became_trip": bool(idea.trip_id),
        "trip": {"title": trip.title, "url": url("group_trip", trip.code)} if trip else None,
        "invitation": url("group_join", token)
        if (token := lists.trip_invitation(idea, user))
        else "",
        "askable": [] if idea.trip_id else [_who(u) for u in lists.askable(user, idea)],
    }


@login_required
@require_http_methods(["GET", "POST"])
def adventure_lists(request):
    user = request.user
    if request.method == "POST":
        do = request.POST.get("do", "")
        try:
            if do == "create":
                made = lists.create(
                    user, request.POST.get("name", ""), request.POST.get("note", "")
                )
                return redirect("travel:adventure_list", made.code)
            if do in ("accept", "decline") and request.POST.get("list", "").isdigit():
                joined = lists.answer(user, int(request.POST["list"]), do == "accept")
                if joined is not None:
                    return redirect("travel:adventure_list", joined.code)
                return redirect("travel:adventure_lists")
            raise Http404
        except services.NotFound as exc:
            raise Http404 from exc
        except lists.ListError as exc:
            messages.error(request, str(exc))
        return redirect("travel:adventure_lists")
    return render_page(
        request,
        "bucket/Lists",
        {
            "lists": [_row(s, user) for s in lists.mine(user)],
            "invitations": [
                {
                    "id": m.shared_list_id,
                    "name": m.shared_list.name,
                    "by": (m.invited_by or m.shared_list.owner).person.name,
                }
                for m in lists.invitations(user)
            ],
            "urls": {"adventures": url("bucket"), "people": url("people")},
        },
        title=_("Shared lists"),
    )


def _idea(request, shared_list):
    pk = request.POST.get("idea", "")
    if not pk.isdigit():
        raise Http404
    idea = lists.get_idea(request.user, int(pk))
    if idea.shared_list_id != shared_list.pk:
        raise Http404
    return idea


def _typed(post) -> dict:
    """An idea's fields as the form sent them."""
    return {
        "title": post.get("title", ""),
        "where": post.get("where", ""),
        "months": post.getlist("months"),
        "days": post.get("days", ""),
        "days_max": post.get("days_max", ""),
        "size": post.get("size", ""),
        "link": post.get("link", ""),
        "note": post.get("note", ""),
    }


def _act(request, shared_list, do: str):
    """One change to a list. Returns a response to go to instead of the list."""
    user, post = request.user, request.POST
    if do == "rename":
        lists.rename(user, shared_list, post.get("name", ""), post.get("note", ""))
    elif do == "delete":
        lists.delete(user, shared_list)
        messages.info(request, _("Deleted the list “%(name)s”.") % {"name": shared_list.name})
        return redirect("travel:adventure_lists")
    elif do == "invite":
        target = get_user_model().objects.filter(username=post.get("username", "")).first()
        if target is None:
            raise lists.ListError(_("You can't invite that person."))
        notify.list_invited(lists.invite(user, shared_list, target))
        messages.success(request, _("Asked %(name)s.") % {"name": target.person.name})
    elif do == "remove_person":
        if post.get("person", "").isdigit():
            lists.remove_person(user, shared_list, int(post["person"]))
    elif do == "leave":
        lists.leave(user, shared_list)
        messages.info(request, _("You left “%(name)s”.") % {"name": shared_list.name})
        return redirect("travel:adventure_lists")
    elif do == "link":
        lists.share_link(user, shared_list)
    elif do == "unlink":
        lists.stop_link(user, shared_list)
        messages.info(request, _("The link is off. Nobody new can join with it."))
    elif do == "add":
        lists.add_idea(user, shared_list, _typed(post))
    elif do == "edit":
        lists.change_idea(user, _idea(request, shared_list), _typed(post))
    elif do == "add_mine":
        adventure = Adventure.objects.filter(owner=user, code=post.get("adventure", "")).first()
        if adventure is None:
            raise Http404
        lists.add_adventure(user, shared_list, adventure, post.get("note", ""))
    elif do == "remove_idea":
        lists.remove_idea(user, _idea(request, shared_list))
    elif do in ("vote", "unvote"):
        lists.vote(user, _idea(request, shared_list), do == "vote")
    elif do == "comment":
        lists.comment(user, _idea(request, shared_list), post.get("text", ""))
    elif do == "remove_comment":
        if post.get("comment", "").isdigit():
            lists.remove_comment(user, _idea(request, shared_list), int(post["comment"]))
    elif do == "plan":
        trip, asked, left_out = lists.plan(
            user, _idea(request, shared_list), post.getlist("username")
        )
        said = _("Made the group trip “%(trip)s”.") % {"trip": trip.title}
        if asked:
            said += " " + ngettext(
                "%(count)s person was invited to it.",
                "%(count)s people were invited to it.",
                len(asked),
            ) % {"count": len(asked)}
        messages.success(request, said)
        return redirect("travel:group_trip", trip.code)
    else:
        raise Http404
    return None


def _show(request, shared_list, draft=None, status=200):
    """The list's page. `draft` is an idea that was refused: what was typed,
    which one it was, and what was wrong with it."""
    user = request.user
    own = shared_list.owner_id == user.pk
    return render_page(
        request,
        "bucket/SharedList",
        {
            "list": {
                **_row(shared_list, user),
                "link": notify.site_url(
                    reverse("travel:adventure_list_join", args=[shared_list.share_token])
                )
                if own and shared_list.share_token
                else "",
            },
            "people": [
                {**_who(p["user"]), "id": p["user"].pk, "status": p["status"]}
                for p in lists.people(shared_list, user)
            ],
            "invitable": [_who(u) for u in lists.invitable(user, shared_list)] if own else [],
            "ideas": [idea_row(i, user, own) for i in lists.ideas(shared_list, user)],
            "addable": [
                {"code": a.code, "title": a.title} for a in lists.addable(user, shared_list)
            ],
            "sizes": [{"key": k, "name": str(v)} for k, v in Adventure.Size.choices],
            "draft": draft,
            "group_trips": billing.has_feature(user, "group_trips"),
            "urls": {
                "back": url("adventure_lists"),
                "people": url("people"),
                "pricing": url("pricing"),
            },
        },
        title=shared_list.name,
        status=status,
    )


@login_required
@require_http_methods(["GET", "POST"])
def adventure_list(request, code):
    shared_list = _list(request, code)
    if request.method == "POST":
        try:
            response = _act(request, shared_list, request.POST.get("do", ""))
            if response is not None:
                return response
        except services.NotFound as exc:
            raise Http404 from exc
        except (lists.ListError, group.GroupError, services.ServiceError) as exc:
            do = request.POST.get("do", "")
            if do in ("add", "edit") and isinstance(exc, lists.ListError):
                # Back with what was typed, and the reason beside its field.
                typed = _typed(request.POST)
                draft = {
                    **typed,
                    "months": [int(m) for m in typed["months"] if m.isdigit()],
                    "idea": int(request.POST["idea"]) if do == "edit" else None,
                    "error": str(exc),
                    "field": exc.field,
                }
                return _show(request, shared_list, draft, status=422)
            messages.error(request, str(exc))
        return redirect("travel:adventure_list", shared_list.code)
    return _show(request, shared_list)


@require_http_methods(["GET", "POST"])
def adventure_list_join(request, token):
    """A list's invite link, as sent in a chat: its name, whose it is, and a
    way onto it. Joining needs an account, and someone without one comes back
    here once they have made it."""
    here = reverse("travel:adventure_list_join", args=[token])
    user = request.user
    guest = not user.is_authenticated
    shared_list = lists.link_for(None if guest else user, token)
    if shared_list is None:
        return render_page(
            request, "bucket/ListJoin", {"invitation": None}, title=_("Invitation"), status=404
        )
    if guest:
        request.session[lists.SESSION_KEY] = token
        if request.method == "POST":
            return redirect_to_login(here)
    elif lists.is_on(user, shared_list):
        request.session.pop(lists.SESSION_KEY, None)
        return redirect("travel:adventure_list", shared_list.code)
    elif request.method == "POST":
        request.session.pop(lists.SESSION_KEY, None)
        if request.POST.get("answer") != "accept":
            return redirect("travel:adventure_lists")
        try:
            row = lists.join_by_link(user, shared_list)
        except services.NotFound as exc:
            raise Http404 from exc
        except lists.ListError as exc:
            messages.error(request, str(exc))
            return redirect("travel:adventure_lists")
        if row is not None:
            notify.list_joined(row)
        return redirect("travel:adventure_list", shared_list.code)
    return render_page(
        request,
        "bucket/ListJoin",
        {
            "invitation": {"name": shared_list.name, "by": shared_list.owner.person.name},
            "guest": {
                "signup": f"{reverse('account_signup')}?{urlencode({'next': here})}",
                "login": f"{reverse('account_login')}?{urlencode({'next': here})}",
                "can_sign_up": settings.SIGNUP_MODE != "closed",
            }
            if guest
            else None,
        },
        title=_("Join: %(title)s") % {"title": shared_list.name},
    )
