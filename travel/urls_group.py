"""URLs for travel/views_group.py, added to travel/urls.py."""

from django.urls import path

from . import views_costs, views_detail, views_group

urlpatterns = [
    path("trips/join/<str:token>/", views_group.join, name="group_join"),
    path("trips/<str:code>/group/", views_group.group_trip, name="group_trip"),
    path("trips/<str:code>/group/start/", views_group.start, name="group_start"),
    path("trips/<str:code>/group/people/", views_group.group_people, name="group_people"),
    path("trips/<str:code>/group/me/", views_group.me, name="group_me"),
    path("trips/<str:code>/group/stops/<int:pk>/", views_detail.group_stop, name="group_stop"),
    path(
        "trips/<str:code>/group/stops/<int:pk>/edit/",
        views_group.stop_edit,
        name="group_stop_edit",
    ),
    path("trips/<str:code>/group/tasks/<int:pk>/", views_detail.group_task, name="group_task"),
    path(
        "trips/<str:code>/group/tasks/<int:pk>/edit/",
        views_group.task_edit,
        name="group_task_edit",
    ),
    path("money/pots/new/", views_costs.pot_new, name="pot_new"),
    path("trips/<str:code>/group/costs/", views_costs.group_costs, name="group_costs"),
    path(
        "trips/<str:code>/group/costs/export.<str:kind>",
        views_costs.group_costs_export,
        name="group_costs_export",
    ),
    path("trips/<str:code>/group/costs/<int:pk>/", views_detail.group_cost, name="group_cost"),
    path(
        "trips/<str:code>/group/costs/<int:pk>/edit/",
        views_costs.group_cost_edit,
        name="group_cost_edit",
    ),
    path(
        "trips/<str:code>/group/receipts/<int:pk>/",
        views_costs.group_receipt,
        name="group_receipt",
    ),
]
