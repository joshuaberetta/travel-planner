"""The bucket list (milestone T): trips someone would like to make one day,
with no dates yet. "Motorbike through the Sahara", "Japan for the cherry
blossom".

An adventure is private until its owner opens it to friends or invites
someone. Friends can say they'd join, and once it firms up it becomes a
trip, or a group trip with the people who are in. Who may see and do what
is decided in travel/bucket.py only.
"""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import pgettext_lazy

from .codes import CodeMixin


class Adventure(CodeMixin, models.Model):
    class Openness(models.TextChoices):
        PRIVATE = "private", _l("Only me, and anyone I invite")
        FRIENDS = "friends", _l("Open to friends: they can say they'd join")

    class Size(models.TextChoices):
        MICRO = "micro", _l("Micro-adventure")
        GRAND = "grand", _l("Grand adventure")

    class Status(models.TextChoices):
        SOMEDAY = "someday", _l("Someday")
        PLANNED = "planned", _l("Being planned")
        DONE = "done", pgettext_lazy("adventure", "Done")

    class Season(models.TextChoices):
        SPRING = "spring", _l("Spring")
        SUMMER = "summer", _l("Summer")
        AUTUMN = "autumn", _l("Autumn")
        WINTER = "winter", _l("Winter")

    # The months of each season north of the equator; six months on to the south.
    SEASON_MONTHS = {
        "spring": (3, 4, 5),
        "summer": (6, 7, 8),
        "autumn": (9, 10, 11),
        "winter": (12, 1, 2),
    }

    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="adventures"
    )
    title = models.CharField(_l("What"), max_length=200)
    notes = models.TextField(blank=True)
    link = models.URLField(blank=True)
    place = models.ForeignKey(
        "travel.Place", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Further places, in order, for a trip across several: `place` is the first.
    more_places = models.ManyToManyField(
        "travel.Place", through="AdventurePlace", related_name="+", blank=True
    )
    # The owner's own starred places that go with it: a link and no more.
    # Nothing is copied, deleting either side only takes the link away, and
    # nobody else is shown it, whoever may see the adventure or the place.
    starred_places = models.ManyToManyField("travel.Tip", related_name="adventures", blank=True)
    # A mountain range, a desert, a coast: somewhere with no single pin.
    region = models.CharField(_l("Region"), max_length=120, blank=True)
    # Months of the year it suits, as numbers: "10,11,12,1".
    months = models.CharField(max_length=40, blank=True)
    season = models.CharField(_l("Season"), max_length=8, choices=Season.choices, blank=True)
    # How long: `days` alone is "about", with `days_max` a range. Neither: not sure yet.
    days = models.PositiveSmallIntegerField(null=True, blank=True)
    days_max = models.PositiveSmallIntegerField(null=True, blank=True)
    # The owner's own tags, comma-separated: "Hikes, Europe". Once called groups.
    tags = models.CharField(_l("Tags"), max_length=300, blank=True)
    # One of the two ready-made tags, or neither. The owner's own, as tags are.
    size = models.CharField(_l("Size"), max_length=5, choices=Size.choices, blank=True)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    openness = models.CharField(max_length=8, choices=Openness.choices, default=Openness.PRIVATE)
    # Set while the owner has an invite link out: whoever opens it can say they'd join.
    share_token = models.CharField(
        max_length=40, null=True, blank=True, unique=True, editable=False
    )
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.SOMEDAY)
    trip = models.ForeignKey(
        "travel.Trip",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="adventures",
        help_text=_l("The trip it became."),
    )
    # What people chose while there was a page with everyone's shared adventures.
    # The page is gone and nothing reads this: the choice is kept as it was.
    community = models.BooleanField(
        _l("Share with the community"),
        default=False,
        help_text=_l(
            "Everyone on the site can find it and add a copy to their own bucket list. "
            "They see what's written here and your name, never your plans or who would join."
        ),
    )
    # Set by the site's operator to take one off the community page for good.
    community_blocked = models.BooleanField(default=False)
    copied_from = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="copies"
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created"]
        indexes = [
            models.Index(fields=["owner", "status"]),
            models.Index(fields=["community", "-created"]),
        ]

    def __str__(self):
        return self.title

    @property
    def month_list(self) -> list[int]:
        return [int(m) for m in self.months.split(",") if m.isdigit() and 1 <= int(m) <= 12]

    @property
    def good_months(self) -> list[int]:
        """The months to look for room in: those given, or the season's where
        the adventure is (the seasons turn round south of the equator)."""
        if self.month_list or not self.season:
            return self.month_list
        months = self.SEASON_MONTHS[self.season]
        if self.place_id and self.place.lat is not None and self.place.lat < 0:
            months = tuple((m + 5) % 12 + 1 for m in months)
        return list(months)

    @property
    def tag_list(self) -> list[str]:
        return [t.strip() for t in self.tags.split(",") if t.strip()]

    @property
    def places(self) -> list:
        """Every place, the first one first."""
        if not self.place_id:
            return []
        more = [row.place for row in self.adventure_places.all()]
        return [self.place, *[p for p in more if p.pk != self.place_id]]


class AdventurePlace(models.Model):
    adventure = models.ForeignKey(
        Adventure, on_delete=models.CASCADE, related_name="adventure_places"
    )
    place = models.ForeignKey("travel.Place", on_delete=models.CASCADE, related_name="+")
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["adventure", "place"], name="adventure_place_once")
        ]

    def __str__(self):
        return f"{self.adventure}: {self.place}"


class AdventureInterest(models.Model):
    """Someone other than the owner on an adventure: invited by the owner,
    or saying themselves that they'd join."""

    class Status(models.TextChoices):
        INVITED = "invited", _l("Invited")
        IN = "in", _l("Would join")
        DECLINED = "declined", _l("Not this one")

    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE, related_name="interests")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="adventure_interests"
    )
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.IN)
    note = models.CharField(max_length=200, blank=True)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created"]
        constraints = [
            models.UniqueConstraint(fields=["adventure", "user"], name="one_interest_per_person")
        ]

    def __str__(self):
        return f"{self.user} on {self.adventure} ({self.status})"


class AdventureReport(models.Model):
    """Someone's report of an adventure on the community page, for the site's
    operator to look at."""

    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+"
    )
    reason = models.CharField(max_length=300, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["adventure", "reporter"], name="adventure_report_once")
        ]

    def __str__(self):
        return f"Report of adventure {self.adventure_id}"


class AdventureResearch(models.Model):
    """What the research agent found out about one adventure: when to go,
    what it costs, who runs it, with sources. Asked for (requested_at), then
    filled in at once in the background, or by the next run_agent."""

    adventure = models.OneToOneField(Adventure, on_delete=models.CASCADE, related_name="research")
    requested_at = models.DateTimeField(null=True, blank=True)
    researched_at = models.DateTimeField(null=True, blank=True)
    data = models.JSONField(default=dict, blank=True)
    error = models.CharField(max_length=300, blank=True)
    # The run doing it, so that the hourly job leaves it alone meanwhile.
    run = models.ForeignKey(
        "travel.AgentRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    def __str__(self):
        return f"Research: {self.adventure}"


class IdeaRequest(models.Model):
    """Something a person asked the assistant on the bucket list page
    ("a motorbike trip somewhere, two weeks, $3,000") and the options that
    came back. Private to them."""

    class Status(models.TextChoices):
        PENDING = "pending", _l("Thinking")
        OK = "ok", _l("Done")
        FAILED = "failed", _l("Failed")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="idea_requests"
    )
    text = models.TextField(max_length=1000)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    reply = models.TextField(blank=True)
    options = models.JSONField(default=list, blank=True)
    added = models.JSONField(default=list, blank=True, help_text="Indexes of options added.")
    run = models.ForeignKey(
        "travel.AgentRun", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created"]

    def __str__(self):
        return f"{self.user}: {self.text[:50]}"
