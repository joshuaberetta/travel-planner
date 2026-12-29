from django.db import migrations, models


def erase(apps, schema_editor):
    """Deleting a message or clearing the conversation with the assistant now
    erases its words (assistant.delete_turn, assistant.clear). This does it for
    what people deleted before: only that sets `closed` or `hidden`. The dates
    and the costs stay."""
    deleted = apps.get_model("travel", "AssistantChat").objects.filter(closed=True)
    apps.get_model("travel", "AssistantTurn").objects.filter(
        models.Q(chat__in=deleted.values("pk")) | models.Q(hidden=True)
    ).update(asked="", reply="", context=[], pending=None, error="", used=[])
    deleted.update(title="", messages=[])


class Migration(migrations.Migration):
    dependencies = [("travel", "0113_one_conversation")]

    operations = [migrations.RunPython(erase, migrations.RunPython.noop)]
