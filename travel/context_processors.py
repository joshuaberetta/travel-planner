from django.conf import settings

from . import billing, nav, overlaps
from .models import Draft, Finding, Follow


def site(request):
    user = getattr(request, "user", None)
    return {
        "site_name": settings.SITE_NAME,
        "contact_email": settings.CONTACT_EMAIL,
        "legal_operator": settings.LEGAL_OPERATOR or "the operator named on the contact page",
        "legal_reviewed": settings.LEGAL_REVIEWED,
        "signup_open": settings.SIGNUP_MODE == "open",
        "billing_enabled": billing.enabled(),
        "has_money": billing.has_feature(user, "money") if user else False,
        "agent_on": settings.AGENT_ENABLED,
    }


def navigation(request):
    """The sidebar and tabs, with counts of what's waiting."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    requests = Follow.objects.filter(followed=user, status=Follow.Status.REQUESTED).count()
    new_overlaps = overlaps.new_count(user)
    drafts = Draft.objects.filter(user=user, status=Draft.Status.PENDING).count()
    urgent = Finding.objects.filter(
        user=user, state=Finding.State.OPEN, urgency=Finding.Urgency.URGENT
    ).count()
    match = getattr(request, "resolver_match", None)
    current = match.url_name or "" if match and match.app_name == "travel" else ""
    badges = {
        "todo": (urgent, "Urgent"),
        "overlaps": (new_overlaps, "New overlaps"),
        "people": (requests, "Follow requests"),
        "drafts": (drafts, "Waiting for review"),
    }
    return {
        "new_overlaps_count": new_overlaps,
        "nav": nav.build(current, billing.has_feature(user, "money"), badges),
        "nav_page": current,
    }
