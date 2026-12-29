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
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver
from django.utils import timezone

from . import access, overlaps
from .models import (
    AssistantChat,
    AssistantTurn,
    Audience,
    DecisionShare,
    Event,
    Follow,
    Profile,
    ShareOverride,
    Stay,
)
from .models_bucket import Adventure, AdventureInterest
from .models_group import Block, TripMember

APPROVED = Follow.Status.APPROVED


def forget(user_ids) -> None:
    """These people see less than before. Empty the memory of their
    conversations: the next answer says so (assistant._answer), and one being
    written now isn't kept either. And work their overlaps out again."""
    user_ids = [pk for pk in set(user_ids) if pk]
    if not user_ids:
        return
    transaction.on_commit(lambda: _overlaps_again(user_ids))
    spoken = AssistantTurn.objects.filter(
        chat__user__in=user_ids,
        status__in=[AssistantTurn.Status.DONE, AssistantTurn.Status.WORKING],
    ).values("chat_id")
    AssistantChat.objects.filter(pk__in=spoken, closed=False).update(
        messages=[], tokens=0, cleared=timezone.now()
    )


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
    done = chat.turns.filter(status=AssistantTurn.Status.DONE).exclude(reply="")
    out = []
    for turn in done.order_by("pk"):
        out += exchange(turn.asked, turn.reply)
    return out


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
        forget([instance.follower_id])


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
    forget([blocker])
    # The other person isn't told, so only if they really saw something.
    if (
        Follow.objects.filter(follower_id=blocked, followed_id=blocker, status=APPROVED).exists()
        or DecisionShare.objects.filter(user_id=blocked, decision__owner_id=blocker).exists()
        or AdventureInterest.objects.filter(user_id=blocked, adventure__owner_id=blocker).exists()
    ):
        forget([blocked])
