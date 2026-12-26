"""Error pages are styled pages, not a bare line of text (which on a phone
looks like a blank screen)."""

from django.template.loader import get_template
from django.test import TestCase

from .factories import make_user


class ErrorPageTests(TestCase):
    def test_404(self):
        self.client.force_login(make_user("jody"))
        r = self.client.get("/stays/zzzzzz/")
        self.assertEqual(r.status_code, 404)
        self.assertContains(r, "Page not found", status_code=404)

    def test_500_renders_without_a_request(self):
        html = get_template("500.html").render()
        self.assertIn("Something went wrong", html)
