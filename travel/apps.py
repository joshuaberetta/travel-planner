from django.apps import AppConfig


class TravelConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "travel"

    def ready(self):
        from . import assistant_memory, signals  # noqa: F401
