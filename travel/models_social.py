"""Travelling with friends, beyond plans (milestone S): where someone is
right now, if they choose to say, and tips about places they've been.

Who has travelled with whom isn't stored: it follows from group trips and
from the companions on stays (see travel.together). Who may see what is
decided in travel.now and travel.tips only.
"""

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


class Tip(models.Model):
    """One recommendation about a place, by someone who has been there. Kept
    in parts (where, what kind, the name of the thing, why) so suggestions
    can draw on it. Seen by the people who may see the author's travel
    history, and by whoever asked for it."""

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
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["country", "city", "-created"]
        indexes = [models.Index(fields=["country"])]

    def __str__(self):
        return f"{self.title} ({self.country})"
