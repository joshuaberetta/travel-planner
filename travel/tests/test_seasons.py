"""The season bank: suggestions for a stretch of dates, putting them into a
decision, sourced research, the newsletter and the connector."""

from datetime import date, timedelta
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import agent, mcp, notify, seasons, seasons_research
from travel.models import AgentRun, NewsletterSubscriber
from travel.models_decide import Decision, Priority
from travel.models_history import VisitedCountry
from travel.models_seasons import Destination, SeasonNote
from travel.services import ServiceError

from .factories import make_place, make_stay, make_user

AUG = (date(2027, 8, 2), date(2027, 8, 20))
SRC = [{"title": "Tourist board", "url": "https://example.org/when"}]


def months(rating="good", **kw):
    return [{"month": m, "rating": rating, **kw} for m in range(1, 13)]


class BankTests(TestCase):
    def test_starter_is_loaded_once(self):
        self.assertGreaterEqual(Destination.objects.count(), 30)
        self.assertEqual(SeasonNote.objects.count(), Destination.objects.count() * 12)
        self.assertEqual(seasons.load_starter(), 0)

    def test_month_days(self):
        self.assertEqual(seasons.month_days(date(2027, 7, 30), date(2027, 8, 2)), {7: 2, 8: 2})


class SuggestTests(TestCase):
    def setUp(self):
        self.user = make_user("maya")

    def names(self, **kw):
        return [p["name"] for p in seasons.suggest(self.user, *AUG, limit=20, **kw)["places"]]

    def test_months_to_avoid_are_left_out(self):
        names = self.names()
        self.assertIn("Dolomites", names)
        self.assertNotIn("Andalusia", names)  # too hot in August
        self.assertNotIn("Nepal", names)  # monsoon

    def test_a_few_bad_days_do_not_rule_a_place_out(self):
        found = seasons.suggest(self.user, date(2027, 9, 1), date(2027, 9, 28), limit=20)
        self.assertIn("Andalusia", [p["name"] for p in found["places"]])

    def test_tags_move_matches_up_with_a_reason(self):
        first = seasons.suggest(self.user, *AUG, tags=["wildlife"])["places"][0]
        self.assertIn("wildlife", [t["key"] for t in first["tags"]])
        self.assertTrue(any("wildlife" in r for r in first["reasons"]))

    def test_wishes_are_read_from_details_and_priorities(self):
        self.user.profile.interests = "hiking, co-working"
        self.user.profile.save()
        Priority.objects.create(user=self.user, label="Getting around without a car", weight="must")
        Priority.objects.create(
            user=self.user, label="Away from tourist crowds", weight="important"
        )
        wishes = seasons.wishes(self.user)
        self.assertEqual(wishes["tags"], ["hiking", "no-car", "remote-work"])
        self.assertTrue(wishes["quiet"])
        self.assertFalse(wishes["cheap"])

    def test_new_only_skips_countries_visited(self):
        self.assertIn("Dolomites", self.names(new_only=True))
        VisitedCountry.objects.create(user=self.user, country="IT")
        self.assertNotIn("Dolomites", self.names(new_only=True))
        row = next(
            p for p in seasons.suggest(self.user, *AUG, limit=20)["places"] if p["country"] == "IT"
        )
        self.assertTrue(row["been"])

    def test_gaps_between_coming_stays(self):
        today = timezone.localdate()
        person = self.user.person
        make_stay(
            person, make_place("Lisbon", country="PT"), today + timedelta(5), today + timedelta(10)
        )
        make_stay(
            person,
            make_place("Tbilisi", country="GE"),
            today + timedelta(40),
            today + timedelta(50),
        )
        (gap,) = seasons.gaps(self.user)
        self.assertEqual((gap["nights"], gap["after"], gap["before"]), (30, "Lisbon", "Tbilisi"))


class DecisionTests(TestCase):
    def setUp(self):
        self.user = make_user("maya")
        self.client.force_login(self.user)

    def test_start_a_decision_from_picks(self):
        picks = [seasons.find("Dolomites"), seasons.find("Slovenia")]
        Priority.objects.create(user=self.user, label="Hiking", weight="must")
        decision = seasons.start_decision(self.user, *AUG, picks)
        self.assertEqual(decision.title, "August: where?")
        self.assertEqual([o.title for o in decision.options.all()], ["Dolomites", "Slovenia"])
        option = decision.options.first()
        self.assertEqual(option.stops.get().place.country, "IT")
        self.assertIn("Suggested because", option.notes)
        self.assertEqual(decision.priorities.count(), 1)
        self.assertGreaterEqual(decision.versions.count(), 1)

    def test_the_same_place_is_not_added_twice(self):
        d = seasons.find("Dolomites")
        decision = seasons.start_decision(self.user, *AUG, [d])
        with self.assertRaises(ServiceError):
            seasons.add_option(self.user, decision, d)

    def test_page_and_posting_picks(self):
        page = self.client.get(
            reverse("travel:ideas"), {"start": "2027-08-02", "end": "2027-08-20"}
        )
        self.assertEqual(page.status_code, 200)
        ids = [seasons.find("Dolomites").pk, seasons.find("Iceland").pk]
        reply = self.client.post(
            reverse("travel:ideas"), {"start": "2027-08-02", "end": "2027-08-20", "place": ids}
        )
        decision = Decision.objects.get(owner=self.user)
        self.assertRedirects(reply, reverse("travel:decision_detail", args=[decision.code]))
        self.assertEqual(decision.options.count(), 2)
        # ... and more onto the same decision, with its dates.
        self.client.post(
            reverse("travel:ideas"),
            {"decision": decision.code, "place": [seasons.find("Slovenia").pk]},
        )
        self.assertEqual(decision.options.count(), 3)

    def test_page_props(self):
        page = self.client.get(
            reverse("travel:ideas"),
            {
                "start": "2027-08-02",
                "end": "2027-08-20",
                "asked": "1",
                "tag": "hiking",
                "quiet": "1",
            },
            headers={"X-Page": "1"},
        )
        props = page.json()["props"] if "props" in page.json() else page.json()
        self.assertEqual(props["months"], ["August"])
        self.assertEqual(props["wishes"], {"tags": ["hiking"], "cheap": False, "quiet": True})
        self.assertTrue(props["places"])

    def test_someone_elses_decision_is_ignored(self):
        other = seasons.start_decision(make_user("ines"), *AUG, [seasons.find("Iceland")])
        self.client.post(
            reverse("travel:ideas"),
            {"decision": other.code, "place": [seasons.find("Slovenia").pk]},
        )
        self.assertEqual(other.options.count(), 1)

    def test_signed_out(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("travel:ideas")).status_code, 302)


class ResearchTests(TestCase):
    def data(self, **kw):
        return {
            "name": "Faroe Islands", "country": "FO", "lat": 62.0, "lng": -6.8,
            "pitch": "Green cliffs, sea stacks and villages at the end of the road.",
            "tags": ["hiking", "nature", "made-up"], "cost": "pricey",
            "months": months(weather="  Cool \n and windy  "), "sources": SRC, **kw,
        }  # fmt: skip

    def test_new_destination(self):
        d = seasons.save_research(self.data(), Destination.By.CONNECTOR)
        self.assertEqual(d.tags, ["hiking", "nature"])
        self.assertEqual(d.months.count(), 12)
        self.assertEqual(d.months.first().weather, "Cool and windy")
        self.assertIsNotNone(d.checked_at)

    def test_needs_a_source_and_all_months(self):
        for bad in (
            {"sources": []},
            {"months": months()[:5]},
            {"country": "XX"},
            {"pitch": "Nice"},
        ):
            with self.assertRaises(ServiceError):
                seasons.save_research(self.data(**bad), Destination.By.CONNECTOR)
        self.assertFalse(Destination.objects.filter(name="Faroe Islands").exists())

    def test_updating_some_months_keeps_the_rest(self):
        before = seasons.find("Dolomites")
        self.assertIsNone(before.checked_at)
        d = seasons.save_research(
            {"name": "dolomites", "sources": SRC, "months": [{"month": 5, "rating": "avoid"}]},
            Destination.By.AGENT,
        )
        self.assertEqual(d.pk, before.pk)
        self.assertEqual(d.months.get(month=5).rating, "avoid")
        self.assertEqual(d.months.get(month=9).rating, "best")
        self.assertEqual(d.researched_by, "agent")

    def test_stale_lists_unchecked_first(self):
        d = seasons.save_research(self.data(), Destination.By.AGENT)
        self.assertNotIn(d, seasons.stale(100))
        Destination.objects.filter(pk=d.pk).update(checked_at=timezone.now() - timedelta(days=400))
        self.assertEqual(seasons.stale(100)[-1], d)

    def test_agent_research_saves_what_the_model_records(self):
        d = seasons.find("Slovenia")
        reply = {
            "pitch": "A small country of lakes, caves and the Julian Alps.", "climate": "Alpine.",
            "tags": ["hiking"], "cost": "middle",
            "months": months("good", crowds="quiet", prices="low", weather="", highlight=""),
            "sources": SRC,
        }  # fmt: skip
        with mock.patch("travel.agent.call", return_value=reply) as call:
            saved, run = seasons_research.research(d)
        self.assertEqual((run.user, run.purpose, run.status), (None, "seasons", "ok"))
        self.assertEqual(saved.months.get(month=1).crowds, "quiet")
        self.assertEqual(call.call_args.kwargs["tool"]["name"], "record_season")
        self.assertNotIn("maya", call.call_args.args[0])

    @override_settings(AGENT_ENABLED=True, AGENT_GLOBAL_MONTHLY_BUDGET_USD=2)
    def test_its_cost_counts_and_the_ceiling_stops_it(self):
        def call(prompt, run, **kwargs):
            run.model, run.input_tokens = "claude-opus-5-6", 1_000_000
            raise agent.AgentError("nothing")

        with mock.patch("travel.agent.call", side_effect=call) as called:
            call_command("research_seasons", limit=3, stderr=StringIO(), stdout=StringIO())
        self.assertEqual(called.call_count, 1)
        self.assertEqual(AgentRun.objects.get().cost_usd, 4)

    def test_command_does_nothing_with_the_agent_off(self):
        with mock.patch("travel.agent.call") as call:
            call_command("research_seasons")
        call.assert_not_called()


@override_settings(HOME_URL="https://example.test")
class NewsletterTests(TestCase):
    def setUp(self):
        cache.clear()  # the sign-up form's hourly limit
        now = timezone.now()
        self.yes = NewsletterSubscriber.objects.create(email="yes@example.com", confirmed_at=now)
        NewsletterSubscriber.objects.create(email="unconfirmed@example.com")
        NewsletterSubscriber.objects.create(
            email="gone@example.com", confirmed_at=now, unsubscribed_at=now
        )

    def test_picks_are_good_months_in_different_countries(self):
        rows = seasons.picks(8, count=5)
        self.assertEqual(len(rows), 5)
        self.assertEqual(len({r["country"] for r in rows}), 5)
        self.assertTrue(all(r["rating"] in ("best", "good") for r in rows))

    def test_goes_to_confirmed_addresses_once_a_week(self):
        call_command("send_newsletter")
        self.assertEqual([m.to for m in mail.outbox], [["yes@example.com"]])
        message = mail.outbox[0]
        self.assertIn("Where to go in", message.subject)
        self.assertIn("List-Unsubscribe", message.extra_headers)
        self.assertIn("/newsletter/unsubscribe/", message.body)
        call_command("send_newsletter")
        self.assertEqual(len(mail.outbox), 1)

    def test_unsubscribe_link(self):
        link = reverse(
            "travel:newsletter_unsubscribe", args=[notify.newsletter_unsubscribe_token(self.yes)]
        )
        self.assertEqual(self.client.get(link).status_code, 200)
        self.yes.refresh_from_db()
        self.assertIsNone(self.yes.unsubscribed_at)
        self.client.post(link)
        self.yes.refresh_from_db()
        self.assertIsNotNone(self.yes.unsubscribed_at)
        call_command("send_newsletter")
        self.assertEqual(mail.outbox, [])
        self.assertEqual(
            self.client.get(link.replace(link.split("/")[-2], "nope")).status_code, 404
        )

    def test_joining_again_puts_someone_back(self):
        self.client.post(reverse("travel:newsletter"), {"email": "gone@example.com"})
        self.assertIsNone(
            NewsletterSubscriber.objects.get(email="gone@example.com").unsubscribed_at
        )


class ConnectorTests(TestCase):
    def setUp(self):
        self.user = make_user("maya")

    def call(self, tool, scopes=("read", "write"), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments},
            },
            self.user,
            set(scopes),
        )
        if "error" in reply:
            return reply["error"]
        result = reply["result"]
        return {"error": result} if result.get("isError") else result["structuredContent"]

    def test_suggest_then_weigh(self):
        found = self.call("suggest_places", start="2027-08-02", end="2027-08-20", tags=["hiking"])
        self.assertTrue(found["places"])
        self.assertIn("/ideas/", found["url"])
        names = [p["name"] for p in found["places"][:2]]
        dry = self.call(
            "weigh_places", destinations=names, start="2027-08-02", end="2027-08-20", dry_run=True
        )
        self.assertTrue(dry["dry_run"])
        self.assertFalse(Decision.objects.exists())
        made = self.call("weigh_places", destinations=names, start="2027-08-02", end="2027-08-20")
        self.assertEqual(made["options"], names)
        more = self.call(
            "weigh_places", destinations=["Iceland"], decision=made["decision"]["code"]
        )
        self.assertEqual(len(more["options"]), 3)

    def test_no_dates_returns_gaps(self):
        self.assertEqual(self.call("suggest_places")["gaps"], [])

    def test_read_scope_cannot_write(self):
        reply = self.call(
            "weigh_places",
            scopes=("read",),
            destinations=["Iceland"],
            start="2027-08-02",
            end="2027-08-20",
        )
        self.assertFalse(Decision.objects.exists())
        self.assertNotIn("options", reply)

    def test_notes_and_list(self):
        self.assertEqual(
            self.call("get_season_notes", destination="Dolomites")["destination"]["country"], "IT"
        )
        self.assertGreaterEqual(len(self.call("get_season_notes")["destinations"]), 30)

    def test_save_notes_needs_sources_and_respects_fresh_ones(self):
        data = {"name": "Dolomites", "months": [{"month": 5, "rating": "fair"}]}
        self.assertIn("error", self.call("save_season_notes", **data, sources=[]))
        saved = self.call("save_season_notes", **data, sources=SRC)
        self.assertEqual(saved["saved"]["researched_by"], "A traveller's assistant")
        again = self.call("save_season_notes", **data, sources=SRC)
        self.assertIn("error", again)


@override_settings(HOME_URL="https://example.test", SIGNUP_ALERTS_TO=["owner@example.com"])
class ProviderInterestTests(TestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("travel:provider_interest")
        self.data = {
            "business": "Casa  Azul", "kind": "stay", "email": "Hello@CasaAzul.example",
            "where": "Lisbon", "site": "https://casaazul.example",
        }  # fmt: skip

    def test_stored_and_the_owner_is_told(self):
        from travel.models import ProviderLead

        reply = self.client.post(self.url, self.data)
        self.assertEqual(reply["Location"], "https://example.test/#provider-thanks")
        lead = ProviderLead.objects.get()
        self.assertEqual(
            (lead.business, lead.email, lead.kind), ("Casa Azul", "hello@casaazul.example", "stay")
        )
        self.assertEqual(mail.outbox[0].to, ["owner@example.com"])
        self.assertIn("Casa Azul", mail.outbox[0].subject)

    def test_bad_input_bots_and_floods(self):
        from travel.models import ProviderLead

        for bad in ({"email": "nope"}, {"business": " "}):
            reply = self.client.post(self.url, {**self.data, **bad})
            self.assertTrue(reply["Location"].endswith("#provider-try-again"))
        self.client.post(self.url, {**self.data, "website2": "spam"})
        self.client.post(self.url, {**self.data, "kind": "zzz", "site": "javascript:alert(1)"})
        lead = ProviderLead.objects.get()
        self.assertEqual((lead.kind, lead.website), ("other", ""))
        for _ in range(12):
            self.client.post(self.url, self.data)
        self.assertLess(ProviderLead.objects.count(), 12)
        self.assertEqual(self.client.get(self.url).status_code, 405)


@override_settings(HOME_URL="https://example.test", SIGNUP_ALERTS_TO=["owner@example.com"])
class TeamInterestTests(TestCase):
    """The Team plan's interest form on the homepage. Made-up companies only."""

    def setUp(self):
        cache.clear()
        self.url = reverse("travel:team_interest")
        self.data = {
            "company": "Made-up  Studio", "email": "Ops@Studio.example", "size": "11-25",
            "kind": "remote", "uses_now": "a shared spreadsheet", "language": "fr",
            "utm_source": "newsletter", "utm_campaign": "teams",
        }  # fmt: skip

    def test_stored_apart_from_provider_leads_and_the_owner_is_told(self):
        from travel.models import ProviderLead, TeamLead

        reply = self.client.post(self.url, self.data)
        self.assertEqual(reply["Location"], "https://example.test/fr/#team-thanks")
        lead = TeamLead.objects.get()
        self.assertEqual(
            (lead.company, lead.email, lead.size, lead.kind, lead.uses_now),
            ("Made-up Studio", "ops@studio.example", "11-25", "remote", "a shared spreadsheet"),
        )
        self.assertEqual((lead.source, lead.campaign, lead.language), ("newsletter", "teams", "fr"))
        self.assertFalse(ProviderLead.objects.exists())
        self.assertEqual(mail.outbox[0].to, ["owner@example.com"])
        self.assertIn("Made-up Studio", mail.outbox[0].subject)
        # Nothing is sent to the address given.
        self.assertEqual(len(mail.outbox), 1)

    def test_bad_input_bots_and_floods(self):
        from travel.models import TeamLead

        for bad in ({"email": "nope"}, {"company": " "}):
            reply = self.client.post(self.url, {**self.data, **bad})
            self.assertTrue(reply["Location"].endswith("#team-try-again"))
        said = self.client.post(self.url, {**self.data, "website3": "spam"})
        self.assertTrue(said["Location"].endswith("#team-thanks"))
        self.assertFalse(TeamLead.objects.exists())
        self.client.post(self.url, {**self.data, "size": "999", "kind": "zzz"})
        lead = TeamLead.objects.get()
        self.assertEqual((lead.size, lead.kind), ("2-10", "other"))
        for _ in range(12):
            self.client.post(self.url, self.data)
        self.assertLess(TeamLead.objects.count(), 12)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_the_business_page_counts_by_kind_and_size_and_names_nobody(self):
        from travel import business
        from travel.models import TeamLead

        for size, kind in (("2-10", "remote"), ("2-10", "agency"), ("51+", "remote")):
            TeamLead.objects.create(
                company="Made-up Co", email="a@co.example", size=size, kind=kind
            )
        got = business.metrics()
        self.assertEqual(got["team_leads"], 3)
        self.assertEqual(got["team_leads_by_kind"], {"remote": 2, "agency": 1, "other": 0})
        self.assertEqual(got["team_leads_by_size"], {"2-10": 2, "11-25": 0, "26-50": 0, "51+": 1})
        said = business.text(got)
        self.assertIn("Team plan interest: 3 in all", said)
        self.assertNotIn("Made-up Co", said)
