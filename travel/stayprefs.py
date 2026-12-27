"""What a traveller looks for in a place to stay: what must be checked
before one is chosen, and what to ask the place for when booking. Theirs
alone, with no reason asked or kept, and never shown to followers, on shared
pages or to an outside agent's link.

A check on one place is what was found about it, with where that was read:
never a guess, so a place nobody has looked into says "not checked yet"."""

import json
from urllib.parse import urlparse

from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l

from .services import ServiceError

MOST = 12  # names on each list, and checks kept on one place
LENGTH = 120
FOUND_LENGTH = 600
LISTS = {"check": "stay_checks", "ask": "stay_requests"}
# Common ones, offered to tick; anything else can be typed.
SUGGESTED = {
    "check": (
        _l("What reviews say about the bed"),
        _l("Noise at night"),
        _l("Wi-Fi good enough to work on"),
        _l("Air conditioning or heating"),
        _l("How clean it is"),
    ),
    "ask": (
        _l("A room on an upper floor"),
        _l("A quiet part of the property"),
        _l("A room away from the lift"),
        _l("A mattress topper"),
        _l("A late checkout"),
    ),
}


def tidy(raw, most: int = LENGTH) -> str:
    return " ".join(str(raw or "").split())[:most]


def as_list(raw):
    """A list that arrived as text, from a client that doesn't know the
    argument yet: a JSON list, or one item on each line."""
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    if text[:1] in "[{":
        try:
            found = json.loads(text)
        except ValueError:
            pass
        else:
            return found if isinstance(found, list) else [found]
    return [line.lstrip("-•* ").strip() for line in text.splitlines() if line.strip()]


def _unique(names) -> list[str]:
    kept: dict[str, str] = {}
    for raw in names:
        name = tidy(raw)
        if name and name.casefold() not in kept:
            kept[name.casefold()] = name
    return list(kept.values())


def prefs(user) -> dict:
    p = user.profile
    return {"must_check": list(p.stay_checks or []), "ask_for": list(p.stay_requests or [])}


def replace(user, must_check=None, ask_for=None) -> dict:
    """Set either list as a whole; None leaves one as it is."""
    profile, fields = user.profile, []
    for field, names in (("stay_checks", must_check), ("stay_requests", ask_for)):
        if names is None:
            continue
        names = as_list(names)
        if not isinstance(names, list | tuple):
            raise ServiceError(_("Give a list of short lines."))
        kept = _unique(names)
        if len(kept) > MOST:
            raise ServiceError(
                _("That's a long list. Keep the %(most)s that matter.") % {"most": MOST}
            )
        setattr(profile, field, kept)
        fields.append(field)
    if fields:
        profile.save(update_fields=fields)
    return prefs(user)


def change(user, which: str, add: str = "", remove: str = "") -> str:
    """Add a line to, or take one off, one of the two lists. Returns the line
    it changed, or "" when there was nothing to do."""
    field = LISTS.get(which)
    if field is None:
        raise ServiceError(_("Give a list of short lines."))
    kept = list(getattr(user.profile, field) or [])
    name, gone = tidy(add), tidy(remove).casefold()
    done = ""
    if name and name.casefold() not in {k.casefold() for k in kept}:
        done = name
        kept.append(name)
    for k in [k for k in kept if gone and k.casefold() == gone]:
        kept.remove(k)
        done = k
    replace(user, **{"must_check" if which == "check" else "ask_for": kept})
    return done


def request_text(user) -> str:
    """The requests as a note to send the place, ready to copy."""
    asks = prefs(user)["ask_for"]
    if not asks:
        return ""
    lines = "\n".join(f"- {a}" for a in asks)
    return _("If possible, we would like to ask for:") + "\n" + lines


def _source(raw) -> str:
    url = str(raw or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or len(url) > 500:
        raise ServiceError(
            _("Each check needs a link to where it was read, starting with http:// or https://.")
        )
    return url


def clean(raw) -> list[dict]:
    """Checks as an assistant or person gives them:
    [{"what": "What reviews say about the bed", "found": "...", "source": url}]."""
    raw = as_list(raw)
    if not isinstance(raw, list | tuple) or len(raw) > MOST:
        raise ServiceError(_("Give the checks as a short list."))
    today, out = timezone.localdate().isoformat(), []
    for item in raw:
        if not isinstance(item, dict):
            raise ServiceError(_("Give the checks as a short list."))
        what, found = tidy(item.get("what")), tidy(item.get("found"), FOUND_LENGTH)
        if not what or not found:
            raise ServiceError(_("Each check says what was looked at and what was found."))
        out.append(
            {"what": what, "found": found, "source": _source(item.get("source")), "on": today}
        )
    return out


def record(obj, raw) -> None:
    """Keep what was found about a place on its offer or booking. A check
    given again replaces the earlier one; the others stay."""
    new = clean(raw)
    said = {c["what"].casefold() for c in new}
    kept = [c for c in obj.checks or [] if c.get("what", "").casefold() not in said]
    obj.checks = (kept + new)[-MOST:]
    obj.save(update_fields=["checks"])


def report(user, obj) -> list[dict]:
    """Where a place stands on each thing its owner wants checked: what was
    found and where, or that nobody has looked yet. Then anything else found."""
    by_name = {c.get("what", "").casefold(): c for c in obj.checks or []}
    rows = []
    for what in prefs(user)["must_check"]:
        c = by_name.pop(what.casefold(), None)
        rows.append(
            {
                "what": what,
                "checked": c is not None,
                "found": c["found"] if c else "",
                "source": c["source"] if c else "",
                "on": c["on"] if c else None,
            }
        )
    rows += [{**c, "checked": True} for c in by_name.values()]
    return rows
