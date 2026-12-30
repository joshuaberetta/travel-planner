from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l

from travel.codes import CodeMixin

from .seal import SealedAmount, SealedText


class KeyMark(models.Model):
    """One row, sealed with the key everything else is sealed with (seal.py)."""

    sealed = models.TextField()

    def __str__(self):
        return "key mark"


class Import(CodeMixin, models.Model):
    """Earlier months put in together, so that they can be taken out together."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    code = models.CharField(max_length=12, unique=True, editable=False)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.code


class Holding(CodeMixin, models.Model):
    """An account, or anything else with a worth: one total each month, never
    what is in it. No account numbers and no logins."""

    class Kind(models.TextChoices):
        INVESTED = "invested", _l("Invested")
        LOCKED = "locked", _l("Locked away")
        CASH = "cash", _l("Cash")
        OWED = "owed", _l("Owed to me")
        DEBT = "debt", _l("Debt")

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    code = models.CharField(max_length=12, unique=True, editable=False)
    name = SealedText()
    currency = models.CharField(max_length=3)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.INVESTED)
    counts = models.BooleanField(default=False)  # towards the goal
    locked_until = models.DateField(null=True, blank=True)
    position = models.PositiveIntegerField(default=0)
    closed = models.BooleanField(default=False)
    import_of = models.ForeignKey(
        Import, models.SET_NULL, null=True, blank=True, related_name="+"
    )  # the one it was added by
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.code  # never the name: this is what ends up in logs and error reports


class Check(CodeMixin, models.Model):
    """One look at everything on one day. Its total is worked out from its
    values when it is read, never stored."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    code = models.CharField(max_length=12, unique=True, editable=False)
    date = models.DateField()
    currency = models.CharField(max_length=3)  # the main one of the time
    # Put in since the check before, less what was taken out. Empty: not said.
    new_money = SealedAmount(null=True, blank=True)
    note = SealedText(null=True, blank=True)
    # The user's own total for that day, when it came from their list.
    given_total = SealedAmount(null=True, blank=True)
    import_of = models.ForeignKey(Import, models.SET_NULL, null=True, blank=True, related_name="+")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "date"], name="one_check_a_day"),
        ]

    def __str__(self):
        return self.code


class CheckValue(models.Model):
    """What one account was worth that day. A debt is written as it is owed,
    without a minus. `value` is kept in the check's currency as it was then:
    a rate that changes later changes nothing here."""

    class Source(models.TextChoices):
        SAME = "same", "The same currency"
        DAY = "day", "The rate of that day"
        NEAR = "near", "The nearest earlier rate"
        TYPED = "typed", "Typed by the user"
        IMPORTED = "imported", "From the user's own list"

    check_of = models.ForeignKey(Check, models.CASCADE, related_name="values")
    holding = models.ForeignKey(Holding, models.CASCADE, related_name="values")
    amount = SealedAmount()
    value = SealedAmount()
    rate = models.DecimalField(max_digits=24, decimal_places=10, null=True, blank=True)
    rate_source = models.CharField(max_length=10, choices=Source.choices)

    class Meta:
        ordering = ["holding__position", "holding_id"]
        constraints = [
            models.UniqueConstraint(fields=["check_of", "holding"], name="one_value_an_account"),
        ]

    def __str__(self):
        return f"{self.check_of_id}/{self.holding_id}"


class Goal(models.Model):
    """An amount to have one day, and the numbers to look ahead with. One open
    goal a person."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    currency = models.CharField(max_length=3)
    amount = SealedAmount()
    monthly = SealedAmount()  # what they plan to put in
    target_date = models.DateField(null=True, blank=True)
    # Percent a year after inflation.
    low = models.DecimalField(max_digits=5, decimal_places=2)
    high = models.DecimalField(max_digits=5, decimal_places=2)
    # Percent of it taken out in a year, once it is there.
    share = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    living = SealedAmount(null=True, blank=True)  # a month; empty: from Vagemo's budget
    income = SealedAmount(null=True, blank=True)  # a month
    created = models.DateTimeField(auto_now_add=True)
    closed = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["owner"], condition=models.Q(closed__isnull=True), name="one_open_goal"
            ),
        ]

    def __str__(self):
        return str(self.pk)


class GoalTarget(models.Model):
    """The amount from this day on: one row for each time it changed."""

    goal = models.ForeignKey(Goal, models.CASCADE, related_name="targets")
    amount = SealedAmount()
    date = models.DateField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["goal", "date"], name="one_target_a_day"),
        ]

    def __str__(self):
        return str(self.pk)
