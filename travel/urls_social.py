"""URLs for travel/views_social.py, added to travel/urls.py."""

from django.urls import path

from . import views_social as v

urlpatterns = [
    path("been/together/", v.together, name="history_together"),
    path("been/friends/", v.friends, name="history_friends"),
    path("been/now/", v.right_now, name="history_now"),
    path("notes/<str:token>/", v.travel_notes_answer, name="travel_notes_answer"),
]
