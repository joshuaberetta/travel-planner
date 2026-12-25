"""Rows behind the made-up test accounts (travel/testset.py)."""

from django.conf import settings
from django.db import models


class TestSwitch(models.Model):
    """One row: whether the test accounts can be signed into at all. Off
    unless someone who runs the site turned it on."""

    on = models.BooleanField(default=False)
    changed_at = models.DateTimeField(null=True, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    def __str__(self):
        return "Test accounts: on" if self.on else "Test accounts: off"


class TestSignIn(models.Model):
    """A sign-in link for one test account. Only the token's hash is kept;
    it works once, and only for a few minutes."""

    token_hash = models.CharField(max_length=64, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    made_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"Sign-in link for {self.user_id}"
