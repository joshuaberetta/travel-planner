"""URLs for travel/views_history.py, added to travel/urls.py."""

from django.urls import path

from . import views_history as v

urlpatterns = [
    path("been/", v.history, name="history"),
    path("been/leaderboard/", v.leaderboard, name="leaderboard"),
    path("been/with/<str:username>/", v.history_compare, name="history_compare"),
]
