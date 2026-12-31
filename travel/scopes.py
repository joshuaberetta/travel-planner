"""The connector's permissions (settings.OAUTH2_PROVIDER, SCOPES), those of the
parts of the app that only some people can open (travel/plug.py), and "office",
for people who run the site (travel/office.py).

One of the last two kinds is valid only while its owner is saying yes to it, on
the consent page. It is left out of the public list that an app reads before it
asks, and an app that asks for it by name is told what it would be told for any
unknown word."""

from oauth2_provider.scopes import SettingsScopes

from . import plug

OFFICE = "office"
OFFICE_ABOUT = "Run the site"


class Scopes(SettingsScopes):
    def get_all_scopes(self):
        return {**super().get_all_scopes(), **plug.all_scopes(), OFFICE: OFFICE_ABOUT}

    def get_available_scopes(self, application=None, request=None, *args, **kwargs):
        listed = super().get_available_scopes(application, request, *args, **kwargs)
        user = getattr(request, "user", None)
        return [*listed, *plug.scopes(user), *([OFFICE] if runs_the_site(user) else [])]


def runs_the_site(user) -> bool:
    from . import office

    return user is not None and office.allowed(user)
