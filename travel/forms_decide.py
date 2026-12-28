"""Forms for undecided plans (travel/views_decide.py)."""

from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from .forms import DATE_WIDGET, AmountField, PlacePickerMixin, RatioField
from .geocoding import get_or_create_place
from .models_decide import Decision, Option


class DecisionForm(forms.ModelForm):
    class Meta:
        model = Decision
        field_classes = {"budget": AmountField, "max_flight_hours": RatioField}
        fields = [
            "title",
            "start_date",
            "end_date",
            "nights",
            "budget",
            "budget_currency",
            "max_flight_hours",
            "notes",
        ]
        labels = {
            "title": _l("The question"),
            "start_date": _l("The open stretch starts"),
            "end_date": _l("And ends"),
            "nights": _l("Nights away"),
            "budget": _l("Budget, at most"),
            "budget_currency": _l("Currency"),
            "max_flight_hours": _l("Longest flight, hours"),
            "notes": _l("Notes"),
        }
        help_texts = {
            "title": _l("For example “June and July: where?”"),
            "start_date": "",
            "end_date": "",
            "nights": _l("Leave empty to use the whole stretch."),
            "budget": _l("A hard limit. Leave empty for none."),
            "max_flight_hours": _l("A hard limit. Leave empty for none."),
        }
        widgets = {
            "start_date": DATE_WIDGET,
            "end_date": DATE_WIDGET,
            "notes": forms.Textarea(attrs={"rows": 3}),
            "budget_currency": forms.TextInput(attrs={"placeholder": "EUR"}),
        }

    def clean_budget_currency(self):
        return (self.cleaned_data.get("budget_currency") or "").upper()

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if start and end and end <= start:
            self.add_error("end_date", _("The end must be after the start."))
        if start and end and (end - start).days > 366:
            self.add_error("end_date", _("A year at most. Split a longer stretch in two."))
        nights = cleaned.get("nights")
        if nights and start and end and nights > (end - start).days:
            self.add_error("nights", _("More nights than the stretch has."))
        return cleaned


class OptionForm(forms.ModelForm):
    class Meta:
        model = Option
        field_classes = {"cost": AmountField}
        fields = ["title", "notes", "cost"]
        labels = {"title": _l("Name"), "notes": _l("Notes"), "cost": _l("Rough cost in all")}
        help_texts = {
            "title": _l("For example “Italy” or “Spain by train”."),
            "cost": _l("Your own estimate, in the decision's currency."),
        }
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}


class StopForm(PlacePickerMixin, forms.Form):
    """A place on an option's route."""

    nights = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=366,
        label=_l("Nights"),
        help_text=_l("Leave empty to share out what is left of the time."),
    )
    start_date = forms.DateField(required=False, widget=DATE_WIDGET, label=_l("Fixed from"))
    end_date = forms.DateField(required=False, widget=DATE_WIDGET, label=_l("To"))
    pinned = forms.BooleanField(
        required=False,
        label=_l("These dates are fixed"),
        help_text=_l("A fixed stop stays where it is when orders are compared."),
    )

    def clean(self):
        cleaned = super().clean()
        data = self.clean_place(cleaned)
        if data and not self.errors:
            cleaned["place"] = get_or_create_place(data)
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", _("The end is before the start."))
        if cleaned.get("pinned") and not start:
            self.add_error("start_date", _("Give the date it is fixed from."))
        return cleaned
