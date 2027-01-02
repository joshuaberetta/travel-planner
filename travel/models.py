"""Data model: who travels (Person), where (Place), when (Stay, Event), and
who may see it (Follow).

Visibility rules live in `travel.access`, not here, so every view goes through
the same checks.
"""

import secrets
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import pgettext_lazy

from . import wall
from .codes import CodeMixin
from .flex import Flex

# Map inks: muted, so they sit on paper, sepia and the night look alike.
PALETTE = [
    "#4f7fa8",  # blue
    "#c26a7e",  # rose
    "#5f9469",  # green
    "#8566a8",  # purple
    "#cf7a4d",  # terracotta
    "#3f9aa3",  # teal
    "#c2a23a",  # ochre
    "#7d7767",  # graphite
]


class Category(models.TextChoices):
    WORK = "work", _l("Work")
    PERSONAL = "personal", _l("Personal")
    JOINT = "joint", _l("Joint")


class Status(models.TextChoices):
    CONFIRMED = "confirmed", _l("Confirmed")
    TENTATIVE = "tentative", _l("Tentative")
    IDEA = "idea", _l("Idea")


class DatePrecision(models.TextChoices):
    """How firm the dates are. Approximate dates still need a start and end
    (a best guess), so sorting, the timeline and overlaps keep working."""

    EXACT = "exact", _l("Exact dates")
    ABOUT = "about", _l("Approximate (± a few days)")
    MONTH = "month", _l("Month only")


class Visibility(models.TextChoices):
    PRIVATE = "private", _l("Only me")
    PEOPLE = "people", _l("Only the people on it (at the level I chose)")
    FRIENDS = "friends", _l("People I let follow me (at the level I chose)")


class Place(models.Model):
    """A geocoded location. Places are shared across users: they hold no
    personal data, only a name and coordinates."""

    name = models.CharField(max_length=200)
    city = models.CharField(max_length=120, blank=True)
    country = models.CharField(max_length=2, blank=True, help_text="ISO 3166-1 alpha-2")
    lat = models.FloatField()
    lng = models.FloatField()
    source = models.CharField(max_length=40, blank=True, help_text="e.g. photon, seed, manual")
    source_id = models.CharField(max_length=80, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        bits = [self.name]
        if self.city and self.city != self.name:
            bits.append(self.city)
        if self.country:
            bits.append(self.country)
        return ", ".join(bits)


class Person(CodeMixin, models.Model):
    """Anyone whose travel is tracked.

    Either linked to a user account (`user`), or a contact without an account,
    owned by the user who added them (`owner`). Exactly one of the two is set.
    Name and colour live here for everyone, so map and timeline code needs
    only Person.
    """

    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="person",
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="contacts",
        help_text=_l("For contacts without an account: the user who tracks them."),
    )
    # A contact can be the owner's private record of someone who has an
    # account: what they told the owner, and the owner's own notes. It stays
    # the owner's alone; the account's person never sees it. If the account
    # goes, the record is a plain contact again.
    linked_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="linked_contacts",
    )
    # Stands in for someone who deleted their account, on the owner's private
    # expenses that were split with them (travel.account_data): no name and
    # nothing about them, and not among the owner's contacts.
    left = models.BooleanField(default=False, editable=False)
    # When the owner chose to give them a copy of the plans kept for them.
    plans_shared_at = models.DateTimeField(null=True, blank=True)
    name = models.CharField(max_length=120)
    colour = models.CharField(max_length=7, default=PALETTE[0])
    notes = models.TextField(blank=True)
    # A contact's passports, for the stay-limit checks. Only their owner ever
    # sees them. Someone with an account keeps theirs on their own profile.
    nationalities = models.CharField(
        _l("Nationalities"),
        max_length=40,
        blank=True,
        help_text=_l("Two-letter country codes, e.g. “ZA, GB”. Only you see this."),
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "people"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(user__isnull=False, owner__isnull=True)
                    | Q(user__isnull=True, owner__isnull=False)
                ),
                name="person_user_xor_owner",
            )
        ]

    def __str__(self):
        return self.name

    @property
    def nationality_codes(self) -> list[str]:
        return [c for c in self.nationalities.replace(",", " ").upper().split() if len(c) == 2]


class Profile(models.Model):
    """Per-user settings. Display name and colour are on the user's Person."""

    class Via(models.TextChoices):
        INVITE = "invite", _l("A personal invitation")
        FOLLOW = "follow", _l("Someone's follow link")
        ADVENTURE = "adventure", _l("An adventure's link")
        LIST = "list", _l("A shared list's link")

    class ReceiptImages(models.TextChoices):
        PHOTO = "photo", _l("Photo, in colour")
        SCAN = "scan", _l("Small black-and-white scan")

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    home_base = models.ForeignKey(Place, null=True, blank=True, on_delete=models.SET_NULL)
    # Set while their follow link is on (travel/follow_link.py).
    follow_token = models.CharField(
        max_length=40, null=True, blank=True, unique=True, editable=False
    )
    overlap_radius_km = models.PositiveSmallIntegerField(
        _l("Overlap distance (km)"),
        default=50,
        help_text=_l("Stays this close count as the same place."),
    )
    reach_out = models.CharField(
        _l("How to reach me"),
        max_length=200,
        blank=True,
        help_text=_l(
            "Shown to people you let follow you (Location level or above), "
            "e.g. “WhatsApp +27 …” or a Signal link."
        ),
    )
    share_email = models.BooleanField(
        _l("Show my email to people I let follow me"),
        default=False,
        help_text=_l("Adds an email button on their overlaps with you."),
    )
    overlaps_seen_at = models.DateTimeField(null=True, blank=True)

    class HistorySharing(models.TextChoices):
        PRIVATE = "private", _l("Only me")
        FOLLOWERS = "followers", _l("People I let follow me")

    history_sharing = models.CharField(
        _l("Who sees where I've been"),
        max_length=10,
        choices=HistorySharing.choices,
        default=HistorySharing.PRIVATE,
        help_text=_l(
            "Your list of countries and cities, to compare with theirs. "
            "Never your notes or the years."
        ),
    )

    class OverlapEmails(models.TextChoices):
        IMMEDIATE = "immediate", _l("Straight away")
        WEEKLY = "weekly", _l("Weekly digest")
        OFF = "off", _l("Off")

    overlap_emails = models.CharField(
        _l("Emails about overlaps"),
        max_length=10,
        choices=OverlapEmails.choices,
        default=OverlapEmails.WEEKLY,
    )
    reach_out_weeks = models.PositiveSmallIntegerField(
        _l("Remind me to reach out (weeks before)"),
        default=3,
        help_text=_l("For people you know near where you're going. 0 turns reminders off."),
    )

    # Private calendar feed (iCal): empty means off. The key is the secret
    # part of the feed's URL; resetting it breaks old links.
    calendar_key = models.CharField(max_length=64, blank=True)
    calendar_include_following = models.BooleanField(
        _l("Include people I follow"),
        default=False,
        help_text=_l(
            "Their stays as they share them with you. Off by default: "
            "your calendar provider would store them too."
        ),
    )
    calendar_include_bookings = models.BooleanField(
        _l("Include my bookings"),
        default=False,
        help_text=_l(
            "Flight and train times, check-in and check-out, with references. "
            "Off by default: your calendar provider would store them too."
        ),
    )
    language = models.CharField(
        max_length=10,
        blank=True,
        choices=settings.LANGUAGES,
        help_text=_l("The app and our emails. Empty: whatever the browser asks for."),
    )
    receipt_images = models.CharField(
        max_length=5,
        choices=ReceiptImages.choices,
        default=ReceiptImages.PHOTO,
        help_text=_l("How the picture of a receipt is kept, from now on."),
    )
    home_currency = models.CharField(
        max_length=3,
        default="EUR",
        help_text=_l("Budgets and spending are totalled in this currency."),
    )

    # A made-up person for trying the site out (see wall.py). Kept apart from
    # real people everywhere: never found, followed, invited, mailed or counted
    # with them. Set only by the test set's own code, never from a form.
    is_test = models.BooleanField(default=False, editable=False, db_index=True)

    # How many events and meetups this person may have coming up, when it
    # differs from the site's own number (SiteLimits). Set in the back office.
    events_open = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)

    complimentary = models.BooleanField(
        _l("Plus for free"),
        default=False,
        help_text=_l("Has every paid feature without a subscription (friends, family, testers)."),
    )

    class RoughLevel(models.TextChoices):
        SAME = "", _l("Same as confirmed stays")
        LOCATION = "location", _l("At most Location")
        BUSY = "busy", _l("At most Busy")

    rough_level = models.CharField(
        _l("Tentative stays and ideas"),
        max_length=10,
        choices=RoughLevel.choices,
        default=RoughLevel.SAME,
        blank=True,
        help_text=_l(
            "Followers see unconfirmed stays at most at this level, unless "
            "you set a group's level on the stay or its trip."
        ),
    )

    # Travel details for the to-do list and research agent (G). Private:
    # never shown to followers, never in the calendar feed.
    nationalities = models.CharField(
        max_length=40,
        blank=True,
        help_text=_l("Passport countries as two-letter codes, e.g. “ZA, GB”."),
    )
    passport_expiry = models.DateField(
        null=True,
        blank=True,
        help_text=_l("Used for any passport without its own date. No passport numbers here."),
    )
    # {"IT": "2027-07-31"}: a date for one passport, where someone holds several.
    # Dates only, by country: never a passport number.
    passport_expiries = models.JSONField(default=dict, blank=True)
    # Expense categories of their own, kept before they are used (travel.money).
    expense_categories = models.JSONField(default=list, blank=True)
    # Places to stay: what must be checked before one is chosen, and what to
    # ask for when booking (travel.stayprefs). Private; no reason is kept.
    stay_checks = models.JSONField(default=list, blank=True, editable=False)
    stay_requests = models.JSONField(default=list, blank=True, editable=False)
    home_airports = models.CharField(max_length=60, blank=True, help_text=_l("e.g. “CPT, LIS”."))
    interests = models.CharField(
        max_length=200,
        blank=True,
        help_text=_l("For “on the side” ideas, e.g. “yoga, climbing, co-working”."),
    )
    travel_style = models.CharField(
        max_length=300,
        blank=True,
        help_text=_l("e.g. “month-long flats with fast internet, mid budget”."),
    )
    agent_research = models.BooleanField(
        _l("Research my upcoming trips"),
        default=False,
        help_text=_l(
            "Weekly, and when you change a stay: entry rules, documents, "
            "advisories and place briefs, with sources."
        ),
    )

    agent_requested = models.BooleanField(
        default=False, help_text=_l("Asked for a research run; the next run_agent picks it up.")
    )

    class AgentEmails(models.TextChoices):
        URGENT = "urgent", _l("Urgent ones straight away, the rest weekly")
        WEEKLY = "weekly", _l("Weekly digest only")
        OFF = "off", _l("Off")

    agent_emails = models.CharField(
        _l("Emails about your to-do list"),
        max_length=10,
        choices=AgentEmails.choices,
        default=AgentEmails.URGENT,
    )

    departure_notes = models.BooleanField(
        _l("Send a note when I set off"),
        default=True,
        help_text=_l(
            "When a flight, train or bus you've booked is due to leave, the people "
            "who get your travel-day notes are told, with the booked times."
        ),
    )
    # Kinds of event to put first on What's on (models_whatson.Happening.Kind);
    # empty means no preference.
    event_kinds = models.JSONField(default=list, blank=True)
    # What brought them to sign up, for travel.business: empty means they
    # came by themselves.
    joined_via = models.CharField(max_length=10, choices=Via.choices, blank=True, editable=False)
    # The source and campaign named in the link they arrived by (travel.campaign).
    source = models.CharField(max_length=60, blank=True, editable=False)
    campaign = models.CharField(max_length=60, blank=True, editable=False)
    friend_country_emails = models.BooleanField(
        _l("Email me when someone I follow reaches another country"),
        default=True,
        help_text=_l("Only for people who chose to show you the city they're in."),
    )
    friend_near_emails = models.BooleanField(
        _l("Email me when someone I follow is in the same country as me, or near"),
        default=True,
    )
    day_before_email = models.BooleanField(
        _l("Email me the day before a trip"),
        default=True,
        help_text=_l("Your bookings for the day, what's still to do and notes on the place."),
    )
    vee_writes = models.BooleanField(
        _l("Vee writes to me here"),
        default=True,
        db_default=True,
        help_text=_l(
            "Reminders, overlaps and news from your group trips also arrive as messages "
            "from Vee in the app, three a day at most. No extra emails."
        ),
    )
    getting_started_emails = models.BooleanField(
        _l("Email me a few tips in my first weeks"), default=True
    )
    claims_connector = models.BooleanField(
        _l("Let my connected assistant work with my insurance claims"), default=False
    )
    push_off = models.JSONField(
        default=list, blank=True, help_text="Kinds of notification switched off (travel/push.py)."
    )
    # What the timeline and the other plans views open with (travel/plans_view.py).
    plans_view = models.JSONField(default=dict, blank=True, editable=False)
    # {"money": true}: features put in the menu or left out of it, and the
    # ones this person was invited to (travel/switches.py).
    menu = models.JSONField(default=dict, blank=True, editable=False)
    invited = models.JSONField(default=list, blank=True, editable=False)

    def __str__(self):
        return f"Profile of {self.user}"

    @property
    def nationality_codes(self) -> list[str]:
        return [c for c in self.nationalities.replace(",", " ").upper().split() if len(c) == 2]

    def passports(self) -> list[tuple]:
        """(country code, expiry or None) for each passport held: its own date,
        else the one date given for all."""
        from datetime import date

        out = []
        for code in self.nationality_codes:
            try:
                own = date.fromisoformat(str((self.passport_expiries or {}).get(code) or ""))
            except ValueError:
                own = None
            out.append((code, own or self.passport_expiry))
        return out

    @property
    def passport_dates_known(self) -> bool:
        return any(day for _code, day in self.passports()) or bool(self.passport_expiry)


class FollowLevel(models.TextChoices):
    """How much a follower sees of someone's stays (those marked for
    followers). Notes, visibility settings and anything private never show."""

    BUSY = "busy", _l("Busy: only that I'm away, not where")
    LOCATION = "location", _l("Location: city and dates")
    DETAILS = "details", _l("Details: also titles, events and who I'm with")
    FULL = "full", _l("Full: also notes and bookings (a partner or travel companion)")


class ShareLevel(models.TextChoices):
    """A level set on one stay, event or trip for a group ("Family sees this
    one as Busy only"). Unlike FollowLevel it can hide an item."""

    HIDDEN = "hidden", _l("Hidden")
    BUSY = "busy", _l("Busy")
    LOCATION = "location", _l("Location")
    DETAILS = "details", _l("Details")
    FULL = "full", _l("Full")


class Follow(models.Model):
    """`follower` asks to see `followed`'s plans; `followed` approves and picks
    the level. One-way: approving someone does not let you see their plans."""

    class Status(models.TextChoices):
        REQUESTED = "requested", _l("Requested")
        APPROVED = "approved", _l("Approved")

    follower = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="following"
    )
    followed = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="followers"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REQUESTED)
    level = models.CharField(
        max_length=10, choices=FollowLevel.choices, default=FollowLevel.LOCATION
    )
    created = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]
        constraints = [
            models.UniqueConstraint(fields=["follower", "followed"], name="follow_unique"),
            models.CheckConstraint(
                condition=~Q(follower=models.F("followed")), name="follow_not_self"
            ),
        ]

    def __str__(self):
        return f"{self.follower} → {self.followed} ({self.status}, {self.level})"

    def save(self, *args, **kwargs):
        from . import wall

        # The last line of defence: whatever asked, a made-up account and a
        # real person are never joined by a follow.
        if not wall.same_side(self.follower, self.followed):
            raise wall.Apart("A follow can't join a test account and a real person.")
        super().save(*args, **kwargs)

    @property
    def level_name(self) -> str:
        """The level's short name, e.g. Details."""
        return self.get_level_display().split(":")[0]


class Invite(models.Model):
    """An emailed link that lets one person sign up while sign-up is closed.
    Only a hash of the token is stored; the link itself is in the email."""

    inviter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="invites_sent"
    )
    email = models.EmailField()
    token_hash = models.CharField(max_length=64, unique=True)
    created = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invites_accepted",
    )
    contact = models.ForeignKey(
        Person,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=_l("The inviter's contact for this person: their plans go to the new account."),
    )
    # From the waiting list (travel.leads): an account of their own, and no
    # follow from whoever pressed the button.
    subscriber = models.ForeignKey(
        "travel.NewsletterSubscriber",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="invites",
    )

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.inviter} invited {self.email}"


class FollowAsk(models.Model):
    """What someone typed to ask to follow a person, and what came of it, if
    anything. The one who asked sees only their own words, the same whether
    they reached an account, an inbox or nobody (travel.following.waiting)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="follow_asks"
    )
    typed = models.CharField(max_length=254)
    follow = models.ForeignKey(
        Follow, null=True, blank=True, on_delete=models.SET_NULL, related_name="asks"
    )
    invite = models.ForeignKey(
        Invite, null=True, blank=True, on_delete=models.SET_NULL, related_name="asks"
    )
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created", "pk"]
        constraints = [models.UniqueConstraint(fields=["user", "typed"], name="follow_ask_once")]

    def __str__(self):
        return f"{self.user} asked for {self.typed}"


class DatedItem(CodeMixin, models.Model):
    """Fields common to stays and events."""

    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )
    title = models.CharField(max_length=200, blank=True)
    start_date = models.DateField()
    end_date = models.DateField()
    date_precision = models.CharField(
        _l("Dates are"),
        max_length=10,
        choices=DatePrecision.choices,
        default=DatePrecision.EXACT,
        help_text=_l("For rough plans: give your best guess for the dates."),
    )
    category = models.CharField(max_length=10, choices=Category.choices, default=Category.PERSONAL)
    notes = models.TextField(blank=True)
    # A booking reference or email message id from where this came from, so
    # the same import twice updates one item instead of making two.
    external_ref = models.CharField(max_length=200, blank=True, db_index=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    def clean(self):
        super().clean()
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": _("End date must be on or after the start date.")})

    @property
    def nights(self) -> int:
        return (self.end_date - self.start_date).days

    @property
    def dates_are_approximate(self) -> bool:
        return self.date_precision != DatePrecision.EXACT


class Trip(CodeMixin, models.Model):
    """A journey that groups some of the owner's stays ("UK in July": the
    forum, then Wales). Private to the owner: followers see the stays at
    their level, never the trip. Dates come from its stays."""

    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="trips"
    )
    title = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    shared = models.BooleanField(
        default=False,
        help_text=_l(
            "A group trip: its members (travel.models_group) see its route, tasks and feed."
        ),
    )
    assistant_on = models.BooleanField(
        default=True,
        help_text=_l("On a group trip: members can call the assistant in the feed."),
    )
    pot = models.BooleanField(
        default=False,
        help_text=_l(
            "A shared pot (travel.pots): people who share what they spend, all year, "
            "with no route or dates. Never listed among anyone's trips."
        ),
    )
    # A pot's one currency for its balance and totals; each cost keeps its own.
    pot_currency = models.CharField(max_length=3, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return self.title


class Audience(models.Model):
    """A group of the owner's followers ("Family", "Close friends"), used to
    set how much they see of one stay, event or trip. Being in a group
    changes nothing until a level is set on an item for it."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="audiences"
    )
    name = models.CharField(max_length=60)
    members = models.ManyToManyField(Follow, related_name="audiences", blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="audience_unique_name"),
        ]

    def __str__(self):
        return self.name


class Stay(DatedItem):
    """A person being somewhere for a span of days."""

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="stays")
    place = models.ForeignKey(Place, on_delete=models.PROTECT, related_name="stays")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CONFIRMED)
    visibility = models.CharField(
        max_length=10, choices=Visibility.choices, default=Visibility.PRIVATE
    )
    companions = models.ManyToManyField(
        Person,
        blank=True,
        related_name="joint_stays",
        help_text=_l("Other people on this trip (joint trips)."),
    )
    no_lodging_needed = models.BooleanField(
        _l("No lodging to book"),
        default=False,
        help_text=_l("Staying with friends, or it's sorted another way: the dashboard won't ask."),
    )
    trip = models.ForeignKey(
        Trip,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="stays",
        help_text=_l("Optional. Group stays into one journey; only you see trips."),
    )
    trip_stop = models.ForeignKey(
        "travel.TripStop",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="stays",
        help_text=_l("The stop of a group trip this stay is your part of."),
    )

    class Meta:
        ordering = ["start_date", "end_date"]
        indexes = [models.Index(fields=["start_date", "end_date"])]

    def __str__(self):
        return self.title or str(self.place)

    @property
    def label(self) -> str:
        return self.title or self.place.name


class Event(DatedItem):
    """Something specific (a conference, a wedding, a training), usually inside
    a stay. Visibility follows its stay when it has one."""

    title = models.CharField(max_length=200)
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="events")
    stay = models.ForeignKey(
        Stay, null=True, blank=True, on_delete=models.CASCADE, related_name="events"
    )
    place = models.ForeignKey(
        Place, null=True, blank=True, on_delete=models.PROTECT, related_name="events"
    )
    link = models.URLField(blank=True)
    visibility = models.CharField(
        max_length=10, choices=Visibility.choices, default=Visibility.PRIVATE
    )
    # Only for an event on its own: one in a stay has the stay's people.
    companions = models.ManyToManyField(
        Person,
        blank=True,
        related_name="joint_events",
        help_text=_l("Other people going to this event."),
    )
    trip = models.ForeignKey(
        Trip,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="events",
        help_text=_l("For an event on its own; an event in a stay goes with the stay's trip."),
    )
    # For an event in a stay: nobody but its owner sees it, whoever sees the stay.
    only_me = models.BooleanField(default=False)

    class Meta:
        ordering = ["start_date", "end_date"]

    def __str__(self):
        return self.title

    @property
    def effective_place(self):
        return self.place or (self.stay.place if self.stay_id else None)

    def clean(self):
        super().clean()
        if self.stay_id and self.person_id and self.stay.person_id != self.person_id:
            raise ValidationError({"stay": _("The stay must belong to the same person.")})


def ticket_path(instance, filename) -> str:
    # A random name: the address gives nothing away, and the view that serves
    # the file checks that it is the owner asking.
    ext = Path(filename).suffix.lower()[:5]
    return f"tickets/{secrets.token_urlsafe(16)}{ext}"


class Booking(CodeMixin, Flex):
    """Something booked: a flight, train, bus, car hire, lodging or ticket,
    or something to do at a set time during a stay (a table, a class).
    Private to its owner, like trips: followers never see bookings.

    Times are stored as instants (UTC) with the time zone they were given in,
    so "departs 10:05 Lisbon, arrives 12:40 London" shows as booked."""

    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )

    class Kind(models.TextChoices):
        FLIGHT = "flight", _l("Flight")
        TRAIN = "train", _l("Train")
        BUS = "bus", _l("Bus or coach")
        FERRY = "ferry", _l("Ferry or boat")
        TRANSFER = "transfer", _l("Transfer or taxi")
        CAR = "car", _l("Car hire")
        LODGING = "lodging", _l("Lodging")
        TICKET = "ticket", _l("Ticket")
        RESTAURANT = "restaurant", _l("Restaurant")
        EXPERIENCE = "experience", _l("Class, tour or activity")
        OTHER = "other", _l("Other")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bookings"
    )
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.FLIGHT)
    title = models.CharField(
        max_length=200, blank=True, help_text=_l("Optional, e.g. the flight number or hotel.")
    )
    provider = models.CharField(max_length=120, blank=True, help_text=_l("Airline, hotel, site…"))
    reference = models.CharField(
        _l("Confirmation reference"), max_length=100, blank=True, db_index=True
    )
    origin = models.CharField(pgettext_lazy("place", "From"), max_length=200, blank=True)
    destination = models.CharField(pgettext_lazy("place", "To"), max_length=200, blank=True)
    starts_at = models.DateTimeField(_l("Departs or checks in"))
    start_tz = models.CharField(_l("Time zone"), max_length=64)
    ends_at = models.DateTimeField(_l("Arrives or checks out"), null=True, blank=True)
    end_tz = models.CharField(
        _l("Time zone at the end"), max_length=64, blank=True, help_text=_l("If different.")
    )
    seat = models.CharField(_l("Seat or room"), max_length=100, blank=True)
    party_size = models.PositiveSmallIntegerField(
        _l("How many people"), null=True, blank=True, help_text=_l("For a table or a class.")
    )
    phone = models.CharField(
        _l("Their phone number"),
        max_length=40,
        blank=True,
        help_text=_l("To call if plans change."),
    )
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True, help_text=_l("e.g. EUR"))
    link = models.URLField(blank=True, help_text=_l("Manage-booking page or the confirmation."))
    source = models.CharField(
        max_length=200, blank=True, help_text=_l("Where it came from: an email, the site…")
    )
    trip = models.ForeignKey(
        Trip, null=True, blank=True, on_delete=models.SET_NULL, related_name="bookings"
    )
    stay = models.ForeignKey(
        Stay, null=True, blank=True, on_delete=models.SET_NULL, related_name="bookings"
    )
    notes = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    # On a group trip: whether its members see this booking (when, where and
    # the reference; never the cost), and who it is for (nobody named: everyone).
    shared_with_group = models.BooleanField(_l("Show to the group trip's members"), default=False)
    travellers = models.ManyToManyField("travel.TripMember", blank=True, related_name="bookings")
    # Who it is for, among the owner and their contacts (nobody named: the owner).
    people = models.ManyToManyField(
        Person, blank=True, related_name="bookings_for", verbose_name=_l("Who it's for")
    )
    # A journey in parts on one ticket ("van, then ferry"): a list of
    # {kind, origin, destination, departs, arrives}, times as local text.
    legs = models.JSONField(default=list, blank=True)
    cancel_by = models.DateTimeField(
        _l("Free cancellation until"),
        null=True,
        blank=True,
        help_text=_l("In the booking's own time zone."),
    )
    refund = models.DecimalField(
        _l("Refund if cancelled by then"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_l("In the booking's currency. Empty: the full cost."),
    )
    ticket = models.FileField(
        _l("Ticket or confirmation"), upload_to=ticket_path, max_length=200, blank=True
    )
    ticket_name = models.CharField(max_length=200, blank=True, editable=False)

    # Kinds that take you from one place to another.
    TRANSPORT = ("flight", "train", "bus", "ferry", "transfer")
    # Kinds that happen at one place during a stay: a table, a class, a show.
    # They go nowhere, so "to" is where they are and they have no route.
    PLANS = ("restaurant", "experience", "ticket")

    class Meta:
        ordering = ["starts_at", "pk"]
        indexes = [models.Index(fields=["owner", "starts_at"])]

    def __str__(self):
        return self.label

    @property
    def route(self) -> str:
        if self.kind == self.Kind.LODGING or self.kind in self.PLANS:
            return ""
        return " → ".join(p for p in (self.origin, self.destination) if p)

    @property
    def name(self) -> str:
        return self.title or self.provider or self.get_kind_display()

    @property
    def label(self) -> str:
        route, name = self.route, self.name
        # A title that already names the places says it all.
        said = all(p.casefold() in name.casefold() for p in (self.origin, self.destination) if p)
        return f"{name} {route}" if route and not said else name

    @property
    def where(self) -> str:
        """Where a plan happens, when its name doesn't already say."""
        if self.kind not in self.PLANS:
            return ""
        return self.destination or self.origin

    @property
    def local_cancel_by(self):
        if self.cancel_by is None:
            return None
        return self.cancel_by.astimezone(ZoneInfo(self.start_tz))

    @property
    def local_start(self):
        return self.starts_at.astimezone(ZoneInfo(self.start_tz))

    @property
    def local_end(self):
        if self.ends_at is None:
            return None
        return self.ends_at.astimezone(ZoneInfo(self.end_tz or self.start_tz))


class Expense(CodeMixin, models.Model):
    """Money for travel: a budget line (planned), what was spent (actual),
    or both. Private to its owner. The amount stays in the currency it was
    given in; totals convert it with that day's rate (travel.money)."""

    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )

    class Kind(models.TextChoices):
        TRANSPORT = "transport", _l("Transport")
        LODGING = "lodging", _l("Lodging")
        FOOD = "food", _l("Eating out")
        GROCERIES = "groceries", _l("Groceries")
        FEES = "fees", _l("Visas and fees")
        INSURANCE = "insurance", _l("Insurance")
        ACTIVITIES = "activities", _l("Activities")
        HEALTH = "health", _l("Health")
        SHOPPING = "shopping", _l("Shopping")
        OTHER = "other", _l("Other")

    class Given(models.TextChoices):
        TREAT = "treat", _l("A treat")
        GIFT = "gift", _l("A gift")
        DONATION = "donation", _l("A donation")

    class Claim(models.TextChoices):
        NONE = "", _l("Not paid back")
        REIMBURSABLE = "reimbursable", _l("To be paid back, not asked for yet")
        CLAIMED = "claimed", _l("Asked for")
        REIMBURSED = "reimbursed", _l("Paid back")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="expenses"
    )
    description = models.CharField(max_length=200)
    category = models.CharField(max_length=12, choices=Kind.choices, default=Kind.OTHER)
    own_category = models.CharField(
        _l("A category of your own"),
        max_length=40,
        blank=True,
        help_text=_l("Such as coffee. It gets its own line in the totals."),
    )
    date = models.DateField(help_text=_l("When it's paid, or the day it's for."))
    planned = models.DecimalField(
        _l("Budget"), max_digits=12, decimal_places=2, null=True, blank=True
    )
    actual = models.DecimalField(
        _l("Spent"), max_digits=12, decimal_places=2, null=True, blank=True
    )
    currency = models.CharField(max_length=3)
    # Paid on `date`, but for a stretch of time: a month's rent paid ahead, a
    # year's subscription. Money can then be read by when it was paid, or
    # spread over the days it is for.
    # A budget of the user's own this is kept under ("Business"). Empty: the
    # personal one. In a named budget it counts there and nowhere else.
    bucket = models.ForeignKey(
        "travel.Bucket",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="expenses",
        verbose_name=_l("Budget"),
    )
    covers_from = models.DateField(
        _l("It is for: from"),
        null=True,
        blank=True,
        help_text=_l(
            "Paid ahead, or for a stretch of time? Give the days it is for, such as "
            "a month's rent or a year's subscription."
        ),
    )
    covers_to = models.DateField(_l("It is for: to"), null=True, blank=True)
    is_work = models.BooleanField(_l("Work"), default=False)
    # One payment, part of it for work: a dinner for three where two were
    # colleagues. Only this much is work; the rest is your own spending.
    work_part = models.DecimalField(
        _l("Of which for work"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_l(
            "If only part of what it cost was for work, that part, in the same "
            "currency. The rest counts as your own spending. Empty: all of it."
        ),
    )
    # Work can be more than one thing: an employer, a client, a business of
    # your own. A name you choose; the ones you have used are offered again.
    work_for = models.CharField(
        _l("Work for"),
        max_length=80,
        blank=True,
        help_text=_l("The employer, client or business it is for. Yours to name."),
    )
    claim = models.CharField(
        _l("Paid back to you"), max_length=12, choices=Claim.choices, blank=True, default=Claim.NONE
    )
    # Money that comes back need not be work: an insurer for a clinic bill, a
    # business of your own, a person. Who pays it back, how much of it is
    # expected, and what has come back so far. Never income: it only stops
    # the cost counting as yours.
    back_from = models.CharField(
        _l("Paid back by"),
        max_length=80,
        blank=True,
        help_text=_l("Who pays it back: an insurer, a business, a person. Yours to name."),
    )
    back_part = models.DecimalField(
        _l("Of which comes back"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_l(
            "If only part of it is paid back, that part, in the same currency. "
            "The rest counts as your own spending. Empty: all of it."
        ),
    )
    back_got = models.DecimalField(
        _l("Paid back so far"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_l(
            "What has come back, in the same currency. Once it is marked as paid back, "
            "anything less than expected counts as your own spending, in the month of the cost."
        ),
    )
    back_date = models.DateField(_l("Paid back on"), null=True, blank=True)
    paid_by = models.ForeignKey(
        Person, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    split_with = models.ManyToManyField(
        Person,
        blank=True,
        related_name="+",
        help_text=_l(
            "Totals count your share, and what they owe shows as owed to you. Only you "
            "see this: for a list you both see, use a shared pot."
        ),
    )
    # How it is divided: the same four ways as in a shared pot. Equally
    # unless said; otherwise `split_parts` has each one's shares, percentage
    # or amount, under "me" and each person's id.
    split_mode = models.CharField(
        _l("Split"),
        max_length=8,
        choices=[
            ("equal", _l("Equally")),
            ("shares", _l("By shares")),
            ("percent", _l("By percentage")),
            ("amount", _l("By amount")),
        ],
        default="equal",
    )
    # People sharing it who are not named: split 4 ways with three friends,
    # without saying who. Always an equal part each.
    split_unnamed = models.PositiveSmallIntegerField(_l("People not named"), default=0)
    split_unnamed_back = models.PositiveSmallIntegerField(
        _l("People not named who paid you back"), default=0
    )
    split_unnamed_lost = models.PositiveSmallIntegerField(
        _l("People not named who won't pay back"), default=0
    )
    split_parts = models.JSONField(_l("Each one's part"), default=dict, blank=True)
    # Won't pay their part back: it is the user's own spending after all, in
    # the month of the cost.
    lost_with = models.ManyToManyField(
        Person,
        blank=True,
        related_name="+",
        verbose_name=_l("Won't pay back"),
        help_text=_l(
            "Their part won't come back: it counts as your own spending, in the month of the cost."
        ),
    )
    # Spent on someone else (travel/given.py): still the user's own spending,
    # in its own category. Only the user sees it.
    given = models.CharField(
        _l("For others"),
        max_length=8,
        choices=Given.choices,
        blank=True,
        help_text=_l(
            "A treat, a gift or a donation. It stays your own spending, in its category; "
            "this only adds up what you spend on others. Only you see it."
        ),
    )
    given_amount = models.DecimalField(
        _l("How much of it was for others"),
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_l("Left empty: all of it."),
    )
    # “4 of us, I treated 3”: kept, so a changed cost is worked out again.
    given_table = models.PositiveSmallIntegerField(null=True, blank=True)
    given_treated = models.PositiveSmallIntegerField(null=True, blank=True)
    trip = models.ForeignKey(
        Trip, null=True, blank=True, on_delete=models.SET_NULL, related_name="expenses"
    )
    stay = models.ForeignKey(
        Stay, null=True, blank=True, on_delete=models.SET_NULL, related_name="expenses"
    )
    booking = models.ForeignKey(
        Booking, null=True, blank=True, on_delete=models.SET_NULL, related_name="expenses"
    )
    settled_with = models.ManyToManyField(
        Person,
        blank=True,
        related_name="+",
        verbose_name=_l("Settled with"),
        help_text=_l("People you've squared up with for this one."),
    )
    notes = models.TextField(blank=True)
    # What a claim asks for, all optional. The amount and currency above are
    # what was paid where it was paid.
    purpose = models.CharField(
        _l("Business purpose"),
        max_length=300,
        blank=True,
        help_text=_l("Why it was a work cost, as a claim would say it."),
    )
    work_event = models.CharField(
        _l("Work trip or event"),
        max_length=200,
        blank=True,
        help_text=_l("The name the claim goes under, such as a conference or a visit."),
    )
    attendees = models.TextField(
        _l("Who was there"), blank=True, help_text=_l("For a meal: the people it was for.")
    )
    charged = models.DecimalField(
        _l("Card charged"),
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_l("What your card was charged, if in another currency."),
    )
    charged_currency = models.CharField(_l("Charged in"), max_length=3, blank=True)
    rate = models.DecimalField(
        _l("Exchange rate"),
        max_digits=18,
        decimal_places=6,
        null=True,
        blank=True,
        help_text=_l("The charged currency per one of the currency paid in."),
    )
    external_ref = models.CharField(
        max_length=200,
        blank=True,
        help_text=_l(
            "Where it came from, such as an email's message id: the same reference "
            "updates this expense instead of adding another."
        ),
    )
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "pk"]
        indexes = [models.Index(fields=["owner", "date"])]

    def __str__(self):
        return self.description


def expense_receipt_path(instance, filename) -> str:
    # A random name: the address gives nothing away, and the view that serves
    # the file checks that it is the owner asking.
    ext = Path(filename).suffix.lower()[:5]
    return f"expense-receipts/{secrets.token_urlsafe(16)}{ext}"


class ExpenseReceipt(models.Model):
    """A receipt for one of your own expenses: a photo or a PDF. Only ever
    served to the expense's owner."""

    expense = models.ForeignKey(Expense, on_delete=models.CASCADE, related_name="receipts")
    file = models.FileField(upload_to=expense_receipt_path, max_length=200)
    name = models.CharField(max_length=200)
    size = models.PositiveIntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return self.name


class ReceiptUpload(models.Model):
    """A link that takes one file as a receipt for one expense: made through
    the connector, for an assistant or the person to send the original photo
    to. It works once and for a short while, and only its hash is kept."""

    expense = models.ForeignKey(Expense, on_delete=models.CASCADE, related_name="upload_links")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    token_hash = models.CharField(max_length=64, unique=True)
    created = models.DateTimeField(auto_now_add=True)
    expires = models.DateTimeField()
    used = models.DateTimeField(null=True, blank=True)
    # Files sent to it that were refused: a few, and it stops working.
    refused = models.PositiveSmallIntegerField(default=0)

    def __str__(self):
        return f"upload link {self.pk}"


class ExchangeRate(models.Model):
    """One day's reference rates, per euro (ECB, via Frankfurter), cached so
    each day is fetched once."""

    date = models.DateField()
    currency = models.CharField(max_length=3)
    per_euro = models.DecimalField(max_digits=18, decimal_places=6)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["date", "currency"], name="one_rate_per_day")
        ]

    def __str__(self):
        return f"{self.date} {self.currency} {self.per_euro}"


class GeocodeCache(models.Model):
    """Raw geocoder answers, kept so we ask the public service each query once."""

    query = models.CharField(max_length=255, unique=True)
    results = models.JSONField(default=list)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.query


class Overlap(models.Model):
    """A found overlap between one of the viewer's stays and a stay of someone
    they follow, as the viewer may see it. Stored so each is new only once;
    refreshed by travel.overlaps.sync()."""

    class Kind(models.TextChoices):
        OVERLAP = "overlap", _l("Same place, same time")
        NEAR_DATES = "near_dates", _l("Same place, a few days apart")
        NEARBY = "nearby", _l("Nearby, same time")

    viewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="overlaps"
    )
    my_stay = models.ForeignKey(Stay, on_delete=models.CASCADE, related_name="+")
    their_stay = models.ForeignKey(Stay, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    # Overlap window (or, for near misses, the gap between the stays).
    start_date = models.DateField()
    end_date = models.DateField()
    distance_km = models.PositiveIntegerField()
    possible = models.BooleanField(
        default=False, help_text=_l("A stay is tentative, an idea, or has rough dates.")
    )
    together = models.BooleanField(
        default=False, help_text=_l("One stay lists the other person as a companion.")
    )
    first_seen = models.DateTimeField(auto_now_add=True)
    changed = models.DateTimeField(help_text=_l("When it was found or last changed materially."))
    notified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["start_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["viewer", "my_stay", "their_stay"], name="overlap_unique"
            )
        ]

    def __str__(self):
        return f"{self.viewer}: {self.my_stay_id} × {self.their_stay_id} ({self.kind})"


class KnownPerson(models.Model):
    """The owner's private notes on someone they know: a contact or a user
    they follow. Never shown to anyone else, never used for anyone else's
    overlaps."""

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="known_people"
    )
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name="+")
    how_known = models.CharField(_l("How you know them"), max_length=200, blank=True)
    reach_out = models.CharField(
        _l("How to reach them"),
        max_length=200,
        blank=True,
        help_text=_l("Email, phone, WhatsApp, Signal or a link."),
    )
    tags = models.CharField(
        max_length=200, blank=True, help_text=_l("Comma-separated, e.g. colleague, host.")
    )
    last_met = models.DateField(null=True, blank=True)
    lead_weeks = models.PositiveSmallIntegerField(
        _l("Remind me (weeks before)"),
        null=True,
        blank=True,
        help_text=_l("Leave blank to use your default."),
    )
    muted = models.BooleanField(default=False, help_text=_l("No reminders or suggestions."))

    class Host(models.TextChoices):
        UNSET = "", _l("Not set")
        YES = "yes", _l("Yes, they've offered")
        ASK = "ask", _l("Maybe: worth asking")

    can_host = models.CharField(
        _l("Could you stay with them?"),
        max_length=5,
        blank=True,
        choices=Host.choices,
        help_text=_l("Your own note. Never guessed, never shown to them."),
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "person"], name="known_person_unique")
        ]

    def __str__(self):
        return f"{self.owner} knows {self.person}"

    @property
    def tag_list(self) -> list[str]:
        return [t.strip() for t in self.tags.split(",") if t.strip()]


class KnownPlace(models.Model):
    """Where someone the owner knows is based. A city matches by distance; a
    country matches any stay in that country."""

    class Scope(models.TextChoices):
        CITY = "city", _l("This city and around")
        COUNTRY = "country", _l("Anywhere in the country")

    known = models.ForeignKey(KnownPerson, on_delete=models.CASCADE, related_name="places")
    place = models.ForeignKey(Place, on_delete=models.PROTECT, related_name="+")
    scope = models.CharField(max_length=10, choices=Scope.choices, default=Scope.CITY)
    note = models.CharField(max_length=120, blank=True, help_text=_l("e.g. usually there Dec-Feb"))
    from_date = models.DateField(
        _l("Based there from"), null=True, blank=True, help_text=_l("Leave blank if always.")
    )
    until_date = models.DateField(
        _l("Until"), null=True, blank=True, help_text=_l("Leave blank if still there.")
    )

    def __str__(self):
        return f"{self.known.person} in {self.place}"

    def covers(self, start, end) -> bool:
        """Whether they are based here on any day from start to end."""
        if self.from_date and self.from_date > end:
            return False
        return not (self.until_date and self.until_date < start)


class ReachOut(models.Model):
    """What the owner did about someone they know near one of their stays."""

    class Status(models.TextChoices):
        PENDING = "pending", _l("Pending")
        SKIPPED = "skipped", _l("Not this trip")
        MET = "met", _l("Met")

    known = models.ForeignKey(KnownPerson, on_delete=models.CASCADE, related_name="reach_outs")
    stay = models.ForeignKey(Stay, on_delete=models.CASCADE, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    snooze_until = models.DateField(null=True, blank=True)
    reminded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["known", "stay"], name="reach_out_unique")]

    def __str__(self):
        return f"{self.known} for stay {self.stay_id}: {self.status}"


class Change(models.Model):
    """The audit log: every create, update and delete of a stay or event,
    who made it and through which channel ("web", "mcp:Claude", ...), with
    the values before and after, so a change can be undone."""

    class Action(models.TextChoices):
        CREATE = "create", _l("Added")
        UPDATE = "update", _l("Changed")
        DELETE = "delete", _l("Deleted")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="changes"
    )
    channel = models.CharField(max_length=80, default="web")
    action = models.CharField(max_length=10, choices=Action.choices)
    kind = models.CharField(max_length=10)  # stay | event | booking | expense
    item_id = models.PositiveBigIntegerField()
    label = models.CharField(max_length=300, blank=True)
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField(null=True, blank=True)
    external_ref = models.CharField(max_length=200, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    undone_at = models.DateTimeField(null=True, blank=True)
    # Set on the changes an undo made, pointing at the change it undid.
    reverts = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Whose plan it changed, when a travel partner (`user`) changed it.
    plan_of = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="+",
    )

    class Meta:
        ordering = ["-created", "-pk"]
        indexes = [
            models.Index(fields=["user", "-created"]),
            models.Index(fields=["kind", "item_id"]),
        ]

    def __str__(self):
        return f"{self.user} {self.action} {self.kind} {self.item_id} via {self.channel}"


class Draft(models.Model):
    """A stay or event proposed from an outside source (a booking email read
    by Claude, an itinerary), waiting for the owner to confirm or discard.
    Nothing from outside goes straight into the plan."""

    class Status(models.TextChoices):
        PENDING = "pending", _l("Waiting for review")
        CONFIRMED = "confirmed", _l("Saved")
        DISCARDED = "discarded", _l("Discarded")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="drafts"
    )
    kind = models.CharField(max_length=10)  # stay | event | booking
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    # Form data, as for services.save_stay / save_event.
    data = models.JSONField(default=dict)
    place_label = models.CharField(max_length=300, blank=True)
    source = models.CharField(max_length=200, blank=True, help_text=_l("Where it came from"))
    external_ref = models.CharField(max_length=200, blank=True)
    # An existing item this probably is: same reference, or same dates and place.
    match_id = models.PositiveBigIntegerField(null=True, blank=True)
    match_reason = models.CharField(max_length=20, blank=True)
    problems = models.JSONField(default=dict, blank=True)
    # Things to look at before saving that don't stop it: a doubtful place match.
    warnings = models.JSONField(default=list, blank=True)
    channel = models.CharField(max_length=80, default="web")
    created = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    item_id = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["created", "pk"]

    def __str__(self):
        return f"{self.kind} draft {self.data.get('title') or self.place_label} ({self.status})"


class ShareOverride(models.Model):
    """How much one group sees of one stay, event or trip, overriding each
    member's own level. A trip's level applies to its stays and loose events
    unless they have their own."""

    audience = models.ForeignKey(Audience, on_delete=models.CASCADE, related_name="overrides")
    level = models.CharField(max_length=10, choices=ShareLevel.choices)
    stay = models.ForeignKey(
        Stay, null=True, blank=True, on_delete=models.CASCADE, related_name="overrides"
    )
    event = models.ForeignKey(
        Event, null=True, blank=True, on_delete=models.CASCADE, related_name="overrides"
    )
    trip = models.ForeignKey(
        Trip, null=True, blank=True, on_delete=models.CASCADE, related_name="overrides"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(stay__isnull=False, event__isnull=True, trip__isnull=True)
                | Q(stay__isnull=True, event__isnull=False, trip__isnull=True)
                | Q(stay__isnull=True, event__isnull=True, trip__isnull=False),
                name="override_one_target",
            ),
            models.UniqueConstraint(
                fields=["audience", "stay"], condition=Q(stay__isnull=False), name="override_stay"
            ),
            models.UniqueConstraint(
                fields=["audience", "event"],
                condition=Q(event__isnull=False),
                name="override_event",
            ),
            models.UniqueConstraint(
                fields=["audience", "trip"], condition=Q(trip__isnull=False), name="override_trip"
            ),
        ]

    def __str__(self):
        return f"{self.audience}: {self.level} on {self.stay or self.event or self.trip}"


class Subscription(models.Model):
    """A user's Paddle subscription, kept in step by Paddle's webhooks
    (travel.billing). The app reads only this row to decide access."""

    class Status(models.TextChoices):
        ACTIVE = "active", _l("Active")
        TRIALING = "trialing", _l("Trial")
        PAST_DUE = "past_due", _l("Payment due")
        PAUSED = "paused", _l("Paused")
        CANCELED = "canceled", _l("Cancelled")

    class Source(models.TextChoices):
        PADDLE = "paddle", _l("Paddle (web)")
        APPLE = "apple", _l("App Store")
        GOOGLE = "google", _l("Google Play")

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="subscription"
    )
    source = models.CharField(
        max_length=8,
        choices=Source.choices,
        default=Source.PADDLE,
        help_text=_l("Where it was bought, so it is managed in the right place."),
    )
    paddle_subscription_id = models.CharField(max_length=64, unique=True)
    paddle_customer_id = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices)
    price_id = models.CharField(max_length=64, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    cancel_at = models.DateTimeField(
        null=True, blank=True, help_text=_l("When a scheduled cancellation takes effect.")
    )
    event_at = models.DateTimeField(
        null=True, blank=True, help_text=_l("When the last event applied here happened.")
    )
    updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user}: {self.status}"


class BillingEvent(models.Model):
    """Paddle webhook events already handled, so a retried delivery is
    applied only once."""

    event_id = models.CharField(max_length=64, unique=True)
    event_type = models.CharField(max_length=64)
    received = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.event_type} {self.event_id}"


class Finding(CodeMixin, models.Model):
    """One thing to know or do before a trip: from the local checks
    (travel.agent_rules), the research agent (travel.agent) or the user's
    own assistant through the connector. One row per (user, key), updated in
    place; a material change reopens it and announces it again."""

    class Kind(models.TextChoices):
        ENTRY = "entry", _l("Entry and visas")
        STAY_LIMIT = "stay_limit", _l("Stay limits")
        DOCUMENT = "document", _l("Documents")
        HEALTH = "health", _l("Health")
        ADVISORY = "advisory", _l("Advisories and news")
        PREP = "prep", _l("Practical prep")
        OTHER = "other", _l("Other")

    class Urgency(models.TextChoices):
        URGENT = "urgent", _l("Urgent")
        SOON = "soon", _l("Do soon")
        INFO = "info", _l("Good to know")

    class State(models.TextChoices):
        OPEN = "open", _l("To do")
        DONE = "done", _l("Done")
        DISMISSED = "dismissed", _l("Dismissed")

    class Source(models.TextChoices):
        RULES = "rules", _l("Calculated from your plan")
        AGENT = "agent", _l("Research agent")
        CONNECTOR = "connector", _l("Your assistant")
        USER = "user", _l("Added by you")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="findings"
    )
    code = models.CharField(
        max_length=8, unique=True, editable=False, help_text=_l("Short random id used in links.")
    )
    key = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.OTHER)
    urgency = models.CharField(max_length=8, choices=Urgency.choices, default=Urgency.INFO)
    state = models.CharField(max_length=10, choices=State.choices, default=State.OPEN)
    source = models.CharField(max_length=10, choices=Source.choices)
    title = models.CharField(max_length=200)
    detail = models.TextField(blank=True)
    country = models.CharField(max_length=2, blank=True)
    stay = models.ForeignKey(
        Stay, null=True, blank=True, on_delete=models.SET_NULL, related_name="findings"
    )
    trip = models.ForeignKey(
        "Trip", null=True, blank=True, on_delete=models.SET_NULL, related_name="findings"
    )
    due = models.DateField(null=True, blank=True)
    sources = models.JSONField(default=list, blank=True, help_text="[{title, url}]")
    checked_at = models.DateTimeField()
    fingerprint = models.CharField(max_length=64)
    notified_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "key"], name="finding_unique_key"),
        ]
        indexes = [models.Index(fields=["user", "state"])]

    def __str__(self):
        return self.title

    @property
    def overdue(self) -> bool:
        return self.due is not None and self.due < timezone.localdate()

    @property
    def own(self) -> bool:
        """A step the user wrote themselves, not something worked out or looked up."""
        return self.source == self.Source.USER


class PlaceBrief(models.Model):
    """Practical notes on a country (city blank) or city, shared by every
    user: about the place, never about anyone's plans. Researched once,
    refreshed when stale (settings.AGENT_BRIEF_DAYS)."""

    class By(models.TextChoices):
        AGENT = "agent", _l("Research agent")
        CONNECTOR = "connector", "A traveller's assistant"

    country = models.CharField(max_length=2)
    city = models.CharField(max_length=120, blank=True)
    city_key = models.CharField(max_length=120, blank=True, editable=False)
    summary = models.TextField()
    on_the_side = models.TextField(
        blank=True, help_text=_l("Co-working, studios, classes and activities.")
    )
    sources = models.JSONField(default=list)
    checked_at = models.DateTimeField()
    researched_by = models.CharField(max_length=10, choices=By.choices)
    updated = models.DateTimeField(auto_now=True)
    # Written because a made-up test account asked: only they ever see it.
    for_test = models.BooleanField(default=False, editable=False)

    objects = wall.RealContent()
    all_rows = models.Manager()  # noqa: DJ012

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["country", "city_key", "for_test"], name="brief_unique_place_side"
            ),
        ]

    def __str__(self):
        return f"{self.city}, {self.country}" if self.city else self.country

    def save(self, *args, **kwargs):
        self.country = self.country.upper()
        self.city_key = self.city.strip().casefold()
        super().save(*args, **kwargs)


class AgentRun(models.Model):
    """One call to the research model, with what it cost, so budgets hold
    and pricing can be set from real numbers."""

    class Status(models.TextChoices):
        OK = "ok", _l("Done")
        FAILED = "failed", _l("Failed")

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,  # nobody: the app's own searches, for events and season notes
        blank=True,
        on_delete=models.CASCADE,
        related_name="agent_runs",
    )
    started = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.FAILED)
    model = models.CharField(max_length=60, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    cache_read_tokens = models.PositiveIntegerField(default=0)
    cache_write_tokens = models.PositiveIntegerField(default=0)
    web_searches = models.PositiveIntegerField(default=0)
    cost_usd = models.DecimalField(max_digits=8, decimal_places=4, default=0)
    findings = models.PositiveIntegerField(default=0)
    briefs = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)
    # Countries (codes) that a run on someone's trips didn't get to: the next goes on there.
    not_reached = models.JSONField(default=list, blank=True)
    # Countries whose rules are known, and whose notes and other findings it didn't get to.
    no_notes = models.JSONField(default=list, blank=True)

    class Purpose(models.TextChoices):
        PLAN = "plan", _l("Upcoming trips")
        ADVENTURE = "adventure", _l("An adventure")
        IDEAS = "ideas", _l("Ideas for adventures")
        CHAT = "chat", _l("The assistant page")
        GROUP = "group", _l("The assistant in a group trip")
        GUIDE = "guide", _l("A place guide")
        DECIDE = "decide", _l("Research for a decision")
        EVENTS = "events", _l("Events")
        SEASONS = "seasons", _l("Seasons")
        PASTE = "paste", _l("A pasted confirmation")
        FILE = "file", _l("A file sent to Vee")

    purpose = models.CharField(max_length=10, choices=Purpose.choices, default=Purpose.PLAN)
    # The server process doing it (travel/jobs.py), to tell when it was lost.
    process = models.CharField(max_length=120, blank=True, default="", db_default="")

    class Meta:
        ordering = ["-started"]

    def __str__(self):
        who = self.user or self.get_purpose_display()
        return f"{who} {self.started:%Y-%m-%d} {self.status}"


class AgentAllowance(models.Model):
    """One person's limits on research, set by staff in the admin, and the
    extra they bought. Without a row the plan's monthly budget applies."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="agent_allowance"
    )
    monthly_budget_usd = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        help_text=_l("Model cost per calendar month, in USD. Empty: the plan's budget."),
    )
    extra_usd = models.DecimalField(
        max_digits=8,
        decimal_places=4,
        default=0,
        help_text=_l("Bought or granted on top; used once the month's budget is spent."),
    )
    paused = models.BooleanField(default=False, help_text=_l("No research at all for this person."))
    note = models.CharField(max_length=200, blank=True)
    updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user}"


class NewsletterSubscriber(models.Model):
    """Someone who left their address on the public homepage: tell them when
    sign-up opens, and send the newsletter. Anyone can type any address, so
    they get one email asking them to confirm (confirmed_at), and nothing
    more until they do."""

    email = models.EmailField(unique=True)
    language = models.CharField(max_length=10, blank=True, choices=settings.LANGUAGES)
    created = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmation_sent_at = models.DateTimeField(null=True, blank=True)
    last_sent_at = models.DateTimeField(null=True, blank=True, help_text=_l("Last newsletter."))
    unsubscribed_at = models.DateTimeField(null=True, blank=True)
    set_aside_at = models.DateTimeField(null=True, blank=True)  # by the owner (travel.leads)
    # The owner typed the address to invite someone who hadn't left it here. Not
    # confirmed, so no newsletter; nor are they asked to confirm unless they join.
    typed_in = models.BooleanField(default=False, editable=False)
    source = models.CharField(max_length=60, blank=True, editable=False)
    campaign = models.CharField(max_length=60, blank=True, editable=False)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return self.email


class SiteLimits(models.Model):
    """Numbers the people who run the site change in the back office, with no
    deploy. One row; none yet means the defaults."""

    # Events and meetups one person may have coming up (travel.whatson).
    events_open = models.PositiveSmallIntegerField(default=60)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "site limits"

    def __str__(self):
        return "Site limits"

    @classmethod
    def now(cls) -> "SiteLimits":
        return cls.objects.order_by("pk").first() or cls()


# More models, in their own files. Imported last: they refer to the ones above.
from .models_budget import Bucket, Budget, Loan, LoanRepayment  # noqa: E402, F401
from .models_claims import (  # noqa: E402, F401
    Claim,
    ClaimFile,
    ClaimItem,
    ClaimLog,
    ClaimPayment,
    ClaimReminder,
    ClaimVisit,
    InsurancePolicy,
    PolicyPeriod,
)
from .models_costs import TripCost, TripCostShare, TripReceipt  # noqa: E402, F401
from .models_decide import (  # noqa: E402, F401
    Decision,
    DecisionShare,
    Option,
    OptionPreference,
    OptionRating,
    OptionStop,
    OptionSuggestion,
    Priority,
)
from .models_group import (  # noqa: E402, F401
    Block,
    MessageReport,
    TripIdea,
    TripMember,
    TripMessage,
    TripStop,
    TripTask,
)
from .models_history import VisitedCity, VisitedCountry  # noqa: E402, F401


class ProviderLead(models.Model):
    """A travel business that asked, on the homepage, to hear when providers
    can join (see BUILD_PLAN "Offers from travel businesses"). Only a list of
    people to write to: there are no provider accounts yet."""

    class Kind(models.TextChoices):
        STAY = "stay", _l("Somewhere to stay")
        TOURS = "tours", _l("Tours, guides or activities")
        AGENCY = "agency", _l("Travel agency or trip planner")
        TRANSPORT = "transport", _l("Transport or transfers")
        WORK = "work", _l("Co-working or studio")
        OTHER = "other", _l("Something else")

    business = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.OTHER)
    email = models.EmailField()
    website = models.URLField(blank=True)
    where = models.CharField(max_length=160, blank=True, help_text=_l("Places they serve."))
    note = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    contacted_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.business} ({self.get_kind_display()})"


class TeamLead(models.Model):
    """A company that asked, on the homepage, to hear when the Team plan
    opens. Kept apart from provider leads: these are customers, not
    partners. Only a list of people to write to: there are no teams yet."""

    class Size(models.TextChoices):
        SMALL = "2-10", _l("5 to 10")  # the plan starts at five; the stored value is older
        MEDIUM = "11-25", _l("11 to 25")
        LARGE = "26-50", _l("26 to 50")
        MORE = "51+", _l("More than 50")

    class Kind(models.TextChoices):
        REMOTE = "remote", _l("A remote team")
        AGENCY = "agency", _l("A travel agency or trip organiser")
        OTHER = "other", _l("Something else")

    company = models.CharField(max_length=120)
    email = models.EmailField()
    size = models.CharField(max_length=5, choices=Size.choices, default=Size.SMALL)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.OTHER)
    uses_now = models.CharField(
        max_length=200, blank=True, help_text=_l("What they use for this today.")
    )
    language = models.CharField(max_length=10, blank=True)
    source = models.CharField(max_length=40, blank=True)
    campaign = models.CharField(max_length=60, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    contacted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def __str__(self):
        return f"{self.company} ({self.get_size_display()})"


from .models_assistant import (  # noqa: E402, F401
    AssistantChat,
    AssistantTurn,
    TripAsk,
    TripProposal,
    VeeNotice,
)
from .models_board import Board, BoardChange, Card, CardComment  # noqa: E402, F401
from .models_bucket import (  # noqa: E402,F401
    Adventure,
    AdventureInterest,
    AdventureResearch,
    IdeaRequest,
)
from .models_files import BookingFile, ChatFile  # noqa: E402, F401
from .models_guides import DecisionResearch, GuideRequest, PlaceGuide  # noqa: E402, F401
from .models_jobs import Worker  # noqa: E402, F401
from .models_lists import (  # noqa: E402,F401
    AdventureList,
    ListComment,
    ListIdea,
    ListMember,
    ListVote,
)
from .models_offers import ContactOffer  # noqa: E402, F401
from .models_packing import PackingItem, PackingList  # noqa: E402, F401
from .models_partners import EditedTogether, OneStay, OwnNote, Partnership  # noqa: E402, F401
from .models_push import PushSubscription  # noqa: E402, F401
from .models_seasons import Destination, SeasonNote  # noqa: E402,F401
from .models_social import (  # noqa: E402,F401
    CurrentPlace,
    NoteRecipient,
    Tip,
    TipRequest,
    TravelNote,
)
from .models_testset import TestSignIn, TestSpend, TestSwitch  # noqa: E402, F401
from .models_vaccines import SealMark, VaccineDose, VaccineRules  # noqa: E402, F401
from .models_visa import StayPermit  # noqa: E402, F401
from .models_visas import HeldVisa, VisaRules  # noqa: E402, F401
from .models_whatson import (  # noqa: E402,F401
    AffiliateClick,
    BusinessWeek,
    DemandWeek,
    FeaturePurchase,
    Happening,
    HappeningDay,
    HappeningGoing,
    HappeningReport,
    HappeningSearch,
    OnboardingEmail,
    Proposal,
    Provider,
)
