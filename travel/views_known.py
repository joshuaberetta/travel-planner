"""People I know, by place: private notes on where people are based, and
what to do about them on each trip. Only the owner ever sees any of this."""

from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_POST

from . import access, forms_json, known, mcp_bases, pagedata, services
from . import pagedata_people as data
from .forms import PlacePickerMixin
from .geocoding import get_or_create_place
from .models import Change, KnownPerson, KnownPlace, ReachOut, Stay
from .pages import render_page, url


class KnownPersonForm(forms.ModelForm):
    class Meta:
        model = KnownPerson
        fields = ["how_known", "reach_out", "tags", "last_met", "can_host", "lead_weeks", "muted"]
        widgets = {"last_met": forms.DateInput(attrs={"type": "date"})}
        labels = {"muted": _l("Mute them")}


class KnownPlaceForm(PlacePickerMixin, forms.Form):
    scope = forms.ChoiceField(
        label=_l("Counts for"), choices=KnownPlace.Scope.choices, initial=KnownPlace.Scope.CITY
    )
    note = forms.CharField(max_length=120, required=False)
    from_date = forms.DateField(
        label=_l("Based there from"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=_l("Leave blank if always."),
    )
    until_date = forms.DateField(
        label=_l("Until"),
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text=_l("Leave blank if still there."),
    )

    def clean(self):
        cleaned = super().clean()
        cleaned["place_data"] = self.clean_place(cleaned)
        start, end = cleaned.get("from_date"), cleaned.get("until_date")
        if start and end and end < start:
            self.add_error("until_date", _("This is before the day they moved there."))
        return cleaned


def _person(request, person_pk):
    """A person the user may keep notes on: their contact or someone they
    follow, never themselves."""
    return get_object_or_404(known.people(request.user), pk=person_pk)


@login_required
def known_edit(request, person_pk):
    person = _person(request, person_pk)
    record, _new = KnownPerson.objects.get_or_create(owner=request.user, person=person)
    form = KnownPersonForm(request.POST or None, instance=record, prefix="k")
    place_form = KnownPlaceForm(request.POST or None, prefix="kp")
    new = "new" in request.GET  # straight from adding the contact
    if request.method == "POST":
        if "add_place" in request.POST:
            if place_form.is_valid() and place_form.cleaned_data["place_data"]:
                added = KnownPlace.objects.create(
                    known=record,
                    place=get_or_create_place(place_form.cleaned_data["place_data"]),
                    scope=place_form.cleaned_data["scope"],
                    note=place_form.cleaned_data["note"],
                    from_date=place_form.cleaned_data["from_date"],
                    until_date=place_form.cleaned_data["until_date"],
                )
                mcp_bases.log(
                    request.user,
                    "web",
                    Change.Action.CREATE,
                    added,
                    None,
                    mcp_bases.base_dict(added),
                )
                messages.success(request, _("Place added."))
                if new:
                    return redirect("travel:person_detail", person.code)
                return redirect("travel:known_edit", person_pk=person.pk)
        elif form.is_valid():
            form.save()
            messages.success(request, _("Saved your notes on %(name)s.") % {"name": person.name})
            return redirect("travel:person_detail", person.code)
    adding = "add_place" in request.POST
    if request.method == "POST":
        # Only the form that was sent shows errors; the other starts afresh.
        if adding:
            form = KnownPersonForm(instance=record, prefix="k")
        else:
            place_form = KnownPlaceForm(prefix="kp")
    return render_page(
        request,
        "people/Known",
        {
            "person": pagedata.person(person),
            "form": forms_json.describe(form),
            "place_form": forms_json.describe(place_form),
            "places": [
                {
                    "id": kp.pk,
                    "label": data.known_place_label(kp),
                    "note": kp.note,
                    "dates": data.known_place_dates(kp),
                    "delete_url": url("known_place_delete", kp.pk),
                    "edit_url": url("known_place_edit", kp.pk),
                    "scope": kp.scope,
                    "from_date": kp.from_date.isoformat() if kp.from_date else "",
                    "until_date": kp.until_date.isoformat() if kp.until_date else "",
                }
                for kp in record.places.select_related("place")
            ],
            "back": url("person_detail", person.code),
            "new": new,
        },
        title=_("%(name)s: where they're based") % {"name": person.name},
        status=422 if request.method == "POST" else 200,
    )


class KnownPlaceEditForm(forms.ModelForm):
    """Change a base where it stands: its dates, note and reach. Another
    place is another base."""

    class Meta:
        model = KnownPlace
        fields = ["scope", "from_date", "until_date", "note"]
        labels = {"scope": _l("Counts for"), "note": _l("Note")}

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("from_date"), cleaned.get("until_date")
        if start and end and end < start:
            self.add_error("until_date", _("This is before the day they moved there."))
        return cleaned


@login_required
@require_POST
def known_place_edit(request, pk):
    kp = get_object_or_404(KnownPlace, pk=pk, known__owner=request.user)
    before = mcp_bases.base_dict(kp)
    form = KnownPlaceEditForm(request.POST, instance=kp)
    if form.is_valid():
        kp = form.save()
        mcp_bases.log(
            request.user, "web", Change.Action.UPDATE, kp, before, mcp_bases.base_dict(kp)
        )
        messages.success(request, _("Place saved."))
    else:
        # Said with the place and the field, since the form itself is folded away again.
        messages.error(
            request,
            _("%(place)s was not changed. %(why)s")
            % {
                "place": kp.place.city or kp.place.name,
                "why": " ".join(
                    f"{form.fields[name].label}: {' '.join(errors)}"
                    if name in form.fields
                    else " ".join(errors)
                    for name, errors in form.errors.items()
                ),
            },
        )
    return redirect("travel:known_edit", person_pk=kp.known.person_id)


@login_required
@require_POST
def known_place_delete(request, pk):
    kp = get_object_or_404(KnownPlace, pk=pk, known__owner=request.user)
    person_pk = kp.known.person_id
    mcp_bases.log(request.user, "web", Change.Action.DELETE, kp, mcp_bases.base_dict(kp))
    kp.delete()
    messages.success(request, _("Place removed."))
    return redirect("travel:known_edit", person_pk=person_pk)


@login_required
@require_POST
def reach_out_action(request, stay_pk, known_pk):
    stay = get_object_or_404(Stay, code=stay_pk, person__user=request.user)
    record = get_object_or_404(known.known_people(request.user), pk=known_pk)
    today = timezone.localdate()
    action = request.POST.get("action")
    if action == "skip":
        fields = {"status": ReachOut.Status.SKIPPED}
    elif action == "met":
        fields = {"status": ReachOut.Status.MET}
        record.last_met = today
        record.save(update_fields=["last_met"])
    elif action == "snooze":
        fields = {
            "status": ReachOut.Status.PENDING,
            "snooze_until": today + timedelta(days=7),
            "reminded_at": None,
        }
    elif action == "along":
        # They travel with the user: on the stay as a companion, so no reminder to reach out.
        person = access.visible_people(request.user).filter(pk=record.person_id).first()
        if person is None:
            raise Http404
        with_me = sorted({*stay.companions.values_list("pk", flat=True), person.pk})
        try:
            services.save_stay(request.user, {"companions": with_me}, stay, "web", "")
        except services.ServiceError as exc:
            messages.error(request, "; ".join(sum(exc.errors.values(), [])) or str(exc))
        else:
            messages.success(
                request,
                _("%(name)s is on this stay with you now.") % {"name": person.name},
            )
        fields = None
    elif action == "undo":
        fields = {"status": ReachOut.Status.PENDING, "snooze_until": None}
    else:
        raise Http404
    if fields is not None:
        ReachOut.objects.update_or_create(known=record, stay=stay, defaults=fields)
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect("travel:stay_detail", pk=stay.code)
