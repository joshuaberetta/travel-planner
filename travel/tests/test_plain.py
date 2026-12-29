"""Longer texts in places that show no marks."""

from datetime import date

from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase

from travel import services
from travel.plain import plain

from .factories import make_place, make_stay, make_user


class PlainTests(SimpleTestCase):
    def test_what_people_type_every_day_stays(self):
        for text in (
            "#3 bus", "2*3*4", "snake_case_name", "5 - 7 May", "~20 EUR", "2027. A good year",
            "a * b * c", "- one\n- two", "5 > 3", "**Ana", "https://example.org/_a_/*b*?c_d_e",
        ):  # fmt: skip
            self.assertEqual(plain(text), text)

    def test_marks_go_and_words_stay(self):
        for text, words in (
            ("**Bold** and *thin* and _thin_, `code`", "Bold and thin and thin, code"),
            ("**a *b* c**", "a b c"),
            ("## Before you go\ntext", "Before you go\ntext"),
            ("[the page](https://example.org/a_b_c)", "the page (https://example.org/a_b_c)"),
            ("> said", "said"),
            ("```\nx_1\n```", "x_1\n"),
            ("[here](javascript:x)", "[here](javascript:x)"),
        ):
            self.assertEqual(plain(text), words)

    def test_a_long_run_of_marks_does_not_hang(self):
        for bit in ("*", "**a", "_a", "[", "`", "_", "> ", "#"):
            plain(bit * 4000)


class PlaceTests(TestCase):
    def test_search_finds_words_across_marks_and_the_text_stays_as_typed(self):
        ann = make_user("ann")
        stay = make_stay(
            ann.person,
            make_place("Porto"),
            date(2027, 3, 1),
            date(2027, 3, 5),
            notes="Ask for the **red** room",
        )
        self.assertEqual(len(services.search(ann, "the red room")), 1)
        stay.refresh_from_db()
        self.assertEqual(stay.notes, "Ask for the **red** room")

    def test_an_email_shows_no_marks(self):
        ann = make_user("ann")
        said = render_to_string(
            "travel/email/tip_answered.txt",
            {"to": ann, "tip": {"title": "Cafe", "body": "Get the **soup**, it's _good_"}},
        )
        self.assertIn("Get the soup, it's good", said)
