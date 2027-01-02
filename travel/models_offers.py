"""Which plans kept for a contact were offered, and to which account."""

from django.conf import settings
from django.db import models
from django.db.models import Q


class ContactOffer(models.Model):
    """One stay or event noted for a contact, offered as a copy to the account
    the contact was linked to then. Kept per account: a contact linked to
    someone else since has offered that person nothing."""

    contact = models.ForeignKey("travel.Person", on_delete=models.CASCADE, related_name="offers")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="contact_offers"
    )
    stay = models.ForeignKey(
        "travel.Stay", null=True, blank=True, on_delete=models.CASCADE, related_name="offers"
    )
    event = models.ForeignKey(
        "travel.Event", null=True, blank=True, on_delete=models.CASCADE, related_name="offers"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["contact", "user", "stay"], name="offer_stay_once"),
            models.UniqueConstraint(fields=["contact", "user", "event"], name="offer_event_once"),
            models.CheckConstraint(
                condition=Q(stay__isnull=False, event=None) | Q(stay=None, event__isnull=False),
                name="offer_of_one_plan",
            ),
        ]

    def __str__(self):
        return f"{self.stay or self.event} offered to {self.user}"
