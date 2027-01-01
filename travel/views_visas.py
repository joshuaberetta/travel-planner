"""The visas a traveller holds and the days they have left
(travel/held_visas.py). While they are off, every address here is one that
doesn't exist.

What a page says after saving never names a visa: those messages wait in the
session, which is stored as it is."""

from django import forms
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import countries, forms_json, held_visas, views_private, visa, visa_checks
from .dates import format_dates, short_date
from .forms import DATE_WIDGET
from .pages import render_page, url


def _locked(request):
    return render_page(
        request,
        "todo/Visas",
        {"locked": True, "visas": [], "trips": [], "days": [], "new": ""},
        title=_("Visas"),
        status=503,
    )


private = views_private.private(held_visas, _locked)


class VisaForm(forms.Form):
    person = forms.ChoiceField(required=False, label=_l("Whose it is"))
    area = forms.ChoiceField(label=_l("Country or area"))
    type = forms.ChoiceField(label=_l("Type"), choices=list(held_visas.TYPES.items()))
    passport = forms.ChoiceField(
        required=False, label=_l("In the passport of"), help_text=_l("The country only.")
    )
    start = forms.DateField(label=_l("Valid from"), widget=DATE_WIDGET)
    end = forms.DateField(label=_l("Valid until"), widget=DATE_WIDGET)
    entries = forms.ChoiceField(label=_l("Entries"), choices=list(held_visas.ENTRIES.items()))
    days = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=3650,
        label=_l("Days allowed for each visit"),
        help_text=_l("As on the visa. Leave it empty if it doesn't say."),
    )
    note = forms.CharField(
        required=False,
        max_length=held_visas.NOTE,
        label=_l("Note"),
        help_text=_l("No passport, visa or application numbers."),
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        people = visa.travellers(user)
        self.fields["person"].choices = [
            (str(p.pk), _("You") if p.user_id == user.pk else p.name) for p in people
        ]
        if len(people) == 1:
            del self.fields["person"]
        listed = [(c, countries.name(c)) for c in held_visas.country_codes()]
        area = (held_visas.SCHENGEN, held_visas.area_name(held_visas.SCHENGEN))
        self.fields["area"].choices = [("", _("Pick one")), area, *listed]
        self.fields["passport"].choices = [("", _("Not said")), *listed]


def _limit(x) -> dict:
    return {
        "where": held_visas.where(x.visit),
        "dates": format_dates(x.visit.start, x.visit.end),
        "url": url("stay_detail", x.visit.stays[0].code),
        "last": short_date(x.last) if x.last else "",
        "says": x.says,
        "over": x.over,
        "known": x.known,
        "left": x.spare,
    }


def _days(user, row) -> dict:
    you = row.person.user_id == user.pk
    return {
        "name": _("You") if you else row.person.name,
        "you": you,
        "limits": [_limit(x) for x in row.limits],
        "free": row.free,
        "no_passport": row.no_passport,
        "edit": url("todo_details") if you else url("contact_edit", row.person.pk),
        "unchecked": list(dict.fromkeys(held_visas.where(v) for v in row.unchecked)),
        "no_days": list(dict.fromkeys(held_visas.where(v) for v in row.no_days)),
        "by_source": [
            {"where": where, "days": days}
            for where, days in dict.fromkeys((held_visas.where(v), n) for v, n in row.by_source)
        ],
    }


@private
@require_GET
def visas_page(request):
    user, today = request.user, timezone.localdate()
    return render_page(
        request,
        "todo/Visas",
        {
            "locked": False,
            "new": url("visa_new"),
            "visas": [
                held_visas.visa_row(user, v, today) | {"url": url("visa_edit", v.code)}
                for v in held_visas.record(user, today)
            ],
            "trips": [
                visa_checks.row(user, t, today) | {"url": url("stay_detail", t.visit.stays[0].code)}
                for t in visa_checks.trips(user, today)
            ],
            "days": [_days(user, row) for row in held_visas.days_left(user)],
        },
        title=_("Visas"),
    )


def _form_page(request, form, heading, code=""):
    if request.method == "POST" and form.is_valid():
        try:
            held_visas.save(request.user, form.cleaned_data, code)
        except held_visas.HeldVisaError as exc:
            for field, problems in (exc.errors or {"__all__": [str(exc)]}).items():
                form.add_error(field if field in form.fields else None, problems)
        else:
            messages.success(request, _("Saved."))
            return redirect("travel:visas")
    return render_page(
        request,
        "todo/Visa",
        {
            "heading": heading,
            "form": forms_json.describe(form),
            "back": url("visas"),
            "delete": url("visa_delete", code) if code else "",
            # A new one: whose passport it is in follows whose visa it is.
            "passports": {} if code else _passports(request.user),
        },
        title=heading,
        status=422 if form.is_bound else 200,
    )


def _passports(user) -> dict[str, str]:
    """{traveller: the country of their passport, where they have just one}."""
    out = {}
    for who in visa.travellers(user):
        held = visa.nationalities(user, who)
        out[str(who.pk)] = held[0] if len(held) == 1 else ""
    return out


@private
@require_http_methods(["GET", "POST"])
def visa_new(request):
    held = request.user.profile.nationality_codes
    initial = {
        "person": str(request.user.person.pk),
        "passport": held[0] if len(held) == 1 else "",
        "entries": "single",
    }
    form = VisaForm(request.user, request.POST or None, initial=initial)
    return _form_page(request, form, _("Add a visa"))


@private
@require_http_methods(["GET", "POST"])
def visa_edit(request, pk):
    try:
        v = held_visas.get(request.user, pk)
    except held_visas.HeldVisaError:
        raise Http404 from None
    names = ("area", "type", "passport", "start", "end", "entries", "days", "note")
    initial = {name: getattr(v, name) for name in names} | {"person": str(v.person.pk)}
    form = VisaForm(request.user, request.POST or None, initial=initial)
    return _form_page(request, form, _("Change a visa"), pk)


@private
@require_POST
def visa_delete(request, pk):
    try:
        held_visas.remove(request.user, pk)
    except held_visas.HeldVisaError:
        raise Http404 from None
    messages.success(request, _("Deleted."))
    return redirect("travel:visas")
