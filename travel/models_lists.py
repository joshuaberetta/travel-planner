"""Shared lists of adventures: a named list a few people keep together.

Someone names a list and asks people onto it. Everyone on it adds ideas,
votes and leaves short comments, and any idea can become a group trip. An
idea is its own row: adding one of your adventures copies its title, where,
when, length and link, and nothing else of it. Who may see and do what is
decided in travel/lists.py only.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l

from .codes import CodeMixin
from .models_bucket import Adventure


class AdventureList(CodeMixin, models.Model):
    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="adventure_lists"
    )
    name = models.CharField(_l("Name"), max_length=80)
    note = models.CharField(_l("What it's for"), max_length=300, blank=True)
    # Set while the owner has an invite link out: whoever opens it can join.
    share_token = models.CharField(
        max_length=40, null=True, blank=True, unique=True, editable=False
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class ListMember(models.Model):
    """Someone other than the owner on a list: asked, or on it."""

    class Status(models.TextChoices):
        INVITED = "invited", _l("Invited")
        IN = "in", _l("On the list")
        # Taken off by the owner: kept so that the invite link they had
        # doesn't bring them back. The owner can ask them again by name.
        REMOVED = "removed", _l("Taken off the list")

    shared_list = models.ForeignKey(AdventureList, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="adventure_list_members"
    )
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.INVITED)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    # Asked back after being taken off, and not on the list again yet: if the
    # invitation goes, they count as taken off as before.
    taken_off_before = models.BooleanField(default=False)

    class Meta:
        ordering = ["created"]
        constraints = [
            models.UniqueConstraint(fields=["shared_list", "user"], name="list_member_once")
        ]

    def __str__(self):
        return f"{self.user} on {self.shared_list} ({self.status})"


class ListIdea(models.Model):
    shared_list = models.ForeignKey(AdventureList, on_delete=models.CASCADE, related_name="ideas")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="adventure_list_ideas"
    )
    # The adder's own adventure it was copied from, for them alone: the others
    # never reach it through here.
    adventure = models.ForeignKey(
        Adventure, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    title = models.CharField(_l("What"), max_length=200)
    where = models.CharField(_l("Where"), max_length=200, blank=True)
    # Months of the year it suits, as numbers: "10,11,12,1".
    months = models.CharField(max_length=40, blank=True)
    days = models.PositiveSmallIntegerField(null=True, blank=True)
    days_max = models.PositiveSmallIntegerField(null=True, blank=True)
    size = models.CharField(max_length=5, choices=Adventure.Size.choices, blank=True)
    link = models.URLField(blank=True)
    note = models.CharField(max_length=300, blank=True)
    trip = models.ForeignKey(
        "travel.Trip",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=_l("The group trip it became."),
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created", "pk"]

    def __str__(self):
        return self.title

    @property
    def month_list(self) -> list[int]:
        return [int(m) for m in self.months.split(",") if m.isdigit() and 1 <= int(m) <= 12]


class ListVote(models.Model):
    idea = models.ForeignKey(ListIdea, on_delete=models.CASCADE, related_name="votes")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="adventure_list_votes"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["idea", "user"], name="list_vote_once")]

    def __str__(self):
        return f"{self.user} for {self.idea}"


class ListComment(models.Model):
    idea = models.ForeignKey(ListIdea, on_delete=models.CASCADE, related_name="comments")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="adventure_list_comments"
    )
    text = models.CharField(max_length=300)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created", "pk"]

    def __str__(self):
        return f"{self.user}: {self.text[:40]}"
