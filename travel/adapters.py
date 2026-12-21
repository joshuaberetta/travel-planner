from allauth.account.adapter import DefaultAccountAdapter
from django.conf import settings

from . import invites


class InviteOnlyAccountAdapter(DefaultAccountAdapter):
    """Who may sign up, by SIGNUP_MODE: anyone ("open"), only through a valid
    invite link ("invite"), or nobody: accounts made in the admin ("closed").
    See travel.invites."""

    def is_open_for_signup(self, request):
        if settings.SIGNUP_MODE == "open":
            return True
        return invites.from_session(request) is not None
