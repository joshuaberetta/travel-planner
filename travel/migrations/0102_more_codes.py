"""Short random codes for people, to-dos and money lent (travel.codes), so
their own pages have links that can't be guessed: add and fill. The next
migration makes them unique."""

from django.db import migrations, models

from travel.codes import new_code

MODELS = ("person", "finding", "loan")


def fill(apps, schema_editor):
    for name in MODELS:
        model = apps.get_model("travel", name)
        used = set()
        for pk in model.objects.filter(code__isnull=True).values_list("pk", flat=True):
            code = new_code()
            while code in used:
                code = new_code()
            used.add(code)
            model.objects.filter(pk=pk).update(code=code)


class Migration(migrations.Migration):
    dependencies = [("travel", "0101_person_left")]

    operations = [
        *[
            migrations.AddField(name, "code", models.CharField(max_length=8, null=True))
            for name in MODELS
        ],
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
