from allauth.account.adapter import DefaultAccountAdapter


class InviteOnlyAccountAdapter(DefaultAccountAdapter):
    """No open sign-up. Accounts are made by an admin (or, in Phase 2, by
    invitation)."""

    def is_open_for_signup(self, request):
        return False
