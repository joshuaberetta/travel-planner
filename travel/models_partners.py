"""Travel partners: two people who edit chosen stays and trips together.

Accepting opens nothing. Each owner then says which of their own stays and
trips the other may edit (`EditedTogether`). What that lets someone do is
decided in travel/access.py and travel/partners.py only. Ending it deletes the
`Partnership`, and with it every right it gave.
"""

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class Partnership(models.Model):
    """One person asked another, who may have accepted (`accepted`)."""

    asker = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="partners_asked"
    )
    asked = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="partner_requests"
    )
    created = models.DateTimeField(auto_now_add=True)
    accepted = models.DateTimeField(null=True, blank=True)
    # Each one's own choice: their new stays with both of them on are edited together.
    asker_new = models.BooleanField(default=False)
    asked_new = models.BooleanField(default=False)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["asker", "asked"], name="partner_once"),
            models.CheckConstraint(condition=~Q(asker=F("asked")), name="partner_not_self"),
        ]

    def __str__(self):
        return f"{self.asker} and {self.asked}"

    def other(self, user):
        return self.asked if self.asker_id == user.pk else self.asker

    def other_id(self, user) -> int:
        return self.asked_id if self.asker_id == user.pk else self.asker_id


class EditedTogether(models.Model):
    """A stay or a trip its owner opened to one partner. The partner is the
    other person of the partnership, whoever owns the item."""

    partnership = models.ForeignKey(Partnership, on_delete=models.CASCADE, related_name="items")
    stay = models.ForeignKey(
        "travel.Stay", null=True, blank=True, on_delete=models.CASCADE, related_name="together"
    )
    trip = models.ForeignKey(
        "travel.Trip", null=True, blank=True, on_delete=models.CASCADE, related_name="together"
    )
    created = models.DateTimeField(auto_now_add=True)
    # The partner can't delete it, only suggest to.
    delete_suggested = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["partnership", "stay"], name="together_stay_once"),
            models.UniqueConstraint(fields=["partnership", "trip"], name="together_trip_once"),
            models.CheckConstraint(
                condition=Q(stay__isnull=True, trip__isnull=False)
                | Q(stay__isnull=False, trip__isnull=True),
                name="together_one_item",
            ),
        ]

    def __str__(self):
        return f"{self.stay or self.trip} ({self.partnership})"


class OneStay(models.Model):
    """Two partners entered the same journey twice: one of them suggested
    keeping `keep` and dropping `drop`. Nothing happens until the other agrees."""

    partnership = models.ForeignKey(Partnership, on_delete=models.CASCADE, related_name="merges")
    keep = models.ForeignKey("travel.Stay", on_delete=models.CASCADE, related_name="+")
    drop = models.ForeignKey("travel.Stay", on_delete=models.CASCADE, related_name="+")
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["partnership", "keep", "drop"], name="one_stay_once")
        ]

    def __str__(self):
        return f"keep {self.keep_id}, drop {self.drop_id}"


class OwnNote(models.Model):
    """ "Just for me": what one person wrote on a stay or a trip. Nobody else
    ever sees it, the stay's owner and a partner included."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="own_notes"
    )
    stay = models.ForeignKey(
        "travel.Stay", null=True, blank=True, on_delete=models.CASCADE, related_name="own_notes"
    )
    trip = models.ForeignKey(
        "travel.Trip", null=True, blank=True, on_delete=models.CASCADE, related_name="own_notes"
    )
    text = models.TextField()
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.UniqueConstraint(fields=["user", "stay"], name="own_note_stay_once"),
            models.UniqueConstraint(fields=["user", "trip"], name="own_note_trip_once"),
        ]

    def __str__(self):
        return f"{self.user} on {self.stay or self.trip}"
