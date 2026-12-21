"""Load Josh's and Shantara's draft 2027 plan.

    python manage.py seed                 # creates users josh and shantara
    python manage.py seed --reset         # replaces their stays and events
    SEED_PASSWORD=... python manage.py seed

Dates are approximate (from a rough plan); vague ones ("week of", "late June")
are pinned to a plausible window and the stay is marked tentative or idea as
the plan said. Coordinates are included so seeding needs no network.
"""

import os
import secrets
from datetime import date

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from travel.models import (
    Category,
    DatePrecision,
    Event,
    Follow,
    FollowLevel,
    Person,
    Place,
    Status,
    Stay,
    Visibility,
)

EX, ABOUT, MONTH = DatePrecision.EXACT, DatePrecision.ABOUT, DatePrecision.MONTH
W, P, J = Category.WORK, Category.PERSONAL, Category.JOINT
C, T, IDEA = Status.CONFIRMED, Status.TENTATIVE, Status.IDEA

# key: (name, city, country, lat, lng)
PLACES = {
    "brussels": ("Brussels", "Brussels", "BE", 50.8503, 4.3517),
    "london": ("London", "London", "GB", 51.5074, -0.1278),
    "luxembourg": ("Luxembourg", "Luxembourg", "LU", 49.6116, 6.1319),
    "srilanka": ("Sri Lanka south coast", "Galle", "LK", 6.0535, 80.2210),
    "addis": ("Addis Ababa", "Addis Ababa", "ET", 9.0300, 38.7400),
    "geneva": ("Geneva", "Geneva", "CH", 46.2044, 6.1432),
    "capetown": ("Cape Town", "Cape Town", "ZA", -33.9249, 18.4241),
    "tbilisi": ("Tbilisi", "Tbilisi", "GE", 41.7151, 44.8271),
    "abudhabi": ("Abu Dhabi", "Abu Dhabi", "AE", 24.4539, 54.3773),
    "seoul": ("Seoul", "Seoul", "KR", 37.5665, 126.9780),
    "athiriver": ("Athi River", "Athi River", "KE", -1.4565, 36.9783),
    "china": ("China (city TBC)", "Beijing", "CN", 39.9042, 116.4074),
    "uk": ("United Kingdom (venue TBC)", "", "GB", 52.4862, -1.8904),
    "wales": ("Wales", "", "GB", 52.9, -3.9),
    "balkans": ("Peaks of the Balkans", "Theth", "AL", 42.3955, 19.7745),
    "pakistan": ("Northern Pakistan", "Gilgit", "PK", 35.9208, 74.3089),
    "finland": ("Finland", "Helsinki", "FI", 60.1699, 24.9384),
    "norway": ("Norway", "Oslo", "NO", 59.9139, 10.7522),
    "oaxaca": ("Oaxaca", "Oaxaca de Juárez", "MX", 17.0732, -96.7266),
    "brazil": ("Brazil (city TBC)", "Brasília", "BR", -15.7939, -47.8828),
    "thailand": ("Thailand", "Bangkok", "TH", 13.7563, 100.5018),
}


def d(month, day, year=2027):
    return date(year, month, day)


# How firm the dates are, where the plan said "week of", "late June", etc.
PRECISION = {
    "WFP HIA": ABOUT,
    "Seoul workshop": MONTH,
    "UNDAC induction": ABOUT,  # China, late June; Brazil is overridden below
    "Peaks of the Balkans with Liam": ABOUT,
    "Pakistan motorbike trip": ABOUT,
    "Team week": ABOUT,
    "UNDAC refresher": EX,
    "Mexico base": MONTH,
}

# (place, start, end, category, status, title, notes)
JOSH = [
    ("brussels", d(1, 15), d(1, 22), W, C, "UNDAC refresher", ""),
    ("london", d(1, 22), d(1, 24), P, C, "Visiting Liam", ""),
    ("luxembourg", d(1, 25), d(1, 29), W, C, "AHA/RISA", ""),
    ("srilanka", d(1, 29), d(2, 20), J, C, "Sri Lanka south coast", ""),
    ("addis", d(2, 22), d(2, 26), W, C, "WFP HIA", "Dates approximate: week of 22 Feb."),
    ("geneva", d(3, 1), d(3, 5), W, C, "HNPW", ""),
    ("capetown", d(3, 6), d(4, 15), J, C, "Cape Town", ""),
    ("tbilisi", d(4, 16), d(9, 19), J, T, "Tbilisi base", ""),
    ("abudhabi", d(5, 10), d(5, 14), W, IDEA, "Understanding Risk", ""),
    ("brussels", d(6, 1), d(6, 2), W, IDEA, "European Humanitarian Forum", ""),
    ("seoul", d(6, 7), d(6, 11), W, T, "Seoul workshop", "Dates TBC: sometime in June."),
    ("athiriver", d(6, 15), d(6, 20), W, C, "HEAT", ""),
    ("china", d(6, 22), d(6, 30), W, T, "UNDAC induction", "Dates and city TBC: late June."),
    ("uk", d(7, 10), d(7, 11), W, C, "MapAction Forum", ""),
    ("wales", d(7, 12), d(7, 18), P, C, "Wales with Liam", ""),
    ("balkans", d(8, 24), d(8, 31), P, C, "Peaks of the Balkans with Liam", "Last week of August."),
    ("pakistan", d(9, 1), d(9, 15), P, T, "Pakistan motorbike trip", "First half of September."),
    ("finland", d(9, 20), d(9, 25), W, T, "Team week", "Dates approximate."),
    ("norway", d(9, 28), d(10, 3), W, T, "UNDAC refresher", "Late Sep / early Oct, TBC."),
    ("oaxaca", d(10, 4), d(12, 20), J, T, "Mexico base", "Oaxaca or Mérida, TBC."),
    ("brazil", d(11, 8), d(11, 14), W, T, "UNDAC induction", "Dates and city TBC: November."),
]

SHANTARA = [
    ("thailand", d(1, 1), d(1, 28), P, C, "Thailand", ""),
    ("srilanka", d(1, 29), d(3, 5), J, C, "Sri Lanka", ""),
    ("capetown", d(3, 6), d(4, 15), J, C, "Cape Town", ""),
    ("tbilisi", d(4, 16), d(10, 3), J, T, "Tbilisi", ""),
    ("oaxaca", d(10, 4), d(12, 20), J, T, "Mexico", ""),
]


class Command(BaseCommand):
    help = "Create demo users josh and shantara with the draft 2027 plan."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Replace existing seeded stays.")
        parser.add_argument(
            "--password",
            default=None,
            help="Password for new users (default: $SEED_PASSWORD, else random and printed).",
        )

    @staticmethod
    def precision(person, key, title):
        if person.user.username != "josh":
            return EX
        if key == "brazil":
            return MONTH
        if key == "norway":
            return ABOUT
        return PRECISION.get(title, EX)

    @transaction.atomic
    def handle(self, *args, reset=False, password=None, **opts):
        password = password or os.environ.get("SEED_PASSWORD") or None
        User = get_user_model()
        users = {}
        for username, name, colour, staff in [
            ("josh", "Josh", "#2563eb", True),
            ("shantara", "Shantara", "#db2777", False),
        ]:
            user = User.objects.filter(username=username).first()
            if user is None:
                pw = password or secrets.token_urlsafe(12)
                user = User.objects.create_user(username=username, password=pw, first_name=name)
                user.is_staff = user.is_superuser = staff
                user.save()
                shown = pw if not password else "(as given)"
                self.stdout.write(f"Created user {username} with password {shown}")
            Person.objects.filter(user=user).update(name=name, colour=colour)
            users[username] = user

        josh_p, shan_p = users["josh"].person, users["shantara"].person
        existing = Stay.objects.filter(person__in=[josh_p, shan_p])
        if existing.exists():
            if not reset:
                self.stdout.write(
                    self.style.WARNING("Stays already exist; use --reset to replace.")
                )
                return
            existing.delete()

        places = {}
        for key, (name, city, country, lat, lng) in PLACES.items():
            places[key], _ = Place.objects.get_or_create(
                source="seed",
                source_id=key,
                defaults=dict(name=name, city=city, country=country, lat=lat, lng=lng),
            )

        made = {}
        for person, plan, partner in [(josh_p, JOSH, shan_p), (shan_p, SHANTARA, josh_p)]:
            for key, start, end, cat, status, title, notes in plan:
                stay = Stay.objects.create(
                    person=person,
                    place=places[key],
                    start_date=start,
                    end_date=end,
                    category=cat,
                    status=status,
                    title=title,
                    notes=notes,
                    visibility=Visibility.FRIENDS,
                    date_precision=self.precision(person, key, title),
                )
                if cat == J:
                    stay.companions.add(partner)
                made[(person.pk, key, start)] = stay

        Event.objects.create(
            person=josh_p,
            stay=made[(josh_p.pk, "capetown", d(3, 6))],
            title="Wedding",
            start_date=d(4, 9),
            end_date=d(4, 11),
            category=J,
        )
        Event.objects.create(
            person=shan_p,
            stay=made[(shan_p.pk, "capetown", d(3, 6))],
            title="Wedding",
            start_date=d(4, 9),
            end_date=d(4, 11),
            category=J,
        )

        for a, b in [("josh", "shantara"), ("shantara", "josh")]:
            Follow.objects.get_or_create(
                follower=users[a],
                followed=users[b],
                defaults={
                    "status": Follow.Status.APPROVED,
                    "level": FollowLevel.DETAILS,
                    "approved_at": timezone.now(),
                },
            )
        self.stdout.write(
            self.style.SUCCESS(f"Seeded {len(JOSH)} stays for Josh, {len(SHANTARA)} for Shantara.")
        )
