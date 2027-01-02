"""Packing lists: what someone takes along on a trip or a stay.

A list is its maker's alone. Nobody who follows them, is on the same trip or
has a link ever sees one: travel/packing.py reads them by owner only."""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l

from .codes import CodeMixin


class PackingList(CodeMixin, models.Model):
    code = models.CharField(max_length=8, unique=True, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="packing_lists"
    )
    name = models.CharField(max_length=80)
    # Kept to start other lists from: nothing on it is ever ticked.
    template = models.BooleanField(default=False)
    # What it is for: one of the two, or neither. It outlives both.
    trip = models.ForeignKey(
        "travel.Trip", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    stay = models.ForeignKey(
        "travel.Stay", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated", "-pk"]

    def __str__(self):
        return self.name


class PackingItem(models.Model):
    class Group(models.TextChoices):
        CLOTHES = "clothes", _l("Clothes")
        TOILETRIES = "toiletries", _l("Toiletries")
        DOCUMENTS = "documents", _l("Documents")
        ELECTRONICS = "electronics", _l("Electronics")
        OTHER = "other", _l("Other")

    packing_list = models.ForeignKey(PackingList, on_delete=models.CASCADE, related_name="items")
    name = models.CharField(max_length=120)
    quantity = models.PositiveSmallIntegerField(null=True, blank=True)
    group = models.CharField(max_length=12, choices=Group.choices, default=Group.OTHER)
    packed = models.BooleanField(default=False)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.name
