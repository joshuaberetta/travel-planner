"""The overlaps page: where you and people you follow cross paths."""

from collections import OrderedDict
from urllib.parse import quote

from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt

from . import access, known, notify, overlaps, pagedata, present
from . import pagedata_people as data
from .dates import format_dates
from .models import Overlap, Profile, Visibility
from .pages import render_page, url


def _mailto(user, overlap, their_label):
    subject = _("We're both near %(place)s, %(dates)s") % {
        "place": their_label,
        "dates": format_dates(overlap.start_date, overlap.end_date),
    }
    return f"mailto:{user.email}?subject={quote(subject)}"


def _known_trips(user):
    """[(stay, [Match])] for upcoming stays with people the user knows."""
    by_stay = known.upcoming(user)
    stays = {m.stay.pk: m.stay for ms in by_stay.values() for m in ms}
    return [(stays[pk], by_stay[pk]) for pk in sorted(by_stay, key=lambda pk: stays[pk].start_date)]


@login_required
def overlap_list(request):
    me = request.user
    overlaps.sync(me)
    levels = access.grants(me)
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
    their_grants: dict = {}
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
            together.append(data.together_row(o))
            continue
        person = theirs.person
        entry = friends.setdefault(person.pk, {"person": pagedata.person(person), "overlaps": []})
        row = data.overlap_row(o)
        if person.user_id:
            # Whether they see it too: not if the user's own stay is theirs alone.
            if person.user_id not in their_grants:
                their_grants[person.user_id] = access.grants(person.user)
            sees = access.level_for(person.user, o.my_stay, their_grants[person.user_id])
            if not sees or sees < access.Level.LOCATION:
                row["unseen"] = {
                    Visibility.PRIVATE: "private",
                    Visibility.PEOPLE: "people",
                }.get(o.my_stay.visibility, "level")
        entry["overlaps"].append(row)
        if "reach_out" not in entry and person.user is None:
            # A contact has no account: how to reach them is in the user's own notes.
            note = known.known_people(me).filter(person=person).first()
            entry["reach_out"] = note.reach_out if note else ""
            entry["mailto"] = ""
            entry["contact"] = True
        elif "reach_out" not in entry:
            prof = person.user.profile
            entry["reach_out"] = prof.reach_out
            entry["mailto"] = (
                _mailto(person.user, o, present.place_label(theirs.place))
                if prof.share_email and person.user.email
                else ""
            )
    me.profile.overlaps_seen_at = timezone.now()
    me.profile.save(update_fields=["overlaps_seen_at"])
    return render_page(
        request,
        "Overlaps",
        {
            "friends": list(friends.values()),
            "together": together,
            "known_trips": [
                data.known_trip(stay, matches, known.ACTIONS) for stay, matches in _known_trips(me)
            ],
            "urls": {
                "timeline": url("timeline") + "?overlapping=on",
                "profile": url("profile"),
                "people": url("people"),
            },
        },
        title=_("Overlaps"),
    )


@csrf_exempt  # one-click unsubscribe (RFC 8058) posts from the mail client
def unsubscribe(request, token):
    """Turn off overlap emails from a link in one. The signed token is the
    authorisation; it can only switch emails off."""
    found = notify.read_unsubscribe_token(token)
    if found is None:
        raise Http404
    user_id, kind = found
    user = get_user_model().objects.filter(pk=user_id).select_related("profile").first()
    if user is None:
        raise Http404
    done = False
    if request.method == "POST":
        if kind == "reach_out":
            Profile.objects.filter(user=user).update(reach_out_weeks=0)
        elif kind == "agent":
            Profile.objects.filter(user=user).update(agent_emails=Profile.AgentEmails.OFF)
        elif kind == "before":
            Profile.objects.filter(user=user).update(day_before_email=False)
        elif kind == "start":
            Profile.objects.filter(user=user).update(getting_started_emails=False)
        elif kind == "friends":
            Profile.objects.filter(user=user).update(
                friend_country_emails=False, friend_near_emails=False
            )
        else:
            Profile.objects.filter(user=user).update(overlap_emails=Profile.OverlapEmails.OFF)
        done = True
    what = {
        "reach_out": _("reach-out reminders"),
        "agent": _("emails about your to-do list"),
        "before": _("the email the day before a trip"),
        "friends": _("emails about where the people you follow are"),
        "start": _("the getting-started emails"),
    }.get(kind, _("emails about overlaps"))
    return render_page(
        request, "account/Unsubscribe", {"done": done, "what": what}, title=_("Unsubscribe")
    )
