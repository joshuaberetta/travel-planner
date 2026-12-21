"""The overlaps page: where you and people you follow cross paths."""

from collections import OrderedDict
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import access, notify, overlaps, present
from .dates import format_dates
from .models import Overlap, Profile


def _mailto(user, overlap, their_label):
    subject = f"We're both near {their_label}, {format_dates(overlap.start_date, overlap.end_date)}"
    return f"mailto:{user.email}?subject={quote(subject)}"


@login_required
def overlap_list(request):
    me = request.user
    overlaps.sync(me)
    levels = access.followed_levels(me)
    rows = (
        Overlap.objects.filter(viewer=me)
        .select_related(
            "my_stay__place",
            "their_stay__place",
            "their_stay__person__user__profile",
        )
        .order_by("start_date")
    )
    seen = me.profile.overlaps_seen_at
    friends: OrderedDict = OrderedDict()
    together = []
    for o in rows:
        theirs = o.their_stay
        level = access.level_for(me, theirs, levels)
        if level < access.Level.LOCATION:  # changed since the last sync
            continue
        o.level = level
        o.their_label = (
            theirs.label if level >= access.Level.DETAILS else present.place_label(theirs.place)
        )
        o.is_new = seen is None or o.changed > seen
        if o.together:
            together.append(o)
            continue
        person = theirs.person
        entry = friends.setdefault(person.pk, {"person": person, "overlaps": []})
        entry["overlaps"].append(o)
        if "reach_out" not in entry:
            prof = person.user.profile
            entry["reach_out"] = prof.reach_out
            entry["mailto"] = (
                _mailto(person.user, o, present.place_label(theirs.place))
                if prof.share_email and person.user.email
                else ""
            )
    me.profile.overlaps_seen_at = timezone.now()
    me.profile.save(update_fields=["overlaps_seen_at"])
    return render(
        request,
        "travel/overlaps.html",
        {"friends": list(friends.values()), "together": together, "L": access.Level},
    )


@csrf_exempt  # one-click unsubscribe (RFC 8058) posts from the mail client
def unsubscribe(request, token):
    """Turn off overlap emails from a link in one. The signed token is the
    authorisation; it can only switch emails off."""
    user_id = notify.user_id_from_unsubscribe_token(token)
    if user_id is None:
        raise Http404
    user = get_user_model().objects.filter(pk=user_id).select_related("profile").first()
    if user is None:
        raise Http404
    done = False
    if request.method == "POST":
        Profile.objects.filter(user=user).update(overlap_emails=Profile.OverlapEmails.OFF)
        done = True
    return render(request, "travel/unsubscribe.html", {"done": done})
