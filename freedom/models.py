from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l

from travel.codes import CodeMixin

from .seal import SealedText


class KeyMark(models.Model):
    """One row, sealed with the key everything else is sealed with (seal.py)."""

    sealed = models.TextField()

    def __str__(self):
        return "key mark"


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
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.code  # never the name: this is what ends up in logs and error reports
