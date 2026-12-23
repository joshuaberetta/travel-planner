"""The form for an adventure on the bucket list, used by the pages and the
connector alike."""

from django import forms
from django.utils.translation import gettext_lazy as _l

from . import dates
from .forms import PlacePickerMixin
from .geocoding import get_or_create_place
from .models_bucket import Adventure

MONTHS = [(str(n), "") for n in range(1, 13)]


class AdventureForm(PlacePickerMixin, forms.ModelForm):
    place_required = False

    months = forms.MultipleChoiceField(
        label=_l("Best months"),
        choices=MONTHS,
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=_l("Leave empty if any time of year works."),
    )

    class Meta:
        model = Adventure
        fields = ["title", "notes", "link", "days", "year", "openness", "community"]
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 4}),
            "openness": forms.RadioSelect,
            "days": forms.NumberInput(attrs={"min": 1, "max": 730}),
            "year": forms.NumberInput(attrs={"min": 2000, "max": 2200}),
        }
        labels = {
            "notes": _l("Notes"),
            "link": _l("Link"),
            "days": _l("About how many days"),
            "year": _l("Aiming for (year)"),
            "openness": _l("Who sees it"),
        }
        help_texts = {
            "title": _l("“Motorbike through the Sahara”, “Japan for the cherry blossom”."),
            "notes": _l("Why, the rough route, what it would take. Shown to whoever sees it."),
            "year": _l("Leave empty for “someday”."),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["months"].choices = [(str(n), dates.month(n)) for n in range(1, 13)]
        if self.instance.pk:
            self.initial.setdefault("months", [str(m) for m in self.instance.month_list])
        self.initial_from_place(self.instance.place)

    def clean(self):
        cleaned = super().clean()
        self._place_data = self.clean_place(cleaned)
        return cleaned

    def _post_clean(self):
        if not self._errors:
            data = self._place_data
            self.instance.place = get_or_create_place(data) if data else None
            self.instance.months = ",".join(self.cleaned_data.get("months") or [])
        super()._post_clean()
