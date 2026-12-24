"""Travel history: the page of where you've been, and the side-by-side with
a friend. Rules and numbers are in travel.service."""

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods

from . import countries, forms_json
from . import history as service
from . import leaderboard as boards
from .forms import PlacePickerMixin
from .geocoding import get_or_create_place
from .language import comma
from .pages import render_page, url

# Places too small for the map's outlines, or drawn as part of another
# country: shown as a dot at (lng, lat).
OFF_MAP = {
    "BQ": (-68.3, 12.2),
    "GF": (-53.1, 4.0),
    "GI": (-5.35, 36.14),
    "GP": (-61.55, 16.25),
    "MQ": (-61.0, 14.65),
    "RE": (55.5, -21.1),
    "SJ": (16.0, 78.0),
    "TK": (-171.8, -9.2),
    "TV": (179.2, -8.5),
    "YT": (45.15, -12.8),
}


class CityForm(PlacePickerMixin, forms.Form):
    prefix = "city"

    def clean(self):
        cleaned = super().clean()
        self.place_data = self.clean_place(cleaned)
        return cleaned


def _world(also=()) -> dict:
    """The list to tick. `also` are codes no longer offered that someone
    still has: "United Kingdom" from before it was counted as four."""
    return {
        "countries": [
            {
                "code": c.code,
                "name": countries.name(c.code),
                "continent": c.continent,
                "sovereign": c.sovereign,
            }
            for c in sorted(countries.ALL.values(), key=lambda c: countries.sort_key(c.code))
            if countries.listed(c.code) or c.code in also
        ],
        "split": countries.SPLIT,
        "continents": [[k, v] for k, v in countries.CONTINENTS.items()],
        "off_map": OFF_MAP,
    }


def _who(user) -> dict:
    return {"name": user.person.name, "username": user.username, "colour": user.person.colour}


def _set(request):
    added, removed = service.set_countries(request.user, request.POST.getlist("codes"))
    said = []
    if added:
        said.append(ngettext("%(count)s added", "%(count)s added", added) % {"count": added})
    if removed:
        said.append(
            ngettext("%(count)s removed", "%(count)s removed", removed) % {"count": removed}
        )
    messages.success(
        request,
        (_("Saved: %(names)s.") % {"names": comma(said)}) if said else _("Nothing changed."),
    )


def _describe(request):
    year = request.POST.get("year", "").strip()
    if year and not year.isdigit():
        raise service.HistoryError(_("Give the year as a number, like 2019."))
    service.describe(
        request.user,
        request.POST.get("code", ""),
        status=request.POST.get("status") or None,
        year=int(year) if year else 0,
        note=request.POST.get("note", ""),
    )


def _remove(request):
    service.remove(request.user, request.POST.get("code", ""))


def _import(request):
    found, unknown = service.import_text(request.user, request.POST.get("text", ""))
    if found:
        messages.success(
            request,
            ngettext("Added %(count)s place.", "Added %(count)s places.", len(set(found)))
            % {"count": len(set(found))},
        )
    if unknown:
        messages.warning(request, _("Not recognised: %(names)s.") % {"names": comma(unknown)})
    if not found and not unknown:
        messages.info(request, _("Paste a list of countries first."))


def _city_add(request):
    form = CityForm(request.POST)
    if not form.is_valid() or not form.place_data:
        return form
    place = get_or_create_place(form.place_data)
    service.add_city(request.user, place)
    messages.success(request, _("Added %(city)s.") % {"city": place.city or place.name})
    return None


def _city_remove(request):
    pk = request.POST.get("id", "")
    if pk.isdigit():
        service.remove_city(request.user, int(pk))


def _sharing(request):
    on = request.POST.get("on") == "1"
    service.set_sharing(request.user, on)
    messages.success(
        request,
        _("People you let follow you can now see where you've been.")
        if on
        else _("Where you've been is private again."),
    )


ACTIONS = {
    "set": _set,
    "describe": _describe,
    "remove": _remove,
    "import": _import,
    "city_add": _city_add,
    "city_remove": _city_remove,
    "sharing": _sharing,
}


@login_required
@require_http_methods(["GET", "POST"])
def history(request):
    user = request.user
    city_form = None
    if request.method == "POST":
        action = ACTIONS.get(request.POST.get("do", ""))
        if action is None:
            raise Http404
        try:
            city_form = action(request)
        except service.HistoryError as exc:
            messages.error(request, str(exc))
        if city_form is None:
            return redirect("travel:history")
    been = service.countries_of(user)
    props = {
        **_world(also=been),
        "been": {
            code: {
                "status": b.status,
                "year": b.year,
                "note": b.note,
                "added": b.added,
                "from_plans": b.from_plans,
                "cities": b.cities,
            }
            for code, b in been.items()
        },
        "cities": service.cities_of(user),
        "stats": service.stats(been),
        "sharing": service.shares(user),
        "friends": [
            {
                **_who(row["user"]),
                **{k: v for k, v in row.items() if k != "user"},
                "url": url("history_compare", row["user"].username),
            }
            for row in service.friends(user)
        ],
        "quiet": service.waiting(user),
        "city_form": forms_json.describe(city_form or CityForm()),
        "urls": {"people": url("people")},
    }
    return render_page(
        request,
        "history/History",
        props,
        title=_("Where you've been"),
        status=422 if city_form is not None else 200,
    )


@login_required
def history_compare(request, username):
    other = get_user_model().objects.filter(username=username).select_related("person").first()
    if other is None or other.pk == request.user.pk or not service.can_see(request.user, other):
        raise Http404  # the same answer for nobody, yourself and someone who doesn't share
    mine, theirs = service.codes_of(request.user), service.codes_of(other)
    return render_page(
        request,
        "history/Compare",
        {
            **_world(also=mine | theirs),
            "me": _who(request.user),
            "them": _who(other),
            "compare": service.compare(mine, theirs),
            "mine": service.stats(mine),
            "theirs": service.stats(theirs),
            "back": url("history"),
        },
        title=_("You and %(name)s") % {"name": other.person.name},
    )


@login_required
def leaderboard(request):
    """How much of the world the person has covered, beside the people who
    share their history with them and, as a position only, everyone else."""
    found = boards.board(request.user)
    been = service.countries_of(request.user)
    props = {
        **found,
        "people": [{**_who(row.pop("user")), **row} for row in found["people"]],
        "been": {code: b.status for code, b in been.items()},
        "off_map": OFF_MAP,
        "sharing": service.shares(request.user),
        "quiet": service.waiting(request.user),
        "urls": {"history": url("history"), "people": url("people")},
    }
    return render_page(request, "history/Leaderboard", props, title=_("Leaderboard"))
