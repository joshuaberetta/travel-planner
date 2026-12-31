"""Pages of a sealed record that only its owner reads (travel/sealing.py)."""

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import Http404


def private(part, locked):
    """For a view: signed in, with a key that fits, and kept by no browser or
    proxy. `part` is the module with is_on() and readable(); while it is off the
    address doesn't exist. `locked(request)` answers when the key doesn't fit."""

    def decorate(view):
        @wraps(view)
        def inner(request, *args, **kwargs):
            # An error is emailed to whoever runs the site, with what was posted. Not this.
            request.sensitive_post_parameters = "__ALL__"
            response = view(request, *args, **kwargs) if part.readable() else locked(request)
            response["Cache-Control"] = "private, no-store"
            return response

        signed_in = login_required(inner)

        @wraps(view)
        def outer(request, *args, **kwargs):
            if not part.is_on():
                raise Http404
            return signed_in(request, *args, **kwargs)

        return outer

    return decorate
