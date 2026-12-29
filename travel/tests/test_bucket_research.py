"""The assistant on the bucket list: limits on what research may cost,
research on one adventure, ideas from a sentence, and extra research bought
through Paddle. Claude is mocked: the API isn't reachable from tests."""

from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from travel import agent, billing, bucket_research, mcp, services
from travel.models import AgentAllowance, AgentRun, Subscription
from travel.models_bucket import Adventure, AdventureResearch, IdeaRequest

from . import pages
from .factories import make_place, make_user
from .test_agent import fake_client, response

ON = {"AGENT_ENABLED": True, "AGENT_MONTHLY_BUDGET_USD": 2.0, "AGENT_MAX_MONTHLY_BUDGET_USD": 5.0}
FOUND = {
    "summary": "A two-week loop from Marrakech over the Atlas to the dunes at Merzouga and back.",
    "best_months": [10, 11, 3, 13],
    "season": "Cool, dry days; summer is far too hot.",
    "days_min": 14,
    "days_max": 10,
    "cost_low": 1800,
    "cost_high": 2600,
    "cost_currency": "eur",
    "cost_note": "Bike rental, fuel, riads and food.",
    "contacts": [
        {"name": "Atlas Rides", "kind": "rental", "note": "Rents 400cc bikes.", "url": "https://atlasrides.example/"},
        {"name": "No link", "kind": "tour", "note": "", "url": "javascript:alert(1)"},
    ],
    "steps": ["Book the bike.", "Sort insurance."],
    "paperwork": "A licence for the bike's class; check the visa with the embassy.",
    "risks": "Sandstorms in spring.",
    "sources": [{"title": "Visit Morocco", "url": "https://www.visitmorocco.com/en"}],
}  # fmt: skip
OPTIONS = {
    "reply": "Three that fit two weeks and $3,000.",
    "options": [
        {
            "title": "Motorbike through the Atlas and the Sahara",
            "place": "Morocco",
            "country": "MA",
            "why": "Cheap rental and fuel, and the roads are the point.",
            "months": [10, 11],
            "days": 14,
            "budget": "about $2,500 without flights",
        },
        {
            "title": "The Ha Giang loop",
            "place": "Nowhere-at-all",
            "country": "Vietnam",
            "why": "Short and cheap.",
            "months": [3, 4],
            "days": 0,
            "budget": "",
        },
    ],
}


def tool(name, data):
    return response(content=[SimpleNamespace(type="tool_use", name=name, input=data)])


def run(user, cost):
    return AgentRun.objects.create(user=user, cost_usd=Decimal(cost), status=AgentRun.Status.OK)


@override_settings(**ON)
class Base(TestCase):
    def setUp(self):
        self.jody = make_user("jody")
        self.lian = make_user("lian")
        self.morocco = make_place("Morocco", 31.8, -7.1, "MA")

    def adventure(self, **kw):
        kw.setdefault("title", "Motorbike through the Sahara")
        return Adventure.objects.create(owner=kw.pop("owner", self.jody), **kw)

    def with_claude(self, *responses):
        client = fake_client(*responses)
        return mock.patch.object(agent, "_client", return_value=client), client


class LimitTests(Base):
    def test_the_plans_budget_then_whats_set_in_the_admin(self):
        self.assertEqual(agent.monthly_budget(self.jody), Decimal("2.0"))
        run(self.jody, "1.50")
        self.assertEqual(agent.budget_left(self.jody), Decimal("0.50"))
        self.assertEqual(agent.usage(self.jody)["percent"], 75)
        AgentAllowance.objects.create(user=self.jody, monthly_budget_usd=Decimal("1.00"))
        self.assertEqual(agent.budget_left(self.jody), 0)
        self.assertIn("used up", agent.over_limit(self.jody))
        self.assertEqual(agent.over_limit(self.lian), "")

    def test_extra_is_used_only_once_the_month_is_spent(self):
        agent.add_extra(self.jody, Decimal("3"))
        first = agent.start(self.jody, AgentRun.Purpose.IDEAS)
        first.web_searches = 150  # $1.50
        agent.finish(first)
        self.assertEqual(agent.extra(self.jody), Decimal("3"))
        second = agent.start(self.jody, AgentRun.Purpose.IDEAS)
        second.web_searches = 100  # $1.00: 50 cents over the $2 budget
        agent.finish(second)
        self.assertEqual(agent.extra(self.jody), Decimal("2.5"))
        self.assertEqual(agent.budget_left(self.jody), Decimal("2.5"))
        self.assertEqual(agent.over_limit(self.jody), "")
        self.assertTrue(agent.usage(self.jody)["extra"])

    def test_paused_and_the_ceiling_for_everyone(self):
        AgentAllowance.objects.create(user=self.jody, paused=True)
        self.assertIn("paused on your account", agent.over_limit(self.jody))
        run(make_user("mia"), "4.00")
        with override_settings(AGENT_GLOBAL_MONTHLY_BUDGET_USD=4.0):
            self.assertIn("for everyone", agent.over_limit(self.lian))
            self.assertIn("for everyone", bucket_research.blocked(self.lian))
        self.assertEqual(agent.over_limit(self.lian), "")

    @override_settings(BILLING_ENABLED=True)
    def test_a_paid_feature(self):
        self.assertIn("Plus", bucket_research.blocked(self.jody))
        with self.assertRaises(bucket_research.ResearchError):
            bucket_research.request(self.jody, self.adventure())
        with self.assertRaises(bucket_research.ResearchError):
            bucket_research.ask(self.jody, "A motorbike trip")
        self.assertFalse(AgentRun.objects.exists())


class ResearchTests(Base):
    def test_asked_for_then_done_by_the_hourly_run(self):
        a = self.adventure(place=self.morocco, notes="Two weeks on a rented bike.", days=12)
        with self.assertRaises(bucket_research.ResearchError):
            bucket_research.request(self.lian, a)
        bucket_research.request(self.jody, a)
        self.assertTrue(bucket_research.for_page(a, self.jody)["pending"])
        self.assertIsNone(bucket_research.for_page(a, self.lian))
        patch, client = self.with_claude(tool("record_adventure", FOUND))
        with patch:
            call_command("run_agent", stdout=mock.Mock())
            call_command("run_agent", stdout=mock.Mock())  # nothing waiting now
        self.assertEqual(client.beta.messages.create.call_count, 1)
        sent = client.beta.messages.create.call_args.kwargs
        prompt = sent["messages"][0]["content"]
        self.assertIn("Motorbike through the Sahara", prompt)
        self.assertIn("Two weeks on a rented bike.", prompt)
        self.assertNotIn("jody", prompt.lower())
        self.assertEqual(sent["tools"][0]["name"], "web_search")
        data = AdventureResearch.objects.get(adventure=a).data
        self.assertEqual(data["best_months"], [10, 11, 3])
        self.assertEqual((data["days_min"], data["days_max"]), (10, 14))
        self.assertEqual(data["cost_currency"], "EUR")
        self.assertEqual([c["name"] for c in data["contacts"]], ["Atlas Rides"])
        made = AgentRun.objects.get()
        self.assertEqual((made.purpose, made.status), ("adventure", "ok"))
        self.assertGreater(made.cost_usd, 0)
        # A friend who can see the adventure sees what was found, not the state.
        shown = bucket_research.for_page(a, self.lian)
        self.assertEqual(shown["data"]["summary"], data["summary"])
        self.assertFalse(shown["pending"])
        self.assertTrue(bucket_research.use(self.jody, a))
        a.refresh_from_db()
        self.assertEqual((a.month_list, a.days), ([10, 11, 3], 12))

    def test_it_starts_at_once_and_only_once(self):
        a = self.adventure()
        patch, client = self.with_claude(tool("record_adventure", FOUND))
        at_once = mock.patch("travel.jobs.launch", side_effect=lambda _name, work: work())
        with patch, at_once, self.captureOnCommitCallbacks(execute=True):
            bucket_research.request(self.jody, a)
        self.assertTrue(AdventureResearch.objects.get(adventure=a).data)
        with patch:
            call_command("run_agent", stdout=mock.Mock())
        self.assertEqual(client.beta.messages.create.call_count, 1)
        # While it is going on, neither the hourly job nor a second click starts another.
        with mock.patch("travel.jobs.launch") as launch:
            with self.captureOnCommitCallbacks(execute=True):
                row = bucket_research.request(self.jody, a)
            launch.assert_called_once()
            self.assertTrue(bucket_research._claim(row))
            with self.captureOnCommitCallbacks(execute=True):
                bucket_research.request(self.jody, a)
            launch.assert_called_once()
        self.assertEqual(bucket_research.run_waiting(self.jody), [])
        # Lost with its process: the hourly job does it.
        patch, client = self.with_claude(tool("record_adventure", FOUND))
        with patch, mock.patch("travel.jobs.gone", return_value=True):
            self.assertEqual(len(bucket_research.run_waiting(self.jody)), 1)

    def test_nothing_usable_is_kept_as_a_failure_and_still_costs(self):
        a = self.adventure()
        bucket_research.request(self.jody, a)
        patch, _client = self.with_claude(tool("record_adventure", {**FOUND, "sources": []}))
        with patch:
            runs = bucket_research.run_waiting(self.jody)
        self.assertEqual(runs[0].status, AgentRun.Status.FAILED)
        row = AdventureResearch.objects.get(adventure=a)
        self.assertEqual(row.data, {})
        self.assertTrue(row.error)
        self.assertIsNone(row.requested_at)

    def test_no_research_once_the_budget_is_gone(self):
        for title in ("One", "Two"):
            bucket_research.request(self.jody, self.adventure(title=title))
        run(self.jody, "2.00")
        patch, client = self.with_claude(tool("record_adventure", FOUND))
        with patch:
            self.assertEqual(bucket_research.run_waiting(self.jody), [])
        client.beta.messages.create.assert_not_called()

    def test_added_by_hand_it_is_researched_only_when_research_is_on(self):
        self.client.force_login(self.jody)
        new = {"title": "Sail the Hebrides", "openness": "private"}
        self.client.post(reverse("travel:adventure_create"), new)
        self.assertFalse(AdventureResearch.objects.exists())
        self.jody.profile.agent_research = True
        self.jody.profile.save()
        self.client.post(reverse("travel:adventure_create"), {**new, "title": "Walk the GR20"})
        self.assertEqual(AdventureResearch.objects.get().adventure.title, "Walk the GR20")

    def test_the_page_and_its_buttons(self):
        a = self.adventure(place=self.morocco)
        self.client.force_login(self.jody)
        at = reverse("travel:adventure_detail", args=[a.code])
        props = pages.page(self.client, at)["props"]
        self.assertIsNone(props["research"])
        self.assertEqual(props["assistant"]["blocked"], "")
        self.assertEqual(props["assistant"]["usage"]["percent"], 0)
        self.client.post(at, {"do": "research"})
        self.assertTrue(pages.page(self.client, at)["props"]["research"]["pending"])
        self.client.force_login(self.lian)
        self.client.post(at, {"do": "research"})  # not theirs: nothing happens

    def test_the_connector_asks_or_stores_its_own(self):
        a = self.adventure()

        def call(user, **arguments):
            reply = mcp.handle(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "research_adventure", "arguments": arguments},
                },
                user,
                {"read", "write"},
            )
            return reply["result"]

        self.assertTrue(call(self.lian, id=a.code).get("isError"))
        self.assertTrue(call(self.jody, id=a.code)["structuredContent"]["asked"])
        saved = call(self.jody, id=a.code, research=FOUND)["structuredContent"]["adventure"]
        self.assertEqual(saved["research"]["cost_high"], 2600)
        self.assertFalse(saved["research"]["waiting"])
        self.assertFalse(AgentRun.objects.exists())  # the user's own assistant did the work


class IdeasTests(Base):
    def setUp(self):
        super().setUp()
        inline = mock.patch.object(bucket_research, "launch", bucket_research.answer)
        inline.start()
        self.addCleanup(inline.stop)

    def test_ask_get_options_add_one(self):
        self.adventure(title="Already there")
        patch, client = self.with_claude(tool("suggest_adventures", OPTIONS))
        with patch:
            idea = bucket_research.ask(self.jody, " A motorbike trip, two weeks, $3,000. ")
        idea.refresh_from_db()
        sent = client.beta.messages.create.call_args.kwargs
        self.assertEqual([t["name"] for t in sent["tools"]], ["suggest_adventures"])  # no search
        self.assertIn("Already there", sent["messages"][0]["content"])
        self.assertEqual(idea.status, "ok")
        self.assertEqual(idea.options[1]["country"], "")
        self.assertEqual(AgentRun.objects.get().purpose, "ideas")

        added = bucket_research.add_option(self.jody, idea, 0)
        self.assertEqual(added.place, self.morocco)
        self.assertEqual(added.month_list, [10, 11])
        self.assertEqual(added.openness, Adventure.Openness.PRIVATE)
        self.assertIn("about $2,500", added.notes)
        self.assertIsNotNone(added.research.requested_at)
        with self.assertRaises(bucket_research.ResearchError):
            bucket_research.add_option(self.jody, idea, 0)
        # A place nobody can find: on the list all the same, off the map.
        with mock.patch(
            "travel.services.place_fields", side_effect=services.ServiceError("not found")
        ):
            self.assertIsNone(bucket_research.add_option(self.jody, idea, 1).place)
        with self.assertRaises(bucket_research.ResearchError):
            bucket_research.add_option(self.lian, idea, 0)

    def test_what_is_refused(self):
        for text in ("", "x" * 1001):
            with self.assertRaises(bucket_research.ResearchError):
                bucket_research.ask(self.jody, text)
        IdeaRequest.objects.create(user=self.jody, text="Still going")
        with self.assertRaises(bucket_research.ResearchError):
            bucket_research.ask(self.jody, "Another")
        self.assertFalse(AgentRun.objects.exists())

    def test_a_failure_and_one_lost_to_a_restart(self):
        patch, _client = self.with_claude(response(stop="end_turn"))
        with patch:
            idea = bucket_research.ask(self.jody, "Anything")
        idea.refresh_from_db()
        self.assertEqual(idea.status, "failed")
        lost = IdeaRequest.objects.create(user=self.jody, text="Lost")
        IdeaRequest.objects.filter(pk=lost.pk).update(
            created=lost.created - bucket_research.STALE * 2
        )
        self.assertEqual(bucket_research.thread(self.jody).get(pk=lost.pk).status, "failed")

    def test_the_page(self):
        self.client.force_login(self.jody)
        at = reverse("travel:bucket_ask")
        patch, _client = self.with_claude(tool("suggest_adventures", OPTIONS))
        with patch:
            self.client.post(at, {"text": "A motorbike trip"})
        props = pages.page(self.client, at)["props"]
        idea = props["thread"][0]
        self.assertEqual(len(idea["options"]), 2)
        state = self.client.get(idea["state_url"]).json()
        self.assertEqual(state, {"status": "ok"})
        self.client.post(at, {"do": "add", "id": idea["id"], "index": 0})
        self.assertTrue(pages.page(self.client, at)["props"]["thread"][0]["options"][0]["added"])
        self.client.force_login(self.lian)
        self.assertEqual(self.client.get(idea["state_url"]).status_code, 404)
        self.assertEqual(pages.page(self.client, at)["props"]["thread"], [])
        gone = {"do": "delete", "id": idea["id"]}
        self.assertEqual(self.client.post(at, gone).status_code, 404)  # not theirs
        self.client.force_login(self.jody)
        # Not while it is being answered: the answer would bring it back.
        IdeaRequest.objects.update(status="pending")
        self.client.post(at, gone)
        self.assertTrue(IdeaRequest.objects.exists())
        IdeaRequest.objects.update(status="ok")
        self.client.post(at, gone)
        self.assertFalse(IdeaRequest.objects.exists())
        self.assertEqual(Adventure.objects.filter(owner=self.jody).count(), 1)  # it stays
        self.assertEqual(AgentRun.objects.filter(purpose="ideas").count(), 1)  # so does the cost


@override_settings(
    **ON, BILLING_ENABLED=True, PADDLE_PRICE_CREDITS="pri_credits", AGENT_CREDIT_PACK_USD=3.0
)
class CreditTests(TestCase):
    def setUp(self):
        self.jody = make_user("jody")

    def bought(self, event_id="evt_1", price="pri_credits", ref=None, quantity=2):
        return billing.handle_event(
            {
                "event_id": event_id,
                "event_type": "transaction.completed",
                "data": {
                    "id": "txn_1",
                    "items": [{"price": {"id": price}, "quantity": quantity}],
                    "custom_data": {"ref": ref or billing.checkout_ref(self.jody)},
                },
            }
        )

    def test_a_pack_is_added_once(self):
        self.assertEqual(self.bought(), "credited 2")
        self.assertEqual(self.bought(), "duplicate")
        self.assertEqual(agent.extra(self.jody), Decimal("6"))

    def test_other_payments_and_strangers_add_nothing(self):
        self.assertEqual(self.bought(price="pri_plus_monthly"), "ignored")
        self.assertEqual(self.bought("evt_2", ref="made-up"), "unknown account")
        self.assertFalse(AgentAllowance.objects.exists())

    def test_on_sale_to_people_whose_plan_has_research(self):
        self.assertEqual(billing.credits()["id"], "pri_credits")
        self.client.force_login(self.jody)
        with override_settings(PADDLE_CLIENT_TOKEN="test_token"):
            at = reverse("travel:pricing")
            self.assertIsNone(pages.page(self.client, at)["props"]["credits"])
            Subscription.objects.create(
                user=self.jody, status=Subscription.Status.ACTIVE, paddle_subscription_id="sub_1"
            )
            self.assertEqual(pages.page(self.client, at)["props"]["credits"]["id"], "pri_credits")
