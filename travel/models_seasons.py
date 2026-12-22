"""The season bank: for well-known destinations, what each month is like.

Shared by everyone and about places only, never about anyone's plans. Filled
with starter notes (travel/seasons_data.py), then checked and extended by the
research agent and by travellers' assistants, with sources. Used to suggest
where to go in a gap (travel/seasons.py) and in the newsletter.
"""

from django.db import models


class Destination(models.Model):
    class Kind(models.TextChoices):
        CITY = "city", "City"
        REGION = "region", "Region"
        COUNTRY = "country", "Country"

    class Cost(models.TextChoices):
        BUDGET = "budget", "Easy on the budget"
        MIDDLE = "middle", "Middling"
        PRICEY = "pricey", "Expensive"

    class By(models.TextChoices):
        STARTER = "starter", "Starter notes"
        AGENT = "agent", "Research agent"
        CONNECTOR = "connector", "A traveller's assistant"

    name = models.CharField(max_length=120, unique=True)
    country = models.CharField(max_length=2)
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.REGION)
    lat = models.FloatField()
    lng = models.FloatField()
    pitch = models.CharField(max_length=400, help_text="Why go, in a sentence or two.")
    climate = models.CharField(max_length=400, blank=True, help_text="How the year goes.")
    tags = models.JSONField(default=list, help_text="From seasons.TAGS.")
    cost = models.CharField(max_length=6, choices=Cost.choices, default=Cost.MIDDLE)
    sources = models.JSONField(default=list, blank=True)
    researched_by = models.CharField(max_length=10, choices=By.choices, default=By.STARTER)
    checked_at = models.DateTimeField(
        null=True, blank=True, help_text="Empty for starter notes not yet checked against sources."
    )
    place = models.ForeignKey(
        "travel.Place", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class SeasonNote(models.Model):
    """One month at a destination."""

    class Rating(models.TextChoices):
        BEST = "best", "The best time"
        GOOD = "good", "A good time"
        FAIR = "fair", "Fine, with drawbacks"
        AVOID = "avoid", "Better avoided"

    class Crowds(models.TextChoices):
        QUIET = "quiet", "Quiet"
        MODERATE = "moderate", "Moderate"
        BUSY = "busy", "Busy"

    class Prices(models.TextChoices):
        LOW = "low", "Lower than usual"
        USUAL = "usual", "Usual"
        HIGH = "high", "Higher than usual"

    destination = models.ForeignKey(Destination, on_delete=models.CASCADE, related_name="months")
    month = models.PositiveSmallIntegerField()
    rating = models.CharField(max_length=5, choices=Rating.choices)
    crowds = models.CharField(max_length=8, choices=Crowds.choices, default=Crowds.MODERATE)
    prices = models.CharField(max_length=5, choices=Prices.choices, default=Prices.USUAL)
    weather = models.CharField(max_length=200, blank=True)
    highlight = models.CharField(
        max_length=300, blank=True, help_text="A festival, a season, something to do."
    )

    class Meta:
        ordering = ["destination", "month"]
        constraints = [
            models.UniqueConstraint(fields=["destination", "month"], name="one_note_per_month"),
            models.CheckConstraint(
                condition=models.Q(month__gte=1, month__lte=12), name="season_month_1_to_12"
            ),
        ]

    def __str__(self):
        return f"{self.destination} in month {self.month}: {self.rating}"
