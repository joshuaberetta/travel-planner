"""Files of a person's own: documents on a booking, and what they sent to Vee."""

import secrets
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import models
from django.utils import timezone


def _random(folder: str, filename: str) -> str:
    # A random name: the address gives nothing away, and the view that serves
    # the file checks that it is the owner asking.
    return f"{folder}/{secrets.token_urlsafe(16)}{Path(filename).suffix.lower()[:5]}"


def booking_file_path(instance, filename) -> str:
    return _random("tickets", filename)


def chat_file_path(instance, filename) -> str:
    return _random("chat-files", filename)


class BookingFile(models.Model):
    """A ticket, confirmation or other document on a booking, as it was sent.
    Served to the booking's owner, and to a travel partner who edits its stay
    once the owner shares that one document (`with_partner`)."""

    booking = models.ForeignKey("travel.Booking", on_delete=models.CASCADE, related_name="files")
    file = models.FileField(upload_to=booking_file_path, max_length=200)
    name = models.CharField(max_length=200)
    size = models.PositiveIntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)
    with_partner = models.BooleanField(default=False)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.name


KEPT = timedelta(hours=24)


def _later():
    return timezone.now() + KEPT


class ChatFile(models.Model):
    """A photo or document sent to Vee. It waits here until the person puts it
    on an expense or a booking, which then has its own copy, and is deleted
    after a day otherwise (travel/chat_files.py)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chat_files"
    )
    # The question it was sent with; none while it is only in the box.
    turn = models.ForeignKey(
        "travel.AssistantTurn", null=True, on_delete=models.CASCADE, related_name="files"
    )
    file = models.FileField(upload_to=chat_file_path, max_length=200, blank=True)
    name = models.CharField(max_length=200)
    # What it was read as: "", "receipt", "booking", "identity", "other", "unread".
    what = models.CharField(max_length=10, blank=True, default="")
    # Where it could go: [{"for", "fields", "look", "options", "done"}]
    offers = models.JSONField(default=list, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    expires = models.DateTimeField(default=_later, db_index=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.name
