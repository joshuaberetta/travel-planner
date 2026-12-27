"""Insurance claims: a policy, the claims made on it, what each claim needs
and the documents collected for it.

Everything here is its owner's alone. There is no sharing setting, no reader
but the owner, and none of it is registered in the admin or the back office.
A diagnosis is never asked for or stored as text: the checklist only ticks
whether a report states one."""

import secrets

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l

from .codes import CodeMixin


class InsurancePolicy(models.Model):
    """The one policy a person claims on."""

    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="insurance_policy"
    )
    template = models.CharField(max_length=40, blank=True)  # travel/claim_templates.py
    insurer = models.CharField(max_length=120)
    plan = models.CharField(max_length=120, blank=True)
    number = models.CharField(max_length=80, blank=True)
    contact = models.CharField(max_length=200, blank=True)  # the claims email or link
    renews_days = models.PositiveSmallIntegerField(null=True, blank=True)
    notes = models.TextField(blank=True)
    wording = models.OneToOneField(
        "travel.ClaimFile", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"policy {self.pk}"  # never the insurer or the number: this ends up in logs


class PolicyPeriod(models.Model):
    """One stretch the policy ran for. A policy that renews every few weeks
    has many, so a visit can be matched to the one it fell in."""

    policy = models.ForeignKey(InsurancePolicy, on_delete=models.CASCADE, related_name="periods")
    start = models.DateField()
    end = models.DateField()

    class Meta:
        ordering = ["start", "pk"]

    def __str__(self):
        return f"{self.start} – {self.end}"


class Claim(CodeMixin, models.Model):
    """One illness or injury: several visits, several providers."""

    class Status(models.TextChoices):
        COLLECTING = "collecting", _l("Collecting documents")
        READY = "ready", _l("Ready to send")
        SUBMITTED = "submitted", _l("Submitted")
        MORE_INFO = "more_info", _l("More information asked")
        APPROVED = "approved", _l("Approved")
        PART_PAID = "part_paid", _l("Part paid")
        REFUSED = "refused", _l("Refused")
        APPEALING = "appealing", _l("Appealing")
        WITHDRAWN = "withdrawn", _l("Withdrawn")
        CLOSED = "closed", _l("Closed")

    OVER = ("withdrawn", "closed")

    code = models.CharField(max_length=8, unique=True, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="claims"
    )
    policy = models.ForeignKey(
        InsurancePolicy, null=True, blank=True, on_delete=models.SET_NULL, related_name="claims"
    )
    template = models.CharField(max_length=40, blank=True)
    template_version = models.CharField(max_length=40, blank=True)
    title = models.CharField(max_length=120)
    country = models.CharField(max_length=2, blank=True)
    reference = models.CharField(max_length=80, blank=True)  # the insurer's own
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.COLLECTING)
    accident = models.BooleanField(default=False)
    hospital_stay = models.BooleanField(default=False)
    currency = models.CharField(max_length=3, blank=True)  # of what the insurer paid
    paid = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    refused = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    reply_by = models.DateField(null=True, blank=True)
    refused_on = models.DateField(null=True, blank=True)
    appeals = models.PositiveSmallIntegerField(default=0)
    keep_files = models.BooleanField(null=True)  # asked when the claim closes; None is not yet
    reminders = models.BooleanField(default=True)  # of this claim's dates, by email and phone
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created", "-pk"]

    def __str__(self):
        return f"claim {self.pk}"  # never the title


class ClaimVisit(models.Model):
    """One visit to one provider: a clinic, a hospital, a pharmacy."""

    class Kind(models.TextChoices):
        CLINIC = "clinic", _l("Clinic or doctor")
        HOSPITAL = "hospital", _l("Hospital")
        PHARMACY = "pharmacy", _l("Pharmacy")
        OTHER = "other", _l("Other")

    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="visits")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CLINIC)
    provider = models.CharField(max_length=120)
    date = models.DateField()
    tests = models.BooleanField(default=False)  # the invoice lists tests

    class Meta:
        ordering = ["date", "pk"]

    def __str__(self):
        return f"visit {self.pk}"


class ClaimPayment(models.Model):
    """One thing paid for at a visit. It may be one of the user's expenses;
    the expense knows nothing of the claim."""

    visit = models.ForeignKey(ClaimVisit, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3)
    paid_on = models.DateField()
    expense = models.ForeignKey(
        "travel.Expense", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["paid_on", "pk"]

    def __str__(self):
        return f"payment {self.pk}"


class ClaimItem(models.Model):
    """One document the claim needs, for the claim as a whole, one visit or
    one payment: a clinic's invoice never stands in for a pharmacy's."""

    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="items")
    visit = models.ForeignKey(
        ClaimVisit, null=True, blank=True, on_delete=models.CASCADE, related_name="items"
    )
    payment = models.ForeignKey(
        ClaimPayment, null=True, blank=True, on_delete=models.CASCADE, related_name="items"
    )
    kind = models.CharField(max_length=40)  # a document in the template, or "" for the user's own
    label = models.CharField(max_length=120, blank=True)  # for the user's own
    skipped = models.BooleanField(default=False)
    answers = models.JSONField(default=dict, blank=True)  # question -> True or False
    document_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"item {self.pk}"


def claim_file_path(instance, filename) -> str:
    # A random name with no extension: the address and the disk say nothing
    # of what it is. The contents are encrypted (travel/vault.py).
    return f"claims/{secrets.token_urlsafe(24)}.bin"


class ClaimFile(models.Model):
    """An original, exactly as it was uploaded, encrypted where it is kept."""

    code = models.CharField(max_length=40, unique=True, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="claim_files"
    )
    item = models.ForeignKey(
        ClaimItem, null=True, blank=True, on_delete=models.CASCADE, related_name="files"
    )
    blob = models.FileField(upload_to=claim_file_path, max_length=200)
    name = models.CharField(max_length=200)
    media_type = models.CharField(max_length=40)
    size = models.PositiveIntegerField(default=0)  # of the original
    sha256 = models.CharField(max_length=64)  # of the original, to show it is unchanged
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"file {self.pk}"  # never its name

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = secrets.token_urlsafe(24)
        super().save(*args, **kwargs)


class ClaimLog(models.Model):
    """What was sent, asked and answered, with its date."""

    class Kind(models.TextChoices):
        SENT = "sent", _l("Sent to the insurer")
        ASKED = "asked", _l("The insurer asked for more")
        ANSWERED = "answered", _l("Answered the insurer")
        DECISION = "decision", _l("The insurer decided")
        NOTE = "note", _l("Note")

    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="log")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.NOTE)
    date = models.DateField()
    text = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date", "pk"]

    def __str__(self):
        return f"log {self.pk}"


class ClaimReminder(models.Model):
    """A reminder that went out, so the same one never goes twice."""

    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name="reminded")
    what = models.CharField(max_length=10)  # claim_by, reply_by or appeal_by
    due = models.DateField()
    days = models.PositiveSmallIntegerField()  # how long before: 14, 7, 2 or 0
    sent = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["claim", "what", "due", "days"], name="one_claim_reminder_each"
            )
        ]

    def __str__(self):
        return f"reminder {self.pk}"
