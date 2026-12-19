from datetime import date

from django.contrib.auth import get_user_model

from travel.models import Person, Place, Share, Stay


def make_user(username, password="pw-12345-test"):
    return get_user_model().objects.create_user(username=username, password=password)


def make_place(name="Brussels", lat=50.85, lng=4.35, country="BE"):
    return Place.objects.create(name=name, city=name, country=country, lat=lat, lng=lng)


def make_stay(person, place=None, start=date(2027, 1, 15), end=date(2027, 1, 22), **kw):
    return Stay.objects.create(
        person=person, place=place or make_place(), start_date=start, end_date=end, **kw
    )


def make_contact(owner, name="Liam"):
    return Person.objects.create(owner=owner, name=name)


def share(owner, viewer):
    return Share.objects.create(owner=owner, viewer=viewer)
