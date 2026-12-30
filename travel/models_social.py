"""Travelling with friends, beyond plans (milestone S): where someone is
right now, if they choose to say, and tips about places they've been.

Who has travelled with whom isn't stored: it follows from group trips and
from the companions on stays (see travel.together). Who may see what is
decided in travel.now and travel.tips only.
"""

import secrets

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l


class CurrentPlace(models.Model):
    """Whether someone shows the city they're in, and how it is worked out.
    Off until they switch it on. Only ever a city: a device's position is
    never stored (see travel.now.locate)."""

    class Mode(models.TextChoices):
        OFF = "off", _l("Don't show")
        PLANS = "plans", _l("From my plans")
        MANUAL = "manual", _l("A city I set")

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="current_place"
    )
    mode = models.CharField(max_length=6, choices=Mode.choices, default=Mode.OFF)
    place = models.ForeignKey(
        "travel.Place", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    note = models.CharField(max_length=120, blank=True, help_text=_l("e.g. “here till Friday”"))
    set_at = models.DateTimeField(null=True, blank=True)
    until = models.DateField(
        null=True, blank=True, help_text=_l("A city set by hand stops showing after this day.")
    )
    # The country followers were last told about (travel/whereabouts.py). None
    # until the job has looked once: what it first finds is noted, not announced.
    told_country = models.CharField(max_length=2, null=True, blank=True, editable=False)

    def __str__(self):
        return f"{self.user}: {self.mode}"


class TipRequest(models.Model):
    """`asker` asks `asked` what they'd recommend in a country `asked` has
    been to. Only possible while `asker` may see `asked`'s travel history."""

    class Status(models.TextChoices):
        OPEN = "open", _l("Waiting")
        ANSWERED = "answered", _l("Answered")
        DECLINED = "declined", _l("Nothing to add")

    asker = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tip_requests_sent"
    )
    asked = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tip_requests"
    )
    country = models.CharField(max_length=2, help_text="ISO 3166-1 alpha-2")
    city = models.CharField(max_length=120, blank=True)
    message = models.CharField(max_length=500)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    created = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]
        indexes = [models.Index(fields=["asked", "status"])]

    def __str__(self):
        return f"{self.asker} asks {self.asked} about {self.country}"


def _spot_code() -> str:
    return secrets.token_urlsafe(12)


class Spot(models.Model):
    """One real place that people's tips and stars are about. It is what two
    people share when one saves a place from the other: each keeps a Tip of
    their own on it, with their own words, notes and lists. A spot is only
    ever shared by someone saving it from a tip they can see; two places are
    never matched by name or nearness. Its details are those of the first
    star and follow that star's edits only while nobody else has saved it."""

    code = models.CharField(max_length=24, unique=True, default=_spot_code, editable=False)
    name = models.CharField(max_length=120)
    city = models.CharField(max_length=120, blank=True)
    country = models.CharField(max_length=2)
    lat = models.FloatField(null=True, blank=True)
    lng = models.FloatField(null=True, blank=True)
    link = models.URLField(blank=True)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Tip(models.Model):
    """One recommendation about a place: somewhere the author has been, or
    (been=False) somewhere they were told about and want to go. Kept in parts
    (where, what kind, the name of the thing, why) so suggestions can draw on
    it. One they have been to is seen by the people who may see their travel
    history, and by whoever asked for it; one they haven't is theirs alone.
    Either can be put on a list and shared by link (PlaceList). The private
    note and who recommended it never leave the author."""

    class Kind(models.TextChoices):
        EAT = "eat", _l("Eat and drink")
        STAY = "stay", _l("Where to stay")
        DO = "do", _l("See and do")
        AREA = "area", _l("Neighbourhood")
        PRACTICAL = "practical", _l("Getting around and practical")
        AVOID = "avoid", _l("Skip this")

    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tips"
    )
    country = models.CharField(max_length=2, help_text="ISO 3166-1 alpha-2")
    city = models.CharField(max_length=120, blank=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.DO)
    title = models.CharField(max_length=120, help_text=_l("The name of the place or thing."))
    body = models.TextField(max_length=1000, blank=True)
    link = models.URLField(blank=True)
    request = models.ForeignKey(
        TipRequest, null=True, blank=True, on_delete=models.SET_NULL, related_name="tips"
    )
    # The real place this is about, shared with whoever saved it from here.
    spot = models.ForeignKey(
        Spot, null=True, blank=True, on_delete=models.SET_NULL, related_name="stars"
    )
    # Where the pin goes on a map. Without it the place is only listed.
    lat = models.FloatField(null=True, blank=True)
    lng = models.FloatField(null=True, blank=True)
    # Google's own id for the place, so that "Open in maps" opens exactly it.
    google_place_id = models.CharField(max_length=255, blank=True, default="", db_default="")
    been = models.BooleanField(default=True)
    recommended_by = models.CharField(max_length=120, blank=True)
    private_note = models.TextField(max_length=1000, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["country", "city", "-created"]
        indexes = [models.Index(fields=["country"])]
        constraints = [
            models.UniqueConstraint(
                fields=["author", "spot"],
                condition=models.Q(spot__isnull=False),
                name="one_star_per_person_and_spot",
            )
        ]

    def __str__(self):
        return f"{self.title} ({self.country})"


class PlaceList(models.Model):
    """A named list of someone's starred places, such as "Cape Town". Private
    until its owner makes a link for it; whoever has the link reads the list
    without an account (travel.starred.public). The link can be replaced or
    switched off."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="place_lists"
    )
    name = models.CharField(max_length=80)
    intro = models.CharField(max_length=300, blank=True)
    places = models.ManyToManyField(Tip, blank=True, related_name="lists")
    token = models.CharField(max_length=64, null=True, blank=True, unique=True, editable=False)
    shared_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="place_list_name_per_owner")
        ]

    def __str__(self):
        return self.name


class NoteRecipient(models.Model):
    """Someone who gets the owner's travel-day notes by email: "setting off"
    and "arrived". They need no account, and nothing goes to them beyond one
    question until they say yes from the link in it (see travel.notes)."""

    class Status(models.TextChoices):
        ASKED = "asked", _l("Asked")
        YES = "yes", _l("Gets your notes")
        STOPPED = "stopped", _l("Said no")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="note_recipients"
    )
    name = models.CharField(max_length=80)
    email = models.EmailField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ASKED)
    asked_at = models.DateTimeField(null=True, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "email"], name="one_note_recipient_per_email")
        ]

    def __str__(self):
        return f"{self.name} ({self.owner})"


class TravelNote(models.Model):
    """A note that went out, or the day-before email to the traveller: kept so
    nothing is sent twice, and so the traveller sees what was said."""

    class Kind(models.TextChoices):
        LEAVING = "leaving", _l("Setting off")
        ARRIVED = "arrived", _l("Arrived")
        BEFORE = "before", _l("Day before")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="travel_notes"
    )
    kind = models.CharField(max_length=8, choices=Kind.choices)
    booking = models.ForeignKey(
        "travel.Booking", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    stay = models.ForeignKey(
        "travel.Stay", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    text = models.CharField(max_length=300)
    sent_to = models.PositiveSmallIntegerField(default=0)
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-sent_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "booking"],
                condition=models.Q(booking__isnull=False),
                name="one_note_per_booking",
            ),
            models.UniqueConstraint(
                fields=["kind", "stay"],
                condition=models.Q(stay__isnull=False),
                name="one_note_per_stay",
            ),
        ]

    def __str__(self):
        return f"{self.owner}: {self.text}"
