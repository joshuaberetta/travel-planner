"""One switch per feature. Accounts that exist keep the menu they have: every
switch on. Whoever has something in claims or on a handoff board stays
invited to it, and whoever runs the site is invited to both."""

from django.db import migrations, models
from django.db.models import Exists, OuterRef, Q

MENU = ("money", "bucket", "starred", "history", "lines", "where_next", "whats_on")


def keep_as_it_is(apps, schema_editor):
    """Only ever adds, so a second run changes nothing."""
    Profile = apps.get_model("travel", "Profile")
    owned = {
        name: Exists(apps.get_model("travel", name).objects.filter(owner=OuterRef("user_id")))
        for name in ("InsurancePolicy", "Claim", "Board")
    }
    claims = Q(claims_connector=True) | Q(user__is_superuser=True) | owned["InsurancePolicy"] | owned["Claim"]
    has_claims = set(Profile.objects.filter(claims).values_list("pk", flat=True))
    boards = Q(user__is_superuser=True) | owned["Board"]
    has_boards = set(Profile.objects.filter(boards).values_list("pk", flat=True))
    for profile in Profile.objects.only("menu", "invited").iterator():
        menu = {**dict.fromkeys(MENU, True), **(profile.menu or {})}
        invited = set(profile.invited or [])
        if profile.pk in has_claims:
            invited.add("claims")
        if profile.pk in has_boards:
            invited.add("boards")
        if (menu, sorted(invited)) != (profile.menu, profile.invited):
            Profile.objects.filter(pk=profile.pk).update(menu=menu, invited=sorted(invited))


class Migration(migrations.Migration):
    dependencies = [("travel", "0103_more_codes_unique")]

    operations = [
        migrations.AddField(
            "profile", "menu", models.JSONField(blank=True, default=dict, editable=False)
        ),
        migrations.AddField(
            "profile", "invited", models.JSONField(blank=True, default=list, editable=False)
        ),
        migrations.RunPython(keep_as_it_is, migrations.RunPython.noop),
    ]
