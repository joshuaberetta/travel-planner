"""Budgets: what the user means to spend, for a trip or for every month,
overall or for one category. Private to their owner. What was spent comes
from the expenses and bookings; a budget is only the figure to hold it to."""

from django.conf import settings
from django.db import models
from django.db.models import Q


class Budget(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="budgets"
    )
    # For one trip; or, with no trip, for every month from `starts` on.
    trip = models.ForeignKey(
        "travel.Trip", on_delete=models.CASCADE, null=True, blank=True, related_name="budgets"
    )
    # One of the fixed categories, or one of the user's own. Neither: overall.
    category = models.CharField(max_length=12, blank=True)
    own_category = models.CharField(max_length=40, blank=True)
    # Empty on a monthly line: this budget stops with that month.
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3)
    # Monthly only: the first day of the first month it holds for. A change
    # is a new line from this month, so past months keep what they had.
    starts = models.DateField(null=True, blank=True)
    changed = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "trip", "category", "own_category"],
                condition=Q(trip__isnull=False),
                name="one_trip_budget_each",
            ),
            models.UniqueConstraint(
                fields=["owner", "category", "own_category", "starts"],
                condition=Q(trip__isnull=True),
                name="one_monthly_budget_each",
            ),
        ]

    def __str__(self):
        return f"budget {self.pk}"

    @property
    def key(self) -> str:
        return self.own_category or self.category
