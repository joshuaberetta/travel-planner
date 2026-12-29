"""Request middleware."""

import sentry_sdk
from django.conf import settings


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


class Headers:
    """What a page may load and do, said to the browser: a content security
    policy and a permissions policy on every answer that doesn't set its own.

    Scripts come from this site only (and Paddle's, when billing is on), so
    text a person or an outside agent wrote can never run as code even if it
    slipped through. Styles may be inline: React sets them on elements.
    CSP_MODE: "enforce" (the default), "report" (the browser only logs what it
    would have blocked) or "off".
    """

    PERMISSIONS = (
        "accelerometer=(), camera=(), geolocation=(self), gyroscope=(), magnetometer=(), "
        "microphone=(self), payment=(self), usb=(), browsing-topics=()"
    )

    def __init__(self, get_response):
        self.get_response = get_response
        self.mode = settings.CSP_MODE
        paddle = settings.BILLING_ENABLED
        dev = settings.VITE_DEV_SERVER  # the dev server's scripts and live reload
        ws = dev.replace("http", "ws", 1) if dev else ""
        parts = {
            "default-src": ["'self'"],
            "script-src": ["'self'", dev, "https://cdn.paddle.com" if paddle else ""],
            # Vite's dev server injects its styles and React's refresh inline.
            "script-src-elem": (
                ["'self'", "'unsafe-inline'", dev, "https://cdn.paddle.com" if paddle else ""]
                if dev
                else []
            ),
            "style-src": ["'self'", "'unsafe-inline'", "https://cdn.paddle.com" if paddle else ""],
            "img-src": ["'self'", "data:", "blob:", "https://*.paddle.com" if paddle else ""],
            "font-src": ["'self'", "data:"],
            "connect-src": ["'self'", dev, ws, "https://*.paddle.com" if paddle else ""],
            "frame-src": ["'self'", "https://*.paddle.com" if paddle else ""],
            "worker-src": ["'self'"],
            "manifest-src": ["'self'"],
            "object-src": ["'none'"],
            "base-uri": ["'self'"],
            "frame-ancestors": ["'none'"],
        }
        self.policy = "; ".join(
            f"{name} {' '.join(v for v in values if v)}" for name, values in parts.items() if values
        )

    def __call__(self, request):
        response = self.get_response(request)
        if self.mode != "off" and "Content-Security-Policy" not in response:
            policy = self.policy
            # Signing in to a connector ends by sending the browser to that
            # client's own address, which "form-action" would stop.
            if not request.path.startswith("/o/"):
                policy += "; form-action 'self'"
            name = "Content-Security-Policy"
            response[name if self.mode == "enforce" else name + "-Report-Only"] = policy
        response.setdefault("Permissions-Policy", self.PERMISSIONS)
        return response
