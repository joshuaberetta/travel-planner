"""Request middleware."""

import sentry_sdk


class SentryUser:
    """Tag Sentry errors with the signed-in user's id (only the id: see
    config/sentry.py), so an error can be traced to an account when triaging.
    Does nothing when Sentry is off."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            sentry_sdk.set_user({"id": str(user.pk)})
        return self.get_response(request)
