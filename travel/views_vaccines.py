"""The traveller's vaccinations (travel/vaccines.py). While they are off, every
address here is one that doesn't exist.

What a page says after saving never names a vaccine: those messages wait in the
session, which is stored as it is."""

from functools import wraps

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import forms_json, vaccine_checks, vaccines
from .dates import short_date
from .forms import DATE_WIDGET
from .pages import render_page, url


def private(view):
    """Signed in, with a key that fits, and kept by no browser or proxy."""

    @wraps(view)
    def inner(request, *args, **kwargs):
        # An error is emailed to whoever runs the site, with what was posted. Not this.
        request.sensitive_post_parameters = "__ALL__"
        if vaccines.readable():
            response = view(request, *args, **kwargs)
        else:
            response = render_page(
                request,
                "todo/Vaccinations",
                {"locked": True, "vaccines": [], "trips": [], "new": ""},
                title=_("Vaccinations"),
                status=503,
            )
        response["Cache-Control"] = "private, no-store"
        return response

    signed_in = login_required(inner)

    @wraps(view)
    def outer(request, *args, **kwargs):
        if not vaccines.is_on():
            raise Http404
        return signed_in(request, *args, **kwargs)

    return outer


class DoseForm(forms.Form):
    vaccine = forms.ChoiceField(label=_l("Vaccine"))
    name = forms.CharField(required=False, max_length=80, label=_l("Which one"))
    date = forms.DateField(label=_l("Date given"), widget=DATE_WIDGET)
    dose = forms.IntegerField(required=False, min_value=1, max_value=20, label=_l("Dose number"))
    of = forms.IntegerField(required=False, min_value=1, max_value=20, label=_l("Out of how many"))
    until = forms.DateField(
        required=False,
        label=_l("Valid until, or next dose due"),
        help_text=_l("From your card or your clinic. Leave it empty if there is none."),
        widget=DATE_WIDGET,
    )
    certificate = forms.BooleanField(required=False, label=_l("I have the certificate"))
    note = forms.CharField(
        required=False,
        max_length=300,
        label=_l("Note"),
        help_text=_l("No certificate or ID numbers."),
        widget=forms.Textarea(attrs={"rows": 2}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        listed = sorted(((k, str(v)) for k, v in vaccines.VACCINES.items()), key=lambda c: c[1])
        self.fields["vaccine"].choices = [
            ("", _("Pick one")),
            *listed,
            (vaccines.OTHER, _("Another one")),
        ]


def _dose_row(d) -> dict:
    return {
        "code": d.code,
        "date": short_date(d.date),
        "number": _("Dose %(dose)s of %(of)s") % {"dose": d.dose, "of": d.of}
        if d.dose and d.of
        else _("Dose %(dose)s") % {"dose": d.dose}
        if d.dose
        else "",
        "until": short_date(d.until) if d.until else "",
        "certificate": d.certificate,
        "note": d.note,
        "url": url("vaccine_edit", d.code),
    }


def _trip(t) -> dict:
    return {
        "country": t["country"],
        "dates": t["dates"],
        "url": url("stay_detail", t["visit"].stays[0].code),
        "checked": short_date(timezone.localdate(t["checked"])) if t["checked"] else "",
        "needs": [{k: v for k, v in n.items() if k != "sources"} for n in t["needs"]],
        # Each page once, whichever vaccine it is about.
        "sources": list({s["url"]: s for n in [*t["needs"], t] for s in n["sources"]}.values()),
    }


@private
@require_GET
def vaccines_page(request):
    return render_page(
        request,
        "todo/Vaccinations",
        {
            "locked": False,
            "new": url("vaccine_new"),
            "vaccines": [
                {
                    "name": v.label,
                    "state": v.state,
                    "says": v.says,
                    "certificate": v.last.certificate,
                    "doses": [_dose_row(d) for d in v.doses],
                    "next": url("vaccine_new") + f"?after={v.last.code}",
                }
                for v in vaccines.record(request.user)
            ],
            "trips": [_trip(t) for t in vaccine_checks.trips(request.user)],
        },
        title=_("Vaccinations"),
    )


def _form_page(request, form, heading, code=""):
    if request.method == "POST" and form.is_valid():
        try:
            vaccines.save(request.user, form.cleaned_data, code)
        except vaccines.VaccineError as exc:
            for field, problems in (exc.errors or {"__all__": [str(exc)]}).items():
                form.add_error(None if field == "__all__" else field, problems)
        else:
            messages.success(request, _("Saved."))
            return redirect("travel:vaccines")
    return render_page(
        request,
        "todo/Vaccination",
        {
            "heading": heading,
            "form": forms_json.describe(form),
            "back": url("vaccines"),
            "delete": url("vaccine_delete", code) if code else "",
        },
        title=heading,
        status=422 if form.is_bound else 200,
    )


@private
@require_http_methods(["GET", "POST"])
def dose_new(request):
    """A dose, or the next one after an earlier dose of the same vaccine."""
    initial = {}
    if after := request.GET.get("after"):
        try:
            last = vaccines.get(request.user, after)
        except vaccines.VaccineError:
            raise Http404 from None
        initial = {"vaccine": last.vaccine, "name": last.name, "of": last.of}
        if last.dose and not last.finished:
            initial["dose"] = last.dose + 1
        elif last.finished:
            initial.pop("of")
    return _form_page(request, DoseForm(request.POST or None, initial=initial), _("Add a dose"))


@private
@require_http_methods(["GET", "POST"])
def dose_edit(request, pk):
    try:
        d = vaccines.get(request.user, pk)
    except vaccines.VaccineError:
        raise Http404 from None
    initial = {
        name: getattr(d, name)
        for name in ("vaccine", "name", "date", "dose", "of", "until", "certificate", "note")
    }
    return _form_page(
        request, DoseForm(request.POST or None, initial=initial), _("Change a dose"), pk
    )


@private
@require_POST
def dose_delete(request, pk):
    try:
        vaccines.remove(request.user, pk)
    except vaccines.VaccineError:
        raise Http404 from None
    messages.success(request, _("Deleted."))
    return redirect("travel:vaccines")
