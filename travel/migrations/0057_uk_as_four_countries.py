"""The United Kingdom is counted as England, Scotland, Wales and Northern
Ireland in travel history. Where someone ticked "United Kingdom" and their
cities and past stays there are all in one of the four, the tick (with its
"lived there", year and note) moves to that one. Any other tick stays until
they say which: it can't be guessed."""

from django.db import migrations
from django.utils import timezone

from travel import countries


def forwards(apps, schema_editor):
    VisitedCountry = apps.get_model("travel", "VisitedCountry")
    VisitedCity = apps.get_model("travel", "VisitedCity")
    Stay = apps.get_model("travel", "Stay")
    today = timezone.localdate()
    for whole in countries.SPLIT:
        for row in VisitedCountry.objects.filter(country=whole):
            places = [
                c.place
                for c in VisitedCity.objects.filter(
                    user_id=row.user_id, place__country=whole
                ).select_related("place")
            ] + [
                s.place
                for s in Stay.objects.filter(
                    person__user_id=row.user_id,
                    status="confirmed",
                    start_date__lte=today,
                    place__country=whole,
                ).select_related("place")
            ]
            parts = {countries.part_at(whole, p.lat, p.lng) for p in places} - {whole}
            if len(parts) != 1:
                continue
            part = parts.pop()
            if VisitedCountry.objects.filter(user_id=row.user_id, country=part).exists():
                row.delete()
            else:
                row.country = part
                row.save(update_fields=["country"])


def backwards(apps, schema_editor):
    VisitedCountry = apps.get_model("travel", "VisitedCountry")
    for whole, parts in countries.SPLIT.items():
        for row in VisitedCountry.objects.filter(country__in=parts).order_by("country"):
            if VisitedCountry.objects.filter(user_id=row.user_id, country=whole).exists():
                row.delete()
            else:
                row.country = whole
                row.save(update_fields=["country"])


class Migration(migrations.Migration):
    dependencies = [("travel", "0056_booking_journeys")]
    operations = [migrations.RunPython(forwards, backwards)]
