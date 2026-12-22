"""Forms for undecided plans (travel/views_decide.py)."""

from django import forms

from .forms import DATE_WIDGET, PlacePickerMixin
from .geocoding import get_or_create_place
from .models_decide import Decision, Option


class DecisionForm(forms.ModelForm):
    class Meta:
        model = Decision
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
            "title": "The question",
            "start_date": "The open stretch starts",
            "end_date": "And ends",
            "nights": "Nights away",
            "budget": "Budget, at most",
            "budget_currency": "Currency",
            "max_flight_hours": "Longest flight, hours",
            "notes": "Notes",
        }
        help_texts = {
            "title": "For example “June and July: where?”",
            "start_date": "",
            "end_date": "",
            "nights": "Leave empty to use the whole stretch.",
            "budget": "A hard limit. Leave empty for none.",
            "max_flight_hours": "A hard limit. Leave empty for none.",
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
            self.add_error("end_date", "The end must be after the start.")
        if start and end and (end - start).days > 366:
            self.add_error("end_date", "A year at most. Split a longer stretch in two.")
        nights = cleaned.get("nights")
        if nights and start and end and nights > (end - start).days:
            self.add_error("nights", "More nights than the stretch has.")
        return cleaned


class OptionForm(forms.ModelForm):
    class Meta:
        model = Option
        fields = ["title", "notes", "cost"]
        labels = {"title": "Name", "notes": "Notes", "cost": "Rough cost in all"}
        help_texts = {
            "title": "For example “Italy” or “Spain by train”.",
            "cost": "Your own estimate, in the decision's currency.",
        }
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}


class StopForm(PlacePickerMixin, forms.Form):
    """A place on an option's route."""

    nights = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=366,
        help_text="Leave empty to share out what is left of the time.",
    )
    start_date = forms.DateField(required=False, widget=DATE_WIDGET, label="Fixed from")
    end_date = forms.DateField(required=False, widget=DATE_WIDGET, label="To")
    pinned = forms.BooleanField(
        required=False,
        label="These dates are fixed",
        help_text="A fixed stop stays where it is when orders are compared.",
    )

    def clean(self):
        cleaned = super().clean()
        data = self.clean_place(cleaned)
        if data and not self.errors:
            cleaned["place"] = get_or_create_place(data)
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", "The end is before the start.")
        if cleaned.get("pinned") and not start:
            self.add_error("start_date", "Give the date it is fixed from.")
        return cleaned
