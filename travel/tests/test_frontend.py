"""How pages reach the React app: the built files (travel.assets) and the
page data (travel.pages, travel.forms_json)."""

import json
import re
import tempfile
from pathlib import Path

from django import forms
from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from travel import assets, forms_json
from travel.forms import StayForm

from .factories import make_place, make_stay, make_user
from .pages import page

MANIFEST = {
    "src/app/main.tsx": {
        "file": "assets/main-abc123.js",
        "isEntry": True,
        "css": ["assets/main-def456.css"],
        "imports": ["_shared-999.js"],
    },
    "_shared-999.js": {"file": "assets/shared-999.js"},
}


class BuiltFilesTests(SimpleTestCase):
    def build(self, manifest=MANIFEST):
        folder = Path(tempfile.mkdtemp())
        (folder / ".vite").mkdir()
        (folder / ".vite" / "manifest.json").write_text(json.dumps(manifest))
        return folder

    def test_tags_come_from_the_manifest(self):
        with override_settings(FRONTEND_DIST=self.build(), VITE_DEV_SERVER=""):
            scripts, styles = assets.scripts(), assets.styles()
            self.assertIn('<script type="module" src="/static/app/assets/main-abc123.js">', scripts)
            self.assertIn('rel="modulepreload" href="/static/app/assets/shared-999.js"', scripts)
            self.assertIn(
                '<link rel="stylesheet" href="/static/app/assets/main-def456.css">', styles
            )
            self.assertEqual(len(assets.version()), 12)

    def test_a_new_build_is_a_new_version(self):
        other = {**MANIFEST, "extra.js": {"file": "assets/extra.js"}}
        with override_settings(FRONTEND_DIST=self.build(), VITE_DEV_SERVER=""):
            first = assets.version()
        with override_settings(FRONTEND_DIST=self.build(other), VITE_DEV_SERVER=""):
            self.assertNotEqual(assets.version(), first)

    def test_without_a_build_pages_still_render(self):
        with override_settings(FRONTEND_DIST=Path(tempfile.mkdtemp()), VITE_DEV_SERVER=""):
            self.assertEqual((assets.scripts(), str(assets.styles())), ("", ""))
            self.assertEqual(assets.version(), "none")

    def test_dev_server(self):
        with override_settings(VITE_DEV_SERVER="http://localhost:5173"):
            self.assertIn("http://localhost:5173/src/app/main.tsx", assets.scripts())
            self.assertEqual(assets.version(), "dev")


class PageTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.client.force_login(self.jody)

    def test_first_load_is_html_with_the_page_inside(self):
        make_stay(self.jody.person, make_place("Lisbon"), title="</script><b>x")
        response = self.client.get(reverse("travel:stay_list"))
        self.assertContains(response, '<div id="root"><div class="opening" aria-hidden="true">')
        self.assertContains(response, '<script id="page" type="application/json">')
        # What people type can't close the script tag and run.
        self.assertNotContains(response, "</script><b>x")
        self.assertEqual(response["Vary"].count("X-Page"), 1)

    def test_router_gets_json_and_messages_once(self):
        stay = make_stay(self.jody.person, make_place("Lisbon"), title="Flat")
        self.client.post(reverse("travel:stay_delete", args=[stay.code]))
        data = page(self.client, reverse("travel:stay_list"))
        self.assertEqual(data["url"], "/stays/")
        self.assertEqual(data["title"], "All stays")
        self.assertEqual([m["level"] for m in data["shared"]["messages"]], ["success"])
        self.assertIn("Flat", data["shared"]["messages"][0]["text"])
        self.assertEqual(page(self.client, "/stays/")["shared"]["messages"], [])
        self.assertEqual(data["shared"]["nav"]["page"], "stay_list")

    def test_signed_out_pages_have_no_user_or_menu(self):
        self.client.logout()
        shared = page(self.client, reverse("travel:pricing"))["shared"]
        self.assertIsNone(shared["user"])
        self.assertIsNone(shared["nav"])


class FormDataTests(TestCase):
    def test_fields_are_described_with_types_choices_and_values(self):
        class Example(forms.Form):
            name = forms.CharField(max_length=20, help_text="Shown to friends")
            when = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}), required=False)
            kind = forms.ChoiceField(choices=[("a", "Apple"), ("b", "Bean")])
            tags = forms.MultipleChoiceField(
                choices=[("x", "X"), ("y", "Y")],
                widget=forms.CheckboxSelectMultiple,
                required=False,
            )
            ok = forms.BooleanField(required=False)
            n = forms.IntegerField(min_value=1, max_value=9)
            secret = forms.CharField(widget=forms.HiddenInput, required=False)

        data = forms_json.describe(Example({"name": "", "kind": "b", "tags": ["y"], "ok": "on"}))
        f = data["fields"]
        self.assertEqual(
            [f[n]["type"] for n in data["order"]],
            ["text", "date", "select", "checkboxes", "checkbox", "number", "hidden"],
        )
        self.assertEqual(f["name"]["errors"], ["This field is required."])
        self.assertEqual(f["name"]["help"], "Shown to friends")
        self.assertEqual(int(f["name"]["attrs"]["maxlength"]), 20)
        self.assertEqual((f["kind"]["value"], f["kind"]["choices"][1]), ("b", ["b", "Bean"]))
        self.assertEqual((f["tags"]["value"], f["ok"]["value"]), (["y"], True))
        self.assertEqual((f["n"]["attrs"]["min"], f["n"]["attrs"]["max"]), (1, 9))

    def test_stay_form_carries_its_place(self):
        user = make_user("jody")
        stay = make_stay(user.person, make_place("Lisbon", country="PT"))
        data = forms_json.describe(StayForm(instance=stay, user=user))
        self.assertEqual(data["place"], {"display": "Lisbon, PT", "required": True})
        self.assertEqual(data["fields"]["place_id"]["value"], str(stay.place.pk))
        self.assertEqual(data["fields"]["person"]["value"], str(user.person.pk))
        self.assertEqual(data["fields"]["start_date"]["type"], "date")


class NoEdgeStripeTests(SimpleTestCase):
    """Cards and boxes never get a coloured stripe down one edge. Lines that draw
    something (a route, a thread's tree) are pseudo-elements and are left alone."""

    STRIPE = re.compile(
        r"border-(?:left|right|inline-start|inline-end)\s*:\s*(\d*\.?\d+)px\s+solid", re.I
    )
    RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
    # Dividers between neighbours, and the edge of the side menu, are not stripes.
    ALLOWED = ("> * + *", ".sidebar")

    def test_no_box_has_a_stripe_down_one_edge(self):
        base = Path(settings.BASE_DIR)
        files = [*base.glob("frontend/src/**/*.css"), *base.glob("templates/**/*.html")]
        self.assertTrue(files)
        found = []
        for path in files:
            for selector, body in self.RULE.findall(path.read_text()):
                selector = selector.strip()
                if "::" in selector or any(a in selector for a in self.ALLOWED):
                    continue
                for width in self.STRIPE.findall(body):
                    if float(width) >= 2:
                        found.append(f"{path.relative_to(base)}: {selector}")
        self.assertEqual(found, [])
