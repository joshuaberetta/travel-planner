"""Which processes are working in the background right now (travel/jobs.py)."""

from django.db import models


class Worker(models.Model):
    """One server process with background work, and when it last said so."""

    key = models.CharField(max_length=120, unique=True)
    seen = models.DateTimeField()

    def __str__(self):
        return self.key
