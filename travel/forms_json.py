"""Describe a Django form for the browser, so React can draw it
(frontend/src/app/components/Form.tsx) while validation stays here."""

from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop as noop

# Labels Django works out from a model's field names ("start_date"), listed so
# they are translated. tests/test_language.py checks that none is missing.
LABELS = [
    noop("Booking"),
    noop("Category"),
    noop("Companions"),
    noop("Cost"),
    noop("Currency"),
    noop("Date"),
    noop("Description"),
    noop("End date"),
    noop("Home airports"),
    noop("Interests"),
    noop("Kind"),
    noop("Legs"),
    noop("Link"),
    noop("Nationalities"),
    noop("Notes"),
    noop("Paid by"),
    noop("Passport expiry"),
    noop("Person"),
    noop("Provider"),
    noop("Source"),
    noop("Split with"),
    noop("Start date"),
    noop("Status"),
    noop("Stay"),
    noop("Title"),
    noop("Travel style"),
    noop("Travellers"),
    noop("Trip"),
    noop("Visibility"),
]

TYPES = [
    (forms.HiddenInput, "hidden"),
    (forms.CheckboxSelectMultiple, "checkboxes"),
    (forms.RadioSelect, "radio"),
    (forms.SelectMultiple, "multiselect"),
    (forms.Select, "select"),
    (forms.CheckboxInput, "checkbox"),
    (forms.Textarea, "textarea"),
    (forms.DateTimeInput, "datetime"),
    (forms.TimeInput, "time"),
    (forms.DateInput, "date"),
    (forms.NumberInput, "number"),
    (forms.EmailInput, "email"),
    (forms.URLInput, "url"),
    (forms.PasswordInput, "password"),
]
INPUT_TYPES = {
    "color": "colour",
    "date": "date",
    "datetime-local": "datetime",
    "time": "time",
    "search": "text",
}


# Every form field that holds a currency code, whichever form it is on.
PEOPLE = {"Person", "User", "TripMember"}
CURRENCY_FIELDS = {"currency", "home_currency", "charged_currency", "budget_currency"}


def _type(widget) -> str:
    declared = widget.attrs.get("type") or getattr(widget, "input_type", "")
    if declared in INPUT_TYPES and not isinstance(widget, forms.HiddenInput):
        return INPUT_TYPES[declared]
    for cls, name in TYPES:
        if isinstance(widget, cls):
            return name
    return "text"


def _choices(field) -> list:
    out = []
    # The widget's own: a form can offer less than it takes.
    for value, label in getattr(field.widget, "choices", field.choices):
        if isinstance(label, (list, tuple)):  # a named group: flatten it
            out.extend([str(v), f"{value}: {text}"] for v, text in label)
        else:
            out.append(["" if value is None else str(value), str(label)])
    return out


def _value(bound, kind):
    widget = bound.field.widget
    raw = bound.value()
    if kind == "checkbox":
        return bool(widget.check_test(raw))
    value = widget.format_value(raw)
    if kind in ("checkboxes", "multiselect"):
        return [str(v) for v in (value or [])]
    if kind == "time":
        return str(value or "")[:5]  # hours and minutes: what a time picker takes
    if isinstance(value, list):  # a select's value comes as a list
        return str(value[0]) if value else ""
    return "" if value is None else str(value)


def field(bound) -> dict:
    kind = _type(bound.field.widget)
    attrs = {
        k: v
        for k, v in bound.field.widget.attrs.items()
        if k in {"rows", "min", "max", "step", "maxlength", "placeholder", "autocomplete", "list"}
    }
    for name in ("max_length", "min_value", "max_value"):
        limit = getattr(bound.field, name, None)
        if limit is not None:
            attrs.setdefault(
                {"max_length": "maxlength", "min_value": "min", "max_value": "max"}[name], limit
            )
    data = {
        "name": bound.name,
        "html_name": bound.html_name,
        "label": _(str(bound.label)),
        "help": str(bound.help_text or ""),
        "type": kind,
        "required": bound.field.required,
        "value": _value(bound, kind),
        "errors": [str(e) for e in bound.errors],
        "attrs": attrs,
    }
    if hasattr(bound.field, "choices"):
        data["choices"] = _choices(bound.field)
    who = getattr(getattr(bound.field, "queryset", None), "model", None)
    if kind == "checkboxes" and who is not None and who.__name__ in PEOPLE:
        # With many of them the page offers a search instead of a box for each.
        data["picker"] = "people"
    if bound.name in CURRENCY_FIELDS:
        # Chosen from the list, never typed: the page adds the names, and puts
        # the user's own currencies first.
        from .currencies import CURRENCIES

        data["picker"] = "currency"
        data["choices"] = [[code, code] for code in sorted(CURRENCIES)]
        data["attrs"] = {}
    if bound.field.widget.attrs.get("data-picker") == "countries":
        # Passports: picked by name, posted as the codes the form checks.
        from . import countries

        data["picker"] = "countries"
        data["choices"] = sorted(
            (
                [c.code, str(countries.name(c.code))]
                for c in countries.ALL.values()
                if c.sovereign and countries.iso(c.code) == c.code
            ),
            key=lambda row: row[1],
        )
        data["help"] = _("Pick each passport. Only you see this.")
    return data


def describe(form) -> dict:
    """{fields: {name: {...}}, order, errors, prefix}, plus `place` for forms
    with the place picker (travel.forms.PlacePickerMixin)."""
    fields = {bound.name: field(bound) for bound in form}
    data = {
        "fields": fields,
        "order": list(fields),
        "errors": [str(e) for e in form.non_field_errors()],
        "prefix": form.prefix or "",
    }
    if hasattr(form, "place_display"):
        data["place"] = {"display": form.place_display, "required": form.place_required}
    return data
