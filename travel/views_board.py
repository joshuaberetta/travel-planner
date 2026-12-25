"""Handoff boards: the page behind the secret link, and the owner's page for
making boards and their links (travel/board.py)."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from . import board as boards
from .models_board import Board, Card, Offer, Party, Via
from .pages import render_page, url
from .services import NotFound, ServiceError

READS_AN_HOUR, WRITES_AN_HOUR, MISSES_AN_HOUR = 240, 60, 20
MOST_BYTES = 20_000
NEW_LINK = "travel_board_new_link"


def _address(request) -> str:
    # Caddy sets the last entry; anything before it could be made up.
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
    return forwarded or request.META.get("REMOTE_ADDR", "")


def _over(key: str, limit: int) -> bool:
    cache.add(key, 0, 3600)
    try:
        return cache.incr(key) > limit
    except ValueError:  # expired in between
        return False


def _plain(request, status: int, title: str, text: str):
    response = render(request, "board/gone.html", {"title": title, "text": text}, status=status)
    return _sealed(response)


def _sealed(response):
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    response["Cache-Control"] = "no-store"
    response["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    return response


def _card(board: Board, c: Card) -> dict:
    return {
        "id": c.pk,
        "title": c.title,
        "details": c.details,
        "status": c.status,
        "status_label": c.get_status_display().replace("the owner", boards.name_of(board, "owner")),
        "waiting_key": c.waiting_on,
        "waiting_on": boards.name_of(board, c.waiting_on),
        "picked_by": boards.name_of(board, c.picked_by) if c.picked_by else "",
        "author": boards.name_of(board, c.author),
        "version": c.version,
        "created": c.created,
        "updated": c.updated,
        "comments": [
            {"author": boards.name_of(board, m.author), "text": m.text, "created": m.created}
            for m in c.comments.all()
        ],
        "need": c.get_need_display() if c.need else "",
        "place": c.place,
        "starts": c.starts,
        "ends": c.ends,
        "offers": [
            boards.offer_dict(board, o)
            | {
                "status_label": o.get_status_display(),
                "channel_label": o.get_channel_display(),
                "open": o.status in boards.LIVE,
            }
            for o in boards.offers(c)
        ],
    }


def _offer_data(post) -> dict:
    """What an offer form sent. An empty box on the page says nothing, so
    only filled-in fields (and the status) are taken."""
    return {k: post[k] for k in boards.OFFER_FIELDS if (post.get(k) or "").strip()}


def _write(request, board: Board) -> str:
    post = request.POST
    who, via = Party.GUEST, Via.LINK
    if post.get("do") == "add":
        card = boards.add_card(
            board,
            who,
            via,
            post.get("title"),
            post.get("details"),
            post.get("waiting_on"),
            need=post.get("need"),
            place=post.get("place"),
            starts=post.get("starts"),
            ends=post.get("ends"),
        )
        return f"Added card {card.pk}."
    if post.get("do") == "offer":
        card = boards.card_of(board, post.get("card"))
        offer = boards.add_offer(board, card, who, via, _offer_data(post))
        return f"Card {card.pk}: offer {offer.pk} from {offer.vendor} recorded."
    if post.get("do") == "offer-update":
        offer = boards.offer_of(board, post.get("offer"))
        boards.update_offer(board, offer, who, via, post.get("version"), _offer_data(post))
        return f"Offer {offer.pk} from {offer.vendor} saved."
    if post.get("do") != "update":
        raise ServiceError("Nothing was sent.")
    card = boards.card_of(board, post.get("card"))
    said = []
    # The status first: if the page was stale, nothing at all is saved.
    status, waiting = post.get("status") or card.status, post.get("waiting_on") or card.waiting_on
    if (status, waiting) != (card.status, card.waiting_on):
        boards.change(board, card, who, via, post.get("version"), status, waiting)
        said.append("status saved")
    if (post.get("comment") or "").strip():
        boards.comment(board, card, who, via, post.get("comment"))
        said.append("comment added")
    if not said:
        raise ServiceError("Nothing was changed: write a comment or choose another status.")
    return f"Card {card.pk}: {' and '.join(said)}."


@csrf_exempt  # no login is used here: the link itself is the key
@require_http_methods(["GET", "POST"])
def board_link(request, token):
    """The board, for whoever holds its link. Plain HTML, no scripts."""
    where = _address(request)
    gone = (404, "Nothing here", "This link doesn't open anything. Ask for a new one.")
    if cache.get(f"board-miss-{where}", 0) > MISSES_AN_HOUR:
        return _plain(request, 429, "Too many tries", "Wait an hour and try again.")
    board = boards.by_token(token)
    if board is None:
        _over(f"board-miss-{where}", MISSES_AN_HOUR)
        return _plain(request, *gone)
    writing = request.method == "POST"
    limit = WRITES_AN_HOUR if writing else READS_AN_HOUR
    if _over(f"board-{'w' if writing else 'r'}-{board.pk}", limit):
        return _plain(request, 429, "Too many requests", "Wait a while and load the page again.")
    message, failed = "", False
    if writing:
        if int(request.headers.get("Content-Length") or 0) > MOST_BYTES:
            return _plain(request, 413, "Too much text", "Send less at a time.")
        try:
            message = _write(request, board)
        except (ServiceError, NotFound) as exc:
            message, failed = str(exc), True
        board.refresh_from_db()
    rows = [_card(board, c) for c in boards.cards(board, first=Party.GUEST)]
    names = {p: boards.name_of(board, p) for p in Party.values}
    response = render(
        request,
        "board/board.html",
        {
            "board": board,
            "names": names,
            "open": [r for r in rows if r["status"] in boards.OPEN],
            "closed": [r for r in rows if r["status"] not in boards.OPEN][:30],
            "mine": sum(
                1 for r in rows if r["status"] in boards.OPEN and r["waiting_key"] == Party.GUEST
            ),
            "statuses": [
                (v, str(label).replace("the owner", names["owner"]))
                for v, label in Card.Status.choices
            ],
            "parties": [(p, names[p]) for p in (Party.ASSISTANT, Party.GUEST, Party.OWNER)],
            "needs": Card.Need.choices,
            "channels": Offer.Channel.choices,
            "stages": [(v, label) for v, label in Offer.Status.choices if v != "chosen"],
            "log": [
                {"created": ch.created, "who": names[ch.author], "via": ch.via, "what": ch.what}
                for ch in boards.changes(board)
            ],
            "notice": boards.NOTICE,
            "message": message,
            "failed": failed,
        },
        status=409 if failed else 200,
    )
    return _sealed(response)


@login_required
@require_http_methods(["GET", "POST"])
def threads_view(request):
    """Everything still open across the owner's boards: each need with the
    places asked, as branches that are dropped or taken."""
    user = request.user
    if request.method == "POST":
        post, do = request.POST, request.POST.get("do")
        who, via = Party.OWNER, Via.APP
        try:
            board = boards.owned(user, post.get("board"))
            if do in ("choose", "drop", "reopen"):
                offer = boards.offer_of(board, post.get("offer"))
                if do == "choose":
                    offer = boards.choose(board, offer, who, via, post.get("version"))
                    if offer.draft_id:
                        messages.success(
                            request, _("Chosen. A draft booking is waiting for you in Drafts.")
                        )
                    else:
                        messages.success(request, _("Chosen. The others were dropped."))
                else:
                    data = (
                        {"status": "dropped", "dropped_why": post.get("why") or ""}
                        if do == "drop"
                        else {"status": "quoted" if offer.price is not None else "asked"}
                    )
                    boards.update_offer(board, offer, who, via, post.get("version"), data)
            elif do in ("cancel", "done"):
                card = boards.card_of(board, post.get("card"))
                status = Card.Status.CANCELLED if do == "cancel" else Card.Status.DONE
                boards.change(board, card, who, via, post.get("version"), status)
            else:
                raise Http404
        except NotFound as exc:
            raise Http404 from exc
        except ServiceError as exc:
            messages.error(request, str(exc))
        return redirect(url("threads"))
    groups = boards.threads(user)
    return render_page(
        request,
        "account/Threads",
        {
            "groups": groups,
            "has_boards": Board.objects.filter(owner=user).exists(),
            "boards_url": url("boards"),
            "drafts_url": url("drafts"),
        },
        title=_("Open threads"),
    )


@login_required
@require_http_methods(["GET", "POST"])
def boards_view(request):
    """The owner's page: make a board, and make, pause or replace its link."""
    user = request.user
    if request.method == "POST":
        post, do = request.POST, request.POST.get("do")
        try:
            if do == "create":
                board, token = boards.create(
                    user, post.get("name"), post.get("guest"), post.get("days")
                )
                request.session[NEW_LINK] = [board.pk, token]
            else:
                board = boards.owned(user, post.get("id"))
                if do == "link" and not board.closed_at:
                    request.session[NEW_LINK] = [board.pk, boards.new_link(board, post.get("days"))]
                elif do in ("pause", "resume") and not board.closed_at:
                    boards.pause(board, do == "pause")
                elif do == "close" and not board.closed_at:
                    boards.close(board)
                    messages.info(request, _("Closed. Its link no longer works."))
                else:
                    raise Http404
        except NotFound as exc:
            raise Http404 from exc
        except ServiceError as exc:
            messages.error(request, str(exc))
        return redirect(url("boards"))
    fresh = request.session.pop(NEW_LINK, None)
    rows = []
    for b in Board.objects.filter(owner=user):
        open_cards = [c for c in b.cards.all() if c.status in boards.OPEN]
        rows.append(
            {
                "id": b.pk,
                "name": b.name,
                "guest": b.guest_name,
                "state": boards.link_state(b),
                "expires": b.expires_at.date().isoformat() if b.expires_at else "",
                "updated": timezone.localtime(b.updated).isoformat(timespec="minutes"),
                "open": len(open_cards),
                "needs_you": sum(
                    1 for c in open_cards if c.waiting_on == Party.OWNER and not boards.settled(c)
                ),
                "new_link": boards.link_url(fresh[1]) if fresh and fresh[0] == b.pk else "",
            }
        )
    return render_page(
        request,
        "account/Boards",
        {"boards": rows, "days": list(boards.EXPIRY_DAYS), "notice": boards.NOTICE},
        title=_("Handoff boards"),
    )
