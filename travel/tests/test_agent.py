"""The to-do list and research agent (G): local checks, findings, research
runs (with Claude mocked: the API isn't reachable from tests), emails, pages
and connector tools."""

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from cryptography.fernet import Fernet
from django.conf import settings
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from travel import agent, agent_rules, findings, mcp, notify, vaccine_rules
from travel.models import AgentRun, Finding, PlaceBrief, Profile, Stay

from . import pages
from .factories import make_place, make_stay, make_user

ON = {"AGENT_ENABLED": True, "AGENT_MONTHLY_BUDGET_USD": 2.0}
SOURCE = [{"title": "Georgia MFA", "url": "https://www.geoconsul.gov.ge/en/visa-free"}]


def usage(i=1000, o=500, searches=2):
    return SimpleNamespace(
        input_tokens=i,
        output_tokens=o,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
        server_tool_use=SimpleNamespace(web_search_requests=searches),
    )


def response(stop="tool_use", content=None, u=None):
    return SimpleNamespace(
        stop_reason=stop, content=content or [], usage=u or usage(), model="claude-sonnet-5-6"
    )


def record(findings_=(), briefs=()):
    block = SimpleNamespace(
        type="tool_use",
        name="record_findings",
        input={"findings": list(findings_), "briefs": list(briefs)},
    )
    return response(content=[SimpleNamespace(type="text", text="Done."), block])


def item(key="ge-entry", kind="entry", stay_id=0, sources=SOURCE, **kw):
    return {
        "key": key,
        "kind": kind,
        "urgency": kw.pop("urgency", "soon"),
        "title": kw.pop("title", "Georgia: visa-free for a year"),
        "detail": kw.pop("detail", "South African passport: up to 365 days visa-free."),
        "country": kw.pop("country", "GE"),
        "stay_id": stay_id,
        "due": kw.pop("due", ""),
        "sources": sources,
    }


def fake_client(*responses):
    client = mock.Mock()
    client.beta.messages.create.side_effect = list(responses)
    return client


class Base(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.jody = make_user("jody")
        self.jody.email = "jody@example.com"
        self.jody.save()
        p = self.jody.profile
        p.nationalities = "ZA"
        # Far off, so the only findings are the ones each test is about.
        p.passport_expiry = self.today + timedelta(days=3650)
        p.save()

    def stay(self, place, start_in, nights, **kw):
        start = self.today + timedelta(days=start_in)
        return make_stay(
            self.jody.person, place, start=start, end=start + timedelta(days=nights), **kw
        )


class RulesTests(Base):
    def setUp(self):
        super().setUp()
        self.paris = make_place("Paris", 48.85, 2.35, "FR")
        self.berlin = make_place("Berlin", 52.52, 13.40, "DE")

    def test_schengen_over_the_limit(self):
        self.stay(self.paris, 10, 59)  # 60 days
        berlin = self.stay(self.berlin, 80, 39)  # 40 days, within 180
        agent_rules.sync(self.jody)
        f = Finding.objects.get(user=self.jody, key=f"rules:schengen-90-180:{berlin.pk}")
        self.assertEqual(f.urgency, Finding.Urgency.URGENT)
        self.assertEqual(f.stay, berlin)
        self.assertIn("100 days", f.detail)
        self.assertTrue(f.sources[0]["url"].startswith("https://eur-lex"))

    def test_a_second_trip_over_the_limit_has_a_warning_of_its_own(self):
        first = self.stay(self.paris, 10, 99)  # 100 days: over from the 91st
        second = self.stay(self.berlin, 150, 99)  # back after 40 days away, and over again
        agent_rules.sync(self.jody)
        over = Finding.objects.filter(user=self.jody, key__startswith="rules:schengen-90-180")
        self.assertEqual({f.stay for f in over}, {first, second})
        self.assertEqual({f.urgency for f in over}, {Finding.Urgency.URGENT})
        self.assertEqual(len({f.title for f in over}), 2)  # each from its own day
        # Dismissing the first says nothing about the second, also once the
        # first is put right.
        one = over.get(stay=first)
        one.state = Finding.State.DISMISSED
        one.save()
        first.end_date = first.start_date + timedelta(days=20)
        first.save()
        agent_rules.sync(self.jody)
        left = Finding.objects.filter(
            user=self.jody, key__startswith="rules:schengen-90-180", state=Finding.State.OPEN
        )
        self.assertEqual([f.stay for f in left], [second])

    def test_close_to_the_limit_and_free_movement(self):
        self.stay(self.paris, 10, 81)  # 82 days
        agent_rules.sync(self.jody)
        f = Finding.objects.get(user=self.jody, key="rules:schengen-90-180")
        self.assertEqual(f.urgency, Finding.Urgency.SOON)
        self.jody.profile.nationalities = "ZA, PT"
        self.jody.profile.save()
        agent_rules.sync(self.jody)
        self.assertFalse(Finding.objects.filter(user=self.jody).exists())

    def test_gone_when_the_plan_changes(self):
        s = self.stay(self.paris, 10, 95)
        agent_rules.sync(self.jody)
        limits = Finding.objects.filter(user=self.jody, kind=Finding.Kind.STAY_LIMIT)
        self.assertTrue(limits.exists())
        s.end_date = s.start_date + timedelta(days=20)
        s.save()
        agent_rules.sync(self.jody)
        self.assertFalse(limits.exists())

    def test_passport(self):
        tbilisi = make_place("Tbilisi", 41.7, 44.8, "GE")
        s = self.stay(tbilisi, 30, 20)
        p = self.jody.profile
        p.passport_expiry = s.end_date + timedelta(days=60)
        p.save()
        agent_rules.sync(self.jody)
        f = Finding.objects.get(key="rules:passport-validity")
        self.assertEqual(f.urgency, Finding.Urgency.SOON)
        p.passport_expiry = s.start_date + timedelta(days=3)
        p.save()
        agent_rules.sync(self.jody)
        f.refresh_from_db()
        self.assertEqual(f.urgency, Finding.Urgency.URGENT)
        p.nationalities = "GE"
        p.save()
        agent_rules.sync(self.jody)
        self.assertFalse(Finding.objects.filter(key="rules:passport-validity").exists())


class FindingTests(Base):
    def test_news_stays_a_note_with_no_day_to_do_it_by(self):
        stays = agent.upcoming(self.jody)
        strike = item(
            key="pt-strike", kind="advisory", title="Rail strike", due="2027-01-15", urgency="info"
        )
        form = item(key="pt-form", kind="entry", title="Arrival form", due="2027-01-15")
        agent.save_findings(self.jody, [strike, form], stays)
        saved = dict(Finding.objects.filter(user=self.jody).values_list("key", "due"))
        self.assertEqual(saved, {"agent:pt-strike": None, "agent:pt-form": date(2027, 1, 15)})
        self.assertIn("a strike, weather or unrest", agent.SYSTEM)
        self.assertIn("the same on every run", agent.SYSTEM)

    def test_material_change_reopens_and_announces_again(self):
        f, new = findings.save(self.jody, "k", source="rules", title="A", detail="x")
        self.assertTrue(new)
        f.state, f.notified_at = Finding.State.DISMISSED, timezone.now()
        f.save()
        f, changed = findings.save(self.jody, "k", source="rules", title="A", detail="x")
        self.assertFalse(changed)
        self.assertEqual(f.state, Finding.State.DISMISSED)
        f, changed = findings.save(self.jody, "k", source="rules", title="A", detail="y")
        self.assertTrue(changed)
        self.assertEqual(f.state, Finding.State.OPEN)
        self.assertIsNone(f.notified_at)

    def test_sources_are_cleaned(self):
        out = findings.clean_sources(
            [{"title": "x", "url": "javascript:alert(1)"}, {"url": "https://gov.ge/a"}, "junk"]
        )
        self.assertEqual(out, [{"title": "gov.ge", "url": "https://gov.ge/a"}])


@override_settings(**ON)
class ResearchTests(Base):
    def setUp(self):
        super().setUp()
        self.tbilisi = make_place("Tbilisi", 41.7, 44.8, "GE")
        self.stay_ = self.stay(self.tbilisi, 20, 60, notes="flat code 4321", title="Base")
        p = self.jody.profile
        p.agent_research = True
        p.interests = "yoga"
        p.save()

    def test_what_is_for_them_alone_is_asked_for_in_their_language(self):
        text = agent.build_prompt(self.jody, [self.stay_], [], self.today)
        self.assertIn("every finding in English. Write place briefs in English.", text)
        p = self.jody.profile
        p.language = "es"
        p.save()
        text = agent.build_prompt(self.jody, [self.stay_], [], self.today)
        self.assertIn("every finding in Spanish. Write place briefs in English.", text)

    def test_recent_runs_are_research_only_and_on_their_own_clock(self):
        from django.urls import reverse

        from travel.models import AgentRun

        from . import pages

        when = timezone.now().replace(hour=20, minute=30)
        for purpose in ("plan", "chat"):
            run = AgentRun.objects.create(user=self.jody, purpose=purpose, status="ok")
            AgentRun.objects.filter(pk=run.pk).update(started=when)
        self.client.force_login(self.jody)
        runs = pages.props(self.client, reverse("travel:todo_details"))["runs"]
        self.assertEqual(len(runs), 1)  # the question to the assistant is not one
        self.assertTrue(runs[0]["started"].endswith("20:30"))
        # Staying in Tbilisi now, four hours ahead: the next day, half past midnight.
        self.stay(self.tbilisi, -1, 5)
        runs = pages.props(self.client, reverse("travel:todo_details"))["runs"]
        self.assertTrue(runs[0]["started"].endswith("00:30"), runs[0]["started"])

    def test_an_ordinary_end_without_the_tool_says_whether_it_had_searched(self):
        for searches, searched in ((2, True), (0, False)):
            run = AgentRun.objects.create(user=self.jody)
            said = response("end_turn", [SimpleNamespace(type="text", text="Nothing.")])
            said.usage = usage(searches=searches)
            with mock.patch.object(agent, "_client", return_value=fake_client(said)):
                with self.assertRaises(agent.NothingRecorded) as raised:
                    agent.call("Look it up", run)
            self.assertEqual(raised.exception.searched, searched)
        # Any other end is no "looked and found nothing".
        run = AgentRun.objects.create(user=self.jody)
        cut = response("max_tokens", [SimpleNamespace(type="text", text="Nothing.")])
        with mock.patch.object(agent, "_client", return_value=fake_client(cut)):
            with self.assertRaises(agent.AgentError) as raised:
                agent.call("Look it up", run)
        self.assertNotIsInstance(raised.exception, agent.NothingRecorded)

    def rules_run(self, cost_of_a_rule_call, **settings_):
        """A run with four vaccination rules to look up, each look-up at this
        cost: (the run, what was asked of the model in order)."""
        for n, code in enumerate(("KE", "IN", "TH")):
            self.stay(make_place(f"Place {code}", 1.0, 30.0 + n, code), 100 + 20 * n, 5)
        asked = []

        def call(prompt, run, **more):
            rules = more.get("tool", agent.RECORD_TOOL)["name"] == "record_rules"
            asked.append("rules" if rules else "rest")
            run.cost_usd += Decimal(str(cost_of_a_rule_call if rules else 0.2))
            if rules:
                # Looked, and says so: no official source on any of them.
                return {"vaccines": [], "nothing_found": ["GE", "KE", "IN", "TH"]}
            return {
                "findings": [item(key="later", country="KE", sources=[])],
                "briefs": [],
                "not_reached": ["KE", "XX"],
            }

        self.key = Fernet.generate_key().decode()
        on = {
            **ON,
            "VACCINATIONS_ENABLED": True,
            "VISAS_ENABLED": False,
            "PRIVATE_MONEY_KEY": self.key,
            **settings_,
        }
        with override_settings(**on), mock.patch("travel.agent.call", side_effect=call):
            with self.assertLogs("travel.agent", "INFO"):
                return agent.research(self.jody), asked

    def test_part_of_a_runs_money_is_kept_for_the_to_do_list(self):
        # Four look-ups of rules were wanted. The first cost 0.40: a second like
        # it would leave less than is kept for the last call, so it waits.
        run, asked = self.rules_run(0.40)
        self.assertEqual(asked, ["rules", "rest"])
        self.assertLessEqual(run.cost_usd, Decimal("0.75"))
        self.assertEqual(run.status, "ok")
        # Said in one line for the countries left, with no to-do in their place.
        self.assertEqual((run.not_reached, run.no_notes), (["KE", "IN", "TH"], []))
        self.assertEqual(agent.not_reached(self.jody), ["Kenya", "India", "Thailand"])
        self.assertEqual(agent.no_notes(self.jody), [])
        self.assertFalse(Finding.objects.filter(user=self.jody, key="agent:later").exists())
        self.client.force_login(self.jody)
        shown = pages.props(self.client, reverse("travel:todo"))
        self.assertEqual(
            (shown["not_reached"], shown["no_notes"]), (["Kenya", "India", "Thailand"], [])
        )
        # The next run goes on with what was left.
        with override_settings(VACCINATIONS_ENABLED=True, PRIVATE_MONEY_KEY=self.key):
            wanted = vaccine_rules.wanted(agent.upcoming(self.jody), self.jody)
        self.assertEqual(wanted, ["KE", "IN", "TH"])

    def test_cheap_look_ups_all_run(self):
        run, asked = self.rules_run(0.10)
        self.assertEqual(asked, ["rules"] * 4 + ["rest"])  # one rule a call
        # Every rule is known: what the last call named lacks only its notes.
        self.assertEqual((run.not_reached, run.no_notes), ([], ["KE"]))

    def test_a_run_never_starts_its_last_call_over_the_cap(self):
        run, asked = self.rules_run(0.80)
        self.assertEqual(asked, ["rules"])
        self.assertEqual((run.status, run.findings), ("ok", 0))
        self.assertEqual(len(run.not_reached), 4)

    def test_a_run_spends_no_more_than_is_left_of_the_month(self):
        # 0.30 left of the month: half for the rules, and one look-up at 0.12 fits.
        run, asked = self.rules_run(0.12, AGENT_MONTHLY_BUDGET_USD=0.30)
        self.assertEqual(asked, ["rules", "rest"])

    def test_why_it_cannot_run_is_said_in_their_language(self):
        from django.utils import translation

        p = self.jody.profile
        p.agent_research = False
        p.save()
        on = mock.patch.object(agent, "configured", return_value=True)
        paid = mock.patch.object(agent.billing, "has_feature", return_value=True)
        with on, paid:
            self.assertEqual(agent.blocked(self.jody), "Research is off in your travel details.")
            with translation.override("es"):
                said = agent.blocked(self.jody)
        self.assertEqual(said, "La investigación está desactivada en tus datos de viaje.")

    def run_with(self, *responses):
        client = fake_client(*responses)
        with mock.patch.object(agent, "_client", return_value=client):
            return agent.research(self.jody), client

    def test_saves_checked_findings_and_requested_briefs(self):
        old, _ = findings.save(self.jody, "agent:old", source="agent", title="Stale")
        run, client = self.run_with(
            record(
                [
                    item(stay_id=self.stay_.pk),
                    item(key="no-source", sources=[]),  # entry needs a source: dropped
                    item(key="prep", kind="prep", sources=[], stay_id=999, title="Buy an eSIM"),
                ],
                [
                    {
                        "country": "GE",
                        "city": "",
                        "summary": "Lari (GEL). Cards widely taken in Tbilisi; " * 2,
                        "on_the_side": "Yoga: about 25 GEL a class, as of Dec 2026.",
                        "sources": SOURCE,
                    },
                    {
                        "country": "FR",
                        "city": "",
                        "summary": "Not asked for, so not saved. " * 3,
                        "on_the_side": "",
                        "sources": SOURCE,
                    },
                ],
            )
        )
        self.assertEqual(run.status, AgentRun.Status.OK, run.error)
        keys = set(Finding.objects.filter(user=self.jody).values_list("key", flat=True))
        self.assertEqual(keys, {"agent:ge-entry", "agent:prep"})  # old one retired
        self.assertFalse(Finding.objects.filter(pk=old.pk).exists())
        entry = Finding.objects.get(key="agent:ge-entry")
        self.assertEqual(entry.stay, self.stay_)
        self.assertEqual(entry.sources, SOURCE)
        self.assertIsNone(Finding.objects.get(key="agent:prep").stay)  # not their stay
        self.assertEqual(list(PlaceBrief.objects.values_list("country", flat=True)), ["GE"])
        self.assertEqual(run.briefs, 1)
        self.assertEqual(run.web_searches, 2)
        # 1000 in x $2 + 500 out x $10 per million, plus 2 searches at $0.01
        self.assertEqual(run.cost_usd, Decimal("0.0270"))
        kwargs = client.beta.messages.create.call_args.kwargs
        prompt = kwargs["messages"][0]["content"]
        self.assertIn("Nationalities: ZA", prompt)
        self.assertIn(f"stay {self.stay_.pk}: Tbilisi, GE", prompt)
        self.assertIn("Tbilisi, GE\n", prompt + "\n")  # city brief asked for (60 nights)
        self.assertNotIn("4321", prompt)  # notes never sent
        self.assertNotIn("jody", prompt)
        self.assertEqual(kwargs["model"], "claude-sonnet-5-6")
        self.assertEqual(kwargs["fallbacks"], "default")
        self.assertNotIn("tool_choice", kwargs)

    def test_resumes_after_pause_turn(self):
        paused = response(stop="pause_turn", content=[SimpleNamespace(type="server_tool_use")])
        run, client = self.run_with(paused, record([item()]))
        self.assertEqual(run.status, AgentRun.Status.OK)
        self.assertEqual(client.beta.messages.create.call_count, 2)
        second = client.beta.messages.create.call_args_list[1].kwargs["messages"]
        self.assertEqual(second[-1], {"role": "assistant", "content": paused.content})
        self.assertEqual(run.input_tokens, 2000)

    def test_refusal_and_no_record_fail_but_log_cost(self):
        run, _ = self.run_with(response(stop="refusal"))
        self.assertEqual(run.status, AgentRun.Status.FAILED)
        self.assertIn("declined", run.error)
        self.assertGreater(run.cost_usd, 0)
        run, _ = self.run_with(response(stop="end_turn", content=[]))
        self.assertIn("No findings recorded", run.error)
        cut_off = record([item()])
        cut_off.stop_reason = "schema_enforcement_failed"
        run, _ = self.run_with(cut_off)
        self.assertIn("malformed", run.error)
        self.assertFalse(Finding.objects.filter(source="agent").exists())

    def test_the_model_in_use_has_its_own_price(self):
        self.assertIn(settings.AGENT_MODEL, agent.PRICES)
        run = AgentRun(cache_read_tokens=1_000_000)
        self.assertEqual(agent._cost("claude-sonnet-5-6", run), Decimal("0.1000"))
        self.assertEqual(agent._cost("claude-opus-5-6", run), Decimal("0.2000"))
        self.assertEqual(agent._cost("claude-opus-4-8", run), Decimal("0.5000"))

    def test_a_model_without_a_price_is_never_guessed_too_cheap(self):
        run = AgentRun(input_tokens=1_000_000, output_tokens=1_000_000)
        self.assertGreater(
            agent._cost("some-new-model", run), agent._cost(settings.AGENT_MODEL, run)
        )

    def test_a_long_prompt_costs_more_on_a_model_with_two_prices(self):
        for tokens, price in ((100_000, "0.0100"), (100_001, "0.0500")):
            run = AgentRun(model="claude-haiku-5-5")
            agent._add_usage(run, usage(i=tokens, o=0, searches=0))
            self.assertEqual(agent.cost(run), Decimal(price))
        # By the size of each call, not of the whole run.
        run = AgentRun(model="claude-haiku-5-5")
        for _call in range(3):
            agent._add_usage(run, usage(i=60_000, o=0, searches=0))
        self.assertEqual(agent.cost(run), Decimal("0.0180"))

    @override_settings(AGENT_RUN_MAX_USD=0.05)
    def test_one_run_stops_at_the_most_it_may_cost(self):
        dear = response(stop="pause_turn", u=usage(searches=6))
        run, client = self.run_with(dear, record([item()]))
        self.assertEqual(client.beta.messages.create.call_count, 1)
        self.assertEqual(run.status, AgentRun.Status.FAILED)
        self.assertIn("most one run may cost", run.error)
        self.assertGreater(run.cost_usd, Decimal("0.05"))

    def test_runs_going_on_count_at_the_most_they_may_cost(self):
        AgentRun.objects.create(user=self.jody, cost_usd=Decimal("1.00"), status="ok")
        first = agent.book(self.jody, AgentRun.Purpose.GUIDE)
        # $1.00 left, of which the first may take $0.75: room for one more.
        second = agent.book(self.jody, AgentRun.Purpose.GUIDE)
        with self.assertRaisesMessage(agent.AgentError, "still going on"):
            agent.book(self.jody, AgentRun.Purpose.GUIDE)
        self.assertEqual(agent.over_limit(self.jody), "")  # not used up, only taken
        for run in (first, second):
            agent.finish(run)
        self.assertEqual(agent.busy(self.jody), "")
        # One whose process is gone takes nothing.
        AgentRun.objects.create(user=self.jody, purpose="guide", process="elsewhere:1:1")
        with mock.patch("travel.jobs.gone", return_value=True):
            self.assertEqual(agent.busy(self.jody), "")

    def test_a_source_no_search_returned_is_dropped(self):
        found = SimpleNamespace(
            type="web_search_tool_result",
            content=[SimpleNamespace(url="https://geoconsul.gov.ge/en/visa-free/?utm_source=x")],
        )
        failed = SimpleNamespace(
            type="web_search_tool_result", content=SimpleNamespace(error_code="unavailable")
        )
        made_up = [{"title": "Looks right", "url": "https://www.geoconsul.gov.ge/en/fees"}]
        answer = record([item(), item(key="fees", kind="prep", sources=[*made_up, *SOURCE])])
        answer.content = [found, failed, *answer.content]
        run, _client = self.run_with(answer)
        self.assertEqual(run.status, AgentRun.Status.OK, run.error)
        self.assertEqual(Finding.objects.get(key="agent:fees").sources, SOURCE)
        # And without any source left, an entry rule isn't saved at all.
        answer = record([item(key="rule", sources=made_up)])
        answer.content = [found, *answer.content]
        self.run_with(answer)
        self.assertFalse(Finding.objects.filter(key="agent:rule").exists())

    def test_a_text_that_is_too_long_ends_with_a_whole_sentence(self):
        self.assertEqual(findings.whole("Short.", 50), "Short.")
        text = "The ferry runs daily. It costs 14.50 euros for a bike. Check theft cover."
        self.assertEqual(findings.whole(text, 60), text[:54])
        self.assertEqual(findings.whole("one two three four five", 12), "one two…")

    def test_api_error_is_caught(self):
        import anthropic

        err = anthropic.APIConnectionError(request=mock.Mock())
        run, _ = self.run_with(err)
        self.assertEqual(run.status, AgentRun.Status.FAILED)
        self.assertIn("APIConnectionError", run.error)

    def test_blocked(self):
        self.assertEqual(agent.blocked(self.jody), "")
        with override_settings(AGENT_ENABLED=False):
            self.assertIn("isn't set up", agent.blocked(self.jody))
        with override_settings(BILLING_ENABLED=True):
            self.assertIn("Plus", agent.blocked(self.jody))
        AgentRun.objects.create(user=self.jody, cost_usd=Decimal("2.00"))
        self.assertIn("used up", agent.blocked(self.jody))

    def test_due(self):
        self.assertTrue(agent.due(self.jody))  # never ran
        run = AgentRun.objects.create(user=self.jody, status=AgentRun.Status.OK)
        self.assertFalse(agent.due(self.jody))
        Profile.objects.filter(user=self.jody).update(agent_requested=True)
        self.jody.profile.refresh_from_db()
        self.assertTrue(agent.due(self.jody))
        Profile.objects.filter(user=self.jody).update(agent_requested=False)
        self.jody.profile.refresh_from_db()
        Stay.objects.filter(pk=self.stay_.pk).update(updated=run.started + timedelta(seconds=1))
        self.assertTrue(agent.due(self.jody))

    def test_max_is_checked_daily_with_a_larger_budget(self):
        run = AgentRun.objects.create(user=self.jody, status=AgentRun.Status.OK)
        AgentRun.objects.filter(pk=run.pk).update(started=timezone.now() - timedelta(days=2))
        Stay.objects.update(updated=timezone.now() - timedelta(days=3))
        self.assertFalse(agent.due(self.jody))  # weekly on Plus, and whenever billing is off
        self.jody.profile.complimentary = True  # complimentary accounts are on Max
        self.jody.profile.save()
        with self.settings(
            BILLING_ENABLED=True, AGENT_MONTHLY_BUDGET_USD=2, AGENT_MAX_MONTHLY_BUDGET_USD=5
        ):
            self.assertTrue(agent.on_max(self.jody))
            self.assertTrue(agent.due(self.jody))
            self.assertEqual(agent.budget_left(self.jody), Decimal("5"))
        self.assertFalse(agent.on_max(self.jody))

    @override_settings(EVENTS_PER_RUN=0)  # What's on has its own tests
    def test_command_researches_and_emails_urgent_once(self):
        client = fake_client(record([item(urgency="urgent", title="Apply now")]))
        with mock.patch.object(agent, "_client", return_value=client):
            call_command("run_agent", stdout=mock.Mock())
            call_command("run_agent", stdout=mock.Mock())  # not due again
        self.assertEqual(client.beta.messages.create.call_count, 1)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Urgent: Apply now", mail.outbox[0].subject)
        self.assertIn("geoconsul", mail.outbox[0].body)
        self.assertIn("List-Unsubscribe", mail.outbox[0].extra_headers)


class EmailTests(Base):
    def test_weekly_digest_and_settings(self):
        for n in range(12):
            findings.save(self.jody, f"k{n}", source="rules", title=f"Thing {n}")
        call_command("send_digests", stdout=mock.Mock())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("12 things", mail.outbox[0].subject)
        self.assertIn("And 2 more", mail.outbox[0].body)
        call_command("send_digests", stdout=mock.Mock())
        self.assertEqual(len(mail.outbox), 2)  # the 2 left over
        call_command("send_digests", stdout=mock.Mock())
        self.assertEqual(len(mail.outbox), 2)

    def test_off_and_unsubscribe(self):
        findings.save(self.jody, "k", source="rules", title="T", urgency="urgent")
        token = notify.unsubscribe_token(self.jody, "agent")
        self.client.post(reverse("travel:unsubscribe", args=[token]))
        self.jody.profile.refresh_from_db()
        self.assertEqual(self.jody.profile.agent_emails, Profile.AgentEmails.OFF)
        call_command("run_agent", "--no-research", stdout=mock.Mock())
        call_command("send_digests", stdout=mock.Mock())
        self.assertEqual(len(mail.outbox), 0)


class PageTests(Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.jody)
        self.tbilisi = make_place("Tbilisi", 41.7, 44.8, "GE")
        self.stay_ = self.stay(self.tbilisi, 20, 30)

    def test_todo_page_and_actions(self):
        f, _ = findings.save(
            self.jody,
            "agent:x",
            source="agent",
            title="Get insurance",
            stay=self.stay_,
            urgency="urgent",
            sources=SOURCE,
        )
        resp = self.client.get(reverse("travel:todo"))
        self.assertContains(resp, "Get insurance")
        self.assertContains(resp, "Georgia MFA")
        # "Looked up by the research agent" only where it does look things up.
        with override_settings(**ON):
            for on in (True, False):
                self.jody.profile.agent_research = on
                self.jody.profile.save()
                shown = pages.props(self.client, reverse("travel:todo"))["researched"]
                self.assertEqual(shown, on)
        nav = pages.page(self.client, reverse("travel:todo"))["shared"]["nav"]
        todo = next(i for i in nav["items"] if i["key"] == "todo")
        self.assertEqual((todo["count"], todo["count_title"]), (1, "Urgent"))  # nav badge
        resp = self.client.post(
            reverse("travel:finding_action", args=[f.pk, "done"]), {"next": "https://evil.com/"}
        )
        self.assertRedirects(resp, reverse("travel:todo"))
        f.refresh_from_db()
        self.assertEqual(f.state, Finding.State.DONE)
        other = make_user("eve")
        g, _ = findings.save(other, "x", source="rules", title="Hers")
        resp = self.client.post(reverse("travel:finding_action", args=[g.pk, "done"]))
        self.assertEqual(resp.status_code, 404)

    def test_todo_page_groups_by_urgency(self):
        today = timezone.localdate()
        late = today - timedelta(days=2)
        findings.save(self.jody, "a", source="agent", title="Pack", urgency="info")
        findings.save(self.jody, "b", source="agent", title="Renew", urgency="urgent", due=late)
        groups = pages.props(self.client, reverse("travel:todo"))["groups"]
        labels = [g["label"] for g in groups]
        self.assertEqual((labels[0], labels[-1]), ("Do now", "Good to know"))
        self.assertTrue(groups[0]["items"][0]["overdue"])

    def test_details_page(self):
        resp = self.client.get(reverse("travel:todo_details"))
        self.assertContains(resp, "Passport")
        page = pages.page(self.client, reverse("travel:todo_details"))
        self.assertEqual(page["component"], "todo/Details")
        self.assertEqual(page["shared"]["nav"]["page"], "todo_details")

    def test_details_form(self):
        url = reverse("travel:todo_details")
        resp = self.client.post(url, {"nationalities": "zaf", "agent_emails": "urgent"})
        self.assertContains(resp, "two-letter country codes", status_code=422)
        self.client.post(
            url,
            {
                "nationalities": "za gb za",
                "home_airports": "cpt",
                "passport_expiry": "2030-01-31",
                "agent_research": "on",
                "agent_emails": "weekly",
            },
        )
        p = Profile.objects.get(user=self.jody)
        self.assertEqual(p.nationalities, "ZA, GB")
        self.assertEqual(p.home_airports, "CPT")
        self.assertTrue(p.agent_research)  # billing off: everyone has the agent
        with override_settings(BILLING_ENABLED=True):
            self.client.post(
                url, {"nationalities": "ZA", "agent_research": "on", "agent_emails": "weekly"}
            )
        self.assertFalse(Profile.objects.get(user=self.jody).agent_research)

    @override_settings(**ON)
    def test_research_now(self):
        url = reverse("travel:todo_research")
        self.client.post(url)
        self.assertFalse(Profile.objects.get(user=self.jody).agent_requested)  # research off
        Profile.objects.filter(user=self.jody).update(agent_research=True)
        with mock.patch("travel.agent.launch") as launch:
            self.client.post(url)
        launch.assert_called_once_with(self.jody.pk)  # at once
        # Kept until it starts: the hourly job does it if it gets lost.
        self.assertTrue(Profile.objects.get(user=self.jody).agent_requested)
        AgentRun.objects.create(user=self.jody, cost_usd=Decimal("0.50"), status="ok")
        props = pages.props(self.client, reverse("travel:todo_details"))
        self.assertEqual(props["used"], 25)  # a share, never money
        self.assertEqual(props["blocked"], "")

    def test_stay_page_shows_findings_and_briefs(self):
        findings.save(self.jody, "k", source="rules", title="Check entry", stay=self.stay_)
        agent.save_brief("GE", "", "Lari (GEL). Bolt works in Tbilisi. " * 3, "", SOURCE, "agent")
        resp = self.client.get(reverse("travel:stay_detail", args=[self.stay_.code]))
        props = pages.props(self.client, reverse("travel:stay_detail", args=[self.stay_.code]))
        self.assertEqual([f["title"] for f in props["findings"]], ["Check entry"])
        self.assertContains(resp, "Check entry")
        self.assertContains(resp, "Bolt works")
        eve = make_user("eve")
        self.client.force_login(eve)
        from .factories import share

        share(self.jody, eve, "details")
        Stay.objects.filter(pk=self.stay_.pk).update(visibility="friends")
        resp = self.client.get(reverse("travel:stay_detail", args=[self.stay_.code]))
        self.assertNotContains(resp, "Check entry")


@override_settings(**ON)
class ConnectorTests(Base):
    def setUp(self):
        super().setUp()
        self.tbilisi = make_place("Tbilisi", 41.7, 44.8, "GE")
        self.stay_ = self.stay(self.tbilisi, 20, 30)

    def call(self, name, scopes=("read", "write"), **arguments):
        reply = mcp.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
            self.jody,
            set(scopes),
        )
        return reply.get("result") or reply.get("error")

    def test_tools_and_scopes(self):
        names = {
            t["name"]
            for t in mcp.handle(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, self.jody, {"read"}
            )["result"]["tools"]
        }
        self.assertTrue({"list_todo", "place_brief"} <= names)
        self.assertFalse({"save_finding", "save_place_brief"} & names)

    def test_save_and_list_findings(self):
        r = self.call("save_finding", kind="entry", title="Visa-free 1 year", stay_id=self.stay_.pk)
        self.assertTrue(r["isError"])
        self.assertIn("official source", r["content"][0]["text"])
        r = self.call(
            "save_finding",
            kind="entry",
            title="Visa-free 1 year",
            stay_id=self.stay_.pk,
            sources=SOURCE,
            key="ge-entry",
            due="2027-01-05",
        )
        self.assertFalse(r.get("isError"), r)
        f = Finding.objects.get(user=self.jody, source="connector")
        self.assertEqual((f.key, f.source, f.country), ("connector:ge-entry", "connector", "GE"))
        data = self.call("list_todo", scopes=("read",))["structuredContent"]
        titles = [f["title"] for f in data["findings"]]
        self.assertIn("Visa-free 1 year", titles)
        # What an assistant found is kept, and the stay limit still isn't called checked.
        self.assertIn("Stay limit not checked: 31 days in Georgia", titles)
        self.assertEqual(data["traveller"]["nationalities"], ["ZA"])
        self.assertEqual(data["upcoming_stays"][0]["id"], self.stay_.pk)
        eve = make_user("eve")
        her = make_stay(eve.person, self.tbilisi)
        r = self.call("save_finding", kind="prep", title="x", stay_id=her.pk)
        self.assertTrue(r["isError"])

    def test_place_briefs(self):
        data = self.call("place_brief", scopes=("read",), country="ge", city="Tbilisi")
        data = data["structuredContent"]
        self.assertEqual(data["briefs"], [])
        self.assertEqual(sorted(data["missing"]), ["(country)", "Tbilisi"])
        r = self.call("save_place_brief", country="GE", summary="Too short", sources=SOURCE)
        self.assertTrue(r["isError"])
        text = "Neighbourhoods: Vake, Vera, Sololaki. Airport bus 337. " * 2
        r = self.call(
            "save_place_brief", country="GE", city="Tbilisi", summary=text, sources=SOURCE
        )
        self.assertFalse(r.get("isError"), r)
        r = self.call(
            "save_place_brief", country="GE", city="tbilisi", summary=text, sources=SOURCE
        )
        self.assertTrue(r["isError"])  # fresh: not overwritten
        b = PlaceBrief.objects.get()
        self.assertEqual((b.city_key, b.researched_by), ("tbilisi", "connector"))
        PlaceBrief.objects.update(checked_at=timezone.now() - timedelta(days=200))
        data = self.call("place_brief", scopes=("read",), country="GE", city="Tbilisi")
        self.assertTrue(data["structuredContent"]["briefs"][0]["stale"])


class SeveralPassportsTests(Base):
    """A date for each passport, and no six months asked of a passport of the
    area. Made-up traveller and dates."""

    def details(self, nationalities, **dates):
        p = self.jody.profile
        p.nationalities = nationalities
        p.passport_expiry = None
        p.passport_expiries = {c: d.isoformat() for c, d in dates.items()}
        p.save()

    def finding(self):
        agent_rules.sync(self.jody)
        return Finding.objects.filter(key="rules:passport-validity").first()

    def test_a_passport_of_the_area_is_not_asked_for_six_months(self):
        s = self.stay(make_place("Sevilla", 37.4, -6.0, "ES"), 30, 30)
        self.details(
            "IT, ZA", IT=s.end_date + timedelta(days=150), ZA=s.end_date + timedelta(days=2500)
        )
        self.assertIsNone(self.finding())
        # Still warned when it runs out before the stay ends.
        self.details("IT", IT=s.end_date - timedelta(days=3))
        f = self.finding()
        self.assertEqual(f.urgency, Finding.Urgency.URGENT)
        self.assertIn("Italy", f.detail)
        self.assertNotIn("many countries want", f.detail)

    def test_outside_the_area_the_short_passport_and_the_fine_one_are_named(self):
        s = self.stay(make_place("Tbilisi", 41.7, 44.8, "GE"), 30, 30)
        self.details(
            "IT, ZA", IT=s.end_date + timedelta(days=150), ZA=s.end_date + timedelta(days=2500)
        )
        f = self.finding()
        self.assertEqual(f.urgency, Finding.Urgency.INFO)
        self.assertIn("South Africa", f.title)
        self.assertIn("Italy (expires", f.detail)
        # Both too short: a warning that names both.
        self.details(
            "IT, ZA", IT=s.end_date + timedelta(days=150), ZA=s.end_date + timedelta(days=90)
        )
        f = self.finding()
        self.assertEqual(f.urgency, Finding.Urgency.SOON)
        self.assertIn("None of your passports", f.detail)

    def test_the_form_keeps_a_date_for_each_passport_and_only_those_held(self):
        self.client.force_login(self.jody)
        here = reverse("travel:todo_details")
        data = {
            "nationalities": "IT, ZA",
            "agent_emails": "off",
            "expiry_IT": "2031-05-01",
            "expiry_ZA": "2033-02-01",
        }
        self.client.post(here, data)
        p = Profile.objects.get(user=self.jody)
        self.assertEqual(p.passport_expiries, {"IT": "2031-05-01", "ZA": "2033-02-01"})
        self.assertEqual([c for c, d in p.passports() if d], ["IT", "ZA"])
        self.client.post(here, {"nationalities": "ZA", "agent_emails": "off", "expiry_ZA": ""})
        self.assertEqual(Profile.objects.get(user=self.jody).passport_expiries, {})
        reply = self.client.post(
            here, {"nationalities": "ZA", "agent_emails": "off", "expiry_ZA": "soon"}
        )
        self.assertEqual(reply.status_code, 422)

    def test_one_date_for_all_still_works(self):
        s = self.stay(make_place("Tbilisi", 41.7, 44.8, "GE"), 30, 30)
        p = self.jody.profile
        p.nationalities, p.passport_expiry = "IT, ZA", s.end_date + timedelta(days=60)
        p.save()
        self.assertEqual(self.finding().urgency, Finding.Urgency.SOON)
