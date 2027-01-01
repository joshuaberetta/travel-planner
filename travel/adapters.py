from allauth.account.adapter import DefaultAccountAdapter
from django.conf import settings
from django.urls import reverse

from . import bucket, follow_link, group, invites, lists, mail


class InviteOnlyAccountAdapter(DefaultAccountAdapter):
    """Who may sign up, by SIGNUP_MODE: anyone ("open"), only through a valid
    invite link ("invite"), or nobody: accounts made in the admin ("closed").
    See travel.invites."""

    def is_open_for_signup(self, request):
        if settings.SIGNUP_MODE == "open":
            return True
        if invites.from_session(request) is not None:
            return True
        # An invitation to a group trip lets its guest make an account too.
        # So does an adventure's invite link.
        # So do an adventure's invite link and someone's follow link.
        # So does a shared list's invite link, while it is on.
        return settings.SIGNUP_MODE == "invite" and (
            group.from_session(request) is not None
            or bucket.from_session(request) is not None
            or follow_link.from_session(request) is not None
            or lists.from_session(request) is not None
        )

    def _to_invitation(self, request):
        member = group.from_session(request)
        if member:
            return reverse("travel:group_join", args=[member.token])
        adventure = bucket.from_session(request)
        if adventure:
            return reverse("travel:adventure_join", args=[adventure.share_token])
        shared_list = lists.from_session(request)
        if shared_list:
            return reverse("travel:adventure_list_join", args=[shared_list.share_token])
        followed = follow_link.from_session(request)
        if followed:
            return reverse("travel:follow_join", args=[followed.profile.follow_token])
        return None

    def get_login_redirect_url(self, request):
        """Someone who opened a group trip's invitation and then signed in
        (or up) lands back on it, to accept."""
        return self._to_invitation(request) or super().get_login_redirect_url(request)

    def get_signup_redirect_url(self, request):
        return self._to_invitation(request) or super().get_signup_redirect_url(request)

    def render_mail(self, template_prefix, email, context, headers=None):
        """Account emails (confirm your address, reset your password) in the
        look of the rest."""
        return mail.with_html(super().render_mail(template_prefix, email, context, headers))
