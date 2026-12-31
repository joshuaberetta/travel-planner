"""Visas a traveller holds, sealed, and what each country asks of a passport,
which is about the two countries and nobody in particular."""

from django.conf import settings
from django.db import models

from . import wall
from .codes import CodeMixin
from .sealing import SealedData


class HeldVisa(CodeMixin, models.Model):
    """One visa or permit, of the owner or of a contact of theirs. What it is
    for, its dates and the passport it is in are all sealed: see
    travel/held_visas.py for what is in `data`. Only its owner ever reads it,
    never the contact."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    # Goes with the contact when they are deleted.
    person = models.ForeignKey("travel.Person", models.CASCADE, related_name="+")
    code = models.CharField(max_length=8, unique=True, editable=False)
    data = SealedData()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.code  # never what it is: this is what ends up in logs and error reports


class VisaRules(models.Model):
    """What a country asks of the passport of another, looked up by the
    research agent from official sources: shared by everyone, like a place
    brief."""

    destination = models.CharField(max_length=10)  # a country, or "schengen"
    passport = models.CharField(max_length=2)
    rule = models.JSONField(default=dict)  # see travel/visa_rules.py
    sources = models.JSONField(default=list)
    checked_at = models.DateTimeField()
    # When research last tried to look it up, whether or not it found anything.
    # With nothing kept beside it, a try that found no official source.
    tried_at = models.DateTimeField(null=True, blank=True)
    # When a look-up last broke off before it could say anything: tried again.
    failed_at = models.DateTimeField(null=True, blank=True)
    # Looked up because a made-up test account asked: only they ever see it.
    for_test = models.BooleanField(default=False, editable=False)

    objects = wall.RealContent()
    all_rows = models.Manager()  # noqa: DJ012

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["destination", "passport", "for_test"], name="visa_rules_one_a_pair"
            ),
        ]

    def __str__(self):
        return f"{self.destination} for {self.passport}"
