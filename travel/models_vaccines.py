"""Travel vaccinations: what the traveller has had, sealed, and what each
country asks for, which is about the country and nobody in it."""

from django.conf import settings
from django.db import models

from . import wall
from .codes import CodeMixin
from .sealing import SealedData


class SealMark(models.Model):
    """One row, sealed with the key everything else is sealed with (sealing.py)."""

    sealed = models.TextField()

    def __str__(self):
        return "seal mark"


class VaccineDose(CodeMixin, models.Model):
    """One dose of one vaccine, as the traveller has it on their card. All of
    it is sealed, the vaccine and its dates too: see travel/vaccines.py for what
    is in `data`. Only its owner ever reads it."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    code = models.CharField(max_length=8, unique=True, editable=False)
    data = SealedData()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.code  # never what it is: this is what ends up in logs and error reports


class VaccineRules(models.Model):
    """What one country asks of those who arrive, and what is recommended for
    going there, looked up by the research agent from official sources. About
    the country and nobody in it: shared by everyone, like a place brief."""

    country = models.CharField(max_length=2)
    rules = models.JSONField(default=list)  # see travel/vaccine_rules.py
    sources = models.JSONField(default=list)
    checked_at = models.DateTimeField()
    # When research last tried to look it up, whether or not it found anything.
    # With nothing kept beside it, a try that found no official source.
    tried_at = models.DateTimeField(null=True, blank=True)
    # When a look-up last broke off before it could say anything: tried again.
    failed_at = models.DateTimeField(null=True, blank=True)
    # What the source advises beside vaccines, such as malaria tablets.
    note = models.TextField(blank=True, default="")
    # Looked up because a made-up test account asked: only they ever see it.
    for_test = models.BooleanField(default=False, editable=False)

    objects = wall.RealContent()
    all_rows = models.Manager()  # noqa: DJ012

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["country", "for_test"], name="vaccine_rules_one_a_country"
            ),
        ]

    def __str__(self):
        return self.country


class HealthConsent(models.Model):
    """That someone agreed to their vaccinations, or their insurance claims,
    being stored, and when. Asked with the first entry of each kind, and gone
    again when the last one is deleted: see travel/health_consent.py."""

    class Kind(models.TextChoices):
        VACCINATIONS = "vaccinations", "Vaccinations"
        CLAIMS = "claims", "Insurance claims"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    given_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "kind"], name="health_consent_one_a_kind")
        ]

    def __str__(self):
        return f"{self.kind} · {self.given_at:%Y-%m-%d}"
