"""Travel history: what counts as been, the numbers, the pasted list, who may
see it, and the page's actions."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from travel import account_data, countries, history
from travel.models import Stay
from travel.models_history import VisitedCity, VisitedCountry

from . import pages
from .factories import follow, make_place, make_user


class CountryListTests(TestCase):
    def test_the_world_is_195_countries_with_the_uk_as_four(self):
        self.assertEqual(countries.WORLD, 198)
        self.assertEqual(sum(countries.PER_CONTINENT.values()), 198)
        self.assertFalse(countries.listed("GB"))
        for town, lat, lng, code in [
            ("London", 51.5, -0.12, "XE"),
            ("Edinburgh", 55.95, -3.19, "XS"),
            ("Cardiff", 51.48, -3.18, "XW"),
            ("Belfast", 54.6, -5.93, "XI"),
            ("Chester", 53.19, -2.89, "XE"),
            ("Wrexham", 53.05, -2.99, "XW"),
            ("Gretna", 54.99, -3.07, "XS"),
            ("Lerwick", 60.15, -1.14, "XS"),
        ]:
            self.assertEqual(countries.part_at("GB", lat, lng), code, town)
        self.assertEqual(countries.part_at("FR", 48.85, 2.35), "FR")
        # A place still carries GB; only history tells the four apart.
        self.assertEqual(
            (countries.find("Scotland"), countries.find_history("Scotland")), ("GB", "XS")
        )
        self.assertFalse(countries.ALL["GL"].sovereign)
        self.assertEqual(len({c.name for c in countries.ALL.values()}), len(countries.ALL))

    def test_names_people_type(self):
        for text, code in [
            ("USA", "US"),
            ("uk", "GB"),
            ("Côte d’Ivoire".replace("’", "'"), "CI"),
            ("Czech Republic", "CZ"),
            ("the gambia", "GM"),
            ("za", "ZA"),
            ("  South   Africa ", "ZA"),
            ("Turkey", "TR"),
            ("Guinea-Bissau", "GW"),
        ]:
            self.assertEqual(countries.find(text), code, text)
        self.assertIsNone(countries.find("Narnia"))
        self.assertIsNone(countries.find(""))


class HistoryTests(TestCase):
    def setUp(self):
        self.josh, self.liam = make_user("josh"), make_user("liam")
        self.today = timezone.localdate()

    def stay(self, user, place, start, days=5, **kw):
        return Stay.objects.create(
            person=user.person,
            place=place,
            start_date=start,
            end_date=start + timedelta(days),
            **kw,
        )

    def test_ticked_countries_cities_and_past_stays_all_count(self):
        history.set_countries(self.josh, ["PT", "ma"])
        history.add_city(self.josh, make_place("Tokyo", 35.6, 139.6, "JP"))
        self.stay(self.josh, make_place("Lima", -12, -77, "PE"), self.today - timedelta(30))
        self.stay(self.josh, make_place("Oslo", 59.9, 10.7, "NO"), self.today + timedelta(30))
        self.stay(
            self.josh, make_place("Cairo", 30, 31, "EG"), self.today - timedelta(9), status="idea"
        )
        self.stay(self.liam, make_place("Hanoi", 21, 105.8, "VN"), self.today - timedelta(9))
        been = history.countries_of(self.josh)
        self.assertEqual(set(been), {"PT", "MA", "JP", "PE"})  # not later, an idea or Liam's
        self.assertTrue(been["PE"].from_plans and not been["PE"].added)
        self.assertEqual(been["JP"].cities, ["Tokyo"])
        self.assertEqual([c["name"] for c in history.cities_of(self.josh)], ["Tokyo", "Lima"])

    def test_setting_the_list_keeps_what_was_said_about_a_country(self):
        history.set_countries(self.josh, ["PT", "ES"])
        history.describe(self.josh, "PT", status="lived", year=2019, note="Lisbon, Porto")
        self.assertEqual(history.set_countries(self.josh, ["PT", "FR"]), (1, 1))
        row = VisitedCountry.objects.get(user=self.josh, country="PT")
        self.assertEqual((row.status, row.year, row.note), ("lived", 2019, "Lisbon, Porto"))
        self.assertEqual(history.codes_of(self.josh), {"PT", "FR"})
        with self.assertRaises(history.HistoryError):
            history.set_countries(self.josh, ["PT", "ZZ"])
        with self.assertRaises(history.HistoryError):
            history.describe(self.josh, "PT", year=self.today.year + 1)

    def test_numbers(self):
        s = history.stats({"PT", "ES", "MA", "GL", "HK"})
        self.assertEqual((s["places"], s["countries"], s["territories"]), (5, 3, 2))
        self.assertEqual(s["percent"], round(100 * 3 / 198))
        self.assertEqual(s["continents"], 4)  # Europe, Africa, North America, Asia
        europe = next(r for r in s["by_continent"] if r["key"] == "EU")
        self.assertEqual((europe["been"], europe["total"]), (2, 48))

    def test_comparing_two_people(self):
        c = history.compare({"PT", "ES", "MA"}, {"ES", "JP", "PE", "MA", "CL"})
        self.assertEqual(c["both"], ["ES", "MA"])
        self.assertEqual(c["only_mine"], ["PT"])
        self.assertEqual(c["only_theirs"], ["CL", "JP", "PE"])
        self.assertEqual(c["alike"], round(100 * 2 / 6))
        self.assertEqual(c["together"]["countries"], 6)
        self.assertEqual(history.compare(set(), set())["alike"], 0)

    def test_a_pasted_list(self):
        found, unknown = history.import_text(
            self.josh,
            "Portugal (Lisbon, Porto)\n- Spain, USA; Narnia\n• South Africa\nza\n\nDR Congo",
        )
        self.assertEqual(found, ["PT", "ES", "US", "ZA", "ZA", "CD"])
        self.assertEqual(unknown, ["Narnia"])
        self.assertEqual(
            VisitedCountry.objects.get(user=self.josh, country="PT").note, "Lisbon, Porto"
        )
        self.assertEqual(history.codes_of(self.josh), {"PT", "ES", "US", "ZA", "CD"})

    def test_private_until_shared_and_then_only_to_followers(self):
        history.set_countries(self.liam, ["JP", "PE"])
        history.set_countries(self.josh, ["PT", "JP"])
        follow(self.josh, self.liam)  # josh follows liam, approved
        self.assertFalse(history.can_see(self.josh, self.liam))
        self.assertEqual(history.friends(self.josh), [])
        self.assertEqual(history.waiting(self.josh), 1)
        history.set_sharing(self.liam, True)
        self.assertTrue(history.can_see(self.josh, self.liam))
        self.assertFalse(history.can_see(self.liam, self.josh))  # one way, like follows
        self.assertFalse(history.can_see(make_user("sam"), self.liam))
        row = history.friends(self.josh)[0]
        self.assertEqual((row["user"], row["both"], row["new_to_me"]), (self.liam, 1, 1))
        self.assertEqual(row["together"], 3)
        history.set_sharing(self.liam, False)
        self.assertFalse(history.can_see(self.josh, self.liam))

    def test_a_requested_follow_sees_nothing(self):
        history.set_countries(self.liam, ["JP"])
        history.set_sharing(self.liam, True)
        follow(self.josh, self.liam, approved=False)
        self.assertFalse(history.can_see(self.josh, self.liam))

    def test_export_and_account_deletion(self):
        history.set_countries(self.josh, ["PT"])
        history.describe(self.josh, "PT", note="Lisbon")
        history.add_city(self.josh, make_place("Tokyo", 35.6, 139.6, "JP"))
        data = account_data.export(self.josh)["travel_history"]
        self.assertEqual([c["country"] for c in data["countries"]], ["PT", "JP"])
        self.assertEqual(data["countries"][0]["note"], "Lisbon")
        self.assertEqual(data["cities"], [{"name": "Tokyo", "country": "JP"}])
        account_data.delete_account(self.josh)
        self.assertFalse(VisitedCountry.objects.exists() or VisitedCity.objects.exists())


class PageTests(TestCase):
    def setUp(self):
        self.josh, self.liam = make_user("josh"), make_user("liam")
        self.url = reverse("travel:history")
        self.client.force_login(self.josh)

    def do(self, action, **data):
        return self.client.post(self.url, {"do": action, **data})

    def test_needs_sign_in(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_the_page(self):
        history.set_countries(self.josh, ["PT", "MA"])
        props = pages.props(self.client, self.url)
        self.assertEqual(len(props["countries"]), len(countries.ALL) - 1)  # no "United Kingdom"
        self.assertEqual(set(props["been"]), {"PT", "MA"})
        self.assertEqual(props["stats"]["countries"], 2)
        self.assertFalse(props["sharing"])
        self.assertEqual(props["friends"], [])

    def test_actions(self):
        self.assertRedirects(self.do("set", codes=["PT", "ES", "JP"]), self.url)
        self.do("describe", code="PT", status="lived", year="2019", note="Lisbon")
        self.do("remove", code="ES")
        self.do("import", text="Peru, Chile")
        self.do("sharing", on="1")
        props = pages.props(self.client, self.url)
        self.assertEqual(set(props["been"]), {"PT", "JP", "PE", "CL"})
        self.assertEqual(props["been"]["PT"]["status"], "lived")
        self.assertEqual(props["been"]["PT"]["year"], 2019)
        self.assertTrue(props["sharing"])
        self.assertEqual(self.do("nonsense").status_code, 404)
        self.do("describe", code="PT", year="soon")  # said, not saved
        self.assertEqual(pages.props(self.client, self.url)["been"]["PT"]["year"], 2019)

    def test_adding_and_removing_a_city(self):
        tokyo = make_place("Tokyo", 35.6, 139.6, "JP")
        self.assertRedirects(self.do("city_add", **{"city-place_id": tokyo.pk}), self.url)
        city = pages.props(self.client, self.url)["cities"][0]
        self.assertEqual((city["name"], city["country"]), ("Tokyo", "JP"))
        self.assertEqual(self.do("city_add").status_code, 422)  # no place picked
        other = VisitedCity.objects.create(user=self.liam, place=tokyo)
        self.do("city_remove", id=other.pk)  # not mine: stays
        self.assertTrue(VisitedCity.objects.filter(pk=other.pk).exists())
        self.do("city_remove", id=city["id"])
        self.assertEqual(pages.props(self.client, self.url)["cities"], [])

    def test_comparing_with_a_friend(self):
        history.set_countries(self.josh, ["PT", "JP"])
        history.set_countries(self.liam, ["JP", "PE"])
        history.describe(self.liam, "PE", note="a private note", year=2020)
        url = reverse("travel:history_compare", args=["liam"])
        follow(self.josh, self.liam)
        self.assertEqual(self.client.get(url).status_code, 404)  # liam hasn't shared
        history.set_sharing(self.liam, True)
        page = self.client.get(url)
        self.assertNotContains(page, "a private note")
        self.assertNotContains(page, "2020")
        props = pages.props(self.client, url)
        self.assertEqual(props["compare"]["both"], ["JP"])
        self.assertEqual(props["compare"]["only_theirs"], ["PE"])
        self.assertEqual(props["them"]["name"], "liam")
        friends = pages.props(self.client, self.url)["friends"]
        self.assertEqual([(f["username"], f["url"]) for f in friends], [("liam", url)])
        # Not the other way round, not for yourself, not for nobody.
        self.client.force_login(self.liam)
        for name in ("josh", "liam", "nobody"):
            self.assertEqual(
                self.client.get(reverse("travel:history_compare", args=[name])).status_code, 404
            )
