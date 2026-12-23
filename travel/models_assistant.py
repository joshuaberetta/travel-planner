"""The assistant page (milestone J2): one conversation at a time per person,
and each question with its answer. See travel/assistant.py."""

from django.conf import settings
from django.db import models


class AssistantChat(models.Model):
    """A conversation. `messages` is what goes to the model, exactly as it
    was sent and came back; it only ever grows, so the cached prefix holds."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assistant_chats"
    )
    messages = models.JSONField(default=list, blank=True)
    tokens = models.PositiveIntegerField(default=0)  # size of the last request
    closed = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.user} {self.created:%Y-%m-%d}"


class AssistantTurn(models.Model):
    """One thing the person asked and what came back."""

    class Status(models.TextChoices):
        WORKING = "working"
        DONE = "done"
        FAILED = "failed"

    chat = models.ForeignKey(AssistantChat, on_delete=models.CASCADE, related_name="turns")
    asked = models.TextField()
    reply = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.WORKING)
    error = models.CharField(max_length=300, blank=True)
    used = models.JSONField(default=list, blank=True)  # names of the tools it called
    run = models.ForeignKey(
        "travel.AgentRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    started = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.chat.user}: {self.asked[:60]}"
