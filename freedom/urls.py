from django.urls import path

from . import views

app_name = "freedom"


def _both(route: str, view, name: str) -> list:
    """With and without the last slash. Otherwise Django would send /worth on to
    /worth/ for anyone, which it does only for addresses that exist."""
    return [path(route + "/", view, name=name), path(route, view)]


urlpatterns = [
    *_both("worth", views.worth_page, "worth"),
    *_both("worth/account", views.account, "account"),
    *_both("worth/goal", views.goal_page, "goal"),
    *_both("worth/import", views.import_page, "import"),
    *_both("worth/check", views.check, "check"),
    *_both("worth/check/<slug:code>", views.check, "check_edit"),
]
