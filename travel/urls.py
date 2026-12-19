from django.urls import path

from . import views

app_name = "travel"

urlpatterns = [
    path("", views.timeline, name="timeline"),
    path("map/", views.map_view, name="map"),
    path("stays/", views.stay_list, name="stay_list"),
    path("stays/new/", views.stay_create, name="stay_create"),
    path("stays/<int:pk>/", views.stay_detail, name="stay_detail"),
    path("stays/<int:pk>/edit/", views.stay_edit, name="stay_edit"),
    path("stays/<int:pk>/delete/", views.stay_delete, name="stay_delete"),
    path("events/new/", views.event_create, name="event_create"),
    path("events/<int:pk>/edit/", views.event_edit, name="event_edit"),
    path("events/<int:pk>/delete/", views.event_delete, name="event_delete"),
    path("places/search/", views.place_search, name="place_search"),
    path("profile/", views.profile, name="profile"),
    path("data.json", views.data_json, name="data_json"),
]
