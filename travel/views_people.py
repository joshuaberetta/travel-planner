"""The People page: following (ask, approve or decline, choose what each
follower sees, unfollow) and contacts (people without an account whose plans
you keep yourself)."""

from urllib.parse import urlencode

from allauth.account.adapter import get_adapter
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods, require_POST

from . import (
    access,
    contacts,
    countries,
    follow_link,
    following,
    forms_json,
    group,
    invites,
    known,
    notify,
    pagedata,
    services,
)
from . import pagedata_people as data
from .models import (
    PALETTE,
    Follow,
    FollowLevel,
    Invite,
    KnownPerson,
    KnownPlace,
    Person,
    Stay,
    Visibility,
)
from .pages import render_page, url
from .services import NotFound
from .views import _next


class FollowRequestForm(forms.Form):
    who = forms.CharField(
        max_length=254,
        label=_l("Username or email"),
        widget=forms.TextInput(
            attrs={"placeholder": _l("e.g. their-username or name@example.com")}
        ),
    )


class LevelForm(forms.Form):
    level = forms.ChoiceField(choices=FollowLevel.choices)


def _found(change, *args):
    """Run a change to a follow; one that isn't there, or isn't theirs, is a 404."""
    try:
        return change(*args)
    except NotFound:
        raise Http404 from None


def _why(exc: following.CantFollow) -> str:
    """What the person asking is told, in the website's words."""
    return {
        exc.YOURSELF: _("That's you."),
        exc.LIMIT: _("The Free plan follows up to %(max)s people. Plus has no limit: see Pricing.")
        % {"max": settings.FREE_FOLLOW_LIMIT},
        exc.NOT_A_NAME: _("Enter a username or email address."),
    }.get(exc.reason, "")


@login_required
def people(request):
    me = request.user
    follows = Follow.objects.select_related("follower__person", "followed__person")
    followers = follows.filter(followed=me, status=Follow.Status.APPROVED)
    i_follow = follows.filter(follower=me, status=Follow.Status.APPROVED)
    i_follow_ids = set(follows.filter(follower=me).values_list("followed_id", flat=True))
    requests = follows.filter(followed=me, status=Follow.Status.REQUESTED)
    known_places = (
        KnownPlace.objects.filter(known__in=known.known_people(me))
        .select_related("known__person", "place")
        .order_by("place__country", "known__person__name")
    )
    contacts = (
        Person.objects.filter(owner=me, left=False)
        # Their own stays and the ones they come along on.
        .annotate(stay_count=Count("stays", distinct=True) + Count("joint_stays", distinct=True))
        .order_by("name")
    )
    together = group.together_ids(me)

    def row(follow, other):
        return data.follow_row(follow, other, i_follow_ids, together)

    based: dict[int, str] = {}
    for kp in known_places:  # the first base of each, for their row
        based.setdefault(kp.known.person_id, data.known_place_label(kp))
    return render_page(
        request,
        "people/People",
        {
            "requests": [row(f, f.follower) for f in requests],
            # Stays ahead that nobody following sees: said, with a way to change it.
            "only_me": only_me(me).count() if followers.exists() or requests.exists() else 0,
            "followers": [row(f, f.follower) for f in followers],
            # Whoever you follow is in i_follow_ids, so no "follow back" here.
            "following": [row(f, f.followed) for f in i_follow],
            # What they typed, never whom it reached (following.waiting); and
            # by name only those whose name they knew when asking.
            "pending": [
                {"id": f"a{a.pk}", "name": a.typed, "url": url("follow_ask_cancel", a.pk)}
                for a in following.waiting(me)
            ]
            + [
                {"id": f"f{f.pk}", "name": f.followed.person.name}
                | {"url": url("follow_remove", f.pk)}
                for f in following.named_requests(me)
            ],
            "invites": [
                {
                    "id": i.pk,
                    "email": i.email,
                    "sent": data.day(i.created, "j M"),
                    "url": url("invite_cancel", i.pk),
                }
                for i in invites.pending(
                    Invite.objects.filter(inviter=me, asks=None, subscriber=None)
                )
            ],
            "invites_enabled": invites.invites_enabled(),
            "link": link_url(me),
            "levels": [list(c) for c in FollowLevel.choices],
            "contacts": [data.contact_row(c, based.get(c.pk, "")) for c in contacts],
            "known": data.known_by_country(known_places),
            "blocked": [
                {"id": b.pk, "name": b.person.name, "username": b.username}
                | {"url": url("person_unblock", b.pk)}
                for b in group.blocked_people(me)
            ],
            "urls": {
                "follow": url("follow_request"),
                "link": url("follow_link_set"),
                "add_contact": url("contact_create"),
                "sharing": url("sharing"),
                "plans": url("timeline"),
                "share_stays": url("stays_share"),
                "profile": url("profile"),
            },
        },
        title=_("People"),
    )


@login_required
@require_POST
def follow_request(request):
    form = FollowRequestForm(request.POST)
    if form.is_valid():
        try:
            following.ask(request.user, form.cleaned_data["who"], request)
        except following.CantFollow as exc:
            say = messages.info if exc.reason == exc.LIMIT else messages.error
            say(request, _why(exc))
            return redirect("travel:people")
        # Same answer whether or not the account exists, so this can't be used
        # to find out who is on here.
        if invites.invites_enabled():
            text = _(
                "Done. If they have an account, they've been sent your request; if you "
                "gave an email address with no account yet, they've been sent an invite."
            )
        else:
            text = _(
                "If there's an account with that username or email, they've been sent your request."
            )
        messages.success(request, text)
    else:
        messages.error(request, _("Enter a username or email address."))
    return redirect("travel:people")


@login_required
@require_POST
def follow_back(request, user_id):
    # Only offered to people who follow you, so this reveals nothing new.
    get_object_or_404(Follow, follower_id=user_id, followed=request.user)
    other = get_object_or_404(get_user_model(), pk=user_id)
    try:
        following.ask_account(request.user, other, request)
    except following.CantFollow as exc:
        messages.info(request, _why(exc))
    else:
        messages.success(
            request, _("Asked to follow %(name)s.") % {"name": notify.display_name(other)}
        )
    return redirect("travel:people")


@login_required
@require_POST
def follow_approve(request, pk):
    form = LevelForm(request.POST)
    if form.is_valid():
        follow = _found(following.approve, request.user, pk, form.cleaned_data["level"], request)
        messages.success(
            request,
            _("%(name)s can now see your plans (%(level)s).")
            % {
                "name": notify.display_name(follow.follower),
                "level": follow.get_level_display().split(":")[0].strip(),
            },
        )
        hidden = only_me(request.user).count()
        if hidden:
            messages.info(
                request,
                ngettext(
                    "%(count)s upcoming stay of yours is set to “Only me”, so they don't see "
                    "it. You can change that below.",
                    "%(count)s upcoming stays of yours are set to “Only me”, so they don't see "
                    "them. You can change that below.",
                    hidden,
                )
                % {"count": hidden},
            )
    return redirect("travel:people")


def only_me(user):
    """The user's own stays still ahead that no follower sees."""
    return Stay.objects.filter(
        person__user=user, visibility=Visibility.PRIVATE, end_date__gte=timezone.localdate()
    )


@login_required
@require_POST
def stays_share(request):
    """Let followers see every upcoming stay that is "Only me", each at the
    level they were given. One click, at the person's own word."""
    changed = only_me(request.user).update(visibility=Visibility.FRIENDS)
    if changed:
        messages.success(
            request,
            ngettext(
                "%(count)s stay is now seen by the people following you, at the level you "
                "gave each of them.",
                "%(count)s stays are now seen by the people following you, at the level you "
                "gave each of them.",
                changed,
            )
            % {"count": changed},
        )
    return redirect("travel:people")


@login_required
@require_POST
def follow_set_level(request, pk):
    form = LevelForm(request.POST)
    if form.is_valid():
        _found(following.set_level, request.user, pk, form.cleaned_data["level"])
        messages.success(request, _("Updated."))
    return redirect("travel:people")


@login_required
@require_POST
def follow_remove(request, pk):
    """Either side can end a follow."""
    _found(following.end, request.user, pk)
    messages.success(request, _("Done."))
    return redirect("travel:people")


@login_required
@require_POST
def follow_ask_cancel(request, pk):
    _found(following.cancel, request.user, pk)
    messages.success(request, _("Done."))
    return redirect("travel:people")


@login_required
@require_POST
def person_block(request, user_id):
    """Block someone who follows you, asked to, or whom you follow. Anyone
    else reads as not there, so this can't be used to find accounts."""
    other = following.partner(request.user, user_id)
    if other is None:
        raise Http404
    group.block(request.user, other)
    messages.success(
        request, _("Blocked. Neither of you sees the other's plans, and they aren't told.")
    )
    return redirect("travel:people")


@login_required
@require_POST
def person_unblock(request, user_id):
    group.unblock(request.user, get_object_or_404(group.blocked_people(request.user), pk=user_id))
    messages.success(request, _("Unblocked."))
    return redirect("travel:people")


# --- Invites -----------------------------------------------------------------


@login_required
@require_POST
def invite_cancel(request, pk):
    # One sent by asking to follow is cancelled as that request, not here: an
    # answer from here would say that the address has no account.
    invite = get_object_or_404(
        Invite, pk=pk, inviter=request.user, accepted_at__isnull=True, asks=None, subscriber=None
    )
    invite.delete()
    messages.success(request, _("Cancelled the invite to %(email)s.") % {"email": invite.email})
    return redirect("travel:people")


def link_url(user) -> str:
    token = user.profile.follow_token
    return notify.site_url(reverse("travel:follow_join", args=[token])) if token else ""


@login_required
@require_POST
def follow_link_set(request):
    """Turn your follow link on or off. Comes back to wherever it was asked from."""
    if request.POST.get("do") == "off":
        follow_link.stop(request.user)
        messages.info(request, _("Your follow link is off. Nobody new can use it."))
    else:
        follow_link.link(request.user)
    return redirect(_next(request, "travel:people"))


@require_http_methods(["GET", "POST"])
def follow_join(request, token):
    """Someone's follow link, as posted in a story or a chat. Shows only whose
    it is. Asking to follow needs an account, and someone without one comes
    back here once they have made it; the owner still approves each request."""
    here = reverse("travel:follow_join", args=[token])
    other = follow_link.owner(token)
    user = request.user
    guest = not user.is_authenticated
    if other is None or following.refused(None if guest else user, other):
        return render_page(
            request, "people/FollowLink", {"who": None}, title=_("Follow"), status=404
        )
    if guest:
        request.session[follow_link.SESSION_KEY] = token
        if request.method == "POST":
            return redirect_to_login(here)
    elif other.pk == user.pk:
        request.session.pop(follow_link.SESSION_KEY, None)
        return redirect("travel:people")
    elif request.method == "POST":
        request.session.pop(follow_link.SESSION_KEY, None)
        try:
            following.ask_account(user, other, request)
        except following.CantFollow as exc:
            messages.error(request, _why(exc))
            return redirect("travel:people")
        return redirect(here)
    name = other.person.name
    return render_page(
        request,
        "people/FollowLink",
        {
            "who": {"name": name, "colour": other.person.colour},
            "state": "" if guest else following.state(user, other),
            "guest": {
                "signup": f"{reverse('account_signup')}?{urlencode({'next': here})}",
                "login": f"{reverse('account_login')}?{urlencode({'next': here})}",
                "can_sign_up": settings.SIGNUP_MODE != "closed",
            }
            if guest
            else None,
            "urls": {"people": url("people"), "home": url("timeline")},
        },
        title=_("Follow %(name)s") % {"name": name},
    )


def invite_accept(request, token):
    """The link in an invite email. Signed out: remember the invite and go to
    sign-up with the address filled in, or to sign-in if that address has an
    account. Signed in: accept it for this account, after asking if it was
    sent to someone else's address, since it works once."""
    invite, me = invites.find(token), request.user
    if invite is None:
        used = invites.used(token)
        if used and me.is_authenticated and used.accepted_by_id == me.pk:
            return redirect("travel:timeline")  # their own, opened again
        return render_page(
            request,
            "people/InviteInvalid",
            {"used": bool(used), "signed_in": me.is_authenticated, "days": settings.INVITE_DAYS},
            title=_("Invite not valid"),
            status=404,
        )
    here = reverse("travel:invite_accept", args=[token])
    if me.is_authenticated:
        # One from the waiting list only ever makes an account.
        new_only = invite.subscriber_id is not None
        if new_only or not (request.method == "POST" or invites.is_theirs(invite, me)):
            return render_page(
                request,
                "people/InviteOther",
                {
                    "email": invite.email,
                    "username": me.get_username(),
                    "by": None if new_only else notify.display_name(invite.inviter),
                    "here": here,
                    "sign_out": reverse("account_logout"),
                },
                title=_("Whose invitation is this?"),
            )
        follow = invites.accept(invite, me, request)
        if follow is not None:
            messages.info(
                request,
                _("%(name)s would like to follow you. Choose what they see below.")
                % {"name": notify.display_name(invite.inviter)},
            )
        return redirect("travel:people")
    if invites.account_for(invite):
        messages.info(
            request, _("%(email)s already has an account. Sign in.") % {"email": invite.email}
        )
        # One from the waiting list has nothing left to do; any other brings a request.
        return redirect("account_login") if invite.subscriber_id else redirect_to_login(here)
    request.session[invites.SESSION_KEY] = invite.pk
    # Arriving here proves the address, so allauth marks it verified.
    get_adapter(request).stash_verified_email(request, invite.email)
    return redirect("account_signup")


# --- Contacts ----------------------------------------------------------------


class ContactForm(forms.ModelForm):
    class Meta:
        model = Person
        fields = ["name", "colour", "notes", "nationalities"]
        widgets = {
            "colour": forms.TextInput(attrs={"type": "color"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
            "nationalities": forms.TextInput(attrs={"data-picker": "countries"}),
        }
        help_texts = {"notes": _l("Only you see these.")}

    def clean_nationalities(self):
        raw = self.cleaned_data["nationalities"].replace(",", " ").upper().split()
        bad = [c for c in raw if len(c) != 2 or countries.iso(c) != c or c not in countries.ALL]
        if bad:
            raise forms.ValidationError(_("Use two-letter country codes, e.g. ZA, GB."))
        return ", ".join(dict.fromkeys(raw))

    def clean_colour(self):
        value = self.cleaned_data["colour"]
        if len(value) != 7 or not value.startswith("#"):
            raise forms.ValidationError(_("Use a colour like #2563eb."))
        return value


def _next_colour(user):
    """The first palette colour used by the fewest people on your timeline."""
    used = [c.lower() for c in access.visible_people(user).values_list("colour", flat=True)]
    # Once every colour is taken, the one fewest people have.
    return min(PALETTE, key=lambda c: used.count(c.lower()))


def _my_contact(request, pk):
    return get_object_or_404(Person, pk=pk, owner=request.user, left=False)


@login_required
def contact_create(request):
    form = ContactForm(request.POST or None, initial={"colour": _next_colour(request.user)})
    if request.method == "POST" and form.is_valid():
        contact = form.save(commit=False)
        contact.owner = request.user
        contact.save()
        messages.success(
            request,
            _("Added %(name)s. Say where they're based below, or add stays for them.")
            % {"name": contact.name},
        )
        return redirect(url("known_edit", contact.pk) + "?new=1")
    return _contact_page(request, form, None)


def _contact_page(request, form, contact):
    title = (_("Edit %(name)s") % {"name": contact.name}) if contact else _("Add a contact")
    invite = None
    if contact and invites.invites_enabled():
        invite = {
            "url": url("contact_invite", contact.pk),
            "name": contact.name,
            "stays": contact.stays.count(),
        }
    linked = None
    if contact:
        account = contact.linked_user
        linked = {
            "url": url("contact_link", contact.pk),
            "name": contact.name,
            "account": account.person.name if account else "",
            "share": url("contact_share", contact.pk) if account else "",
            "offered": contacts.offered(contact),
            "to_offer": sum(map(len, contacts.to_offer(contact))) if account else 0,
            "choices": []
            if account
            else [
                {"id": p.pk, "name": p.name, "opens": contacts.opens_to(contact, p)}
                for p in contacts.linkable(request.user)
            ],
        }
        if account:
            invite = None  # already has an account
    return render_page(
        request,
        "people/Contact",
        {
            "heading": title,
            "form": forms_json.describe(form),
            "invite": invite,
            "linked": linked,
            "cancel": url("person_detail", contact.code) if contact else url("people"),
        },
        title=title,
        status=422 if form.is_bound else 200,
    )


@login_required
def contact_edit(request, pk):
    contact = _my_contact(request, pk)
    form = ContactForm(request.POST or None, instance=contact)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Saved %(name)s.") % {"name": contact.name})
        return redirect("travel:person_detail", contact.code)
    return _contact_page(request, form, contact)


@login_required
@require_POST
def contact_link(request, pk):
    """Link a contact to an account, unlink it, or give the account a copy of
    the plans kept on it. Each only at the owner's own press."""
    contact = _my_contact(request, pk)
    action = request.POST.get("action")
    try:
        if action == "link":
            person = Person.objects.filter(pk=request.POST.get("person") or 0).first()
            if person is None:
                raise contacts.LinkError(_("Choose someone you follow."))
            contacts.link_to_followed(contact, person)
            messages.success(
                request,
                _("Linked to %(name)s's account. What you keep here stays private to you.")
                % {"name": person.name},
            )
            return redirect("travel:contact_share", pk=contact.pk)
        elif action == "unlink":
            contacts.unlink(contact)
            messages.success(request, _("Unlinked. Your notes are as they were."))
        elif action == "share":
            copied = contacts.share_plans(contact)
            messages.success(
                request,
                ngettext(
                    "Offered them a copy of %(count)s plan. They keep or discard it.",
                    "Offered them a copy of %(count)s plans. They keep or discard each one.",
                    copied,
                )
                % {"count": copied},
            )
    except contacts.LinkError as exc:
        messages.error(request, str(exc))
    return redirect("travel:contact_edit", pk=contact.pk)


@login_required
@require_http_methods(["GET", "POST"])
def contact_share(request, pk):
    """After linking a contact, and any time later: which plans with them on
    it their account may see. Nothing is shown to them until this is sent."""
    contact = _my_contact(request, pk)
    account = contact.linked_user
    if account is None:
        return redirect("travel:contact_edit", pk=contact.pk)
    back = url("person_detail", contact.code)
    trips = contacts.trips_to_offer(contact)
    if request.method == "POST":
        sent = request.POST
        trip = next((t for t in trips if str(t.pk) == sent.get("trip")), None)
        level = sent.get("level", "")
        try:
            done = contacts.share_with(
                contact,
                stays={int(i) for i in sent.getlist("stay") if i.isdigit()},
                events={int(i) for i in sent.getlist("event") if i.isdigit()},
                level=level if level in FollowLevel.values else "",
                trip=trip,
                copy="copy" in sent and any(contacts.to_offer(contact)),
            )
        except (contacts.LinkError, group.GroupError, services.ServiceError) as exc:
            messages.error(request, str(exc))
            return redirect("travel:contact_share", pk=contact.pk)
        _say_shared(request, contact, done)
        return redirect(back)
    follow = contacts.follow_of(contact)
    stays, events = contacts.naming(contact)

    def row(kind, item, title, where):
        return {
            "kind": kind,
            "id": item.pk,
            "title": title,
            "url": where,
            "dates": pagedata.dates(item),
            # Already shown: to the people on it, to everyone who follows, or to a group.
            "shown": "" if contacts.unshown(contact, item) else item.visibility,
        }

    return render_page(
        request,
        "people/ShareWith",
        {
            "name": account.person.name,
            "items": [
                *(row("stay", s, s.label, url("stay_detail", s.code)) for s in stays),
                *(row("event", e, e.title, url("event_detail", e.code)) for e in events),
            ],
            "level": follow.level if follow else "",
            "levels": [[v, str(label)] for v, label in FollowLevel.choices],
            "trips": [{"id": t.pk, "title": t.title, "pot": t.pot} for t in trips],
            "copy": sum(map(len, contacts.to_offer(contact))),
            "urls": {"back": back, "people": url("people")},
        },
        title=_("Share plans with %(name)s") % {"name": account.person.name},
    )


def _say_shared(request, contact, done) -> None:
    name = contact.linked_user.person.name
    said = []
    if done["shared"]:
        said.append(
            ngettext(
                "%(count)s plan is now shown to the people on it.",
                "%(count)s plans are now shown to the people on them.",
                done["shared"],
            )
            % {"count": done["shared"]}
        )
    if done["level"]:
        said.append(_("Level changed for %(name)s.") % {"name": name})
    if done["invited"]:
        said.append(
            _("Invited %(name)s to “%(title)s” by email.")
            % {"name": name, "title": done["invited"]}
        )
    if done["copied"] is not None:
        said.append(
            ngettext(
                "Offered them a copy of %(count)s plan. They keep or discard it.",
                "Offered them a copy of %(count)s plans. They keep or discard each one.",
                done["copied"],
            )
            % {"count": done["copied"]}
        )
    if said:
        messages.success(request, " ".join(said))
    else:
        messages.info(request, _("Nothing was changed."))


@login_required
@require_POST
def contact_invite(request, pk):
    contact = _my_contact(request, pk)
    email = request.POST.get("email", "").strip()
    if "@" not in email:
        messages.error(request, _("Enter their email address."))
        return redirect("travel:contact_edit", pk=contact.pk)
    invite, token = invites.create(request.user, email, contact=contact)
    if invite is None:
        messages.error(
            request,
            _(
                "Couldn't send an invite: invites are off, one is already waiting for that "
                "address, or you have too many open."
            ),
        )
        return redirect("travel:contact_edit", pk=contact.pk)
    notify.invite(invite, token, request)
    messages.success(
        request,
        _(
            "Invited %(name)s. When they sign up, this contact is linked to their account. "
            "What you keep here stays private to you."
        )
        % {"name": contact.name},
    )
    return redirect("travel:people")


@login_required
def contact_delete(request, pk):
    contact = _my_contact(request, pk)
    if request.method == "POST":
        name = contact.name
        from . import mcp_bases  # here: it imports the connector's modules

        mcp_bases.log_contact_deleted(request.user, "web", contact)
        contact.delete()
        messages.success(request, _("Deleted %(name)s.") % {"name": name})
        return redirect("travel:people")
    stays, events = contact.stays.count(), contact.events.count()
    warning = ""
    if stays or events:
        warning = _("This also deletes their %(stays)s stay(s) and %(events)s event(s).") % {
            "stays": stays,
            "events": events,
        }
    if KnownPerson.objects.filter(owner=request.user, person=contact).exists():
        notes = _("Your notes on them, and where they are based, go too.")
        warning = f"{warning} {notes}".strip()
    from .views import confirm_delete  # here, so the two modules never import each other at load

    return confirm_delete(request, contact, "contact", url("person_detail", contact.code), warning)
