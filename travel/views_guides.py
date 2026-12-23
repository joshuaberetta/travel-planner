"""Guides: the shelf of the person's coming places with their travel style,
and the guide for one stay's place and season."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from . import guides
from .agent_rules import my_stays
from .pages import render_page, url


@login_required
def shelf(request):
    props = {
        "style": guides.style(request.user),
        "stays": [
            {**row, "url": url("stay_guide", row["code"])} for row in guides.shelf(request.user)
        ],
        "urls": {"details": url("todo_details"), "add": url("stay_create")},
    }
    return render_page(request, "guides/Guides", props, title=_("Guides"))


@login_required
@require_http_methods(["GET", "POST"])
def stay_guide(request, pk):
    """The guide for one of the person's own stays. POST asks for it to be
    written."""
    stay = my_stays(request.user).filter(code=pk).first()
    if stay is None:
        raise Http404
    here = url("stay_guide", stay.code)
    if request.method == "POST":
        try:
            guides.request(request.user, stay)
        except guides.GuideError as exc:
            messages.error(request, str(exc))
        return redirect(here)
    props = {
        **guides.for_stay(request.user, stay),
        "stay": {"label": stay.place.city or stay.place.name, "url": url("stay_detail", stay.code)},
        "urls": {"self": here, "shelf": url("guides"), "pricing": url("pricing")},
    }
    return render_page(request, "guides/Guide", props, title=_("Guide"))
