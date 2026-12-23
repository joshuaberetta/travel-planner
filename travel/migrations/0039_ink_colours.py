"""Map-ink colours for people, to go with the paper look. Anyone still on one
of the pastel default colours gets the ink of the same hue; a colour picked by
hand stays."""

from django.db import migrations, models

INKS = {
    "#6ea6f0": "#4f7fa8",  # blue
    "#ee8db4": "#c26a7e",  # pink, now rose
    "#6fcf9f": "#5f9469",  # green
    "#b295f0": "#8566a8",  # purple
    "#f2a0a0": "#cf7a4d",  # coral, now terracotta
    "#62c6dc": "#3f9aa3",  # cyan, now teal
    "#dccb6a": "#c2a23a",  # yellow, now ochre
    "#93a4bf": "#7d7767",  # slate, now graphite
}


def recolour(apps, mapping):
    Person = apps.get_model("travel", "Person")
    for old, new in mapping.items():
        Person.objects.filter(colour__iexact=old).update(colour=new)


def ink(apps, schema_editor):
    recolour(apps, INKS)


def restore(apps, schema_editor):
    recolour(apps, {new: old for old, new in INKS.items()})


class Migration(migrations.Migration):
    dependencies = [("travel", "0038_agent_limits_and_bucket_research")]

    operations = [
        migrations.AlterField(
            model_name="person",
            name="colour",
            field=models.CharField(default="#4f7fa8", max_length=7),
        ),
        migrations.RunPython(ink, restore),
    ]
