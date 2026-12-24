"""Been there, with other people: the places you've travelled together,
what friends know about the places they've been, and where friends are
right now. Rules are in travel.together, travel.tips and travel.now."""

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods

from . import countries, forms_json, history, notes, notify, now, starred, tips
from . import together as together_service
from .forms import PlacePickerMixin
from .geocoding import get_or_create_place
from .models import Profile
from .models_social import TipRequest
from .pages import render_page, url
from .views_history import OFF_MAP, _who, _world
from .views_people import link_url


@login_required
def together(request):
    return render_page(
        request,
        "history/Together",
        {
            **together_service.together(request.user),
            "names": {c.code: c.name for c in countries.ALL.values()},
            "urls": {"stays": url("stay_list"), "trips": url("trips")},
        },
        title=_("Travelled together"),
    )


# --- Friends: where they've been, tips and questions ---------------------------


def _ask(request):
    asked = get_user_model().objects.filter(username=request.POST.get("username", "")).first()
    if asked is None:
        raise tips.TipError(
            _("You can only ask people about places on a list they share with you.")
        )
    req = tips.ask(
        request.user,
        asked,
        request.POST.get("country", ""),
        request.POST.get("message", ""),
        request.POST.get("city", ""),
    )
    notify.tip_asked(req)
    messages.success(
        request,
        _("Asked %(name)s. Their answer will show up here.") % {"name": asked.person.name},
    )


def _tip(request):
    pk = request.POST.get("request", "")
    req = tips.get_request(request.user, int(pk)) if pk.isdigit() else None
    tip = tips.add_tip(
        request.user,
        country=request.POST.get("country", ""),
        title=request.POST.get("title", ""),
        body=request.POST.get("body", ""),
        kind=request.POST.get("kind", ""),
        city=request.POST.get("city", ""),
        link=request.POST.get("link", ""),
        request=req,
    )
    if req is not None:
        notify.tip_answered(tip)
        messages.success(request, _("Sent to %(name)s.") % {"name": req.asker.person.name})
    else:
        messages.success(request, _("Tip saved."))


def _decline(request):
    pk = request.POST.get("request", "")
    if pk.isdigit():
        tips.decline(request.user, int(pk))


def _withdraw(request):
    pk = request.POST.get("request", "")
    if pk.isdigit():
        tips.withdraw(request.user, int(pk))


def _tip_save(request):
    pk = request.POST.get("id", "")
    if pk.isdigit():
        made = starred.save_from(request.user, starred.from_friend(request.user, int(pk)))[1]
        messages.success(
            request, _("Saved to your starred places.") if made else _("You have it already.")
        )


def _tip_delete(request):
    pk = request.POST.get("id", "")
    if pk.isdigit():
        tips.delete_tip(request.user, int(pk))


FRIEND_ACTIONS = {
    "ask": _ask,
    "tip": _tip,
    "decline": _decline,
    "withdraw": _withdraw,
    "tip_delete": _tip_delete,
    "tip_save": _tip_save,
}


def _question(r: TipRequest, other) -> dict:
    return {
        "id": r.pk,
        "who": _who(other),
        "country": r.country,
        "country_name": countries.name(r.country),
        "city": r.city,
        "message": r.message,
        "status": r.status,
        "date": r.created.date().isoformat(),
    }


@login_required
@require_http_methods(["GET", "POST"])
def friends(request):
    user = request.user
    if request.method == "POST":
        action = FRIEND_ACTIONS.get(request.POST.get("do", ""))
        if action is None:
            raise Http404
        try:
            action(request)
        except tips.TipError as exc:
            messages.error(request, str(exc))
        return redirect("travel:history_friends")
    been = tips.friends_been(user)
    world = _world()
    have = starred.mine(user)
    return render_page(
        request,
        "history/Friends",
        {
            "countries": world["countries"],
            "off_map": OFF_MAP,
            "mine": sorted(history.codes_of(user)),
            "sharing": history.shares(user),
            "friends": [
                {
                    **_who(row["user"]),
                    "codes": sorted(row["codes"]),
                    "cities": [{"name": c["name"], "country": c["country"]} for c in row["cities"]],
                    "compare": url("history_compare", row["user"].username),
                }
                for row in been
            ],
            "quiet": history.waiting(user),
            "tips": [tips.tip_dict(t, user, have) for t in tips.visible(user)],
            "kinds": [[k, str(label)] for k, label in tips.KINDS.items()],
            "inbox": [_question(r, r.asker) for r in tips.inbox(user)],
            "sent": [_question(r, r.asked) for r in tips.sent(user)[:50]],
            "urls": {"history": url("history"), "people": url("people")},
        },
        title=_("Where friends have been"),
    )


# --- Right now ---------------------------------------------------------------


class CityForm(PlacePickerMixin, forms.Form):
    prefix = "now"

    def clean(self):
        cleaned = super().clean()
        self.place_data = self.clean_place(cleaned)
        return cleaned


def _days(request) -> int:
    value = request.POST.get("days", "")
    return int(value) if value.isdigit() else now.DEFAULT_DAYS


def _now_off(request):
    now.turn_off(request.user)
    messages.success(request, _("Nobody sees where you are now."))


def _now_plans(request):
    now.from_plans(request.user, request.POST.get("note"))
    messages.success(request, _("Your city now follows your plans."))


def _now_city(request):
    form = CityForm(request.POST)
    if not form.is_valid() or not form.place_data:
        return form
    place = get_or_create_place(form.place_data)
    now.set_city(request.user, place, _days(request), request.POST.get("note", ""))
    messages.success(request, _("Showing %(city)s.") % {"city": place.city or place.name})
    return None


def _now_locate(request):
    place = now.locate(request.POST.get("lat"), request.POST.get("lng"))
    now.set_city(request.user, place, _days(request), request.POST.get("note", ""))
    messages.success(
        request,
        _("Showing %(city)s. Only the city is kept.") % {"city": place.city or place.name},
    )


def _note_add(request):
    person = notes.add(request.user, request.POST.get("name"), request.POST.get("email"))
    if notify.note_ask(person):
        messages.success(
            request,
            _("Asked %(name)s. They get your notes once they say yes.") % {"name": person.name},
        )
    else:
        messages.warning(
            request,
            _("Added %(name)s, but the email asking them couldn't be sent.")
            % {"name": person.name},
        )


def _note_remove(request):
    person = notes.remove(request.user, request.POST.get("person"))
    messages.success(request, _("%(name)s no longer gets your notes.") % {"name": person.name})


def _note_arrived(request):
    note = notes.send_arrived(request.user, request.POST.get("city", ""))
    messages.success(
        request,
        ngettext("Told %(count)s person.", "Told %(count)s people.", note.sent_to)
        % {"count": note.sent_to},
    )


def _note_switch(field: str, on, off):
    def action(request):
        value = request.POST.get("on") == "1"
        Profile.objects.filter(user=request.user).update(**{field: value})
        messages.success(request, on if value else off)

    return action


NOW_ACTIONS = {
    "off": _now_off,
    "plans": _now_plans,
    "city": _now_city,
    "locate": _now_locate,
    "note_add": _note_add,
    "note_remove": _note_remove,
    "note_arrived": _note_arrived,
    "note_auto": _note_switch(
        "departure_notes",
        _l("A note goes out when a journey you've booked is due to leave."),
        _l("No note goes out by itself."),
    ),
    "friend_country": _note_switch(
        "friend_country_emails",
        _l("You'll get an email when someone you follow reaches another country."),
        _l("No emails when someone you follow reaches another country."),
    ),
    "friend_near": _note_switch(
        "friend_near_emails",
        _l("You'll get an email when someone you follow is in your country, or near."),
        _l("No emails when someone you follow is near."),
    ),
    "note_before": _note_switch(
        "day_before_email",
        _l("You'll get an email the day before a trip."),
        _l("No email the day before a trip."),
    ),
}


def _notes(user) -> dict:
    profile = user.profile
    return {
        "people": [
            {"id": p.pk, "name": p.name, "email": p.email, "status": p.status}
            for p in notes.people(user)
        ],
        "most": notes.MOST,
        "auto": profile.departure_notes,
        "before": profile.day_before_email,
        "city": notes.arrival_city(user),
        "recent": [
            {"text": n.text, "at": n.sent_at.isoformat(), "to": n.sent_to, "kind": n.kind}
            for n in notes.recent(user)
        ],
    }


@login_required
@require_http_methods(["GET", "POST"])
def right_now(request):
    user = request.user
    form = None
    if request.method == "POST":
        action = NOW_ACTIONS.get(request.POST.get("do", ""))
        if action is None:
            raise Http404
        try:
            form = action(request)
        except (now.NowError, notes.NoteError) as exc:
            messages.error(request, str(exc))
        if form is None:
            return redirect("travel:history_now")
    row = now.setting(user)
    return render_page(
        request,
        "history/Now",
        {
            "me": {**_who(user), "mode": row.mode, "note": row.note, "spot": now.mine(user)},
            "audience": now.audience(user),
            "friends": now.friends(user),
            "notes": _notes(user),
            "days": {"default": now.DEFAULT_DAYS, "max": now.MAX_DAYS},
            "city_form": forms_json.describe(form or CityForm()),
            "has_home": bool(user.profile.home_base_id),
            "link": link_url(user),
            "tell_me": {
                "country": user.profile.friend_country_emails,
                "near": user.profile.friend_near_emails,
            },
            "urls": {
                "people": url("people"),
                "profile": "/profile/",
                "link": url("follow_link_set"),
            },
        },
        title=_("Where friends are now"),
        status=422 if form is not None else 200,
    )


@require_http_methods(["GET", "POST"])
def travel_notes_answer(request, token):
    """From the link in a note or in the question before the first one: say
    yes, or stop. No sign-in; the signed token is the authorisation, and it
    can do nothing else."""
    person = notes.from_token(token)
    if person is None:
        raise Http404
    if request.method == "POST":
        notes.answer(person, request.POST.get("do") == "yes")
    return render_page(
        request,
        "account/TravelNotes",
        {
            "name": notify.display_name(person.owner),
            "to_name": person.name,
            "status": person.status,
            "answered": request.method == "POST",
        },
        title=_("Travel-day notes"),
    )
