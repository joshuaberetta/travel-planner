from django.contrib import admin
from django.urls import include, path
from oauth2_provider import urls as oauth_urls

from travel import assets, plug
from travel.mcp_auth import Consent
from travel.views import client_error, healthz
from travel.views_mcp import endpoint as mcp_endpoint

# OAuth for the Claude connector: authorize, token, revoke and client
# registration under /o/, and the discovery documents at the site root,
# where RFC 8414 and RFC 9728 put them. One namespace, as the toolkit expects.
_OAUTH_VIEWS = {"token", "revoke-token", "dcr-register", "dcr-register-management"}
oauth_patterns = [
    *oauth_urls.metadata_urlpatterns,
    path(
        "o/",
        include(
            [
                path("authorize/", Consent.as_view(), name="authorize"),
                *(
                    p
                    for p in oauth_urls.base_urlpatterns + oauth_urls.dcr_urlpatterns
                    if p.name in _OAUTH_VIEWS
                ),
            ]
        ),
    ),
]

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    path("static/app/assets/<str:name>", assets.other_build),
    path("healthz", healthz, name="healthz"),
    path("client-error/", client_error, name="client_error"),
    path("mcp", mcp_endpoint, name="mcp"),
    path("", include((oauth_patterns, "oauth2_provider"))),
    path("", include("travel.urls")),
    *plug.urlpatterns(),
]
