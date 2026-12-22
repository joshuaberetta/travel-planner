"""Short random codes for links (travel.codes): add, fill, then make unique."""

from django.db import migrations, models

from travel.codes import new_code

MODELS = ("stay", "event", "trip", "booking", "expense")


def fill(apps, schema_editor):
    for name in MODELS:
        model = apps.get_model("travel", name)
        used = set()
        for obj in model.objects.filter(code__isnull=True).only("pk").iterator():
            code = new_code()
            while code in used:
                code = new_code()
            used.add(code)
            model.objects.filter(pk=obj.pk).update(code=code)


class Migration(migrations.Migration):
    dependencies = [("travel", "0022_place_city_from_settlement")]

    operations = [
        *[
            migrations.AddField(name, "code", models.CharField(max_length=8, null=True))
            for name in MODELS
        ],
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
