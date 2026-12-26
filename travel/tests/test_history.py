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
        self.jody, self.lian = make_user("jody"), make_user("lian")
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
        history.set_countries(self.jody, ["PT", "ma"])
        history.add_city(self.jody, make_place("Tokyo", 35.6, 139.6, "JP"))
        self.stay(self.jody, make_place("Lima", -12, -77, "PE"), self.today - timedelta(30))
        self.stay(self.jody, make_place("Oslo", 59.9, 10.7, "NO"), self.today + timedelta(30))
        self.stay(
            self.jody, make_place("Cairo", 30, 31, "EG"), self.today - timedelta(9), status="idea"
        )
        self.stay(self.lian, make_place("Hanoi", 21, 105.8, "VN"), self.today - timedelta(9))
        been = history.countries_of(self.jody)
        self.assertEqual(set(been), {"PT", "MA", "JP", "PE"})  # not later, an idea or Lian's
        self.assertTrue(been["PE"].from_plans and not been["PE"].added)
        self.assertEqual(been["JP"].cities, ["Tokyo"])
        self.assertEqual([c["name"] for c in history.cities_of(self.jody)], ["Tokyo", "Lima"])

    def test_setting_the_list_keeps_what_was_said_about_a_country(self):
        history.set_countries(self.jody, ["PT", "ES"])
        history.describe(self.jody, "PT", status="lived", year=2019, note="Lisbon, Porto")
        self.assertEqual(history.set_countries(self.jody, ["PT", "FR"]), (1, 1))
        row = VisitedCountry.objects.get(user=self.jody, country="PT")
        self.assertEqual((row.status, row.year, row.note), ("lived", 2019, "Lisbon, Porto"))
        self.assertEqual(history.codes_of(self.jody), {"PT", "FR"})
        with self.assertRaises(history.HistoryError):
            history.set_countries(self.jody, ["PT", "ZZ"])
        with self.assertRaises(history.HistoryError):
            history.describe(self.jody, "PT", year=self.today.year + 1)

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
            self.jody,
            "Portugal (Lisbon, Porto)\n- Spain, USA; Narnia\n• South Africa\nza\n\nDR Congo",
        )
        self.assertEqual(found, ["PT", "ES", "US", "ZA", "ZA", "CD"])
        self.assertEqual(unknown, ["Narnia"])
        self.assertEqual(
            VisitedCountry.objects.get(user=self.jody, country="PT").note, "Lisbon, Porto"
        )
        self.assertEqual(history.codes_of(self.jody), {"PT", "ES", "US", "ZA", "CD"})

    def test_private_until_shared_and_then_only_to_followers(self):
        history.set_countries(self.lian, ["JP", "PE"])
        history.set_countries(self.jody, ["PT", "JP"])
        follow(self.jody, self.lian)  # jody follows lian, approved
        self.assertFalse(history.can_see(self.jody, self.lian))
        self.assertEqual(history.friends(self.jody), [])
        self.assertEqual(history.waiting(self.jody), 1)
        history.set_sharing(self.lian, True)
        self.assertTrue(history.can_see(self.jody, self.lian))
        self.assertFalse(history.can_see(self.lian, self.jody))  # one way, like follows
        self.assertFalse(history.can_see(make_user("sam"), self.lian))
        row = history.friends(self.jody)[0]
        self.assertEqual((row["user"], row["both"], row["new_to_me"]), (self.lian, 1, 1))
        self.assertEqual(row["together"], 3)
        history.set_sharing(self.lian, False)
        self.assertFalse(history.can_see(self.jody, self.lian))

    def test_a_requested_follow_sees_nothing(self):
        history.set_countries(self.lian, ["JP"])
        history.set_sharing(self.lian, True)
        follow(self.jody, self.lian, approved=False)
        self.assertFalse(history.can_see(self.jody, self.lian))

    def test_export_and_account_deletion(self):
        history.set_countries(self.jody, ["PT"])
        history.describe(self.jody, "PT", note="Lisbon")
        history.add_city(self.jody, make_place("Tokyo", 35.6, 139.6, "JP"))
        data = account_data.export(self.jody)["travel_history"]
        self.assertEqual([c["country"] for c in data["countries"]], ["PT", "JP"])
        self.assertEqual(data["countries"][0]["note"], "Lisbon")
        self.assertEqual(data["cities"], [{"name": "Tokyo", "country": "JP"}])
        account_data.delete_account(self.jody)
        self.assertFalse(VisitedCountry.objects.exists() or VisitedCity.objects.exists())


class PageTests(TestCase):
    def setUp(self):
        self.jody, self.lian = make_user("jody"), make_user("lian")
        self.url = reverse("travel:history")
        self.client.force_login(self.jody)

    def do(self, action, **data):
        return self.client.post(self.url, {"do": action, **data})

    def test_needs_sign_in(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_the_page(self):
        history.set_countries(self.jody, ["PT", "MA"])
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
        other = VisitedCity.objects.create(user=self.lian, place=tokyo)
        self.do("city_remove", id=other.pk)  # not mine: stays
        self.assertTrue(VisitedCity.objects.filter(pk=other.pk).exists())
        self.do("city_remove", id=city["id"])
        self.assertEqual(pages.props(self.client, self.url)["cities"], [])

    def test_comparing_with_a_friend(self):
        history.set_countries(self.jody, ["PT", "JP"])
        history.set_countries(self.lian, ["JP", "PE"])
        history.describe(self.lian, "PE", note="a private note", year=2020)
        url = reverse("travel:history_compare", args=["lian"])
        follow(self.jody, self.lian)
        self.assertEqual(self.client.get(url).status_code, 404)  # lian hasn't shared
        history.set_sharing(self.lian, True)
        page = self.client.get(url)
        self.assertNotContains(page, "a private note")
        self.assertNotContains(page, "2020")
        props = pages.props(self.client, url)
        self.assertEqual(props["compare"]["both"], ["JP"])
        self.assertEqual(props["compare"]["only_theirs"], ["PE"])
        self.assertEqual(props["them"]["name"], "lian")
        friends = pages.props(self.client, self.url)["friends"]
        self.assertEqual([(f["username"], f["url"]) for f in friends], [("lian", url)])
        # Not the other way round, not for yourself, not for nobody.
        self.client.force_login(self.lian)
        for name in ("jody", "lian", "nobody"):
            self.assertEqual(
                self.client.get(reverse("travel:history_compare", args=[name])).status_code, 404
            )
