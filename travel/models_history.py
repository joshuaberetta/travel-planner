"""Travel history: the countries and cities someone has been to. Kept apart
from plans: a tick on a list, with no dates needed. Countries of past stays
count too, without being stored here (see travel.history)."""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l


class VisitedCountry(models.Model):
    class Status(models.TextChoices):
        VISITED = "visited", _l("Visited")
        LIVED = "lived", _l("Lived there")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="visited_countries"
    )
    country = models.CharField(max_length=2, help_text="ISO 3166-1 alpha-2")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.VISITED)
    year = models.PositiveSmallIntegerField(null=True, blank=True, help_text=_l("First time there"))
    note = models.CharField(max_length=200, blank=True, help_text=_l("Cities, regions, a memory"))
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["country"]
        constraints = [
            models.UniqueConstraint(fields=["user", "country"], name="one_visit_per_country")
        ]

    def __str__(self):
        return f"{self.user}: {self.country}"


class VisitedCity(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="visited_cities"
    )
    place = models.ForeignKey("travel.Place", on_delete=models.CASCADE, related_name="+")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["place__country", "place__name"]
        constraints = [models.UniqueConstraint(fields=["user", "place"], name="one_visit_per_city")]

    def __str__(self):
        return f"{self.user}: {self.place}"
