"""The connector's permissions (settings.OAUTH2_PROVIDER, SCOPES), and those of
the parts of the app that only some people can open (travel/plug.py).

One of the second kind is valid only while its owner is saying yes to it, on
the consent page. It is left out of the public list that an app reads before it
asks, and an app that asks for it by name is told what it would be told for any
unknown word."""

from oauth2_provider.scopes import SettingsScopes

from . import plug


class Scopes(SettingsScopes):
    def get_all_scopes(self):
        return {**super().get_all_scopes(), **plug.all_scopes()}

    def get_available_scopes(self, application=None, request=None, *args, **kwargs):
        listed = super().get_available_scopes(application, request, *args, **kwargs)
        return [*listed, *plug.scopes(getattr(request, "user", None))]
