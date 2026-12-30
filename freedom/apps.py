from django.apps import AppConfig
from django.core import checks


class FreedomConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "freedom"

    def ready(self):
        from django.utils.translation import gettext_lazy as _l

        from travel import plug

        from . import seal, worth

        def tools():
            from .tools import TOOLS

            return TOOLS

        plug.add(
            plug.Part(
                key="freedom",
                about="Net worth and freedom goal",
                label=_l("Net worth"),
                icon="shield",
                app="freedom",
                home="worth",
                urls="freedom.urls",
                ready=seal.is_on,
                export=worth.export_for,
                scope="private_money",
                scope_label=_l("See and change your net worth and freedom goal"),
                tools=tools,
                vee=(
                    "This traveller has a private page, [Net worth](/worth/). You can't see it "
                    "or anything on it. If they ask about their net worth or their goal for "
                    "financial freedom, say so in one line with that link, never guess a figure, "
                    "and don't offer to note one down anywhere else."
                ),
            )
        )


@checks.register()
def a_key_that_is_no_key(app_configs, **kwargs):
    """Said at every start: with a mistyped key the feature is just off."""
    from django.conf import settings

    from . import seal

    if getattr(settings, "PRIVATE_MONEY_KEY", "") and not seal.is_on():
        return [
            checks.Warning(
                "PRIVATE_MONEY_KEY is not a valid key, so net worth stays off.",
                hint="docs/DEPLOY.md, 'Net worth', says how to make one.",
                id="freedom.W001",
            )
        ]
    return []
