from .models import Follow


def follow_requests(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}
    return {
        "follow_requests_count": Follow.objects.filter(
            followed=user, status=Follow.Status.REQUESTED
        ).count()
    }
