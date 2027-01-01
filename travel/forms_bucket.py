"""The form for an adventure on the bucket list, used by the pages and the
connector alike."""

from django import forms
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import bucket, dates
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

    more_places = forms.CharField(
        label=_l("More places"),
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text=_l(
            "For a trip across several places: one a line, in order, after the first one "
            "above. Add the country to be sure: “Luang Prabang, Laos”."
        ),
    )

    class Meta:
        model = Adventure
        fields = [
            "title",
            "notes",
            "link",
            "region",
            "season",
            "days",
            "days_max",
            "year",
            "tags",
            "size",
            "openness",
        ]
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 4}),
            "openness": forms.RadioSelect,
            "days": forms.NumberInput(attrs={"min": 1, "max": 730}),
            "days_max": forms.NumberInput(attrs={"min": 1, "max": 730}),
            "year": forms.NumberInput(attrs={"min": 2000, "max": 2200}),
        }
        labels = {
            "notes": _l("Notes"),
            "link": _l("Link"),
            "days": _l("About how many days"),
            "days_max": _l("Or up to (days)"),
            "region": _l("Or a region"),
            "season": _l("Or a season"),
            "tags": _l("Tags"),
            "size": _l("Micro or grand"),
            "year": _l("Aiming for (year)"),
            "openness": _l("Who sees it"),
        }
        help_texts = {
            "title": _l("“Motorbike through the Sahara”, “Japan for the cherry blossom”."),
            "notes": _l("Why, the rough route, what it would take. Shown to whoever sees it."),
            "year": _l("Leave empty for “someday”."),
            "days": _l("Leave empty if you're not sure yet."),
            "days_max": _l("For a range, such as 14 to 21 days."),
            "region": _l(
                "A mountain range, a desert, a coast: somewhere with no single pin. "
                "“The Alps”, “Patagonia”. A region alone is not on the map: add a "
                "country or a place for that."
            ),
            "season": _l("If you know the season but not the months."),
            "tags": _l(
                "Your own, separated by commas: “Hikes, Europe, With the kids”. Only you see them."
            ),
            "size": _l(
                "Micro: a night or two, or not even a night. Not expensive, alone or with a "
                "few people, can be last minute, a bit wild. Grand: the big ones that take "
                "planning. Leave it empty if it is neither. Only you see it."
            ),
        }

    MAX_PLACES = 12
    MAX_TAGS = bucket.MAX_TAGS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["months"].choices = [(str(n), dates.month(n)) for n in range(1, 13)]
        self.fields["size"].choices = [("", _("Neither")), *Adventure.Size.choices]
        if self.instance.pk:
            self.initial.setdefault("months", [str(m) for m in self.instance.month_list])
            self._known = {str(p): p for p in self.instance.places[1:]}
            self.initial.setdefault("more_places", "\n".join(self._known))
        else:
            self._known = {}
        self.initial_from_place(self.instance.place)
        # Set by a caller that has looked the places up itself (the connector);
        # otherwise filled from the lines typed.
        self.extra_places = None

    def clean_tags(self):
        try:
            tags = bucket.tidy_tags((self.cleaned_data.get("tags") or "").split(","))
        except bucket.BucketError as exc:
            raise forms.ValidationError(str(exc)) from exc
        return ", ".join(tags)

    def clean(self):
        cleaned = super().clean()
        self._place_data = self.clean_place(cleaned)
        low, high = cleaned.get("days"), cleaned.get("days_max")
        if high and not low:
            cleaned["days"], cleaned["days_max"] = high, None
        elif high and high < low:
            self.add_error("days_max", _("The longer length is shorter than the first one."))
        elif high == low:
            cleaned["days_max"] = None
        lines = [x.strip() for x in (cleaned.get("more_places") or "").splitlines() if x.strip()]
        if lines and not self._place_data:
            self.add_error("more_places", _("Give the first place above, then the others here."))
        elif len(lines) > self.MAX_PLACES - 1:
            self.add_error("more_places", _("Give at most %(n)s places.") % {"n": self.MAX_PLACES})
        elif self.extra_places is None and not self._errors:
            self.extra_places = self._look_up(lines)
        return cleaned

    def _look_up(self, lines) -> list:
        from . import services  # services builds on the forms

        found, missing = [], []
        for line in lines:
            if line in self._known:
                found.append(self._known[line])
                continue
            try:
                place, _check = services.place_object(line)
            except services.ServiceError:
                missing.append(line)
                continue
            found.append(place)
        if missing:
            self.add_error(
                "more_places",
                _("Couldn't find: %(places)s. Add the country, or check the spelling.")
                % {"places": "; ".join(missing)},
            )
        return found

    def _post_clean(self):
        if not self._errors:
            data = self._place_data
            self.instance.place = get_or_create_place(data) if data else None
            self.instance.months = ",".join(self.cleaned_data.get("months") or [])
        super()._post_clean()
