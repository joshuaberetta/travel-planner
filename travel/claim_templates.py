"""What each insurer wants with a claim, as data: another insurer is another
entry here, not more code.

Each template says where it came from and when it was last read against that
source. Nothing here decides whether something is covered."""

import datetime as dt

from django.utils.translation import gettext_lazy as _l

# Who a document belongs to.
CLAIM, VISIT, PAYMENT = "claim", "visit", "payment"

# Where a question comes from: the policy wording, what claims staff ask for,
# or our own advice.
POLICY, STAFF, ADVICE = "policy", "staff", "advice"


def q(key, text, problem, source=STAFF):
    return {"key": key, "text": text, "problem": problem, "source": source}


REPORT = {
    "kind": "report",
    "label": _l("Medical report"),
    "scope": VISIT,
    "when": "treated",
    "dated": True,
    "questions": [
        q(
            "letterhead",
            _l("It is on the clinic's letterhead"),
            _l("The report isn't on the clinic's letterhead."),
        ),
        q("patient", _l("It gives your name"), _l("The report doesn't give your name.")),
        q(
            "date",
            _l("It gives the date of the visit"),
            _l("The report doesn't give the date of the visit."),
        ),
        q(
            "doctor",
            _l("It names the treating doctor"),
            _l("The report doesn't name the treating doctor."),
        ),
        q(
            "signed",
            _l("The doctor signed and stamped it"),
            _l("The report isn't signed and stamped by the doctor."),
            ADVICE,
        ),
        q(
            "reason",
            _l("It gives the reason for the visit"),
            _l("The report doesn't give the reason for the visit."),
        ),
        q(
            "onset",
            _l("It gives the date symptoms started"),
            _l("The report doesn't give the date symptoms started."),
            POLICY,
        ),
        q(
            "final",
            _l("It states a final diagnosis, not a suspected one"),
            _l("The report doesn't state a final diagnosis."),
            POLICY,
        ),
        q(
            "treatment",
            _l("It says what treatment was given"),
            _l("The report doesn't say what treatment was given."),
        ),
    ],
}
INVOICE = {
    "kind": "invoice",
    "label": _l("Itemised invoice"),
    "scope": PAYMENT,
    "when": "always",
    "questions": [
        q(
            "items",
            _l("Each service has its date and price"),
            _l("The invoice doesn't list each service with its date and price."),
        ),
        q(
            "total",
            _l("The total matches what you paid"),
            _l("The invoice total doesn't match what you paid."),
        ),
    ],
}
PROOF = {
    "kind": "proof",
    "label": _l("Proof of payment"),
    "scope": PAYMENT,
    "when": "always",
    "hint": _l("A card slip or a bank app screenshot. It is never an invoice."),
    "questions": [
        q(
            "matches",
            _l("The amount, date and payee match the invoice"),
            _l("The proof of payment doesn't match the invoice's amount, date and payee."),
        ),
    ],
}
PRESCRIPTION = {
    "kind": "prescription",
    "label": _l("Prescription"),
    "scope": VISIT,
    "when": "pharmacy",
    "questions": [
        q(
            "medicines",
            _l("It names each medicine you bought"),
            _l("The prescription doesn't name each medicine."),
        ),
    ],
}
RESULTS = {
    "kind": "results",
    "label": _l("Test results"),
    "scope": VISIT,
    "when": "tests",
    "dated": True,
    "questions": [
        q(
            "each",
            _l("There is a result for each test on the invoice"),
            _l("A test on the invoice has no result."),
        ),
    ],
}
POLICE = {
    "kind": "police",
    "label": _l("Police report"),
    "scope": CLAIM,
    "when": "accident",
    "hint": _l("Only if one exists. Skip it otherwise."),
    "questions": [],
}

EXCLUSIONS = _l(
    "Was this a check-up, a vaccination or a certificate? Many travel policies don't cover "
    "those. Read your policy before you collect anything: Vagemo can't tell you what is covered."
)

TEMPLATES = {
    "safetywing-essential": {
        "name": _l("SafetyWing Nomad Insurance Essential"),
        "insurer": "SafetyWing",
        "plan": "Nomad Insurance Essential",
        "version": "NI4.0.1E",
        "source": _l("Policy wording NI4.0.1E (May 2026) and what its claims staff ask for"),
        "checked": dt.date(2026, 12, 27),
        "claim_within_days": 60,  # after the insurance period ends
        "appeal_within_days": 180,
        "appeals": 2,
        "notes": [
            _l("Originals are accepted untranslated if they can be read."),
            _l("There is no excess."),
        ],
        "exclusions": EXCLUSIONS,
        "documents": [REPORT, INVOICE, PROOF, PRESCRIPTION, RESULTS, POLICE],
    },
    "general": {
        "name": _l("Another insurer"),
        "insurer": "",
        "plan": "",
        "version": "1",
        "source": _l("What travel insurers commonly ask for. Check your own policy."),
        "checked": dt.date(2026, 12, 27),
        "claim_within_days": None,
        "appeal_within_days": None,
        "appeals": None,
        "notes": [],
        "exclusions": EXCLUSIONS,
        "documents": [REPORT, INVOICE, PROOF, PRESCRIPTION, RESULTS, POLICE],
    },
}
DEFAULT = "general"


def get(key: str) -> dict:
    return TEMPLATES.get(key) or TEMPLATES[DEFAULT]


def document(template: dict, kind: str) -> dict | None:
    return next((d for d in template["documents"] if d["kind"] == kind), None)


def choices() -> list[tuple[str, str]]:
    return [(key, str(t["name"])) for key, t in TEMPLATES.items()]
