"""Sharing (E): groups of followers, the cap on unconfirmed stays, and a
preview of what one follower sees."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from . import access, sharing, signals
from .models import Audience, FollowLevel, Profile, ShareLevel


def _post(request):
    me = request.user
    action = request.POST.get("action")
    name = (request.POST.get("name") or "").strip()[:60]
    group = None
    if request.POST.get("group", "").isdigit():
        group = Audience.objects.filter(owner=me, pk=request.POST["group"]).first()
    try:
        with transaction.atomic():
            if action == "create" and name:
                Audience.objects.get_or_create(owner=me, name=name)
                messages.success(request, f"Made the group “{name}”. Now tick who's in it.")
            elif action == "rename" and group and name:
                group.name = name
                group.save(update_fields=["name"])
                messages.success(request, "Renamed.")
            elif action == "delete" and group:
                group.delete()
                messages.success(
                    request, f"Deleted “{group.name}”. Its levels on stays are gone too."
                )
            elif action == "members" and group:
                ids = [i for i in request.POST.getlist("members") if i.isdigit()]
                group.members.set(sharing.followers(me).filter(pk__in=ids))
                messages.success(request, f"Saved who's in “{group.name}”.")
            elif action == "rough":
                value = request.POST.get("rough_level", "")
                if value in Profile.RoughLevel.values:
                    me.profile.rough_level = value
                    me.profile.save(update_fields=["rough_level"])
                    messages.success(request, "Saved.")
            else:
                return
    except IntegrityError:
        messages.error(request, "You already have a group with that name.")
        return
    signals.resync_for(me.person)


@login_required
@require_http_methods(["GET", "POST"])
def sharing_view(request):
    me = request.user
    if request.method == "POST":
        _post(request)
        return redirect("travel:sharing")
    followers = list(sharing.followers(me))
    preview_for = None
    as_id = request.GET.get("as", "")
    if as_id.isdigit():
        preview_for = next((f for f in followers if f.pk == int(as_id)), None)
    groups = Audience.objects.filter(owner=me).prefetch_related("members")
    return render(
        request,
        "travel/sharing.html",
        {
            "groups": [(g, {m.pk for m in g.members.all()}) for g in groups],
            "followers": followers,
            "rough_levels": Profile.RoughLevel.choices,
            "rough_level": me.profile.rough_level,
            "preview_for": preview_for,
            "preview": sharing.preview(me, preview_for, timezone.localdate())
            if preview_for
            else None,
            "L": access.Level,
            "follow_levels": FollowLevel.choices,
            "share_levels": ShareLevel.choices,
        },
    )
