"""Places saved from a geocoder result that is itself a city or town take that
name as their city, not the district Photon put in "city" (see geocoding)."""

from django.db import migrations

SETTLEMENTS = {"city", "town", "village", "hamlet", "municipality", "locality"}


def fix_cities(apps, schema_editor):
    GeocodeCache = apps.get_model("travel", "GeocodeCache")
    Place = apps.get_model("travel", "Place")
    names = {}
    for cached in GeocodeCache.objects.all().iterator():
        for feature in cached.results or []:
            props = feature.get("properties", {})
            if props.get("osm_key") == "place" and props.get("osm_value") in SETTLEMENTS:
                names[f"{props.get('osm_type', '')}{props.get('osm_id', '')}"] = props.get("name")
    for place in Place.objects.filter(source="photon").exclude(source_id=""):
        name = names.get(place.source_id)
        if name and place.city != name:
            place.city = name[:120]
            place.save(update_fields=["city"])


class Migration(migrations.Migration):
    dependencies = [("travel", "0021_newsletter")]

    operations = [migrations.RunPython(fix_cities, migrations.RunPython.noop)]
