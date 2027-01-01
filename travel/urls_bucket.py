"""URLs for travel/views_bucket.py, added to travel/urls.py."""

from django.urls import path

from . import views_bucket as v
from . import views_lists as shared

urlpatterns = [
    path("someday/", v.bucket_list, name="bucket"),
    path("someday/map/", v.bucket_map, name="bucket_map"),
    path("someday/tags/", v.bucket_tags, name="bucket_tags"),
    path("someday/ask/", v.bucket_ask, name="bucket_ask"),
    path("someday/ask/<int:pk>/", v.bucket_ask_state, name="bucket_ask_state"),
    path("someday/lists/", shared.adventure_lists, name="adventure_lists"),
    path("someday/lists/join/<str:token>/", shared.adventure_list_join, name="adventure_list_join"),
    path("someday/lists/<str:code>/", shared.adventure_list, name="adventure_list"),
    path("someday/new/", v.adventure_create, name="adventure_create"),
    path("someday/join/<str:token>/", v.adventure_join, name="adventure_join"),
    path("someday/<str:code>/", v.adventure_detail, name="adventure_detail"),
    path("someday/<str:code>/edit/", v.adventure_edit, name="adventure_edit"),
    path("someday/<str:code>/delete/", v.adventure_delete, name="adventure_delete"),
]
