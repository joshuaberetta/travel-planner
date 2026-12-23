"""Handoff boards: a shared list of cards two agents and their owner pass
between them (travel/board.py).

One side reads and writes through the signed-in connector, the other through
a secret link that needs no login. Only the link's hash is stored.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l


class Board(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="boards"
    )
    name = models.CharField(_l("Name"), max_length=80)
    trip = models.ForeignKey(
        "travel.Trip", null=True, blank=True, on_delete=models.SET_NULL, related_name="boards"
    )
    # What each side is called on the cards.
    assistant_name = models.CharField(max_length=40, default="Claude")
    guest_name = models.CharField(_l("Who uses the link"), max_length=40, default="Ka")
    # SHA-256 of the link's secret; the secret itself is shown once and not kept.
    token_hash = models.CharField(max_length=64, unique=True, null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    paused = models.BooleanField(default=False)
    closed_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return self.name


class Party(models.TextChoices):
    ASSISTANT = "assistant", _l("The assistant")
    GUEST = "guest", _l("Whoever uses the link")
    OWNER = "owner", _l("The owner")


class Via(models.TextChoices):
    LINK = "link", _l("The link")
    CONNECTOR = "connector", _l("The connector")
    APP = "app", _l("The app")


class Card(models.Model):
    class Status(models.TextChoices):
        TODO = "todo", _l("To do")
        PICKED = "picked", _l("Picked up")
        NEEDS_OWNER = "needs_owner", _l("Needs the owner")
        DONE = "done", _l("Done")
        CANCELLED = "cancelled", _l("Cancelled")

    board = models.ForeignKey(Board, on_delete=models.CASCADE, related_name="cards")
    title = models.CharField(max_length=160)
    details = models.TextField(blank=True)
    waiting_on = models.CharField(max_length=10, choices=Party.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.TODO)
    picked_by = models.CharField(max_length=10, choices=Party.choices, blank=True)
    author = models.CharField(max_length=10, choices=Party.choices)
    via = models.CharField(max_length=10, choices=Via.choices)
    # Goes up with every change of status or of who it waits on: a change
    # sent with an older number is refused.
    version = models.PositiveIntegerField(default=1)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created"]

    def __str__(self):
        return self.title


class CardComment(models.Model):
    card = models.ForeignKey(Card, on_delete=models.CASCADE, related_name="comments")
    text = models.TextField()
    author = models.CharField(max_length=10, choices=Party.choices)
    via = models.CharField(max_length=10, choices=Via.choices)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]

    def __str__(self):
        return self.text[:60]


class BoardChange(models.Model):
    """What happened on a board, when, and by which way in."""

    board = models.ForeignKey(Board, on_delete=models.CASCADE, related_name="changes")
    card = models.ForeignKey(Card, null=True, on_delete=models.SET_NULL, related_name="+")
    what = models.CharField(max_length=200)
    author = models.CharField(max_length=10, choices=Party.choices)
    via = models.CharField(max_length=10, choices=Via.choices)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created", "-id"]

    def __str__(self):
        return self.what
