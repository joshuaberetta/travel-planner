import json

from django.db import migrations
from django.db.models import Q


def withdraw(apps, schema_editor):
    """Blocking someone now withdraws the invitations still open between the
    two, to group trips and pots, with what Vee wrote about them. This does
    the same for whoever was blocked before."""
    Block = apps.get_model("travel", "Block")
    TripMember = apps.get_model("travel", "TripMember")
    EmailAddress = apps.get_model("account", "EmailAddress")
    for a, b in Block.objects.values_list("blocker_id", "blocked_id"):
        for host, guest in ((a, b), (b, a)):
            known = EmailAddress.objects.filter(user=guest, verified=True)
            mine = [e.lower() for e in known.values_list("email", flat=True) if e]
            open_ones = TripMember.objects.filter(
                Q(invited_by=host) | Q(trip__owner=host),
                Q(user=guest) | Q(user__isnull=True, email__in=mine),
                status="invited",
            )
            for pk, token in list(open_ones.values_list("pk", "token")):
                _unsay(apps, guest, token)
                TripMember.objects.filter(pk=pk, status="invited").delete()


def _unsay(apps, user_id, token):
    """The message with this invitation's address goes, words and all."""
    AssistantChat = apps.get_model("travel", "AssistantChat")
    AssistantTurn = apps.get_model("travel", "AssistantTurn")
    turns = AssistantTurn.objects.filter(chat__user=user_id, notice=True, hidden=False)
    for turn in turns:
        links = (turn.extras or {}).get("links", [])
        if not any(token in row.get("url", "") for row in links):
            continue
        chat = AssistantChat.objects.get(pk=turn.chat_id)
        words = json.dumps(turn.reply, ensure_ascii=False)
        kept, skip = [], False
        for message in chat.messages:
            if skip:  # the answer that goes with it
                skip = False
                continue
            skip = isinstance(message.get("content"), str) and words in message["content"]
            if not skip:
                kept.append(message)
        AssistantChat.objects.filter(pk=chat.pk).update(messages=kept)
        AssistantTurn.objects.filter(pk=turn.pk).update(hidden=True, reply="", extras=None)


class Migration(migrations.Migration):
    dependencies = [
        ("travel", "0118_vee_writes_first"),
        ("account", "0002_email_max_length"),
    ]

    operations = [migrations.RunPython(withdraw, migrations.RunPython.noop)]
