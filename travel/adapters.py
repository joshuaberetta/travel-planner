from allauth.account.adapter import DefaultAccountAdapter

from . import invites


class InviteOnlyAccountAdapter(DefaultAccountAdapter):
    """No open sign-up. Accounts are made by an admin, or by following a
    valid invite link (when SIGNUP_MODE is "invite"); see travel.invites."""

    def is_open_for_signup(self, request):
        return invites.from_session(request) is not None
