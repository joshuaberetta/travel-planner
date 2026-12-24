"""URLs for travel/views_social.py, added to travel/urls.py."""

from django.urls import path

from . import views_social as v
from . import views_starred

urlpatterns = [
    path("been/together/", v.together, name="history_together"),
    path("been/friends/", v.friends, name="history_friends"),
    path("been/now/", v.right_now, name="history_now"),
    path("starred/", views_starred.starred_view, name="starred"),
    path("starred/list/<str:token>/", views_starred.shared_view, name="starred_shared"),
    path("notes/<str:token>/", v.travel_notes_answer, name="travel_notes_answer"),
]
