"""Which language a page, an email or a calendar is in.

A signed-in person's choice is kept on their profile, so emails sent from
cron jobs use it too. Before that, a cookie keeps it, and before that the
browser's own languages decide. English is the source language: every text in
the code is English, and `locale/` holds the rest (see "Languages" in
frontend/README.md)."""

from functools import wraps

from django.conf import settings
from django.utils import translation
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop as noop

ENGLISH = settings.LANGUAGE_CODE
CODES = [code for code, _name in settings.LANGUAGES]
SHORT = {code.split("-")[0]: code for code in CODES}
COOKIE_AGE = 365 * 24 * 3600
# For machines, not people: the assistant's connector reads and is tested in
# English, and answers in whatever language the person is writing in.
# Their English version is the one that applies: ?lang= shows any of them in
# another language for that view, whatever the person's own choice is.
LEGAL = ("/terms/", "/privacy/", "/contact/", "/refunds/")
ALWAYS_ENGLISH = ("/mcp", "/oauth/register", "/oauth/token", "/.well-known/", "/healthz")


def known(code) -> str:
    """One of our language codes from "fr", "fr-CA" or "en", or ""."""
    return SHORT.get(str(code or "").strip().lower().split("-")[0], "")


def of(user) -> str:
    """The language to write to someone in: their choice, or English."""
    profile = getattr(user, "profile", None)
    return known(getattr(profile, "language", "")) or ENGLISH


def current() -> str:
    return known(translation.get_language()) or ENGLISH


def speaking(user):
    """`with speaking(user):` texts in between are in that person's language."""
    return translation.override(of(user))


def to_reader(send):
    """For functions that write to `send`'s first argument, a user."""

    @wraps(send)
    def wrapped(user, *args, **kwargs):
        with speaking(user):
            return send(user, *args, **kwargs)

    return wrapped


def _signed_in(request) -> bool:
    user = getattr(request, "user", None)
    return user is not None and user.is_authenticated


def for_request(request) -> str:
    if request.path.startswith(ALWAYS_ENGLISH):
        return ENGLISH
    asked = known(request.GET.get("lang"))
    if asked and request.path in LEGAL:
        return asked
    if _signed_in(request):
        chosen = known(getattr(getattr(request.user, "profile", None), "language", ""))
        if chosen:
            return chosen
    return (
        asked
        or known(request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME))
        or known(translation.get_language_from_request(request))
        or ENGLISH
    )


def remember(response, code: str):
    response.set_cookie(
        settings.LANGUAGE_COOKIE_NAME,
        code,
        max_age=COOKIE_AGE,
        secure=settings.SESSION_COOKIE_SECURE,
        samesite="Lax",
    )
    return response


class Language:
    """Middleware: answer each request in the reader's language. A link from
    the homepage carries it along as ?lang=fr, which the cookie then keeps."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        code = for_request(request)
        request.LANGUAGE_CODE = code
        with translation.override(code):
            response = self.get_response(request)
        response.headers.setdefault("Content-Language", code)
        if not request.path.startswith(ALWAYS_ENGLISH):
            patch_vary_headers(response, ["Accept-Language", "Cookie"])
            only_here = request.path in LEGAL and _signed_in(request)
            if known(request.GET.get("lang")) == code and not only_here:
                remember(response, code)
        return response


def listed(words) -> str:
    """ "a, b and c", in the current language."""
    words = [str(w) for w in words]
    if len(words) < 2:
        return "".join(words)
    return _("%(others)s and %(last)s") % {"others": comma(words[:-1]), "last": words[-1]}


def comma(words) -> str:
    """ "a, b, c": Arabic has a comma of its own."""
    return ("، " if current() == "ar" else ", ").join(str(w) for w in words)


# Currencies with no smaller unit: 1,500 yen, never 1,500.00.
WHOLE_UNITS = frozenset("BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX VND VUV XAF XOF XPF".split())


def money_amount(value, currency: str = "") -> str:
    """A sum of money as its currency is written: two decimals, or none."""
    return amount(value, 0 if currency in WHOLE_UNITS else 2)


def amount_box(value, currency: str = "") -> str:
    """A saved sum as a form's box shows it, written as on every other page.
    A currency without cents still shows any that were saved: none is lost."""
    if value is None:
        return ""
    places = 0 if currency in WHOLE_UNITS and value == int(value) else 2
    return amount(value, places)


def amount(value, places: int = 2) -> str:
    """A number with the reader's separators: 1,234.50 or 1 234,50."""
    text = f"{value:,.{places}f}"
    marks = {"fr": ("\u202f", ","), "es": (".", ",")}.get(current())
    if marks:
        text = text.translate({ord(","): marks[0], ord("."): marks[1]})
    return text


# Sentences of the sign-in library that we word ourselves: its own Spanish
# says "usted" where the rest of the app says "tú". Having them in our
# catalogue is enough; ours is read first.
SIGN_OUT = (noop("Are you sure you want to sign out?"), noop("You have signed out."))
