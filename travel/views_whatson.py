"""What's on: events and meetups near where you are and where you're going."""

from urllib.parse import urlencode

from django import forms
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.http import require_http_methods

from . import countries, forms_json, leads, office, pagedata, providers, services, testset, whatson
from .forms import PlacePickerMixin
from .geocoding import get_or_create_place
from .models_whatson import Happening
from .pages import render_page, url
from .services import NotFound, ServiceError

Kind = Happening.Kind


class HappeningForm(PlacePickerMixin, forms.ModelForm):
    class Meta:
        model = Happening
        fields = [
            "kind",
            "title",
            "starts",
            "ends",
            "time",
            "summary",
            "price",
            "url",
            "organiser",
            "audience",
        ]
        widgets = {
            "starts": forms.DateInput(attrs={"type": "date"}),
            "ends": forms.DateInput(attrs={"type": "date"}),
            "summary": forms.Textarea(attrs={"rows": 3}),
            "audience": forms.RadioSelect,
        }
        help_texts = {
            "title": _l("“Coffee and a walk on Saturday”, “Fête de la Musique”."),
            "ends": _l("Leave empty if it's one day."),
            "url": _l("Where people can read more. Needed for an event, optional for a meetup."),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ends"].required = False
        self.fields["audience"].required = False

    def clean(self):
        cleaned = super().clean()
        self.place_data = self.clean_place(cleaned)
        return cleaned

    def _post_clean(self):
        # Saved through whatson.add, which sets the place's fields.
        pass


def row(user, h: Happening, liked, provider=None) -> dict:
    mine = h.added_by_id == user.pk
    names = whatson.who(user, h) if h.is_meetup else []
    return {
        "id": h.pk,
        "title": h.title,
        "kind": h.kind,
        "summary": h.summary,
        "venue": h.venue,
        "city": h.city,
        "starts": h.starts.isoformat(),
        "ends": h.ends.isoformat(),
        "time": h.time,
        "price": h.price,
        "url": h.url,
        # Events go by a counting address; a meetup's link is the host's own.
        "open": url("whats_on_open", h.pk) if h.url and not h.is_meetup and not mine else h.url,
        "claimable": providers.claimable(provider, h),
        "liked": h.kind in liked,
        "mine": mine,
        "by": h.added_by.person.name if h.is_meetup and h.added_by_id else "",
        "from_traveller": h.by == Happening.By.PERSON and not h.is_meetup and not h.organiser,
        "organiser": "" if h.is_meetup else h.organiser,
        "featured": whatson.featured(h),
        "friends_only": h.is_meetup and h.audience == "friends",
        "people": getattr(h, "people", 0),
        "names": names,
        "in": bool(names) and not mine,
    }


def _act(request):
    user, do, pk = request.user, request.POST.get("do", ""), request.POST.get("id", "")
    if do == "kinds":
        whatson.set_likes(user, request.POST.getlist("kind"))
        messages.success(request, _("Saved. Those come first from now on."))
    elif do == "join":
        h = whatson.join(user, pk)
        messages.success(request, _("You're in for “%(title)s”.") % {"title": h.title})
    elif do == "leave":
        whatson.join(user, pk, yes=False)
    elif do == "remove":
        whatson.remove(user, pk)
        messages.info(request, _("Taken off."))
    elif do == "claim":
        providers.claim(user, pk)
        messages.success(
            request, _("Thanks. We'll check it's yours and you'll see it on your organiser page.")
        )
    elif do == "report":
        whatson.report(user, pk)
        messages.info(request, _("Thanks. We'll take a look."))
    else:
        raise Http404


@login_required
@require_http_methods(["GET", "POST"])
def whats_on(request):
    user = request.user
    if request.method == "POST":
        try:
            _act(request)
        except services.NotFound as exc:
            raise Http404 from exc
        except services.ServiceError as exc:
            messages.error(request, str(exc))
        return redirect(url("whats_on"))
    liked = whatson.likes(user)
    today = timezone.localdate()
    provider = providers.of(user)
    found = whatson.for_user(user, today)
    providers.shown(user, {h.pk: h for _spot, rows in found for h in rows}.values())
    places = [
        {
            "city": spot.city,
            "country": countries.name(spot.place.country),
            "dates": pagedata.dates(spot.stay) if spot.stay else "",
            "home": spot.stay is None,
            "now": spot.start <= today,
            "days": (spot.start - today).days,
            "url": url("stay_detail", spot.stay.code) if spot.stay else "",
            "events": [row(user, h, liked, provider) for h in rows],
        }
        for spot, rows in found
    ]
    return render_page(
        request,
        "plans/WhatsOn",
        {
            "places": places,
            "kinds": [[k, str(label)] for k, label in Kind.choices],
            "liked": liked,
            "urls": {
                "add": url("whats_on_add"),
                "meetup": url("whats_on_add") + "?kind=meetup",
                "new_stay": url("stay_create"),
                "profile": url("profile"),
                "provider": url("provider"),
            },
            "provider": bool(provider),
        },
        title=_("What's on"),
    )


@login_required
@require_http_methods(["GET", "POST"])
def whats_on_add(request):
    meetup = (request.POST.get("kind") or request.GET.get("kind")) == Kind.MEETUP
    form = HappeningForm(
        request.POST or None, initial={"kind": Kind.MEETUP if meetup else Kind.MUSIC}
    )
    if request.method == "POST" and form.is_valid():
        try:
            place = get_or_create_place(form.place_data) if form.place_data else None
            h = whatson.add(request.user, place, form.cleaned_data)
            messages.success(
                request,
                _("Your meetup is up. You'll see here who's in.") if h.is_meetup else _("Added."),
            )
            return redirect(url("whats_on"))
        except services.ServiceError as exc:
            form.add_error(None, str(exc))
    heading = _("Host a meetup") if meetup else _("Add an event")
    return render_page(
        request,
        "plans/WhatsOnForm",
        {
            "heading": heading,
            "meetup": meetup,
            "form": forms_json.describe(form),
            "cancel": url("whats_on"),
        },
        title=heading,
        status=422 if form.is_bound else 200,
    )


@login_required
def whats_on_open(request, pk):
    """Send someone on to an event's own page, counting that they went."""
    try:
        return redirect(providers.open_link(request.user, pk))
    except NotFound as exc:
        raise Http404 from exc


@login_required
@require_http_methods(["GET", "POST"])
def provider(request):
    """A business's own page: its events, how often each was shown, and
    featuring."""
    user = request.user
    mine = providers.of(user)
    if request.method == "POST":
        do = request.POST.get("do")
        try:
            if do == "register":
                providers.register(user, request.POST.get("name"), request.POST.get("website"))
                messages.success(request, _("Saved."))
            elif do == "ask" and mine:
                providers.ask_to_feature(user, request.POST.get("id"))
                messages.success(request, _("Asked. We'll get back to you by email."))
            else:
                raise Http404
        except NotFound as exc:
            raise Http404 from exc
        except ServiceError as exc:
            messages.error(request, str(exc))
        return redirect(url("provider"))
    from django.conf import settings

    from . import billing

    offer = providers.offer()
    return render_page(
        request,
        "plans/Provider",
        {
            "provider": providers.page(mine) if mine else None,
            "price": providers.price_text(),
            "days": settings.FEATURE_DAYS,
            "checkout": {
                **offer,
                "token": settings.PADDLE_CLIENT_TOKEN,
                "sandbox": settings.PADDLE_ENV == "sandbox",
                "ref": billing.checkout_ref(user),
                "email": user.email,
            }
            if offer and mine
            else None,
            "just_paid": request.GET.get("paid") == "1",
            "urls": {"add": url("whats_on_add"), "whats_on": url("whats_on")},
        },
        title=_("Your events"),
    )


@login_required
def demand(request):
    """Where travellers are heading, as totals (travel.insights). For the
    people who run the site."""
    if not office.allowed(request.user):
        raise Http404
    from . import insights

    d = insights.demand()
    if request.GET.get("format") == "csv":
        import csv

        from django.http import HttpResponse

        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="demand-{d["as_of"]}.csv"'
        csv.writer(response).writerows(insights.csv_rows(d))
        return response
    return render_page(request, "Demand", d, title="Demand")


@login_required
def business(request):
    """The owner's figures (travel.business). Superusers only; to anyone else
    the page does not exist."""
    if not office.allowed(request.user):
        raise Http404
    from . import business as figures

    return render_page(
        request,
        "Business",
        {"now": figures.metrics(), "weeks": figures.history(), "demand_url": url("demand")},
        title="Business",
    )


@login_required
def go(request, kind, code):
    """Count a click on a partner link, then send the person on. Only for
    their own stay, and only to the address built from the settings."""
    from . import affiliate
    from .models import Stay

    stay = Stay.objects.filter(code=code, person__user=request.user).select_related("place").first()
    url = affiliate.click(request.user, kind, stay) if stay else None
    if url is None:
        raise Http404
    return redirect(url)


@login_required
@require_http_methods(["GET", "POST"])
def office_view(request):
    """The approval queue: what agents proposed, for a person to decide."""
    if not office.allowed(request.user):
        raise Http404
    if request.method == "POST":
        do, pk = request.POST.get("do"), request.POST.get("id")
        try:
            if do in ("approve", "decline"):
                p = office.decide(request.user, pk, do == "approve", request.POST.get("note", ""))
                messages.success(request, p.result or p.get_status_display())
            elif do == "done":
                office.done(request.user, pk, request.POST.get("result", ""))
            elif do == "test":
                messages.success(request, office.test_issue(request.user, pk))
            elif do in ("test_on", "test_off"):
                messages.success(request, testset.turn(request.user, do == "test_on"))
            elif do in ("test_ai_on", "test_ai_off"):
                messages.success(request, testset.turn_ai(request.user, do == "test_ai_on"))
            elif do == "test_reset":
                messages.success(request, testset.reset(request.user))
            elif do == "test_link":
                who = request.POST.get("username", "")
                request.session["test_link"] = {
                    "username": who,
                    "url": testset.link(request.user, who),
                }
            elif do == "events_limit":
                name = request.POST.get("username", "")
                who = office.account(name) if name else None
                messages.success(
                    request, office.event_limit(request.user, request.POST.get("number"), who)
                )
                if who:
                    return redirect(url("office") + "?" + urlencode({"q": who.get_username()}))
            elif do in ("suspend", "restore", "free", "unfree", "invite", "uninvite"):
                who = office.account(request.POST.get("username"))
                if do in ("suspend", "restore"):
                    said = office.suspend(request.user, who, do == "suspend")
                elif do in ("invite", "uninvite"):
                    said = office.invite(
                        request.user, who, request.POST.get("feature"), do == "invite"
                    )
                else:
                    said = office.free_access(request.user, who, do == "free")
                messages.success(request, said)
                return redirect(url("office") + "?" + urlencode({"q": who.get_username()}))
        except (ServiceError, NotFound) as exc:
            messages.error(request, str(exc))
        return redirect("travel:office")
    q = request.GET.get("q", "").strip()
    props = {
        **office.queue(request.user),
        "leads": leads.counts() if leads.owns(request.user) else None,
        "reports": office.reports(),
        "business_url": url("business"),
        "q": q,
        "accounts": office.accounts(q, request.user),
        "limits": office.limits(),
        # Shown once: the link works once, and is gone from the page on a reload.
        "test_accounts": (
            {**testset.state(), "link": request.session.pop("test_link", None)}
            if testset.may_run(request.user)
            else None
        ),
    }
    return render_page(request, "Office", props, title="Back office")


@login_required
@require_http_methods(["GET", "POST"])
def office_joining(request):
    """The waiting list and the businesses that want to be a partner, for the
    site's owner alone (travel.leads)."""
    me = request.user
    if not leads.owns(me):
        raise Http404
    if request.method == "POST":
        do, pk = request.POST.get("do"), request.POST.get("id")
        try:
            if do in ("invite", "invite_again"):
                said = leads.invite(me, pk, do == "invite_again")
            elif do == "invite_address":
                said = leads.invite_address(
                    me, request.POST.get("email"), request.POST.get("language", "")
                )
            elif do in ("aside", "waiting"):
                said = leads.set_person(me, pk, do)
            else:
                said = leads.set_partner(me, pk, do)
            messages.success(request, said)
        except (ServiceError, NotFound) as exc:
            messages.error(request, str(exc))
        return redirect(request.get_full_path())
    return render_page(
        request, "OfficeJoining", leads.page(request.GET), title="Waiting list and partners"
    )


def test_sign_in(request, token):
    """A one-time link into one made-up test account (travel/testset.py).
    Anything wrong with it reads as a page that isn't there."""
    user = testset.redeem(token)
    if user is None:
        raise Http404
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.set_expiry(testset.HOURS * 3600)
    return redirect("travel:timeline")
