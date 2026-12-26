"""Short random codes in links instead of numbers."""

from django.test import TestCase
from django.urls import NoReverseMatch, reverse

from travel import codes, services

from .factories import make_place, make_stay, make_user


class CodeTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.stay = make_stay(self.jody.person, make_place())

    def test_new_items_get_a_code(self):
        self.assertTrue(codes.is_code(self.stay.code))
        other = make_stay(self.jody.person, self.stay.place)
        self.assertNotEqual(other.code, self.stay.code)
        self.stay.save()  # saving again keeps it
        self.assertEqual(self.stay.code, type(self.stay).objects.get(pk=self.stay.pk).code)

    def test_links_use_the_code_and_numbers_are_gone(self):
        url = reverse("travel:stay_detail", args=[self.stay.code])
        self.assertEqual(url, f"/stays/{self.stay.code}/")
        self.client.force_login(self.jody)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(f"/stays/{self.stay.pk}/").status_code, 404)
        with self.assertRaises(NoReverseMatch):
            reverse("travel:stay_detail", args=[self.stay.pk])

    def test_services_find_by_code_or_number(self):
        self.assertEqual(services.get_stay(self.jody, self.stay.code), self.stay)
        self.assertEqual(services.get_stay(self.jody, self.stay.pk), self.stay)
        with self.assertRaises(services.NotFound):
            services.get_stay(make_user("eve"), self.stay.code)

    def test_code_alphabet_has_no_look_alikes(self):
        for c in "01ilo":
            self.assertNotIn(c, codes.ALPHABET)
