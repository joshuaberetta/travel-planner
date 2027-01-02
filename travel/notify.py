"""Emails to users. Short, with a link back to the app; written as plain text,
and sent with the same words as HTML too (travel/mail.py).

Sending must never break the action that triggered it: failures are logged.
"""

import logging
from functools import wraps

from django.conf import settings
from django.core import signing
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from . import push, vaccine_checks, vee, visa_checks
from .dates import day_month
from .language import ENGLISH, comma, known, speaking, to_reader
from .mail import EmailMessage, send_mail

log = logging.getLogger(__name__)


class Site:
    """Stands in for a web request where an email needs the site's address."""

    @staticmethod
    def build_absolute_uri(path: str) -> str:
        return site_url(path)


def _tell(user, kind: str, subject: str, url: str, title: str = "", text: str = "", **more):
    """The same notice as a message from Vee and as a push. A push opens the
    conversation at that message, if there is one."""
    links = more.pop("links", None) or [vee.link(title or subject, url, icon=more.pop("icon", ""))]
    more.pop("icon", None)
    at = vee.write(user, kind, text or subject, links=links, **more)
    push.tell(user, kind, subject, at or url)


def _send(to_user, subject, template, context, request):
    _tell(to_user, "people", subject, reverse("travel:people"), title=_("People"), icon="people")
    if not to_user.email:
        return False
    context = {
        **context,
        "to": to_user,
        "people_url": request.build_absolute_uri(reverse("travel:people")),
    }
    body = render_to_string(template, context)
    try:
        send_mail(
            settings.EMAIL_SUBJECT_PREFIX + subject,
            body,
            None,
            [to_user.email],
        )
    except Exception:  # noqa: BLE001 - email trouble must not block the action
        log.exception("Could not send %r to user %s", subject, to_user.pk)
        return False
    return True


def invite(invite, token, request):
    name = display_name(invite.inviter)
    url = request.build_absolute_uri(reverse("travel:invite_accept", args=[token]))
    body = render_to_string(
        "travel/email/invite.txt",
        {
            "name": name,
            "url": url,
            "days": settings.INVITE_DAYS,
        },
    )
    try:
        send_mail(
            settings.EMAIL_SUBJECT_PREFIX
            + (_("%(name)s invited you to share travel plans") % {"name": name}),
            body,
            None,
            [invite.email],
        )
    except Exception:  # noqa: BLE001 - email trouble must not block the action
        log.exception("Could not send invite %s", invite.pk)
        return False
    return True


def invite_accepted(invite, user, request):
    name = display_name(user)
    with speaking(invite.inviter):
        return _send(
            invite.inviter,
            _("%(name)s joined from your invite") % {"name": name},
            "travel/email/invite_accepted.txt",
            {"name": name, "username": user.get_username()},
            request,
        )


def display_name(user) -> str:
    person = getattr(user, "person", None)
    return person.name if person else user.get_username()


def follow_requested(follow, request):
    name = display_name(follow.follower)
    with speaking(follow.followed):
        return _send(
            follow.followed,
            _("%(name)s wants to follow your travel plans") % {"name": name},
            "travel/email/follow_requested.txt",
            {"follow": follow, "name": name},
            request,
        )


def follow_approved(follow, request):
    name = display_name(follow.followed)
    with speaking(follow.follower):
        return _send(
            follow.follower,
            _("%(name)s approved your follow request") % {"name": name},
            "travel/email/follow_approved.txt",
            {"follow": follow, "name": name},
            request,
        )


def partner(to_user, subject: str, template: str, context: dict) -> bool:
    """News about a travel partner. The caller has set the language."""
    page = reverse("travel:partners")
    _tell(to_user, "people", subject, page, title=_("Travel partners"), icon="people")
    if not to_user.email:
        return False
    body = render_to_string(template, {**context, "to": to_user, "url": site_url(page)})
    try:
        send_mail(settings.EMAIL_SUBJECT_PREFIX + subject, body, None, [to_user.email])
    except Exception:  # noqa: BLE001 - email trouble must not block the action
        log.exception("Could not send %r to user %s", subject, to_user.pk)
        return False
    return True


# --- Overlap emails (sent from cron jobs, so no request) ----------------------

UNSUBSCRIBE_SALT = "travel.overlap-emails.unsubscribe"


UNSUBSCRIBE_KINDS = ("overlaps", "reach_out", "agent", "before", "friends", "start")


def unsubscribe_token(user, kind: str = "overlaps") -> str:
    return signing.dumps({"u": user.pk, "k": kind}, salt=UNSUBSCRIBE_SALT)


def read_unsubscribe_token(token: str) -> tuple[int, str] | None:
    """(user id, kind) from a token, or None if it was tampered with."""
    try:
        data = signing.loads(token, salt=UNSUBSCRIBE_SALT)
        user_id, kind = int(data["u"]), data["k"]
    except (signing.BadSignature, TypeError, ValueError, KeyError):
        return None
    return (user_id, kind) if kind in UNSUBSCRIBE_KINDS else None


def home_url(language: str = "", then: str = "") -> str:
    """The homepage in a language: /fr/ for French, / for English."""
    short = language_of(language).split("-")[0]
    path = "" if short == "en" else f"{short}/"
    if not path and not then:
        return settings.HOME_URL
    return f"{settings.HOME_URL}/{path}{then}"


def to_subscriber(send):
    """For emails to someone on the waiting list, in the language of the
    homepage they signed up on."""

    @wraps(send)
    def wrapped(subscriber, *args, **kwargs):
        with translation.override(language_of(subscriber.language)):
            return send(subscriber, *args, **kwargs)

    return wrapped


def language_of(code: str) -> str:
    return known(code) or ENGLISH


def site_url(path: str) -> str:
    return settings.SITE_URL + path


@to_reader
def overlaps_email(user, items, digest: bool) -> bool:
    """One email listing overlaps. `items` are dicts from
    travel.notifications.describe(); the caller has already trimmed them to
    what the user may see."""
    if not user.email or not items:
        return False
    unsubscribe = site_url(reverse("travel:unsubscribe", args=[unsubscribe_token(user)]))
    names = sorted({i["friend"] for i in items})
    who = (
        names[0]
        if len(names) == 1
        else ngettext("%(count)s friend", "%(count)s friends", len(names)) % {"count": len(names)}
    )
    if digest:
        subject = ngettext(
            "This week: %(count)s new overlap", "This week: %(count)s new overlaps", len(items)
        ) % {"count": len(items)}
    elif len(items) == 1:
        subject = _("You'll overlap with %(who)s in %(place)s") % {
            "who": who,
            "place": items[0]["place"],
        }
    else:
        subject = ngettext(
            "%(count)s new overlap with %(who)s", "%(count)s new overlaps with %(who)s", len(items)
        ) % {"count": len(items), "who": who}
    page = reverse("travel:overlaps")
    at = vee.write(
        user,
        "overlaps",
        subject,
        links=[vee.link(f"{i['friend']} · {i['place']}", page, i["when"], "people") for i in items],
        once=repr([(i["friend"], i["place"], i["when"]) for i in items]),
    )
    if not digest:
        push.tell(user, "overlaps", subject, at or page)
    body = render_to_string(
        "travel/email/overlaps.txt",
        {
            "to": user,
            "items": items,
            "digest": digest,
            "overlaps_url": site_url(reverse("travel:overlaps")),
            "profile_url": site_url(reverse("travel:profile")),
            "unsubscribe_url": unsubscribe,
        },
    )
    message = EmailMessage(
        settings.EMAIL_SUBJECT_PREFIX + subject,
        body,
        None,
        [user.email],
        headers={
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
    try:
        message.send()
    except Exception:  # noqa: BLE001 - one failure must not stop the batch
        log.exception("Could not send overlap email to user %s", user.pk)
        return False
    return True


@to_reader
def reach_out_email(user, matches) -> bool:
    """Reminder to get in touch with people the user knows near upcoming
    stays. Private: about the user's own notes only."""
    if not user.email or not matches:
        return False
    unsubscribe = site_url(
        reverse("travel:unsubscribe", args=[unsubscribe_token(user, "reach_out")])
    )
    names = sorted({m.known.person.name for m in matches})
    places = sorted({m.stay.place.city or m.stay.place.name for m in matches})
    subject = (
        _("Reach out to %(name)s before %(place)s?") % {"name": names[0], "place": places[0]}
        if len(names) == 1
        else ngettext(
            "%(count)s person you know near your next trips",
            "%(count)s people you know near your next trips",
            len(names),
        )
        % {"count": len(names)}
    )
    body = render_to_string(
        "travel/email/reach_out.txt",
        {
            "to": user,
            "matches": matches,
            "overlaps_url": site_url(reverse("travel:overlaps")),
            "profile_url": site_url(reverse("travel:profile")),
            "unsubscribe_url": unsubscribe,
        },
    )
    message = EmailMessage(
        settings.EMAIL_SUBJECT_PREFIX + subject,
        body,
        None,
        [user.email],
        headers={
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
    vee.write(
        user,
        "reach_out",
        subject,
        links=[
            vee.link(m.known.person.name, reverse("travel:overlaps"), icon="people")
            for m in matches
        ],
        items=[{"kind": "stay", "id": pk} for pk in dict.fromkeys(m.stay.pk for m in matches)],
        once=repr(sorted((m.known.pk, m.stay.pk) for m in matches)),
    )
    try:
        message.send()
    except Exception:  # noqa: BLE001 - one failure must not stop the batch
        log.exception("Could not send reach-out reminder to user %s", user.pk)
        return False
    return True


@to_reader
def findings_email(user, items, digest: bool, more: int = 0) -> bool:
    """The user's own to-do findings: urgent ones as they come, the rest in
    a weekly digest. Private to the user."""
    if not user.email or not items:
        return False
    items = [visa_checks.quiet(vaccine_checks.quiet(f)) for f in items]
    unsubscribe = site_url(reverse("travel:unsubscribe", args=[unsubscribe_token(user, "agent")]))
    if digest:
        total = len(items) + more
        subject = ngettext(
            "Before your trips: %(count)s thing to check",
            "Before your trips: %(count)s things to check",
            total,
        ) % {"count": total}
    elif len(items) == 1:
        subject = _("Urgent: %(title)s") % {"title": items[0].title}
    else:
        subject = ngettext(
            "%(count)s urgent thing before your trips",
            "%(count)s urgent things before your trips",
            len(items),
        ) % {"count": len(items)}
    body = render_to_string(
        "travel/email/findings.txt",
        {
            "to": user,
            "items": items,
            "digest": digest,
            "more": more,
            "todo_url": site_url(reverse("travel:todo")),
            "on_url": site_url(reverse("travel:whats_on")),
            "unsubscribe_url": unsubscribe,
        },
    )
    message = EmailMessage(
        settings.EMAIL_SUBJECT_PREFIX + subject,
        body,
        None,
        [user.email],
        headers={
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    )
    vee.write(
        user,
        "todo",
        subject,
        links=[
            vee.link(
                f.title,
                reverse("travel:todo_detail", args=[f.code]),
                day_month(f.due) if f.due else "",
                "check",
                f"to-do {f.pk}",
            )
            for f in items
        ],
        # A visa or a stay limit has a date that doesn't wait for tomorrow.
        urgent=not digest and any(f.kind in (f.Kind.ENTRY, f.Kind.STAY_LIMIT) for f in items),
        once=repr(sorted((f.pk, f.fingerprint) for f in items)),
    )
    try:
        message.send()
    except Exception:  # noqa: BLE001 - one failure must not stop the batch
        log.exception("Could not send findings email to user %s", user.pk)
        return False
    return True


# --- Waiting list and new accounts --------------------------------------------

NEWSLETTER_SALT = "newsletter-confirm"
NEWSLETTER_CONFIRM_DAYS = 30


def newsletter_token(subscriber) -> str:
    return signing.dumps(subscriber.pk, salt=NEWSLETTER_SALT)


def newsletter_subscriber_pk(token: str) -> int | None:
    try:
        return signing.loads(
            token, salt=NEWSLETTER_SALT, max_age=NEWSLETTER_CONFIRM_DAYS * 24 * 3600
        )
    except signing.BadSignature:
        return None


@to_subscriber
def newsletter_confirm(subscriber) -> bool:
    """The one email someone gets for leaving their address: confirm, or
    hear nothing more."""
    url = settings.SITE_URL + reverse(
        "travel:newsletter_confirm", args=[newsletter_token(subscriber)]
    )
    body = render_to_string(
        "travel/email/newsletter_confirm.txt",
        {"url": url, "days": NEWSLETTER_CONFIRM_DAYS, "site": settings.SITE_NAME},
    )
    try:
        send_mail(
            _("Confirm your place on the waiting list"),
            body,
            None,
            [subscriber.email],
            buttons={url: _("Confirm my address")},
            sign=f"— {settings.SITE_NAME}",  # they haven't met the assistant yet
        )
    except Exception:  # noqa: BLE001
        log.exception("Could not send newsletter confirmation %s", subscriber.pk)
        return False
    return True


@to_subscriber
def waitlist_invite(subscriber, token: str) -> bool:
    """The owner's invitation to make an account (travel.leads), to someone on
    the waiting list or, where nobody has confirmed the address, to one the
    owner typed: that one doesn't say they asked for it."""
    url = site_url(reverse("travel:invite_accept", args=[token]))
    body = render_to_string(
        "travel/email/waitlist_invite.txt",
        {
            "url": url,
            "days": settings.INVITE_DAYS,
            "site": settings.SITE_NAME,
            "asked": bool(subscriber.confirmed_at),
        },
    )
    try:
        send_mail(
            settings.EMAIL_SUBJECT_PREFIX
            + (_("Your invitation to %(site)s") % {"site": settings.SITE_NAME}),
            body,
            None,
            [subscriber.email],
            buttons={url: _("Create my account")},
        )
    except Exception:  # noqa: BLE001
        log.exception("Could not send the invite to subscriber %s", subscriber.pk)
        return False
    return True


NEWSLETTER_OUT_SALT = "newsletter-unsubscribe"


def newsletter_unsubscribe_token(subscriber) -> str:
    return signing.dumps(subscriber.pk, salt=NEWSLETTER_OUT_SALT)


def newsletter_unsubscribe_pk(token: str) -> int | None:
    try:
        return signing.loads(token, salt=NEWSLETTER_OUT_SALT)
    except signing.BadSignature:
        return None


@to_subscriber
def newsletter_issue(subscriber, month: str, places: list[dict]) -> bool:
    """One newsletter: a few places at their best in the month ahead."""
    unsubscribe = settings.SITE_URL + reverse(
        "travel:newsletter_unsubscribe", args=[newsletter_unsubscribe_token(subscriber)]
    )
    body = render_to_string(
        "travel/email/newsletter.txt",
        {
            "month": month,
            "places": places,
            "site": settings.SITE_NAME,
            "home": home_url(subscriber.language),
            "unsubscribe_url": unsubscribe,
        },
    )
    names = comma(p["name"] for p in places[:2])
    try:
        EmailMessage(
            settings.EMAIL_SUBJECT_PREFIX
            + _("Where to go in %(month)s: %(names)s and more") % {"month": month, "names": names},
            body,
            None,
            [subscriber.email],
            headers={
                "List-Unsubscribe": f"<{unsubscribe}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            },
            headings=[f"{p['name'].upper()}, {p['country_name']}" for p in places],
        ).send()
    except Exception:  # noqa: BLE001
        log.exception("Could not send the newsletter to %s", subscriber.pk)
        return False
    return True


def _letter(to: str, subject: str, body: str, unsubscribe: str = "") -> bool:
    text = body.strip() + "\n"
    headers = {}
    if unsubscribe:
        text += "\n-- \n" + _("To stop it: %(url)s") % {"url": unsubscribe} + "\n"
        headers = {
            "List-Unsubscribe": f"<{unsubscribe}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        }
    try:
        EmailMessage(
            settings.EMAIL_SUBJECT_PREFIX + subject, text, None, [to], headers=headers
        ).send()
    except Exception:  # noqa: BLE001
        log.exception("Could not send a written newsletter")
        return False
    return True


@to_subscriber
def newsletter_written(subscriber, issue: dict) -> bool:
    """A newsletter someone wrote (travel/office.py), in the subscriber's
    language where the issue has it, in English otherwise."""
    own = (issue.get("translations") or {}).get(language_of(subscriber.language)) or issue
    unsubscribe = settings.SITE_URL + reverse(
        "travel:newsletter_unsubscribe", args=[newsletter_unsubscribe_token(subscriber)]
    )
    return _letter(subscriber.email, own["subject"], own["body"], unsubscribe)


def newsletter_test(to: str, issue: dict) -> bool:
    return _letter(to, "[test] " + issue["subject"], issue["body"])


def _owners() -> list[str]:
    from django.contrib.auth import get_user_model

    owners = get_user_model().objects.filter(is_superuser=True, is_active=True).exclude(email="")
    return sorted(set(owners.values_list("email", flat=True)))


def signup_alert(subject: str, lines: list[str]) -> bool:
    """Tell the site owner (SIGNUP_ALERTS_TO) about a new waiting-list entry
    or account. With nothing set, the site's superusers hear instead, at the
    address on their account, so the alert works before the server is told."""
    to = settings.SIGNUP_ALERTS_TO or _owners()
    if not to:
        return False
    try:
        send_mail(
            settings.EMAIL_SUBJECT_PREFIX + subject,
            "\n".join(lines) + "\n",
            None,
            to,
        )
    except Exception:  # noqa: BLE001
        log.exception("Could not send signup alert %r", subject)
        return False
    return True


# --- Tips (travel/tips.py) ----------------------------------------------------


def _path(url) -> str:
    """The part of one of our own addresses after the host, for a push."""
    url = str(url or "")
    return url[len(settings.SITE_URL) :] if url.startswith(settings.SITE_URL + "/") else ""


def _plain(
    to_user, subject: str, template: str, context: dict, title: str = "", icon: str = "page"
) -> bool:
    """An email outside a web request (the connector sends these too)."""
    _tell(to_user, "people", subject, _path(context.get("url")), title=title, icon=icon)
    if not to_user.email:
        return False
    body = render_to_string(template, {**context, "to": to_user})
    try:
        send_mail(settings.EMAIL_SUBJECT_PREFIX + subject, body, None, [to_user.email])
    except Exception:  # noqa: BLE001 - email trouble must not block the action
        log.exception("Could not send %r to user %s", subject, to_user.pk)
        return False
    return True


def tip_asked(req) -> bool:
    from . import countries

    name = display_name(req.asker)
    with speaking(req.asked):
        where = countries.name(req.country)
        return _plain(
            req.asked,
            _("%(name)s asks what you'd recommend in %(where)s") % {"name": name, "where": where},
            "travel/email/tip_asked.txt",
            {
                "name": name,
                "where": comma([req.city, where]) if req.city else where,
                "message": req.message,
                "url": site_url(reverse("travel:history_friends")),
            },
            title=_("Tips from friends"),
            icon="chat",
        )


def tip_answered(tip) -> bool:
    from . import countries

    name = display_name(tip.author)
    with speaking(tip.request.asker):
        where = countries.name(tip.country)
        return _plain(
            tip.request.asker,
            _("%(name)s answered about %(where)s") % {"name": name, "where": where},
            "travel/email/tip_answered.txt",
            {
                "name": name,
                "where": where,
                "tip": tip,
                "url": site_url(reverse("travel:history_friends")),
            },
            title=_("Tips from friends"),
            icon="chat",
        )


# --- Travel-day notes (travel/notes.py) ---------------------------------------


def _to_address(email: str, subject: str, body: str, stop_url: str = "") -> bool:
    headers = (
        {"List-Unsubscribe": f"<{stop_url}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
        if stop_url
        else {}
    )
    message = EmailMessage(
        settings.EMAIL_SUBJECT_PREFIX + subject, body, None, [email], headers=headers
    )
    try:
        message.send()
    except Exception:  # noqa: BLE001 - email trouble must not block the action
        log.exception("Could not send %r", subject)
        return False
    return True


def _note_url(recipient) -> str:
    from . import notes

    return site_url(reverse("travel:travel_notes_answer", args=[notes.token(recipient)]))


def note_ask(recipient) -> bool:
    """The one email someone gets before they've said yes."""
    owner = recipient.owner
    with speaking(owner):
        name = display_name(owner)
        body = render_to_string(
            "travel/email/note_ask.txt",
            {"to_name": recipient.name, "name": name, "url": _note_url(recipient)},
        )
        subject = _("%(name)s would like to tell you when they travel") % {"name": name}
        return _to_address(recipient.email, subject, body)


def travel_note(recipient, text: str, template: str, context: dict) -> bool:
    """One note to one person. The caller has set the language."""
    stop = _note_url(recipient)
    body = render_to_string(
        template,
        {
            **context,
            "to_name": recipient.name,
            "name": display_name(recipient.owner),
            "text": text,
            "stop_url": stop,
        },
    )
    return _to_address(recipient.email, text, body, stop)


def day_before_email(user, where: str, content: dict) -> bool:
    """To the traveller, the day before a stay starts. The caller has set the
    language."""
    if not user.email:
        return False
    stop = site_url(reverse("travel:unsubscribe", args=[unsubscribe_token(user, "before")]))
    body = render_to_string(
        "travel/email/day_before.txt",
        {
            **content,
            "to": user,
            "where": where,
            "todo_url": site_url(reverse("travel:todo")),
            "notes_url": site_url(reverse("travel:history_now")),
            "unsubscribe_url": stop,
        },
    )
    subject = _("Tomorrow: %(place)s") % {"place": where}
    left = [f for f in content.get("todo", ()) if f.state == f.State.OPEN]
    text = f"{subject}."
    if left:
        text += " " + ngettext(
            "%(count)s thing is still to do.", "%(count)s things are still to do.", len(left)
        ) % {"count": len(left)}
    at = vee.write(
        user,
        "trips",
        text,
        items=[{"kind": "stay", "id": content["stay"].pk}],
        links=[
            vee.link(
                f.title,
                reverse("travel:todo_detail", args=[f.code]),
                day_month(f.due) if f.due else "",
                "check",
                f"to-do {f.pk}",
            )
            for f in left
        ],
        urgent=True,
        once=f"stay {content['stay'].pk} {content['stay'].start_date}",
    )
    push.tell(user, "trips", subject, at or reverse("travel:todo"))
    return _to_address(user.email, subject, body, stop)


# --- Where friends are (travel/whereabouts.py) ---------------------------------


def _friends_urls(user) -> dict:
    return {
        "now_url": site_url(reverse("travel:history_now")),
        "unsubscribe_url": site_url(
            reverse("travel:unsubscribe", args=[unsubscribe_token(user, "friends")])
        ),
    }


def friend_moved(user, friend: dict, close: str) -> bool:
    """To a follower: someone they follow is in another country now. `close`
    is "same" (the reader's own country), "near" or "". The caller has set
    the language."""
    if not user.email:
        return False
    said = {"name": friend["name"], "city": friend["city"], "country": friend["country_name"]}
    if close == "same":
        subject = _("%(name)s is in %(country)s too") % said
        line = _("%(name)s is in %(city)s, %(country)s: the same country as you.") % said
    elif close == "near":
        subject = _("%(name)s is near you, in %(country)s") % said
        line = _("%(name)s is in %(city)s, %(country)s: not far from where you are.") % said
    else:
        subject = _("%(name)s is in %(country)s") % said
        line = _("%(name)s is in %(city)s, %(country)s.") % said
    urls = _friends_urls(user)
    _tell(
        user,
        "friends",
        subject,
        reverse("travel:history_now"),
        title=_("Where friends are now"),
        text=line,
        icon="people",
    )
    body = render_to_string(
        "travel/email/friend_moved.txt", {"line": line, "note": friend.get("note", ""), **urls}
    )
    return _to_address(user.email, subject, body, urls["unsubscribe_url"])


def friends_nearby(user, spot: dict, there: list[tuple[dict, str]]) -> bool:
    """To someone who has just reached a country: who they follow that is
    there ("same") or near. The caller has set the language."""
    if not user.email:
        return False
    rows = [
        (
            _("%(name)s is in %(city)s") % {"name": f["name"], "city": f["city"]}
            if close == "same"
            else _("%(name)s is in %(city)s, %(country)s")
            % {"name": f["name"], "city": f["city"], "country": f["country_name"]}
        )
        for f, close in there
    ]
    subject = ngettext(
        "%(count)s friend is near you in %(country)s",
        "%(count)s friends are near you in %(country)s",
        len(rows),
    ) % {"count": len(rows), "country": spot["country_name"]}
    line = _("You're in %(country)s. So are these people, or they're not far:") % {
        "country": spot["country_name"]
    }
    urls = _friends_urls(user)
    page = reverse("travel:history_now")
    _tell(
        user, "friends", subject, page, links=[vee.link(row, page, icon="people") for row in rows]
    )
    body = render_to_string("travel/email/friends_nearby.txt", {"line": line, "rows": rows, **urls})
    return _to_address(user.email, subject, body, urls["unsubscribe_url"])


# --- The bucket list (travel/bucket.py) ----------------------------------------


def _adventure_url(adventure) -> str:
    return site_url(reverse("travel:adventure_detail", args=[adventure.code]))


def adventure_invited(interest) -> bool:
    """To someone the owner asked along on an adventure."""
    adventure = interest.adventure
    name = display_name(adventure.owner)
    with speaking(interest.user):
        return _plain(
            interest.user,
            _("%(name)s asks if you'd join: %(title)s") % {"name": name, "title": adventure.title},
            "travel/email/adventure_invited.txt",
            {"name": name, "adventure": adventure, "url": _adventure_url(adventure)},
            title=adventure.title,
        )


def list_invited(member) -> bool:
    """To someone asked onto a shared list of adventures. The list's name is
    the one thing of it the email carries."""
    shared_list = member.shared_list
    name = display_name(member.invited_by or shared_list.owner)
    with speaking(member.user):
        return _plain(
            member.user,
            _("%(name)s asks you onto a list: %(title)s")
            % {"name": name, "title": shared_list.name},
            "travel/email/list_invited.txt",
            {
                "name": name,
                "title": shared_list.name,
                "url": site_url(reverse("travel:adventure_lists")),
            },
            title=shared_list.name,
        )


def list_joined(member) -> bool:
    """To a list's owner, when someone joins with its invite link."""
    shared_list = member.shared_list
    name = display_name(member.user)
    with speaking(shared_list.owner):
        return _plain(
            shared_list.owner,
            _("%(name)s joined your list: %(title)s") % {"name": name, "title": shared_list.name},
            "travel/email/list_joined.txt",
            {
                "name": name,
                "title": shared_list.name,
                "url": site_url(reverse("travel:adventure_list", args=[shared_list.code])),
            },
            title=shared_list.name,
        )


def decision_shared(share) -> bool:
    """To someone asked to compare a decision's options. The title is the
    one thing of the decision the email carries."""
    decision = share.decision
    name = display_name(decision.owner)
    with speaking(share.user):
        return _plain(
            share.user,
            _("%(name)s asks what you think: %(title)s") % {"name": name, "title": decision.title},
            "travel/email/decision_shared.txt",
            {
                "name": name,
                "title": decision.title,
                "url": site_url(reverse("travel:decision_detail", args=[decision.code])),
            },
            title=decision.title,
        )


def adventure_joined(interest) -> bool:
    """To the owner, when someone says they'd join."""
    adventure = interest.adventure
    name = display_name(interest.user)
    with speaking(adventure.owner):
        return _plain(
            adventure.owner,
            _("%(name)s would join: %(title)s") % {"name": name, "title": adventure.title},
            "travel/email/adventure_joined.txt",
            {
                "name": name,
                "adventure": adventure,
                "note": interest.note,
                "url": _adventure_url(adventure),
            },
            title=adventure.title,
        )
