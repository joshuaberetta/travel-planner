"""The assistant: each person has one conversation with it, kept in stretches,
and each question with its answer. See travel/assistant.py."""

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import pgettext_lazy


class AssistantChat(models.Model):
    """A stretch of a person's one conversation: what the model is sent at a
    time. The page shows them all as one. `messages` is what it remembers and the model reads
    before the next question: each question and its answer, never what the
    tools returned (travel/assistant_memory.py)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assistant_chats"
    )
    title = models.CharField(max_length=120, blank=True)  # no longer used
    messages = models.JSONField(default=list, blank=True)
    tokens = models.PositiveIntegerField(default=0)  # size of the last request
    # Emptied because what other people share went down; None once that was said.
    cleared = models.DateTimeField(null=True, blank=True)
    closed = models.BooleanField(default=False)  # cleared by the person: hidden
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated"]

    def __str__(self):
        return f"{self.user} {self.created:%Y-%m-%d}"


class AssistantTurn(models.Model):
    """One thing the person asked and what came back."""

    class Status(models.TextChoices):
        WAITING = "waiting"  # sent while another was being answered
        WORKING = "working"
        DONE = "done"
        FAILED = "failed"

    chat = models.ForeignKey(AssistantChat, on_delete=models.CASCADE, related_name="turns")
    asked = models.TextField()
    reply = models.TextField(blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.WORKING)
    error = models.CharField(max_length=300, blank=True)
    used = models.JSONField(default=list, blank=True)  # names of the tools it called
    # What the person attached from their plans: [{"kind", "id", "label"}]
    context = models.JSONField(default=list, blank=True)
    # Changes it asked about because other people would see more, waiting for
    # a yes: [{"code", "name", "arguments"}] (travel/assistant_consent.py)
    pending = models.JSONField(default=list, null=True, blank=True)
    # Cards and replies to tap under the answer (travel/assistant_cards.py):
    # {"items": [{"kind", "id"}], "replies": [...]}
    extras = models.JSONField(default=dict, null=True, blank=True)
    # Deleted by the person: not on the page, and never sent to the model again.
    hidden = models.BooleanField(default=False, db_default=False)
    # Said before other people showed less: on the page, never to the model.
    forgotten = models.BooleanField(default=False, db_default=False)
    # When the person sent it: before `started` if it waited for another answer.
    sent = models.DateTimeField(null=True, blank=True, default=timezone.now)
    # The time zone of the browser it was sent from (travel/clock.py).
    tz = models.CharField(max_length=64, blank=True, default="", db_default="")
    # Written by Vee first, a notice from the app (travel/vee.py): nothing was
    # asked and no model wrote it. `seen` is when the person had it on screen.
    notice = models.BooleanField(default=False, db_default=False)
    seen = models.DateTimeField(null=True, blank=True)
    run = models.ForeignKey(
        "travel.AgentRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    started = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.chat.user}: {self.asked[:60]}"


class VeeNotice(models.Model):
    """That a notice was written in someone's conversation, so it never comes
    twice, also after they delete the message. Holds none of its words."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="vee_notices"
    )
    key = models.CharField(max_length=64)
    kind = models.CharField(max_length=12)
    urgent = models.BooleanField(default=False)  # doesn't count towards the day's three
    turn = models.ForeignKey(
        AssistantTurn, null=True, on_delete=models.SET_NULL, related_name="notices"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "key"], name="vee_notice_once"),
        ]

    def __str__(self):
        return f"{self.user} {self.created:%Y-%m-%d}"


class TripAsk(models.Model):
    """One call to the assistant in a group trip's feed: the message that
    called it, and its answer (a reply in the feed with no author)."""

    Status = AssistantTurn.Status

    trip = models.ForeignKey("travel.Trip", on_delete=models.CASCADE, related_name="asks")
    asker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    message = models.ForeignKey("travel.TripMessage", on_delete=models.CASCADE, related_name="+")
    reply = models.OneToOneField(
        "travel.TripMessage", null=True, on_delete=models.CASCADE, related_name="ask"
    )
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.WORKING)
    error = models.CharField(max_length=300, blank=True)
    # Tasks and ideas it added at once: [{"kind", "id", "label", "undone"}]
    made = models.JSONField(default=list, blank=True)
    run = models.ForeignKey(
        "travel.AgentRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    started = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.trip}: {self.asker}"


class TripProposal(models.Model):
    """A change the assistant suggests on a group trip and does not make:
    it happens when a member who may make it approves, as them."""

    class Status(models.TextChoices):
        OPEN = "open", pgettext_lazy("status", "Open")
        APPROVED = "approved", _l("Approved")
        DECLINED = "declined", _l("Declined")

    ask = models.ForeignKey(TripAsk, on_delete=models.CASCADE, related_name="proposals")
    action = models.CharField(max_length=20)
    arguments = models.JSONField(default=dict)
    summary = models.CharField(max_length=300)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.summary
