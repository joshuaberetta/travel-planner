"""Languages: which one a reader gets, and that nothing is left untranslated."""

import ast
import json
from datetime import date
from importlib import import_module
from io import StringIO
from itertools import product
from pathlib import Path

from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.forms.forms import DeclarativeFieldsMetaclass
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import translation
from django.utils.functional import Promise

from travel import agent_rules, countries, dates, group, language, notify, said
from travel.forms_json import LABELS
from travel.models import Finding, Follow, NewsletterSubscriber

from .factories import follow, make_group_trip, make_place, make_stay, make_user
from .pages import page

OTHERS = [code for code in language.CODES if code != language.ENGLISH]


class WhichLanguageTests(TestCase):
    def said_in(self, url="/accounts/login/", **extra):
        return self.client.get(url, **extra).headers["Content-Language"]

    def test_the_browser_then_the_link_then_the_cookie(self):
        self.assertEqual(self.said_in(), "en-gb")
        self.assertEqual(self.said_in(HTTP_ACCEPT_LANGUAGE="de, es-MX;q=0.8"), "es")
        self.assertEqual(self.said_in("/accounts/login/?lang=fr", HTTP_ACCEPT_LANGUAGE="es"), "fr")
        # The link's language was kept.
        self.assertEqual(self.said_in(HTTP_ACCEPT_LANGUAGE="es"), "fr")
        self.assertEqual(self.said_in("/accounts/login/?lang=xx"), "fr")

    def test_the_page_says_its_language_and_direction(self):
        self.assertContains(self.client.get("/accounts/login/?lang=ar"), 'lang="ar" dir="rtl"')
        self.assertContains(self.client.get("/accounts/login/?lang=fr"), 'lang="fr" dir="ltr"')

    def test_a_signed_in_choice_wins_and_follows_the_person(self):
        ana = make_user("ana")
        self.client.force_login(ana)
        r = self.client.post("/language/", {"language": "ar", "next": "/plans/?lang=fr&view=list"})
        self.assertRedirects(r, "/plans/?view=list", fetch_redirect_response=False)
        ana.profile.refresh_from_db()
        self.assertEqual(ana.profile.language, "ar")
        self.client.cookies.clear()
        self.client.force_login(ana)
        self.assertEqual(
            page(self.client, "/", HTTP_ACCEPT_LANGUAGE="es")["shared"]["language"], "ar"
        )

    def test_a_legal_page_shows_the_language_its_link_asks_for(self):
        ana = make_user("ana")
        for code in language.CODES:
            ana.profile.language = code
            ana.profile.save()
            self.client.cookies.clear()
            self.client.force_login(ana)
            for url in language.LEGAL:
                with self.subTest(code=code, url=url):
                    self.assertEqual(self.said_in(url), code)
                    r = self.client.get(f"{url}?lang=en")
                    self.assertContains(r, 'lang="en-gb"')
                    self.assertEqual(r.headers["Content-Language"], "en-gb")
                    self.assertNotIn(settings.LANGUAGE_COOKIE_NAME, r.cookies)
            ana.profile.refresh_from_db()
            self.assertEqual(ana.profile.language, code)
            self.assertEqual(self.said_in(language.LEGAL[0]), code)

    def test_the_footer_names_each_language_in_itself(self):
        for code in language.CODES:
            r = self.client.get(f"/terms/?lang={code}")
            for _code, name in settings.LANGUAGES:
                self.assertContains(r, f">{name}</button>")

    def test_switching_goes_nowhere_else_and_ignores_nonsense(self):
        r = self.client.post("/language/", {"language": "fr", "next": "https://evil.example/"})
        self.assertRedirects(r, "/", fetch_redirect_response=False)
        r = self.client.post("/language/", {"language": "klingon", "next": "/"})
        self.assertNotIn("klingon", str(r.cookies))
        self.assertEqual(self.client.get("/language/").status_code, 405)

    def test_machines_get_english(self):
        r = self.client.get("/healthz", HTTP_ACCEPT_LANGUAGE="fr")
        self.assertEqual(r.headers["Content-Language"], "en-gb")
        self.assertNotIn("Accept-Language", r.headers.get("Vary", ""))


class InTheirLanguageTests(TestCase):
    def setUp(self):
        self.ana, self.ben = make_user("ana"), make_user("ben")
        self.ben.email = "ben@example.com"
        self.ben.save()
        self.ben.profile.language = "fr"
        self.ben.profile.save()

    def test_emails_are_in_the_recipients_language(self):
        follow(self.ana, self.ben, approved=False)
        with translation.override("es"):  # whoever caused it reads Spanish
            notify.follow_requested(Follow.objects.get(), RequestFactory().get("/"))
        self.assertEqual(mail.outbox[0].to, [self.ben.email])
        words = mail.outbox[0].subject + mail.outbox[0].body
        self.assertIn("suivre", words)
        self.assertNotIn("quiere", words)

    def test_a_feed_is_read_in_each_members_language(self):
        trip = make_group_trip(self.ana, members=[self.ben])
        group.note(trip, self.ana, "added a stop: Fes")
        for user, expected in ((self.ana, "added a stop: Fes"), (self.ben, None)):
            self.client.force_login(user)
            body = self.client.get(reverse("travel:group_trip", args=[trip.code])).content.decode()
            if expected:
                self.assertIn(expected, body)
            else:
                self.assertNotIn("added a stop", body)
                self.assertIn("Fes", body)

    def test_a_finding_is_the_same_one_in_any_language(self):
        self.ana.profile.nationalities = "CO"
        self.ana.profile.passport_expiry = date(2036, 1, 1)
        self.ana.profile.save()
        make_stay(self.ana.person, make_place(), date(2027, 1, 1), date(2027, 5, 30))
        self.assertGreater(agent_rules.sync(self.ana, date(2026, 12, 1)), 0)
        before = Finding.objects.get(key__startswith="rules:")
        self.ana.profile.language = "es"
        self.ana.profile.save()
        self.assertEqual(agent_rules.sync(self.ana, date(2026, 12, 1)), 0)  # nothing to email again
        after = Finding.objects.get(key__startswith="rules:")
        self.assertEqual((after.pk, after.fingerprint), (before.pk, before.fingerprint))
        self.assertNotEqual(after.title, before.title)

    @override_settings(HOME_URL="https://home.example")
    def test_the_waiting_list_keeps_the_homepages_language(self):
        r = self.client.post("/newsletter/", {"email": "x@example.com", "language": "ar"})
        self.assertRedirects(r, "https://home.example/ar/#joined", fetch_redirect_response=False)
        self.assertEqual(NewsletterSubscriber.objects.get().language, "ar")


class WordsTests(SimpleTestCase):
    def test_dates(self):
        cases = {"en-gb": "15–22 Jan 2027", "fr": "15–22 janv. 2027", "es": "15–22 ene 2027"}
        for code, expected in cases.items():
            with translation.override(code):
                got = dates.format_dates(date(2027, 1, 15), date(2027, 1, 22))
            self.assertEqual(got, expected)

    def test_amounts_and_lists(self):
        with translation.override("fr"):
            self.assertEqual(language.amount(1234.5), "1\u202f234,50")
            self.assertEqual(language.listed(["a", "b", "c"]), "a, b et c")
        self.assertEqual(language.amount(1234.5), "1,234.50")

    def test_countries_are_found_by_their_name_in_any_language(self):
        for typed, code in (
            ("Allemagne", "DE"),
            ("España", "ES"),
            ("المغرب", "MA"),
            ("Spain", "ES"),
        ):
            self.assertEqual(countries.find(typed), code)

    def test_every_stored_note_has_its_sentence(self):
        """said.py translates the notes kept by a feed or a decision's history
        by recognising them, so every kind of note the code writes must match."""
        missing = [
            text
            for name in ("group", "costs", "decide", "seasons", "views_decide")
            for text in _notes(Path(settings.BASE_DIR, "travel", f"{name}.py"))
            if not said.matching(text)
        ]
        # The demo account's own data stays in English.
        self.assertEqual(missing, ["Added Italy, Spain and Colombia, with ratings"])

    def test_a_persons_own_words_are_left_alone(self):
        with translation.override("fr"):
            self.assertEqual(said.show("see you there"), "see you there")
            self.assertIn("Fes: old town", said.show("added a stop: Fes: old town"))


def _notes(path):
    """Every text given to note() or record(), with X for the parts filled in."""

    def spell(node, names):
        if isinstance(node, ast.Constant):
            return [str(node.value)]
        if isinstance(node, ast.IfExp):
            return spell(node.body, names) + spell(node.orelse, names)
        if isinstance(node, ast.JoinedStr):
            return ["".join(p) for p in product(*(spell(v, names) for v in node.values))]
        if isinstance(node, ast.FormattedValue | ast.Subscript):  # {x}, or f"..."[:300]
            return spell(node.value, names)
        if isinstance(node, ast.Name) and isinstance(names.get(node.id), ast.IfExp):
            return spell(names[node.id], names)
        return ["X"]

    for function in ast.walk(ast.parse(path.read_text())):
        if not isinstance(function, ast.FunctionDef):
            continue
        inside = list(ast.walk(function))
        names = {
            n.targets[0].id: n.value
            for n in inside
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
        }
        for node in inside:
            if not isinstance(node, ast.Call):
                continue
            called = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            at = {"note": 2, "record": 1}.get(called)
            if at is not None and len(node.args) > at:
                yield from (text for text in spell(node.args[at], names) if text != "X")


class NothingLeftOutTests(SimpleTestCase):
    def test_the_back_ends_texts_are_translated_and_compiled(self):
        out = StringIO()
        try:
            call_command("messages", check=True, stdout=out)
        except Exception as exc:  # noqa: BLE001  the list of what's missing is the message
            self.fail(f"{exc}\n{out.getvalue()[:3000]}")

    def test_a_page_a_template_and_an_email_are_translated(self):
        # One text from each kind of source, so a gap in collecting them shows.
        for text in ("Refund policy", "Page not found", "Quiet", "Morocco"):
            for code in OTHERS:
                with translation.override(code):
                    self.assertNotEqual(translation.gettext(text), text, f"{text} in {code}")

    def test_every_label_django_makes_up_is_listed(self):
        """A model field without a name of its own gets one from Django, which
        nothing collects: it has to be in forms_json.LABELS."""
        missing = set()
        for name in [p.stem for p in Path(settings.BASE_DIR, "travel").glob("forms*.py")]:
            for form in vars(import_module(f"travel.{name}")).values():
                fields = form.base_fields if isinstance(form, DeclarativeFieldsMetaclass) else {}
                missing |= {
                    f"{form.__name__}.{key}: {f.label}"
                    for key, f in fields.items()
                    if f.label and not isinstance(f.label, Promise) and f.label not in LABELS
                }
        self.assertEqual(missing, set())

    def test_the_front_end_has_the_same_languages(self):
        folder = Path(settings.BASE_DIR, "frontend/src/i18n/locales")
        self.assertEqual(sorted(p.stem for p in folder.glob("*.json")), sorted(OTHERS))
        for path in folder.glob("*.json"):
            self.assertTrue(json.loads(path.read_text())["Timeline"])
