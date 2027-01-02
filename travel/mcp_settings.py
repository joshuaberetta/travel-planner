"""The user's settings for the connector: everything the website's profile
and settings pages let someone change, readable and changeable here too.

One table, SETTINGS, says what each is, where it is kept and whether other
people see the effect. A setting changed here goes through the same checks
as the website's form. What stays on the website only is in WEBSITE_ONLY,
with the reason: signing in, money, and the connector's own permissions.
A test (travel/tests/test_settings_connector.py) fails when a setting is
added to the website and to neither list."""

from dataclasses import dataclass

from django.conf import settings as django_settings

from . import billing, calendar, language, plans_view, push, switches
from .forms import ProfileForm
from .mcp import DRY_RUN, INVALID_PARAMS, RpcError, Tool, _schema
from .models import Profile
from .services import ServiceError, preview

PROFILE, PERSON, FORM, OWN, MENU = "profile", "person", "form", "own", "menu"


@dataclass(frozen=True)
class Setting:
    key: str
    about: str
    # Where it is kept: a field of the profile, or of the person; FORM for
    # the ones the profile page's form checks; OWN for ones read and written
    # by the functions below; MENU for the switches of travel/switches.py.
    kind: str = PROFILE
    field: str = ""
    type: str = "boolean"
    choices: tuple = ()
    others_see: str = ""  # what other people notice when it changes

    @property
    def attr(self) -> str:
        return self.field or self.key


def _choices(field) -> tuple:
    return tuple(c for c, _label in Profile._meta.get_field(field).choices)


SETTINGS = (
    Setting(
        "name",
        "The name people see on stays, events and group trips",
        FORM,
        type="string",
        others_see="Everyone who sees the user's plans sees the new name.",
    ),
    Setting(
        "colour",
        "The user's colour on maps and timelines, like #2563eb",
        FORM,
        type="string",
        others_see="Followers see the user in this colour.",
    ),
    Setting(
        "home_currency", "Budgets and spending are totalled in this, e.g. EUR", FORM, type="string"
    ),
    Setting(
        "receipt_images",
        "How the picture of a receipt attached from now on is kept: photo (in colour, up to "
        "2000 px) or scan (a small black-and-white copy made by the server; the photo is not "
        "kept). PDFs and receipts already there stay as they are",
        type="string",
        choices=_choices("receipt_images"),
    ),
    Setting(
        "overlap_radius_km", "A friend's stay this close counts as an overlap", FORM, type="integer"
    ),
    Setting(
        "overlap_emails",
        "Emails when someone followed plans to be near",
        FORM,
        type="string",
        choices=_choices("overlap_emails"),
    ),
    Setting(
        "reach_out_weeks",
        "Weeks before a trip to be reminded to reach out to people "
        "near there. 0 turns the reminders off",
        FORM,
        type="integer",
    ),
    Setting(
        "reach_out",
        "How to reach the user, such as a messaging app and number",
        FORM,
        type="string",
        others_see="Shown to the people the user lets follow them.",
    ),
    Setting(
        "share_email",
        "Show the user's email address to people they let follow them",
        FORM,
        others_see="Followers see, or stop seeing, the user's email address.",
    ),
    Setting("getting_started_emails", "A few short emails in the first weeks", FORM),
    Setting(
        "vee_writes",
        "Reminders, overlaps and group trip news also arrive as messages from Vee, the "
        "assistant in the app",
    ),
    Setting(
        "language",
        "The language of the app and of emails",
        type="string",
        choices=tuple(code for code, _label in django_settings.LANGUAGES),
    ),
    Setting(
        "history_sharing",
        "Who sees where the user has been",
        type="string",
        choices=_choices("history_sharing"),
        others_see="Decides whether followers see the user's travel history.",
    ),
    Setting(
        "rough_stays_level",
        "The most a follower sees of stays that are not confirmed. "
        "Empty: the same as confirmed stays",
        field="rough_level",
        type="string",
        choices=_choices("rough_level"),
        others_see="Followers see more or less of stays that are not confirmed.",
    ),
    Setting(
        "assistant_emails",
        "Emails about what the assistant found",
        field="agent_emails",
        type="string",
        choices=_choices("agent_emails"),
    ),
    Setting(
        "assistant_research",
        "Let Vagemo's own assistant research for the user. Part of Plus",
        field="agent_research",
    ),
    Setting(
        "note_when_setting_off",
        "Email chosen people when the user sets off and arrives",
        field="departure_notes",
        others_see="The people chosen for travel notes get, or stop getting, an email.",
    ),
    Setting("email_day_before", "An email the day before a trip", field="day_before_email"),
    Setting(
        "friend_in_country_emails",
        "Emails when a friend comes to the country the user is in",
        field="friend_country_emails",
    ),
    Setting(
        "friend_nearby_emails",
        "Emails when a friend comes near the user",
        field="friend_near_emails",
    ),
    Setting(
        "notifications_off",
        "Kinds of notification on the user's devices that are switched off",
        OWN,
        field="push_off",
        type="array",
        choices=tuple(push.KINDS),
    ),
    Setting(
        "calendar_feed",
        "The calendar feed other apps can subscribe to, on or off. "
        "The link itself is shown and reset on the website only",
        OWN,
        others_see="Turning it off stops every calendar app that uses the link.",
    ),
    Setting(
        "calendar_includes_following",
        "The feed also holds the plans of people followed",
        field="calendar_include_following",
    ),
    Setting(
        "calendar_includes_bookings",
        "The feed also holds the user's bookings",
        field="calendar_include_bookings",
    ),
    Setting(
        "timeline_people",
        "Whose plans the timeline, lines, map and list open with: me (only the user's own), "
        "near (the user and whoever they will be near), everyone, or a list of person ids "
        "from list_people. Only what is drawn there: overlaps, emails and your own answers "
        "still work on everything",
        OWN,
        field="plans_view",
        type="people",
    ),
    Setting(
        "timeline_ideas",
        "Those pages open with stays that are only ideas shown",
        OWN,
        field="plans_view",
    ),
    Setting("timeline_past", "Those pages open with what is over shown", OWN, field="plans_view"),
    *(
        Setting(
            f"menu_{key}",
            f"{switches.BY_KEY[key].label} in the user's menu"
            f"{' and on Home' if switches.BY_KEY[key].home else ''}. "
            "Its pages and tools "
            "work either way. Until the user chooses, it shows once there is something in it",
            MENU,
            field=key,
        )
        for key in switches.CHOICES
    ),
)
BY_KEY = {s.key: s for s in SETTINGS}
ON_PERSON = ("name", "colour")
# Three parts of one field, by their name in travel/plans_view.py.
PLANS_VIEW = {"timeline_people": "people", "timeline_ideas": "ideas", "timeline_past": "past"}

# Changed with a tool of their own: say which, so nothing is kept twice.
ELSEWHERE = {
    "home_base": "save_home_base and remove_home_base",
    "nationalities": "update_my_details",
    "passport_expiry": "update_my_details",
    "passport_expiries": "update_my_details",
    "home_airports": "update_my_details",
    "interests": "update_my_details",
    "travel_style": "update_my_details",
    "expense_categories": "save_expense_categories",
    "event_kinds": "set_event_kinds",
}
# Kept in one field, shown here as one setting each.
AS_SEVERAL = {"menu": "menu_money, menu_bucket and so on"}
# On the website only, and why.
WEBSITE_ONLY = {
    "password": "Signing in is changed by the user, signed in, on the website.",
    "email addresses": "Signing in is changed by the user, signed in, on the website.",
    "two-factor sign-in": "Signing in is changed by the user, signed in, on the website.",
    "connected apps": "Which apps may act for the user is theirs to give and take away.",
    "billing": "Paying, and changing or ending a plan, is done by the user.",
    "deleting the account": "Deleting everything is done by the user, on the website.",
    "calendar link": "The secret link is shown and reset on the website only.",
    "claims_connector": "Whether a connected assistant may work with insurance claims is "
    "the user's own switch on the Insurance claims page: an assistant can't give itself that.",
}
# Profile fields that are no setting: kept by the app itself.
NOT_SETTINGS = {
    "id", "user", "follow_token", "overlaps_seen_at", "calendar_key", "is_test", "events_open",
    "complimentary", "stay_checks", "stay_requests", "agent_requested", "joined_via", "source",
    "campaign", "invited",
}  # fmt: skip


def _read(user, s: Setting):
    profile = user.profile
    if s.key == "calendar_feed":
        return bool(profile.calendar_key)
    if s.key == "notifications_off":
        return sorted(set(profile.push_off or []) & set(push.kinds(user)))
    if s.key in PLANS_VIEW:
        return (plans_view.saved(user) or plans_view.STANDARD)[PLANS_VIEW[s.key]]
    if s.kind == MENU:
        return switches.on(user, s.attr)
    return getattr(user.person if s.key in ON_PERSON else profile, s.attr)


def read(user) -> dict:
    menu = switches.choices(user)
    return {s.key: menu[s.attr] if s.kind == MENU else _read(user, s) for s in SETTINGS}


def _checked(s: Setting, value):
    """`value` as the setting keeps it, or an RpcError that says what it takes."""
    if s.type == "boolean":
        if not isinstance(value, bool):
            raise RpcError(INVALID_PARAMS, f"{s.key} is true or false")
    elif s.type == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise RpcError(INVALID_PARAMS, f"{s.key} is a whole number")
    elif s.type == "array":
        if not isinstance(value, list) or any(v not in s.choices for v in value):
            raise RpcError(INVALID_PARAMS, f"{s.key} is a list of: {', '.join(s.choices)}")
        return sorted(set(value))
    elif s.type == "people":
        return value  # checked against who the user can see (plans_view.change)
    else:
        value = str(value).strip()
        if s.key == "language":
            value = language.known(value) or "?"
        if s.choices and value not in s.choices:
            shown = ", ".join(c or "(empty)" for c in s.choices)
            raise RpcError(INVALID_PARAMS, f"{s.key} is one of: {shown}")
    return value


def apply(user, given: dict) -> list[str]:
    """Save `given` (key -> value). Returns notes about what was not done.
    The profile page's fields go through its form, as on the website."""
    profile, person, notes = user.profile, user.person, []
    values = {key: _checked(BY_KEY[key], value) for key, value in given.items()}
    in_form = {k: v for k, v in values.items() if BY_KEY[k].kind == FORM}
    if in_form:
        data = {name: _read(user, BY_KEY[name]) for name in ProfileForm.base_fields}
        form = ProfileForm({**data, **in_form})
        if not form.is_valid():
            raise ServiceError(
                "Settings not saved", {k: [str(e) for e in v] for k, v in form.errors.items()}
            )
        for name in in_form:
            setattr(person if name in ON_PERSON else profile, name, form.cleaned_data[name])
        person.save()
    for key, value in values.items():
        s = BY_KEY[key]
        if s.kind == FORM:
            continue
        if key == "calendar_feed":
            if value and not profile.calendar_key:
                profile.calendar_key = calendar.new_key()
                notes.append("The feed is on. Its link is on the website, under Profile.")
            elif not value:
                profile.calendar_key = ""
        elif key == "notifications_off":
            push.set_kinds(user, set(push.KINDS) - set(value))
        elif key in PLANS_VIEW:
            try:
                plans_view.change(user, {PLANS_VIEW[key]: value})
            except plans_view.ViewError as e:
                raise RpcError(INVALID_PARAMS, f"{key}: {e}") from None
        elif s.kind == MENU:
            switches.choose(user, {s.attr: value})
        elif key == "assistant_research" and value and not billing.has_feature(user, "agent"):
            notes.append("assistant_research is part of Plus: left off.")
        else:
            setattr(profile, s.attr, value)
    profile.save()
    return notes


def _get(user, arguments: dict, channel: str = "mcp") -> dict:
    values = read(user)
    claims = switches.on(user, "claims")  # said to nobody who wasn't invited to them
    return {
        "settings": [
            {
                "setting": s.key,
                "value": values[s.key],
                "about": s.about,
                **({"one_of": _offered(user, s)} if s.choices else {}),
                **({"other_people_see": s.others_see} if s.others_see else {}),
            }
            for s in SETTINGS
        ],
        "changed_with_another_tool": ELSEWHERE,
        "on_the_website_only": {
            k: why for k, why in WEBSITE_ONLY.items() if claims or k != "claims_connector"
        },
        **(
            {"assistant_may_work_with_insurance_claims": user.profile.claims_connector}
            if claims
            else {}
        ),
    }


def _offered(user, s: Setting) -> list:
    return list(push.kinds(user) if s.key == "notifications_off" else s.choices)


def _update(user, arguments: dict, channel: str = "mcp") -> dict:
    given = arguments.get("settings")
    if not isinstance(given, dict) or not given:
        raise RpcError(INVALID_PARAMS, "settings is an object: {'home_currency': 'USD'}")
    for key in given:
        if key in BY_KEY:
            continue
        if key in ELSEWHERE:
            raise RpcError(INVALID_PARAMS, f"{key} is changed with {ELSEWHERE[key]}")
        where = next((why for name, why in WEBSITE_ONLY.items() if name == key), "")
        raise RpcError(
            INVALID_PARAMS,
            where or f"No setting called {key}. get_settings lists them.",
        )
    before = read(user)

    def run(dry):
        notes = apply(user, given)
        user.profile.refresh_from_db()
        user.person.refresh_from_db()
        after = read(user)
        changed = {k: {"was": before[k], "now": after[k]} for k in after if before[k] != after[k]}
        seen = [f"{k}: {BY_KEY[k].others_see}" for k in changed if BY_KEY[k].others_see]
        return {
            "dry_run": dry,
            "changed": changed,
            **({"other_people_see": seen} if seen else {}),
            **({"notes": notes} if notes else {}),
            **({} if changed else {"note": "Nothing to change: it is already so."}),
        }

    from django.db import transaction

    if arguments.get("dry_run"):
        return preview(lambda: run(True))
    with transaction.atomic():
        return run(False)


def _properties() -> dict:
    out = {}
    for s in SETTINGS:
        spec = {"type": s.type, "description": f"{s.about}. {s.others_see}".rstrip(". ")}
        if s.type == "people":
            spec |= {"type": ["string", "array"], "items": {"type": "integer"}}
        elif s.type == "array":
            spec["items"] = {"type": "string", "enum": list(s.choices)}
        elif s.choices:
            spec["enum"] = list(s.choices)
        out[s.key] = spec
    return out


TOOLS = [
    Tool(
        name="get_settings",
        title="The user's settings",
        description=(
            "Every setting of the user's that the website lets them change, with its "
            "value now, what it does, the values it takes, and whether other people "
            "see the effect. Also which settings have a tool of their own, and which "
            "stay on the website only (signing in, connected apps, billing, deleting "
            "the account, the calendar's secret link)."
        ),
        input_schema=_schema({}),
        scope="read",
        run=_get,
        read_only=True,
    ),
    Tool(
        name="update_settings",
        title="Change the user's settings",
        description=(
            "Change one or more of the user's settings, checked as the website's form "
            "checks them. The answer gives each changed setting as it was and as it is "
            "now. Some change what other people see (the name, colour, how to reach "
            "the user, showing their email, who sees their travel history, how much of "
            "unconfirmed stays followers see, travel notes, the calendar feed): the "
            "answer says so, and those are changed only at the user's word. dry_run "
            "previews. Passwords, email addresses, two-factor sign-in, connected apps, "
            "billing, deleting the account, the calendar's secret link and letting an "
            "assistant work with insurance claims stay on the website."
        ),
        input_schema=_schema(
            {
                "settings": {
                    "type": "object",
                    "description": "Setting to new value; only the ones to change",
                    "properties": _properties(),
                },
                "dry_run": DRY_RUN,
            },
            ("settings",),
        ),
        scope="write",
        run=_update,
        read_only=False,
        idempotent=True,
        destructive=True,
    ),
]
