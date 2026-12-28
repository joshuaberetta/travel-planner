"""Undecided plans: weighing options (milestone L).

A `Decision` is an open stretch of time with a question ("June and July:
where?"). It holds `Option`s, each a route of `OptionStop`s. Choosing one
turns its stops into normal stays; the others are kept, set aside.

Option stops have their own table on purpose: nothing that reads stays
(overlaps, clashes, stay limits, feeds, followers' views) can pick them up
by accident. Everything here is private to its owner.
"""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import pgettext_lazy

from .codes import CodeMixin


class Weight(models.TextChoices):
    MUST = "must", _l("Must have")
    IMPORTANT = "important", _l("Important")
    NICE = "nice", _l("Nice to have")
    SKIP = "skip", _l("Skip")


class Rating(models.TextChoices):
    STRONG = "strong", _l("Strong")
    FINE = "fine", _l("Fine")
    WEAK = "weak", _l("Weak")
    UNKNOWN = "unknown", _l("Unknown")


class Priority(models.Model):
    """Something that matters to a traveller when choosing where to go:
    "getting around without a car", must have. With no `decision` it is on
    their standing list; a decision starts from a copy and can change it."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="priorities"
    )
    decision = models.ForeignKey(
        "travel.Decision",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="priorities",
    )
    label = models.CharField(max_length=80)
    weight = models.CharField(max_length=9, choices=Weight.choices, default=Weight.IMPORTANT)
    note = models.CharField(
        max_length=200, blank=True, help_text=_l("What you mean by it, in your own words.")
    )
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["position", "pk"]
        verbose_name_plural = "priorities"

    def __str__(self):
        return f"{self.label} ({self.weight})"


class Decision(CodeMixin, models.Model):
    class Status(models.TextChoices):
        OPEN = "open", _l("Undecided")
        DECIDED = "decided", _l("Decided")
        DROPPED = "dropped", _l("Dropped")

    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="decisions"
    )
    title = models.CharField(
        max_length=200, help_text=_l("The question, e.g. “June and July: where?”")
    )
    start_date = models.DateField(help_text=_l("The open stretch starts"))
    end_date = models.DateField(help_text=_l("and ends"))
    nights = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text=_l("How long you want to be away, if not the whole stretch."),
    )
    # Hard limits. Empty means no limit.
    budget = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    budget_currency = models.CharField(max_length=3, blank=True)
    max_flight_hours = models.DecimalField(
        max_digits=6,
        decimal_places=1,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    notes = models.TextField(blank=True, help_text=_l("Fixed points around it, and anything else."))
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_date", "pk"]

    def __str__(self):
        return self.title


class Option(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", pgettext_lazy("status", "Open")
        CHOSEN = "chosen", _l("Chosen")
        ASIDE = "aside", _l("Set aside")

    decision = models.ForeignKey(Decision, on_delete=models.CASCADE, related_name="options")
    title = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.OPEN)
    reason = models.CharField(
        max_length=300, blank=True, help_text=_l("Why it was chosen or set aside.")
    )
    cost = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, help_text=_l("A rough total.")
    )
    position = models.PositiveSmallIntegerField(default=0)
    added_via = models.CharField(max_length=40, default="web")
    # "Italy, but the Dolomites first": a copy made to try a variant.
    based_on = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="variants"
    )
    # The stays made when this option was chosen, as they were then:
    # [{"id": 12, "was": {...}}]. Undoing the choice removes only those
    # that still look the same.
    made_stays = models.JSONField(default=list, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.title


class OptionStop(models.Model):
    """A place on an option's route. Dates are worked out from the order and
    the nights unless the stop is pinned to dates."""

    option = models.ForeignKey(Option, on_delete=models.CASCADE, related_name="stops")
    place = models.ForeignKey("travel.Place", on_delete=models.PROTECT, related_name="+")
    position = models.PositiveSmallIntegerField(default=0)
    nights = models.PositiveSmallIntegerField(null=True, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    pinned = models.BooleanField(
        default=False, help_text=_l("Keep this stop where it is when comparing orders.")
    )

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return f"{self.place} ({self.option})"


class OptionRating(models.Model):
    """How an option does on one priority, with why. "Unknown" is a valid
    answer and never counts as good. A rating the traveller set themselves
    is not overwritten by research."""

    option = models.ForeignKey(Option, on_delete=models.CASCADE, related_name="ratings")
    priority = models.ForeignKey(Priority, on_delete=models.CASCADE, related_name="ratings")
    rating = models.CharField(max_length=7, choices=Rating.choices, default=Rating.UNKNOWN)
    note = models.CharField(max_length=400, blank=True)
    sources = models.JSONField(default=list, blank=True)
    by = models.CharField(
        max_length=40, default="you", help_text=_l("you, or the assistant that researched it.")
    )
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["option", "priority"], name="one_rating_each")
        ]

    def __str__(self):
        return f"{self.option}: {self.priority.label} {self.rating}"


class DecisionVersion(models.Model):
    """The whole decision as it was after a change, so any earlier state
    can be looked at and put back. Putting one back adds a new version:
    nothing is ever lost. History is one line per decision."""

    decision = models.ForeignKey(Decision, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    by = models.CharField(
        max_length=40, default="you", help_text=_l("you, or the assistant's name.")
    )
    summary = models.CharField(max_length=300)
    snapshot = models.JSONField(default=dict)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["decision", "number"], name="one_version_number")
        ]

    def __str__(self):
        return f"{self.decision} v{self.number}: {self.summary}"


class DecisionShare(models.Model):
    """One person the owner compares a decision's options with. They see
    what `decide_share.view` gives and nothing else; removing the row ends
    it at once. Who may see what is decided in travel/access.py."""

    decision = models.ForeignKey(Decision, on_delete=models.CASCADE, related_name="shares")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="decision_shares"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["decision", "user"], name="one_decision_share")
        ]

    def __str__(self):
        return f"{self.decision} with {self.user}"


class OptionPreference(models.Model):
    """ "I'd go for this one", from the owner's guest, with a short why."""

    option = models.ForeignKey(Option, on_delete=models.CASCADE, related_name="preferences")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    comment = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["option", "user"], name="one_preference_each")
        ]

    def __str__(self):
        return f"{self.user} prefers {self.option}"


class OptionSuggestion(models.Model):
    """An option a guest puts forward. Only the owner can make it one."""

    class Status(models.TextChoices):
        OPEN = "open", pgettext_lazy("suggestion", "Waiting")
        TAKEN = "taken", pgettext_lazy("suggestion", "Added")
        DECLINED = "declined", pgettext_lazy("suggestion", "Not added")

    decision = models.ForeignKey(Decision, on_delete=models.CASCADE, related_name="suggestions")
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=200)
    note = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    option = models.ForeignKey(
        Option, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created", "pk"]

    def __str__(self):
        return f"{self.title} ({self.by})"
