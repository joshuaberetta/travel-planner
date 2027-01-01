"""Made-up people and plans for the homepage screenshots (site/img).

    DATABASE_URL=sqlite:////tmp/demo.sqlite3 python manage.py migrate
    DATABASE_URL=sqlite:////tmp/demo.sqlite3 python manage.py seed_demo
    # then sign in as maya and run site/screenshots.js (see its header)

Use a throwaway database: this never touches real accounts, but it is meant
to be the only data there. Running it again replaces the demo stays.
"""

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from travel import (
    bucket,
    costs,
    decide,
    group,
    history,
    notes,
    now,
    starred,
    tips,
    visa,
    whatson,
)
from travel.models import (
    Booking,
    Category,
    DatePrecision,
    Event,
    Expense,
    Follow,
    FollowLevel,
    Place,
    Status,
    Stay,
    Trip,
    Visibility,
)
from travel.models_bucket import Adventure, AdventureResearch, IdeaRequest
from travel.models_social import NoteRecipient, PlaceList, Tip, TipRequest, TravelNote
from travel.models_whatson import Happening

EX, ABOUT, MONTH = DatePrecision.EXACT, DatePrecision.ABOUT, DatePrecision.MONTH
W, P, J = Category.WORK, Category.PERSONAL, Category.JOINT
C, T, IDEA = Status.CONFIRMED, Status.TENTATIVE, Status.IDEA

PEOPLE = [("maya", "Maya", "#4f7fa8"), ("tomas", "Tomas", "#c26a7e"), ("ines", "Inès", "#5f9469")]

# key: (name, city, country, lat, lng)
PLACES = {
    "lisbon": ("Lisbon", "Lisbon", "PT", 38.7223, -9.1393),
    "porto": ("Porto", "Porto", "PT", 41.1579, -8.6291),
    "berlin": ("Berlin", "Berlin", "DE", 52.5200, 13.4050),
    "marrakesh": ("Marrakesh", "Marrakesh", "MA", 31.6295, -7.9811),
    "tbilisi": ("Tbilisi", "Tbilisi", "GE", 41.7151, 44.8271),
    "kazbegi": ("Kazbegi", "Stepantsminda", "GE", 42.6567, 44.6433),
    "athens": ("Athens", "Athens", "GR", 37.9838, 23.7275),
    "london": ("London", "London", "GB", 51.5074, -0.1278),
    "capetown": ("Cape Town", "Cape Town", "ZA", -33.9249, 18.4241),
    "oaxaca": ("Oaxaca", "Oaxaca de Juárez", "MX", 17.0732, -96.7266),
    "tokyo": ("Tokyo", "Tokyo", "JP", 35.6762, 139.6503),
    "bali": ("Bali", "Ubud", "ID", -8.5069, 115.2625),
    "valencia": ("Valencia", "Valencia", "ES", 39.4699, -0.3763),
    "sahara": ("Merzouga, Sahara", "Merzouga", "MA", 31.0802, -4.0134),
    "hunza": ("Hunza Valley", "Karimabad", "PK", 36.3167, 74.6500),
    "kyoto": ("Kyoto", "Kyoto", "JP", 35.0116, 135.7681),
    "patagonia": ("Torres del Paine", "Torres del Paine", "CL", -50.9423, -73.4068),
    "tromso": ("Tromsø", "Tromsø", "NO", 69.6492, 18.9553),
    "cyclades": ("The Cyclades", "Naxos", "GR", 37.1036, 25.3766),
    "santiago": ("Camino de Santiago", "Sarria", "ES", 42.7810, -7.4140),
    "ulaanbaatar": ("Ulaanbaatar", "Ulaanbaatar", "MN", 47.8864, 106.9057),
}

# The bucket list. owner: [(title, place, months, days, year, open, done, notes)]
ADVENTURES = {
    "maya": [
        (
            "Motorbike through the Sahara",
            "sahara",
            "10,11,2,3",
            10,
            None,
            True,
            False,
            "Marrakesh over the Atlas to the dunes at Merzouga, then west along the "
            "desert road. Hire bikes in Marrakesh.",
        ),
        (
            "The Karakoram Highway by motorbike",
            "hunza",
            "5,6,9,10",
            21,
            None,
            True,
            False,
            "Islamabad to the Khunjerab Pass and back through Hunza.",
        ),
        ("Japan for the cherry blossom", "kyoto", "3,4", 14, None, False, False, ""),
        (
            "Patagonia: the W trek",
            "patagonia",
            "11,12,1,2,3",
            12,
            2028,
            False,
            False,
            "Huts need booking months ahead.",
        ),
        (
            "Sleep out under the stars in Kazbegi",
            "kazbegi",
            "6,7,8,9",
            2,
            None,
            False,
            False,
            "Walk up in the afternoon, bivvy by the church, down for breakfast.",
        ),
        ("Northern lights in Tromsø", "tromso", "", None, None, False, True, ""),
    ],
    "tomas": [
        ("Sail the Greek islands", "cyclades", "6,9", 10, None, True, False, ""),
        (
            "The Trans-Mongolian by train",
            "ulaanbaatar",
            "6,7,8",
            18,
            None,
            True,
            False,
            "Moscow to Beijing, with a week in Mongolia.",
        ),
    ],
    "ines": [
        (
            "The Camino, the last 100 km",
            "santiago",
            "5,6,9",
            7,
            None,
            False,
            False,
            "Sarria to Santiago on foot.",
        ),
    ],
}

# Maya's own tags on her adventures, and which are micro or grand. title: (tags, size)
ADVENTURE_TAGS = {
    "Motorbike through the Sahara": ("By motorbike, Desert", "grand"),
    "The Karakoram Highway by motorbike": ("By motorbike, Mountains", "grand"),
    "Japan for the cherry blossom": ("Cities, Spring", ""),
    "Patagonia: the W trek": ("Hikes, Mountains", "grand"),
    "Sleep out under the stars in Kazbegi": ("Hikes, Mountains, Wild camping", "micro"),
}

# Trips Maya has already taken with the others (the Together tab).
TOGETHER = [
    ("tokyo", 2024, "Japan in spring", ["tomas"]),
    ("bali", 2024, "Bali after Japan", ["tomas"]),
    ("capetown", 2023, "Cape Town", ["tomas", "ines"]),
    ("oaxaca", 2025, "Oaxaca", ["ines"]),
    ("athens", 2025, "Athens long weekend", ["ines"]),
    ("porto", 2022, "Porto", ["tomas", "ines"]),
]

# Where each has been before: Maya and Inès know Europe and North Africa,
# Tomas the Americas and Asia, so side by side they show both kinds of match.
BEEN = {
    "maya": "PT ES FR DE IT GR NL BE AT CH XE XS IE DK SE HR MA TN EG ZA KE TR GE US MX",
    "ines": "PT ES FR DE IT GR NL BE CH XE MA SN MX GT CR CO",
    "tomas": "US CA MX CU CO PE AR CL BR JP TH VN ID IN SG AU NZ XE ES ZA HK",
}
LIVED = {"maya": "DE PT", "ines": "FR MX", "tomas": "XE AR"}
BEEN_CITIES = {"maya": ["lisbon", "berlin", "capetown", "athens"], "tomas": ["tokyo", "london"]}


def d(month, day, year=2027):
    return date(year, month, day)


# (place, title, kind, starts, ends, time, venue, summary, price)
ON = [
    (
        "lisbon",
        "Fado night in Alfama",
        "music",
        d(1, 9),
        None,
        "21:00",
        "Tasca do Chico",
        "Fado sung between the tables, in a room the size of a living room.",
        "Free with dinner",
    ),
    (
        "lisbon",
        "Saturday flea market",
        "market",
        d(1, 9),
        d(1, 30),
        "Tuesdays and Saturdays, from 9:00",
        "Campo de Santa Clara",
        "Tiles, records and odd furniture on a hill behind the Pantheon.",
        "Free",
    ),
    (
        "lisbon",
        "Winter jazz at the Gulbenkian",
        "music",
        d(1, 14),
        d(1, 17),
        "19:30",
        "Gulbenkian gardens hall",
        "Four evenings of small-group jazz, visiting players and local ones.",
        "From €15",
    ),
    (
        "lisbon",
        "Petiscos week",
        "food",
        d(1, 18),
        d(1, 24),
        "",
        "Around Campo de Ourique",
        "Small plates at a set price in two dozen neighbourhood kitchens.",
        "€4 a plate",
    ),
    (
        "lisbon",
        "Sunrise walk in Sintra",
        "outdoors",
        d(1, 16),
        None,
        "6:45",
        "Meets at Rossio station",
        "A guided walk up through the forest to the Moorish walls before the crowds.",
        "€20",
    ),
    (
        "lisbon",
        "Tile painting workshop",
        "talks",
        d(1, 20),
        None,
        "15:00",
        "Fábrica de Azulejos",
        "Two hours painting a tile the old way; fired and ready two days later.",
        "€35",
    ),
    (
        "lisbon",
        "Derby night at the stadium",
        "sport",
        d(1, 23),
        None,
        "20:15",
        "Estádio da Luz",
        "The city's two big clubs meet; loud, and sold out early.",
        "From €30",
    ),
    (
        "lisbon",
        "New photography at the Chiado museum",
        "arts",
        d(1, 10),
        d(2, 28),
        "Tue to Sun",
        "Museu do Chiado",
        "A season of work by young Portuguese photographers.",
        "€8",
    ),
    (
        "porto",
        "Port cellars by candlelight",
        "food",
        d(2, 13),
        None,
        "18:00",
        "Vila Nova de Gaia",
        "An evening tasting down in the old lodges, with someone who makes it.",
        "€28",
    ),
    (
        "porto",
        "Carnival parade",
        "festival",
        d(2, 14),
        d(2, 16),
        "From 15:00",
        "Ribeira",
        "Three afternoons of drums, masks and floats along the river.",
        "Free",
    ),
    (
        "berlin",
        "Film festival, public screenings",
        "arts",
        d(2, 22),
        d(2, 28),
        "",
        "Potsdamer Platz and around",
        "The festival's last week, with day tickets for the public.",
        "From €10",
    ),
    (
        "berlin",
        "Sunday karaoke in the park",
        "music",
        d(2, 28),
        None,
        "15:00",
        "Mauerpark",
        "An open-air stage, a patient crowd and anyone brave enough.",
        "Free",
    ),
]
# (host, place, title, day, time, summary)
MEETUPS = [
    (
        "tomas",
        "lisbon",
        "Coffee and a walk along the river",
        d(1, 30),
        "10:00",
        "Just landed. Coffee at the kiosk, then along the water to Belém if the sun's out.",
    ),
    (
        "ines",
        "berlin",
        "Bouldering, then noodles",
        d(2, 24),
        "18:30",
        "An easy session at the hall in Kreuzberg; all levels, shoes for hire.",
    ),
]

# username: [(place, start, end, category, status, precision, title, companion)]
PLANS = {
    "maya": [
        ("lisbon", d(1, 8), d(2, 12), P, C, EX, "Lisbon flat", None),
        ("porto", d(2, 12), d(2, 19), P, C, EX, "Porto", None),
        ("berlin", d(2, 22), d(2, 28), W, C, EX, "Client visit", None),
        ("marrakesh", d(3, 4), d(3, 18), J, C, EX, "Marrakesh with Tomas", "tomas"),
        ("tbilisi", d(4, 15), d(7, 31), P, T, ABOUT, "Tbilisi base", None),
        ("athens", d(5, 30), d(6, 5), W, C, EX, "Conference", None),
        ("tokyo", d(10, 1), d(10, 31), P, IDEA, MONTH, "Japan in autumn", None),
    ],
    "tomas": [
        ("london", d(1, 3), d(1, 20), W, C, EX, "London office", None),
        ("lisbon", d(1, 28), d(2, 6), P, C, EX, "Lisbon", None),
        ("marrakesh", d(3, 4), d(3, 18), J, C, EX, "Marrakesh with Maya", "maya"),
        ("capetown", d(4, 10), d(5, 25), P, T, ABOUT, "Cape Town", None),
        ("athens", d(6, 1), d(6, 12), P, C, EX, "Athens", None),
        ("valencia", d(8, 12), d(8, 24), P, C, EX, "Valencia", None),
    ],
    "ines": [
        ("oaxaca", d(1, 1), d(2, 15), P, C, EX, "Oaxaca", None),
        ("berlin", d(2, 20), d(3, 15), W, C, EX, "Berlin", None),
        ("kazbegi", d(5, 3), d(5, 20), P, C, EX, "Hiking near Kazbegi", None),
        ("bali", d(9, 1), d(9, 30), P, IDEA, MONTH, "Bali", None),
    ],
}


def at(day, hhmm, tz):
    h, m = map(int, hhmm.split(":"))
    zone = ZoneInfo(tz)
    return datetime(day.year, day.month, day.day, h, m, tzinfo=zone), tz


SAHARA_RESEARCH = {
    "summary": "A loop of about 1,800 km from Marrakech: over the High Atlas by the "
    "Tizi n'Tichka pass, down the Dades and Todra gorges to the dunes of Erg Chebbi at "
    "Merzouga, and back through the Draa valley. Tarmac most of the way, with pistes "
    "for those who want them.",
    "best_months": [10, 11, 3, 4],
    "season": "Warm days and cold desert nights. From June to September the south is "
    "above 40°C; in winter the high passes can have snow.",
    "days_min": 10,
    "days_max": 14,
    "cost_low": 1900,
    "cost_high": 2700,
    "cost_currency": "EUR",
    "cost_note": "Per rider for two weeks: bike rental is the biggest item, then riads, "
    "fuel and food. Flights not included.",
    "contacts": [
        {
            "name": "Atlas Moto Rentals",
            "kind": "rental",
            "note": "Trail bikes from Marrakech, panniers included.",
            "url": "https://example.com/atlas-moto",
        },
        {
            "name": "Erg Chebbi Camps",
            "kind": "tour",
            "note": "Desert camps you can ride to; secure parking.",
            "url": "https://example.com/erg-chebbi",
        },
    ],
    "steps": [
        "Check your licence covers the bike you want to rent.",
        "Book the bikes two to three months ahead for October.",
        "Take travel insurance that covers riding a motorbike.",
        "Book the first and last nights in Marrakech; the rest can wait.",
    ],
    "paperwork": "Many passports get 90 days without a visa; check yours with the "
    "embassy. Rental firms ask for a full motorcycle licence and often an "
    "international permit.",
    "risks": "Sandstorms in spring, long distances between fuel in the far south, "
    "and night riding is best avoided.",
    "sources": [
        {"title": "Visit Morocco", "url": "https://www.visitmorocco.com/en"},
        {"title": "Morocco: entry requirements", "url": "https://www.consulat.ma/en"},
    ],
}
IDEAS = [
    {
        "title": "Motorbike through the Atlas and the Sahara",
        "place": "Morocco",
        "country": "MA",
        "why": "Cheap rental and fuel, short flights from Europe, and the roads are the "
        "point: passes, gorges and dunes in one loop.",
        "months": [10, 11, 3, 4],
        "days": 14,
        "budget": "about $2,600 without flights",
    },
    {
        "title": "The Ha Giang loop and the far north",
        "place": "Ha Giang, Vietnam",
        "country": "VN",
        "why": "Small bikes, big limestone country. Well within budget, so there is "
        "room for a week on the coast afterwards.",
        "months": [3, 4, 10, 11],
        "days": 12,
        "budget": "about $1,500 without flights",
    },
    {
        "title": "Ladakh: Manali to Leh",
        "place": "Ladakh, India",
        "country": "IN",
        "why": "The high passes are open only in summer, and two weeks is the least "
        "you need to get used to the altitude. Tight but possible on $3,000.",
        "months": [6, 7, 8, 9],
        "days": 14,
        "budget": "about $2,200 without flights",
    },
]


class Command(BaseCommand):
    help = "Create made-up users maya, tomas and ines with plans, for homepage screenshots."

    def add_arguments(self, parser):
        parser.add_argument("--password", default="demo-pass-123", help="Password for all three.")

    @transaction.atomic
    def handle(self, *args, password, **opts):
        User = get_user_model()
        users = {}
        for username, name, colour in PEOPLE:
            user = User.objects.filter(username=username).first()
            if user is None:
                user = User.objects.create_user(username=username, first_name=name)
            user.set_password(password)
            user.save()
            user.person.name, user.person.colour = name, colour
            user.person.save()
            users[username] = user
        persons = {u: users[u].person for u in users}

        Stay.objects.filter(person__in=persons.values()).delete()
        Trip.objects.filter(owner__in=users.values()).delete()
        Booking.objects.filter(owner__in=users.values()).delete()
        Expense.objects.filter(owner__in=users.values()).delete()

        places = {}
        for key, (name, city, country, lat, lng) in PLACES.items():
            places[key], _ = Place.objects.get_or_create(
                source="demo",
                source_id=key,
                defaults=dict(name=name, city=city, country=country, lat=lat, lng=lng),
            )

        stays = {}
        for username, plan in PLANS.items():
            for key, start, end, cat, status, precision, title, companion in plan:
                stay = Stay.objects.create(
                    person=persons[username],
                    place=places[key],
                    start_date=start,
                    end_date=end,
                    category=cat,
                    status=status,
                    date_precision=precision,
                    title=title,
                    visibility=Visibility.FRIENDS,
                )
                if companion:
                    stay.companions.add(persons[companion])
                stays[(username, title)] = stay

        Event.objects.create(
            person=persons["maya"],
            stay=stays[("maya", "Lisbon flat")],
            title="Surf weekend",
            start_date=d(1, 23),
            end_date=d(1, 24),
            category=P,
        )

        for a in users:
            for b in users:
                if a != b:
                    Follow.objects.update_or_create(
                        follower=users[a],
                        followed=users[b],
                        defaults={
                            "status": Follow.Status.APPROVED,
                            "level": FollowLevel.DETAILS,
                            "approved_at": timezone.now(),
                        },
                    )

        maya = users["maya"]
        trip = Trip.objects.create(owner=maya, title="Portugal in spring")
        for title in ("Lisbon flat", "Porto"):
            stays[("maya", title)].trip = trip
            stays[("maya", title)].save()
        lisbon, porto = stays[("maya", "Lisbon flat")], stays[("maya", "Porto")]
        for kind, title, ref, start, end, cost, stay in [
            (
                Booking.Kind.FLIGHT,
                "Flight Berlin → Lisbon",
                "SAMPLE1",
                at(d(1, 8), "10:10", "Europe/Berlin"),
                at(d(1, 8), "12:50", "Europe/Lisbon"),
                "142.00",
                lisbon,
            ),
            (
                Booking.Kind.LODGING,
                "Flat in Graça",
                "SAMPLE2",
                at(d(1, 8), "15:00", "Europe/Lisbon"),
                at(d(2, 12), "10:00", "Europe/Lisbon"),
                "1450.00",
                lisbon,
            ),
            (
                Booking.Kind.TRAIN,
                "Train Lisbon → Porto",
                "SAMPLE3",
                at(d(2, 12), "11:09", "Europe/Lisbon"),
                at(d(2, 12), "14:00", "Europe/Lisbon"),
                "31.00",
                porto,
            ),
        ]:
            Booking.objects.create(
                owner=maya,
                kind=kind,
                title=title,
                reference=ref,
                starts_at=start[0],
                start_tz=start[1],
                ends_at=end[0],
                end_tz=end[1],
                cost=Decimal(cost),
                currency="EUR",
                trip=trip,
                stay=stay,
            )
        for kind, desc, day, planned in [
            (Expense.Kind.TRANSPORT, "Flights and trains", d(1, 8), "200"),
            (Expense.Kind.LODGING, "Lodging", d(1, 8), "1500"),
            (Expense.Kind.FOOD, "Food and drink", d(1, 8), "700"),
            (Expense.Kind.ACTIVITIES, "Surf lessons and day trips", d(1, 23), "260"),
        ]:
            Expense.objects.create(
                owner=maya,
                category=kind,
                description=desc,
                date=day,
                planned=Decimal(planned),
                currency="EUR",
                trip=trip,
            )

        profile = maya.profile
        profile.nationalities = "DE"
        profile.passport_expiry = d(9, 1)
        profile.home_currency = "EUR"
        profile.save()
        # A last legal day, as read from the stamp, on the long stay's page.
        base = Stay.objects.filter(person=maya.person, title="Tbilisi base").first()
        if base:
            visa.save_permit(maya, base, maya.person, d(8, 10), note="Stamped on arrival")

        costs.seed_demo(group.seed_demo())  # "Morocco in March", with a few shared costs
        decide.seed_demo(maya, 2027)  # "August and September: where?"
        for username, codes in BEEN.items():
            user = users[username]
            history.set_countries(user, codes.split())
            for code in LIVED[username].split():
                history.describe(user, code, status="lived")
            for key in BEEN_CITIES.get(username, []):
                history.add_city(user, places[key])
            history.set_sharing(user, True)
        self.social(users, persons, places)
        self.bucket(users, places)
        self.whats_on(users, places)
        call_command("check_overlaps", no_email=True, stdout=self.stdout)
        call_command("run_agent", no_research=True, user="maya", force=True, stdout=self.stdout)
        profile.overlaps_seen_at = timezone.now()  # no "new" pills in the screenshots
        # The timeline, lines and map open on everyone she follows, as the homepage shows them.
        profile.plans_view = {"people": "everyone"}
        profile.save(update_fields=["overlaps_seen_at", "plans_view"])
        self.stdout.write(self.style.SUCCESS("Demo ready: sign in as maya, tomas or ines."))

    def social(self, users, persons, places):
        """Trips already taken with others, tips and questions between the
        three, and the city each shows today (the Together, Friends and Right
        now tabs)."""
        maya, tomas, ines = users["maya"], users["tomas"], users["ines"]
        for where, year, title, who in TOGETHER:
            stay = Stay.objects.create(
                person=persons["maya"],
                place=places[where],
                start_date=date(year, 4, 3),
                end_date=date(year, 4, 12),
                title=title,
                category=J,
            )
            stay.companions.set([persons[name] for name in who])
        Tip.objects.filter(author__in=users.values()).delete()
        TipRequest.objects.filter(asker__in=users.values()).delete()
        tips.add_tip(
            tomas, "VN", "Bún chả Hương Liên", "Go at 11, before the queue.", "eat", "Hanoi"
        )
        tips.add_tip(
            tomas, "PE", "Walk the Salkantay instead", "Five days, far fewer people.", "do", "Cusco"
        )
        tips.add_tip(ines, "IT", "Trattoria da Enzo", "Tiny, no bookings: be early.", "eat", "Rome")
        asked = tips.ask(maya, tomas, "VN", "Vietnam in March: where would you base yourself?")
        tips.add_tip(
            tomas,
            title="Tay Ho, by the lake",
            body="Quieter than the Old Quarter, with good cafés to work from.",
            kind="area",
            city="Hanoi",
            request=asked,
        )
        tips.ask(maya, ines, "IT", "Rome or Florence for a first visit?")
        # Starred places: Maya's Portugal list, shared by link.
        PlaceList.objects.filter(owner__in=users.values()).delete()
        portugal = starred.save_list(maya, "Portugal", "Two weeks' worth, north to south.")
        for title, city, kind, lat, lng, note, been, by in (
            ("Miradouro da Senhora do Monte", "Lisbon", "do", 38.7191, -9.1327,
             "The best view of the city. Go for sunset and bring a drink.", True, ""),
            ("Taberna da Rua das Flores", "Lisbon", "eat", 38.7106, -9.1431,
             "No bookings: put your name down at seven and have a drink nearby.", True, ""),
            ("Livraria Lello", "Porto", "do", 41.1469, -8.6148,
             "Book the first slot of the day, or skip it and see the stairs from the door.",
             True, ""),
            ("Praia do Camilo", "Lagos", "do", 37.0868, -8.6686,
             "Two hundred steps down to a small cove. Mornings, before the wind.", True, ""),
            ("Quinta da Regaleira", "Sintra", "do", 38.7963, -9.3960,
             "The well is the thing. Take the early train and walk up.", True, ""),
            ("Fialho", "Évora", "eat", 38.5731, -7.9122,
             "Alentejo cooking, the old way.", False, "Tomas"),
        ):  # fmt: skip
            starred.save(
                maya,
                {"title": title, "country": "PT", "city": city, "kind": kind, "lat": lat,
                 "lng": lng, "body": note, "been": been, "recommended_by": by,
                 "lists": [portugal.pk]},
            )  # fmt: skip
        starred.share(maya, portugal.pk)
        now.set_city(tomas, places["tokyo"], 7, "Here till the 30th")
        now.set_city(ines, places["oaxaca"], 7)
        now.set_city(maya, places["lisbon"], 7)
        NoteRecipient.objects.filter(owner__in=users.values()).delete()
        TravelNote.objects.filter(owner__in=users.values()).delete()
        for name, said in (("Mum", True), ("Dad", True), ("Aunt Rosa", False)):
            person = notes.add(maya, name, f"{name.split()[-1].lower()}@example.com")
            if said:
                notes.answer(person, True)
        TravelNote.objects.create(
            owner=maya, kind="leaving", text="Maya is setting off for Lisbon", sent_to=2
        )
        TravelNote.objects.create(
            owner=maya, kind="arrived", text="Maya has arrived in Lisbon", sent_to=2
        )

    def whats_on(self, users, places):
        """Events near Maya's next stays, as the research would find them (made
        up here, with placeholder links), and two meetups from the others."""
        Happening.objects.filter(by="agent", url__startswith="https://example.com/").delete()
        Happening.objects.filter(added_by__in=users.values()).delete()
        for where, title, kind, starts, ends, time, venue, text, price in ON:
            place = places[where]
            Happening.objects.create(
                title=title,
                title_key=whatson.key(title),
                kind=kind,
                summary=text,
                venue=venue,
                city=place.city or place.name,
                city_key=whatson.key(place.city or place.name),
                country=place.country,
                lat=place.lat,
                lng=place.lng,
                starts=starts,
                ends=ends or starts,
                time=time,
                price=price,
                url="https://example.com/" + whatson.key(title).replace(" ", "-"),
                by="agent",
                checked_at=timezone.now(),
            )
        users["maya"].profile.event_kinds = ["music", "food", "outdoors"]
        users["maya"].profile.save(update_fields=["event_kinds"])
        today = timezone.localdate()
        for who, where, title, starts, time, text in MEETUPS:
            if starts < today:
                continue
            meetup = whatson.add(
                users[who],
                places[where],
                {"title": title, "kind": "meetup", "starts": starts, "time": time, "summary": text},
            )
            for other in users.values():
                if other.pk != meetup.added_by_id and other.username != "maya":
                    whatson.join(other, meetup.pk)

    def bucket(self, users, places):
        """Adventures for someday: Maya's, with who would join, and the ones
        the others opened or asked her along on (the Adventures page)."""
        Adventure.objects.filter(owner__in=users.values()).delete()
        made = {}
        for username, rows in ADVENTURES.items():
            for title, place, months, days, year, is_open, done, text in reversed(rows):
                made[title] = Adventure.objects.create(
                    owner=users[username],
                    title=title,
                    place=places[place],
                    months=months,
                    days=days,
                    year=year,
                    notes=text,
                    tags=ADVENTURE_TAGS.get(title, ("", ""))[0] if username == "maya" else "",
                    size=ADVENTURE_TAGS.get(title, ("", ""))[1] if username == "maya" else "",
                    openness="friends" if is_open else "private",
                    status="done" if done else "someday",
                )
        maya, tomas, ines = users["maya"], users["tomas"], users["ines"]
        bucket.answer(tomas, made["Motorbike through the Sahara"], True, "I'll bring the tent")
        bucket.answer(ines, made["Motorbike through the Sahara"], True)
        bucket.answer(tomas, made["The Karakoram Highway by motorbike"], True, "Not before June")
        bucket.invite(maya, made["Japan for the cherry blossom"], ines)
        bucket.invite(ines, made["The Camino, the last 100 km"], maya)
        bucket.answer(maya, made["The Trans-Mongolian by train"], True)
        # What the assistant found (made up here, like the rest), and an ask.
        AdventureResearch.objects.create(
            adventure=made["Motorbike through the Sahara"],
            researched_at=timezone.now() - timedelta(days=3),
            data=SAHARA_RESEARCH,
        )
        IdeaRequest.objects.filter(user=maya).delete()
        IdeaRequest.objects.create(
            user=maya,
            text="A motorbike trip somewhere in the world. I have two weeks and about $3,000.",
            status=IdeaRequest.Status.OK,
            reply="Three that fit two weeks and that budget, flights aside. "
            "The first is already close to one on your list.",
            options=IDEAS,
            added=[1],
        )
