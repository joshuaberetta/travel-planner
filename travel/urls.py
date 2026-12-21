from django.urls import path

from . import views, views_drafts, views_known, views_overlaps, views_people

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
    path("calendar/<str:token>.ics", views.calendar_feed, name="calendar_feed"),
    path("profile/calendar/", views.calendar_settings, name="calendar_settings"),
    path("drafts/", views_drafts.draft_list, name="drafts"),
    path("drafts/<int:pk>/confirm/", views_drafts.draft_confirm, name="draft_confirm"),
    path("drafts/<int:pk>/discard/", views_drafts.draft_discard, name="draft_discard"),
    path("profile/apps/<int:pk>/disconnect/", views.app_disconnect, name="app_disconnect"),
    path("overlaps/", views_overlaps.overlap_list, name="overlaps"),
    path(
        "notifications/unsubscribe/<str:token>/",
        views_overlaps.unsubscribe,
        name="unsubscribe",
    ),
    path("people/", views_people.people, name="people"),
    path("people/follow/", views_people.follow_request, name="follow_request"),
    path("people/follow-back/<int:user_id>/", views_people.follow_back, name="follow_back"),
    path("people/follows/<int:pk>/approve/", views_people.follow_approve, name="follow_approve"),
    path("people/follows/<int:pk>/level/", views_people.follow_set_level, name="follow_set_level"),
    path("people/invites/<int:pk>/cancel/", views_people.invite_cancel, name="invite_cancel"),
    path("invite/<str:token>/", views_people.invite_accept, name="invite_accept"),
    path("people/<int:person_pk>/known/", views_known.known_edit, name="known_edit"),
    path(
        "people/known-places/<int:pk>/delete/",
        views_known.known_place_delete,
        name="known_place_delete",
    ),
    path(
        "stays/<int:stay_pk>/reach-out/<int:known_pk>/",
        views_known.reach_out_action,
        name="reach_out_action",
    ),
    path("people/contacts/new/", views_people.contact_create, name="contact_create"),
    path("people/contacts/<int:pk>/edit/", views_people.contact_edit, name="contact_edit"),
    path("people/contacts/<int:pk>/delete/", views_people.contact_delete, name="contact_delete"),
    path("people/follows/<int:pk>/remove/", views_people.follow_remove, name="follow_remove"),
    path("data.json", views.data_json, name="data_json"),
]
