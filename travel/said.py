"""Sentences the app wrote down earlier, shown in the reader's language.

A group trip's feed and a decision's history keep notes like "added a stop:
Fes". They are stored in English, and everyone reading may have a different
language, so they are matched against the sentences below on the way out.
Anything that matches none (a person's own words) is shown as it is.

A new kind of note needs its sentence here, or it stays in English;
tests/test_language.py looks for ones that are missing."""

import re
from datetime import datetime
from functools import cache

from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop as noop

from .dates import short_date
from .language import ENGLISH, current

SENTENCES = [
    # The feed, after someone's name (group.py, costs.py).
    noop("added a cost: %(what)s"),
    noop("changed a cost: %(what)s"),
    noop("recorded a payment: %(what)s"),
    noop("deleted a payment: %(what)s"),
    noop("deleted a cost: %(what)s"),
    noop("removed a payment: %(what)s"),
    noop("removed a cost: %(what)s"),
    noop("put back a payment: %(what)s"),
    noop("put back a cost: %(what)s"),
    noop("took a cost out of the pot: %(what)s"),
    noop("started the group trip"),
    noop("joined the trip"),
    noop("left the trip"),
    noop("removed %(name)s from the trip"),
    noop("handed the trip over to %(name)s"),
    noop("made %(name)s a co-organiser"),
    noop("added a stop: %(where)s"),
    noop("changed the stop %(where)s"),
    noop("removed the stop %(where)s"),
    noop("added a task: %(task)s"),
    noop("added a task for %(name)s: %(task)s"),
    noop("Vee added a task for %(name)s: %(task)s"),
    noop("Vee suggested: %(idea)s"),
    noop("finished: %(task)s"),
    noop("suggested: %(idea)s"),
    noop("added “%(idea)s” to the route"),
    noop("shared a booking: %(booking)s"),
    # A decision's history (decide.py, seasons.py).
    noop("Added “%(label)s” to what matters"),
    noop("“%(label)s” is now: %(weight)s"),
    noop("Removed “%(label)s” from what matters"),
    noop("Started"),
    noop("Started from suggestions"),
    noop("Changed the question or its limits"),
    noop("Dropped"),
    noop("Picked up again"),
    noop("Added the option “%(title)s”"),
    noop("Added the suggested option “%(title)s”"),
    noop("Added “%(title)s”, suggested by a guest"),
    noop("Edited “%(title)s”"),
    noop("Copied “%(title)s” as “%(copy)s”"),
    noop("Removed the option “%(title)s”"),
    noop("Added %(place)s to “%(title)s”"),
    noop("Changed %(place)s in “%(title)s”"),
    noop("Removed %(place)s from “%(title)s”"),
    noop("Moved %(place)s before %(other)s in “%(title)s”"),
    noop("Moved %(place)s after %(other)s in “%(title)s”"),
    noop("Set “%(title)s” aside"),
    noop("Brought “%(title)s” back"),
    noop("Rated “%(title)s” %(rating)s on “%(label)s”"),
    noop("Reordered “%(title)s”: %(places)s"),
    noop("Chose “%(title)s”"),
    noop("Opened the question again (was “%(title)s”)"),
    noop("Restored the version of %(date)s"),
]
# Parts that are the app's own words too, not someone's.
OURS = {"weight", "rating"}


@cache
def _patterns():
    out = []
    for sentence in SENTENCES:
        parts = re.split(r"%\((\w+)\)s", sentence)
        pattern = "".join(
            f"(?P<{part}>.+)" if n % 2 else re.escape(part) for n, part in enumerate(parts)
        )
        out.append((re.compile(pattern, re.S), sentence))
    # The most particular first: "added a task for X: Y" before "added a task: Y".
    return sorted(out, key=lambda p: -len(re.sub(r"%\(\w+\)s", "", p[1])))


def matching(text: str):
    """(sentence, its parts) for a stored note, or None."""
    for pattern, sentence in _patterns():
        found = pattern.fullmatch(text)
        if found:
            return sentence, found.groupdict()
    return None


def _date(text: str) -> str:
    try:
        return short_date(datetime.strptime(text, "%d %b %Y"))
    except ValueError:
        return text


def show(text: str) -> str:
    """A stored note in the current language."""
    if current() == ENGLISH or not text:
        return text
    found = matching(text)
    if not found and "; " in text:
        # Several changes in a row, kept as one note (decide.record): each
        # in turn, the later ones with their capital back for the match.
        bits = [b[:1].upper() + b[1:] if n else b for n, b in enumerate(text.split("; "))]
        shown = [show(b) if matching(b) else b for b in bits]
        return "; ".join(s if not n else s[:1].lower() + s[1:] for n, s in enumerate(shown))
    if not found:
        return text
    sentence, parts = found
    for key, value in parts.items():
        if key in OURS:
            parts[key] = _(value[:1].upper() + value[1:]).lower()
        elif key == "date":
            parts[key] = _date(value)
    return _(sentence) % parts
