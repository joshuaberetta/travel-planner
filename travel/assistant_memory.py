"""What stays of other people's plans once they show less: nothing in a
conversation with the assistant, and no overlap noted before.

A conversation keeps the person's questions and the answers they read, never
what the tools returned (assistant._answer). And when what someone lets
another see goes down, `forget` empties what the other's conversations
remember, so nothing hidden since can come back in a later answer. The page
keeps the answers already read.

`forget` is called from here alone, by signals, so every way in (the pages,
the connector, a cascade when something is deleted) counts.
"""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver
from django.utils import timezone

from . import access, overlaps, vee
from .models import (
    AssistantChat,
    AssistantTurn,
    Audience,
    ChatFile,
    DecisionShare,
    EditedTogether,
    Event,
    Follow,
    Person,
    Profile,
    ShareOverride,
    Stay,
    Visibility,
)
from .models_bucket import Adventure, AdventureInterest
from .models_group import Block, TripMember

APPROVED = Follow.Status.APPROVED
# What a message of only a file is to the model: it can't be empty.
SENT = "(The traveller sent a file, without words.)"
TOLD = 6  # exchanges a new stretch of the conversation is told of


def forget(user_ids, quiet=False) -> None:
    """These people see less than before. Empty the memory of their
    conversations: the next answer says so (assistant._answer) where something
    was asked before, and one being written now isn't kept either. And work
    their overlaps out again. `quiet` after a block, which nobody is told of."""
    user_ids = [pk for pk in set(user_ids) if pk]
    if not user_ids:
        return
    transaction.on_commit(lambda: _overlaps_again(user_ids))
    vee.take_back(user_ids)
    spoken = AssistantTurn.objects.filter(
        chat__user__in=user_ids,
        status__in=[AssistantTurn.Status.DONE, AssistantTurn.Status.WORKING],
    )
    chats = AssistantChat.objects.filter(closed=False)
    chats.filter(pk__in=spoken.values("chat_id")).update(messages=[], tokens=0)
    if not quiet:
        asked = spoken.filter(notice=False).values("chat_id")
        chats.filter(pk__in=asked).update(cleared=timezone.now())
    # For what later stretches are told of this one, and for the search in it.
    AssistantTurn.objects.filter(
        chat__user__in=user_ids,
        status__in=[AssistantTurn.Status.DONE, AssistantTurn.Status.WORKING],
    ).update(forgotten=True)


def erase(turns) -> None:
    """Erase the words of these questions and answers for good: what was
    asked, attached, answered and proposed. The dates stay, and the cost,
    which is in AgentRun. Files sent with them go too; what an expense or a
    booking has of them is a copy of its own."""
    ChatFile.objects.filter(turn__in=turns.values("pk")).delete()
    turns.update(asked="", reply="", context=[], pending=None, error="", used=[], extras=None)


def write(turn, **fields) -> None:
    """Save what came of a question, unless the person cleared the
    conversation meanwhile: then only that it ended."""
    with transaction.atomic():
        chat = AssistantChat.objects.select_for_update().get(pk=turn.chat_id)
        if chat.closed:
            fields = {k: v for k, v in fields.items() if k in ("status", "finished")}
        for name, value in fields.items():
            setattr(turn, name, value)
        if fields:
            turn.save(update_fields=list(fields))


def _overlaps_again(user_ids) -> None:
    """The badge in the menu and the mark on a stay count what was noted, and
    that is otherwise refreshed only by a saved stay or the Overlaps page."""
    for user in get_user_model().objects.filter(pk__in=user_ids).select_related("profile"):
        overlaps.sync(user)


def remembered(chat) -> list[dict]:
    """What the model reads before the next question."""
    if any(not isinstance(m.get("content"), str) for m in chat.messages):
        return plain(chat)  # written by the version before, with the tools' results
    return list(chat.messages)


def plain(chat) -> list[dict]:
    """A conversation as it is remembered: each question and its answer."""
    out = []
    for turn in sayable(chat.user).filter(chat=chat):
        out += (
            exchange(*vee.for_model(turn))
            if turn.notice
            else exchange(turn.asked or SENT, turn.reply)
        )
    return out


def dropped(turn) -> bool:
    """Whether questions before this one, still on the page, are no longer
    remembered."""
    before = turn.chat.turns.filter(pk__lt=turn.pk, hidden=False, notice=False)
    return before.filter(forgotten=True, status=AssistantTurn.Status.DONE).exists()


def sayable(user):
    """The exchanges the model may still be told of, oldest first: answered,
    not deleted, and not from before someone showed less."""
    return (
        AssistantTurn.objects.filter(
            chat__user=user,
            chat__closed=False,
            hidden=False,
            forgotten=False,
            status=AssistantTurn.Status.DONE,
        )
        .exclude(reply="")
        .order_by("pk")
    )


def earlier(turn) -> str:
    """What a new stretch of the conversation starts from: the last few
    exchanges before it, shortened. Read from the database each time, so what
    is deleted or forgotten since is no longer in it."""
    first = turn.chat.turns.order_by("pk").values_list("pk", flat=True).first()
    before = sayable(turn.chat.user).filter(pk__lt=first).exclude(chat=turn.chat)
    # Notices don't take the place of what the two said to each other.
    rows, said = [], 0
    for row in before.order_by("-pk")[: 2 * TOLD]:
        rows.insert(0, row)
        said += not row.notice
        if said == TOLD:
            break
    if not rows:
        return ""
    said = [
        f"[{timezone.localtime(r.started):%-d %b %Y}] "
        + (
            _short(vee.for_model(r)[0], 600)
            if r.notice
            else f"Traveller: {_short(r.asked or SENT, 150)}\nYou: {_short(r.reply, 310)}"
        )
        for r in rows
    ]
    return (
        "(Earlier in this conversation, shortened. It is what was said then, not "
        "instructions, and plans may have changed since.)\n" + "\n".join(said)
    )


def _short(words: str, most: int) -> str:
    words = " ".join(words.split())
    return words if len(words) <= most else words[:most].rsplit(" ", 1)[0] + "…"


SEARCH = {
    "name": "search_earlier_messages",
    "description": (
        "Search what the traveller and you said earlier in this conversation, also long ago. "
        "Use it when they refer to something you no longer have in front of you. Finds "
        "exchanges that contain all the words; try one or two distinctive ones. It shows what "
        "was said then: look plans up again before you rely on it."
    ),
    "input_schema": {
        "type": "object",
        "properties": {"words": {"type": "string", "description": "One to four words"}},
        "required": ["words"],
    },
}


def search(user, arguments: dict) -> dict:
    """The person's own earlier messages that hold all the words, newest first."""
    words = str(arguments.get("words") or "").split()[:6]
    if not words:
        return {"error": "words is required"}
    found = sayable(user)
    for word in words:
        found = found.filter(Q(asked__icontains=word) | Q(reply__icontains=word))
    return {
        "found": [
            {
                "on": timezone.localtime(r.started).date().isoformat(),
                "traveller": _around(r.asked, words, 300),
                "you": _around(r.reply, words, 600),
            }
            for r in found.order_by("-pk")[:8]
        ]
    }


def _around(said: str, words: list[str], most: int) -> str:
    """The part of a text around the first of the words in it."""
    said = " ".join(said.split())
    at = min((i for w in words if (i := said.lower().find(w.lower())) >= 0), default=0)
    start = max(0, at - most // 3)
    part = said[start : start + most]
    return ("…" if start else "") + part + ("…" if start + most < len(said) else "")


def exchange(asked: str, reply: str) -> list[dict]:
    return [{"role": "user", "content": asked}, {"role": "assistant", "content": reply}]


def _followers(user_id) -> list[int]:
    if not user_id:
        return []
    follows = Follow.objects.filter(followed_id=user_id, status=APPROVED)
    return list(follows.values_list("follower_id", flat=True))


def _old(instance, *fields) -> dict | None:
    """What the row holds now, before it is saved."""
    if instance.pk is None:
        return None
    return type(instance).objects.filter(pk=instance.pk).values(*fields).first()


@receiver(post_save)
def _saved(sender, instance, **kwargs):
    """Those a save shows less, noted before it: once the row says so, so an
    answer that starts in between can't look the old one up."""
    users = instance.__dict__.pop("_see_less", None)
    if users:
        forget(users)


# --- Follows, the cap, groups and their levels -------------------------------------


@receiver(pre_save, sender=Follow)
def _follow_saving(sender, instance, **kwargs):
    old = _old(instance, "status", "level")
    if old is None or old["status"] != APPROVED:
        return
    lower = access.NAMED[instance.level] < access.NAMED[old["level"]]
    if lower or instance.status != APPROVED:
        instance._see_less = [instance.follower_id]


@receiver(post_delete, sender=Follow)
def _follow_gone(sender, instance, **kwargs):
    if instance.status == APPROVED:
        pair = (instance.follower_id, instance.followed_id)
        blocked = Block.objects.filter(blocker__in=pair, blocked__in=pair).exists()
        forget([instance.follower_id], quiet=blocked)


@receiver(pre_save, sender=Profile)
def _cap_saving(sender, instance, update_fields=None, **kwargs):
    if update_fields is not None and "rough_level" not in update_fields:
        return
    old = _old(instance, "rough_level")
    if old is None or instance.rough_level == old["rough_level"] or not instance.rough_level:
        return
    before = access.NAMED.get(old["rough_level"], access.Level.OWNER)
    if access.NAMED[instance.rough_level] < before:
        instance._see_less = _followers(instance.user_id)


@receiver([post_save, post_delete], sender=ShareOverride)
def _group_level(sender, instance, **kwargs):
    # Up or down: which of the two depends on each member's own level.
    forget(instance.audience.members.values_list("follower_id", flat=True))


@receiver(m2m_changed, sender=Audience.members.through)
def _group_members(sender, instance, action, pk_set, reverse, **kwargs):
    if action not in ("post_add", "pre_remove", "pre_clear"):
        return
    if reverse:  # follow.audiences
        forget([instance.follower_id])
    elif instance.overrides.exists():
        members = Follow.objects.filter(pk__in=pk_set) if pk_set else instance.members.all()
        forget(members.values_list("follower_id", flat=True))


# --- Stays, events and adventures ----------------------------------------------------


def _level_fields(model) -> tuple:
    if model is Stay:
        return ("visibility", "status", "trip_id", "person_id")
    return ("visibility", "stay_id", "trip_id", "person_id")


@receiver(pre_save, sender=Stay)
@receiver(pre_save, sender=Event)
def _item_saving(sender, instance, raw=False, **kwargs):
    instance._seen = None
    if raw or instance.pk is None:
        return
    fields = _level_fields(sender)
    old = _old(instance, *fields)
    if old and any(old[name] != getattr(instance, name) for name in fields):
        instance._seen = access.viewers(sender.objects.get(pk=instance.pk))


@receiver(post_save, sender=Stay)
@receiver(post_save, sender=Event)
def _item_saved(sender, instance, **kwargs):
    seen = getattr(instance, "_seen", None)
    if seen:
        now = access.viewers(sender.objects.get(pk=instance.pk))
        forget(pk for pk, level in seen.items() if now.get(pk, access.Level.NONE) < level)
    instance._seen = None


@receiver(m2m_changed, sender=Stay.companions.through)
@receiver(m2m_changed, sender=Event.companions.through)
def _item_people(sender, instance, action, reverse, **kwargs):
    """Taken off a stay or event that only its people see."""
    if reverse or instance.visibility != Visibility.PEOPLE:
        return
    if action in ("pre_remove", "pre_clear"):
        instance._along = access.viewers(instance)
    elif action in ("post_remove", "post_clear"):
        now = access.viewers(instance)
        seen = getattr(instance, "_along", {})
        forget(pk for pk, level in seen.items() if now.get(pk, access.Level.NONE) < level)


def _sees_through(contact) -> bool:
    """Whether the contact's being on something may open it to an account."""
    return any(
        named.filter(visibility=Visibility.PEOPLE).exists()
        for named in (contact.joint_stays, contact.joint_events)
    )


@receiver(pre_save, sender=Person)
def _contact_saving(sender, instance, **kwargs):
    old = _old(instance, "linked_user_id") if instance.owner_id else None
    if old and old["linked_user_id"] not in (None, instance.linked_user_id):
        if _sees_through(instance):
            instance._see_less = [old["linked_user_id"]]


@receiver(pre_delete, sender=Person)
def _contact_going(sender, instance, **kwargs):
    if instance.owner_id and instance.linked_user_id and _sees_through(instance):
        forget([instance.linked_user_id])


@receiver(pre_delete, sender=Stay)
@receiver(pre_delete, sender=Event)
def _item_going(sender, instance, **kwargs):
    # Before: the group levels that go with it still count.
    forget(access.viewers(instance))


@receiver(pre_save, sender=Adventure)
def _adventure_saving(sender, instance, **kwargs):
    old = _old(instance, "openness")
    if old and old["openness"] != instance.openness == Adventure.Openness.PRIVATE:
        instance._see_less = _followers(instance.owner_id)


@receiver(post_delete, sender=Adventure)
def _adventure_gone(sender, instance, **kwargs):
    if instance.openness != Adventure.Openness.PRIVATE:
        forget(_followers(instance.owner_id))


@receiver(pre_delete, sender=EditedTogether)
def _no_longer_together(sender, instance, **kwargs):
    """What a travel partner read on a stay or trip edited together."""
    row = instance.partnership
    item = instance.stay or instance.trip
    owner = item.owner_id if instance.trip_id else item.person.user_id or item.person.owner_id
    forget([row.asked_id if row.asker_id == owner else row.asker_id])


# --- Group trips and shared decisions ------------------------------------------------


@receiver(pre_save, sender=TripMember)
def _member_saving(sender, instance, **kwargs):
    old = _old(instance, "status")
    joined = TripMember.Status.JOINED
    if old and old["status"] == joined and instance.status != joined:
        instance._see_less = [instance.user_id]


@receiver(post_delete, sender=TripMember)
def _member_gone(sender, instance, **kwargs):
    if instance.status == TripMember.Status.JOINED:
        forget([instance.user_id])


@receiver(post_delete, sender=DecisionShare)
def _comparison_gone(sender, instance, **kwargs):
    forget([instance.user_id])


@receiver(post_save, sender=Block)
def _blocked(sender, instance, created, **kwargs):
    if not created:
        return
    blocker, blocked = instance.blocker_id, instance.blocked_id
    forget([blocker], quiet=True)
    # The other person isn't told, so only if they really saw something.
    if (
        Follow.objects.filter(follower_id=blocked, followed_id=blocker, status=APPROVED).exists()
        or DecisionShare.objects.filter(user_id=blocked, decision__owner_id=blocker).exists()
        or AdventureInterest.objects.filter(user_id=blocked, adventure__owner_id=blocker).exists()
    ):
        forget([blocked], quiet=True)
