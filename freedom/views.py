"""The pages. For anyone who isn't invited, signed out included, every address
here is one that doesn't exist: not found, and no sign-in page first.

What the pages say after saving never has a name or an amount in it: those
messages wait in the session, which is stored as it is."""

from functools import wraps

from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from travel import assets, plug
from travel.currencies import CURRENCIES
from travel.dates import write
from travel.language import amount, amount_box
from travel.pages import render_page
from travel.services import ServiceError

from . import checks, goal, imports, seal, worth
from .models import Check, CheckValue, Goal, Holding

SCRIPT = "src/freedom/index.tsx"


def page(request, component: str, props: dict, title: str, status: int = 200):
    return render_page(
        request, component, props, title=title, status=status, module=assets.module(SCRIPT)
    )


def private(view):
    """Invited, with a key that fits, and kept by no browser or proxy."""

    @wraps(view)
    def inner(request, *args, **kwargs):
        if "freedom" not in {p.key for p in plug.open_to(request.user)}:
            raise Http404
        # An error is emailed to whoever runs the site, with what was posted. Not this.
        request.sensitive_post_parameters = "__ALL__"
        if seal.key_fits():
            response = view(request, *args, **kwargs)
        else:
            response = page(request, "Locked", {}, _("Net worth"), 503)
        response["Cache-Control"] = "private, no-store"
        return response

    return inner


def _row(h: Holding) -> dict:
    return {
        "code": h.code,
        "name": h.name,
        "currency": h.currency,
        "kind": h.kind,
        "kind_label": h.get_kind_display(),
        "counts": h.counts,
        "locked_until": h.locked_until.isoformat() if h.locked_until else "",
        "locked_label": write(h.locked_until, "j M Y") if h.locked_until else "",
        "closed": h.closed,
    }


def _state(s: checks.State) -> dict:
    """One check, for the figures, the chart and the table. Numbers, not text:
    the page writes them as the reader does."""
    number = lambda n: None if n is None else float(n)  # noqa: E731
    return {
        "url": reverse("freedom:check_edit", args=[s.check.code]),
        "date": s.check.date.isoformat(),
        "label": write(s.check.date, "j M Y"),
        "total": number(s.total),
        "kinds": {k: number(v) for k, v in s.by_kind.items()},
        "free": number(s.free),
        "change": number(s.change),
        "new_money": number(s.new_money),
        "market": number(s.market),
        "only_one": s.only_one,
        "note": s.check.note or "",
    }


def _goal(user, history) -> dict | None:
    """The goal as the page shows it."""
    found = goal.standing(user, history)
    if found is None:
        return None
    number = lambda n: None if n is None else float(n)  # noqa: E731
    g = found.goal
    return {
        "amount": number(g.amount),
        "currency": g.currency,
        "have": number(found.have),
        "from_label": write(found.day, "j M Y") if found.day else "",
        "age": found.age if found.old else 0,
        "monthly": number(g.monthly),
        "target_label": write(g.target_date, "j M Y") if g.target_date else "",
        "target_date": g.target_date.isoformat() if g.target_date else "",
        "ways": [
            {
                "yearly": number(w.yearly),
                "months": w.months,
                "label": write(w.day, "F Y") if w.day else "",
                "needed": number(w.needed),
            }
            for w in found.ways
        ],
        "share": number(g.share),
        "pays": number(found.pays),
        "living": number(found.living),
        "living_from": found.living_from,
        "average_months": found.spent.months,
        "partly": found.spent.partly,
        "income": number(g.income),
        "left_by_living": number(found.left_by_living),
        "left_by_budget": number(found.left_by_budget),
        "left_last_month": number(found.left_last_month),
        "targets": [
            {"label": write(t.date, "j M Y"), "amount": number(t.amount)} for t in goal.targets(g)
        ],
        "line": [
            {
                "date": p["day"].isoformat(),
                "label": write(p["day"], "M Y"),
                **{k: number(p.get(k)) for k in ("have", "low", "high")},
            }
            for p in goal.line(found, history)
        ],
    }


@private
@require_GET
def worth_page(request):
    history = checks.history(request.user)
    every = Check.objects.filter(owner=request.user).count()
    return page(
        request,
        "Worth",
        {
            "holdings": [{**_row(h), "used": worth.used(h)} for h in worth.holdings(request.user)],
            "kinds": [[value, str(label)] for value, label in Holding.Kind.choices],
            "currencies": sorted(CURRENCIES),
            "home": request.user.profile.home_currency,
            "account_url": reverse("freedom:account"),
            "check_url": reverse("freedom:check"),
            "currency": history[-1].currency if history else request.user.profile.home_currency,
            "checks": [_state(s) for s in history],
            # Those in another main currency, of a day with no rate.
            "not_shown": every - len(history),
            "check_due": goal.check_is_due(request.user),
            "goal_url": reverse("freedom:goal"),
            "goal": _goal(request.user, history),
            "closed_goals": [
                {
                    "id": g.pk,
                    "amount": float(g.amount),
                    "currency": g.currency,
                    "closed": write(g.closed, "j M Y"),
                }
                for g in Goal.objects.filter(owner=request.user, closed__isnull=False)
            ],
            "import_url": reverse("freedom:import"),
            "imports": [
                {
                    "code": x["code"],
                    "checks": x["checks"],
                    "made": write(timezone.localdate(x["made"]), "j M Y"),
                    "first": write(x["first"], "j M Y"),
                    "last": write(x["last"], "j M Y"),
                }
                for x in imports.held(request.user)
            ],
        },
        _("Net worth"),
    )


@private
@require_http_methods(["GET", "POST"])
def check(request, code=""):
    """Add a check, change one or delete it. What is wrong is shown on the form
    itself, with everything typed still there."""
    user, post = request.user, request.POST
    found = None
    if code:
        found = Check.objects.filter(owner=user, code=code).first()
        if found is None:
            raise Http404
    wrong: dict = {}
    same_day = ""
    if request.method == "POST":
        if post.get("do") == "remove" and found:
            checks.remove(user, code)
            messages.success(request, _("Check deleted."))
            return redirect("freedom:worth")
        given = {
            h.code: checks.Given(
                post.get(f"amount-{h.code}"),
                post.get(f"value-{h.code}"),
                f"out-{h.code}" in post,
            )
            for h in worth.holdings(user)
            if f"amount-{h.code}" in post
        }
        try:
            checks.save(
                user, post.get("date"), given, post.get("new_money", ""), post.get("note", ""), code
            )
        except checks.Problems as exc:
            wrong = {**exc.by_line, "": str(exc)}
            # A day that has its check already: the way to that one.
            day = post.get("date", "")
            other = Check.objects.filter(owner=user, date=day) if checks.is_day(day) else None
            if other is not None and (there := other.exclude(code=code).first()):
                same_day = reverse("freedom:check_edit", args=[there.code])
        except ServiceError as exc:
            wrong = {"": str(exc)}
        else:
            messages.success(request, _("Saved."))
            return redirect("freedom:worth")
    currency = found.currency if found else user.profile.home_currency
    held = {v.holding_id: v for v in found.values.all()} if found else {}
    last = {} if found else checks.last_amounts(user)
    lines = []
    for h in worth.holdings(user):
        if h.closed and h.pk not in held:
            continue
        old, value, since = held.get(h.pk), "", ""
        amount = old.amount if old else None
        if old and old.rate_source == CheckValue.Source.TYPED:
            value = amount_box(old.value, currency)
        if h.pk in last:
            amount, since = last[h.pk][0], write(last[h.pk][1], "j M Y")
        shown = {
            "amount": amount_box(amount, h.currency),
            "value": value,
            "out": bool(found and old is None),
        }
        if request.method == "POST":
            shown = {
                "amount": post.get(f"amount-{h.code}", ""),
                "value": post.get(f"value-{h.code}", ""),
                "out": f"out-{h.code}" in post,
            }
            # Still last month's, unless it was changed before sending.
            if h.pk not in last or shown["amount"] != amount_box(amount, h.currency):
                since = ""
        offer = None
        if h.kind == Holding.Kind.OWED and not found:
            offer = checks.lent(user, h.currency)
        lines.append(
            {
                **_row(h),
                **shown,
                "since": since,
                "error": wrong.get(h.code, ""),
                "lent": amount_box(offer, h.currency),
            }
        )
    typed = request.method == "POST"
    title = _("Change this check") if found else _("This month's check")
    return page(
        request,
        "Check",
        {
            "title": title,
            "back": reverse("freedom:worth"),
            "currency": currency,
            "today": timezone.localdate().isoformat(),
            "date": post.get("date", "")
            if typed
            else (found.date if found else timezone.localdate()).isoformat(),
            "new_money": post.get("new_money", "")
            if typed
            else amount_box(found.new_money if found else None, currency),
            "note": post.get("note", "") if typed else (found.note or "" if found else ""),
            "first": not Check.objects.filter(owner=user).exists(),
            "lines": lines,
            "error": wrong.get("", ""),
            "given_total": amount_box(found.given_total if found else None, currency),
            "new_money_error": wrong.get("new_money", ""),
            "is_new": found is None,
            "same_day_url": same_day,
        },
        title,
        422 if wrong else 200,
    )


@private
@require_POST
def account(request):
    """Add an account, change it, move it, close it or remove it."""
    post, do = request.POST, request.POST.get("do", "save")
    code = post.get("code", "")
    try:
        if do == "remove":
            worth.remove(request.user, code)
            messages.success(request, _("Account removed."))
        elif do in ("up", "down"):
            worth.move(request.user, code, do == "up")
        elif do in ("close", "open"):
            worth.save(request.user, closed=do == "close", code=code)
            messages.success(
                request, _("Account closed.") if do == "close" else _("Account open again.")
            )
        else:
            worth.save(
                request.user,
                name=post.get("name", ""),
                currency=post.get("currency", ""),
                kind=post.get("kind", "") or None,
                counts="counts" in post,
                locked_until=post.get("locked_until", ""),
                code=code,
            )
            messages.success(request, _("Saved."))
    except ServiceError as exc:
        messages.error(request, str(exc))
    return redirect("freedom:worth")


def _said(request) -> dict[str, dict]:
    """What the form says of the accounts that are new, by name."""
    post, out = request.POST, {}
    for key, name in post.items():
        if key.startswith("name-") and key[5:].isdigit():
            kind = post.get(f"kind-{key[5:]}", "")
            currency = post.get(f"currency-{key[5:]}", "")
            out[name] = {"skip": True} if kind == "skip" else {"kind": kind, "currency": currency}
    return out


def _guess(sheet: imports.Sheet, name: str) -> dict:
    """Something to start from for a new account; the page asks about each."""
    figures = [
        imports.number(r.value or r.amount or "")
        for r in sheet.rows
        if r.account.casefold() == name.casefold()
    ]
    below = [f < 0 for f in figures if f]
    return {"kind": Holding.Kind.DEBT if below and all(below) else Holding.Kind.INVESTED}


@private
@require_http_methods(["GET", "POST"])
def import_page(request):
    """Earlier months from a list: paste, look, save. Nothing is kept between
    the steps; the page sends the whole list along each time."""
    user, post, do = request.user, request.POST, request.POST.get("do", "look")
    if request.method == "POST" and do == "undo":
        try:
            imports.undo(user, post.get("code", ""))
            messages.success(request, _("The import was taken out again."))
        except ServiceError as exc:
            messages.error(request, str(exc))
        return redirect("freedom:worth")
    pasted, own = post.get("text", ""), post.get("figures") == "own"
    error, found, said = "", None, {}
    if request.method == "POST":
        try:
            sheet, said = imports.parse(pasted, own), _said(request)
            found = imports.look(user, sheet, said)
            if found.unknown:
                said |= {name: _guess(sheet, name) for name in found.unknown}
                found = imports.look(user, sheet, said)
            if do == "save":
                imports.save(user, sheet, said, post.get("token", ""), "accept" in post)
                messages.success(request, _("Saved."))
                return redirect("freedom:worth")
        except ServiceError as exc:
            error = str(exc)
    number = lambda n: None if n is None else float(n)  # noqa: E731
    main = user.profile.home_currency
    return page(
        request,
        "Import",
        {
            "back": reverse("freedom:worth"),
            "text": pasted,
            "own": own,
            "currency": main,
            "error": error,
            "kinds": [[value, str(label)] for value, label in Holding.Kind.choices],
            "currencies": sorted(CURRENCIES),
            "accounts": [
                {
                    "name": name,
                    "kind": "skip" if about.get("skip") else str(about.get("kind") or "invested"),
                    "currency": about.get("currency") or main,
                }
                for name, about in said.items()
            ],
            "preview": found
            and {
                "token": found.token,
                "off": len(found.off),
                "problems": found.problems[:40],
                "more_problems": max(len(found.problems) - 40, 0),
                "days": [
                    {
                        "date": d.date.isoformat(),
                        "label": write(d.date, "j M Y"),
                        "given": number(d.given),
                        "sum": number(d.sum),
                        "difference": number(d.difference),
                        "off": d.off,
                        "lines": [
                            {
                                "name": x.holding.name,
                                "worth": number(x.worth),
                                "amount": number(x.amount),
                                "currency": x.holding.currency,
                            }
                            for x in d.lines
                        ],
                    }
                    for d in found.days
                ],
            },
        },
        _("Add earlier months"),
        422 if error else 200,
    )


GOAL_FIELDS = (
    "amount", "monthly", "target_date", "low", "high", "share", "living", "income",
)  # fmt: skip


@private
@require_http_methods(["GET", "POST"])
def goal_page(request):
    """Set the goal, change it, put it aside, or delete one put aside."""
    user, post, wrong = request.user, request.POST, {}
    if request.method == "POST":
        do = post.get("do", "save")
        try:
            if do == "close":
                goal.close(user)
                messages.success(request, _("Goal closed."))
            elif do == "remove":
                goal.remove(user, post.get("id", ""))
                messages.success(request, _("Goal deleted."))
            else:
                goal.save(user, **{k: post.get(k, "") for k in GOAL_FIELDS})
                messages.success(request, _("Saved."))
            return redirect("freedom:worth")
        except checks.Problems as exc:
            wrong = exc.by_line
        except ServiceError as exc:
            messages.error(request, str(exc))
            return redirect("freedom:worth")
    held = goal.current(user)
    currency = held.currency if held else user.profile.home_currency
    today = timezone.localdate()

    def shown(key):
        if request.method == "POST":
            return post.get(key, "")
        value = getattr(held, key, None)
        if value is None:
            return ""
        if key == "target_date":
            return value.isoformat()
        if key in ("low", "high", "share"):
            return amount(value.normalize(), max(0, -value.normalize().as_tuple().exponent))
        return amount_box(value, currency)

    budget = goal.living.monthly_budget(user, currency, today)
    spent = goal.living.spending(user, currency, today)
    title = _("Change your goal") if held else _("Your freedom goal")
    return page(
        request,
        "GoalForm",
        {
            "title": title,
            "back": reverse("freedom:worth"),
            "currency": currency,
            "is_new": held is None,
            "today": today.isoformat(),
            "values": {k: shown(k) for k in GOAL_FIELDS},
            "wrong": wrong,
            "budget": amount_box(budget, currency),
            "average": amount_box(spent.average, currency),
            "average_months": spent.months,
        },
        title,
        422 if wrong else 200,
    )
