"""Starred places: tips with a spot on the map, kept in lists that can be
shared by link. The link shows the note for friends and nothing private."""

import json
from urllib.parse import quote, unquote

from django.test import Client, TestCase
from django.urls import reverse

from travel import history, mcp, starred, tips
from travel.models_social import PlaceList, Tip

from . import pages
from .factories import make_place, make_stay, make_user, share

MAPS = "https://www.google.com/maps/place/Playa+de+Sonabia/@43.4128,-3.3301,15z"
NOTE = "Do yourself a favour and spend a day on the nudist beach here."
SECRET = "Parking fills by ten. Told by Inès in Bilbao."


class Base(TestCase):
    def setUp(self):
        self.maya = make_user("maya")
        self.tomas = make_user("tomas")
        self.client.force_login(self.maya)

    def beach(self, **extra):
        return starred.save(
            self.maya,
            {
                "title": "Playa de Sonabia",
                "country": "ES",
                "city": "Liendo, Cantabria",
                "kind": "do",
                "body": NOTE,
                "link": MAPS,
                "recommended_by": "Inès",
                "private_note": SECRET,
                **extra,
            },
        )

    def call(self, tool, /, **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            self.maya,
            {"read", "write"},
            "mcp:Claude",
        )
        return reply.get("error") or reply["result"]

    def ok(self, tool, /, **arguments):
        result = self.call(tool, **arguments)
        self.assertFalse(result.get("isError") or "code" in result, result)
        return result["structuredContent"]


class PlaceTests(Base):
    def test_a_map_link_sets_the_pin(self):
        tip = self.beach()
        self.assertEqual((tip.lat, tip.lng), (43.4128, -3.3301))
        self.assertTrue(tip.been)

    def test_a_place_saves_without_a_spot_and_still_has_a_map_link(self):
        tip = self.beach(link="")
        self.assertIsNone(tip.lat)
        self.assertIn("Playa%20de%20Sonabia", starred.map_link(tip))

    def test_open_in_maps_opens_the_place_and_not_its_numbers(self):
        search = "https://www.google.com/maps/search/?api=1&query="
        named = f"{search}Playa%20de%20Sonabia%2C%20Liendo%2C%20Cantabria%2C%20Spain"
        spot = {"lat": "43.4128", "lng": "-3.3301"}
        link = lambda **extra: starred.map_link(self.beach(**{"link": "", **spot, **extra}))  # noqa: E731
        self.assertEqual(link(), named)
        self.assertEqual(
            link(google_place_id="ChIJmadeUp_12-x"), f"{named}&query_place_id=ChIJmadeUp_12-x"
        )
        # Their own Google Maps link points at the right place already.
        for own in ("https://maps.app.goo.gl/madeUp1", "https://www.google.es/maps?cid=12"):
            self.assertEqual(link(link=own), own)
        # A page about it is no map, and a link to bare numbers opens only those.
        for other in (
            "https://sonabia.example/maps",
            "https://google.com.maps.example/maps/",
            f"{search}43.4128,-3.3301",
            "https://maps.google.com/?q=43.4128,-3.3301",
            "https://www.google.com/maps/place/43.4128,-3.3301/@43.4,-3.3,17z",
            "https://www.google.com/maps/@43.4128,-3.3301,17z",
            MAPS,  # a name without its data opens an empty page
        ):
            self.assertEqual(link(link=other), named, other)
        # What a computer copies names the place, but has no id: with one, that wins.
        self.assertIn("query_place_id=", link(link=MAPS, google_place_id="ChIJmadeUp_12-x"))
        # Nothing to search for: its spot.
        for title in ("Dropped pin", "43.4128, -3.3301"):
            self.assertEqual(link(title=title), f"{search}43.4128%2C-3.3301")

    def test_the_search_is_for_a_name_and_not_for_a_way_there(self):
        for title, asked in {
            "Sunday craft market, from the Old Gate (Rua Falsa)": "Sunday craft market",
            "Night market from the Old Gate": "Night market",
            "Night Market from Old Gate to River Stage": "Night Market",
            "Sunset walk - to the lighthouse": "Sunset walk",
            "Marché du soir, de la porte au quai": "Marché du soir",
            "Marché du soir depuis la porte": "Marché du soir",
            "Mercado nocturno, desde la puerta": "Mercado nocturno",
            "Paseo largo hasta el faro": "Paseo largo",
            "سوق الليل، من الباب القديم": "سوق الليل",
            "سوق الليل من الباب إلى النهر": "سوق الليل",
            # Names, and kept whole.
            "Farm to Table": "Farm to Table",
            "Love Letters from Above": "Love Letters from Above",
            "The Road to Nowhere": "The Road to Nowhere",
            "Café next to the station": "Café next to the station",
            "Salon de thé à la menthe": "Salon de thé à la menthe",
            "Tapas, Vino y Más": "Tapas, Vino y Más",
            "(untitled)": "(untitled)",
        }.items():
            self.assertEqual(starred.search_name(title), asked)
        # With Google's id nothing is searched for, so nothing is cut.
        tip = self.beach(link="", title="Night market from the Old Gate")
        self.assertNotIn("from", starred.map_link(tip))
        tip.google_place_id = "ChIJmadeUp_12-x"
        self.assertIn("from", starred.map_link(tip))

    def test_a_pasted_google_link_brings_its_id(self):
        long = f"{MAPS}/data=!4m6!3m5!1s0x0:0x{'1' * 90}!8m2!3d43.41!4d-3.33!16s%2Fg%2F1!19s"
        form = {"do": "place", "title": "Bar Falso", "country": "ES", "kind": "eat", "been": "yes"}
        self.client.post("/starred/", form | {"link": f"{long}ChIJmadeUp_12-x?entry=ttu&hl=en"})
        tip = Tip.objects.get()
        self.assertEqual(tip.google_place_id, "ChIJmadeUp_12-x")
        # The rest is too long to keep, and not needed to open the place.
        self.assertIn("/maps/search/?api=1&query=", tip.link)
        self.assertEqual(starred.place_id_in(tip.link), "ChIJmadeUp_12-x")
        self.assertEqual((tip.lat, tip.lng), (43.41, -3.33))
        self.assertIn("query_place_id=ChIJmadeUp_12-x", starred.map_link(tip))
        # Saving again keeps it.
        self.client.post("/starred/", form | {"id": tip.pk, "link": tip.link, "city": "Liendo"})
        tip.refresh_from_db()
        self.assertEqual(tip.google_place_id, "ChIJmadeUp_12-x")
        search = "https://www.google.com/maps/search/?api=1&query=Bar&query_place_id="
        self.client.post("/starred/", form | {"id": tip.pk, "link": f"{search}ChIJmadeUp_34-y"})
        tip.refresh_from_db()
        self.assertEqual(tip.google_place_id, "ChIJmadeUp_34-y")
        # The id came with that link, and goes with it.
        self.client.post("/starred/", form | {"id": tip.pk, "link": "https://bar.example/"})
        tip.refresh_from_db()
        self.assertEqual(tip.google_place_id, "")
        # Only from Google, and one given by hand counts more.
        self.assertEqual(
            self.beach(link="https://bar.example/?query_place_id=ChIJmadeUp_12-x").google_place_id,
            "",
        )
        own = self.beach(link=f"{search}ChIJmadeUp_34-y", google_place_id="ChIJmadeUp_12-x")
        self.assertEqual(own.google_place_id, "ChIJmadeUp_12-x")

    def test_a_long_link_with_a_long_name_keeps_its_spot_and_id(self):
        name = "%E0%B8%95" * 40
        tip = self.beach(
            link=f"https://www.google.com/maps/place/{name}/@43.4,-3.3,17z/data=!19sChIJmadeUp_12-x"
        )
        self.assertLess(len(tip.link), 200)
        self.assertEqual((tip.lat, tip.google_place_id), (43.4, "ChIJmadeUp_12-x"))
        self.assertEqual(starred.place_id_in(tip.link), "ChIJmadeUp_12-x")
        self.assertTrue(starred.place_dict(tip)["bare_link"])

    def test_a_link_from_the_address_bar_brings_the_id_its_numbers_make(self):
        numbers, known = "0x1122334455667788:0x99aabbccddeeff00", "ChIJiHdmVUQzIhERAP_u3cy7qpk"
        data = f"data=!4m16!1m9!3m8!1s{numbers}!2s{{0}}!8m2!3d43.4!4d-3.3!9m1!1b1!16s?entry=ttu"
        for title, name in (("Harbour Kitchen", "Harbour+Kitchen"), ("ร้านลม", quote("ร้านลมริมน้ำ"))):
            link = f"https://www.google.com/maps/place/{name}/@43.4,-3.3,17z/{data.format(name)}"
            link += f"&g_ep={'A' * 90}"
            tip = self.beach(title=title, link=link)
            self.assertEqual((tip.google_place_id, tip.lat), (known, 43.4))
            self.assertLessEqual(len(tip.link), 200)
            opened = starred.map_link(tip)
            self.assertTrue(opened.endswith(f"&query_place_id={known}"))
            self.assertIn(f"query={quote(title)}", opened)
            self.assertTrue(starred.place_dict(tip)["bare_link"])
            # The id goes when its link does.
            tip = starred.save(self.maya, {"link": "https://bar.example/"}, tip.pk)
            self.assertEqual(tip.google_place_id, "")

    def test_which_numbers_make_an_id(self):
        place = "https://www.google.com/maps/place/Bar+Falso/data=!4m2!3m1!1s"
        known = "ChIJiHdmVUQzIhERAP_u3cy7qpk"
        for link, found in {
            f"{place}0x1122334455667788:0x99aabbccddeeff00": known,
            f"{place}0x1122334455667788%3A0x99AABBCCDDEEFF00?hl=en": known,
            "https://maps.google.com/?q=Bar&ftid=0x1122334455667788:0x99aabbccddeeff00": known,
            # Google's own id counts more than what the numbers make.
            f"{place}0x1:0x2!19sChIJmadeUp_12-x": "ChIJmadeUp_12-x",
            f"{place}0x0:0x99aabbccddeeff00": "",
            f"{place}0x11223344556677889:0x1": "",
            "https://www.google.com/maps/dir/A/B/data=!1m5!1s0x1:0x2!1m5!1s0x3:0x4": "",
            "https://bar.example/maps/data=!1s0x1:0x2": "",
        }.items():
            self.assertEqual(starred.place_id_in(link), found, link)
        # Kept before now up to its 200th character: what is left of the number is wrong.
        cut = f"https://www.google.com/maps/place/{'x' * 130}/data=!4m2!3m1!1s0x1122:0x"
        cut += "9" * (200 - len(cut))
        self.assertEqual(len(cut), 200)
        self.assertEqual(starred.place_id_in(cut), "")
        self.assertIn("/maps/search/", starred.map_link(self.beach(link=cut)))

    def test_a_name_that_reads_as_a_way_is_searched_for_in_quotes(self):
        for title, quoted in {
            "Craft Market from Old Gate": True,
            "Farm to Table": True,
            "Marché Neuf depuis Porte Vieille": True,
            "Route vers Nulle Part": True,
            "Mercado Nuevo desde Puerta Vieja": True,
            "Camino hasta Ninguna Parte": True,
            "سوقنا إلى البحر": True,
            "Night market from the Old Gate": False,  # cut before the word already
            "Fromagerie Tomato": False,
        }.items():
            opened = unquote(starred.map_link(self.beach(link="", title=title)))
            name = starred.search_name(title)
            self.assertIn(f'query="{name}", Liendo' if quoted else f"query={name}, Liendo", opened)
        tip = self.beach(link="", title='The "Road" to Nowhere', google_place_id="ChIJmadeUp_12-x")
        self.assertNotIn("query=%22", starred.map_link(tip))  # the id is enough

    def test_a_google_link_is_not_shown_beside_open_in_maps_once_there_is_an_id(self):
        spare = lambda **more: starred.place_dict(self.beach(**more))["bare_link"]  # noqa: E731
        app, known = "https://maps.app.goo.gl/madeUp1", {"google_place_id": "ChIJmadeUp_12-x"}
        for link, without in (
            (app, False),
            (MAPS, True),
            ("https://www.google.es/maps?cid=1", False),
        ):
            self.assertEqual(spare(link=link), without, link)
            self.assertTrue(spare(link=link, **known), link)
        self.assertFalse(spare(link="https://bar.example/", **known))

    def test_a_google_place_id_is_checked_kept_and_dropped_when_the_pin_moves(self):
        tip = self.beach(google_place_id=" ChIJmadeUp_12-x ")
        self.assertEqual(tip.google_place_id, "ChIJmadeUp_12-x")
        for bad in ("short", "ChIJ&query=other", "ChIJ made up 1"):
            with self.assertRaises(tips.TipError):
                self.beach(google_place_id=bad)
        spot = {"lat": "43.4130", "lng": "-3.3300"}
        self.assertTrue(starred.save(self.maya, spot, tip.pk).google_place_id)
        mine, _new = starred.save_from(self.tomas, tip)
        self.assertEqual(mine.google_place_id, "ChIJmadeUp_12-x")
        spot = {"lat": "41.1", "lng": "-8.6"}
        self.assertEqual(starred.save(self.maya, spot, tip.pk).google_place_id, "")

    def test_the_connector_sets_and_returns_the_google_place_id(self):
        tip = self.beach(link="")
        saved = self.ok("save_starred_place", place_id=tip.pk, google_place_id="ChIJmadeUp_12-x")
        self.assertEqual(saved["place"]["google_place_id"], "ChIJmadeUp_12-x")
        (row,) = self.ok("list_starred_places")["places"]
        self.assertEqual(row["google_place_id"], "ChIJmadeUp_12-x")
        self.assertIn("query_place_id=ChIJmadeUp_12-x", row["map_link"])
        self.assertTrue(
            self.call("save_starred_place", place_id=tip.pk, google_place_id="no")["isError"]
        )

    def test_given_coordinates_win_and_bad_ones_are_refused(self):
        tip = self.beach(lat="43.5", lng="-3.4")
        self.assertEqual((tip.lat, tip.lng), (43.5, -3.4))
        with self.assertRaises(tips.TipError):
            self.beach(lat="95", lng="0")
        with self.assertRaises(tips.TipError):
            self.beach(lat="43.5", lng="")

    def test_spots_in_other_link_shapes(self):
        self.assertEqual(
            starred.spot_in("https://maps.google.com/?q=-33.9249,18.4241"), (-33.9249, 18.4241)
        )
        self.assertEqual(
            starred.spot_in("https://www.google.com/maps/place/X/data=!3d-33.95!4d18.46"),
            (-33.95, 18.46),
        )
        self.assertIsNone(starred.spot_in("https://maps.app.goo.gl/abc123"))

    def test_changing_keeps_the_pin_when_none_is_sent(self):
        tip = self.beach()
        starred.save(self.maya, {"title": "Sonabia beach", "lat": "", "lng": ""}, tip.pk)
        tip.refresh_from_db()
        self.assertEqual((tip.title, tip.lat), ("Sonabia beach", 43.4128))

    def test_a_friend_reads_a_visited_place_as_a_tip_without_the_private_parts(self):
        share(self.maya, self.tomas)
        tip = self.beach()
        row = tips.tip_dict(tip, self.tomas)
        self.assertNotIn("private_note", row)
        self.assertNotIn("recommended_by", row)
        self.assertNotIn(SECRET, json.dumps(row))

    def test_somewhere_not_visited_is_never_a_tip_for_others(self):
        self.beach(been=False)
        seen = Tip.objects.none()
        with self.subTest("whatever the friend may see"):
            seen = tips.visible(self.tomas)
        self.assertEqual(seen.filter(author=self.maya, been=False).count(), 0)
        self.assertEqual(tips.visible(self.maya).count(), 1)

    def test_the_owners_page_lists_places_and_takes_the_form(self):
        self.client.post(
            reverse("travel:starred"),
            {
                "do": "place",
                "title": "Playa de Sonabia",
                "country": "ES",
                "kind": "do",
                "note": NOTE,
                "link": MAPS,
                "been": "no",
                "recommended_by": "Inès",
            },
        )
        props = pages.props(self.client, reverse("travel:starred"))
        place = props["places"][0]
        self.assertEqual(
            (place["title"], place["been"], place["lat"]), ("Playa de Sonabia", False, 43.4128)
        )
        self.assertEqual(place["recommended_by"], "Inès")
        nav = pages.page(self.client, "/")["shared"]["nav"]
        self.assertIn("starred", json.dumps(nav))

    def test_another_person_cannot_change_or_list_it(self):
        tip = self.beach()
        with self.assertRaises(tips.TipError):
            starred.save(self.tomas, {"title": "Mine now"}, tip.pk)
        self.assertEqual(starred.places(self.tomas).count(), 0)


class ListTests(Base):
    def setUp(self):
        super().setUp()
        self.tip = self.beach()
        self.wish = self.beach(title="Cueva de la Ballena", been=False, link="", body="")
        self.list = starred.save_list(self.maya, "Cantabria", "A weekend's worth.")
        starred.change_places(self.maya, self.list.pk, [self.tip.pk, self.wish.pk])

    def url(self):
        return reverse("travel:starred_shared", args=[PlaceList.objects.get().token])

    def test_private_until_a_link_is_made(self):
        self.assertIsNone(self.list.token)
        self.assertEqual(self.client.get("/starred/list/" + "x" * 32 + "/").status_code, 404)
        self.assertIsNone(starred.public(""))
        self.assertIsNone(starred.public("short"))

    def test_the_link_opens_without_an_account_and_is_not_indexed(self):
        starred.share(self.maya, self.list.pk)
        self.client.logout()
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertIn("noindex", response["X-Robots-Tag"])
        self.assertContains(response, "Playa de Sonabia")
        self.assertContains(response, "nudist beach")

    def test_choosing_a_language_on_a_shared_list_works_signed_out(self):
        starred.share(self.maya, self.list.pk)
        visitor = Client(enforce_csrf_checks=True)
        page = visitor.get(self.url())
        # With "no-referrer" a browser sends "Origin: null", which is refused.
        self.assertEqual(page["Referrer-Policy"], "same-origin")
        form = {"language": "fr", "next": self.url()}
        form["csrfmiddlewaretoken"] = visitor.cookies["csrftoken"].value
        refused = visitor.post("/language/", form, HTTP_ORIGIN="null")
        self.assertEqual(refused.status_code, 403)
        done = visitor.post("/language/", form, HTTP_ORIGIN="http://testserver")
        self.assertRedirects(done, self.url())
        self.assertEqual(visitor.get(self.url())["Content-Language"], "fr")

    def test_a_link_to_a_bare_spot_is_not_shown(self):
        starred.save(self.maya, {"link": "https://www.google.com/maps?q=43.4,-3.3"}, self.tip.pk)
        starred.share(self.maya, self.list.pk)
        self.assertEqual(starred.public(PlaceList.objects.get().token)["places"][0]["link"], "")

    def test_the_shared_page_never_carries_what_is_private(self):
        make_stay(self.maya.person, make_place("Bilbao", 43.26, -2.93, "ES"), title="Bilbao week")
        starred.share(self.maya, self.list.pk)
        self.client.logout()
        html = self.client.get(self.url()).content.decode()
        data = json.dumps(pages.page(self.client, self.url()))
        for text in (html, data):
            for hidden in (SECRET, "Inès", "recommended_by", "private_note", "Bilbao", "stay"):
                self.assertNotIn(hidden, text)
        listed = pages.props(self.client, self.url())["list"]
        self.assertEqual(
            sorted(listed["places"][0]),
            sorted(
                ["id", "title", "city", "country", "country_name", "kind", "kind_label", "note",
                 "link", "map_link", "lat", "lng", "been", "spot"]
            ),
        )  # fmt: skip
        self.assertEqual(sorted(listed), ["by", "intro", "name", "places"])

    def test_replacing_the_link_kills_the_old_one_and_it_can_be_switched_off(self):
        starred.share(self.maya, self.list.pk)
        old = self.url()
        self.client.post(reverse("travel:starred"), {"do": "share", "id": self.list.pk})
        self.assertNotEqual(self.url(), old)
        self.assertEqual(self.client.get(old).status_code, 404)
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        new = self.url()
        self.client.post(reverse("travel:starred"), {"do": "unshare", "id": self.list.pk})
        self.assertEqual(self.client.get(new).status_code, 404)

    def test_someone_elses_list_and_places_are_out_of_reach(self):
        with self.assertRaises(tips.TipError):
            starred.share(self.tomas, self.list.pk)
        theirs = starred.save_list(self.tomas, "Mine")
        with self.assertRaises(tips.TipError):
            starred.change_places(self.tomas, theirs.pk, [self.tip.pk])
        self.client.force_login(self.tomas)
        self.client.post(reverse("travel:starred"), {"do": "share", "id": self.list.pk})
        self.assertIsNone(PlaceList.objects.get(pk=self.list.pk).token)

    def test_removing_a_list_keeps_its_places_and_names_are_one_each(self):
        with self.assertRaises(tips.TipError):
            starred.save_list(self.maya, "Cantabria")
        starred.delete_list(self.maya, self.list.pk)
        self.assertEqual(Tip.objects.filter(author=self.maya).count(), 2)


class ConnectorTests(Base):
    def test_star_list_and_share_through_the_connector(self):
        made = self.ok("save_place_list", name="Cantabria")["list"]
        self.assertFalse(made["shared"])
        place = self.ok(
            "save_starred_place",
            title="Playa de Sonabia",
            country="Spain",
            city="Liendo, Cantabria",
            kind="do",
            note_for_friends=NOTE,
            lat=43.4128,
            lng=-3.3301,
            been=False,
            recommended_by="Inès",
            private_note=SECRET,
            list_ids=[made["list_id"]],
        )["place"]
        self.assertEqual(
            (place["lat"], place["been"], place["list_ids"]), (43.4128, False, [made["list_id"]])
        )
        out = self.ok("list_starred_places", list_id=made["list_id"], been=False)
        self.assertEqual(len(out["places"]), 1)
        self.assertIsNone(out["lists"][0]["public_link"])

        shared = self.ok("share_place_list", list_id=made["list_id"])["list"]
        self.assertTrue(
            shared["public_link"].endswith(
                reverse("travel:starred_shared", args=[PlaceList.objects.get().token])
            )
        )
        again = self.ok("share_place_list", list_id=made["list_id"], action="make")["list"]
        self.assertEqual(again["public_link"], shared["public_link"])
        new = self.ok("share_place_list", list_id=made["list_id"], action="replace")["list"]
        self.assertNotEqual(new["public_link"], shared["public_link"])
        off = self.ok("share_place_list", list_id=made["list_id"], action="stop")["list"]
        self.assertFalse(off["shared"])

    def test_a_dry_run_saves_nothing_and_saving_a_list_never_shares_it(self):
        self.ok("save_starred_place", title="Somewhere", country="Spain", dry_run=True)
        self.assertEqual(Tip.objects.count(), 0)
        made = self.ok("save_place_list", name="Cantabria", intro="Hello")["list"]
        self.ok("save_place_list", list_id=made["list_id"], name="Cantabria coast")
        self.assertIsNone(PlaceList.objects.get().token)
        self.ok("share_place_list", list_id=made["list_id"], dry_run=True)
        self.assertIsNone(PlaceList.objects.get().token)

    def test_mistakes_come_back_as_errors(self):
        for name, arguments in (
            ("save_starred_place", {"title": "No country"}),
            ("save_starred_place", {"title": "X", "country": "Spain", "list_ids": [999]}),
            ("share_place_list", {"list_id": 999}),
            ("list_starred_places", {"list_id": 999}),
        ):
            result = self.call(name, **arguments)
            self.assertTrue(result.get("isError") or "code" in result, (name, result))


class SharedSpotTests(Base):
    """One real place, a star each: saving someone's place keeps theirs theirs."""

    def setUp(self):
        super().setUp()
        self.tip = self.beach()
        self.list = starred.save_list(self.maya, "Naturist spots")
        starred.change_places(self.maya, self.list.pk, [self.tip.pk])
        starred.share(self.maya, self.list.pk)
        self.link = reverse("travel:starred_shared", args=[PlaceList.objects.get().token])
        self.code = self.tip.spot.code

    def test_every_place_has_a_spot_of_its_own_and_same_names_are_not_merged(self):
        other = starred.save(
            self.tomas,
            {"title": "Playa de Sonabia", "country": "ES", "lat": 43.4128, "lng": -3.3301},
        )
        self.assertIsNotNone(self.tip.spot_id)
        self.assertNotEqual(other.spot_id, self.tip.spot_id)
        self.assertEqual(starred.also(self.maya, [self.tip]), {})

    def test_saving_from_a_shared_list_copies_the_place_and_nothing_private(self):
        self.client.force_login(self.tomas)
        self.client.post(self.link, {"spot": self.code})
        mine = Tip.objects.get(author=self.tomas)
        self.assertEqual(mine.spot_id, self.tip.spot_id)
        self.assertEqual(
            (mine.title, mine.country, mine.city, mine.kind, mine.link, mine.lat, mine.lng),
            ("Playa de Sonabia", "ES", "Liendo, Cantabria", "do", MAPS, 43.4128, -3.3301),
        )
        self.assertEqual((mine.body, mine.private_note, mine.been), ("", "", False))
        self.assertEqual(mine.recommended_by, self.maya.person.name)
        self.assertEqual(mine.lists.count(), 0)
        # A second tap doesn't make a second one, and the page says they have it.
        self.client.post(self.link, {"spot": self.code})
        self.assertEqual(Tip.objects.filter(author=self.tomas).count(), 1)
        self.assertEqual(pages.props(self.client, self.link)["viewer"]["saved"], [self.code])

    def test_signed_out_cannot_save_and_a_wrong_code_saves_nothing(self):
        self.client.logout()
        response = self.client.post(self.link, {"spot": self.code})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/accounts/login/", response["Location"])
        self.client.force_login(self.tomas)
        self.client.post(self.link, {"spot": "nope"})
        self.assertEqual(Tip.objects.filter(author=self.tomas).count(), 0)
        # A place that isn't on this list can't be reached through its link.
        elsewhere = self.beach(title="Somewhere private")
        self.client.post(self.link, {"spot": elsewhere.spot.code})
        self.assertEqual(Tip.objects.filter(author=self.tomas).count(), 0)

    def test_the_owner_is_not_told_and_no_count_shows(self):
        starred.save_from(self.tomas, self.tip)
        self.assertEqual(starred.also(self.maya, [self.tip]), {})
        own = pages.props(self.client, reverse("travel:starred"))
        self.assertEqual(own["places"][0]["also"], [])
        self.assertNotIn("tomas", json.dumps(own).lower())
        self.client.logout()
        for text in (
            self.client.get(self.link).content.decode(),
            json.dumps(pages.page(self.client, self.link)),
        ):
            self.assertNotIn("tomas", text.lower())
            self.assertNotIn(
                "Naturist spots".lower(),
                text.lower()
                .replace('"name": "naturist spots"', "")
                .replace("naturist spots: places from", "")
                .replace("<h1>naturist spots</h1>", ""),
            )
        out = self.ok("list_starred_places")["places"][0]
        self.assertEqual(out["also_recommended_by"], [])

    def test_a_friend_who_shares_shows_by_name_once_they_have_been(self):
        mine = starred.save_from(self.tomas, self.tip)[0]
        share(self.tomas, self.maya)
        history.set_sharing(self.tomas, True)
        self.assertEqual(starred.also(self.maya, [self.tip]), {})  # still only a wish of his
        starred.save(self.tomas, {"been": True}, mine.pk)
        self.assertEqual(
            starred.also(self.maya, [self.tip]), {self.tip.pk: [self.tomas.person.name]}
        )
        own = pages.props(self.client, reverse("travel:starred"))
        self.assertEqual(own["places"][0]["also"], [self.tomas.person.name])
        # He stops sharing, and his name goes again.
        history.set_sharing(self.tomas, False)
        self.assertEqual(starred.also(self.maya, [self.tip]), {})

    def test_each_persons_edits_and_removal_leave_the_other_alone(self):
        mine = starred.save_from(self.tomas, self.tip)[0]
        starred.save(
            self.maya, {"title": "Sonabia", "body": "Changed", "lat": 1, "lng": 2}, self.tip.pk
        )
        mine.refresh_from_db()
        self.assertEqual((mine.title, mine.lat, mine.body), ("Playa de Sonabia", 43.4128, ""))
        starred.save(self.tomas, {"private_note": "Mine alone"}, mine.pk)
        self.tip.refresh_from_db()
        self.assertEqual(self.tip.private_note, SECRET)
        # The shared place froze when the second person saved it.
        self.assertEqual(mine.spot.name, "Playa de Sonabia")
        tips.delete_tip(self.maya, self.tip.pk)
        mine.refresh_from_db()
        self.assertIsNotNone(mine.spot_id)
        self.assertEqual(PlaceList.objects.get().places.count(), 0)
        tips.delete_tip(self.tomas, mine.pk)
        from travel.models_social import Spot

        self.assertFalse(Spot.objects.filter(code=self.code).exists())

    def test_saving_a_friends_tip_from_the_tips_page_and_the_connector(self):
        self.client.force_login(self.tomas)
        self.client.post(reverse("travel:history_friends"), {"do": "tip_save", "id": self.tip.pk})
        # Tomas can't read Maya's tips, so there is nothing for him to save.
        self.assertEqual(Tip.objects.filter(author=self.tomas).count(), 0)
        theirs = starred.save(
            self.tomas, {"title": "Bar Tomas", "country": "ES", "body": "His words"}
        )
        hidden = self.call("save_starred_place", copy_of=theirs.pk)
        self.assertTrue(hidden.get("isError") or "code" in hidden, hidden)
        share(self.tomas, self.maya)
        history.set_sharing(self.tomas, True)
        out = self.ok("save_starred_place", copy_of=theirs.pk, private_note="Ask for the terrace")
        self.assertFalse(out["already_starred"])
        self.assertEqual(out["place"]["note_for_friends"], "")
        self.assertEqual(out["place"]["private_note"], "Ask for the terrace")
        self.assertTrue(self.ok("save_starred_place", copy_of=theirs.pk)["already_starred"])
        row = [t for t in self.ok("get_tips")["tips"] if t["tip_id"] == theirs.pk][0]
        self.assertTrue(row["starred_by_you"])
        # The same from the tips page, and his words never came across.
        Tip.objects.filter(author=self.maya, spot=theirs.spot).delete()
        self.client.force_login(self.maya)
        self.client.post(reverse("travel:history_friends"), {"do": "tip_save", "id": theirs.pk})
        mine = Tip.objects.get(author=self.maya, spot=theirs.spot)
        self.assertEqual((mine.body, mine.recommended_by), ("", self.tomas.person.name))
        shown = pages.props(self.client, reverse("travel:history_friends"))["tips"]
        self.assertTrue([t for t in shown if t["id"] == theirs.pk][0]["saved"])
