"""AI for the made-up test accounts: its switch, its budget, and that nothing
it writes or sends reaches a real person. The model is scripted."""

from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from travel import (
    agent,
    assistant,
    bucket_research,
    business,
    decide,
    decide_research,
    group,
    group_assistant,
    guides,
    push,
    test_ai,
    testset,
    wall,
)
from travel.models import (
    AgentRun,
    IdeaRequest,
    PlaceBrief,
    PlaceGuide,
    Profile,
    PushSubscription,
    Stay,
    TestSpend,
    TestSwitch,
    Trip,
    TripMessage,
)
from travel.models_bucket import Adventure
from travel.models_decide import Decision

from . import pages
from .factories import make_place, make_stay
from .test_agent import SOURCE, fake_client, item, record
from .test_assistant import Script, reply, text
from .test_guides import GUIDE
from .test_testset import Base as TestsetBase
from .test_testset import tool

User = get_user_model()
SUMMARY = "Money: euro. Metro and trams take the same card. Tap water is fine to drink."
BRIEF = {
    "country": "PT", "city": "", "summary": SUMMARY, "on_the_side": "", "sources": SOURCE,
}  # fmt: skip


@override_settings(AGENT_ENABLED=True, AGENT_TEST_MONTHLY_BUDGET_USD=3.0)
class Base(TestsetBase):
    def setUp(self):
        super().setUp()
        people = self.on()
        self.ana, self.bo, self.fay = (people[f"test-{n}"] for n in ("ana", "bo", "fay"))

    def ai(self, on=True):
        testset.turn_ai(self.owner, on)

    def spend(self, user, usd):
        run = agent.start(user, AgentRun.Purpose.IDEAS)
        run.web_searches = int(Decimal(str(usd)) * 100)
        return agent.finish(run)

    def guide(self, user, stay):
        with (
            mock.patch("travel.agent.call", return_value=GUIDE),
            mock.patch("travel.guides.launch", side_effect=guides.write),
        ):
            return guides.request(user, stay)

    def lisbon(self, user):
        return Stay.objects.filter(person=user.person, place__city="Lisbon").first()


class SwitchTests(Base):
    def test_off_until_the_owner_turns_it_on_and_only_the_owner_can(self):
        self.assertFalse(test_ai.is_on())
        self.assertIn("AI is off for test accounts", agent.over_limit(self.ana))
        for other in (self.robin, self.staff, self.ana):
            with self.assertRaises(testset.TestSetError):
                testset.turn_ai(other, True)
        self.assertFalse(test_ai.is_on())
        self.ai()
        self.assertEqual(agent.over_limit(self.ana), "")

    def test_it_ends_by_itself_after_a_day(self):
        self.ai()
        now = timezone.now()
        with mock.patch("django.utils.timezone.now", return_value=now + timedelta(hours=23)):
            self.assertTrue(test_ai.is_on())
        with mock.patch("django.utils.timezone.now", return_value=now + timedelta(hours=25)):
            self.assertFalse(test_ai.is_on())
            self.assertIn("AI is off", agent.over_limit(self.ana))

    def test_turning_the_test_accounts_off_ends_it_for_good(self):
        self.ai()
        testset.turn(self.owner, False)
        self.assertFalse(test_ai.is_on())
        testset.turn(self.owner, True)
        self.assertFalse(test_ai.is_on())

    def test_it_needs_the_test_accounts_on_a_server_with_ai_and_a_budget(self):
        with override_settings(AGENT_TEST_MONTHLY_BUDGET_USD=0), self.assertRaises(Exception) as e:
            self.ai()
        self.assertIn("budget is 0", str(e.exception))
        with override_settings(AGENT_ENABLED=False), self.assertRaises(Exception) as e:
            self.ai()
        self.assertIn("isn't set up", str(e.exception))
        testset.turn(self.owner, False)
        with self.assertRaises(testset.TestSetError):
            self.ai()

    def test_a_real_person_never_depends_on_it(self):
        TestSpend.objects.create(month=timezone.now().date().replace(day=1), usd=99)
        self.assertEqual(agent.over_limit(self.robin), "")

    def test_the_back_office(self):
        self.client.force_login(self.owner)
        office = reverse("travel:office")
        self.assertFalse(pages.props(self.client, office)["test_accounts"]["ai"]["on"])
        self.client.post(office, {"do": "test_ai_on"})
        shown = pages.props(self.client, office)["test_accounts"]["ai"]
        self.assertTrue(shown["on"] and shown["until"])
        self.client.post(office, {"do": "test_ai_off"})
        self.assertFalse(test_ai.is_on())
        for other in (self.staff, self.robin):
            self.client.force_login(other)
            self.client.post(office, {"do": "test_ai_on"})
            self.assertFalse(test_ai.is_on())

    def test_the_connector_says_whether_it_is_on_and_cannot_turn_it_on(self):
        self.assertFalse(tool(self.owner, "list_test_accounts")["ai"]["on"])
        self.ai()
        ai = tool(self.owner, "list_test_accounts")["ai"]
        self.assertEqual((ai["on"], ai["budget_usd"]), (True, "3.00"))
        self.assertTrue(ai["until"])


class BudgetTests(Base):
    def setUp(self):
        super().setUp()
        self.ai()

    def test_all_of_them_together_stop_at_their_budget(self):
        self.spend(self.ana, "1.50")
        self.assertEqual(agent.over_limit(self.bo), "")
        self.assertEqual(agent.budget_left(self.bo), Decimal("1.5"))
        self.spend(self.bo, "1.50")
        for user in (self.ana, self.bo, self.fay):
            self.assertIn("test accounts' AI budget", agent.over_limit(user))
        self.assertEqual(agent.over_limit(self.robin), "")

    def test_a_reset_gives_nothing_back(self):
        self.spend(self.ana, "1.90")
        self.spend(self.bo, "1.10")
        testset.reset(self.owner)
        self.assertEqual(AgentRun.objects.count(), 0)
        self.assertEqual(test_ai.spent(), Decimal("3"))
        ana = User.objects.get(username="test-ana")
        self.assertIn("test accounts' AI budget", agent.over_limit(ana))
        self.assertEqual(agent.spent_by_everyone_this_month(), Decimal("3"))

    @override_settings(AGENT_GLOBAL_MONTHLY_BUDGET_USD=4.0)
    def test_the_server_s_ceiling_counts_both_and_stops_both(self):
        self.spend(self.robin, "1.80")
        self.spend(self.ana, "1.00")
        self.assertEqual(agent.spent_by_everyone_this_month(), Decimal("2.8"))  # none twice
        self.spend(self.staff, "1.20")
        for user in (self.ana, self.robin):
            self.assertIn("for everyone", agent.over_limit(user))
        testset.reset(self.owner)
        self.assertIn("for everyone", agent.over_limit(self.robin))

    def test_the_account_s_own_limit_still_holds(self):
        self.spend(self.ana, settings_budget())
        self.assertIn("This month's research is used up", agent.over_limit(self.ana))
        self.assertEqual(agent.over_limit(self.bo), "")

    def test_a_new_month_starts_at_nothing(self):
        TestSpend.objects.create(month=timezone.now().date().replace(day=1, month=1), usd=50)
        self.assertEqual(test_ai.spent(), 0)

    def test_a_reset_while_a_run_is_going_still_counts_it(self):
        run = agent.start(self.ana, AgentRun.Purpose.IDEAS)
        run.web_searches = 50
        testset.reset(self.owner)
        agent.finish(run)
        self.assertEqual(test_ai.spent(), Decimal("0.5"))
        self.assertEqual(AgentRun.objects.count(), 0)

    @override_settings(BILLING_ENABLED=True)
    def test_the_free_one_gets_what_free_gets(self):
        self.assertIn("Plus", guides.blocked(self.fay))
        self.assertEqual(assistant.blocked(self.fay), "")
        self.assertLess(assistant.limits(self.fay)[0], assistant.limits(self.ana)[0])
        self.assertEqual(guides.blocked(self.ana), "")


def settings_budget() -> str:
    from django.conf import settings

    return str(settings.AGENT_MONTHLY_BUDGET_USD)


class FeatureTests(Base):
    """Every feature: refused with the switch off, answering with it on."""

    def test_the_assistant(self):
        def ask():
            script = Script(reply(text("Lisbon.")))
            with (
                mock.patch("travel.agent._client", return_value=script),
                mock.patch("travel.assistant.launch", side_effect=assistant.answer),
            ):
                return assistant.send(self.ana, "Where am I?")

        with self.assertRaises(assistant.AssistantError):
            ask()
        self.ai()
        turn = ask()
        turn.refresh_from_db()
        self.assertEqual(turn.reply, "Lisbon.")
        self.assertGreater(test_ai.spent(), 0)

    def test_the_assistant_in_a_group_trip(self):
        trip = Trip.objects.get(title=testset.TRIP)
        trip.assistant_on = True
        trip.save()
        group.joined(trip).update(assistant_ok=True)
        message = TripMessage.objects.create(trip=trip, author=self.bo, body="@Vee hello")
        self.assertIn("AI is off for test accounts", group_assistant.blocked(self.bo, trip))
        self.ai()
        with (
            mock.patch("travel.agent._client", return_value=Script(reply(text("Hello.")))),
            mock.patch("travel.group_assistant.launch", side_effect=group_assistant.answer),
        ):
            asked = group_assistant.ask(self.bo, trip, message)
        asked.refresh_from_db()
        self.assertEqual(asked.reply.body, "Hello.")

    def test_trip_research_runs_at_once_since_the_hourly_job_leaves_them_out(self):
        Profile.objects.filter(user=self.ana).update(agent_research=True)
        self.client.force_login(self.ana)
        go = reverse("travel:todo_research")
        with mock.patch("travel.agent.launch") as launch:
            self.client.post(go)
            launch.assert_not_called()
            self.ai()
            self.client.post(go)
            launch.assert_called_once_with(self.ana.pk)
            agent.start(self.ana, AgentRun.Purpose.PLAN)
            self.client.post(go)  # one is already going
            launch.assert_called_once()

    def test_adventure_research(self):
        adventure = Adventure.objects.create(owner=self.ana, title="Walk a long trail")
        with self.assertRaises(bucket_research.ResearchError):
            bucket_research.request(self.ana, adventure)
        self.ai()
        with mock.patch("travel.bucket_research.launch_research") as launch:
            row = bucket_research.request(self.ana, adventure)
            bucket_research.request(self.ana, adventure)
        launch.assert_called_once_with(row.pk)

    def test_ideas(self):
        with self.assertRaises(bucket_research.ResearchError):
            bucket_research.ask(self.ana, "Somewhere quiet")
        self.ai()
        answer = {"reply": "Try this.", "options": [{"title": "A quiet island"}]}
        with (
            mock.patch("travel.agent.call", return_value=answer),
            mock.patch("travel.bucket_research.launch", side_effect=bucket_research.answer),
        ):
            bucket_research.ask(self.ana, "Somewhere quiet")
        self.assertEqual(IdeaRequest.objects.get().status, "ok")

    def test_decision_research(self):
        today = timezone.localdate()
        decision = Decision.objects.create(
            owner=self.ana, title="Spring", start_date=today, end_date=today + timedelta(days=9)
        )
        option = decision.options.create(title="South")
        decide.add_stop(self.ana, option, make_place("Faro", 37.0, -7.9, "PT"))
        warm = decide.add_priority(self.ana, "Warm", decision=decision)
        found = {"option": 1, "priority": 1, "rating": "strong", "note": "Yes", "sources": SOURCE}
        with (
            mock.patch("travel.agent.call", return_value={"ratings": [found], "summary": "Done."}),
            mock.patch("travel.decide_research.launch", side_effect=decide_research.research),
        ):
            with self.assertRaises(decide_research.ResearchError):
                decide_research.request(self.ana, decision, [warm.pk])
            self.ai()
            row = decide_research.request(self.ana, decision, [warm.pk])
        row.refresh_from_db()
        self.assertEqual((row.status, row.saved), ("done", 1))

    def test_a_guide(self):
        stay = self.lisbon(self.ana)
        with self.assertRaises(guides.GuideError):
            self.guide(self.ana, stay)
        self.ai()
        self.guide(self.ana, stay)
        self.assertIsNotNone(guides.for_stay(self.ana, stay)["guide"])


class ApartTests(Base):
    def setUp(self):
        super().setUp()
        self.ai()

    def test_a_guide_for_a_test_account_is_theirs_alone(self):
        stay = self.lisbon(self.ana)
        self.guide(self.ana, stay)
        key = guides.key_for(stay)
        self.assertEqual(PlaceGuide.objects.count(), 0)
        self.assertIsNotNone(guides.find(*key, user=self.bo))
        self.assertIsNone(guides.find(*key, user=self.robin))
        self.assertIsNone(guides.find(*key))
        # The same place asked for by a real person still gets written.
        mine = make_stay(self.robin.person, stay.place, stay.start_date, stay.end_date)
        self.assertIsNone(guides.for_stay(self.robin, mine)["guide"])
        self.guide(self.robin, mine)
        self.assertIsNotNone(guides.for_stay(self.robin, mine)["guide"])
        self.assertEqual((PlaceGuide.objects.count(), PlaceGuide.all_rows.count()), (1, 2))
        testset.reset(self.owner)
        self.assertEqual(list(PlaceGuide.all_rows.values_list("for_test", flat=True)), [False])

    def test_a_test_account_reads_what_real_people_had_written(self):
        stay = self.lisbon(self.ana)
        self.guide(self.robin, make_stay(self.robin.person, stay.place, stay.start_date))
        self.assertIsNotNone(guides.for_stay(self.ana, stay)["guide"])
        with self.assertRaises(guides.GuideError):  # so it isn't written twice
            self.guide(self.ana, stay)

    def research(self, user, client):
        with mock.patch("travel.agent._client", return_value=client):
            return agent.research(user)

    def test_a_place_brief_for_a_test_account_is_theirs_alone(self):
        self.research(self.ana, fake_client(record(briefs=[BRIEF])))
        place = self.lisbon(self.ana).place
        self.assertEqual(PlaceBrief.objects.count(), 0)
        self.assertEqual(len(agent.briefs_for(place, self.bo)), 1)
        self.assertEqual(agent.briefs_for(place, self.robin), [])
        self.assertEqual(tool(self.robin, "place_brief", country="PT")["briefs"], [])
        self.assertEqual(len(tool(self.ana, "place_brief", country="PT")["briefs"]), 1)
        make_stay(self.robin.person, place)
        wanted = agent.briefs_wanted(agent.upcoming(self.robin), self.robin)
        self.assertIn(("PT", ""), wanted)
        self.research(self.robin, fake_client(record(briefs=[BRIEF])))
        self.assertEqual(PlaceBrief.objects.count(), 1)
        testset.reset(self.owner)
        self.assertEqual(PlaceBrief.all_rows.count(), 1)

    @override_settings(
        EMAIL_BACKEND="travel.wall.Mail",
        WALLED_EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    )
    def test_nothing_is_sent_from_work_in_the_background(self):
        mail.outbox.clear()
        PushSubscription.objects.create(
            user=self.bo, endpoint="https://fcm.googleapis.com/x", p256dh="p", auth="a"
        )

        def writes(*_args, **_kwargs):
            mail.EmailMessage("Hi", "x", to=["someone@example.com"]).send()
            push.tell(self.bo, "people", "Hi")
            return GUIDE

        with (
            mock.patch("travel.agent.call", side_effect=writes),
            mock.patch("travel.push._post", return_value=201) as post,
            mock.patch("travel.guides.launch"),
        ):
            row = guides.request(self.ana, self.lisbon(self.ana))
            guides.write(row.pk)  # as the thread does: none of the request's marks
            self.assertEqual(mail.outbox, [])
            post.assert_not_called()
            self.assertFalse(wall.in_background() or wall.acting_as_test())
            # A real person's work still sends.
            place = make_place("Quito", -0.2, -78.5, "EC")
            row = guides.request(self.robin, make_stay(self.robin.person, place))
            guides.write(row.pk)
        self.assertEqual(len(mail.outbox), 1)
        post.assert_called_once()

    def test_the_jobs_leave_them_out_with_the_switch_on(self):
        Profile.objects.filter(is_test=True).update(agent_research=True, agent_requested=True)
        with (
            mock.patch("travel.agent.research") as research,
            mock.patch("travel.bucket_research.run_waiting", return_value=[]) as waiting,
            mock.patch("travel.whatson_research.run_due", return_value=(0, 0)),
        ):
            call_command("run_agent", stdout=StringIO(), stderr=StringIO())
        research.assert_not_called()
        for call in waiting.call_args_list:
            self.assertFalse(wall.is_test(call.args[0]))

    def test_the_figures_leave_them_out_and_the_admin_marks_them(self):
        before = business.metrics()
        self.spend(self.ana, "1.00")
        self.assertEqual(business.metrics(), before)
        self.client.force_login(self.owner)
        page = self.client.get(reverse("admin:travel_agentrun_changelist"))
        self.assertContains(page, "test-ana")
        self.assertContains(page, "icon-yes")
        page = self.client.get(
            reverse("admin:travel_agentrun_changelist"), {"user__profile__is_test__exact": "0"}
        )
        self.assertNotContains(page, "test-ana")

    def test_findings_are_saved_for_the_one_who_asked(self):
        self.research(self.ana, fake_client(record([item()])))
        self.assertEqual(self.ana.findings.filter(source="agent").count(), 1)
        self.assertEqual(TestSwitch.objects.count(), 1)
