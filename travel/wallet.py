"""A booking or an event as a card for Apple Wallet or Google Wallet.

Vagemo's card is a note of the plan, not the airline's or the hotel's own
pass, and says so. It holds what helps on the day (where, when in local time,
the reference, the seat) and a link to the item's page. Never a cost, a note,
a phone number, or who else it is for: a card shows on a locked phone.

Each kind stays off until its keys are on the server: apple_ready() and
google_ready(). `python manage.py wallet_check` says what is missing.

Adding the same item again replaces its card, so a changed booking is put
right by tapping the button once more. Nothing updates by itself yet.
"""

import base64
import hashlib
import io
import json
import logging
import re
import time
import zipfile
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import requests
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import pkcs7, pkcs12
from cryptography.x509.oid import NameOID
from django.conf import settings
from django.core.cache import cache
from django.utils import translation
from django.utils.translation import gettext as _
from PIL import Image

from . import access
from .dates import write
from .models import Booking
from .pagedata import dates
from .pagedata_detail import booking_ends
from .pages import url

log = logging.getLogger(__name__)

INK, PAPER, MUTED = "#1f1b16", "#faf5ea", "#6d655b"  # the light theme's
TRANSIT = {
    "flight": "PKTransitTypeAir",
    "train": "PKTransitTypeTrain",
    "bus": "PKTransitTypeBus",
    "ferry": "PKTransitTypeBoat",
    "transfer": "PKTransitTypeGeneric",
}
TICKETS = ("ticket", "restaurant", "experience")
AIRPORT = re.compile(r"\(([A-Z]{3})\)")
GOOGLE = "https://walletobjects.googleapis.com/walletobjects/v1"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_SAVE = "https://pay.google.com/gp/v/save/"


class WalletError(Exception):
    """The keys can't be used, or Google didn't take the card. The message
    never holds a key, or anything from the booking."""


def _off(name: str, why: WalletError) -> None:
    """Say it in the log, once an hour: every item asks whether it is on."""
    if cache.add(f"wallet:off:{name}", True, 3600):
        log.warning("%s Wallet is off: %s", name, why)


# --- What a card says ------------------------------------------------------------


def _line(key: str, label, value: str) -> dict | None:
    return {"key": key, "label": str(label), "value": value} if value else None


def _card(
    item, kind: str, title: str, lines, *, shape: str, starts, ends, link: str, not_a, **more
):
    return {
        "id": f"{kind}-{item.code}",
        "title": title,
        "shape": shape,
        "starts": starts,
        "ends": ends,
        "link": settings.SITE_URL + link,
        "not_a": str(not_a),
        "lines": [line for line in lines if line],
        "from": "",
        "to": "",
        "transit": "",
        **more,
    }


def booking_card(b) -> dict:
    """Only what everyone who may open the booking's page sees on it."""
    moves = b.kind in Booking.TRANSPORT
    start, end = booking_ends(b)
    if b.kind == Booking.Kind.FLIGHT:
        not_a = _("Your plan in Vagemo. Not a boarding pass.")
    elif moves:
        not_a = _("Your plan in Vagemo. Not a ticket.")
    else:
        not_a = _("Your plan in Vagemo. Not from the place you booked.")
    lines = [
        _line("start", start, write(b.local_start, "D j M, H:i T")),
        _line("end", end, write(b.local_end, "D j M, H:i T") if b.ends_at else ""),
        _line("reference", _("Reference"), b.reference),
        _line("seat", _("Seat or room"), b.seat),
        _line("provider", _("Booked with"), b.provider if b.provider != b.name else ""),
    ]
    if moves or b.kind == Booking.Kind.CAR:
        lines += [
            _line("from", translation.pgettext("place", "From"), b.origin),
            _line("to", translation.pgettext("place", "To"), b.destination),
        ]
    else:
        lines.append(_line("where", _("Where"), b.destination or b.origin))
    boards = moves and b.origin and b.destination
    return _card(
        b,
        "booking",
        b.name,
        lines,
        shape="boardingPass" if boards else "eventTicket" if b.kind in TICKETS else "generic",
        starts=b.starts_at,
        ends=b.ends_at or b.starts_at,
        link=url("booking_detail", b.code),
        not_a=not_a,
        transit=TRANSIT.get(b.kind, ""),
        **({"from": b.origin, "to": b.destination} if boards else {}),
    )


def event_card(e) -> dict:
    place = e.effective_place
    noon = datetime(e.start_date.year, e.start_date.month, e.start_date.day, 12, tzinfo=UTC)
    last = datetime(e.end_date.year, e.end_date.month, e.end_date.day, 12, tzinfo=UTC)
    return _card(
        e,
        "event",
        e.title,
        [
            _line("start", _("When"), dates(e)),
            _line("where", _("Where"), str(place) if place else ""),
        ],
        shape="eventTicket",
        starts=noon,
        # Noon UTC the day after is past the last day everywhere.
        ends=last + timedelta(days=1),
        link=url("event_detail", e.code),
        not_a=_("Your plan in Vagemo. Not a ticket."),
    )


def links(kind: str, code: str) -> dict:
    """The addresses that make the card, for the wallets that are on."""
    out = {}
    if apple_ready():
        out["apple"] = url("wallet_apple", kind, code)
    if google_ready():
        out["google"] = url("wallet_google", kind, code)
    return out


def for_connector(kind: str, code: str) -> dict:
    """The same for the connector's answers; nothing while both are off."""
    made = [{"wallet": name, "url": link} for name, link in links(kind, code).items()]
    return {"wallet_cards": made} if made else {}


def may(user, kind: str, item) -> str:
    """How `user` sees the item, when they may see it in full; else empty."""
    if kind == "booking":
        return access.booking_sight(user, item)
    level = access.level_for(user, item)
    if level == access.Level.OWNER:
        return access.OWNER
    return access.FOLLOWER if level >= access.Level.FULL else ""


# --- Apple -----------------------------------------------------------------------


def _certificate(data: bytes) -> x509.Certificate:
    if data.lstrip().startswith(b"-----BEGIN"):
        return x509.load_pem_x509_certificate(data)
    return x509.load_der_x509_certificate(data)


@lru_cache(maxsize=2)
def _apple(p12: str, password: str, wwdr: str):
    """The signing key, its certificate and Apple's own between the two."""
    try:
        key, certificate, _more = pkcs12.load_key_and_certificates(
            base64.b64decode(p12), password.encode() or None
        )
        between = _certificate(base64.b64decode(wwdr))
    except Exception as exc:
        # Not the exception: it could quote what it was given.
        raise WalletError(
            "The Apple certificate can't be read. Check that both files were copied whole, "
            "and the password."
        ) from exc
    if key is None or certificate is None:
        raise WalletError(
            "APPLE_WALLET_P12 has no private key in it: export the certificate together with "
            "its key."
        )
    return key, certificate, between


def apple_keys():
    given = [
        settings.APPLE_WALLET_PASS_TYPE_ID,
        settings.APPLE_WALLET_TEAM_ID,
        settings.APPLE_WALLET_P12,
        settings.APPLE_WALLET_WWDR,
    ]
    if not all(given):
        raise WalletError("not set up")
    key, certificate, between = _apple(
        settings.APPLE_WALLET_P12, settings.APPLE_WALLET_P12_PASSWORD, settings.APPLE_WALLET_WWDR
    )
    named = certificate.subject.get_attributes_for_oid(NameOID.USER_ID)
    if not named or named[0].value != settings.APPLE_WALLET_PASS_TYPE_ID:
        raise WalletError("The Apple certificate is for another pass type than the one set.")
    if certificate.issuer != between.subject:
        raise WalletError(
            "APPLE_WALLET_WWDR isn't the Apple certificate that signed yours: it is usually "
            "Worldwide Developer Relations G4."
        )
    now = datetime.now(UTC)
    if not all(
        c.not_valid_before_utc <= now <= c.not_valid_after_utc for c in (certificate, between)
    ):
        raise WalletError("The Apple certificate has run out. Make a new one.")
    return key, certificate, between


def apple_ready() -> bool:
    if not settings.APPLE_WALLET_P12:
        return False
    try:
        apple_keys()
    except WalletError as exc:
        _off("Apple", exc)
        return False
    return True


@lru_cache(maxsize=8)
def _icon(size: int) -> bytes:
    out = io.BytesIO()
    with Image.open(settings.BASE_DIR / "static" / "img" / "icon-192.png") as image:
        image.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS).save(out, "PNG")
    return out.getvalue()


def _rgb(colour: str) -> str:
    return "rgb({}, {}, {})".format(*(int(colour[i : i + 2], 16) for i in (1, 3, 5)))


def _place(name: str, key: str) -> dict:
    """An end of the journey, large on the card: the airport's code when the
    name gives it, with the name above."""
    code = AIRPORT.search(name)
    if code:
        return {"key": key, "label": AIRPORT.sub("", name).strip(), "value": code[1]}
    return {"key": key, "label": "", "value": name.split(",")[0]}


def apple_json(card: dict) -> dict:
    lines = {line["key"]: line for line in card["lines"]}
    front = [lines[k] for k in ("start", "end") if k in lines]
    small = [lines[k] for k in ("reference", "seat", "where") if k in lines]
    if card["shape"] == "boardingPass":
        fields = {
            "transitType": card["transit"],
            "primaryFields": [_place(card["from"], "origin"), _place(card["to"], "destination")],
            "headerFields": [],
        }
    else:
        fields = {"primaryFields": [{"key": "title", "label": "", "value": card["title"]}]}
    fields |= {
        "secondaryFields": front,
        "auxiliaryFields": small,
        "backFields": [
            {"key": "about", "label": "Vagemo", "value": card["not_a"]},
            {"key": "name", "label": _("Plan"), "value": card["title"]},
            {
                "key": "link",
                "label": _("Open in Vagemo"),
                "value": card["link"],
                "attributedValue": f'<a href="{card["link"]}">{card["link"]}</a>',
            },
            *({**line, "key": f"back-{line['key']}"} for line in card["lines"]),
        ],
    }
    return {
        "formatVersion": 1,
        "passTypeIdentifier": settings.APPLE_WALLET_PASS_TYPE_ID,
        "teamIdentifier": settings.APPLE_WALLET_TEAM_ID,
        "organizationName": "Vagemo",
        "serialNumber": card["id"],
        "description": f"{card['title']}. {card['not_a']}",
        # On the front of the card, beside the logo.
        "logoText": _("Vagemo plan"),
        "relevantDate": card["starts"].isoformat(timespec="seconds"),
        "expirationDate": (card["ends"] + timedelta(days=1)).isoformat(timespec="seconds"),
        "foregroundColor": _rgb(INK),
        "labelColor": _rgb(MUTED),
        "backgroundColor": _rgb(PAPER),
        # A card is the person's own: it isn't for passing on from the phone.
        "sharingProhibited": True,
        card["shape"]: fields,
    }


def apple_pass(card: dict) -> bytes:
    """The signed .pkpass file."""
    key, certificate, between = apple_keys()
    files = {"pass.json": json.dumps(apple_json(card), ensure_ascii=False).encode()}
    for scale, name in ((1, ""), (2, "@2x"), (3, "@3x")):
        files[f"icon{name}.png"] = _icon(29 * scale)
        files[f"logo{name}.png"] = _icon(40 * scale)
    # Apple's format asks for SHA-1 here; the signature over the list is SHA-256.
    manifest = json.dumps(
        {n: hashlib.sha1(d, usedforsecurity=False).hexdigest() for n, d in files.items()}
    ).encode()
    signature = (
        pkcs7.PKCS7SignatureBuilder()
        .set_data(manifest)
        .add_signer(certificate, key, hashes.SHA256())
        .add_certificate(between)
        .sign(
            serialization.Encoding.DER,
            [pkcs7.PKCS7Options.DetachedSignature, pkcs7.PKCS7Options.Binary],
        )
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in (files | {"manifest.json": manifest, "signature": signature}).items():
            archive.writestr(name, data)
    return out.getvalue()


# --- Google ----------------------------------------------------------------------


@lru_cache(maxsize=2)
def _google(key: str) -> tuple:
    try:
        account = json.loads(base64.b64decode(key))
        private = serialization.load_pem_private_key(account["private_key"].encode(), None)
        return account["client_email"], private
    except Exception as exc:
        raise WalletError("GOOGLE_WALLET_KEY can't be read. Check it was copied whole.") from exc


def google_keys() -> tuple:
    if not (settings.GOOGLE_WALLET_ISSUER_ID and settings.GOOGLE_WALLET_KEY):
        raise WalletError("not set up")
    return _google(settings.GOOGLE_WALLET_KEY)


def google_ready() -> bool:
    if not settings.GOOGLE_WALLET_KEY:
        return False
    try:
        google_keys()
    except WalletError as exc:
        _off("Google", exc)
        return False
    return True


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _jwt(claims: dict) -> str:
    email, private = google_keys()
    head = {"alg": "RS256", "typ": "JWT"}
    body = ".".join(_b64(json.dumps(p).encode()) for p in (head, {"iss": email, **claims}))
    return f"{body}.{_b64(private.sign(body.encode(), padding.PKCS1v15(), hashes.SHA256()))}"


def _send(method: str, address: str, **more):
    try:
        reply = requests.request(method, address, timeout=10, **more)
    except requests.RequestException as exc:
        raise WalletError(f"Google can't be reached ({type(exc).__name__}).") from None
    return reply


def google_token() -> str:
    now = int(time.time())
    scope = "https://www.googleapis.com/auth/wallet_object.issuer"
    claims = {"scope": scope, "aud": GOOGLE_TOKEN, "iat": now, "exp": now + 3600}
    kept = f"wallet:google:{hashlib.sha256(settings.GOOGLE_WALLET_KEY.encode()).hexdigest()[:16]}"
    if token := cache.get(kept):
        return token
    reply = _send(
        "POST",
        GOOGLE_TOKEN,
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": _jwt(claims),
        },
    )
    if reply.status_code != 200:
        raise WalletError(f"Google refused the key (status {reply.status_code}).")
    token = reply.json()["access_token"]
    cache.set(kept, token, 3000)
    return token


def _google_call(method: str, path: str, body: dict, fine=(200,)) -> int:
    reply = _send(
        method,
        f"{GOOGLE}/{path}",
        json=body,
        headers={"Authorization": f"Bearer {google_token()}"},
    )
    if reply.status_code not in fine:
        raise WalletError(f"Google didn't take the card (status {reply.status_code}).")
    return reply.status_code


def google_object(card: dict, holder: str) -> dict:
    """`holder` is the code of the person whose phone it is for: two people
    who see the same booking each get a card of their own."""
    issuer, language = settings.GOOGLE_WALLET_ISSUER_ID, translation.get_language() or "en"

    def says(text: str) -> dict:
        return {"defaultValue": {"language": language, "value": text}}

    return {
        "id": f"{issuer}.{card['id']}-{holder}",
        "classId": f"{issuer}.vagemo_plan",
        "state": "ACTIVE",
        "cardTitle": says(_("Vagemo plan")),
        "header": says(card["title"]),
        "hexBackgroundColor": PAPER,
        "logo": {
            "sourceUri": {"uri": settings.SITE_URL + settings.STATIC_URL + "img/icon-512.png"},
            "contentDescription": says("Vagemo"),
        },
        "textModulesData": [
            *(
                {"id": line["key"], "header": line["label"], "body": line["value"]}
                for line in card["lines"]
            ),
            {"id": "about", "header": "Vagemo", "body": card["not_a"]},
        ],
        "linksModuleData": {
            "uris": [{"id": "open", "uri": card["link"], "description": _("Open in Vagemo")}]
        },
        "validTimeInterval": {
            "end": {"date": (card["ends"] + timedelta(days=1)).isoformat(timespec="seconds")}
        },
    }


def _rows() -> dict:
    """How Google lays the card out: the times, then reference and seat."""

    def item(key: str) -> dict:
        path = f"object.textModulesData['{key}']"
        return {"firstValue": {"fields": [{"fieldPath": path}]}}

    return {
        "cardTemplateOverride": {
            "cardRowTemplateInfos": [
                {"twoItems": {"startItem": item("start"), "endItem": item("end")}},
                {"twoItems": {"startItem": item("reference"), "endItem": item("seat")}},
                {"oneItem": {"item": item("about")}},
            ]
        }
    }


def google_link(card: dict, holder: str) -> str:
    """Give the card to Google (or the changed one, if it has it) and return
    the address that offers it to whoever is signed in there."""
    thing = google_object(card, holder)
    kept = f"wallet:google:class:{settings.GOOGLE_WALLET_ISSUER_ID}"
    if not cache.get(kept):
        # 409: it is there already.
        layout = {"id": thing["classId"], "classTemplateInfo": _rows()}
        _google_call("POST", "genericClass", layout, fine=(200, 409))
        cache.set(kept, True, 86400)
    if _google_call("POST", "genericObject", thing, fine=(200, 409)) == 409:
        _google_call("PUT", f"genericObject/{thing['id']}", thing)
    offered = [{"id": thing["id"], "classId": thing["classId"]}]
    return GOOGLE_SAVE + _jwt(
        {
            "aud": "google",
            "typ": "savetowallet",
            "iat": int(time.time()),
            "origins": [settings.SITE_URL],
            "payload": {"genericObjects": offered},
        }
    )
