from django.apps import AppConfig


class TravelConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "travel"

    def ready(self):
        from . import assistant_memory, held_visas, signals, vaccines  # noqa: F401

        vaccines.register()
        held_visas.register()
