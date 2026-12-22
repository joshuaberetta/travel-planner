from django.db import migrations, models

FIELD = models.CharField(
    editable=False, help_text="Short random id used in links.", max_length=8, unique=True
)


class Migration(migrations.Migration):
    dependencies = [("travel", "0023_codes")]

    operations = [
        migrations.AlterField(name, "code", FIELD)
        for name in ("stay", "event", "trip", "booking", "expense")
    ]
