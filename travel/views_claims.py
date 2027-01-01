"""Insurance claims, for their owner alone. Every page here looks the claim
up by its owner, so anyone else gets "not found". Nothing is cached, and a
file is only ever handed over through the signed-in check in claim_file."""

from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import (
    billing,
    claim_packet,
    claim_templates,
    claims,
    health_consent,
    services,
    switches,
    vault,
)
from .language import money_amount
from .models import Expense
from .models_claims import Claim, ClaimLog, ClaimVisit
from .pages import render_page, url


def private(view):
    """Signed in, invited, on a plan with money, and never stored by a browser or proxy."""
    return switches.invited_only("claims")(billing.requires("money")(never_cache(view)))


def _claim(request, code):
    try:
        return claims.get(request.user, code)
    except services.NotFound as exc:
        raise Http404 from exc


def _choices(pairs):
    return [{"value": value, "label": str(label)} for value, label in pairs]


def _policy_props(own):
    if not own:
        return None
    template = claim_templates.get(own.template)
    return {
        "insurer": own.insurer,
        "plan": own.plan,
        "number": own.number,
        "contact": own.contact,
        "renews_days": own.renews_days or "",
        "notes": own.notes,
        "template": own.template,
        "template_name": str(template["name"]),
        "source": str(template["source"]),
        "checked": claims.short_date(template["checked"]),
        "version": template["version"],
        "template_notes": [str(n) for n in template["notes"]],
        "wording": claims.file_row(own.wording) if own.wording else None,
        "periods": [
            {
                "id": p.pk,
                "start": claims.short_date(p.start),
                "end": claims.short_date(p.end),
                "now": p.start <= timezone.localdate() <= p.end,
            }
            for p in own.periods.all()
        ],
    }


@private
def claim_list(request):
    own = claims.policy(request.user)
    rows = []
    for claim in claims.mine(request.user):
        lines = claims.missing(claim)
        by = claims.claim_by(claim)
        rows.append(
            {
                "title": claim.title,
                "url": url("claim_detail", claim.code),
                "status": claim.status,
                "status_label": claim.get_status_display(),
                "missing": len(lines) if claim.status == Claim.Status.COLLECTING else 0,
                "claim_by": claims.short_date(by) if by else "",
                "over": claim.status in Claim.OVER,
            }
        )
    return render_page(
        request,
        "claims/Claims",
        {
            "policy": _policy_props(own),
            "claims": rows,
            "connector": request.user.profile.claims_connector,
            "urls": {"policy": url("policy_edit"), "new": url("claim_create")},
        },
        title=_("Insurance claims"),
    )


@private
def policy_edit(request):
    user = request.user
    if request.method == "POST":
        do = request.POST.get("do", "save")
        try:
            if do == "save":
                claims.save_policy(user, request.POST)
                messages.success(request, _("Saved your policy."))
            elif do == "period":
                made = claims.add_period(
                    user,
                    request.POST.get("start"),
                    request.POST.get("end"),
                    request.POST.get("count"),
                )
                messages.success(request, _("Added %(count)s.") % {"count": len(made)})
            elif do == "period_remove":
                claims.remove_period(user, request.POST.get("id"))
            elif do == "wording":
                upload = request.FILES.get("file")
                if not upload:
                    raise claims.ClaimError(_("Choose a file to attach."))
                if upload.size > claims.MAX_FILE:
                    raise claims.ClaimError(_("That file is over 10 MB. Try a smaller one."))
                claims.set_wording(user, upload.name, upload.read())
                messages.success(request, _("Kept the policy wording."))
            elif do == "connector":
                profile = user.profile
                profile.claims_connector = request.POST.get("on") == "1"
                profile.save(update_fields=["claims_connector"])
                return redirect("travel:claims")
            elif do == "delete":
                claims.delete_policy(user)
                messages.success(request, _("Deleted your policy."))
                return redirect("travel:claims")
        except services.ServiceError as exc:
            messages.error(request, str(exc))
        return redirect("travel:policy_edit")
    return render_page(
        request,
        "claims/Policy",
        {
            "policy": _policy_props(claims.policy(user)),
            "templates": _choices(claim_templates.choices()),
            "back": url("claims"),
            "self": url("policy_edit"),
        },
        title=_("Your policy"),
    )


@private
def claim_create(request):
    kind, error, typed = health_consent.CLAIMS, "", {}
    if request.method == "POST":
        try:
            with transaction.atomic():
                health_consent.settle(request.user, kind, health_consent.ticked(request.POST))
                claim = claims.save_claim(request.user, request.POST)
        except health_consent.Missing as exc:
            # Shown on the form again, with what they typed still in it.
            error = str(exc)
            typed = {
                "title": request.POST.get("title", "")[:120],
                "country": request.POST.get("country", "")[:2],
                "accident": bool(request.POST.get("accident")),
                "hospital_stay": bool(request.POST.get("hospital_stay")),
            }
        except services.ServiceError as exc:
            messages.error(request, str(exc))
            return redirect("travel:claim_create")
        else:
            return redirect("travel:claim_detail", claim.code)
    own = claims.policy(request.user)
    template = claim_templates.get(own.template if own else "")
    return render_page(
        request,
        "claims/ClaimNew",
        {
            "back": url("claims"),
            "exclusions": str(template["exclusions"]),
            "has_policy": bool(own),
            "consent": health_consent.props(request.user, kind),
            "error": error,
            "typed": typed,
        },
        title=_("New claim"),
        status=422 if error else 200,
    )


ACTIONS = {
    "save": lambda user, claim, data: claims.save_claim(user, data, claim),
    "status": claims.set_status,
    "visit": claims.add_visit,
    "visit_remove": lambda user, claim, data: claims.remove_visit(user, claim, data.get("id")),
    "payment": claims.add_payment,
    "payment_remove": lambda user, claim, data: claims.remove_payment(user, claim, data.get("id")),
    "item": lambda user, claim, data: claims.add_item(user, claim, data.get("label")),
    "skip": lambda user, claim, data: claims.skip_item(user, claim, data.get("id"), True),
    "unskip": lambda user, claim, data: claims.skip_item(user, claim, data.get("id"), False),
    "answer": lambda user, claim, data: claims.answer_item(user, claim, data.get("id"), data),
    "current": lambda user, claim, data: claims.report_current(user, claim, data.get("id")),
    "file_remove": lambda user, claim, data: claims.remove_file(user, data.get("code")),
    "log": claims.add_log,
    "log_remove": lambda user, claim, data: claims.remove_log(user, claim, data.get("id")),
    "money": lambda user, claim, data: claims.apply_money_offer(user, claim, data.get("kind")),
    "keep": lambda user, claim, data: claims.keep_or_delete(user, claim, True),
    "delete_files": lambda user, claim, data: claims.keep_or_delete(user, claim, False),
}


def _claim_props(request, claim):
    template = claim_templates.get(claim.template)
    spent = Expense.objects.filter(
        owner=request.user, category__in=("health", "insurance")
    ).order_by("-date", "-pk")[:40]
    return {
        "title": claim.title,
        "country": claim.country,
        "reference": claim.reference,
        "accident": claim.accident,
        "hospital_stay": claim.hospital_stay,
        "status": claim.status,
        "status_label": claim.get_status_display(),
        "statuses": _choices(Claim.Status.choices),
        # As the reader writes amounts; read back the same way.
        "paid": money_amount(claim.paid, claim.currency) if claim.paid is not None else "",
        "refused": money_amount(claim.refused, claim.currency) if claim.refused is not None else "",
        "currency": claim.currency,
        "reply_by": claim.reply_by.isoformat() if claim.reply_by else "",
        "refused_on": claim.refused_on.isoformat() if claim.refused_on else "",
        "appeals": claim.appeals,
        "over": claim.status in Claim.OVER,
        "reminders": claim.reminders,
        "ask_files": claim.status in Claim.OVER
        and claim.keep_files is None
        and claims.ClaimFile.objects.filter(item__claim=claim).exists(),
        "template": {
            "own": bool(claim.policy_id),
            "name": str(template["name"]),
            "version": template["version"],
            "source": str(template["source"]),
            "checked": claims.short_date(template["checked"]),
            "notes": [str(n) for n in template["notes"]],
        },
        "exclusions": str(template["exclusions"]),
        "visit_kinds": _choices(ClaimVisit.Kind.choices),
        "log_kinds": _choices(ClaimLog.Kind.choices),
        "expenses": [
            {"value": e.code, "label": f"{e.date.isoformat()} · {e.description}"} for e in spent
        ],
        "today": timezone.localdate().isoformat(),
        "log": [
            {
                "id": entry.pk,
                "kind": entry.get_kind_display(),
                "date": claims.short_date(entry.date),
                "text": entry.text,
            }
            for entry in claim.log.all()
        ],
        **claims.checklist(claim),
        "money_offers": [
            {
                **offer,
                "expenses": [
                    {**e, "url": url("expense_detail", e["code"])} for e in offer["expenses"]
                ],
            }
            for offer in claims.money_offers(claim)
        ],
        "urls": {
            "back": url("claims"),
            "self": url("claim_detail", claim.code),
            "upload": url("claim_upload", claim.code),
            "clinic": url("claim_clinic", claim.code),
            "export": url("claim_export", claim.code),
            "packet": url("claim_packet", claim.code),
            "delete": url("claim_delete", claim.code),
            "policy": url("policy_edit"),
        },
    }


@private
def claim_detail(request, code):
    claim = _claim(request, code)
    if request.method == "POST":
        action = ACTIONS.get(request.POST.get("do", ""))
        if action:
            try:
                action(request.user, claim, request.POST)
                if request.POST.get("do") == "status":
                    messages.success(request, _("Saved where it stands."))
            except services.NotFound as exc:
                raise Http404 from exc
            except services.ServiceError as exc:
                messages.error(request, str(exc))
        back = request.POST.get("back") == "clinic"
        return redirect("travel:claim_clinic" if back else "travel:claim_detail", claim.code)
    return render_page(request, "claims/Claim", _claim_props(request, claim), title=claim.title)


@private
@require_POST
def claim_upload(request, code):
    """Add documents to one line of the checklist. Kept exactly as they came."""
    claim = _claim(request, code)
    back = request.POST.get("back") == "clinic"
    done = redirect("travel:claim_clinic" if back else "travel:claim_detail", claim.code)
    uploads = request.FILES.getlist("files")
    if not uploads:
        messages.error(request, _("Choose a file to attach."))
        return done
    try:
        item = claims._item(claim, request.POST.get("id"))
        for upload in uploads:
            if upload.size > claims.MAX_FILE:
                raise claims.ClaimError(_("That file is over 10 MB. Try a smaller one."))
            claims.add_file(request.user, item, upload.name, upload.read())
    except services.NotFound as exc:
        raise Http404 from exc
    except services.ServiceError as exc:
        messages.error(request, str(exc))
        return done
    messages.success(request, _("Added. Now tick what it says."))
    return done


@private
@require_GET
def claim_file(request, code):
    """One document, for its owner only, checked on every open."""
    try:
        stored = claims.get_file(request.user, code)
        data = claims.read_file(stored)
    except (services.NotFound, FileNotFoundError, vault.Unreadable) as exc:
        raise Http404 from exc
    response = HttpResponse(data, content_type=stored.media_type)
    shown = stored.media_type in claims.SHOWN
    name = stored.name.encode("ascii", "ignore").decode().replace('"', "") or "document"
    response["Content-Disposition"] = f'{"inline" if shown else "attachment"}; filename="{name}"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Referrer-Policy"] = "no-referrer"
    return response


@private
@require_GET
def claim_clinic(request, code):
    """Before you leave the clinic: what to ask for, in large text, with the
    camera one tap away."""
    claim = _claim(request, code)
    sheet = claims.checklist(claim)
    template = claim_templates.get(claim.template)
    return render_page(
        request,
        "claims/Clinic",
        {
            "title": claim.title,
            "visits": sheet["visits"],
            "whole": sheet["whole"],
            "exclusions": str(template["exclusions"]),
            "desk": _(
                "For my insurance I need, before I leave: a medical report on your letterhead "
                "with my name, today's date, the doctor's name, signature and stamp, the reason "
                "for the visit, the date symptoms started, the final diagnosis and the "
                "treatment; an itemised invoice; and a receipt for what I paid. Thank you."
            ),
            "urls": {
                "back": url("claim_detail", claim.code),
                "self": url("claim_detail", claim.code),
                "upload": url("claim_upload", claim.code),
            },
        },
        title=_("Before you leave the clinic"),
    )


@private
@require_GET
def claim_export(request, code):
    claim = _claim(request, code)
    response = HttpResponse(claims.export_zip(request.user, claim), content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="claim.zip"'  # never the title
    response["Cache-Control"] = "private, no-store"
    return response


@private
@require_POST
def claim_delete(request, code):
    claim = _claim(request, code)
    claims.delete_claim(request.user, claim)
    messages.success(request, _("Deleted the claim and its files."))
    return redirect("travel:claims")


def _chosen(request, claim):
    """Which documents and what size the packet was asked with."""
    only = [int(pk) for pk in request.GET.getlist("only") if pk.isdigit()] or None
    limit = request.GET.get("limit", "")
    limit = int(limit) if limit.isdigit() and int(limit) in claim_packet.LIMITS else None
    return only, limit


@private
@require_GET
def claim_packet_page(request, code):
    """What would go in the packet, what is still missing, and its size."""
    claim = _claim(request, code)
    only, limit = _chosen(request, claim)
    sheet = claims.checklist(claim)
    documents = []
    rows = list(sheet["whole"])
    for visit in sheet["visits"]:
        rows += [{**i, "where": visit["provider"]} for i in visit["items"]]
        for payment in visit["payments"]:
            rows += [{**i, "where": visit["provider"]} for i in payment["items"]]
    for row in rows:
        if row["files"]:
            documents.append(
                {
                    "id": row["id"],
                    "label": ": ".join(filter(None, [row.get("where", ""), row["label"]])),
                    "files": len(row["files"]),
                    "chosen": only is None or row["id"] in only,
                }
            )
    built = None
    if request.GET.get("build"):
        parts = claim_packet.build(request.user, claim, only, limit)
        left_out = [
            {"name": e.file.name, "why": e.why}
            for e in claim_packet.entries(claim, only)
            if not e.pages
        ]
        query = request.GET.copy()
        query.pop("build", None)
        built = {
            "parts": [
                {
                    "size": len(part),
                    "url": url("claim_packet_file", claim.code, number)
                    + ("?" + query.urlencode() if query else ""),
                }
                for number, part in enumerate(parts, 1)
            ],
            "left_out": left_out,
            "zip": url("claim_originals", claim.code) + ("?" + query.urlencode() if query else ""),
        }
    return render_page(
        request,
        "claims/Packet",
        {
            "title": claim.title,
            "missing": sheet["missing"],
            "documents": documents,
            "limits": list(claim_packet.LIMITS),
            "limit": limit or 0,
            "built": built,
            "urls": {"back": url("claim_detail", claim.code), "self": request.path},
        },
        title=_("Packet"),
    )


@private
@require_GET
def claim_packet_file(request, code, number):
    claim = _claim(request, code)
    only, limit = _chosen(request, claim)
    parts = claim_packet.build(request.user, claim, only, limit)
    if not 1 <= number <= len(parts):
        raise Http404
    response = HttpResponse(parts[number - 1], content_type="application/pdf")
    name = "claim.pdf" if len(parts) == 1 else f"claim-part-{number}.pdf"  # never the title
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    response["Cache-Control"] = "private, no-store"
    return response


@private
@require_GET
def claim_originals(request, code):
    claim = _claim(request, code)
    only, _limit = _chosen(request, claim)
    data = claim_packet.originals(request.user, claim, only)
    response = HttpResponse(data, content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="originals.zip"'
    response["Cache-Control"] = "private, no-store"
    return response
