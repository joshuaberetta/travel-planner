"""The address behind a one-time upload link for a receipt (travel/receipt_links.py).

Nobody is signed in here: the key is what lets a file in, and it travels in
the body of a request only, never in the address, so no log holds it. A plain
upload answers in JSON, for an assistant with a shell; the page is for the
person, on a phone.
"""

from django.http import JsonResponse
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from . import limits, receipt_links, receipts
from .services import ServiceError
from .views_board import _address

TRIES_AN_HOUR = 60  # from one address, whatever the key
MISSES_AN_HOUR = 20  # keys that open nothing, from one address


def _sealed(response, page: bool = False):
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    response["Cache-Control"] = "no-store"
    if page:
        response["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; "
            "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
    return response


def _no(status: int, text: str):
    return _sealed(JsonResponse({"error": text}, status=status))


def _stopped(request):
    """The answer when this address has tried too often, or nothing."""
    # What is posted here is a key: kept out of the error emails.
    request.sensitive_post_parameters = "__ALL__"
    where = _address(request)
    if limits._over(f"receipt-up:{where}", TRIES_AN_HOUR, limits.HOUR) or (
        limits.cache.get(f"receipt-miss:{where}", 0) > MISSES_AN_HOUR
    ):
        return _no(429, _("Too many tries. Wait an hour and try again."))
    return None


def _missed(request, exc):
    limits._over(f"receipt-miss:{_address(request)}", MISSES_AN_HOUR, limits.HOUR)
    return _no(404, str(exc))


def _key(request) -> str:
    """From the form, or for a plain upload from the Authorization header."""
    sent = request.headers.get("Authorization", "")
    return request.POST.get("token") or (sent[7:].strip() if sent.startswith("Bearer ") else "")


@csrf_exempt  # no login is used here: the key itself lets the file in
@require_http_methods(["GET", "POST"])
def upload(request):
    if request.method == "GET":
        return _sealed(render(request, "receipts/upload.html"), page=True)
    if stopped := _stopped(request):
        return stopped
    sent = request.FILES.get("file")
    try:
        receipt_links.about(_key(request))  # a key that opens nothing is said first
        if sent is None:
            raise receipts.ReceiptError(_("Send the receipt as a file, in the field “file”."))
        if sent.size > receipts.MAX_BYTES:
            raise receipts.ReceiptError(_("That file is over 10 MB. Try a smaller one."))
        receipt = receipt_links.use(_key(request), sent.name, sent.read())
    except receipt_links.LinkError as exc:
        return _missed(request, exc)
    except ServiceError as exc:
        return _no(400, str(exc))
    return _sealed(
        JsonResponse(
            {"attached": {"id": receipt.pk, "name": receipt.name, "size": receipt.size}},
            status=201,
        )
    )


@csrf_exempt
@require_POST
def about(request):
    """What the page shows of the expense: its name, amount and date."""
    if stopped := _stopped(request):
        return stopped
    try:
        return _sealed(JsonResponse(receipt_links.about(_key(request))))
    except receipt_links.LinkError as exc:
        return _missed(request, exc)
