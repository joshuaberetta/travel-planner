from django.db import migrations
from django.utils import timezone


def shares_to_follows(apps, schema_editor):
    """Each Share (owner lets viewer see) becomes an approved Follow
    (viewer follows owner) at Details level, which matches what Share showed."""
    Share = apps.get_model("travel", "Share")
    Follow = apps.get_model("travel", "Follow")
    now = timezone.now()
    for share in Share.objects.all():
        Follow.objects.get_or_create(
            follower_id=share.viewer_id,
            followed_id=share.owner_id,
            defaults={"status": "approved", "level": "details", "approved_at": now},
        )


def follows_to_shares(apps, schema_editor):
    Share = apps.get_model("travel", "Share")
    Follow = apps.get_model("travel", "Follow")
    for follow in Follow.objects.filter(status="approved"):
        Share.objects.get_or_create(owner_id=follow.followed_id, viewer_id=follow.follower_id)


class Migration(migrations.Migration):
    dependencies = [("travel", "0003_follow")]
    operations = [migrations.RunPython(shares_to_follows, follows_to_shares)]
