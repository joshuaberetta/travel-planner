"""How long someone may stay: the last legal day a person typed in from
their passport stamp or visa. Private to whoever entered it, and never
shown to followers, on shared pages or to the traveller's own account."""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l


class StayPermit(models.Model):
    """One traveller's last legal day for a visit. It sits on one stay and
    covers the whole visit that stay belongs to (see travel.visa.runs). What
    the person typed always beats any general rule. No document numbers."""

    class Basis(models.TextChoices):
        STAMP = "stamp", _l("Entry stamp")
        VISA = "visa", _l("Visa")
        EXTENSION = "extension", _l("Extension")
        PERMIT = "permit", _l("Residence or other permit")
        OTHER = "other", _l("Something else")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="stay_permits"
    )
    stay = models.ForeignKey("travel.Stay", on_delete=models.CASCADE, related_name="permits")
    person = models.ForeignKey(
        "travel.Person", on_delete=models.CASCADE, related_name="stay_permits"
    )
    last_day = models.DateField(_l("Last legal day"))
    basis = models.CharField(max_length=10, choices=Basis.choices, default=Basis.STAMP)
    note = models.CharField(max_length=120, blank=True)
    # The day it replaced, when it was moved later: an extension.
    previous_last_day = models.DateField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "stay", "person"], name="one_permit_per_stay_and_person"
            )
        ]

    def __str__(self):
        return f"{self.person}: {self.last_day}"
