from . import overlaps
from .models import Draft, Follow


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
    }
