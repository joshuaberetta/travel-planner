"""Forms for group trips (travel/views_group.py). Each has a prefix, since
several sit on one page."""

from django import forms

from . import group
from .forms import DATE_WIDGET, DatePrecisionMixin, PlacePickerMixin
from .geocoding import get_or_create_place
from .models import DatePrecision
from .models_group import TripIdea, TripMember, TripStop, TripTask


class StartForm(forms.Form):
    copy_stays = forms.BooleanField(
        required=False,
        initial=True,
        label="Start the route from my stays in this trip",
        help_text="Only each stay's place and dates are copied. Your stays themselves stay yours.",
    )
    understood = forms.BooleanField(
        label="I've read what members will see",
        error_messages={"required": "Tick this to share the trip."},
    )


class _Dates(forms.ModelForm):
    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if end and not start:
            self.add_error("start_date", "Give a first day too.")
        elif start and end and end < start:
            self.add_error("end_date", "The last day is before the first.")
        elif start and not end:
            cleaned["end_date"] = start
        return cleaned


class StopForm(DatePrecisionMixin, PlacePickerMixin, _Dates):
    prefix = "stop"

    class Meta:
        model = TripStop
        fields = ["start_date", "end_date", "date_precision", "notes"]
        widgets = {
            "start_date": DATE_WIDGET,
            "end_date": DATE_WIDGET,
            "notes": forms.Textarea(attrs={"rows": 2}),
        }
        labels = {"start_date": "From", "end_date": "To", "date_precision": "How firm"}

    def __init__(self, *args, trip, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.trip = trip
        self.fields["date_precision"].required = False
        self.fields["date_precision"].initial = DatePrecision.EXACT
        self.fields["start_date"].help_text = "Leave the dates empty if you don't know yet."
        self.initial_from_place(self.instance.place if self.instance.place_id else None)

    def clean(self):
        cleaned = super().clean()
        self._place_data = self.clean_place(cleaned)
        return cleaned

    def _post_clean(self):
        if getattr(self, "_place_data", None) and not self._errors:
            self.instance.place = get_or_create_place(self._place_data)
        super()._post_clean()


class TaskForm(forms.ModelForm):
    prefix = "task"

    class Meta:
        model = TripTask
        fields = ["title", "assignee", "due", "notes"]
        widgets = {"due": DATE_WIDGET, "notes": forms.Textarea(attrs={"rows": 2})}
        labels = {"title": "What needs doing", "assignee": "Who", "due": "By"}

    def __init__(self, *args, trip, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.trip = trip
        people = group.participants(trip)
        field = self.fields["assignee"]
        field.queryset = field.queryset.filter(pk__in=people.values_list("user_id", flat=True))
        field.empty_label = "Anyone"
        field.label_from_instance = lambda u: u.person.name
        self.fields["title"].widget.attrs["placeholder"] = "Book the riad, check visas…"


class IdeaForm(PlacePickerMixin, forms.ModelForm):
    prefix = "idea"
    place_required = False

    class Meta:
        model = TripIdea
        fields = ["title", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}
        labels = {"title": "Your idea"}

    def __init__(self, *args, trip, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.trip = trip
        self.fields["title"].widget.attrs["placeholder"] = "A night in the desert, a cooking class…"

    def clean(self):
        cleaned = super().clean()
        self._place_data = self.clean_place(cleaned)
        return cleaned

    def _post_clean(self):
        if getattr(self, "_place_data", None) and not self._errors:
            self.instance.place = get_or_create_place(self._place_data)
        super()._post_clean()


class MessageForm(forms.Form):
    prefix = "msg"
    body = forms.CharField(
        max_length=4000,
        label="Message",
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Write to the group…"}),
    )
    parent = forms.IntegerField(required=False, widget=forms.HiddenInput)


class InviteForm(forms.Form):
    prefix = "invite"
    who = forms.ChoiceField(required=False, label="Someone you know")
    email = forms.EmailField(
        required=False,
        label="Or an email address",
        help_text="They get a link. It works once, for whoever opens it signed in.",
    )
    role = forms.ChoiceField(
        label="As",
        choices=[
            (TripMember.Role.MEMBER, "Member: can add to the route, tasks, ideas and the feed"),
            (TripMember.Role.VIEWER, "View only: can read everything members see"),
        ],
        initial=TripMember.Role.MEMBER,
    )

    def __init__(self, *args, user, trip, **kwargs):
        super().__init__(*args, **kwargs)
        self.people = {str(u.pk): u for u in group.invitable(user, trip)}
        self.fields["who"].choices = [("", "Pick a person")] + [
            (pk, f"{u.person.name} (@{u.get_username()})") for pk, u in self.people.items()
        ]
        if not self.people:
            self.fields[
                "who"
            ].help_text = "Nobody to pick yet: people you follow, or who follow you, show here."

    def clean(self):
        cleaned = super().clean()
        if bool(cleaned.get("who")) == bool(cleaned.get("email")) and not self.errors:
            raise forms.ValidationError("Pick a person, or give an email address (one of the two).")
        return cleaned

    @property
    def target(self):
        return self.people.get(self.cleaned_data.get("who") or "")


class MeForm(forms.ModelForm):
    """A member's own settings on a trip: which part they join, their budget
    and whether to get emails."""

    prefix = "me"

    class Meta:
        model = TripMember
        fields = [
            "join_start",
            "join_end",
            "budget_amount",
            "budget_currency",
            "budget_level",
            "budget_shared",
            "muted",
        ]
        widgets = {"join_start": DATE_WIDGET, "join_end": DATE_WIDGET}
        labels = {
            "join_start": "Joining from",
            "join_end": "Until",
            "budget_amount": "Your budget for this trip",
            "budget_currency": "Currency",
            "budget_level": "Or just a level",
            "budget_shared": "Show the group",
            "muted": "Mute this trip: no emails when someone mentions me",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["join_start"].help_text = "Leave empty if you're there for all of it."
        self.fields["budget_shared"].help_text = (
            "Private unless you choose otherwise. Kept private, it still counts towards the "
            "group's range, without your name, once three people have given one."
        )
        self.fields["budget_amount"].widget.attrs["min"] = 0
        self.fields["budget_currency"].widget.attrs["placeholder"] = "EUR"

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("join_start"), cleaned.get("join_end")
        if start and end and end < start:
            self.add_error("join_end", "That's before the day you join.")
        return cleaned

    def clean_budget_currency(self):
        value = (self.cleaned_data.get("budget_currency") or "").strip().upper()
        if value and not (len(value) == 3 and value.isalpha()):
            raise forms.ValidationError("Use the three-letter code, e.g. EUR.")
        return value

    def clean_budget_amount(self):
        value = self.cleaned_data.get("budget_amount")
        if value is not None and value < 0:
            raise forms.ValidationError("A budget can't be negative.")
        return value

    def _post_clean(self):
        super()._post_clean()
        data = self.cleaned_data
        if data.get("budget_amount") is not None and not data.get("budget_currency"):
            self.add_error("budget_currency", "Which currency is that in?")
        shared = data.get("budget_shared")
        if shared == TripMember.BudgetShared.AMOUNT and data.get("budget_amount") is None:
            self.add_error("budget_shared", "There's no amount to share yet.")
        if shared == TripMember.BudgetShared.LEVEL and not data.get("budget_level"):
            self.add_error("budget_shared", "Pick a level to share.")
