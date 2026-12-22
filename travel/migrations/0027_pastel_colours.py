"""Softer colours for people. Anyone still on one of the old default colours
gets the new one of the same hue; a colour picked by hand stays."""

from django.db import migrations, models

SOFTER = {
    "#2563eb": "#6ea6f0",  # blue
    "#db2777": "#ee8db4",  # pink
    "#16a34a": "#6fcf9f",  # green
    "#9333ea": "#b295f0",  # purple
    "#ea580c": "#f2a0a0",  # orange, now coral
    "#0891b2": "#62c6dc",  # cyan
    "#ca8a04": "#dccb6a",  # amber, now yellow
    "#475569": "#93a4bf",  # slate
}


def recolour(apps, mapping):
    Person = apps.get_model("travel", "Person")
    for old, new in mapping.items():
        Person.objects.filter(colour__iexact=old).update(colour=new)


def soften(apps, schema_editor):
    recolour(apps, SOFTER)


def restore(apps, schema_editor):
    recolour(apps, {new: old for old, new in SOFTER.items()})


class Migration(migrations.Migration):
    dependencies = [("travel", "0026_newsletter_confirm")]

    operations = [
        migrations.AlterField(
            model_name="person",
            name="colour",
            field=models.CharField(default="#6ea6f0", max_length=7),
        ),
        migrations.RunPython(soften, restore),
    ]
