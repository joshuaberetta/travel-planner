from django.contrib import admin
from django.urls import include, path

from travel.views import healthz

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    path("healthz", healthz, name="healthz"),
    path("", include("travel.urls")),
]
