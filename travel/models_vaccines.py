"""Travel vaccinations: what the traveller has had, sealed, and what each
country asks for, which is about the country and nobody in it."""

from django.conf import settings
from django.db import models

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
