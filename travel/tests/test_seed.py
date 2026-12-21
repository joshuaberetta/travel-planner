from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from travel import access
from travel.models import Event, Status, Stay


class SeedTests(TestCase):
    def test_seed_is_idempotent_and_shared(self):
        out = StringIO()
        call_command("seed", password="pw-12345-test", stdout=out)
        call_command("seed", stdout=out)
        self.assertIn("--reset", out.getvalue())
        self.assertEqual(Stay.objects.filter(person__user__username="josh").count(), 21)
        self.assertEqual(Stay.objects.filter(person__user__username="shantara").count(), 5)
        self.assertEqual(Event.objects.count(), 2)
        call_command("seed", reset=True, stdout=out)
        self.assertEqual(Stay.objects.count(), 26)
        tbilisi = Stay.objects.get(person__user__username="josh", title="Tbilisi base")
        self.assertEqual(tbilisi.status, Status.TENTATIVE)
        self.assertEqual(Stay.objects.get(title="Understanding Risk").status, Status.IDEA)
        self.assertEqual(Stay.objects.get(title="Seoul workshop").date_precision, "month")
        self.assertEqual(Stay.objects.get(title="WFP HIA").date_precision, "about")
        self.assertEqual(Stay.objects.get(place__source_id="brazil").date_precision, "month")
        self.assertEqual(Stay.objects.get(place__source_id="norway").date_precision, "about")
        self.assertEqual(tbilisi.date_precision, "exact")
        josh = tbilisi.person.user
        self.assertTrue(josh.is_superuser)
        self.assertEqual(access.visible_stays(josh).count(), 26)
        for stay in Stay.objects.all():
            self.assertLessEqual(stay.start_date, stay.end_date, stay)
