from datetime import datetime
from zoneinfo import ZoneInfo, available_timezones

from django import forms
from django.conf import settings
from django.db.models import Q
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import access, overlaps
from .dates import day_month, short_date
from .geocoding import get_or_create_place
from .models import (
    Booking,
    Category,
    DatePrecision,
    Event,
    Expense,
    Place,
    Profile,
    Status,
    Stay,
    Trip,
)

DATE_WIDGET = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class PlacePickerMixin(forms.Form):
    """Hidden fields filled by the place search widget (see
    components/Form.tsx PlacePicker). The place is optional only when
    `place_required` is False."""

    place_required = True

    place_id = forms.IntegerField(required=False, widget=forms.HiddenInput)
    place_name = forms.CharField(required=False, max_length=200, widget=forms.HiddenInput)
    place_city = forms.CharField(required=False, max_length=120, widget=forms.HiddenInput)
    place_country = forms.CharField(required=False, max_length=2, widget=forms.HiddenInput)
    place_lat = forms.FloatField(required=False, widget=forms.HiddenInput)
    place_lng = forms.FloatField(required=False, widget=forms.HiddenInput)
    place_source = forms.CharField(required=False, max_length=40, widget=forms.HiddenInput)
    place_source_id = forms.CharField(required=False, max_length=80, widget=forms.HiddenInput)

    def initial_from_place(self, place: Place | None):
        if not place:
            return
        for field, value in {
            "place_id": place.pk,
            "place_name": place.name,
            "place_city": place.city,
            "place_country": place.country,
            "place_lat": place.lat,
            "place_lng": place.lng,
            "place_source": place.source,
            "place_source_id": place.source_id,
        }.items():
            self.initial.setdefault(field, value)

    def clean_place(self, cleaned):
        has_place = cleaned.get("place_id") or (
            cleaned.get("place_name")
            and cleaned.get("place_lat") is not None
            and cleaned.get("place_lng") is not None
        )
        if not has_place:
            if self.place_required:
                self.add_error(None, _("Pick a place from the search results."))
            return None
        return {
            "place_id": cleaned.get("place_id"),
            "name": cleaned.get("place_name"),
            "city": cleaned.get("place_city"),
            "country": cleaned.get("place_country"),
            "lat": cleaned.get("place_lat"),
            "lng": cleaned.get("place_lng"),
            "source": cleaned.get("place_source"),
            "source_id": cleaned.get("place_source_id"),
        }

    @property
    def place_display(self) -> str:
        data = self.data if self.is_bound else self.initial
        prefix = self.add_prefix if self.is_bound else (lambda name: name)
        name = data.get(prefix("place_name")) or ""
        city = data.get(prefix("place_city")) or ""
        country = data.get(prefix("place_country")) or ""
        return ", ".join(b for b in [name, city if city != name else "", country] if b)


class DatePrecisionMixin:
    """Older clients and quick adds may leave out date_precision: treat that
    as exact dates."""

    def clean_date_precision(self):
        return self.cleaned_data.get("date_precision") or DatePrecision.EXACT


class StayForm(DatePrecisionMixin, PlacePickerMixin, forms.ModelForm):
    class Meta:
        model = Stay
        fields = [
            "person",
            "title",
            "start_date",
            "end_date",
            "date_precision",
            "category",
            "status",
            "visibility",
            "companions",
            "trip",
            "no_lodging_needed",
            "notes",
        ]
        widgets = {
            "start_date": DATE_WIDGET,
            "end_date": DATE_WIDGET,
            "notes": forms.Textarea(attrs={"rows": 3}),
            "companions": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["person"].queryset = access.editable_people(user)
        self.fields["date_precision"].required = False
        self.fields["person"].empty_label = None
        self.fields["companions"].queryset = access.visible_people(user)
        self.fields["trip"].queryset = Trip.objects.filter(owner=user)
        self.fields["trip"].empty_label = _("No trip")
        self.fields["title"].help_text = _("Optional, e.g. the conference or reason.")
        if not self.instance.pk and not self.initial.get("person"):
            self.initial["person"] = getattr(user, "person", None)
        self.initial_from_place(self.instance.place if self.instance.place_id else None)

    def clean(self):
        cleaned = super().clean()
        self._place_data = self.clean_place(cleaned)
        companions = cleaned.get("companions")
        if companions and cleaned.get("person") in companions:
            cleaned["companions"] = companions.exclude(pk=cleaned["person"].pk)
        return cleaned

    def _post_clean(self):
        # Set the place before model validation so Stay.full_clean passes.
        if getattr(self, "_place_data", None) and not self._errors:
            self.instance.place = get_or_create_place(self._place_data)
        super()._post_clean()


class EventForm(DatePrecisionMixin, PlacePickerMixin, forms.ModelForm):
    place_required = False

    class Meta:
        model = Event
        fields = [
            "person",
            "stay",
            "title",
            "start_date",
            "end_date",
            "date_precision",
            "category",
            "link",
            "visibility",
            "trip",
            "notes",
        ]
        widgets = {
            "start_date": DATE_WIDGET,
            "end_date": DATE_WIDGET,
            "notes": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts = {
            "stay": _l(
                "Optional. An event inside a stay is shown with it and shares its visibility."
            ),
            "visibility": _l("Used only when the event is not part of a stay."),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        people = access.editable_people(user)
        self.fields["person"].queryset = people
        self.fields["date_precision"].required = False
        self.fields["person"].empty_label = None
        self.fields["stay"].queryset = Stay.objects.filter(person__in=people).select_related(
            "place", "person"
        )
        self.fields["stay"].label_from_instance = lambda s: (
            f"{s.person} · {s.label} ({day_month(s.start_date)} – {short_date(s.end_date)})"
        )
        self.fields["trip"].queryset = Trip.objects.filter(owner=user)
        self.fields["trip"].empty_label = _("No trip")
        if not self.instance.pk and not self.initial.get("person"):
            self.initial["person"] = getattr(user, "person", None)
        self.initial_from_place(self.instance.place)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("stay"):
            cleaned["trip"] = None  # it goes with its stay's trip
        self._place_data = self.clean_place(cleaned)
        return cleaned

    def _post_clean(self):
        if not self._errors:
            data = self._place_data
            self.instance.place = get_or_create_place(data) if data else None
        super()._post_clean()


class ProfileForm(forms.Form):
    name = forms.CharField(max_length=120, label=_l("Display name"))
    colour = forms.CharField(
        max_length=7, widget=forms.TextInput(attrs={"type": "color"}), label=_l("Colour")
    )
    overlap_radius_km = forms.IntegerField(
        min_value=1,
        max_value=500,
        label=_l("Overlap distance (km)"),
        help_text=_l("Stays this close to a friend's count as the same place."),
    )
    reach_out = forms.CharField(
        max_length=200,
        required=False,
        label=_l("How to reach me"),
        help_text=_l("Shown to people you let follow you, e.g. “WhatsApp +27 …”."),
    )
    overlap_emails = forms.ChoiceField(
        choices=Profile.OverlapEmails.choices,
        label=_l("Emails about overlaps"),
        help_text=_l("When someone you follow plans to be near you."),
    )
    reach_out_weeks = forms.IntegerField(
        min_value=0,
        max_value=26,
        label=_l("Remind me to reach out (weeks before)"),
        help_text=_l("For people you know near where you're going. 0 turns reminders off."),
    )
    share_email = forms.BooleanField(
        required=False, label=_l("Show my email to people I let follow me")
    )
    getting_started_emails = forms.BooleanField(
        required=False,
        label=_l("Getting-started emails"),
        help_text=_l("A few short emails in your first weeks. Nothing after that."),
    )
    home_currency = forms.CharField(
        max_length=3,
        label=_l("Home currency"),
        help_text=_l("Budgets and spending are totalled in this, e.g. EUR."),
    )

    def clean_home_currency(self):
        value = self.cleaned_data["home_currency"].strip().upper()
        if not (len(value) == 3 and value.isalpha()):
            raise forms.ValidationError(_("Use the three-letter code, e.g. EUR."))
        return value

    def clean_colour(self):
        value = self.cleaned_data["colour"]
        if len(value) != 7 or not value.startswith("#"):
            raise forms.ValidationError(_("Use a colour like #2563eb."))
        return value


class HomeBaseForm(PlacePickerMixin, forms.Form):
    place_required = False


class FilterForm(forms.Form):
    person = forms.ModelMultipleChoiceField(
        queryset=None, required=False, widget=forms.CheckboxSelectMultiple
    )
    category = forms.MultipleChoiceField(
        choices=Category.choices, required=False, widget=forms.CheckboxSelectMultiple
    )
    status = forms.MultipleChoiceField(
        choices=Status.choices, required=False, widget=forms.CheckboxSelectMultiple
    )
    start = forms.DateField(required=False, widget=DATE_WIDGET, label=_l("From"))
    end = forms.DateField(required=False, widget=DATE_WIDGET, label=_l("To"))

    overlapping = forms.BooleanField(required=False, label=_l("Only overlaps with friends"))

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["person"].queryset = access.visible_people(user)

    def apply(self, stays, events):
        """Filter stays and events. Call after is_valid(); invalid values are
        ignored rather than raising, so a bad query string shows everything.

        Filters must not reveal what a viewer's level hides: filtering by
        category only matches stays whose category the viewer may see
        (their own, or Details level), and by status only Location or above.
        """
        data = self.cleaned_data if self.is_valid() else {}
        g = access.grants(self.user)

        def at_least(lvl):
            return Q(
                pk__in=[s.pk for s in access.with_levels(self.user, stays, g) if s.level >= lvl]
            )

        if data.get("person"):
            stays = stays.filter(person__in=data["person"])
            events = events.filter(person__in=data["person"])
        if data.get("category"):
            stays = stays.filter(at_least(access.Level.DETAILS), category__in=data["category"])
            events = events.filter(category__in=data["category"])
        if data.get("status"):
            stays = stays.filter(at_least(access.Level.LOCATION), status__in=data["status"])
            # Events have no status of their own: follow their stay if any.
            events = events.filter(stay__isnull=True) | events.filter(
                stay__status__in=data["status"]
            )
        if data.get("overlapping"):
            ids = overlaps.highlighted_stay_ids(self.user)
            stays = stays.filter(pk__in=ids)
            events = events.filter(stay_id__in=ids)
        if data.get("start"):
            stays = stays.filter(end_date__gte=data["start"])
            events = events.filter(end_date__gte=data["start"])
        if data.get("end"):
            stays = stays.filter(start_date__lte=data["end"])
            events = events.filter(start_date__lte=data["end"])
        return stays, events

    @property
    def is_filtered(self) -> bool:
        return self.is_valid() and any(self.cleaned_data.values())


class TripForm(forms.ModelForm):
    class Meta:
        model = Trip
        fields = ["title", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 4})}
        help_texts = {"notes": _l("Private to you, like the trip itself.")}


TIME_ZONES = sorted(available_timezones())
DATETIME_WIDGET = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


class LocalDateTimeField(forms.DateTimeField):
    """A wall-clock time, read as given: naive input stays naive (the form
    puts it in the booking's own time zone), an ISO time with an offset
    stays aware. Django's own field would read naive input in the server's
    zone instead."""

    widget = DATETIME_WIDGET

    def to_python(self, value):
        if isinstance(value, datetime) or value in self.empty_values:
            return value or None
        try:
            return datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError:
            raise forms.ValidationError(self.error_messages["invalid"], code="invalid") from None

    def prepare_value(self, value):
        return value


def _zone(name: str):
    name = (name or "").strip()
    if name not in TIME_ZONES:
        raise forms.ValidationError(_("Pick a time zone from the list, e.g. Europe/Lisbon."))
    return name


class BookingForm(forms.ModelForm):
    starts_at = LocalDateTimeField(label=_l("Departs or checks in"))
    ends_at = LocalDateTimeField(label=_l("Arrives or checks out"), required=False)

    class Meta:
        model = Booking
        fields = [
            "kind",
            "title",
            "provider",
            "reference",
            "origin",
            "destination",
            "starts_at",
            "start_tz",
            "ends_at",
            "end_tz",
            "seat",
            "cost",
            "currency",
            "link",
            "source",
            "trip",
            "stay",
            "notes",
            "shared_with_group",
            "travellers",
        ]
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "travellers": forms.CheckboxSelectMultiple,
            "start_tz": forms.TextInput(attrs={"list": "time-zones", "autocomplete": "off"}),
            "end_tz": forms.TextInput(attrs={"list": "time-zones", "autocomplete": "off"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        # Your own trips, and group trips you take part in (travel/group.py).
        self.fields["trip"].queryset = Trip.objects.filter(
            Q(owner=user)
            | Q(
                shared=True,
                members__user=user,
                members__status="joined",
                members__role__in=["organiser", "member"],
            )
        ).distinct()
        self.fields["trip"].empty_label = _("No trip")
        # Sharing with a group trip: only offered once the booking is on one.
        trip = self.instance.trip if self.instance.trip_id else None
        if trip is not None and trip.shared:
            who = self.fields["travellers"]
            who.queryset = trip.members.filter(
                status="joined", role__in=["organiser", "member"]
            ).select_related("user__person")
            who.label = _("Who it is for")
            who.help_text = _("Nobody ticked means everyone on the trip.")
            who.label_from_instance = lambda m: m.user.person.name
            shared = self.fields["shared_with_group"]
            shared.help_text = _(
                "People on “%(trip)s” see when, where and the reference, not the cost."
            ) % {"trip": trip}
        else:
            del self.fields["shared_with_group"], self.fields["travellers"]
        self.fields["stay"].queryset = (
            Stay.objects.filter(person__in=access.editable_people(user))
            .select_related("place")
            .order_by("-start_date")
        )
        self.fields["stay"].empty_label = _("No stay")
        self.fields["stay"].label_from_instance = lambda s: (
            f"{s.label} ({short_date(s.start_date)})"
        )
        b = self.instance
        if b.pk:
            # Show times on the clock where they happen, not in UTC.
            self.initial["starts_at"] = b.local_start.replace(tzinfo=None)
            if b.ends_at:
                self.initial["ends_at"] = b.local_end.replace(tzinfo=None)
        elif not self.initial.get("start_tz"):
            last = Booking.objects.filter(owner=user).order_by("-created").first()
            self.initial["start_tz"] = (
                (last.end_tz or last.start_tz) if last else settings.TIME_ZONE
            )

    def clean_start_tz(self):
        return _zone(self.cleaned_data.get("start_tz"))

    def clean_end_tz(self):
        value = (self.cleaned_data.get("end_tz") or "").strip()
        return _zone(value) if value else ""

    def clean_currency(self):
        value = (self.cleaned_data.get("currency") or "").strip().upper()
        if value and not (len(value) == 3 and value.isalpha()):
            raise forms.ValidationError(_("Use the three-letter code, e.g. EUR."))
        return value

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("starts_at"), cleaned.get("ends_at")
        start_tz = cleaned.get("start_tz")
        if start_tz and start and start.tzinfo is None:
            start = cleaned["starts_at"] = start.replace(tzinfo=ZoneInfo(start_tz))
        end_tz = cleaned.get("end_tz") or start_tz
        if end_tz and end and end.tzinfo is None:
            end = cleaned["ends_at"] = end.replace(tzinfo=ZoneInfo(end_tz))
        if start and end and start.tzinfo and end.tzinfo and end < start:
            self.add_error("ends_at", _("That's before it starts (check the time zones)."))
        if cleaned.get("cost") is not None and not cleaned.get("currency"):
            self.add_error("currency", _("Which currency?"))
        ref = (cleaned.get("reference") or "").strip()
        if ref and start and start.tzinfo:
            same = Booking.objects.filter(owner=self.user, reference__iexact=ref, starts_at=start)
            if self.instance.pk:
                same = same.exclude(pk=self.instance.pk)
            if same.exists():
                raise forms.ValidationError(
                    _("You already saved this booking: “%(same)s”, same reference and time.")
                    % {"same": same.first()}
                )
        return cleaned


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = [
            "description",
            "category",
            "date",
            "planned",
            "actual",
            "currency",
            "is_work",
            "claim",
            "paid_by",
            "split_with",
            "trip",
            "stay",
            "booking",
            "settled_with",
            "notes",
        ]
        widgets = {
            "date": DATE_WIDGET,
            "notes": forms.Textarea(attrs={"rows": 2}),
            "split_with": forms.CheckboxSelectMultiple,
            "settled_with": forms.CheckboxSelectMultiple,
        }
        help_texts = {
            "planned": _l("What you expect to spend. Leave empty if you only track spending."),
            "actual": _l("What it cost. Leave empty while it's only a budget."),
            "is_work": _l("Counts as work spending in the totals."),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        people = access.visible_people(user)
        self.fields["paid_by"].queryset = people
        self.fields["paid_by"].empty_label = "—"
        self.fields["split_with"].queryset = people.exclude(user=user)
        self.fields["settled_with"].queryset = people.exclude(user=user)
        self.fields["trip"].queryset = Trip.objects.filter(owner=user)
        self.fields["trip"].empty_label = _("No trip")
        self.fields["stay"].queryset = (
            Stay.objects.filter(person__in=access.editable_people(user))
            .select_related("place")
            .order_by("-start_date")
        )
        self.fields["stay"].empty_label = _("No stay")
        self.fields["stay"].label_from_instance = lambda s: (
            f"{s.label} ({short_date(s.start_date)})"
        )
        self.fields["booking"].queryset = Booking.objects.filter(owner=user).order_by("-starts_at")
        self.fields["booking"].empty_label = _("No booking")
        if not self.instance.pk:
            profile = getattr(user, "profile", None)
            self.initial.setdefault("currency", profile.home_currency if profile else "EUR")
            self.initial.setdefault("paid_by", getattr(user, "person", None))

    def clean_currency(self):
        value = (self.cleaned_data.get("currency") or "").strip().upper()
        if not (len(value) == 3 and value.isalpha()):
            raise forms.ValidationError(_("Use the three-letter code, e.g. EUR."))
        return value

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("planned") is None and cleaned.get("actual") is None:
            raise forms.ValidationError(_("Give a budget, what it cost, or both."))
        for name in ("planned", "actual"):
            if cleaned.get(name) is not None and cleaned[name] < 0:
                self.add_error(name, _("Use a positive amount (refunds: lower the amount)."))
        return cleaned


class TravelDetailsForm(forms.ModelForm):
    """The private travel details the to-do list and research agent use."""

    class Meta:
        model = Profile
        fields = [
            "nationalities",
            "passport_expiry",
            "home_airports",
            "interests",
            "travel_style",
            "agent_research",
            "agent_emails",
        ]
        widgets = {"passport_expiry": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def clean_nationalities(self):
        raw = self.cleaned_data["nationalities"].replace(",", " ").upper().split()
        bad = [c for c in raw if len(c) != 2 or not c.isalpha()]
        if bad:
            raise forms.ValidationError(_("Use two-letter country codes, e.g. ZA, GB."))
        return ", ".join(dict.fromkeys(raw))

    def clean_home_airports(self):
        raw = self.cleaned_data["home_airports"].replace(",", " ").upper().split()
        if any(len(c) != 3 or not c.isalpha() for c in raw):
            raise forms.ValidationError(_("Use three-letter airport codes, e.g. CPT, LIS."))
        return ", ".join(dict.fromkeys(raw))
