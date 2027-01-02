"""Group trips: a trip its owner has opened to other people (milestone H).

A private trip stays as it is. Once `Trip.shared` is set, the people in
`TripMember` see the trip's route, tasks, ideas, shared bookings and feed,
at their role. Who may do what is decided in travel/access.py and
travel/group.py only.
"""

import secrets

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import pgettext_lazy

from .models import DatePrecision

MAX_MEMBERS = 12


def new_token() -> str:
    return secrets.token_urlsafe(24)


class TripMember(models.Model):
    """Someone on a group trip, or invited to it. The trip's owner has a row
    too, as its one organiser; they can make others co-organisers."""

    class Role(models.TextChoices):
        ORGANISER = "organiser", _l("Organiser")
        CO_ORGANISER = "co_organiser", _l("Co-organiser")
        MEMBER = "member", _l("Member")
        VIEWER = "viewer", _l("View only")

    class Status(models.TextChoices):
        INVITED = "invited", _l("Invited")
        JOINED = "joined", _l("Joined")
        LEFT = "left", pgettext_lazy("member", "Left")

    class BudgetLevel(models.TextChoices):
        UNSET = "", _l("Not said")
        BUDGET = "budget", _l("On a budget")
        MIDDLE = "middle", _l("Middle")
        NO_LIMIT = "no_limit", _l("No limit")

    class BudgetShared(models.TextChoices):
        NOTHING = "", _l("Keep it private")
        LEVEL = "level", _l("Share the level")
        AMOUNT = "amount", _l("Share the amount")

    trip = models.ForeignKey("travel.Trip", on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="trip_memberships",
        help_text=_l("Empty until someone invited by email link accepts."),
    )
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.MEMBER)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.INVITED)
    email = models.EmailField(blank=True, help_text=_l("Where an email invitation went."))
    token = models.CharField(max_length=48, unique=True, default=new_token, editable=False)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Joining for part of the trip: "Tomas: Marrakesh only".
    join_start = models.DateField(null=True, blank=True)
    join_end = models.DateField(null=True, blank=True)
    # A member's own budget. Private unless they choose to share it.
    budget_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    budget_currency = models.CharField(max_length=3, blank=True)
    budget_level = models.CharField(max_length=8, choices=BudgetLevel.choices, blank=True)
    budget_shared = models.CharField(max_length=6, choices=BudgetShared.choices, blank=True)
    muted = models.BooleanField(default=False, help_text=_l("No emails about this trip's feed."))
    assistant_ok = models.BooleanField(
        default=False, help_text=_l("Agreed to the assistant reading the trip's feed.")
    )
    seen_at = models.DateTimeField(
        null=True, blank=True, help_text=_l("When they last read the feed.")
    )
    created = models.DateTimeField(auto_now_add=True)
    joined_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created"]
        constraints = [
            models.UniqueConstraint(
                fields=["trip", "user"],
                condition=models.Q(user__isnull=False),
                name="trip_member_once",
            )
        ]

    def __str__(self):
        return f"{self.user or self.email} on {self.trip} ({self.role})"


class TripStop(models.Model):
    """A place on a group trip's route, in order. Dates can be rough. With no
    `people`, everyone joined is going; otherwise only those named."""

    trip = models.ForeignKey("travel.Trip", on_delete=models.CASCADE, related_name="stops")
    place = models.ForeignKey("travel.Place", on_delete=models.PROTECT, related_name="+")
    position = models.PositiveSmallIntegerField(default=0)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    date_precision = models.CharField(
        max_length=5, choices=DatePrecision.choices, default=DatePrecision.EXACT
    )
    notes = models.TextField(blank=True)
    people = models.ManyToManyField(TripMember, blank=True, related_name="stops")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "start_date", "pk"]

    def __str__(self):
        return f"{self.place} ({self.trip})"


class TripTask(models.Model):
    """Something to do for a group trip. Shows on the assignee's own To do
    page too."""

    trip = models.ForeignKey("travel.Trip", on_delete=models.CASCADE, related_name="tasks")
    title = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="trip_tasks",
    )
    due = models.DateField(null=True, blank=True)
    done_at = models.DateTimeField(null=True, blank=True)
    done_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    reminded_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = [
            models.F("done_at").asc(nulls_first=True),
            models.F("due").asc(nulls_last=True),
            "pk",
        ]

    def __str__(self):
        return self.title


class TripIdea(models.Model):
    """A suggestion for the trip that members vote on. The organiser can turn
    one with a place into a stop."""

    class Status(models.TextChoices):
        OPEN = "open", pgettext_lazy("status", "Open")
        ACCEPTED = "accepted", _l("Added to the route")
        DROPPED = "dropped", _l("Dropped")

    trip = models.ForeignKey("travel.Trip", on_delete=models.CASCADE, related_name="ideas")
    title = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    place = models.ForeignKey(
        "travel.Place", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    voters = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]

    def __str__(self):
        return self.title


class TripMessage(models.Model):
    """One line in a group trip's feed: something a member wrote, or a note
    of a change ("Maya added a flight"). A deleted message keeps its row, so
    replies still hang together, and loses its text."""

    class Kind(models.TextChoices):
        MESSAGE = "message", _l("Message")
        CHANGE = "change", pgettext_lazy("message", "Change")
        BOT = "bot", _l("The assistant")  # written by the assistant; no author

    trip = models.ForeignKey("travel.Trip", on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    kind = models.CharField(max_length=8, choices=Kind.choices, default=Kind.MESSAGE)
    body = models.TextField(max_length=4000)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.CASCADE, related_name="replies"
    )
    mentions = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")
    created = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["created", "pk"]
        indexes = [models.Index(fields=["trip", "created"])]

    def __str__(self):
        return f"{self.author}: {self.body[:40]}"


class MessageReport(models.Model):
    """A member's report of a message, for the site's operator to look at."""

    message = models.ForeignKey(TripMessage, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    reason = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["message", "reporter"], name="report_once")]

    def __str__(self):
        return f"Report of message {self.message_id}"


class Block(models.Model):
    """`blocker` no longer sees what `blocked` writes in any trip's feed, and
    can't be invited or followed by them. Neither sees the other's own plans
    (group.block)."""

    blocker = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocks"
    )
    blocked = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocked_by"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["blocker", "blocked"], name="block_once")]

    def __str__(self):
        return f"{self.blocker} blocks {self.blocked}"
