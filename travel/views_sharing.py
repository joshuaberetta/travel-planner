"""Sharing (E): groups of followers, the cap on unconfirmed stays, and a
preview of what one follower sees."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from . import pagedata, sharing, signals
from . import pagedata_people as data
from .models import Audience, Profile
from .pages import render_page, url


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
                messages.success(
                    request, _("Made the group “%(name)s”. Now tick who's in it.") % {"name": name}
                )
            elif action == "rename" and group and name:
                group.name = name
                group.save(update_fields=["name"])
                messages.success(request, _("Renamed."))
            elif action == "delete" and group:
                group.delete()
                messages.success(
                    request,
                    _("Deleted “%(name)s”. Its levels on stays are gone too.")
                    % {"name": group.name},
                )
            elif action == "members" and group:
                ids = [i for i in request.POST.getlist("members") if i.isdigit()]
                group.members.set(sharing.followers(me).filter(pk__in=ids))
                messages.success(request, _("Saved who's in “%(name)s”.") % {"name": group.name})
            elif action == "rough":
                value = request.POST.get("rough_level", "")
                if value in Profile.RoughLevel.values:
                    me.profile.rough_level = value
                    me.profile.save(update_fields=["rough_level"])
                    messages.success(request, _("Saved."))
            else:
                return
    except IntegrityError:
        messages.error(request, _("You already have a group with that name."))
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
    today = timezone.localdate()
    preview_for = None
    as_id = request.GET.get("as", "")
    if as_id.isdigit():
        preview_for = next((f for f in followers if f.pk == int(as_id)), None)
    groups = Audience.objects.filter(owner=me).prefetch_related("members")
    preview = None
    if preview_for:
        preview = {
            "id": preview_for.pk,
            "name": preview_for.follower.person.name,
            "rows": [data.preview_row(r) for r in sharing.preview(me, preview_for, today)],
        }
    return render_page(
        request,
        "people/Sharing",
        {
            "groups": [
                {"id": g.pk, "name": g.name, "members": [m.pk for m in g.members.all()]}
                for g in groups
            ],
            "followers": [
                {"id": f.pk, "person": pagedata.person(f.follower.person), "level": f.level_name}
                for f in followers
            ],
            "rough_levels": [list(c) for c in Profile.RoughLevel.choices],
            "rough_level": me.profile.rough_level,
            "preview": preview,
            "people_url": url("people"),
        },
        title=_("Sharing"),
    )
