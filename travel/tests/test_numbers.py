"""One check for what looks like a document number, wherever a note or a name
is kept: visas, vaccinations and the last legal day. Every number is made up."""

from datetime import date

from cryptography.fernet import Fernet
from django.test import SimpleTestCase, TestCase, override_settings

from travel import held_visas, numbers, vaccines, visa
from travel.models import StayPermit

from .factories import make_place, make_stay, make_user

REFUSED = [
    "TT-123-456-789",
    "12 34 56",
    "12345",
    "12 – 34 – 56 – 78",
    "12\u00a034\u00a056",  # a space that doesn't break
    "12\u200934\u200956",  # a thin one
    "12\u202f34\u202f56",
    "12_34_56",
    "12:34:56",
    "12,34,56",
    "12.34.56.78",
    "ref AB1234567",
    "MADEUP 12 34 56 78 90",
    "1 2 3 4 5 6",
    "١٢٣٤٥٦",
    "12 34 56 / 123-456-789",
    "12 345 678",
    "9 123 456 789",
    "1 23 456 7890",
    "1 23-456",  # no schedule: the separators differ
]
ALLOWED = [
    "08/10/26",
    "08.11.26",
    "2026-11",
    "2026-27",
    "2026-2027",
    "20261108",
    "0, 7, 21, 28 days",
    "0 7 21 28 days",
    "0 7 14 28 365",
    "HPV 6 11 16 18",
    "10:30",
    "COVID-19",
    "Booster on 2026-11-08 at 10:30, next 08/11/2027",
    "given 12.03.2024 and 14.09.2024",
    "3 of 3, room 12",
    "tourist stamp",
    "",
]
KEY = Fernet.generate_key().decode()


class ShapeTests(SimpleTestCase):
    def test_what_is_refused(self):
        self.assertEqual([text for text in REFUSED if not numbers.has_number(text)], [])

    def test_what_is_allowed(self):
        self.assertEqual([text for text in ALLOWED if numbers.has_number(text)], [])


@override_settings(VISAS_ENABLED=True, VACCINATIONS_ENABLED=True, PRIVATE_MONEY_KEY=KEY)
class EverywhereTests(TestCase):
    """The same answer in each of the four places."""

    def setUp(self):
        self.robin = make_user("robin")
        self.stay = make_stay(self.robin.person, make_place("Town", 18.8, 98.9, "TH"))

    def visa_note(self, text):
        given = {"area": "TH", "start": "2027-01-01", "end": "2027-06-30", "note": text}
        held_visas.save(self.robin, given)

    def last_day_note(self, text):
        visa.save_permit(
            self.robin, self.stay, self.robin.person, date(2027, 2, 1), StayPermit.Basis.STAMP, text
        )

    def dose_note(self, text):
        vaccines.save(self.robin, {"vaccine": "tetanus", "date": "2026-01-10", "note": text})

    def dose_name(self, text):
        vaccines.save(self.robin, {"vaccine": "other", "name": text, "date": "2026-01-10"})

    def places(self):
        return (self.visa_note, self.last_day_note, self.dose_note, self.dose_name)

    def test_each_refuses_the_same(self):
        errors = (held_visas.HeldVisaError, visa.VisaError, vaccines.VaccineError)
        for save in self.places():
            for text in REFUSED:
                with self.subTest(where=save.__name__, text=text), self.assertRaises(errors):
                    save(text)

    def test_each_allows_the_same(self):
        for save in self.places():
            for text in ALLOWED:
                if text or save != self.dose_name:  # another vaccine needs a name
                    with self.subTest(where=save.__name__, text=text):
                        save(text)
