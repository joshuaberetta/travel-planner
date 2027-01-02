import re
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo, available_timezones

from django import forms
from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from . import access, countries, flex, overlaps
from .amounts import read_amount, read_ratio
from .currencies import CURRENCIES
from .dates import day_month, precision_after, short_date
from .geocoding import get_or_create_place
from .language import amount, current
from .models import (
    Booking,
    Bucket,
    Category,
    DatePrecision,
    Event,
    Expense,
    Person,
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

    def clean(self):
        cleaned = super().clean()
        # Kept by the month, then moved to other days: it has days now.
        old, precision = self.instance, cleaned.get("date_precision")
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        moved = old.pk and (start, end) != (old.start_date, old.end_date)
        if moved and old.date_precision == precision:
            cleaned["date_precision"] = precision_after(precision, start, end)
        return cleaned


def _can_come(user, item):
    """Who can be put on a stay or event: everyone the user may see, and
    whoever is on it already, so one they no longer follow doesn't stop a save."""
    there = item.companions.values_list("pk", flat=True) if item.pk else []
    return Person.objects.filter(
        Q(pk__in=access.visible_people(user).values("pk")) | Q(pk__in=list(there))
    )


def offer_once(form) -> None:
    """A contact linked to an account is one person: offer them once, as the
    account they are followed by, unless it is the contact that is on it. Only
    what the page offers: both are still taken. Where both are on it from
    before, `form.twins` is {the one offered: the other}, and keep_twins()
    keeps the other for as long as the one offered stays ticked."""
    field, item, chosen = form.fields["companions"], form.instance, form.initial.get("companions")
    there = {getattr(p, "pk", p) for p in chosen or ()}
    if item.pk:
        there |= set(item.companions.values_list("pk", flat=True))
    people = list(field.queryset)
    accounts = {p.user_id: p.pk for p in people if p.user_id}
    hide, form.twins = set(), {}
    for contact in people:
        account = accounts.get(contact.linked_user_id) if contact.linked_user_id else None
        if account is None:
            continue
        if {contact.pk, account} <= there:
            form.twins[account] = contact.pk
            hide.add(contact.pk)
            continue
        hide.add(account if contact.pk in there else contact.pk)
    if hide:
        field.widget.choices = [
            (value, label)
            for value, label in field.choices
            if getattr(value, "value", value) not in hide
        ]


def keep_twins(form, along):
    """Whoever was ticked on the page, and the other record of the same person
    where the page showed only one. A connector names each itself."""
    if along is None or not form.twins or not hasattr(form.data, "getlist"):
        return along
    ticked = {p.pk for p in along}
    ticked |= {other for shown, other in form.twins.items() if shown in ticked}
    return form.fields["companions"].queryset.filter(pk__in=ticked)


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
        help_texts = {
            "trip": _l("Optional. Group stays into one journey."),
            "no_lodging_needed": _l(
                "Staying with friends, or it's sorted another way: Home won't ask."
            ),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["person"].queryset = access.editable_people(user)
        self.fields["date_precision"].required = False
        self.fields["person"].empty_label = None
        self.fields["companions"].queryset = _can_come(user, self.instance)
        offer_once(self)
        self.fields["trip"].queryset = Trip.objects.filter(owner=user, pot=False)
        self.fields["trip"].empty_label = _("No trip")
        self.fields["title"].help_text = _("Optional, e.g. the conference or reason.")
        if not self.instance.pk and not self.initial.get("person"):
            self.initial["person"] = getattr(user, "person", None)
        self.initial_from_place(self.instance.place if self.instance.place_id else None)

    def clean(self):
        cleaned = super().clean()
        # Whoever the stay is for is on it already, not also a companion.
        person, along = cleaned.get("person"), keep_twins(self, cleaned.get("companions"))
        if along is not None:
            cleaned["companions"] = along.exclude(pk=person.pk) if person else along
        self._place_data = self.clean_place(cleaned)
        companions = cleaned.get("companions")
        if companions and cleaned.get("person") in companions:
            cleaned["companions"] = companions.exclude(pk=cleaned["person"].pk)
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if start and end and (end - start).days > MAX_STAY_DAYS:
            self.add_error("end_date", _("That is more than five years. Check the year."))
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
            "companions",
            "trip",
            "notes",
            "only_me",
        ]
        labels = {"only_me": _l("Only me")}
        widgets = {
            "start_date": DATE_WIDGET,
            "end_date": DATE_WIDGET,
            "notes": forms.Textarea(attrs={"rows": 3}),
            "companions": forms.CheckboxSelectMultiple,
        }
        help_texts = {
            "only_me": _l(
                "A surprise, or nobody's business: hidden from everyone else who sees the stay, "
                "also from someone you edit it with."
            ),
            "stay": _l(
                "Optional. Whoever sees the stay in detail sees the event too, and those you "
                "gave Full also read its notes."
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
        self.fields["companions"].queryset = _can_come(user, self.instance)
        offer_once(self)
        self.fields["trip"].queryset = Trip.objects.filter(owner=user, pot=False)
        self.fields["trip"].empty_label = _("No trip")
        if not self.instance.pk and not self.initial.get("person"):
            self.initial["person"] = getattr(user, "person", None)
        self.initial_from_place(self.instance.place)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("stay"):
            cleaned["trip"] = None  # it goes with its stay's trip
            cleaned["companions"] = Person.objects.none()  # and has its stay's people
        elif "stay" in self.fields:
            cleaned["only_me"] = False  # its own "Who sees this" says it
        person, along = cleaned.get("person"), keep_twins(self, cleaned.get("companions"))
        if along is not None:
            cleaned["companions"] = along.exclude(pk=person.pk) if person else along
        self._place_data = self.clean_place(cleaned)
        return cleaned

    def _post_clean(self):
        if not self._errors:
            data = self._place_data
            self.instance.place = get_or_create_place(data) if data else None
        super()._post_clean()


class ProfileForm(forms.Form):
    name = forms.CharField(
        max_length=120,
        label=_l("Display name"),
        help_text=_l(
            "The name people see on your stays, events and group trips, such as your first "
            "name. Your username stays as it is: it is for signing in and for being found."
        ),
    )
    colour = forms.CharField(
        max_length=7,
        widget=forms.TextInput(attrs={"type": "color"}),
        label=_l("Colour"),
        help_text=_l(
            "Press the box to choose another. It marks your row on the timeline and your "
            "route on the map."
        ),
    )
    overlap_radius_km = forms.IntegerField(
        min_value=1,
        max_value=500,
        label=_l("Overlap distance (km)"),
        help_text=_l("A friend's stay this close to yours counts as an overlap."),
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
    receipt_images = forms.ChoiceField(
        choices=Profile.ReceiptImages.choices,
        required=False,  # left out: stays as it was
        label=_l("Pictures of receipts"),
        help_text=_l(
            "How a receipt you attach from now on is kept. With a scan, the photo itself "
            "is not kept. PDFs and the receipts you already have stay as they are."
        ),
    )

    def clean_home_currency(self):
        value = self.cleaned_data["home_currency"].strip().upper()
        if value not in CURRENCIES:
            raise forms.ValidationError(_("Choose a currency from the list."))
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


MAX_STAY_DAYS = 5 * 366
LEG_KINDS = ("flight", "train", "bus", "ferry", "transfer", "car", "other")
LEG_TIME = re.compile(r"^(\d{4}-\d{2}-\d{2}T)?([01]\d|2[0-3]):[0-5]\d$")
MAX_LEGS = 10


def clean_legs(value) -> list[dict]:
    """The parts of a journey on one ticket, as plain rows. Times are wall-clock
    text ("08:30", or with the date: "2027-01-03T08:30")."""
    if value in (None, ""):
        return []
    if not isinstance(value, list) or len(value) > MAX_LEGS:
        raise forms.ValidationError(_("Give at most %(n)s parts.") % {"n": MAX_LEGS})
    out = []
    for leg in value:
        if not isinstance(leg, dict):
            raise forms.ValidationError(_("Each part needs a kind, and where from and to."))
        kind = str(leg.get("kind") or "other").strip().lower()
        if kind not in LEG_KINDS:
            raise forms.ValidationError(
                _("A part's kind must be one of: %(kinds)s.") % {"kinds": ", ".join(LEG_KINDS)}
            )
        row = {"kind": kind}
        for key in ("origin", "destination"):
            row[key] = str(leg.get(key) or "").strip()[:200]
        for key in ("departs", "arrives"):
            text = str(leg.get(key) or "").strip()[:16]
            if text and not LEG_TIME.match(text):
                raise forms.ValidationError(
                    _("Give a part's times as 08:30, or with the date as 2027-01-03T08:30.")
                )
            row[key] = text
        if not (row["origin"] or row["destination"]):
            raise forms.ValidationError(_("Each part needs a kind, and where from and to."))
        out.append(row)
    return out


def _asked(label):
    return forms.ChoiceField(
        label=label, required=False, choices=[("", _l("Not asked yet")), *flex.Answer.choices]
    )


# Bookings that take you somewhere: they leave on one clock and arrive on another.
JOURNEYS = ("flight", "train", "bus", "ferry", "transfer")


class AmountField(forms.DecimalField):
    """An amount as people type it in any of the app's languages: "1.500",
    "1 500" and "1,500" are fifteen hundred, as on the budget forms."""

    widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})

    def to_python(self, value):
        if isinstance(value, str) and not value.strip().startswith("-"):
            read = read_amount(value)
            if read is not None:
                value = str(read)
        return super().to_python(value)

    def prepare_value(self, value):
        """A saved amount, filled in as the reader writes it: 1.200 or 12,50 in Spanish."""
        if isinstance(value, Decimal):
            return amount(value, 0 if value == value.to_integral_value() else 2)
        return value


class RatioField(forms.DecimalField):
    """A number that is not an amount, such as a rate or a time in hours: one
    sign is always the decimal sign, so "1,085" is a little over one."""

    widget = forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"})

    def to_python(self, value):
        if isinstance(value, str) and not value.strip().startswith("-"):
            read = read_ratio(value)
            if read is not None:
                value = str(read)
        return super().to_python(value)

    def prepare_value(self, value):
        if isinstance(value, Decimal):
            places = max(0, -value.normalize().as_tuple().exponent)
            text = f"{value:.{places}f}"
            return text.replace(".", ",") if current() in ("fr", "es") else text
        return value


class BookingForm(forms.ModelForm):
    early_checkin = _asked(_l("Early check-in"))
    late_checkout = _asked(_l("Late checkout"))
    starts_at = LocalDateTimeField(label=_l("Departs or checks in"))
    ends_at = LocalDateTimeField(label=_l("Arrives or checks out"), required=False)
    cancel_by = LocalDateTimeField(
        label=_l("Free cancellation until"),
        required=False,
        help_text=_l("In the booking's own time zone. It shows on Home before it passes."),
    )

    class Meta:
        model = Booking
        field_classes = {
            name: AmountField
            for name in ("cost", "refund", "early_checkin_fee", "late_checkout_fee")
        }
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
            "party_size",
            "phone",
            *flex.FIELDS,
            "cost",
            "currency",
            "link",
            "source",
            "trip",
            "stay",
            "notes",
            "shared_with_group",
            "travellers",
            "people",
            "legs",
            "cancel_by",
            "refund",
        ]
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3}),
            "travellers": forms.CheckboxSelectMultiple,
            "people": forms.CheckboxSelectMultiple,
            "legs": forms.HiddenInput,
            "start_tz": forms.TextInput(attrs={"list": "time-zones", "autocomplete": "off"}),
            "end_tz": forms.TextInput(attrs={"list": "time-zones", "autocomplete": "off"}),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        for name in flex.FIELDS:
            if name.endswith("_time"):
                self.fields[name].widget.attrs["type"] = "time"  # picked, not typed
        self.user = user
        if not self.instance.pk and not self.initial.get("currency"):
            # A new booking starts in the currency its owner counts in, not on none.
            self.initial["currency"] = user.profile.home_currency
        # Your own trips, and group trips you take part in (travel/group.py).
        self.fields["trip"].queryset = (
            Trip.objects.filter(pot=False)
            .filter(
                Q(owner=user)
                | Q(
                    shared=True,
                    members__user=user,
                    members__status="joined",
                    members__role__in=["organiser", "co_organiser", "member"],
                )
            )
            .distinct()
        )
        self.fields["trip"].empty_label = _("No trip")
        # Sharing with a group trip: only offered once the booking is on one.
        trip = self.instance.trip if self.instance.trip_id else None
        if trip is not None and trip.shared:
            who = self.fields["travellers"]
            who.queryset = trip.members.filter(
                status="joined", role__in=["organiser", "co_organiser", "member"]
            ).select_related("user__person")
            who.label = _("Who it is for")
            who.help_text = _("Nobody ticked means everyone on the trip.")
            who.label_from_instance = lambda m: m.user.person.name
            shared = self.fields["shared_with_group"]
            shared.help_text = _(
                "The group sees when, where and the reference. The cost, your notes, the "
                "documents on it and the manage link stay with you."
            )
        else:
            del self.fields["shared_with_group"], self.fields["travellers"]
        self.fields["stay"].queryset = (
            Stay.objects.filter(person__in=access.editable_people(user))
            .select_related("place")
            .order_by("-start_date")
        )
        who = self.fields["people"]
        who.queryset = access.visible_people(user)
        who.help_text = _("Nobody ticked means it is for you.")
        self.fields["legs"].required = False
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
            if b.cancel_by:
                self.initial["cancel_by"] = b.local_cancel_by.replace(tzinfo=None)
        elif not self.initial.get("start_tz"):
            self.zones = self._zones_to_start_on(user)
            journey = self.initial.get("kind", Booking.Kind.FLIGHT) in JOURNEYS
            self.initial["start_tz"] = self.zones["from" if journey else "there"]
            if journey and self.zones["there"] != self.zones["from"]:
                self.initial.setdefault("end_tz", self.zones["there"])

    zones = None  # for a new booking: the clocks it can start on

    def _zones_to_start_on(self, user) -> dict:
        """The clocks of a new booking. "there": at the stay it is added
        from. "from": where a journey to it sets off, which is where they
        are just before: the stay before it, else home. Without a stay,
        both are where they are today, else home, else where their last
        booking ended."""
        from . import visa  # it imports the forms

        def zone_at(place):
            zone = visa.zone_of_place(place) if place else None
            return getattr(zone, "key", None)

        mine = Stay.objects.filter(person__user=user).exclude(status=Status.IDEA)
        home = zone_at(getattr(user.profile, "home_base", None))
        stay = self.initial.get("stay")
        if stay and not isinstance(stay, Stay):
            stay = self.fields["stay"].queryset.filter(pk=stay).first()
        if stay:
            there = zone_at(stay.place)
            before = (
                mine.filter(end_date__lte=stay.start_date)
                .exclude(pk=stay.pk)
                .select_related("place")
                .order_by("-end_date")
                .first()
            )
            if there:
                return {"there": there, "from": zone_at(before and before.place) or home or there}
        today = timezone.localdate()
        now = mine.filter(start_date__lte=today, end_date__gte=today).select_related("place")
        here = zone_at(now.first().place) if now.exists() else None
        last = Booking.objects.filter(owner=user).order_by("-created").first()
        zone = here or home or (last and (last.end_tz or last.start_tz)) or settings.TIME_ZONE
        return {"there": zone, "from": zone}

    def clean_start_tz(self):
        return _zone(self.cleaned_data.get("start_tz"))

    def clean_end_tz(self):
        value = (self.cleaned_data.get("end_tz") or "").strip()
        return _zone(value) if value else ""

    def clean_currency(self):
        value = (self.cleaned_data.get("currency") or "").strip().upper()
        if value and value not in CURRENCIES:
            raise forms.ValidationError(_("Use the three-letter code, e.g. EUR."))
        return value

    def clean_legs(self):
        return clean_legs(self.cleaned_data.get("legs"))

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("starts_at"), cleaned.get("ends_at")
        start_tz = cleaned.get("start_tz")
        cancel = cleaned.get("cancel_by")
        if start_tz and cancel and cancel.tzinfo is None:
            cleaned["cancel_by"] = cancel.replace(tzinfo=ZoneInfo(start_tz))
        cost, refund = cleaned.get("cost"), cleaned.get("refund")
        if cost is not None and cost < 0:
            self.add_error("cost", _("Use a positive amount (refunds: lower the amount)."))
        if refund is not None and (refund < 0 or (cost is not None and refund > cost)):
            self.add_error("refund", _("A refund is between nothing and the full cost."))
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


class PartsField(forms.Field):
    """Each one's part of a split: typed as “me: 2, Alex: 1”, or given as a
    mapping by the connector. Read in the form's clean."""

    widget = forms.TextInput

    def to_python(self, value):
        return value or {}


class ExpenseForm(forms.ModelForm):
    # "Planned", not "Budget": the budget is its own thing, and has its own field.
    planned = AmountField(required=False, max_digits=12, decimal_places=2, label=_l("Planned"))
    actual = AmountField(required=False, max_digits=12, decimal_places=2, label=_l("Spent"))
    given_amount = AmountField(
        required=False,
        max_digits=10,
        decimal_places=2,
        label=_l("How much of it was for others"),
        help_text=_l("Left empty: all of it. On a split cost: the parts that won't be paid back."),
    )
    # The quick way for a shared bill: “4 of us, I treated 3”.
    given_table = forms.IntegerField(
        required=False,
        min_value=2,
        max_value=50,
        label=_l("How many at the table, you included"),
    )
    given_treated = forms.IntegerField(
        required=False,
        min_value=1,
        max_value=49,
        label=_l("How many of them you treated"),
        help_text=_l(
            "With a partner and a friend at the table, perhaps only the friend: "
            "their equal part is the treat. Names aren't needed."
        ),
    )
    split_ways = forms.IntegerField(
        required=False,
        min_value=2,
        max_value=50,
        label=_l("Split between how many, you included"),
        help_text=_l(
            "For a quick split without names: 4 for you and three others. Each takes "
            "an equal part, yours counts as your spending and the rest is owed to you."
        ),
    )
    split_parts = PartsField(
        required=False,
        label=_l("Each one's part"),
        help_text=_l(
            "For a split that isn't equal: a name and a number each, such as "
            "“me: 2, Alex: 1”. Shares, percentages or amounts, as chosen above."
        ),
    )

    class Meta:
        model = Expense
        # Text boxes read as amounts are typed: a number box drops the comma.
        field_classes = {
            **{n: AmountField for n in ("work_part", "back_part", "back_got", "charged")},
            "rate": RatioField,
        }
        fields = [
            "description",
            "category",
            "own_category",
            "date",
            "planned",
            "actual",
            "currency",
            "covers_from",
            "covers_to",
            "is_work",
            "work_part",
            "work_for",
            "claim",
            "back_from",
            "back_part",
            "back_got",
            "back_date",
            "paid_by",
            "split_with",
            "split_mode",
            "split_parts",
            "split_unnamed",
            "split_unnamed_back",
            "split_unnamed_lost",
            "lost_with",
            "given",
            "given_amount",
            "given_table",
            "given_treated",
            "trip",
            "stay",
            "booking",
            "bucket",
            "settled_with",
            "notes",
            "purpose",
            "work_event",
            "attendees",
            "charged",
            "charged_currency",
            "rate",
        ]
        widgets = {
            "date": DATE_WIDGET,
            "covers_from": DATE_WIDGET,
            "covers_to": DATE_WIDGET,
            "back_date": DATE_WIDGET,
            "notes": forms.Textarea(attrs={"rows": 2}),
            "attendees": forms.Textarea(attrs={"rows": 2}),
            "work_for": forms.TextInput(attrs={"list": "work-for-names", "autocomplete": "off"}),
            "own_category": forms.TextInput(
                attrs={"list": "own-categories", "autocomplete": "off"}
            ),
            "split_with": forms.CheckboxSelectMultiple,
            "lost_with": forms.CheckboxSelectMultiple,
            "settled_with": forms.CheckboxSelectMultiple,
        }
        help_texts = {
            "planned": _l("What you expect to spend. Leave empty if you only track spending."),
            "actual": _l("What it cost. Leave empty while it's only a budget."),
            "is_work": _l(
                "A work cost. If it is paid back, say so under Paid back to you: it then "
                "shows as owed to you, not as your spending."
            ),
            "claim": _l(
                "For a cost someone pays back: an employer, an insurer, a business of "
                "your own, a person. Until it is back it shows as owed to you, and it "
                "never counts as your spending or as income."
            ),
        }

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        people = access.visible_people(user)
        if self.instance.pk:
            # Whoever is on it already stays on it, also when the user no
            # longer follows them or they have left the site.
            e = self.instance
            on_it = {e.paid_by_id} - {None}
            for m2m in (e.split_with, e.settled_with, e.lost_with):
                on_it.update(m2m.values_list("pk", flat=True))
            people = Person.objects.filter(Q(pk__in=people.values("pk")) | Q(pk__in=on_it))
        self.fields["paid_by"].queryset = people
        self.fields["paid_by"].empty_label = "—"
        self.fields["given"].choices = [("", _("Not for others")), *Expense.Given.choices]
        self.fields["split_with"].queryset = people.exclude(user=user)
        self.fields["settled_with"].queryset = people.exclude(user=user)
        self.fields["lost_with"].queryset = people.exclude(user=user)
        for name in ("split_mode", "split_unnamed", "split_unnamed_back", "split_unnamed_lost"):
            self.fields[name].required = False
        self.fields["split_mode"].choices = Expense._meta.get_field("split_mode").choices
        e = self.instance
        if e.pk and e.split_unnamed:
            self.initial["split_ways"] = e.split_with.count() + e.split_unnamed + 1
        if e.pk and e.split_parts:
            # By id, as the form's own boxes send them: a first name alone
            # may be two people's.
            self.initial["split_parts"] = ", ".join(f"{k}: {v}" for k, v in e.split_parts.items())
        self.fields["trip"].queryset = Trip.objects.filter(owner=user, pot=False)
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
        # A budget of the user's own to keep this under: offered once they have one.
        mine = Bucket.objects.filter(owner=user).filter(
            Q(closed=False) | Q(pk=self.instance.bucket_id)
        )
        if mine.exists():
            self.fields["bucket"].queryset = mine
            self.fields["bucket"].empty_label = _("Personal")
            self.fields["bucket"].help_text = _(
                "In a budget of its own it counts there, and not in your personal spending."
            )
        else:
            del self.fields["bucket"]
        if not self.instance.pk:
            profile = getattr(user, "profile", None)
            self.initial.setdefault("currency", profile.home_currency if profile else "EUR")
            self.initial.setdefault("paid_by", getattr(user, "person", None))

    def _clean_given(self, cleaned):
        """For others: all of it, an amount, or the parts of those treated.
        The counts are kept, so a changed cost is worked out again; a typed
        amount stays as typed."""
        if not cleaned.get("given"):
            cleaned["given_amount"] = cleaned["given_table"] = cleaned["given_treated"] = None
            return
        spent = cleaned.get("actual")
        table, treated = cleaned.get("given_table"), cleaned.get("given_treated")
        if table or treated:
            if not (table and treated):
                self.add_error(
                    "given_treated" if table else "given_table",
                    _("Give both: how many at the table, and how many of them you treated."),
                )
            elif treated >= table:
                self.add_error("given_treated", _("You are at the table too: one fewer at most."))
            else:
                cleaned["given_amount"] = None  # the counts say it
                self._treat_in_a_split(cleaned, table, treated)
        else:
            cleaned["given_table"] = cleaned["given_treated"] = None
        part = cleaned.get("given_amount")
        if part is not None and spent is not None and part > spent:
            self.add_error("given_amount", _("This is more than it cost."))

    def _treat_in_a_split(self, cleaned, table, treated):
        """A treat on a cost that is also split: the people treated are the
        ones who won't pay their part back, so nothing is counted twice."""
        named = cleaned.get("split_with") or []
        unnamed = cleaned.get("split_unnamed") or 0
        if not named and not unnamed:
            return
        if cleaned.get("lost_with") or cleaned.get("split_unnamed_lost"):
            # Said under the split who won't pay back: those parts are the treat.
            cleaned["given_table"] = cleaned["given_treated"] = None
            return
        if named or unnamed + 1 != table:
            self.add_error(
                "given_treated",
                _(
                    "This cost is split with others. Under the split, say who won't pay "
                    "their part back: those parts then count as the treat."
                ),
            )
            return
        back = cleaned.get("split_unnamed_back") or 0
        if treated > unnamed - back:
            self.add_error("given_treated", _("Fewer are left who haven't paid you back."))
            return
        cleaned["split_unnamed_lost"] = treated
        cleaned["given_table"] = cleaned["given_treated"] = None  # the split says it now

    def _clean_split(self, cleaned):
        """A split: equally unless said, with people named or only counted."""
        from decimal import Decimal, InvalidOperation

        from . import costs

        named = list(cleaned.get("split_with") or [])
        ways = cleaned.get("split_ways")
        unnamed = cleaned.get("split_unnamed") or 0
        if "split_ways" in self.data:  # the count says it all
            unnamed = max(0, ways - 1 - len(named)) if ways else 0
            if ways and ways - 1 - len(named) < 0:
                self.add_error("split_ways", _("That is fewer than you and the people you chose."))
        back = cleaned.get("split_unnamed_back") or 0
        lost = cleaned.get("split_unnamed_lost") or 0
        if back + lost > unnamed:
            if "split_unnamed_back" in self.data or "split_unnamed_lost" in self.data:
                self.add_error(
                    "split_unnamed_back", _("That is more people than share it without a name.")
                )
            back, lost = min(back, unnamed), min(lost, max(0, unnamed - back))
        mode = cleaned.get("split_mode") or "equal"
        raw = cleaned.get("split_parts")
        parts = dict(raw) if isinstance(raw, dict) else {}
        if isinstance(raw, str):
            # Between the people a semicolon, so an amount may hold a comma.
            for bit in raw.split(";") if ";" in raw else raw.split(","):
                key, colon, value = bit.rpartition(":")
                if colon and key.strip():
                    parts[key.strip()] = value.strip()
        if not named and not unnamed:
            mode = "equal"
        if mode != "equal":
            allowed = {"me": "me", str(_("me")).lower(): "me"}
            allowed |= {p.name.strip().lower(): str(p.pk) for p in named}
            allowed |= {str(p.pk): str(p.pk) for p in named}
            clean, bad = {}, False
            for key, value in parts.items():
                key = allowed.get(str(key).strip().lower())
                try:
                    number = Decimal(str(value).replace("%", "").strip())
                except InvalidOperation:
                    number = None
                if mode == "amount" and isinstance(value, str):
                    number = read_amount(value)  # "1,000" is a thousand
                if key is None or number is None or not number.is_finite():
                    bad = True
                else:
                    clean[key] = f"{number.normalize():f}"
            if unnamed:
                self.add_error("split_mode", _("People who aren't named each take an equal part."))
            elif bad or not clean:
                self.add_error(
                    "split_parts",
                    _("Write each part as a name and a number, such as “me: 2, Alex: 1”."),
                )
            elif cleaned.get("actual"):
                keys = {"me": clean.get("me"), **{p.pk: clean.get(str(p.pk)) for p in named}}
                try:
                    costs.split(cleaned["actual"], mode, keys)
                except costs.CostError as exc:
                    self.add_error("split_parts", str(exc))
            parts = clean
        else:
            parts = {}
        payer, own = cleaned.get("paid_by"), getattr(self.user, "person", None)
        if unnamed and not (payer and own and payer.pk == own.pk):
            self.add_error("split_ways", _("Name the people when someone else paid."))
        cleaned["split_mode"], cleaned["split_parts"] = mode, parts
        cleaned["split_unnamed"] = unnamed
        cleaned["split_unnamed_back"], cleaned["split_unnamed_lost"] = back, lost
        chosen = {p.pk for p in named}
        cleaned["lost_with"] = [p for p in cleaned.get("lost_with") or [] if p.pk in chosen]

    def clean_currency(self):
        value = (self.cleaned_data.get("currency") or "").strip().upper()
        if value not in CURRENCIES:
            raise forms.ValidationError(_("Use the three-letter code, e.g. EUR."))
        return value

    def clean_charged_currency(self):
        value = (self.cleaned_data.get("charged_currency") or "").strip().upper()
        if value and value not in CURRENCIES:
            raise forms.ValidationError(_("Use the three-letter code, e.g. EUR."))
        return value

    def clean(self):
        from . import money

        cleaned = super().clean()
        own = cleaned.get("own_category") or ""
        if own and money.fixed_category(own):
            cleaned["category"] = money.fixed_category(own)  # typed a fixed one's name
        cleaned["own_category"] = money.clean_own_category(self.user, own)
        cleaned["work_for"] = " ".join((cleaned.get("work_for") or "").split())
        was_work = bool(self.instance.pk and self.instance.is_work)
        if cleaned["work_for"] and not cleaned.get("is_work") and not was_work:
            # Saying who it is for says it is work: the name is never dropped.
            # Taken as paid back, as a work expense is elsewhere, unless said.
            cleaned["is_work"] = True
            cleaned["claim"] = cleaned.get("claim") or Expense.Claim.REIMBURSABLE
        if not cleaned.get("is_work"):
            cleaned["work_for"] = ""  # who it is for only means something for work
        if cleaned.get("charged") is not None and not cleaned.get("charged_currency"):
            # What a card was charged is in the home currency unless said.
            profile = getattr(self.user, "profile", None)
            cleaned["charged_currency"] = profile.home_currency if profile else "EUR"
        if cleaned.get("charged") is None:
            # Typed without its amount: ask for it. One that was there before goes
            # with the amount taken off.
            typed = cleaned.get("charged_currency") and "charged_currency" in self.changed_data
            if typed and "charged" not in self.errors:
                self.add_error(
                    "charged", _("Say how much the card was charged, or take the currency off.")
                )
            cleaned["charged_currency"] = ""
        if cleaned.get("planned") is None and cleaned.get("actual") is None:
            raise forms.ValidationError(_("Give a budget, what it cost, or both."))
        start, end = cleaned.get("covers_from"), cleaned.get("covers_to")
        if start or end:
            # One day given: it is for that day.
            start = cleaned["covers_from"] = start or end
            end = cleaned["covers_to"] = end or start
            if end < start:
                self.add_error("covers_to", _("This is before the day it starts."))
            elif (end - start).days > 3660:
                self.add_error("covers_to", _("Ten years at most."))
        part = cleaned.get("work_part")
        if part is not None:
            whole = cleaned.get("actual")
            if not cleaned.get("is_work") or part == whole:
                cleaned["work_part"] = None  # all of it, or none of it
            elif whole is None:
                self.add_error("work_part", _("Say what it cost first."))
            elif part <= 0 or part > whole:
                self.add_error("work_part", _("More than nothing, and no more than it cost."))
        for name in ("planned", "actual"):
            if cleaned.get(name) is not None and cleaned[name] < 0:
                self.add_error(name, _("Use a positive amount (refunds: lower the amount)."))
        self._clean_back(cleaned)
        self._clean_split(cleaned)
        self._clean_given(cleaned)
        return cleaned

    def _clean_back(self, cleaned):
        """What comes back: only for a cost that is paid back, and never more
        than it cost or than was expected."""
        cleaned["back_from"] = " ".join((cleaned.get("back_from") or "").split())
        if not cleaned.get("claim"):
            cleaned.update(back_from="", back_part=None, back_got=None, back_date=None)
            return
        whole = cleaned.get("actual")
        part = cleaned.get("back_part")
        if cleaned.get("is_work"):
            part = cleaned["back_part"] = None  # a work cost comes back for its work part
        elif part is not None:
            if part == whole:
                part = cleaned["back_part"] = None
            elif whole is None:
                self.add_error("back_part", _("Say what it cost first."))
            elif part <= 0 or part > whole:
                self.add_error("back_part", _("More than nothing, and no more than it cost."))
        got = cleaned.get("back_got")
        if got is not None:
            expected = (cleaned.get("work_part") if cleaned.get("is_work") else part) or whole
            if whole is None:
                self.add_error("back_got", _("Say what it cost first."))
            elif got < 0 or (expected is not None and got > expected):
                self.add_error(
                    "back_got", _("No less than nothing, and no more than was to come back.")
                )
        if (
            cleaned.get("claim") != Expense.Claim.REIMBURSED
            and got is None
            and cleaned.get("back_date")
        ):
            cleaned["back_date"] = None  # nothing has come back yet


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
        widgets = {
            "passport_expiry": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "nationalities": forms.TextInput(attrs={"data-picker": "countries"}),
        }

    def clean_nationalities(self):
        raw = self.cleaned_data["nationalities"].replace(",", " ").upper().split()
        # A passport is a state's: GB, never England, and never a code nobody uses.
        bad = [c for c in raw if len(c) != 2 or countries.iso(c) != c or c not in countries.ALL]
        if bad:
            raise forms.ValidationError(_("Use two-letter country codes, e.g. ZA, GB."))
        return ", ".join(dict.fromkeys(raw))

    def clean(self):
        """A date for each passport, sent as expiry_<code>: kept only for the
        nationalities given, and left as it was where the field isn't sent."""
        cleaned = super().clean()
        codes = (cleaned.get("nationalities") or "").replace(",", " ").split()
        kept = {
            c: d for c, d in (self.instance.passport_expiries or {}).items() if c in codes and d
        }
        for code in codes:
            name = f"expiry_{code}"
            if name not in self.data:
                continue
            raw = str(self.data.get(name) or "").strip()
            if not raw:
                kept.pop(code, None)
                continue
            try:
                kept[code] = date.fromisoformat(raw).isoformat()
            except ValueError:
                self.add_error(
                    None,
                    _("The passport date for %(code)s isn't a date (year-month-day).")
                    % {"code": code},
                )
        self.passport_expiries = kept
        return cleaned

    def save(self, commit=True):
        self.instance.passport_expiries = getattr(self, "passport_expiries", {})
        return super().save(commit)

    def clean_home_airports(self):
        raw = self.cleaned_data["home_airports"].replace(",", " ").upper().split()
        if any(len(c) != 3 or not c.isalpha() for c in raw):
            raise forms.ValidationError(_("Use three-letter airport codes, e.g. CPT, LIS."))
        return ", ".join(dict.fromkeys(raw))


class OwnStepForm(forms.Form):
    """One of the user's own steps before a trip (travel.findings.save_own)."""

    title = forms.CharField(max_length=200, label=_l("What to do"))
    due = forms.DateField(required=False, label=_l("By"), widget=DATE_WIDGET)
    where = forms.ChoiceField(required=False, label=_l("For"))
    detail = forms.CharField(
        required=False,
        max_length=4000,
        label=_l("Note"),
        help_text=_l("Only you see this."),
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, *args, user, **kwargs):
        from django.utils import timezone

        from . import agent, agent_rules, trips

        super().__init__(*args, **kwargs)
        today = timezone.localdate()
        upcoming, _past = trips.list_trips(user)
        self.trips = {f"trip:{s.trip.pk}": s.trip for s in upcoming}
        self.stays = {f"stay:{s.pk}": s for s in agent.my_stays(user, today)}
        # Whatever it is on already stays in the list, also once that is past.
        for key in (self.initial.get("where"), (self.data or {}).get("where")):
            kind, _sep, pk = (key or "").partition(":")
            if kind == "trip" and pk.isdigit() and key not in self.trips:
                trip = Trip.objects.filter(owner=user, pot=False, pk=pk).first()
                if trip:
                    self.trips[key] = trip
            elif kind == "stay" and pk.isdigit() and key not in self.stays:
                stay = agent_rules.my_stays(user).filter(pk=pk).first()
                if stay:
                    self.stays[key] = stay
        self.fields["where"].choices = [
            ("", _("No trip in particular")),
            *[(key, trip.title) for key, trip in self.trips.items()],
            *[(key, stay.label) for key, stay in self.stays.items()],
        ]

    def target(self) -> dict:
        where = self.cleaned_data.get("where", "")
        return {"trip": self.trips.get(where), "stay": self.stays.get(where)}
