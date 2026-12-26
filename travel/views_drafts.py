"""The drafts inbox: stays and events proposed from outside sources."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from . import drafts, paging, services
from .pagedata_people import draft_row
from .pages import render_page


@login_required
def draft_list(request):
    shown, pager = paging.cut(request, drafts.pending(request.user), size=30)
    rows = [draft_row(drafts.as_dict(d)) for d in shown]
    return render_page(request, "Drafts", {"drafts": rows, "pager": pager}, title=_("Drafts"))


def _get(request, pk):
    try:
        return drafts.get_pending(request.user, pk)
    except services.NotFound as exc:
        raise Http404 from exc


@login_required
@require_POST
def draft_confirm(request, pk):
    draft = _get(request, pk)
    chosen = request.POST.get("match_id", "")
    if chosen.isdigit():
        # One of the saved items the draft said it might be: theirs to change, or nothing.
        try:
            services.get_editable(request.user, services.LOGGED[draft.kind], int(chosen))
        except services.NotFound as exc:
            raise Http404 from exc
        draft.match_id, draft.match_reason = int(chosen), "chosen"
        draft.save(update_fields=["match_id", "match_reason"])
    try:
        obj = drafts.confirm(
            request.user, draft, as_new=request.POST.get("as_new") == "1", channel="web"
        )
    except services.ServiceError as e:
        problems = "; ".join(m for msgs in e.errors.values() for m in msgs)
        messages.error(request, _("Couldn't save it: %(problems)s") % {"problems": problems})
        return redirect("travel:drafts")
    messages.success(request, _("Saved “%(obj)s”.") % {"obj": obj})
    return redirect("travel:drafts")


@login_required
@require_POST
def draft_discard(request, pk):
    drafts.discard(request.user, _get(request, pk))
    messages.success(request, _("Draft discarded."))
    return redirect("travel:drafts")
