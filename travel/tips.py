"""Tips: what friends recommend in places they've been, and asking them.

    friends_been(viewer)     the people whose history the viewer may see
    ask / decline            a question to one of them about a country
    add_tip / delete_tip     a recommendation, as an answer or unprompted
    visible(viewer)          every tip the viewer may read
    for_suggestions(viewer)  per country: which friends have been, how many tips

Who sees a tip: its author; the people who may see the author's travel
history (travel.history.can_see) while that holds; and the person whose
question it answers. Nobody else, and never someone either side has blocked.
"""

import re

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from . import countries, history, wall
from .models import Follow, Profile
from .models_group import Block
from .models_social import Spot, Tip, TipRequest

MAX_OPEN = 20  # questions one person can have waiting
MAX_TIPS = 500
KINDS = dict(Tip.Kind.choices)


class TipError(Exception):
    pass


def _blocked(a, b) -> bool:
    if not wall.same_side(a, b):
        return True
    return Block.objects.filter(Q(blocker=a, blocked=b) | Q(blocker=b, blocked=a)).exists()


def _blocked_ids(user) -> set[int]:
    return wall.unreachable_ids(user)


def _sharing_ids(viewer) -> list[int]:
    """Users whose travel history the viewer may see."""
    ids = Follow.objects.filter(
        follower=viewer,
        status=Follow.Status.APPROVED,
        followed__profile__history_sharing=Profile.HistorySharing.FOLLOWERS,
    ).values_list("followed_id", flat=True)
    return sorted(set(ids) - _blocked_ids(viewer))


def friends_been(viewer) -> list[dict]:
    """Each friend who shares their history: their countries and cities."""
    from django.contrib.auth import get_user_model

    users = get_user_model().objects.filter(pk__in=_sharing_ids(viewer)).select_related("person")
    rows = []
    for user in users:
        codes = history.codes_of(user)
        if codes:
            rows.append({"user": user, "codes": codes, "cities": history.cities_of(user)})
    return sorted(rows, key=lambda r: r["user"].person.name.lower())


def can_ask(asker, asked) -> bool:
    return asker.pk != asked.pk and history.can_see(asker, asked) and not _blocked(asker, asked)


def _country(code: str) -> str:
    code = (code or "").strip().upper()
    if code not in countries.ALL:
        raise TipError(_("That isn't a country or territory we know."))
    return code


def ask(asker, asked, country: str, message: str, city: str = "") -> TipRequest:
    country, message = _country(country), " ".join((message or "").split())
    # The same answer for someone who doesn't share and somewhere they haven't been.
    if not can_ask(asker, asked) or country not in history.codes_of(asked):
        raise TipError(_("You can only ask people about places on a list they share with you."))
    if not message:
        raise TipError(_("Say what you'd like to know."))
    waiting = TipRequest.objects.filter(asker=asker, status=TipRequest.Status.OPEN)
    if waiting.filter(asked=asked, country=country).exists():
        raise TipError(
            _("You've already asked %(name)s about %(country)s.")
            % {"name": asked.person.name, "country": countries.name(country)}
        )
    if waiting.count() >= MAX_OPEN:
        raise TipError(_("You have a lot of questions waiting. Give people time to answer first."))
    return TipRequest.objects.create(
        asker=asker, asked=asked, country=country, city=city.strip()[:120], message=message[:500]
    )


def inbox(user):
    """Questions waiting for this person, without those from people blocked."""
    return (
        TipRequest.objects.filter(asked=user, status=TipRequest.Status.OPEN)
        .exclude(asker_id__in=_blocked_ids(user))
        .select_related("asker__person")
    )


def sent(user):
    return (
        TipRequest.objects.filter(asker=user)
        .select_related("asked__person")
        .prefetch_related("tips")
    )


def get_request(user, pk) -> TipRequest:
    """A question put to this person."""
    row = TipRequest.objects.filter(pk=pk, asked=user).select_related("asker__person").first()
    if row is None:
        raise TipError(_("No such question."))
    return row


def decline(user, pk) -> TipRequest:
    row = get_request(user, pk)
    if row.status == TipRequest.Status.OPEN:
        row.status, row.answered_at = TipRequest.Status.DECLINED, timezone.now()
        row.save(update_fields=["status", "answered_at"])
    return row


def withdraw(user, pk):
    """Take back a question nobody has answered."""
    TipRequest.objects.filter(pk=pk, asker=user, status=TipRequest.Status.OPEN).delete()


# Google says only that an id is text without a fixed length.
GOOGLE_ID = re.compile(r"[A-Za-z0-9_-]{10,255}")


def _extras(values: dict) -> dict:
    """The parts that make a tip a starred place, checked: the spot on the
    map, whether the author has been, who told them, and a note to self."""
    out = {}
    if "lat" in values or "lng" in values:
        lat, lng = values.get("lat"), values.get("lng")
        if lat in ("", None) and lng in ("", None):
            out["lat"] = out["lng"] = None
        else:
            try:
                lat, lng = float(lat), float(lng)
            except (TypeError, ValueError):
                raise TipError(_("Give both a latitude and a longitude, as numbers.")) from None
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise TipError(_("That latitude and longitude aren't on the map."))
            out["lat"], out["lng"] = round(lat, 6), round(lng, 6)
    if "google_place_id" in values:
        found = str(values["google_place_id"] or "").strip()
        if found and not GOOGLE_ID.fullmatch(found):
            raise TipError(_("That isn't a Google place id."))
        out["google_place_id"] = found
    if "been" in values:
        out["been"] = bool(values["been"])
    if "recommended_by" in values:
        out["recommended_by"] = " ".join(str(values["recommended_by"] or "").split())[:120]
    if "private_note" in values:
        out["private_note"] = str(values["private_note"] or "").strip()[:1000]
    return out


def add_tip(
    author,
    country="",
    title="",
    body="",
    kind=Tip.Kind.DO,
    city="",
    link="",
    request=None,
    **extras,
) -> Tip:
    """Write a tip. With `request` (a question put to the author) it is the
    answer: the country comes from the question, which is then answered."""
    if request is not None:
        if request.asked_id != author.pk:
            raise TipError(_("No such question."))
        country, city = request.country, city or request.city
    country, title = _country(country), " ".join((title or "").split())
    if not title:
        raise TipError(_("Give the tip a name: the place or the thing."))
    if kind not in KINDS:
        raise TipError(_("Pick what kind of tip it is."))
    link = (link or "").strip()
    if link and not link.lower().startswith(("http://", "https://")):
        raise TipError(_("A link starts with http:// or https://."))
    if Tip.objects.filter(author=author).count() >= MAX_TIPS:
        raise TipError(_("That's a lot of tips. Remove one before adding more."))
    spot = extras.pop("spot", None)
    tip = Tip(
        spot=spot,
        author=author,
        country=country,
        city=city.strip()[:120],
        kind=kind,
        title=title[:120],
        body=(body or "").strip()[:1000],
        link=link[:200],
        request=request,
        **_extras(extras),
    )
    with transaction.atomic():
        if tip.spot is None:
            tip.spot = Spot.objects.create(**_spot_details(tip))
        tip.save()
    if request is not None and request.status != TipRequest.Status.ANSWERED:
        request.status, request.answered_at = TipRequest.Status.ANSWERED, timezone.now()
        request.save(update_fields=["status", "answered_at"])
    return tip


def _spot_details(tip) -> dict:
    return {
        "name": tip.title,
        "city": tip.city,
        "country": tip.country,
        "lat": tip.lat,
        "lng": tip.lng,
        "link": tip.link,
    }


def delete_tip(user, pk) -> bool:
    """Remove one's own tip. The place it was about goes too once nobody
    else has it; anyone who saved it keeps theirs untouched."""
    tip = Tip.objects.filter(pk=pk, author=user).first()
    if tip is None:
        return False
    spot_id = tip.spot_id
    tip.delete()
    if spot_id and not Tip.objects.filter(spot_id=spot_id).exists():
        Spot.objects.filter(pk=spot_id).delete()
    return True


def visible(viewer, country: str = ""):
    """Tips the viewer may read, their own included. Somewhere another
    person hasn't been yet is their own wish, not a tip: it isn't shown."""
    qs = (
        Tip.objects.filter(
            Q(author=viewer) | Q(author_id__in=_sharing_ids(viewer)) | Q(request__asker=viewer)
        )
        .exclude(author_id__in=_blocked_ids(viewer))
        .exclude(~Q(author=viewer), been=False)
    )
    if country:
        qs = qs.filter(country=country.upper())
    return qs.select_related("author__person").distinct()


def tip_dict(tip, viewer, starred=frozenset()) -> dict:
    """`starred`: the ids of the places the viewer has starred themselves."""
    return {
        "saved": tip.author_id != viewer.pk and tip.spot_id in starred,
        "id": tip.pk,
        "country": tip.country,
        "country_name": countries.name(tip.country),
        "city": tip.city,
        "kind": tip.kind,
        "kind_label": str(KINDS[tip.kind]),
        "title": tip.title,
        "body": tip.body,
        "link": tip.link,
        "by": tip.author.person.name,
        "username": tip.author.username,
        "colour": tip.author.person.colour,
        "mine": tip.author_id == viewer.pk,
        "request": tip.request_id,
        "date": tip.created.date().isoformat(),
        "lat": tip.lat,
        "lng": tip.lng,
        "been": tip.been,
    }


def for_suggestions(viewer) -> dict[str, dict]:
    """What friends know, by country, for "where next": the names of those
    who've been, and how many tips they've left (the viewer's own aside)."""
    out: dict[str, dict] = {}
    for row in friends_been(viewer):
        for code in row["codes"]:
            out.setdefault(code, {"friends": [], "tips": 0})["friends"].append(
                row["user"].person.name
            )
    for code in visible(viewer).exclude(author=viewer).values_list("country", flat=True):
        out.setdefault(code, {"friends": [], "tips": 0})["tips"] += 1
    return out


def export_for(user) -> dict:
    return {
        "tips": [
            {
                "country": t.country,
                "city": t.city,
                "kind": t.kind,
                "title": t.title,
                "text": t.body,
                "link": t.link,
                "lat": t.lat,
                "lng": t.lng,
                "google_place_id": t.google_place_id,
                "been": t.been,
                "recommended_by": t.recommended_by,
                "private_note": t.private_note,
                "lists": [x.name for x in t.lists.all()],
                "written": t.created.isoformat(),
            }
            for t in Tip.objects.filter(author=user)
        ],
        "questions_asked": [
            {
                "to": r.asked.username,
                "country": r.country,
                "city": r.city,
                "message": r.message,
                "status": r.status,
                "asked": r.created.isoformat(),
            }
            for r in TipRequest.objects.filter(asker=user).select_related("asked")
        ],
        "questions_received": [
            {
                "from": r.asker.username,
                "country": r.country,
                "city": r.city,
                "message": r.message,
                "status": r.status,
                "asked": r.created.isoformat(),
            }
            for r in TipRequest.objects.filter(asked=user).select_related("asker")
        ],
    }


def _moved(old, new) -> bool:
    """Whether a pin went somewhere else, not only a little closer to right."""
    if None in old or None in new:
        return False
    return any(abs(a - b) > 0.02 for a, b in zip(old, new, strict=True))


def edit_tip(user, pk, **changes) -> Tip:
    """Change one's own tip: any of title, body, kind, city, link, country,
    and what makes it a starred place (see _extras)."""
    tip = Tip.objects.filter(pk=pk, author=user).first()
    if tip is None:
        raise TipError(_("No such tip of yours."))
    if "kind" in changes and changes["kind"] not in KINDS:
        raise TipError(_("Pick what kind of tip it is."))
    link = (changes.get("link") or "").strip()
    if link and not link.lower().startswith(("http://", "https://")):
        raise TipError(_("A link starts with http:// or https://."))
    limits = {"title": 120, "body": 1000, "city": 120, "link": 200, "kind": 10}
    for key, most in limits.items():
        if key in changes:
            setattr(tip, key, (changes[key] or "").strip()[:most])
    if not tip.title:
        raise TipError(_("Give the tip a name: the place or the thing."))
    if changes.get("country"):
        tip.country = _country(changes["country"])
    spot = tip.lat, tip.lng
    extras = _extras(changes)
    for key, value in extras.items():
        setattr(tip, key, value)
    if "google_place_id" not in extras and _moved(spot, (tip.lat, tip.lng)):
        tip.google_place_id = ""  # it was for where the pin used to be
    tip.save()
    # The shared place follows its first star's edits until someone else has
    # saved it; after that each person's copy changes alone.
    if tip.spot_id and not Tip.objects.filter(spot_id=tip.spot_id).exclude(pk=tip.pk).exists():
        Spot.objects.filter(pk=tip.spot_id).update(**_spot_details(tip))
    return tip
