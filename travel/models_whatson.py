"""What's on: things happening in a place on given days.

Two sorts share one table. Events (a concert, a festival, a market) are about
places only and shared by everyone: found by the research agent with a link
to where each came from, or added by a traveller. Meetups are a person's own
open invitation ("coffee on Saturday, anyone?"), shown with their name to
everyone or only to their friends, and people say they're in.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l


class Happening(models.Model):
    class Kind(models.TextChoices):
        MEETUP = "meetup", _l("Meetups")
        MUSIC = "music", _l("Music")
        FESTIVAL = "festival", _l("Festivals")
        FOOD = "food", _l("Food and drink")
        ARTS = "arts", _l("Art and theatre")
        SPORT = "sport", _l("Sport")
        MARKET = "market", _l("Markets")
        OUTDOORS = "outdoors", _l("Outdoors")
        NIGHTLIFE = "nightlife", _l("Nightlife")
        TALKS = "talks", _l("Talks and classes")
        FAMILY = "family", _l("For families")
        OTHER = "other", _l("Other")

    class By(models.TextChoices):
        AGENT = "agent", _l("Research agent")
        PERSON = "person", _l("A traveller")

    class Audience(models.TextChoices):
        EVERYONE = "everyone", _l("Everyone on here who's in town")
        FRIENDS = "friends", _l("Only people I follow or who follow me")

    title = models.CharField(_l("What"), max_length=160)
    title_key = models.CharField(max_length=160, editable=False)
    kind = models.CharField(_l("Kind"), max_length=10, choices=Kind.choices, default=Kind.OTHER)
    summary = models.CharField(_l("A line or two about it"), max_length=400, blank=True)
    venue = models.CharField(_l("Where exactly"), max_length=160, blank=True)
    city = models.CharField(max_length=120)
    city_key = models.CharField(max_length=120, editable=False)
    country = models.CharField(max_length=2)
    lat = models.FloatField()
    lng = models.FloatField()
    starts = models.DateField(_l("Day"))
    ends = models.DateField(_l("Last day"))
    time = models.CharField(
        _l("Time"),
        max_length=60,
        blank=True,
        help_text=_l("e.g. “19:30” or “every Saturday morning”"),
    )
    price = models.CharField(_l("Price"), max_length=80, blank=True)
    url = models.URLField(_l("Link"), max_length=500, blank=True)
    by = models.CharField(max_length=6, choices=By.choices, default=By.AGENT)
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="happenings",
    )
    # Who runs it, when the organiser themselves put it up: shown on the event,
    # so nobody takes a business's own listing for independent research.
    organiser = models.CharField(
        _l("Organised by"),
        max_length=120,
        blank=True,
        help_text=_l("Only if you run it: your name or your business's. It's shown on the event."),
    )
    # The organiser's own account, once they added it or their claim was approved.
    provider = models.ForeignKey(
        "travel.Provider", null=True, blank=True, on_delete=models.SET_NULL, related_name="events"
    )
    # Paid or chosen placement: first in its list until this day, and labelled.
    featured_until = models.DateField(
        null=True, blank=True, help_text=_l("Shown first, labelled Featured, until this day.")
    )
    # Meetups only: who is shown it.
    audience = models.CharField(
        _l("Who sees it"), max_length=8, choices=Audience.choices, default=Audience.EVERYONE
    )
    # Taken off by the site's operator, or after several reports.
    hidden = models.BooleanField(default=False)
    checked_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["starts", "title"]
        indexes = [models.Index(fields=["country", "starts"])]
        constraints = [
            models.UniqueConstraint(
                fields=["country", "city_key", "title_key", "starts", "added_by"],
                name="happening_once",
            )
        ]

    def __str__(self):
        return f"{self.title} ({self.city}, {self.starts})"

    @property
    def is_meetup(self) -> bool:
        return self.kind == self.Kind.MEETUP


class HappeningGoing(models.Model):
    """Someone said they're in for a meetup."""

    happening = models.ForeignKey(Happening, on_delete=models.CASCADE, related_name="going")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]
        constraints = [
            models.UniqueConstraint(fields=["happening", "user"], name="happening_going_once")
        ]

    def __str__(self):
        return f"{self.user_id} is in for {self.happening_id}"


class HappeningReport(models.Model):
    happening = models.ForeignKey(Happening, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["happening", "reporter"], name="happening_report_once")
        ]

    def __str__(self):
        return f"Report of happening {self.happening_id}"


class HappeningSearch(models.Model):
    """That events were looked for in a city for a month, and when: so the
    same search isn't repeated until it has gone stale."""

    country = models.CharField(max_length=2)
    city = models.CharField(max_length=120)
    city_key = models.CharField(max_length=120)
    month = models.DateField(help_text="The first day of the month searched.")
    searched_at = models.DateTimeField()
    found = models.PositiveSmallIntegerField(default=0)
    error = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["country", "city_key", "month"], name="happening_search_once"
            )
        ]

    def __str__(self):
        return f"{self.city} {self.month:%Y-%m}: {self.found}"


class BusinessWeek(models.Model):
    """One week's figures from travel.business, kept so there is a history."""

    week = models.DateField(unique=True, help_text=_l("The Monday the week starts on."))
    figures = models.JSONField(default=dict)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-week"]

    def __str__(self):
        return f"Week of {self.week}"


class AffiliateClick(models.Model):
    """Someone followed a partner link (travel.affiliate). Kept as a count of
    what was clicked: the kind, the partner, the country and how far ahead
    the stay was, never the stay itself."""

    class Kind(models.TextChoices):
        LODGING = "lodging", _l("Somewhere to stay")
        ACTIVITIES = "activities", _l("Things to do")
        INSURANCE = "insurance", _l("Travel insurance")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    partner = models.CharField(max_length=60)
    country = models.CharField(max_length=2, blank=True)
    days_ahead = models.PositiveIntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.kind} via {self.partner} ({self.created:%Y-%m-%d})"


class Proposal(models.Model):
    """Something an agent proposes and a person decides (travel.office)."""

    class Kind(models.TextChoices):
        HIDE_EVENT = "hide_event", _l("Take an event or meetup off")
        KEEP_EVENT = "keep_event", _l("Keep an event and close its reports")
        FEATURE_EVENT = "feature_event", _l("Feature an event")
        CLAIM_EVENT = "claim_event", _l("Give an event to its organiser")
        BLOCK_ADVENTURE = "block_adventure", _l("Take an adventure off the community page")
        KEEP_ADVENTURE = "keep_adventure", _l("Keep an adventure and close its reports")
        SUSPEND = "suspend_account", _l("Suspend an account")
        RESTORE = "restore_account", _l("Restore a suspended account")
        CANCEL_PLAN = "cancel_plan", _l("Cancel a subscription")
        REFUND_PAYMENT = "refund_payment", _l("Refund the last payment")
        REFUND = "refund", _l("Refund or change a subscription")
        REPLY = "reply", _l("Send a reply to someone")
        NEWSLETTER = "newsletter", _l("Send a newsletter")
        WAITLIST_INVITE = "waitlist_invite", "Invite someone on the waiting list"
        OUTREACH = "outreach", _l("Write to a provider")
        SPEND = "spend", _l("Spend money")
        OTHER = "other", _l("Something else")

    class Status(models.TextChoices):
        WAITING = "waiting", _l("Waiting")
        APPROVED = "approved", _l("Approved, to be done")
        DONE = "done", _l("Done")
        DECLINED = "declined", _l("Declined")

    kind = models.CharField(max_length=16, choices=Kind.choices)
    title = models.CharField(max_length=160)
    detail = models.TextField(blank=True)
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.WAITING)
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    agent = models.CharField(max_length=60, blank=True, help_text=_l("Which agent proposed it."))
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)
    result = models.CharField(max_length=400, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.title}"


class OnboardingEmail(models.Model):
    """A first-weeks email that went to someone (travel.onboarding)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    step = models.CharField(max_length=10)
    sent = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "step"], name="onboarding_email_once")
        ]

    def __str__(self):
        return f"{self.step} to {self.user_id}"


class Provider(models.Model):
    """A business that runs events, on someone's account: it lists its own
    events, sees how often each was shown and opened, and can pay to have one
    featured (travel.providers)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="provider"
    )
    name = models.CharField(_l("Business name"), max_length=120)
    website = models.URLField(_l("Website"), max_length=300, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class HappeningDay(models.Model):
    """How often an event was shown on someone's What's on page, and how often
    its link was opened, on one day. Counts only: not who."""

    happening = models.ForeignKey(Happening, on_delete=models.CASCADE, related_name="days")
    day = models.DateField()
    shown = models.PositiveIntegerField(default=0)
    opened = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["happening", "day"], name="happening_day_once")
        ]

    def __str__(self):
        return f"{self.happening_id} on {self.day}"


class FeaturePurchase(models.Model):
    """A provider paid to have an event featured. Paddle sends the invoice;
    this is the app's own record of what was bought."""

    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="purchases")
    happening = models.ForeignKey(
        Happening, null=True, on_delete=models.SET_NULL, related_name="purchases"
    )
    title = models.CharField(max_length=160)
    transaction_id = models.CharField(max_length=80, unique=True)
    days = models.PositiveIntegerField()
    featured_until = models.DateField()
    amount = models.DecimalField(max_digits=9, decimal_places=2, null=True)
    currency = models.CharField(max_length=3, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.title}: {self.days} days"


class DemandWeek(models.Model):
    """One week's demand totals (travel.insights), kept to show change."""

    week = models.DateField(unique=True)
    figures = models.JSONField(default=dict)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-week"]

    def __str__(self):
        return f"Demand, week of {self.week}"
