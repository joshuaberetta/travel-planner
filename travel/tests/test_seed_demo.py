from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from travel.models import Booking, Finding, Stay, Trip


class SeedDemoTests(TestCase):
    def test_makes_the_demo_and_runs_again(self):
        for _ in range(2):
            call_command("seed_demo", stdout=StringIO())
        self.assertEqual(Stay.objects.filter(person__user__username="maya").count(), 13)
        # Three of her own and the riad shared with the group trip.
        self.assertEqual(Booking.objects.filter(owner__username="maya").count(), 4)
        self.assertEqual(Trip.objects.filter(shared=True).count(), 1)
        self.assertTrue(Finding.objects.filter(user__username="maya", kind="document").exists())
