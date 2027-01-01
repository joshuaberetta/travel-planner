"""The tick that vaccinations and insurance claims are stored on.

Both can hold health data, which is kept on the person's explicit consent.
It is asked once for each of the two, with the first entry: a box on the
form, never ticked for them, and never ticked by an assistant they
connected. When it was given is kept. Deleting the last entry of a kind
withdraws it, so the next first entry asks again. Someone who had entries
before the tick came keeps them as they are, and is asked the next time
they add one.
"""

from django.utils.translation import gettext as _

from .models_vaccines import HealthConsent
from .pages import url
from .services import ServiceError

VACCINATIONS, CLAIMS = HealthConsent.Kind.VACCINATIONS, HealthConsent.Kind.CLAIMS
FIELD = "agree"  # the box's name in a form
NEW = {VACCINATIONS: "vaccine_new", CLAIMS: "claim_create"}


class Missing(ServiceError):
    """Nothing is stored: the person hasn't agreed to it yet."""


def needed(user, kind) -> bool:
    return not HealthConsent.objects.filter(user=user, kind=kind).exists()


def given(user, kind):
    """When they agreed, or None."""
    row = HealthConsent.objects.filter(user=user, kind=kind).first()
    return row.given_at if row else None


def ticked(data) -> bool:
    """Whether the box came ticked with a form."""
    return str(data.get(FIELD) or "").lower() in ("on", "true", "1", "yes")


def settle(user, kind, agreed: bool) -> None:
    """Before a new entry is stored: note the tick, or refuse without one."""
    if not needed(user, kind):
        return
    if not agreed:
        raise Missing(_("Tick the box to agree before you save. Nothing was stored."))
    HealthConsent.objects.get_or_create(user=user, kind=kind)


def by_the_person(user, kind) -> None:
    """Through a connected app: only the person can agree, on the site."""
    if needed(user, kind):
        raise Missing(
            "Nothing was saved. The user has not yet agreed to Vagemo storing these details, "
            "which can include health data, and an assistant cannot agree for them. Ask them to "
            f"add the first one themselves at {url(NEW[kind])} and tick the box there. After "
            "that, this tool saves as usual."
        )


def withdraw_if_none_left(user, kind, left: int) -> None:
    """Deleting them is how consent is withdrawn."""
    if not left:
        HealthConsent.objects.filter(user=user, kind=kind).delete()


def as_data(user) -> list[dict]:
    rows = HealthConsent.objects.filter(user=user).order_by("kind")
    return [{"for": r.kind, "given_at": r.given_at.isoformat()} for r in rows]


def props(user, kind) -> dict | None:
    """What a form needs to show the box, or None when it isn't asked."""
    return {"privacy": url("privacy")} if needed(user, kind) else None
