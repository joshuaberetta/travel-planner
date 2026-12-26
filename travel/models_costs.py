"""Shared costs on a group trip: who paid, and how it is split.

Separate from `Expense`, which is one person's private budget and spending.
A `TripCost` belongs to the trip and every joined member sees it. Rules are
in travel/costs.py.
"""

import secrets

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l

from .models import Expense

MAX_RECEIPTS = 3


def receipt_path(instance, filename) -> str:
    # A random name: the address of a receipt gives nothing away, and the
    # view that serves it checks membership anyway.
    return f"receipts/{instance.cost.trip.code}/{secrets.token_urlsafe(16)}.jpg"


class PotLabel(models.Model):
    """A trip label in a shared pot ("Lisbon in March"): a name and, if known,
    dates. Trips are private to each person, so a pot keeps its own labels,
    which all its members see."""

    trip = models.ForeignKey("travel.Trip", on_delete=models.CASCADE, related_name="labels")
    name = models.CharField(max_length=80)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date", "name", "pk"]
        constraints = [models.UniqueConstraint(fields=["trip", "name"], name="one_label_per_name")]

    def __str__(self):
        return self.name


class TripCost(models.Model):
    """One thing paid for on a group trip, or a payment between two members
    to settle up (`is_payment`: from `paid_by` to the one member with a share)."""

    class Split(models.TextChoices):
        EQUAL = "equal", _l("Equally")
        SHARES = "shares", _l("By shares")
        PERCENT = "percent", _l("By percentage")
        AMOUNT = "amount", _l("By amount")

    trip = models.ForeignKey("travel.Trip", on_delete=models.CASCADE, related_name="costs")
    description = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3)
    date = models.DateField()
    category = models.CharField(
        max_length=12, choices=Expense.Kind.choices, default=Expense.Kind.OTHER
    )
    own_category = models.CharField(max_length=40, blank=True)
    paid_by = models.ForeignKey(
        "travel.TripMember", on_delete=models.CASCADE, related_name="costs_paid"
    )
    split = models.CharField(max_length=8, choices=Split.choices, default=Split.EQUAL)
    is_payment = models.BooleanField(default=False)
    label = models.ForeignKey(
        PotLabel, null=True, blank=True, on_delete=models.SET_NULL, related_name="costs"
    )
    notes = models.TextField(blank=True)
    # What the card was charged, when it is known ("50 GEL, card charged 18.00
    # USD"): used instead of a rate to count this cost in the pot's currency.
    charged = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    charged_currency = models.CharField(max_length=3, blank=True)
    # In a pot: the member's own saved booking this cost is the price of. The
    # booking stays private; its price then counts in their budget as their
    # share of this cost, not in full.
    booking = models.ForeignKey(
        "travel.Booking", null=True, blank=True, on_delete=models.SET_NULL, related_name="pot_costs"
    )
    external_ref = models.CharField(
        max_length=200,
        blank=True,
        help_text=_l(
            "Where it came from, such as an email's message id: the same reference "
            "updates this cost instead of adding another."
        ),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    # In a pot, removing a cost can be undone: it is kept, out of every list,
    # total and balance, until it is put back.
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-pk"]
        indexes = [models.Index(fields=["trip", "date"])]

    def __str__(self):
        return f"{self.description} ({self.amount} {self.currency})"


class TripCostShare(models.Model):
    """One member's part of a cost. `weight` is what was entered (shares, a
    percentage or an amount; empty for an equal split); `amount` is what it
    comes to. The amounts of a cost's shares always add up to the cost."""

    cost = models.ForeignKey(TripCost, on_delete=models.CASCADE, related_name="shares")
    member = models.ForeignKey(
        "travel.TripMember", on_delete=models.CASCADE, related_name="cost_shares"
    )
    weight = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["cost", "member"], name="one_share_per_member")
        ]

    def __str__(self):
        return f"{self.member_id}: {self.amount}"


class TripReceipt(models.Model):
    """A photo of a receipt. Stored re-encoded as JPEG (see costs.add_receipt)
    and only ever served to the trip's members."""

    cost = models.ForeignKey(TripCost, on_delete=models.CASCADE, related_name="receipts")
    image = models.FileField(upload_to=receipt_path, max_length=200)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.image.name
