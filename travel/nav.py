"""The app's navigation: sections in the sidebar, and each section's views as
tabs across the top of the page."""

from django.urls import reverse
from django.utils.translation import gettext_lazy as _l

# (key, label, icon, url name, tabs, other pages in the section by name prefix)
SECTIONS = [
    ("dashboard", _l("Dashboard"), "home", "dashboard", [], ()),
    (
        "todo",
        _l("To do"),
        "check",
        "todo",
        [(_l("To do"), "todo"), (_l("Travel details"), "todo_details")],
        (),
    ),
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
    ),
    (
        "trips",
        _l("Trips"),
        "case",
        "trips",
        [(_l("Trips"), "trips"), (_l("Bookings"), "bookings"), (_l("Tailor-made"), "tailor")],
        ("trip_", "booking_"),
    ),
    (
        "bucket",
        _l("Bucket list"),
        "compass",
        "bucket",
        [
            (_l("Bucket list"), "bucket"),
            (_l("Map"), "bucket_map"),
            (_l("Ask for ideas"), "bucket_ask"),
            (_l("Community"), "bucket_community"),
        ],
        ("adventure_",),
    ),
    ("whats_on", _l("What's on"), "ticket", "whats_on", [], ("whats_on_",)),
    ("overlaps", _l("Overlaps"), "overlap", "overlaps", [], ("reach_out",)),
    (
        "history",
        _l("Been there"),
        "globe",
        "history",
        [
            (_l("You"), "history"),
            (_l("Together"), "history_together"),
            (_l("Friends"), "history_friends"),
            (_l("Right now"), "history_now"),
        ],
        ("history_",),
    ),
    ("money", _l("Money"), "wallet", "money", [], ("expense_", "settle")),
    (
        "people",
        _l("People"),
        "people",
        "people",
        [(_l("People"), "people"), (_l("Sharing"), "sharing")],
        ("contact_", "known_", "follow_"),
    ),
    ("drafts", _l("Drafts"), "inbox", "drafts", [], ("draft_",)),
]
MONEY_PAGES = {"money", "bookings"}


def build(current: str, has_money: bool, badges: dict) -> dict:
    """The sidebar's items and the current section's tabs. `current` is the
    page's url name; `badges` maps a section to (count, what it counts).
    Drafts only shows while some wait for review, or on its own page."""
    items, tabs = [], []
    for key, label, icon, url, views, prefixes in SECTIONS:
        if url in MONEY_PAGES and not has_money:
            continue
        count, title = badges.get(key, (0, ""))
        if key == "drafts" and not count and current != "drafts":
            continue
        views = [v for v in views if has_money or v[1] not in MONEY_PAGES]
        names = {url, *(v[1] for v in views)}
        items.append(
            {
                "key": key,
                "label": label,
                "icon": icon,
                "url": reverse(f"travel:{url}"),
                "active": current in names or bool(prefixes) and current.startswith(prefixes),
                "exact": current == url,
                "count": count,
                "count_title": title,
            }
        )
        if current in names and len(views) > 1:
            tabs = [
                {"label": text, "url": reverse(f"travel:{name}"), "current": name == current}
                for text, name in views
            ]
    return {"items": items, "tabs": tabs, "by_key": {i["key"]: i for i in items}}
