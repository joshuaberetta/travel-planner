"""What's on: events near your stays, meetups, and what gets looked up."""

import json
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import agent, business, notes, services, whatson, whatson_research
from travel.models import AgentRun
from travel.models_group import Block
from travel.models_whatson import Happening, HappeningSearch

from . import pages
from .factories import follow, full_menu, make_place, make_stay, make_user


class Base(TestCase):
    def setUp(self):
        self.jody, self.lian, self.sam = make_user("jody"), make_user("lian"), make_user("sam")
        self.today = timezone.localdate()
        self.lisbon = make_place("Lisbon", 38.72, -9.14, "PT")
        self.tokyo = make_place("Tokyo", 35.68, 139.69, "JP")
        self.stay = make_stay(self.jody.person, self.lisbon, self.day(10), self.day(20))
        self.url = reverse("travel:whats_on")

    def day(self, n):
        return self.today + timedelta(days=n)

    def target(self, place=None, month=None):
        place = place or self.lisbon
        month = month or self.day(10).replace(day=1)
        return whatson.Target(place.name, place.country, place.lat, place.lng, month, 10)

    def event(self, title="Fado night", n=12, kind="music", place=None, **kw):
        item = {
            "title": title, "kind": kind, "starts": self.day(n).isoformat(), "ends": "",
            "time": "21:00", "venue": "A tasca", "summary": "Songs.", "price": "Free",
            "url": "https://example.com/fado", **kw,
        }  # fmt: skip
        target = self.target(place, self.day(n).replace(day=1))
        self.assertEqual(whatson.save_found(target, [item]), 1)
        return Happening.objects.get(title=title)

    def meetup(self, host, n=12, audience="everyone", place=None):
        data = {"title": "Coffee", "kind": "meetup", "starts": self.day(n), "audience": audience}
        return whatson.add(host, place or self.lisbon, data)

    def titles(self, user):
        return [[h.title for h in rows] for _spot, rows in whatson.for_user(user)]


class NearTests(Base):
    def test_events_for_the_place_and_the_days_you_are_there(self):
        self.event()
        self.event("Too early", n=2)
        self.event("Elsewhere", place=self.tokyo)
        porto = make_place("Porto", 41.15, -8.61, "PT")
        self.event("Too far", place=porto)
        sintra = make_place("Sintra", 38.8, -9.38, "PT")
        self.event("A walk nearby", place=sintra, kind="outdoors")
        self.assertEqual(self.titles(self.jody), [["A walk nearby", "Fado night"]])
        self.assertEqual(self.titles(self.lian), [])  # no plans, no home

    def test_what_you_like_comes_first(self):
        self.event("Market", n=11, kind="market")
        self.event("Fado night", n=15)
        whatson.set_likes(self.jody, ["music", "meetup", "nonsense"])
        self.assertEqual(whatson.likes(self.jody), ["music"])
        self.assertEqual(self.titles(self.jody), [["Fado night", "Market"]])

    def test_at_home_between_stays(self):
        profile = self.lian.profile
        profile.home_base = self.lisbon
        profile.save()
        self.event(n=5)
        self.assertEqual(self.titles(self.lian), [["Fado night"]])
        (spot,) = whatson.spots(self.lian)
        self.assertIsNone(spot.stay)

    def test_the_page_the_dashboard_and_the_day_before_email(self):
        self.event()
        full_menu(self.jody)
        self.client.force_login(self.jody)
        (place,) = pages.props(self.client, self.url)["places"]
        self.assertEqual((place["city"], place["days"]), ("Lisbon", 10))
        self.assertEqual(place["events"][0]["url"], "https://example.com/fado")
        self.assertEqual(
            pages.props(self.client, reverse("travel:dashboard"))["on"][0]["title"], "Fado night"
        )
        self.assertEqual([e["title"] for e in notes.day_before(self.stay)["on"]], ["Fado night"])
        self.jody.email = "jody@example.com"
        self.jody.save()
        self.assertTrue(notes.send_day_before(self.stay))
        self.assertIn("Fado night", mail.outbox[0].body)

    def test_saving_preferences_from_the_page(self):
        self.client.force_login(self.jody)
        self.client.post(self.url, {"do": "kinds", "kind": ["food", "sport"]})
        self.assertEqual(pages.props(self.client, self.url)["liked"], ["food", "sport"])


class AddTests(Base):
    def test_a_travellers_event_needs_a_link_and_is_seen_by_everyone_there(self):
        data = {"title": "Jazz in the park", "kind": "music", "starts": self.day(12)}
        with self.assertRaises(services.ServiceError):
            whatson.add(self.lian, self.lisbon, data)
        with self.assertRaises(services.ServiceError):
            whatson.add(self.lian, self.lisbon, {**data, "url": "javascript:alert(1)"})
        whatson.add(self.lian, self.lisbon, {**data, "url": "https://example.com/jazz"})
        with self.assertRaises(services.ServiceError):  # the same one twice
            whatson.add(self.lian, self.lisbon, {**data, "url": "https://example.com/jazz"})
        self.assertEqual(self.titles(self.jody), [["Jazz in the park"]])

    def test_one_person_can_have_many_coming_up_but_not_without_end(self):
        self.assertEqual(whatson.most_open(self.lian), 60)
        for n in range(60):
            data = {"title": f"Coffee {n}", "kind": "meetup", "starts": self.day(12 + n)}
            whatson.add(self.lian, self.lisbon, data)
        with self.assertRaises(services.ServiceError):
            self.meetup(self.lian, n=200)

    def test_the_back_office_sets_the_limit_for_everyone_or_for_one_person(self):
        from travel import office

        boss = get_user_model().objects.create_superuser("boss", "b@example.com", "pw-1234567")
        address = reverse("travel:office")
        self.client.force_login(self.lian)
        self.assertEqual(
            self.client.post(address, {"do": "events_limit", "number": 1}).status_code, 404
        )
        self.client.force_login(boss)
        self.assertEqual(pages.props(self.client, address)["limits"]["events_open"], 60)
        self.client.post(address, {"do": "events_limit", "number": "1"})
        self.assertEqual(pages.props(self.client, address)["limits"]["events_open"], 1)
        self.meetup(self.lian, n=12)
        with self.assertRaises(services.ServiceError):
            self.meetup(self.lian, n=13)
        # One person can be given a number of their own; nobody else gets it.
        self.client.post(address, {"do": "events_limit", "number": "2", "username": "lian"})
        self.lian = get_user_model().objects.get(pk=self.lian.pk)
        self.meetup(self.lian, n=13)
        self.meetup(self.jody, n=14)
        with self.assertRaises(services.ServiceError):
            self.meetup(self.jody, n=15)
        found = pages.props(self.client, address + "?q=lian")["accounts"]
        self.assertEqual(found[0]["events_open"], 2)
        # Empty puts them back on the number for everyone; nonsense changes nothing.
        self.client.post(address, {"do": "events_limit", "number": "", "username": "lian"})
        self.assertEqual(whatson.most_open(get_user_model().objects.get(pk=self.lian.pk)), 1)
        for bad in ("0", "9999", "many", ""):
            with self.assertRaises(services.ServiceError):
                office.event_limit(boss, bad)
        self.assertEqual(whatson.most_open(self.jody), 1)

    def test_days_must_be_ahead(self):
        for n in (-2, 500):
            with self.assertRaises(services.ServiceError):
                self.meetup(self.lian, n=n)

    def test_reports_take_a_travellers_entry_off(self):
        h = self.meetup(self.lian)
        for name in ("a", "b", "c"):
            whatson.report(make_user(name), h.pk)
        self.assertEqual(self.titles(self.jody), [[]])
        self.assertEqual(Happening.objects.get(pk=h.pk).hidden, True)

    def test_adding_and_taking_off_from_the_pages(self):
        self.client.force_login(self.lian)
        form = {
            "kind": "meetup", "title": "Coffee and a walk", "starts": self.day(12).isoformat(),
            "time": "10:00", "audience": "everyone",
            "place_name": "Lisbon", "place_lat": "38.72", "place_lng": "-9.14",
            "place_country": "PT", "place_city": "Lisbon",
        }  # fmt: skip
        answer = self.client.post(reverse("travel:whats_on_add"), form)
        self.assertEqual(answer.status_code, 302, getattr(answer, "content", b"")[:300])
        h = Happening.objects.get()
        self.assertEqual((h.kind, h.city, h.added_by), ("meetup", "Lisbon", self.lian))
        self.client.force_login(self.jody)
        self.assertEqual(self.client.post(self.url, {"do": "remove", "id": h.pk}).status_code, 404)
        self.client.force_login(self.lian)
        self.client.post(self.url, {"do": "remove", "id": h.pk})
        self.assertFalse(Happening.objects.exists())


class MeetupTests(Base):
    def test_everyone_or_friends_only_and_never_the_blocked(self):
        self.meetup(self.lian, audience="friends")
        self.assertEqual(self.titles(self.jody), [[]])
        follow(self.jody, self.lian)
        self.assertEqual(self.titles(self.jody), [["Coffee"]])
        Happening.objects.update(audience="everyone")
        make_stay(self.sam.person, self.lisbon, self.day(10), self.day(20))
        self.assertEqual(self.titles(self.sam), [["Coffee"]])
        Block.objects.create(blocker=self.lian, blocked=self.sam)
        self.assertEqual(self.titles(self.sam), [[]])

    def test_saying_you_are_in(self):
        h = self.meetup(self.lian)
        self.client.force_login(self.jody)
        self.client.post(self.url, {"do": "join", "id": h.pk})
        self.client.post(self.url, {"do": "join", "id": h.pk})
        self.assertEqual(h.going.count(), 1)
        (row,) = pages.props(self.client, self.url)["places"][0]["events"]
        self.assertEqual((row["in"], row["names"], row["by"]), (True, ["jody"], "lian"))
        # Someone who isn't in sees how many, not who.
        make_stay(self.sam.person, self.lisbon, self.day(10), self.day(20))
        self.assertEqual(whatson.who(self.sam, h), [])
        self.assertEqual(whatson.who(self.lian, h), ["jody"])
        self.client.post(self.url, {"do": "leave", "id": h.pk})
        self.assertEqual(h.going.count(), 0)

    def test_not_your_own_and_not_an_event(self):
        with self.assertRaises(services.ServiceError):
            whatson.join(self.lian, self.meetup(self.lian).pk)
        with self.assertRaises(services.ServiceError):
            whatson.join(self.jody, self.event().pk)


@override_settings(AGENT_ENABLED=True, ANTHROPIC_API_KEY="test")
class ResearchTests(Base):
    def test_what_is_wanted_soonest_first_and_not_again_while_fresh(self):
        make_stay(self.lian.person, self.tokyo, self.day(3), self.day(5))
        make_stay(self.sam.person, self.lisbon, self.day(12), self.day(14))  # the same city-month
        make_stay(self.sam.person, self.tokyo, self.day(400), self.day(410))  # too far off
        porto = make_place("Porto", 41.15, -8.61, "PT")
        make_stay(self.sam.person, porto, self.day(50), self.day(52))
        wanted = whatson.wanted()
        self.assertEqual([t.city for t in wanted][:2], ["Tokyo", "Lisbon"])
        self.assertEqual(len({(t.city, t.month) for t in wanted}), len(wanted))
        for t in wanted:
            whatson.searched(t, 0)
        self.assertEqual(whatson.wanted(), [])
        # Stays within a fortnight are searched again after three days; Porto, weeks off, not yet.
        HappeningSearch.objects.update(searched_at=timezone.now() - timedelta(days=4))
        self.assertEqual({t.city for t in whatson.wanted()}, {"Tokyo", "Lisbon"})

    def test_only_sound_events_are_kept_and_found_again_is_updated(self):
        ok = {
            "title": "Fado night", "kind": "music", "starts": self.day(12).isoformat(), "ends": "",
            "time": "", "venue": "", "summary": "", "price": "", "url": "https://example.com/a",
        }  # fmt: skip
        bad = [
            {**ok, "title": "No link", "url": ""},
            {**ok, "title": "Bad link", "url": "ftp://example.com"},
            {**ok, "title": "No day", "starts": "soon"},
            {**ok, "title": "Another month", "starts": self.day(200).isoformat()},
            {**ok, "title": "Odd kind", "kind": "meetup"},
            "nonsense",
        ]
        target = self.target(month=self.day(12).replace(day=1))
        self.assertEqual(whatson.save_found(target, [ok, *bad]), 1)
        self.assertEqual(whatson.save_found(target, [{**ok, "price": "€5"}]), 1)
        self.assertEqual(Happening.objects.get().price, "€5")

    def test_research_sends_only_the_city_and_month(self):
        reply = {
            "events": [
                {
                    "title": "Fado night", "kind": "music", "starts": self.day(12).isoformat(),
                    "ends": "", "time": "21:00", "venue": "A tasca", "summary": "Songs.",
                    "price": "", "url": "https://example.com/fado",
                }
            ]
        }  # fmt: skip
        target = self.target(month=self.day(12).replace(day=1))
        with mock.patch("travel.agent.call", return_value=reply) as call:
            found, _usage = whatson_research.research(target)
        self.assertEqual(found, 1)
        self.assertEqual(call.call_args.kwargs["tool"]["name"], "record_events")
        self.assertNotIn("jody", call.call_args.args[0])
        self.assertEqual(HappeningSearch.objects.get().found, 1)

    @override_settings(EVENTS_PER_RUN=1, EVENTS_PER_MONTH=2)
    def test_the_hourly_run_keeps_to_its_allowance_and_notes_failures(self):
        make_stay(self.lian.person, self.tokyo, self.day(3), self.day(5))
        with mock.patch("travel.agent.call", side_effect=agent.AgentError("nothing")) as call:
            self.assertEqual(whatson_research.run_due(), (0, 0))
            self.assertEqual(call.call_count, 1)
            self.assertEqual(HappeningSearch.objects.get().error, "nothing")
            whatson_research.run_due()
            self.assertEqual(whatson_research.run_due(), (0, 0))  # the month's allowance is spent
            self.assertEqual(call.call_count, 2)

    def spend(self, cost):
        """A stand-in for agent.call that uses tokens worth `cost` dollars."""

        def call(prompt, run, **kwargs):
            run.model = "claude-opus-5-6"
            run.input_tokens = round(cost * 250_000)  # $4 per million
            raise agent.AgentError("nothing")

        return mock.patch("travel.agent.call", side_effect=call)

    @override_settings(EVENTS_PER_RUN=1, EVENTS_PER_MONTH=9)
    def test_its_cost_is_logged_as_nobodys_and_counts_towards_the_ceiling(self):
        make_stay(self.lian.person, self.tokyo, self.day(3), self.day(5))
        with self.spend(3) as call, override_settings(AGENT_GLOBAL_MONTHLY_BUDGET_USD=2):
            whatson_research.run_due()
            run = AgentRun.objects.get()
            self.assertEqual((run.user, run.purpose, run.status), (None, "events", "failed"))
            self.assertEqual((run.cost_usd, run.error), (3, "AgentError: nothing"))
            self.assertIsNotNone(run.finished)
            self.assertEqual(agent.spent_by_everyone_this_month(), 3)
            self.assertEqual(agent.spent_this_month(self.lian), 0)
            # The ceiling is reached: not one more search, for anyone.
            whatson_research.run_due()
            self.assertEqual(call.call_count, 1)
            self.assertIn("paused for everyone", agent.over_limit(self.lian))
        with self.spend(3) as call, override_settings(AGENT_GLOBAL_MONTHLY_BUDGET_USD=0):
            whatson_research.run_due()
            self.assertEqual(call.call_count, 1)  # no ceiling set

    def test_runs_of_nobodys_show_in_the_back_office(self):
        with self.spend(1), self.assertRaises(agent.AgentError):
            whatson_research.research(self.target(month=self.day(12).replace(day=1)))
        self.assertEqual(business.metrics()["research_usd_month"], 1.0)
        staff = get_user_model().objects.create_superuser("staff", password="pw-12345-test")
        self.client.force_login(staff)
        page = self.client.get(reverse("admin:travel_agentrun_changelist"))
        self.assertContains(page, "Events")
        run = AgentRun.objects.get()
        change = self.client.get(reverse("admin:travel_agentrun_change", args=[run.pk]))
        self.assertEqual(change.status_code, 200)

    @override_settings(AGENT_ENABLED=False)
    def test_nothing_is_looked_up_with_the_agent_off(self):
        with mock.patch("travel.agent.call") as call:
            call_command("run_agent")
        call.assert_not_called()


class BusinessTests(TestCase):
    """The owner's figures, signup sources, and organiser and featured labels."""

    def setUp(self):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        self.owner = User.objects.create_superuser("boss", "boss@example.com", "pw-12345678")
        self.ana = User.objects.create_user("ana", "ana@example.com", "pw-12345678")

    def test_figures_are_counts_and_the_page_is_the_owners_alone(self):
        from travel import business

        m = business.metrics()
        self.assertEqual(m["accounts"], 2)
        self.assertEqual(m["new_week"], 2)
        self.assertIsNone(m["paying_share"])
        self.assertNotIn("ana", business.text(m))
        url = reverse("travel:business")
        self.client.force_login(self.ana)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_report_keeps_one_row_a_week_and_emails_the_owner(self):
        from django.core import mail
        from django.core.management import call_command

        from travel.models import BusinessWeek

        call_command("business_report", stdout=StringIO())
        call_command("business_report", stdout=StringIO())
        self.assertEqual(BusinessWeek.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[0].to, ["boss@example.com"])
        out = StringIO()
        call_command("business_report", "--json", stdout=out)
        self.assertEqual(json.loads(out.getvalue())["now"]["accounts"], 2)

    def test_what_brought_a_signup_is_kept(self):
        from allauth.account.signals import user_signed_up
        from django.test import RequestFactory

        from travel import follow_link

        request = RequestFactory().get("/")
        request.session = {follow_link.SESSION_KEY: follow_link.link(self.owner)}
        user_signed_up.send(sender=type(self.ana), request=request, user=self.ana)
        self.ana.profile.refresh_from_db()
        self.assertEqual(self.ana.profile.joined_via, "follow")

    def test_featured_comes_first_and_an_organiser_is_named(self):
        today = timezone.localdate()
        base = {
            "city": "Lisbon",
            "city_key": "lisbon",
            "country": "PT",
            "lat": 38.7,
            "lng": -9.1,
            "kind": "music",
        }
        plain = Happening.objects.create(
            title="Early", title_key="early", starts=today, ends=today, **base
        )
        paid = Happening.objects.create(
            title="Later",
            title_key="later",
            starts=today + timedelta(days=3),
            ends=today + timedelta(days=3),
            featured_until=today + timedelta(days=5),
            organiser="Casa do Fado",
            by=Happening.By.PERSON,
            added_by=self.owner,
            **base,
        )
        self.assertEqual(whatson.order([plain, paid], []), [paid, plain])
        paid.featured_until = today - timedelta(days=1)
        self.assertEqual(whatson.order([plain, paid], []), [plain, paid])
        from travel.views_whatson import row

        shown = row(self.ana, paid, [])
        self.assertEqual((shown["organiser"], shown["from_traveller"]), ("Casa do Fado", False))


LINKS = {
    "lodging": ("Roomly", "https://rooms.example/s?q={city}&in={checkin}&out={checkout}&ref=v1"),
    "activities": ("Tourly", "https://tours.example/{country}/{city}"),
    "insurance": ("", ""),
}


@override_settings(AFFILIATE_LINKS=LINKS)
class PartnerLinkTests(Base):
    def setUp(self):
        super().setUp()
        self.stay = make_stay(
            self.jody.person,
            self.lisbon,
            self.today + timedelta(days=20),
            self.today + timedelta(days=27),
        )

    def test_offers_what_is_configured_and_still_needed(self):
        from travel import affiliate

        kinds = [o.kind for o in affiliate.offers(self.jody, self.stay)]
        self.assertEqual(kinds, ["lodging", "activities"])
        self.assertEqual(affiliate.offers(self.lian, self.stay), [])
        self.stay.no_lodging_needed = True
        self.stay.save()
        self.assertEqual([o.kind for o in affiliate.offers(self.jody, self.stay)], ["activities"])

    @override_settings(AFFILIATE_LINKS={k: ("", "") for k in LINKS})
    def test_nothing_is_offered_without_a_partner(self):
        from travel import affiliate, dashboard

        self.assertEqual(affiliate.offers(self.jody, self.stay), [])
        self.assertIsNone(dashboard.actions(self.jody)[0].offer)

    def test_a_click_is_counted_and_sent_on(self):
        from travel import business
        from travel.models import AffiliateClick

        self.client.force_login(self.jody)
        response = self.client.get(reverse("travel:go", args=["lodging", self.stay.code]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"],
            f"https://rooms.example/s?q=Lisbon&in={self.stay.start_date}"
            f"&out={self.stay.end_date}&ref=v1",
        )
        click = AffiliateClick.objects.get()
        self.assertEqual((click.kind, click.partner, click.country), ("lodging", "Roomly", "PT"))
        self.assertEqual(business.metrics()["partner_clicks_month"], 1)

    def test_only_for_your_own_stay_and_a_known_kind(self):
        from travel.models import AffiliateClick

        self.client.force_login(self.lian)
        url = reverse("travel:go", args=["lodging", self.stay.code])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.jody)
        for kind in ("insurance", "flights"):
            url = reverse("travel:go", args=[kind, self.stay.code])
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(AffiliateClick.objects.count(), 0)

    def test_the_dashboard_and_the_stay_page_carry_the_link(self):
        self.client.force_login(self.jody)
        action = pages.props(self.client, reverse("travel:dashboard"))["actions"][0]
        self.assertIn("Roomly", action["offer"]["text"])
        offers = pages.props(self.client, reverse("travel:stay_detail", args=[self.stay.code]))
        self.assertEqual([o["partner"] for o in offers["offers"]], ["Roomly", "Tourly"])


class OfficeTests(Base):
    """The approval queue and the connector's tools for running the site."""

    def setUp(self):
        super().setUp()
        from django.contrib.auth import get_user_model

        self.boss = get_user_model().objects.create_superuser("boss", "b@example.com", "pw-1234567")
        self.event = Happening.objects.create(
            title="Loud night",
            title_key="loud night",
            kind="music",
            city="Lisbon",
            city_key="lisbon",
            country="PT",
            lat=38.7,
            lng=-9.1,
            starts=self.today,
            ends=self.today,
            by=Happening.By.PERSON,
            added_by=self.lian,
            url="https://example.com/x",
        )

    def call(self, user, name, arguments=None, scopes=("read", "office")):
        from travel import mcp

        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
        return mcp.handle(message, user, set(scopes), "mcp:test")

    def test_only_people_who_run_the_site(self):
        from travel import office

        self.assertTrue(office.allowed(self.boss))
        self.assertFalse(office.allowed(self.jody))
        self.assertIn("error", self.call(self.jody, "office_figures"))
        self.assertIn("error", self.call(self.boss, "office_figures", scopes=("read",)))
        self.assertNotIn("error", self.call(self.boss, "office_figures"))
        self.client.force_login(self.jody)
        self.assertEqual(self.client.get(reverse("travel:office")).status_code, 404)
        self.assertFalse(
            pages.page(self.client, reverse("travel:dashboard"))["shared"]["user"]["office"]
        )

    def test_a_proposal_changes_nothing_until_approved(self):
        from travel import office
        from travel.models import Proposal

        whatson.report(self.jody, self.event.pk)
        self.assertEqual(office.reports()["events"][0]["reports"], 1)
        reply = self.call(
            self.boss,
            "office_propose",
            {
                "kind": "hide_event",
                "title": "Take off Loud night",
                "payload": {"id": self.event.pk},
            },
        )
        self.assertNotIn("error", reply)
        self.event.refresh_from_db()
        self.assertFalse(self.event.hidden)
        p = Proposal.objects.get()
        with self.assertRaises(services.NotFound):
            office.decide(self.jody, p.pk, True)
        self.client.force_login(self.boss)
        self.client.post(reverse("travel:office"), {"do": "approve", "id": p.pk})
        self.event.refresh_from_db()
        p.refresh_from_db()
        self.assertTrue(self.event.hidden)
        self.assertEqual((p.status, p.decided_by), ("done", self.boss))
        self.assertEqual(office.reports()["events"], [])
        with self.assertRaises(services.ServiceError):
            office.decide(self.boss, p.pk, False)

    def test_other_kinds_wait_to_be_done_and_a_decline_does_nothing(self):
        from travel import office

        refund = office.propose(self.boss, "refund", "Refund ana's double charge", "Charged twice.")
        with self.assertRaises(services.ServiceError):
            office.done(self.boss, refund.pk, "Refunded")
        self.assertEqual(office.decide(self.boss, refund.pk, True).status, "approved")
        self.assertEqual(office.done(self.boss, refund.pk, "Refunded in Paddle").status, "done")
        feature = office.propose(
            self.boss,
            "feature_event",
            "Feature Loud night",
            payload={"id": self.event.pk, "until": str(self.today + timedelta(days=7))},
        )
        office.decide(self.boss, feature.pk, False, "Not this one")
        self.event.refresh_from_db()
        self.assertIsNone(self.event.featured_until)
        for bad in ({"id": 999999}, {}):
            with self.assertRaises(services.ServiceError):
                office.propose(self.boss, "hide_event", "Take something off", payload=bad)

    def test_account_lookup_says_plan_and_never_plans(self):
        reply = self.call(self.boss, "office_account", {"who": "jody"})
        text = json.dumps(reply)
        self.assertIn("free", text)
        self.assertNotIn("Lisbon", text)
        self.assertIn(
            '\\"found\\": false', json.dumps(self.call(self.boss, "office_account", {"who": "x"}))
        )


class OnboardingTests(Base):
    """The getting-started emails: the next thing not done yet, a few times."""

    def setUp(self):
        super().setUp()  # jody has a stay in Lisbon in ten days
        self.now = timezone.now()
        for user in (self.jody, self.lian, self.sam):
            user.email = f"{user.username}@example.com"
            user.date_joined = self.now - timedelta(days=3)
            user.save()

    def test_each_gets_the_next_thing_once(self):
        from travel import onboarding

        self.assertEqual(onboarding.send(self.now), 2)  # lian and sam have nothing yet
        subjects = {m.subject.replace("[Travel] ", "") for m in mail.outbox}
        self.assertEqual(subjects, {"Where are you off to next?"})
        self.assertEqual(
            sorted(m.to[0] for m in mail.outbox), ["lian@example.com", "sam@example.com"]
        )
        self.assertIn("/unsubscribe/", mail.outbox[0].body)
        self.assertEqual(onboarding.send(self.now), 0)
        # Jody has plans and follows nobody: the follow link, from day five.
        later = self.now + timedelta(days=3)
        self.assertEqual(onboarding.step_for(self.jody, later)[0], "people")
        follow(self.jody, self.lian)
        self.assertIsNone(onboarding.step_for(self.jody, later))
        week = self.now + timedelta(days=7)
        self.assertEqual(onboarding.step_for(self.jody, week), ("on", {"city": "Lisbon"}))

    def test_never_two_close_together_or_after_the_first_month(self):
        from travel import onboarding

        self.assertEqual(onboarding.send_one(self.sam, self.now), "start")
        make_stay(self.sam.person, self.lisbon, self.day(30), self.day(37))
        self.assertIsNone(onboarding.step_for(self.sam, self.now + timedelta(days=2)))
        self.assertEqual(onboarding.step_for(self.sam, self.now + timedelta(days=4))[0], "people")
        self.assertIsNone(onboarding.step_for(self.sam, self.now + timedelta(days=40)))

    def test_the_link_stops_them(self):
        from travel import notify, onboarding
        from travel.models import Profile

        token = notify.unsubscribe_token(self.sam, "start")
        response = self.client.post(reverse("travel:unsubscribe", args=[token]))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Profile.objects.get(user=self.sam).getting_started_emails)
        self.sam.refresh_from_db()
        self.assertIsNone(onboarding.step_for(self.sam, self.now))
        self.assertEqual(onboarding.send(self.now), 1)  # only lian now
