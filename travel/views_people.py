"""Following: ask to follow someone, approve or decline requests, choose what
each follower sees, unfollow."""

from allauth.account.models import EmailAddress
from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import notify
from .models import Follow, FollowLevel


class FollowRequestForm(forms.Form):
    who = forms.CharField(
        max_length=254,
        label="Username or email",
        widget=forms.TextInput(attrs={"placeholder": "e.g. shantara or name@example.com"}),
    )


class LevelForm(forms.Form):
    level = forms.ChoiceField(choices=FollowLevel.choices)


def find_user(who: str):
    """Exact username or email (primary or verified address). No search and
    no listing, so the app never reveals who has an account."""
    who = who.strip()
    User = get_user_model()
    user = User.objects.filter(Q(username__iexact=who) | Q(email__iexact=who)).first()
    if user is None and "@" in who:
        address = EmailAddress.objects.filter(email__iexact=who).select_related("user").first()
        user = address.user if address else None
    return user if user and user.is_active else None


@login_required
def people(request):
    me = request.user
    follows = Follow.objects.select_related("follower__person", "followed__person")
    followers = follows.filter(followed=me, status=Follow.Status.APPROVED)
    following = follows.filter(follower=me, status=Follow.Status.APPROVED)
    i_follow_ids = set(follows.filter(follower=me).values_list("followed_id", flat=True))
    return render(
        request,
        "travel/people.html",
        {
            "requests": follows.filter(followed=me, status=Follow.Status.REQUESTED),
            "followers": followers,
            "following": following,
            "pending": follows.filter(follower=me, status=Follow.Status.REQUESTED),
            "i_follow_ids": i_follow_ids,
            "request_form": FollowRequestForm(),
            "levels": FollowLevel.choices,
        },
    )


@login_required
@require_POST
def follow_request(request):
    form = FollowRequestForm(request.POST)
    if form.is_valid():
        target = find_user(form.cleaned_data["who"])
        if target == request.user:
            messages.error(request, "That's you.")
            return redirect("travel:people")
        if target is not None:
            follow, created = Follow.objects.get_or_create(follower=request.user, followed=target)
            if created:
                notify.follow_requested(follow, request)
        # Same answer whether or not the account exists.
        messages.success(
            request,
            "If there's an account with that username or email, they've been sent your "
            "request. Not on here yet? Invites are coming soon.",
        )
    else:
        messages.error(request, "Enter a username or email address.")
    return redirect("travel:people")


@login_required
@require_POST
def follow_back(request, user_id):
    # Only offered to people who follow you, so this reveals nothing new.
    get_object_or_404(Follow, follower_id=user_id, followed=request.user)
    follow, created = Follow.objects.get_or_create(follower=request.user, followed_id=user_id)
    if created:
        notify.follow_requested(follow, request)
        messages.success(request, f"Asked to follow {notify.display_name(follow.followed)}.")
    return redirect("travel:people")


@login_required
@require_POST
def follow_approve(request, pk):
    follow = get_object_or_404(Follow, pk=pk, followed=request.user, status=Follow.Status.REQUESTED)
    form = LevelForm(request.POST)
    if form.is_valid():
        follow.status = Follow.Status.APPROVED
        follow.level = form.cleaned_data["level"]
        follow.approved_at = timezone.now()
        follow.save()
        notify.follow_approved(follow, request)
        messages.success(
            request,
            f"{notify.display_name(follow.follower)} can now see your plans "
            f"({follow.get_level_display().split(':')[0]}).",
        )
    return redirect("travel:people")


@login_required
@require_POST
def follow_set_level(request, pk):
    follow = get_object_or_404(Follow, pk=pk, followed=request.user)
    form = LevelForm(request.POST)
    if form.is_valid():
        follow.level = form.cleaned_data["level"]
        follow.save(update_fields=["level"])
        messages.success(request, "Updated.")
    return redirect("travel:people")


@login_required
@require_POST
def follow_remove(request, pk):
    """Either side can end a follow: decline or remove a follower, cancel a
    request, or unfollow. No email is sent."""
    follow = get_object_or_404(Follow, Q(follower=request.user) | Q(followed=request.user), pk=pk)
    follow.delete()
    messages.success(request, "Done.")
    return redirect("travel:people")
