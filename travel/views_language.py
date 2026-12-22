"""Switching language, from the app's menu or a page's footer."""

from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import agent_rules
from .language import known, remember


@require_POST
def choose(request):
    target = request.POST.get("next") or ""
    if not url_has_allowed_host_and_scheme(
        target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        target = "/"
    response = redirect(_without_lang(target))
    code = known(request.POST.get("language"))
    if not code:
        return response
    if request.user.is_authenticated:
        profile = request.user.profile
        if profile.language != code:
            profile.language = code
            profile.save(update_fields=["language"])
            agent_rules.sync(request.user)  # the to-do list's own findings, reworded
    return remember(response, code)


def _without_lang(target: str) -> str:
    """The page to go back to, less a ?lang= that would undo the choice."""
    path, _mark, query = target.partition("?")
    rest = "&".join(part for part in query.split("&") if part and not part.startswith("lang="))
    return f"{path}?{rest}" if rest else path
