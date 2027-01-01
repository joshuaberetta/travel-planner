"""Pages are React components (frontend/src/app/pages). A view picks one by
name and gives it data: `render_page(request, "plans/Timeline", {...})`.

The first request for a page gets an HTML shell with that data inside it.
After that the app in the browser asks for pages with an `X-Page` header and
gets the same data as JSON, so moving between pages doesn't reload. Posts work
as in any Django view: `request.POST`, then a redirect, which the browser
follows to the next page's data.
"""

from django.conf import settings
from django.contrib import messages
from django.core.serializers.json import DjangoJSONEncoder
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext as _

from . import (
    assets,
    billing,
    board,
    bucket,
    decide_share,
    nav,
    office,
    overlaps,
    plug,
    push,
    switches,
    tips,
    vee,
)
from .language import current
from .models import Draft, Finding, Follow
from .models_board import Board, Card

HEADER = "X-Page"


def wants_data(request) -> bool:
    return bool(request.headers.get(HEADER))


def render_page(
    request, component: str, props: dict | None = None, *, title="", status=200, module=""
):
    """`module` is a script of its own that holds the component, for a page whose
    code the app doesn't carry (assets.module)."""
    page = {
        "component": component,
        "props": props or {},
        "title": title,
        "url": request.get_full_path(),
        "version": assets.version(),
        "shared": shared(request),
    }
    if module:
        page["module"] = module
    if wants_data(request):
        response = JsonResponse(page, status=status, encoder=DjangoJSONEncoder)
        response[HEADER] = "1"
        response["Cache-Control"] = "no-store"
    else:
        response = render(request, "app.html", {"page": page, "title": title}, status=status)
    patch_vary_headers(response, [HEADER])
    return response


def _currencies(user) -> list:
    """The user's own currencies, for the top of every currency list: their
    home currency, then the ones on their latest expenses."""
    from .models import Expense

    latest = Expense.objects.filter(owner=user).order_by("-pk").values_list("currency", flat=True)
    return list(dict.fromkeys([user.profile.home_currency, *latest[:40]]))[:6]


def shared(request) -> dict:
    """What every page gets: the site, who is signed in, the menu, and any
    messages waiting to be shown (reading them here marks them as shown)."""
    user = request.user
    data = {
        "site": {
            "name": settings.SITE_NAME,
            "contact_email": settings.CONTACT_EMAIL,
            "signup_open": settings.SIGNUP_MODE == "open",
            "billing": billing.enabled(),
            "agent": settings.AGENT_ENABLED,
        },
        "language": current(),
        "csrf": get_token(request),
        "messages": [
            {"level": m.level_tag, "text": str(m)} for m in messages.get_messages(request)
        ],
        "user": None,
        "nav": None,
    }
    if user.is_authenticated:
        from . import assistant  # it imports the connector, which imports the pages' data

        person = user.person
        data["user"] = {
            "name": person.name,
            "colour": person.colour,
            "person": person.pk,
            "staff": user.is_staff,
            "office": office.allowed(user),
            "has_money": billing.has_feature(user, "money"),
            "plan": billing.plan(user),
            "assistant": assistant.usable(user),
            "voice": billing.has_feature(user, "voice"),
            "adds_with_vee": assistant.can_add(user),
            "currencies": _currencies(user),
            "push_key": push.public_key(),  # public: what a browser subscribes with
        }
        data["about"] = assistant.about(request)
        data["nav"] = navigation(request)
    return data


def shown(request) -> set:
    """The switched features in this person's menu, read once for a page."""
    if not hasattr(request, "_shown"):
        request._shown = switches.shown(request.user)
    return request._shown


def navigation(request) -> dict:
    """The sidebar and tabs, with counts of what's waiting."""
    user = request.user
    urgent = Finding.objects.filter(
        user=user, state=Finding.State.OPEN, urgency=Finding.Urgency.URGENT
    ).count()
    open_cards = Card.objects.filter(
        board__owner=user, board__closed_at=None, status__in=("todo", "picked", "needs_owner")
    )
    badges = {
        "todo": (urgent, _("Urgent")),
        "assistant": (vee.unread(user).count(), _("New from Vee")),
        "overlaps": (overlaps.new_count(user), _("New overlaps")),
        "people": (
            Follow.objects.filter(followed=user, status=Follow.Status.REQUESTED).count(),
            _("Follow requests"),
        ),
        "history": (tips.inbox(user).count(), _("Questions for you")),
        "bucket": (bucket.invitations(user).count(), _("Invitations")),
        "plans": (len(decide_share.waiting(user)), _("Asked what you think")),
        "drafts": (
            Draft.objects.filter(user=user, status=Draft.Status.PENDING).count(),
            _("Waiting for review"),
        ),
        # A card that only needs closing waits for no answer: not counted.
        "threads": (
            sum(
                1
                for c in open_cards.filter(waiting_on="owner").prefetch_related("offers")
                if not board.settled(c)
            ),
            _("Waiting on you"),
        ),
        "threads_any": (open_cards.count(), ""),
        "boards_any": (int(Board.objects.filter(owner=user, closed_at=None).exists()), ""),
    }
    match = getattr(request, "resolver_match", None)
    current = match.url_name or "" if match and match.app_name == "travel" else ""
    built = nav.build(current, billing.has_feature(user, "money"), badges, shown(request))
    items = [*built["items"], *plug.menu(user, match.app_name if match else "")]
    return {"items": items, "tabs": built["tabs"], "views": built["views"], "page": current}


def url(name: str, *args) -> str:
    return reverse(f"travel:{name}", args=args)
