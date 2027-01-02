"""URLs for travel/views_decide.py, added to travel/urls.py."""

from django.urls import path

from . import views_decide as v
from . import views_seasons, views_whatson

D = "decide/<slug:code>/"
OPT = D + "options/<int:pk>/"

urlpatterns = [
    path("lines/", v.lines, name="lines"),
    path("ideas/", views_seasons.ideas, name="ideas"),
    path("whats-on/", views_whatson.whats_on, name="whats_on"),
    path("go/<slug:kind>/<slug:code>/", views_whatson.go, name="go"),
    path("office/", views_whatson.office_view, name="office"),
    path("office/joining/", views_whatson.office_joining, name="office_joining"),
    path("test/in/<str:token>/", views_whatson.test_sign_in, name="test_sign_in"),
    path("business/", views_whatson.business, name="business"),
    path("business/demand/", views_whatson.demand, name="demand"),
    path("provider/", views_whatson.provider, name="provider"),
    path("whats-on/<int:pk>/open/", views_whatson.whats_on_open, name="whats_on_open"),
    path("whats-on/add/", views_whatson.whats_on_add, name="whats_on_add"),
    path("decide/", v.decisions, name="decisions"),
    path("decide/new/", v.decision_create, name="decision_create"),
    path(D, v.decision_detail, name="decision_detail"),
    path(D + "edit/", v.decision_edit, name="decision_edit"),
    path(D + "delete/", v.decision_delete, name="decision_delete"),
    path(D + "compare/", v.decision_compare, name="decision_compare"),
    path(D + "together/", v.decision_together, name="decision_together"),
    path(D + "with-you/", v.decision_shared_do, name="decision_shared_do"),
    path(D + "history/", v.decision_history, name="decision_history"),
    path(D + "history/<int:number>/", v.decision_version, name="decision_version"),
    path(D + "history/<int:number>/restore/", v.version_restore, name="decision_restore"),
    path(D + "research/", v.decision_research, name="decision_research"),
    path(D + "do/<slug:action>/", v.decision_action, name="decision_action"),
    path(D + "options/new/", v.option_create, name="option_create"),
    path(OPT + "edit/", v.option_edit, name="option_edit"),
    path(OPT + "rate/", v.rating_save, name="option_rate"),
    path(OPT + "stops/add/", v.stop_add, name="option_stop_add"),
    path(OPT + "stops/<int:stop>/<slug:action>/", v.stop_action, name="option_stop_action"),
    path(OPT + "<slug:action>/", v.option_action, name="option_action"),
    path("priorities/add/", v.priority_add, name="priority_add"),
    path("priorities/<int:pk>/<slug:action>/", v.priority_action, name="priority_action"),
]
