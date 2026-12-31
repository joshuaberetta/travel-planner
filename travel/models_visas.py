"""Visas a traveller holds, sealed."""

from django.conf import settings
from django.db import models

from .codes import CodeMixin
from .sealing import SealedData


class HeldVisa(CodeMixin, models.Model):
    """One visa or permit, of the owner or of a contact of theirs. What it is
    for, its dates and the passport it is in are all sealed: see
    travel/held_visas.py for what is in `data`. Only its owner ever reads it,
    never the contact."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, models.CASCADE, related_name="+")
    # Goes with the contact when they are deleted.
    person = models.ForeignKey("travel.Person", models.CASCADE, related_name="+")
    code = models.CharField(max_length=8, unique=True, editable=False)
    data = SealedData()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.code  # never what it is: this is what ends up in logs and error reports
