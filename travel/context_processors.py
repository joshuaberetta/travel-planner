from django.conf import settings
from django.utils.translation import gettext as _

from . import billing, notify
from .language import current


def site(request):
    """For the pages Django renders itself (templates/base.html)."""
    user = getattr(request, "user", None)
    return {
        # Each in its own language: Django's own list would translate "English".
        "language_names": settings.LANGUAGES,
        "site_name": settings.SITE_NAME,
        "contact_email": settings.CONTACT_EMAIL,
        "legal_operator": settings.LEGAL_OPERATOR or _("the operator named on the contact page"),
        "legal_reviewed": settings.LEGAL_REVIEWED,
        "signup_open": settings.SIGNUP_MODE == "open",
        "join_url": settings.HOME_URL and notify.home_url(current(), "#join"),
        "billing_enabled": billing.enabled(),
        "has_money": billing.has_feature(user, "money") if user else False,
        "agent_on": settings.AGENT_ENABLED,
    }
