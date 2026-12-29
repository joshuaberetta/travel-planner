"""Guides (milestone M). The part about a place and a season is shared by
every traveller, like a place brief; see travel/guides.py."""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l

from . import wall


class PlaceGuide(models.Model):
    """A short guidebook chapter on one city in one season, in one language:
    about the place, never about anyone's plans, so every traveller going
    there then reads the same one."""

    class By(models.TextChoices):
        AGENT = "agent", _l("Research agent")
        CONNECTOR = "connector", "A traveller's assistant"

    country = models.CharField(max_length=2)
    city = models.CharField(max_length=120)
    city_key = models.CharField(max_length=120, editable=False)
    season = models.CharField(max_length=8)  # guides.SEASONS
    language = models.CharField(max_length=5, default="en")
    sections = models.JSONField(default=dict)  # guides.SECTIONS key -> text
    phrases = models.JSONField(default=list)  # [{"phrase", "meaning", "say"}]
    phrase_language = models.CharField(max_length=60, blank=True)
    sources = models.JSONField(default=list)
    checked_at = models.DateTimeField()
    researched_by = models.CharField(max_length=10, choices=By.choices)
    # Whose assistant wrote it: they may correct it while it is still recent.
    # Never shown; a guide is about the place, not about who went there.
    written_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="guides_written",
    )
    updated = models.DateTimeField(auto_now=True)
    # Written because a made-up test account asked: only they ever see it.
    for_test = models.BooleanField(default=False, editable=False)

    objects = wall.RealContent()
    all_rows = models.Manager()  # noqa: DJ012

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["country", "city_key", "season", "language", "for_test"],
                name="guide_unique_place_side",
            ),
        ]

    def __str__(self):
        return f"{self.city}, {self.country} ({self.season}, {self.language})"

    def save(self, *args, **kwargs):
        self.country = self.country.upper()
        self.city_key = self.city.strip().casefold()
        super().save(*args, **kwargs)


class GuideRequest(models.Model):
    """Someone asked for a guide that isn't written yet. Answered in the
    background; the page polls."""

    class Status(models.TextChoices):
        WORKING = "working", _l("Working")
        DONE = "done", _l("Done")
        FAILED = "failed", _l("Failed")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="guide_requests"
    )
    country = models.CharField(max_length=2)
    city = models.CharField(max_length=120)
    season = models.CharField(max_length=8)
    language = models.CharField(max_length=5, default="en")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.WORKING)
    error = models.CharField(max_length=300, blank=True)
    run = models.ForeignKey(
        "travel.AgentRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return f"{self.city}, {self.country} ({self.season}) for {self.user}"


class DecisionResearch(models.Model):
    """One round of research on an undecided plan: the built-in agent rates
    each open option on the priorities the traveller ticked. The ratings
    themselves are OptionRating rows; this is the record of the asking."""

    class Status(models.TextChoices):
        WORKING = "working", _l("Working")
        DONE = "done", _l("Done")
        FAILED = "failed", _l("Failed")

    decision = models.ForeignKey(
        "travel.Decision", on_delete=models.CASCADE, related_name="research"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="decision_research"
    )
    priorities = models.JSONField(default=list)  # ids of the priorities sent
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.WORKING)
    error = models.CharField(max_length=300, blank=True)
    summary = models.CharField(max_length=600, blank=True)
    saved = models.PositiveSmallIntegerField(default=0)
    kept = models.PositiveSmallIntegerField(default=0)  # the traveller's own, left alone
    run = models.ForeignKey(
        "travel.AgentRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return f"Research on {self.decision} ({self.status})"
