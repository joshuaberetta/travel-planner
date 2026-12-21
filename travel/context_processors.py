from django.conf import settings

from . import billing, overlaps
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


def follow_requests(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    return {
        "follow_requests_count": Follow.objects.filter(
            followed=user, status=Follow.Status.REQUESTED
        ).count()
    }


def overlap_badge(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    return {
        "new_overlaps_count": overlaps.new_count(user),
        "drafts_count": Draft.objects.filter(user=user, status=Draft.Status.PENDING).count(),
        "urgent_todo_count": Finding.objects.filter(
            user=user, state=Finding.State.OPEN, urgency=Finding.Urgency.URGENT
        ).count(),
    }
