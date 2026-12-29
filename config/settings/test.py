"""Test runs: fast hashing, no outbound geocoding."""

import warnings

from .dev import *  # noqa: F403

# STATIC_ROOT does not exist before collectstatic; harmless in tests.
warnings.filterwarnings("ignore", message="No directory at", module="django.core.handlers.base")

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
GEOCODER_URL = "http://geocoder.invalid/api/"
GEOCODER_RETRY_PAUSE = 0
GEOAPIFY_API_KEY = ""
APPLE_WALLET_P12 = GOOGLE_WALLET_KEY = ""
GEOCODER_REVERSE_URL = "http://geocoder.invalid/reverse"
FX_RATES_URL = "http://rates.invalid"
FX_SECOND_URL = ""
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
MCP_ENABLED = True
OAUTH2_PROVIDER = {**OAUTH2_PROVIDER, "DCR_ENABLED": True}  # noqa: F405

import tempfile  # noqa: E402

MEDIA_ROOT = tempfile.mkdtemp(prefix="travel-test-media-")

TEST_RUNNER = "config.testing.Runner"
