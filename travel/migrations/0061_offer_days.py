from django.db import migrations, models


def days_from_what_is_known(apps, schema_editor):
    """An offer was asked no later than the day it was written down. When it
    last answered was never recorded (the old column held the time of the
    last save), so that is left empty rather than guessed."""
    Offer = apps.get_model("travel", "Offer")
    for offer in Offer.objects.all():
        offer.asked_on = offer.created.date()
        offer.save(update_fields=["asked_on"])


class Migration(migrations.Migration):
    dependencies = [("travel", "0060_board_offers")]

    operations = [
        migrations.AddField(
            model_name="offer", name="asked_on", field=models.DateField(null=True)
        ),
        migrations.AddField(
            model_name="offer",
            name="last_heard",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.RunPython(days_from_what_is_known, migrations.RunPython.noop),
        migrations.AlterField(model_name="offer", name="asked_on", field=models.DateField()),
        migrations.RemoveField(model_name="offer", name="last_contact"),
    ]
