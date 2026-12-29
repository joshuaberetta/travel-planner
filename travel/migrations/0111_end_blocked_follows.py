from django.db import migrations
from django.utils import timezone


def end_blocked_follows(apps, schema_editor):
    """Blocking someone now ends the follows between the two. This does the
    same for whoever was blocked before."""
    Block = apps.get_model("travel", "Block")
    Follow = apps.get_model("travel", "Follow")
    Overlap = apps.get_model("travel", "Overlap")
    AssistantChat = apps.get_model("travel", "AssistantChat")
    for a, b in Block.objects.values_list("blocker_id", "blocked_id"):
        pair = Follow.objects.filter(follower_id__in=[a, b], followed_id__in=[a, b])
        saw = list(pair.filter(status="approved").values_list("follower_id", flat=True))
        pair.delete()
        Overlap.objects.filter(viewer__in=[a, b], their_stay__person__user__in=[a, b]).delete()
        AssistantChat.objects.filter(user__in=saw).exclude(messages=[]).update(
            messages=[], tokens=0, cleared=timezone.now()
        )


class Migration(migrations.Migration):
    dependencies = [("travel", "0110_plain_conversations")]

    operations = [migrations.RunPython(end_blocked_follows, migrations.RunPython.noop)]
