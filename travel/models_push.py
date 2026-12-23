"""A browser or phone that asked for notifications (travel/push.py)."""

from django.conf import settings
from django.db import models


class PushSubscription(models.Model):
    """One device's address at its browser's push service, with the keys to
    write to it. Made when someone turns notifications on; removed when they
    turn them off or the push service says the address is gone."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions"
    )
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    device = models.CharField(max_length=120, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    last_sent = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.user} · {self.device or 'device'}"
