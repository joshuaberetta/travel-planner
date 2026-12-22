"""The app's navigation: sections in the sidebar, and each section's views as
tabs across the top of the page."""

from django.urls import reverse

# (key, label, icon, url name, tabs, other pages in the section by name prefix)
SECTIONS = [
    ("dashboard", "Dashboard", "home", "dashboard", [], ()),
    (
        "todo",
        "To do",
        "check",
        "todo",
        [("To do", "todo"), ("Travel details", "todo_details")],
        (),
    ),
    (
        "plans",
        "Plans",
        "timeline",
        "timeline",
        [
            ("Timeline", "timeline"),
            ("Lines", "lines"),
            ("Map", "map"),
            ("List", "stay_list"),
            ("Decide", "decisions"),
            ("Where next", "ideas"),
        ],
        ("stay_", "event_", "decision_", "option_"),
    ),
    (
        "trips",
        "Trips",
        "case",
        "trips",
        [("Trips", "trips"), ("Bookings", "bookings"), ("Tailor-made", "tailor")],
        ("trip_", "booking_"),
    ),
    ("overlaps", "Overlaps", "overlap", "overlaps", [], ("reach_out",)),
    (
        "history",
        "Been there",
        "globe",
        "history",
        [
            ("You", "history"),
            ("Together", "history_together"),
            ("Friends", "history_friends"),
            ("Right now", "history_now"),
        ],
        ("history_",),
    ),
    ("money", "Money", "wallet", "money", [], ("expense_", "settle")),
    (
        "people",
        "People",
        "people",
        "people",
        [("People", "people"), ("Sharing", "sharing")],
        ("contact_", "known_", "follow_"),
    ),
    ("drafts", "Drafts", "inbox", "drafts", [], ("draft_",)),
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
