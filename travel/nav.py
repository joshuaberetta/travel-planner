"""The app's navigation: sections in the sidebar, and each section's views as
tabs across the top of the page."""

from django.conf import settings
from django.urls import reverse
from django.utils.translation import gettext_lazy as _l

from . import held_visas, vaccines

# Sections come in groups, set apart in the sidebar: planning a trip, finding
# things to do, the people you travel with or follow, and the record.
# (key, label, icon, url name, tabs, other pages in the section by name prefix, group)
SECTIONS = [
    ("dashboard", _l("Home"), "home", "dashboard", [], (), "home"),
    ("assistant", _l("Vee, your assistant"), "chat", "assistant", [], ("assistant_",), "home"),
    (
        "plans",
        _l("Plans"),
        "timeline",
        "timeline",
        [
            (_l("Timeline"), "timeline"),
            (_l("Lines"), "lines"),
            (_l("Map"), "map"),
            (_l("List"), "stay_list"),
            (_l("Decide"), "decisions"),
            (_l("Where next"), "ideas"),
        ],
        ("stay_", "event_", "decision_", "option_"),
        "plan",
    ),
    (
        "trips",
        _l("Trips"),
        "case",
        "trips",
        [],
        ("trip_", "tailor"),
        "plan",
    ),
    ("bookings", _l("Bookings"), "booked", "bookings", [], ("booking_",), "plan"),
    (
        "todo",
        _l("To do"),
        "check",
        "todo",
        [
            (_l("To do"), "todo"),
            (_l("Vaccinations"), "vaccines"),
            (_l("Visas"), "visas"),
            (_l("Guides"), "guides"),
            (_l("Travel details"), "todo_details"),
        ],
        ("todo_", "vaccine_", "visa_"),
        "plan",
    ),
    ("packing", _l("Packing lists"), "pack", "packing", [], ("packing_",), "plan"),
    (
        "money",
        _l("Money"),
        "wallet",
        "money",
        [(_l("Spending"), "money"), (_l("Insurance claims"), "claims")],
        ("expense_", "loan_", "settle", "claim", "policy"),
        "plan",
    ),
    ("whats_on", _l("What's on"), "ticket", "whats_on", [], ("whats_on_",), "find"),
    # Things to do someday, and places to use once you're somewhere: one
    # entry, a tab for each. Adventures has views of its own under its tab.
    (
        "ideas",
        _l("Ideas"),
        "compass",
        "bucket",
        [(_l("Adventures"), "bucket"), (_l("Starred places"), "starred")],
        ("adventure_",),
        "find",
    ),
    ("overlaps", _l("Overlaps"), "overlap", "overlaps", [], ("reach_out",), "people"),
    (
        "people",
        _l("People"),
        "people",
        "people",
        # Where friends are now lives with the people it is about, not with
        # the record of where you've been (its url name is from before).
        [(_l("People"), "people"), (_l("Right now"), "history_now"), (_l("Sharing"), "sharing")],
        ("contact_", "person_", "known_", "follow_"),
        "people",
    ),
    (
        "history",
        _l("Been there"),
        "globe",
        "history",
        [
            (_l("You"), "history"),
            (_l("Together"), "history_together"),
            (_l("Friends"), "history_friends"),
        ],
        ("history_",),
        "people",
    ),
    ("drafts", _l("Drafts"), "inbox", "drafts", [], ("draft_",), "drafts"),
    (
        "threads",
        _l("Open threads"),
        "branch",
        "threads",
        [(_l("Open threads"), "threads"), (_l("Handoff boards"), "boards")],
        ("board",),
        "drafts",
    ),
]
# Sections, and tabs within one, with a switch of their own (travel/switches.py).
SECTION_SWITCH = {
    "money": "money",
    "packing": "packing",
    "whats_on": "whats_on",
    "history": "history",
    "threads": "boards",
    "claims": "claims",
}
TAB_SWITCH = {
    "lines": "lines",
    "ideas": "where_next",
    "claims": "claims",
    "bucket": "bucket",
    "starred": "starred",
}
# The views under a tab: a second row, shown on that tab's pages.
VIEWS = {
    "bucket": [
        (_l("List"), "bucket"),
        (_l("Map"), "bucket_map"),
        (_l("Ask for ideas"), "bucket_ask"),
        (_l("Shared lists"), "adventure_lists"),
        (_l("Tags"), "bucket_tags"),
    ],
}
# Claims are a tab of Money, and stand by themselves without it.
CLAIMS = ("claims", _l("Insurance claims"), "shield", "claims", [], ("claim", "policy"), "drafts")
MONEY_PAGES = {"money", "bookings", "claims"}


def build(current: str, has_money: bool, badges: dict, shown: set | None = None) -> dict:
    """The sidebar's items and the current section's tabs. `current` is the
    page's url name; `badges` maps a section to (count, what it counts);
    `shown` has the switched features that are on (None: all of them).
    Drafts only shows while some wait for review, or on its own page. A page
    left out of the menu still opens, with its tabs."""

    def is_on(switch: str | None) -> bool:
        return shown is None or switch is None or switch in shown

    items, tabs = [], []
    # A view under a tab counts as that tab.
    tab = next((top for top, under in VIEWS.items() if current in {v[1] for v in under}), current)
    views_under = [
        {"label": text, "url": reverse(f"travel:{name}"), "current": name == current}
        for text, name in VIEWS.get(tab, [])
    ]
    # A page named in a section's tabs belongs there, whatever its name starts with.
    owner = next((s[0] for s in SECTIONS if tab == s[3] or tab in {v[1] for v in s[4]}), "")
    sections = SECTIONS
    alone = is_on("claims") and not is_on("money")
    if alone:
        sections = [*SECTIONS, CLAIMS]
        owner = "claims" if current == "claims" else owner
    last = None
    for key, label, icon, url, views, prefixes, group in sections:
        if url in MONEY_PAGES and not has_money:
            continue
        if key == "assistant" and not settings.AGENT_ENABLED:
            continue  # only where the server has one
        views = [v for v in views if has_money or v[1] not in MONEY_PAGES]
        if not settings.AGENT_ENABLED:  # guides are written by the server's agent
            views = [v for v in views if v[1] != "guides"]
        if not vaccines.is_on():
            views = [v for v in views if v[1] != "vaccines"]
        if not held_visas.is_on():
            views = [v for v in views if v[1] != "visas"]
        views = [v for v in views if is_on(TAB_SWITCH.get(v[1])) or v[1] == tab]
        if key == "ideas":
            # Whichever of the two is switched on; one alone keeps its own name.
            on = [v for v in views if is_on(TAB_SWITCH.get(v[1]))]
            if not on:
                continue
            url = on[0][1]
            # On a page of the one that is off, both tabs show: "Ideas" then too.
            if len(views) == 1:
                label, icon = on[0][0], "star" if url == "starred" else icon
        if (
            tab in {url, *(v[1] for v in views)}
            and len(views) > 1
            and not (alone and current == "claims")
        ):
            tabs = [
                {
                    "label": text,
                    "url": reverse(f"travel:{name}"),
                    "current": name == tab,
                    # Someone asks what you think: a mark, never a number.
                    "mark": name == "decisions" and bool(badges.get("plans", (0,))[0]),
                }
                for text, name in views
            ]
        if not is_on(SECTION_SWITCH.get(key)):
            continue
        # Someone asked you along on an adventure: counted on the entry it is under.
        count, title = badges.get("bucket" if key == "ideas" else key, (0, ""))
        if key == "drafts" and not count and current != "drafts":
            continue
        if (
            key == "threads"
            and not badges.get("threads_any", (0,))[0]
            and not badges.get("boards_any", (0,))[0]
            and owner != "threads"
        ):
            continue  # only for someone with a handoff board, or on those pages
        by_name = not owner and bool(prefixes) and current.startswith(prefixes)
        items.append(
            {
                "key": key,
                "label": label,
                "icon": icon,
                "url": reverse(f"travel:{url}"),
                "active": owner == key or by_name,
                "exact": current == url,
                "count": count,
                "count_title": title,
                "starts": last is not None and group != last,
            }
        )
        last = group
    return {
        "items": items,
        "tabs": tabs,
        "views": views_under if len(views_under) > 1 else [],
        "by_key": {i["key"]: i for i in items},
    }
