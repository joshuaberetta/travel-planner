"""Budgets: what the user means to spend, for a trip or for every month,
overall or for one category. Private to their owner. What was spent comes
from the expenses and bookings; a budget is only the figure to hold it to."""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _l

from .codes import CodeMixin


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


class Bucket(models.Model):
    """A budget of the user's own beside the personal one: "Business",
    "Wedding". An expense put in it counts there and nowhere else. Private
    to its owner."""

    class Period(models.TextChoices):
        MONTH = "month", _l("Every month")
        TOTAL = "total", _l("One total")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="buckets"
    )
    name = models.CharField(max_length=40)
    period = models.CharField(max_length=5, choices=Period.choices, default=Period.MONTH)
    # Empty: only a place to keep these costs apart, with nothing to hold them to.
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3)
    # Done with (the wedding is over): kept with its costs, offered nowhere.
    closed = models.BooleanField(default=False)
    # A business's budget: the costs it pays back to the owner are its own
    # costs all the same, so they count here (and never as the owner's).
    counts_back = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["closed", "name", "pk"]
        constraints = [
            models.UniqueConstraint(Lower("name"), "owner", name="one_bucket_per_name"),
        ]

    def __str__(self):
        return self.name


class Loan(CodeMixin, models.Model):
    """Money the owner lent: to a business of their own, or to a person. It
    is never spending, and what comes back is never income. Private."""

    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="loans"
    )
    to = models.CharField(_l("Lent to"), max_length=80)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3)
    date = models.DateField()
    note = models.CharField(max_length=200, blank=True)
    # The rest will not come back: no longer owed. Still not spending.
    written_off = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-pk"]

    def __str__(self):
        return f"{self.to}: {self.amount} {self.currency}"


class LoanRepayment(models.Model):
    loan = models.ForeignKey(Loan, on_delete=models.CASCADE, related_name="repayments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    date = models.DateField()
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["date", "pk"]

    def __str__(self):
        return f"{self.amount} on {self.date}"
