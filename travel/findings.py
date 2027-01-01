"""The to-do list: findings from the local checks, the research agent and the
user's own assistant, saved one row per (user, key).

Saving the same finding again changes nothing the user sees. A material
change (title, detail, urgency, due date) updates it, reopens it if it was
done or dismissed, and clears notified_at so it is announced again. That is
the "no alert fatigue" rule: each finding once, then only on real change.
"""

import hashlib
import re
import secrets
from datetime import date, timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.db.models import Case, F, IntegerField, Value, When
from django.urls import reverse
from django.utils import timezone

from .models import Finding, Stay

URGENCY_ORDER = Case(
    When(urgency=Finding.Urgency.URGENT, then=Value(0)),
    When(urgency=Finding.Urgency.SOON, then=Value(1)),
    default=Value(2),
    output_field=IntegerField(),
)
# Facts that must come with an official source; without one they are dropped.
NEEDS_SOURCE = {Finding.Kind.ENTRY, Finding.Kind.ADVISORY, Finding.Kind.HEALTH}
MAX_SOURCES = 5
SENTENCE_END = re.compile(r"[.!?؟。]+[\"”’)»]*(?=\s|$)|\n")


# How the research model is asked to give its sources.
SOURCES_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"title": {"type": "string"}, "url": {"type": "string"}},
        "required": ["title", "url"],
        "additionalProperties": False,
    },
}
# What agent.call leaves on an entry whose sources no search of the run returned.
UNFOUND = "sources_not_found"


def whole_schema(properties: dict) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def tried_lately():
    """Since when a look-up that found nothing still stands."""
    return timezone.now() - timedelta(days=settings.AGENT_RULES_RETRY_DAYS)


# Parts of an address that say where a reader came from, not which page it is.
TRACKING = re.compile(r"^(utm_.*|s_cid|fbclid|gclid|msclkid|mc_cid|mc_eid|cdc_aa_refval)$", re.I)


def same_page(url: str) -> str:
    """What two addresses of one page have in common: with or without www, a
    slash at the end or ".html", and whatever tracking hangs on its end."""
    parsed = urlparse(str(url).strip())
    path = re.sub(r"(/|\.html?)$", "", parsed.path, flags=re.I)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    query = "&".join(
        part for part in parsed.query.split("&") if part and not TRACKING.match(part.split("=")[0])
    )
    return f"{host}{path}?{query}" if query else f"{host}{path}"


def clean_sources(raw, most: int = MAX_SOURCES) -> list[dict]:
    """[{title, url}] with http(s) URLs only, each page once, at most a few."""
    out, seen = [], set()
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "")).strip()
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or len(url) > 500:
            continue
        if same_page(url) in seen:
            continue
        seen.add(same_page(url))
        title = str(item.get("title", "")).strip()[:200] or parsed.netloc
        out.append({"title": title, "url": url})
        if len(out) == most:
            break
    return out


def whole(text, most: int) -> str:
    """At most so many characters, ending with a whole sentence, or if the
    first is longer than that, a whole word."""
    text = str(text or "").strip()
    if len(text) <= most:
        return text
    cut = text[: most + 1]
    ends = [m.end() for m in SENTENCE_END.finditer(cut) if m.end() <= most]
    if ends and ends[-1] >= most // 4:
        return cut[: ends[-1]].strip()
    return cut[: most - 1].rsplit(None, 1)[0].rstrip(" ,;:(") + "…"


def fingerprint(title: str, detail: str, urgency: str, due: date | None) -> str:
    text = "\x1f".join([title, detail, urgency, due.isoformat() if due else ""])
    return hashlib.sha256(text.encode()).hexdigest()


def save(
    user,
    key: str,
    *,
    source,
    title,
    kind=Finding.Kind.OTHER,
    urgency=Finding.Urgency.INFO,
    detail="",
    country="",
    stay=None,
    due=None,
    sources=(),
    english=None,
) -> tuple[Finding, bool]:
    """Create or update one finding. Returns (finding, changed), where
    changed means new or materially different. `english`, the (title, detail)
    of a finding shown in another language, is what is compared, so changing
    language is not news."""
    title, detail = title.strip()[:200], detail.strip()[:4000]
    same = [text.strip() for text in english or (title, detail)]
    print_ = fingerprint(same[0][:200], same[1][:4000], urgency, due)
    now = timezone.now()
    fields = {
        "source": source,
        "kind": kind,
        "urgency": urgency,
        "title": title,
        "detail": detail,
        "country": (country or "").upper()[:2],
        "stay": stay,
        "due": due,
        "sources": clean_sources(sources),
        "checked_at": now,
    }
    finding = Finding.objects.filter(user=user, key=key).first()
    if finding is None:
        finding = Finding.objects.create(user=user, key=key, fingerprint=print_, **fields)
        return finding, True
    changed = finding.fingerprint != print_
    for name, value in fields.items():
        setattr(finding, name, value)
    if changed:
        finding.fingerprint = print_
        finding.notified_at = None
        finding.state = Finding.State.OPEN
    finding.save()
    return finding, changed


def save_own(user, *, title, due=None, detail="", trip=None, stay=None, finding=None) -> Finding:
    """Add or change one of the user's own steps ("Book the flight by 14
    January"). Theirs alone: never announced by email, never given to the
    research agent, and nothing else writes over it."""
    title, detail = title.strip()[:200], detail.strip()[:4000]
    if stay is not None and trip is None:
        trip = stay.trip
    now = timezone.now()
    if finding is None:
        finding = Finding(
            user=user,
            key=f"own:{secrets.token_hex(8)}",
            source=Finding.Source.USER,
            kind=Finding.Kind.OTHER,
            urgency=Finding.Urgency.SOON,
            notified_at=now,
        )
    finding.title, finding.detail, finding.due = title, detail, due
    finding.trip, finding.stay = trip, stay
    finding.country = stay.place.country if stay else ""
    finding.checked_at = now
    finding.fingerprint = fingerprint(title, detail, finding.urgency, due)
    finding.save()
    return finding


def own_open(user):
    """The user's own open steps, soonest first, undated last."""
    return (
        Finding.objects.filter(user=user, state=Finding.State.OPEN, source=Finding.Source.USER)
        .select_related("stay__place", "trip")
        .order_by(F("due").asc(nulls_last=True), "created")
    )


def for_trip(user, trip):
    """Open steps of the user's own on this trip or on one of its stays."""
    return [f for f in own_open(user) if f.trip_id == trip.pk]


def retire(user, source, keep_keys) -> int:
    """Delete open findings from `source` that its latest run no longer
    reports (the plan changed, or the problem went away). Done and dismissed
    ones stay, so the same thing isn't raised again."""
    gone = Finding.objects.filter(user=user, source=source, state=Finding.State.OPEN).exclude(
        key__in=list(keep_keys)
    )
    count, _each = gone.delete()
    return count


def open_for(user):
    return (
        Finding.objects.filter(user=user, state=Finding.State.OPEN)
        .select_related("stay__place", "trip")
        .annotate(rank=URGENCY_ORDER)
        .order_by("rank", "due", "created")
    )


def for_stay(user, stay: Stay):
    """Open findings about this stay, or about its country with no stay."""
    qs = open_for(user)
    return [
        f
        for f in qs
        if f.stay_id == stay.pk
        or (f.stay_id is None and f.country and f.country == stay.place.country)
    ]


def as_dict(f: Finding) -> dict:
    return {
        "id": f.pk,
        "key": f.key,
        "kind": f.kind,
        "urgency": f.urgency,
        "state": f.state,
        "source": f.source,
        "title": f.title,
        "url": reverse("travel:todo_detail", args=[f.code]),
        "detail": f.detail,
        "country": f.country,
        "stay_id": f.stay_id,
        "trip_id": f.trip_id,
        "own_step": f.own,
        "due": f.due.isoformat() if f.due else None,
        "sources": f.sources,
        "checked_at": f.checked_at.isoformat(),
    }
