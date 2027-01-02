"""Everything a user has in the app, as JSON (export), and deleting it all
(milestone F2)."""

from django.conf import settings
from django.core import serializers
from django.db import transaction
from django.db.models import Q
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from . import (
    assistant,
    board,
    bucket,
    budgets,
    chat_files,
    claims,
    costs,
    decide,
    decide_share,
    group,
    health_consent,
    held_visas,
    history,
    lists,
    loans,
    notes,
    now,
    packing,
    partners,
    plug,
    starred,
    tips,
    vaccines,
    whatson,
)
from .models import (
    AgentAllowance,
    AgentRun,
    Audience,
    Booking,
    BookingFile,
    Change,
    ContactOffer,
    Draft,
    Event,
    Expense,
    ExpenseReceipt,
    Finding,
    Follow,
    Invite,
    KnownPerson,
    KnownPlace,
    Person,
    Place,
    ReachOut,
    ShareOverride,
    Stay,
    StayPermit,
    Subscription,
    Trip,
)
from .models_assistant import TripAsk
from .models_bucket import AdventureReport
from .models_guides import DecisionResearch, GuideRequest
from .models_push import PushSubscription
from .models_whatson import AffiliateClick, OnboardingEmail, Provider

# Secrets that stay out of the file even though they're the user's own.
SECRET_FIELDS = {"calendar_key", "follow_token"}


def _rows(qs) -> list[dict]:
    rows = serializers.serialize("python", qs)
    for row in rows:
        for key in SECRET_FIELDS & set(row["fields"]):
            del row["fields"][key]
    return [{"model": r["model"].split(".")[-1], "id": r["pk"], **r["fields"]} for r in rows]


def export(user) -> dict:
    people = Person.objects.filter(Q(user=user) | Q(owner=user))
    stays = Stay.objects.filter(person__in=people)
    events = Event.objects.filter(person__in=people)
    known = KnownPerson.objects.filter(owner=user)
    place_ids = set(stays.values_list("place_id", flat=True)) | set(
        events.exclude(place=None).values_list("place_id", flat=True)
    )
    place_ids |= set(KnownPlace.objects.filter(known__in=known).values_list("place_id", flat=True))
    if user.profile.home_base_id:
        place_ids.add(user.profile.home_base_id)
    return {
        "exported_at": timezone.now().isoformat(),
        "account": {
            "username": user.username,
            "email": user.email,
            "date_joined": user.date_joined.isoformat(),
        },
        "profile": _rows([user.profile])[0],
        "people": _rows(people),
        "copies_offered_to_contacts": _rows(ContactOffer.objects.filter(contact__owner=user)),
        "places": _rows(Place.objects.filter(pk__in=place_ids)),
        "stays": _rows(stays),
        "events": _rows(events),
        "trips": _rows(Trip.objects.filter(owner=user)),
        "bookings": _rows(Booking.objects.filter(owner=user)),
        "expenses": _rows(Expense.objects.filter(owner=user)),
        # The files themselves come beside this one (`files`).
        "files": [
            {"file": path, "name": row.name, "on": on, "added": row.created}
            for path, row, on in files(user)
        ],
        "following": [
            {"user": f.followed.username, "status": f.status, "level": f.level}
            for f in Follow.objects.filter(follower=user, asks=None).select_related("followed")
        ],
        # In their own words: whether there is such an account isn't said.
        "asked_to_follow": [{"typed": a.typed, "asked": a.created} for a in user.follow_asks.all()],
        "followers": [
            {"user": f.follower.username, "status": f.status, "level": f.level}
            for f in Follow.objects.filter(followed=user).select_related("follower")
        ],
        "groups": [
            {"name": g.name, "members": [m.follower.username for m in g.members.all()]}
            for g in Audience.objects.filter(owner=user).prefetch_related("members__follower")
        ],
        "group_levels": _rows(ShareOverride.objects.filter(audience__owner=user)),
        "people_i_know": _rows(known),
        "people_i_know_places": _rows(KnownPlace.objects.filter(known__in=known)),
        "reach_outs": _rows(ReachOut.objects.filter(known__in=known)),
        "drafts": _rows(Draft.objects.filter(user=user)),
        "change_history": _rows(
            Change.objects.filter(Q(user=user, plan_of=None) | Q(plan_of=user))
        ),
        "travel_partners": partners.export_for(user),
        "subscription": _rows(Subscription.objects.filter(user=user)),
        "to_do": _rows(Finding.objects.filter(user=user)),
        "vaccinations": vaccines.export_for(user),
        "health_data_consent": health_consent.as_data(user),
        "visas": held_visas.export_for(user),
        "stay_limits": _rows(StayPermit.objects.filter(owner=user)),
        "research_runs": _rows(AgentRun.objects.filter(user=user)),
        "group_trips": group.export_for(user),
        "undecided_plans": decide.export_for(user),
        "comparing_options_together": decide_share.export_for(user),
        "travel_history": history.export_for(user),
        "group_costs": costs.export_for(user),
        "current_city": now.export_for(user),
        **tips.export_for(user),
        **notes.export_for(user),
        "bucket_list": bucket.export_for(user),
        "shared_adventure_lists": lists.export_for(user),
        **claims.export_for(user),
        **budgets.export_for(user),
        **loans.export_for(user),
        "handoff_boards": board.export_for(user),
        "assistant_conversations": assistant.export_for(user),
        "starred_lists": starred.export_for(user),
        "packing_lists": packing.export_for(user),
        **whatson.export_for(user),
        **plug.export_for(user),
        **_the_rest(user),
    }


def _the_rest(user) -> dict:
    """Small records of what the person did, or was sent, that no part of the
    app has an export of its own for."""
    provider = Provider.objects.filter(user=user).first()
    allowance = AgentAllowance.objects.filter(user=user).first()
    return {
        "invites_sent": [
            {"to": i.email, "sent": i.created, "accepted": i.accepted_at}
            for i in Invite.objects.filter(inviter=user, asks=None, subscriber=None)
        ],
        "guides_asked_for": [
            {"city": g.city, "country": g.country, "season": g.season, "asked": g.created}
            for g in GuideRequest.objects.filter(user=user)
        ],
        "decision_research": [
            {
                "decision": r.decision.title,
                "status": r.status,
                "summary": r.summary,
                "asked": r.created,
            }
            for r in DecisionResearch.objects.filter(user=user).select_related("decision")
        ],
        "assistant_in_group_trips": [
            {
                "trip": a.trip.title,
                "asked": a.message.body,
                "answer": a.reply.body if a.reply and not a.reply.deleted_at else "",
                "at": a.started,
            }
            for a in TripAsk.objects.filter(asker=user).select_related("trip", "message", "reply")
        ],
        # Without the note, which whoever runs the site wrote for themselves.
        "research_allowance": {
            "monthly_budget_usd": allowance.monthly_budget_usd,
            "extra_usd": allowance.extra_usd,
            "paused": allowance.paused,
        }
        if allowance
        else None,
        "emails_for_new_accounts": [
            {"which": e.step, "sent": e.sent} for e in OnboardingEmail.objects.filter(user=user)
        ],
        "partner_links_opened": [
            {
                "kind": c.kind,
                "partner": c.partner,
                "country": c.country,
                "days_ahead": c.days_ahead,
                "at": c.created,
            }
            for c in AffiliateClick.objects.filter(user=user)
        ],
        "organiser_account": {
            "name": provider.name,
            "website": provider.website,
            "created": provider.created,
            "featured_events_bought": [
                {
                    "event": p.title,
                    "days": p.days,
                    "until": p.featured_until,
                    "amount": p.amount,
                    "currency": p.currency,
                    "bought": p.created,
                }
                for p in provider.purchases.all()
            ],
        }
        if provider
        else None,
        "adventures_reported": [
            {"adventure": r.adventure.title, "reason": r.reason, "reported": r.created}
            for r in AdventureReport.objects.filter(reporter=user).select_related("adventure")
        ],
        # The device's name, never its address or keys.
        "devices_with_notifications": [
            {"device": d.device, "since": d.created}
            for d in PushSubscription.objects.filter(user=user)
        ],
    }


def files(user) -> list[tuple]:
    """(where it is in the download, its row, what it is on) for each file of
    the person's own: receipts, documents on bookings, and what they sent to
    Vee and haven't put anywhere yet."""
    out = []
    for r in ExpenseReceipt.objects.filter(expense__owner=user).select_related("expense"):
        out.append(("receipts", r, {"expense": r.expense_id}))
    for r in BookingFile.objects.filter(booking__owner=user).select_related("booking"):
        out.append(("bookings", r, {"booking": r.booking_id}))
    for r in chat_files.waiting(user):
        out.append(("sent-to-vee", r, {}))
    return [
        (f"{folder}/{r.pk}-{r.name.replace('/', '-')}", r, {**on, "deleted_on": r.expires})
        if folder == "sent-to-vee"
        else (f"{folder}/{r.pk}-{r.name.replace('/', '-')}", r, on)
        for folder, r, on in out
    ]


# Where each kind of record that belongs to an account, or names one, is in the
# file. A new model that points at an account goes here or on NOT_EXPORTED: a
# test asks for it (test_export).
EXPORTED = {
    "Partnership": "travel_partners",
    "OneStay": "travel_partners",
    "OwnNote": "travel_partners",
    "Adventure": "bucket_list",
    "AdventureInterest": "bucket_list",
    "AdventureList": "shared_adventure_lists",
    "ListMember": "shared_adventure_lists",
    "ListIdea": "shared_adventure_lists",
    "ListVote": "shared_adventure_lists",
    "ListComment": "shared_adventure_lists",
    "AdventureReport": "adventures_reported",
    "AffiliateClick": "partner_links_opened",
    "AgentAllowance": "research_allowance",
    "AgentRun": "research_runs",
    "AssistantChat": "assistant_conversations",
    "Audience": "groups",
    "Block": "group_trips",
    "Board": "handoff_boards",
    "Booking": "bookings",
    "ChatFile": "files",
    "Bucket": "named_budgets",
    "Budget": "budgets",
    "Change": "change_history",
    "Claim": "insurance_claims",
    "ClaimFile": "insurance_claims",
    "CurrentPlace": "current_city",
    "Decision": "undecided_plans",
    "DecisionResearch": "decision_research",
    "DecisionShare": "comparing_options_together",
    "Draft": "drafts",
    "Expense": "expenses",
    "Finding": "to_do",
    "Follow": "following",
    "FollowAsk": "asked_to_follow",
    "GuideRequest": "guides_asked_for",
    "Happening": "events_added",
    "HappeningGoing": "events_joining",
    "HappeningReport": "events_reported",
    "IdeaRequest": "bucket_list",
    "InsurancePolicy": "insurance_policy",
    "Invite": "invites_sent",
    "KnownPerson": "people_i_know",
    "Loan": "loans",
    "MessageReport": "group_trips",
    "NoteRecipient": "travel_note_people",
    "OnboardingEmail": "emails_for_new_accounts",
    "OptionPreference": "comparing_options_together",
    "OptionSuggestion": "comparing_options_together",
    "PackingList": "packing_lists",
    "Person": "people",
    "PlaceList": "starred_lists",
    "Priority": "undecided_plans",
    "Profile": "profile",
    "Provider": "organiser_account",
    "PushSubscription": "devices_with_notifications",
    "StayPermit": "stay_limits",
    "Subscription": "subscription",
    "Tip": "tips",
    "TipRequest": "questions_asked",
    "TravelNote": "travel_notes_sent",
    "Trip": "trips",
    "TripAsk": "assistant_in_group_trips",
    "TripCost": "group_costs",
    "TripIdea": "group_trips",
    "TripMember": "group_trips",
    "TripMessage": "group_trips",
    "TripReceipt": "group_costs",
    "TripStop": "group_trips",
    "TripTask": "group_trips",
    "VaccineDose": "vaccinations",
    "ContactOffer": "copies_offered_to_contacts",
    "HealthConsent": "health_data_consent",
    "HeldVisa": "visas",
    "VisitedCity": "travel_history",
    "VisitedCountry": "travel_history",
}
NOT_EXPORTED = {
    "VeeNotice": "only that a notice was shown; its words are in the conversation",
    "Overlap": "worked out again from the stays, which are in the file",
    "PlaceGuide": "a guide everyone reads; it only notes whose assistant sent it in",
    "PotLabel": "a shared pot's label; the ones on the person's costs are with those costs",
    "Proposal": "the site's own office records, which note who decided",
    "ReceiptUpload": "one-time upload links: a hash and when it ran out; the receipt is exported",
    "TestSignIn": "sign-in links for the made-up test accounts",
    "TestSwitch": "a setting of the site, which notes who changed it",
    "TripProposal": "a suggestion to a whole group trip, which notes who answered it",
}


@transaction.atomic
def delete_account(user) -> None:
    """Delete the user and everything of theirs: plans, contacts, trips,
    money, follows, tokens. Shared places stay (they hold no personal data).

    A group trip they organise is not taken from the others: it passes to
    a co-organiser, or else the member who joined first, and is only deleted
    if nobody else is on it.
    Shared costs they paid or had a share of stay with the others, under
    "Someone who left". That holds for a pot or group trip they have ended
    too: it stays ended, and passes to the member who joined first, so what
    the others spent and owe each other there does not change. And a cost
    someone privately split with them stays split, the same way."""
    from .models_costs import TripCost

    for trip in Trip.objects.filter(owner=user, shared=True):
        if heirs := group.heirs(trip, user):
            group.hand_over(user, trip, heirs[0])
    for trip in Trip.objects.filter(owner=user, shared=False):
        heirs = group.heirs(trip, user)
        if heirs and TripCost.objects.filter(trip=trip).exists():
            group._pass_to(user, trip, heirs[0])
    _keep_shared_costs(user)
    _keep_splits(user)
    user.delete()


LEFT_COLOUR = "#7d7767"  # graphite: nobody's choice, and not theirs
SPLIT_LISTS = ("split_with", "settled_with", "lost_with")


def _keep_splits(user) -> None:
    """A cost someone else keeps, split with this person or paid by them, is
    that other person's own record: it stays split as it was. In the person's
    place comes a stand-in that belongs to its owner and reads "Someone who
    left", without their name. One for each owner, so what they owe there
    adds up as before, and two people who left stay two."""
    me = user.person
    named = Q(paid_by=me)
    for field in SPLIT_LISTS:
        named |= Q(**{field: me})
    expenses = Expense.objects.filter(named).exclude(owner=user).select_related("owner").distinct()
    stand_ins: dict[int, Person] = {}
    for e in expenses:
        if e.owner_id not in stand_ins:
            with translation.override(e.owner.profile.language or settings.LANGUAGE_CODE):
                name = _("Someone who left")
            stand_ins[e.owner_id] = Person.objects.create(
                owner=e.owner, name=name, colour=LEFT_COLOUR, left=True
            )
        other = stand_ins[e.owner_id]
        for field in SPLIT_LISTS:
            people = getattr(e, field)
            if people.filter(pk=me.pk).exists():
                people.add(other)
                people.remove(me)
        changes = {}
        if e.paid_by_id == me.pk:
            changes["paid_by"] = other
        if str(me.pk) in (e.split_parts or {}):
            changes["split_parts"] = _swapped(e.split_parts, me.pk, other.pk)
        if changes:
            Expense.objects.filter(pk=e.pk).update(**changes)
    # The owners' own logs too, so an earlier change can still be undone.
    for change in Change.objects.filter(user_id__in=list(stand_ins), kind="expense"):
        other = stand_ins[change.user_id]
        before = _in_log(change.before, me.pk, other.pk)
        after = _in_log(change.after, me.pk, other.pk)
        if (before, after) != (change.before, change.after):
            Change.objects.filter(pk=change.pk).update(before=before, after=after)


def _swapped(parts: dict, old: int, new: int) -> dict:
    return {str(new) if k == str(old) else k: v for k, v in parts.items()}


def _in_log(values: dict | None, old: int, new: int) -> dict | None:
    if not values:
        return values
    out = dict(values)
    for field in SPLIT_LISTS:
        if isinstance(out.get(field), list):
            out[field] = [new if pk == old else pk for pk in out[field]]
    if out.get("paid_by") == old:
        out["paid_by"] = new
    if isinstance(out.get("split_parts"), dict):
        out["split_parts"] = _swapped(out["split_parts"], old, new)
    return out


def _keep_shared_costs(user) -> None:
    """What was paid and owed in a pot or group trip belongs to everyone in
    it: one person leaving the site must not change what the others owe each
    other. So where the person paid a cost or has a share, their place stays,
    with no account behind it, and reads "Someone who left". Nothing that
    names them is kept."""
    from .models_group import TripMember

    left = TripMember.Status.LEFT
    for member in (
        TripMember.objects.filter(user=user)  # also where the pot or trip has ended
        .exclude(trip__owner=user)  # theirs alone by now: it goes with them
        .filter(Q(costs_paid__isnull=False) | Q(cost_shares__isnull=False))
        .distinct()
    ):
        if member.status == TripMember.Status.JOINED:
            group._take_out(member)
        member.user = None
        member.email = ""
        member.status = left
        member.muted = True
        member.save()
