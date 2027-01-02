from django.contrib import admin
from django.db.models import F, Sum

from . import agent, billing, packing, wall
from .models import (
    AgentAllowance,
    AgentRun,
    Audience,
    BillingEvent,
    Change,
    Event,
    Finding,
    Follow,
    GeocodeCache,
    Invite,
    KnownPerson,
    KnownPlace,
    NewsletterSubscriber,
    Overlap,
    Person,
    Place,
    PlaceBrief,
    Profile,
    ProviderLead,
    ReachOut,
    ShareOverride,
    Stay,
    Subscription,
    TeamLead,
)


@admin.register(Place)
class PlaceAdmin(admin.ModelAdmin):
    list_display = ["name", "city", "country", "lat", "lng", "source"]
    search_fields = ["name", "city", "country"]
    list_filter = ["country", "source"]


@admin.register(Person)
class PersonAdmin(admin.ModelAdmin):
    list_display = ["name", "user", "owner", "colour"]
    search_fields = ["name"]


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ["user", "home_base", "complimentary"]
    list_editable = ["complimentary"]


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ["user", "status", "price_id", "current_period_end", "cancel_at", "updated"]
    list_filter = ["status"]
    search_fields = ["user__username", "paddle_subscription_id", "paddle_customer_id"]
    readonly_fields = ["updated"]


@admin.register(AgentRun)
class AgentRunAdmin(admin.ModelAdmin):
    """What research costs, per run, for budgets and pricing."""

    list_display = [
        "started", "user", "test", "purpose", "status", "model", "tokens", "web_searches",
        "cost_usd",
    ]  # fmt: skip
    list_filter = ["user__profile__is_test", "purpose", "status", "model"]
    list_select_related = ["user__profile"]
    search_fields = ["user__username", "user__email"]
    date_hierarchy = "started"
    readonly_fields = [f.name for f in AgentRun._meta.fields]

    @admin.display(description="Test account", boolean=True)
    def test(self, run):
        return wall.is_test(run.user)

    @admin.display(description="Tokens in / out")
    def tokens(self, run):
        read = run.input_tokens + run.cache_read_tokens + run.cache_write_tokens
        return f"{read:,} / {run.output_tokens:,}"


@admin.register(AgentAllowance)
class AgentAllowanceAdmin(admin.ModelAdmin):
    """Limits on what one person's research may cost. Add a row to give
    someone a different monthly budget than their plan's, to grant extra, or
    to pause them. Server-wide limits are settings: AGENT_MONTHLY_BUDGET_USD,
    AGENT_MAX_MONTHLY_BUDGET_USD and AGENT_GLOBAL_MONTHLY_BUDGET_USD."""

    list_display = [
        "user", "plan", "spent_this_month", "budget", "extra_usd", "tokens_this_month", "paused",
    ]  # fmt: skip
    list_filter = ["paused"]
    search_fields = ["user__username", "user__email", "note"]
    autocomplete_fields = ["user"]
    readonly_fields = ["spent_this_month", "tokens_this_month", "plan", "updated"]

    @admin.display(description="Plan")
    def plan(self, row):
        return billing.LABELS[billing.plan(row.user)]

    @admin.display(description="Spent this month (USD)")
    def spent_this_month(self, row):
        return f"{agent.spent_this_month(row.user):.2f}"

    @admin.display(description="Monthly budget (USD)")
    def budget(self, row):
        return f"{agent.monthly_budget(row.user):.2f}"

    @admin.display(description="Tokens this month")
    def tokens_this_month(self, row):
        runs = AgentRun.objects.filter(user=row.user, started__gte=agent._month_start())
        tokens = (
            F("input_tokens")
            + F("output_tokens")
            + F("cache_read_tokens")
            + F("cache_write_tokens")
        )
        total = runs.aggregate(t=Sum(tokens))["t"]
        return f"{total or 0:,}"


@admin.register(PlaceBrief)
class PlaceBriefAdmin(admin.ModelAdmin):
    """Shared briefs: fix or delete a bad one here."""

    list_display = ["country", "city", "researched_by", "checked_at"]
    list_filter = ["researched_by", "country"]
    search_fields = ["country", "city"]


@admin.register(Finding)
class FindingAdmin(admin.ModelAdmin):
    list_display = ["title", "user", "kind", "urgency", "state", "source", "due"]
    list_filter = ["source", "kind", "urgency", "state"]


@admin.register(BillingEvent)
class BillingEventAdmin(admin.ModelAdmin):
    list_display = ["event_type", "event_id", "received"]
    list_filter = ["event_type"]


@admin.register(Audience)
class AudienceAdmin(admin.ModelAdmin):
    list_display = ["name", "owner"]


@admin.register(ShareOverride)
class ShareOverrideAdmin(admin.ModelAdmin):
    list_display = ["audience", "level", "stay", "event", "trip"]


@admin.register(Follow)
class FollowAdmin(admin.ModelAdmin):
    list_display = ["follower", "followed", "status", "level", "created"]
    list_filter = ["status", "level"]


class EventInline(admin.TabularInline):
    model = Event
    extra = 0
    fields = ["title", "start_date", "end_date", "category", "link"]


@admin.register(Stay)
class StayAdmin(admin.ModelAdmin):
    list_display = ["person", "label", "place", "start_date", "end_date", "category", "status"]
    list_filter = ["person", "category", "status", "visibility"]
    search_fields = ["title", "place__name", "notes"]
    date_hierarchy = "start_date"
    autocomplete_fields = ["place", "companions"]
    inlines = [EventInline]

    def save_formset(self, request, form, formset, change):
        for obj in formset.save(commit=False):
            obj.person = form.instance.person
            obj.save()
        formset.save_m2m()
        for obj in formset.deleted_objects:
            obj.delete()


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ["title", "person", "start_date", "end_date", "category", "stay"]
    list_filter = ["person", "category"]
    autocomplete_fields = ["place", "companions"]


@admin.register(GeocodeCache)
class GeocodeCacheAdmin(admin.ModelAdmin):
    list_display = ["query", "created"]
    search_fields = ["query"]


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    list_display = ["email", "inviter", "created", "accepted_at", "accepted_by"]
    search_fields = ["email", "inviter__username"]
    readonly_fields = ["token_hash", "created", "accepted_at", "accepted_by"]


@admin.register(Overlap)
class OverlapAdmin(admin.ModelAdmin):
    list_display = ["viewer", "my_stay", "their_stay", "kind", "start_date", "end_date"]
    list_filter = ["kind", "possible"]
    raw_id_fields = ["my_stay", "their_stay"]


class KnownPlaceInline(admin.TabularInline):
    model = KnownPlace
    raw_id_fields = ["place"]
    extra = 0


@admin.register(KnownPerson)
class KnownPersonAdmin(admin.ModelAdmin):
    list_display = ["owner", "person", "tags", "last_met", "muted"]
    inlines = [KnownPlaceInline]


@admin.register(ReachOut)
class ReachOutAdmin(admin.ModelAdmin):
    list_display = ["known", "stay", "status", "snooze_until", "reminded_at"]
    raw_id_fields = ["stay"]


@admin.register(Change)
class ChangeAdmin(admin.ModelAdmin):
    list_display = ["created", "user", "action", "kind", "item_id", "label", "channel"]
    list_filter = ["action", "kind", "channel"]
    readonly_fields = [f.name for f in Change._meta.fields]

    def get_queryset(self, request):
        # Packing lists are their owner's alone, and aren't in the back office either.
        return super().get_queryset(request).exclude(kind__in=packing.LOGGED)

    def has_add_permission(self, request):
        return False


@admin.register(NewsletterSubscriber)
class NewsletterSubscriberAdmin(admin.ModelAdmin):
    list_display = ["email", "created", "confirmed_at", "confirmation_sent_at"]
    list_filter = [("confirmed_at", admin.EmptyFieldListFilter)]
    search_fields = ["email"]


@admin.register(ProviderLead)
class ProviderLeadAdmin(admin.ModelAdmin):
    list_display = ["business", "kind", "email", "where", "created", "contacted_at"]
    list_filter = ["kind", ("contacted_at", admin.EmptyFieldListFilter)]
    search_fields = ["business", "email", "where"]


@admin.register(TeamLead)
class TeamLeadAdmin(admin.ModelAdmin):
    list_display = ["company", "size", "kind", "email", "source", "created", "contacted_at"]
    list_filter = ["size", "kind", ("contacted_at", admin.EmptyFieldListFilter)]
    search_fields = ["company", "email"]


# Group trips (travel/models_group.py). Reports are what an operator acts on.
from .models_group import (  # noqa: E402
    Block,
    MessageReport,
    TripIdea,
    TripMember,
    TripMessage,
    TripStop,
    TripTask,
)


@admin.register(MessageReport)
class MessageReportAdmin(admin.ModelAdmin):
    list_display = [
        "created",
        "reporter",
        "message_text",
        "message_author",
        "reason",
        "resolved_at",
    ]
    list_filter = [("resolved_at", admin.EmptyFieldListFilter)]
    raw_id_fields = ["message", "reporter"]

    @admin.display(description="Message")
    def message_text(self, obj):
        return obj.message.body[:120] or "(deleted)"

    @admin.display(description="Written by")
    def message_author(self, obj):
        return obj.message.author


@admin.register(TripMessage)
class TripMessageAdmin(admin.ModelAdmin):
    list_display = ["created", "trip", "author", "kind", "body", "deleted_at"]
    list_filter = ["kind"]
    raw_id_fields = ["trip", "author", "parent", "deleted_by", "mentions"]


@admin.register(TripMember)
class TripMemberAdmin(admin.ModelAdmin):
    list_display = ["trip", "user", "email", "role", "status", "joined_at"]
    list_filter = ["role", "status"]
    raw_id_fields = ["trip", "user", "invited_by"]
    exclude = ["budget_amount", "budget_currency", "budget_level", "budget_shared"]


admin.site.register([TripStop, TripTask, TripIdea, Block])


# Undecided plans (travel/models_decide.py).
from .models_decide import Decision, DecisionVersion, Option, OptionStop, Priority  # noqa: E402


class OptionStopInline(admin.TabularInline):
    model = OptionStop
    extra = 0
    raw_id_fields = ["place"]


@admin.register(Decision)
class DecisionAdmin(admin.ModelAdmin):
    list_display = ["title", "owner", "start_date", "end_date", "status"]
    list_filter = ["status"]
    raw_id_fields = ["owner"]


@admin.register(Option)
class OptionAdmin(admin.ModelAdmin):
    list_display = ["title", "decision", "status", "added_via"]
    raw_id_fields = ["decision", "based_on"]
    inlines = [OptionStopInline]


@admin.register(Priority)
class PriorityAdmin(admin.ModelAdmin):
    list_display = ["label", "weight", "user", "decision"]
    raw_id_fields = ["user", "decision"]


@admin.register(DecisionVersion)
class DecisionVersionAdmin(admin.ModelAdmin):
    list_display = ["decision", "number", "by", "summary", "created"]
    raw_id_fields = ["decision"]


# Tips and questions (travel/models_social.py): what people write for others.
from .models_social import NoteRecipient, Tip, TipRequest, TravelNote  # noqa: E402


@admin.register(Tip)
class TipAdmin(admin.ModelAdmin):
    list_display = ["title", "country", "city", "kind", "author", "created"]
    list_filter = ["kind", "country"]
    search_fields = ["title", "body", "city", "author__username"]
    raw_id_fields = ["author", "request"]


@admin.register(TipRequest)
class TipRequestAdmin(admin.ModelAdmin):
    list_display = ["created", "asker", "asked", "country", "status"]
    list_filter = ["status"]
    raw_id_fields = ["asker", "asked"]


@admin.register(NoteRecipient)
class NoteRecipientAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "status", "created"]
    list_filter = ["status"]
    raw_id_fields = ["owner"]


@admin.register(TravelNote)
class TravelNoteAdmin(admin.ModelAdmin):
    list_display = ["sent_at", "owner", "kind", "text", "sent_to"]
    list_filter = ["kind"]
    raw_id_fields = ["owner", "booking", "stay"]


# The bucket list (travel/models_bucket.py).
from .models_bucket import Adventure, AdventureInterest  # noqa: E402


class AdventureInterestInline(admin.TabularInline):
    model = AdventureInterest
    extra = 0
    raw_id_fields = ["user", "invited_by"]


@admin.register(Adventure)
class AdventureAdmin(admin.ModelAdmin):
    list_display = ["title", "owner", "place", "openness", "community", "status", "created"]
    list_filter = ["openness", "community", "community_blocked", "status"]
    search_fields = ["title", "notes", "owner__username"]
    raw_id_fields = ["owner", "place", "trip"]
    inlines = [AdventureInterestInline]


from .models_bucket import AdventureReport  # noqa: E402


@admin.register(AdventureReport)
class AdventureReportAdmin(admin.ModelAdmin):
    """Reports from the community page. To take an adventure off it for good,
    tick "community blocked" on the adventure."""

    list_display = ["created", "reporter", "adventure", "reason", "resolved_at"]
    list_filter = [("resolved_at", admin.EmptyFieldListFilter)]
    raw_id_fields = ["adventure", "reporter"]


# What's on (travel/models_whatson.py).
from .models_whatson import (  # noqa: E402
    AffiliateClick,
    BusinessWeek,
    FeaturePurchase,
    Happening,
    HappeningReport,
    HappeningSearch,
    Proposal,
    Provider,
)


@admin.register(Happening)
class HappeningAdmin(admin.ModelAdmin):
    """Events and meetups. Tick "hidden" to take one off for everyone."""

    list_display = [
        "title",
        "kind",
        "city",
        "country",
        "starts",
        "by",
        "organiser",
        "featured_until",
        "hidden",
    ]
    list_filter = [
        "kind",
        "by",
        "hidden",
        ("featured_until", admin.EmptyFieldListFilter),
        "country",
    ]
    search_fields = ["title", "city"]
    raw_id_fields = ["added_by"]


@admin.register(HappeningReport)
class HappeningReportAdmin(admin.ModelAdmin):
    list_display = ["created", "reporter", "happening", "resolved_at"]
    list_filter = [("resolved_at", admin.EmptyFieldListFilter)]
    raw_id_fields = ["happening", "reporter"]


@admin.register(AffiliateClick)
class AffiliateClickAdmin(admin.ModelAdmin):
    """Partner links people followed (travel.affiliate)."""

    list_display = ["created", "kind", "partner", "country", "days_ahead"]
    list_filter = ["kind", "partner", "country"]
    readonly_fields = ["user", "kind", "partner", "country", "days_ahead", "created"]


@admin.register(Proposal)
class ProposalAdmin(admin.ModelAdmin):
    """What agents proposed and who decided. Decide them on /office/; the
    permission to change these is what lets a staff member in there."""

    list_display = ["created", "kind", "title", "status", "agent", "decided_by", "decided_at"]
    list_filter = ["status", "kind"]
    readonly_fields = [f.name for f in Proposal._meta.fields]


@admin.register(Provider)
class ProviderAdmin(admin.ModelAdmin):
    """Businesses that run events (travel.providers)."""

    list_display = ["name", "user", "website", "created"]
    search_fields = ["name", "user__username", "user__email"]
    raw_id_fields = ["user"]


@admin.register(FeaturePurchase)
class FeaturePurchaseAdmin(admin.ModelAdmin):
    """Featuring paid for through Paddle, which holds the invoice."""

    list_display = ["created", "provider", "title", "days", "featured_until", "amount", "currency"]
    readonly_fields = [f.name for f in FeaturePurchase._meta.fields]


@admin.register(BusinessWeek)
class BusinessWeekAdmin(admin.ModelAdmin):
    """The weekly figures kept by `manage.py business_report`."""

    list_display = ["week", "created"]
    readonly_fields = ["week", "figures", "created"]


@admin.register(HappeningSearch)
class HappeningSearchAdmin(admin.ModelAdmin):
    list_display = ["city", "country", "month", "searched_at", "found", "error"]
    list_filter = ["country"]
