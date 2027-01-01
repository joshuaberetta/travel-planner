"""Insurance claims for the connector: the user's own, and only once they
have switched this on in the app (Profile.claims_connector, off by default).
Until then these tools are not listed and not callable.

Lists and checklists carry names and states, never a file's contents:
reading a file is its own call. Nothing here sends a claim to an insurer."""

import base64
import binascii

from django.db import transaction

from . import claim_packet, claim_templates, claims, health_consent, services
from .mcp import DATE, DRY_RUN, INVALID_PARAMS, RpcError, Tool, _int, _schema, _text
from .mcp_money import BUDGET
from .models import Expense
from .models_claims import Claim, ClaimFile, ClaimLog, ClaimVisit
from .pages import url
from .services import ServiceError

READ_LIMIT = 4 * 1024 * 1024  # a file sent back whole, as text, has to stay small


def _run(fn):
    try:
        return fn()
    except services.ServiceError as exc:
        raise RpcError(INVALID_PARAMS, str(exc)) from exc


def _claim(user, arguments) -> Claim:
    return _run(lambda: claims.get(user, _text(arguments, "claim")))


def _brief(claim: Claim) -> dict:
    by = claims.claim_by(claim)
    return {
        "claim": claim.code,
        "title": claim.title,
        "status": claim.status,
        "country": claim.country,
        "to_sort_out": len(claims.missing(claim)),
        "claim_by_earliest": by.isoformat() if by else None,
        "url": url("claim_detail", claim.code),
    }


def _item(row: dict, where: str = "") -> dict:
    return {
        "item_id": row["id"],
        "for": where,
        "document": row["label"],
        "state": row["state"],
        "problems": row["problems"] + row["prompts"],
        "date_on_document": row["date"] or None,
        "questions": {q["key"]: q["text"] for q in row["questions"]},
        "answers": {q["key"]: q["answer"] == "yes" for q in row["questions"] if q["answer"]},
        "files": [
            {"file_id": f["code"], "name": f["name"], "size": f["size"]} for f in row["files"]
        ],
    }


def _full(claim: Claim) -> dict:
    sheet = claims.checklist(claim)
    template = claim_templates.get(claim.template)
    documents = [_item(row) for row in sheet["whole"]]
    visits = []
    for visit in sheet["visits"]:
        documents += [_item(row, visit["provider"]) for row in visit["items"]]
        payments = []
        for payment in visit["payments"]:
            documents += [
                _item(row, f"{visit['provider']}, {payment['amount']} {payment['currency']}")
                for row in payment["items"]
            ]
            payments.append(
                {
                    "payment_id": payment["id"],
                    "amount": payment["amount"],
                    "currency": payment["currency"],
                }
            )
        visits.append(
            {
                "visit_id": visit["id"],
                "kind": visit["kind"],
                "provider": visit["provider"],
                "date": visit["iso"],
                "outside_every_period": visit["outside"],
                "payments": payments,
            }
        )
    return {
        **_brief(claim),
        # What the claim's progress could change on the expenses it is for.
        # Only an offer: put it to the user, then apply_claim_to_expenses.
        "expense_offers": [
            {
                "change": offer["kind"],
                "what": str(offer["text"]),
                "can_apply": offer["can_apply"],
                "expenses": [
                    {"expense_id": e["id"], "description": e["description"], "amount": e["amount"]}
                    for e in offer["expenses"]
                ],
            }
            for offer in claims.money_offers(claim)
        ],
        "reference": claim.reference,
        "accident": claim.accident,
        "hospital_stay": claim.hospital_stay,
        "reminders": claim.reminders,
        "checklist": {
            "insurer": str(template["name"]),
            "version": template["version"],
            "source": str(template["source"]),
            "checked": template["checked"].isoformat(),
        },
        "visits": visits,
        "documents": documents,
        "missing": sheet["missing"],
        "warnings": sheet["warnings"],
        "dates": [
            {"what": d["what"], "date": d["iso"], "note": d["note"]} for d in sheet["deadlines"]
        ],
        "claimed": sheet["claimed"],
        "log": [
            {"kind": entry.kind, "date": entry.date.isoformat(), "text": entry.text}
            for entry in claim.log.all()
        ],
        "note": "Vagemo can't say what the policy covers, and never sends a claim.",
    }


def _policy_dict(own) -> dict:
    return {
        "insurer": own.insurer,
        "plan": own.plan,
        "number": own.number,
        "claims_contact": own.contact,
        "renews_days": own.renews_days,
        "checklist": own.template,
        "periods": [
            {"start": p.start.isoformat(), "end": p.end.isoformat()} for p in own.periods.all()
        ],
        "notes": own.notes,
    }


def _list_policies(user, arguments, channel="mcp") -> dict:
    own = claims.policy(user)
    return {
        "policies": [_policy_dict(own)] if own else [],
        "checklists": [{"key": key, "name": name} for key, name in claim_templates.choices()],
    }


def _save_policy(user, arguments, channel="mcp") -> dict:
    own = claims.policy(user)
    data = {
        "template": arguments.get("checklist") or (own.template if own else ""),
        "insurer": arguments.get("insurer", own.insurer if own else ""),
        "plan": arguments.get("plan", own.plan if own else ""),
        "number": arguments.get("number", own.number if own else ""),
        "contact": arguments.get("claims_contact", own.contact if own else ""),
        "renews_days": arguments.get("renews_days", own.renews_days if own else ""),
        "notes": arguments.get("notes", own.notes if own else ""),
    }
    period = arguments.get("add_period")

    def run(dry):
        saved = claims.save_policy(user, data)
        if period:
            claims.add_period(
                user, period.get("start"), period.get("end") or "", period.get("count")
            )
        return {"saved": _policy_dict(saved), **({"dry_run": True} if dry else {})}

    if arguments.get("dry_run"):
        return services.preview(lambda: _run(lambda: run(True)))
    return _run(lambda: run(False))


def _list_claims(user, arguments, channel="mcp") -> dict:
    return {"claims": [_brief(claim) for claim in claims.mine(user)[:100]]}


def _get_claim(user, arguments, channel="mcp") -> dict:
    return _full(_claim(user, arguments))


def _save_claim(user, arguments, channel="mcp") -> dict:
    existing = _claim(user, arguments) if arguments.get("claim") else None
    if existing is None and not _text(arguments, "title"):
        raise RpcError(INVALID_PARAMS, "title is required for a new claim")
    if existing is None:
        _run(lambda: health_consent.by_the_person(user, health_consent.CLAIMS))
    keep = existing
    data = {
        "title": arguments.get("title") or (keep.title if keep else ""),
        "country": arguments.get("country", keep.country if keep else ""),
        "reference": arguments.get("reference", keep.reference if keep else ""),
        "accident": arguments.get("accident", keep.accident if keep else False),
        "hospital_stay": arguments.get("hospital_stay", keep.hospital_stay if keep else False),
    }
    if "reminders" in arguments:
        data |= {"reminders_shown": "1", "reminders": arguments["reminders"]}
    status = {
        key: arguments[key]
        for key in ("status", "reply_by", "refused_on", "paid", "refused", "currency", "appeals")
        if key in arguments
    }

    def run(dry):
        claim = claims.save_claim(user, data, existing)
        if status:
            claims.set_status(user, claim, {"status": claim.status, **status})
        if arguments.get("add_visit"):
            claims.add_visit(user, claim, arguments["add_visit"])
        if arguments.get("add_payment"):
            paid = dict(arguments["add_payment"])
            paid["visit"] = paid.pop("visit_id", None)
            claims.add_payment(user, claim, paid)
        return {**_full(claim), **({"dry_run": True} if dry else {})}

    if arguments.get("dry_run"):
        return services.preview(lambda: _run(lambda: run(True)))
    return _run(lambda: run(False))


def _missing(user, arguments, channel="mcp") -> dict:
    claim = _claim(user, arguments)
    sheet = claims.checklist(claim)
    return {
        "claim": claim.code,
        "missing": sheet["missing"],
        "warnings": sheet["warnings"],
        "dates": [
            {"what": d["what"], "date": d["iso"], "note": d["note"]} for d in sheet["deadlines"]
        ],
        "counts": sheet["counts"],
    }


def _add_document(user, arguments, channel="mcp") -> dict:
    claim = _claim(user, arguments)
    item = _run(lambda: claims._item(claim, _int(arguments, "item_id", required=True)))
    try:
        data = base64.b64decode(_text(arguments, "content_base64"), validate=True)
    except (binascii.Error, ValueError):
        raise RpcError(INVALID_PARAMS, "content_base64 is the file's bytes in base64") from None
    name = _text(arguments, "filename") or "document"
    if arguments.get("dry_run"):
        # Nothing is written, not even for a moment: only the checks are run.
        if len(data) > claims.MAX_FILE or not claims.sniff(data):
            raise RpcError(INVALID_PARAMS, "A PDF, JPEG, PNG, WebP or HEIC of up to 10 MB")
        return {"dry_run": True, "would": f"add “{name}” to item {item.pk}"}
    made = _run(lambda: claims.add_file(user, item, name, data))
    return {
        "added": {"file_id": made.code, "name": made.name, "size": made.size},
        "item_id": item.pk,
        "note": "Kept exactly as sent, and only the user can open it. Now check what it says.",
    }


def _check_document(user, arguments, channel="mcp") -> dict:
    claim = _claim(user, arguments)
    pk = _int(arguments, "item_id", required=True)
    item = _run(lambda: claims._item(claim, pk))
    given = arguments.get("answers") or {}
    if not isinstance(given, dict):
        raise RpcError(INVALID_PARAMS, "answers is an object of question key to true or false")
    answers = {
        key: {True: "yes", False: "no"}.get(item.answers.get(key), "") for key in item.answers
    }
    answers |= {key: "yes" if value else "no" for key, value in given.items()}
    if "date_on_document" in arguments:
        answers["document_date"] = arguments["date_on_document"] or ""

    def run(dry):
        if "skipped" in arguments:
            claims.skip_item(user, claim, pk, bool(arguments["skipped"]))
        claims.answer_item(user, claim, pk, answers)
        sheet = _full(claim)
        row = next((d for d in sheet["documents"] if d["item_id"] == pk), None)
        return {"document": row, "missing": sheet["missing"], **({"dry_run": True} if dry else {})}

    if arguments.get("dry_run"):
        return services.preview(lambda: _run(lambda: run(True)))
    return _run(lambda: run(False))


def _get_document(user, arguments, channel="mcp") -> dict:
    stored = _run(lambda: claims.get_file(user, _text(arguments, "file_id")))
    out = {
        "file_id": stored.code,
        "name": stored.name,
        "media_type": stored.media_type,
        "size": stored.size,
        "url": url("claim_file", stored.code),
    }
    if stored.size > READ_LIMIT:
        out["note"] = "Too large to send here: the user can open it at url, signed in."
        return out
    out["content_base64"] = base64.b64encode(claims.read_file(stored)).decode()
    return out


def _packet(user, arguments, channel="mcp") -> dict:
    claim = _claim(user, arguments)
    only = arguments.get("only_item_ids") or None
    limit = arguments.get("split_mb")
    if limit is not None and limit not in claim_packet.LIMITS:
        raise RpcError(INVALID_PARAMS, f"split_mb is one of {list(claim_packet.LIMITS)}")
    parts = claim_packet.build(user, claim, only, limit)
    query = "&".join(
        [f"only={int(pk)}" for pk in only or []] + ([f"limit={limit}"] if limit else [])
    )
    tail = f"?{query}" if query else ""
    return {
        "claim": claim.code,
        "parts": [
            {"part": n, "size": len(part), "url": url("claim_packet_file", claim.code, n) + tail}
            for n, part in enumerate(parts, 1)
        ],
        "originals_zip": url("claim_originals", claim.code) + tail,
        "not_in_the_pdf": [
            {"name": e.file.name, "why": e.why}
            for e in claim_packet.entries(claim, only)
            if not e.pages
        ],
        "still_missing": claims.missing(claim),
        "note": "The user downloads these signed in and sends them. Vagemo never submits a claim.",
    }


def _log(user, arguments, channel="mcp") -> dict:
    claim = _claim(user, arguments)
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": "add a line to the claim's log"}
    entry = _run(lambda: claims.add_log(user, claim, arguments))
    return {"logged": {"kind": entry.kind, "date": entry.date.isoformat(), "text": entry.text}}


def _delete_document(user, arguments, channel="mcp") -> dict:
    stored = _run(lambda: claims.get_file(user, _text(arguments, "file_id")))
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": f"delete “{stored.name}” for good"}
    name = stored.name
    claims.remove_file(user, stored.code)
    return {"deleted": name, "note": "Gone from the site at once. It can't be brought back."}


def _delete_claim(user, arguments, channel="mcp") -> dict:
    claim = _claim(user, arguments)
    files = ClaimFile.objects.filter(item__claim=claim).count()
    if arguments.get("dry_run"):
        return {"dry_run": True, "would": f"delete “{claim.title}”, its log and {files} files"}
    title = claim.title
    claims.delete_claim(user, claim)
    return {"deleted": title, "files": files, "note": "It can't be brought back."}


def _apply_to_expenses(user, arguments, channel="mcp") -> dict:
    claim = _claim(user, arguments)
    kind = _text(arguments, "change")
    dry = bool(arguments.get("dry_run"))
    with transaction.atomic():
        try:
            changed = claims.apply_money_offer(user, claim, kind, channel=channel)
        except ServiceError as exc:
            raise RpcError(INVALID_PARAMS, str(exc)) from exc
        out = {
            "dry_run": dry,
            "change": kind,
            "expenses": [
                {
                    "expense_id": e.pk,
                    "description": e.description,
                    "now": Expense.objects.get(pk=e.pk).get_claim_display() or "Not paid back",
                }
                for e in changed
            ],
        }
        if dry:
            transaction.set_rollback(True)
    return out


CLAIM = {"type": "string", "description": "A claim's code, from list_claims"}
ITEM = {"type": "integer", "description": "A document on the claim's checklist, from get_claim"}
FILE = {"type": "string", "description": "A file_id from get_claim"}
PRIVATE = (
    " Insurance claims are the user's alone and hold health-related details: don't repeat "
    "them outside this conversation."
)

TOOLS = [
    Tool(
        name="list_policies",
        title="The user's insurance policy",
        description="The user's travel insurance policy and its periods, and the insurer "
        "checklists Vagemo has." + PRIVATE,
        input_schema=_schema({}),
        scope=BUDGET,
        run=_list_policies,
        read_only=True,
    ),
    Tool(
        name="save_policy",
        title="Save the insurance policy",
        description="Add or change the user's one policy. add_period adds a period of cover "
        "(count adds several in a row for a policy that renews). dry_run previews." + PRIVATE,
        input_schema=_schema(
            {
                "insurer": {"type": "string"},
                "plan": {"type": "string"},
                "number": {"type": "string"},
                "claims_contact": {"type": "string"},
                "renews_days": {"type": "integer"},
                "checklist": {"type": "string", "enum": list(claim_templates.TEMPLATES)},
                "notes": {"type": "string"},
                "add_period": {
                    "type": "object",
                    "properties": {"start": DATE, "end": DATE, "count": {"type": "integer"}},
                    "required": ["start"],
                    "additionalProperties": False,
                },
                "dry_run": DRY_RUN,
            }
        ),
        scope=BUDGET,
        run=_save_policy,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="list_claims",
        title="Insurance claims",
        description="The user's insurance claims: status, how much is still to sort out "
        "and the earliest last day to claim." + PRIVATE,
        input_schema=_schema({}),
        scope=BUDGET,
        run=_list_claims,
        read_only=True,
    ),
    Tool(
        name="get_claim",
        title="One insurance claim",
        description="A claim's visits, payments, checklist and dates. Each document shows as "
        "missing, incomplete or complete with what is wrong. File names only: read a file "
        "with get_claim_document." + PRIVATE,
        input_schema=_schema({"claim": CLAIM}, ("claim",)),
        scope=BUDGET,
        run=_get_claim,
        read_only=True,
    ),
    Tool(
        name="save_claim",
        title="Add or change an insurance claim",
        description="Start a claim (title, in the user's words: never ask for or write the "
        "diagnosis) or change one. add_visit and add_payment add one each; status and its "
        "dates say where it stands. Never decide what is covered. dry_run previews. The first "
        "claim is stored only once the user has agreed on the site to health data being kept: "
        "if that is missing, the answer says where they do it." + PRIVATE,
        input_schema=_schema(
            {
                "claim": CLAIM,
                "title": {"type": "string"},
                "country": {"type": "string", "description": "Two letters"},
                "reference": {"type": "string", "description": "The insurer's own"},
                "accident": {"type": "boolean"},
                "hospital_stay": {"type": "boolean"},
                "reminders": {"type": "boolean"},
                "status": {"type": "string", "enum": list(Claim.Status.values)},
                "reply_by": DATE,
                "refused_on": DATE,
                "paid": {"type": "number"},
                "refused": {"type": "number"},
                "currency": {"type": "string"},
                "appeals": {"type": "integer"},
                "add_visit": {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string", "enum": list(ClaimVisit.Kind.values)},
                        "provider": {"type": "string"},
                        "date": DATE,
                        "tests": {"type": "boolean"},
                    },
                    "required": ["provider", "date"],
                    "additionalProperties": False,
                },
                "add_payment": {
                    "type": "object",
                    "properties": {
                        "visit_id": {"type": "integer"},
                        "amount": {"type": "number"},
                        "currency": {"type": "string"},
                        "paid_on": DATE,
                    },
                    "required": ["visit_id", "amount", "currency"],
                    "additionalProperties": False,
                },
                "dry_run": DRY_RUN,
            }
        ),
        scope=BUDGET,
        run=_save_claim,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="claim_missing",
        title="What a claim still needs",
        description="What still stands between a claim and sending it, in plain words, "
        "with its warnings and dates." + PRIVATE,
        input_schema=_schema({"claim": CLAIM}, ("claim",)),
        scope=BUDGET,
        run=_missing,
        read_only=True,
    ),
    Tool(
        name="add_claim_document",
        title="Add a document to a claim",
        description="Add a PDF or a picture to one line of a claim's checklist, bytes in "
        "base64. It is kept exactly as sent. dry_run only checks it." + PRIVATE,
        input_schema=_schema(
            {
                "claim": CLAIM,
                "item_id": ITEM,
                "filename": {"type": "string"},
                "content_base64": {"type": "string"},
                "dry_run": DRY_RUN,
            },
            ("claim", "item_id", "content_base64"),
        ),
        scope=BUDGET,
        run=_add_document,
        read_only=False,
    ),
    Tool(
        name="check_claim_document",
        title="Tick what a claim document says",
        description="Record yes or no for a document's questions (keys from get_claim), its "
        "date, or that it isn't needed. Only yes and no are kept: never what the document "
        "says. Tick only what the user confirmed or you read in the file." + PRIVATE,
        input_schema=_schema(
            {
                "claim": CLAIM,
                "item_id": ITEM,
                "answers": {"type": "object", "additionalProperties": {"type": "boolean"}},
                "date_on_document": DATE,
                "skipped": {"type": "boolean"},
                "dry_run": DRY_RUN,
            },
            ("claim", "item_id"),
        ),
        scope=BUDGET,
        run=_check_document,
        read_only=False,
        idempotent=True,
        destructive=True,
    ),
    Tool(
        name="get_claim_document",
        title="Read one claim document",
        description="One file of a claim, in base64. Ask the user before reading one: it "
        "is a medical or payment document." + PRIVATE,
        input_schema=_schema({"file_id": FILE}, ("file_id",)),
        scope=BUDGET,
        run=_get_document,
        read_only=True,
    ),
    Tool(
        name="build_claim_packet",
        title="Build a claim's packet",
        description="The packet to send the insurer: a cover, an index and every original in "
        "one PDF, with sizes and links the user opens signed in. only_item_ids makes a packet "
        "of just those; split_mb splits it for email. It is never sent for the user." + PRIVATE,
        input_schema=_schema(
            {
                "claim": CLAIM,
                "only_item_ids": {"type": "array", "items": {"type": "integer"}},
                "split_mb": {"type": "integer", "enum": list(claim_packet.LIMITS)},
            },
            ("claim",),
        ),
        scope=BUDGET,
        run=_packet,
        read_only=True,
    ),
    Tool(
        name="log_claim_message",
        title="Log an exchange with the insurer",
        description="Add a dated line to a claim's log: sent, asked for more, answered, a "
        "decision or a note. dry_run previews." + PRIVATE,
        input_schema=_schema(
            {
                "claim": CLAIM,
                "kind": {"type": "string", "enum": list(ClaimLog.Kind.values)},
                "date": DATE,
                "text": {"type": "string"},
                "dry_run": DRY_RUN,
            },
            ("claim", "kind"),
        ),
        scope=BUDGET,
        run=_log,
        read_only=False,
    ),
    Tool(
        name="apply_claim_to_expenses",
        title="Apply a claim's progress to its expenses",
        description="Do one of the expense_offers get_claim lists, for the expenses the "
        "claim is for: coming_back marks them as coming back from insurance (owed to the "
        "user, out of their spending); not_coming_back counts them as the user's own "
        "spending after a refusal; part_paid notes what the insurer paid on the one "
        "expense, the rest counting as their own spending. Nothing about the claim is "
        "written on the expense. Only when the user says so: put the offer to them first. "
        "dry_run previews." + PRIVATE,
        input_schema=_schema(
            {
                "claim": CLAIM,
                "change": {
                    "type": "string",
                    "enum": ["coming_back", "not_coming_back", "part_paid"],
                },
                "dry_run": DRY_RUN,
            },
            ("claim", "change"),
        ),
        scope=BUDGET,
        run=_apply_to_expenses,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="delete_claim_document",
        title="Delete a claim document",
        description="Delete one file of a claim for good. It can't be brought back: preview "
        "with dry_run and ask the user first.",
        input_schema=_schema({"file_id": FILE, "dry_run": DRY_RUN}, ("file_id",)),
        scope=BUDGET,
        run=_delete_document,
        read_only=False,
        destructive=True,
    ),
    Tool(
        name="delete_claim",
        title="Delete an insurance claim",
        description="Delete a claim, its log and every file of it for good. It can't be "
        "brought back: preview with dry_run and ask the user first.",
        input_schema=_schema({"claim": CLAIM, "dry_run": DRY_RUN}, ("claim",)),
        scope=BUDGET,
        run=_delete_claim,
        read_only=False,
        destructive=True,
    ),
]
NAMES = frozenset(tool.name for tool in TOOLS)
