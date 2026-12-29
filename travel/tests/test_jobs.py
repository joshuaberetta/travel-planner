"""Background work and restarts: what a lost answer cost is kept, it is given
up at once, and nobody else's is."""

import subprocess
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from travel import agent, assistant, guides, jobs
from travel.models import (
    AgentRun,
    AssistantTurn,
    GuideRequest,
    Stay,
    Worker,
)

from .test_assistant import Base, reply, text, use


def dead() -> str:
    """The key of a process of this machine that has ended."""
    with subprocess.Popen(["sleep", "30"]) as process:
        key = f"{jobs.me().rsplit(':', 2)[0]}:{process.pid}:{jobs._started(process.pid)}"
        process.kill()
    return key


class ProcessTests(TestCase):
    def test_which_process_is_gone(self):
        self.assertFalse(jobs.gone(jobs.me()))
        self.assertTrue(jobs.gone(dead()))
        host, pid, started = jobs.me().rsplit(":", 2)
        self.assertTrue(jobs.gone(f"{host}:{pid}:{int(started) + 1}"))  # its number, used again
        self.assertFalse(jobs.gone(""))  # from before this was written down

    def test_one_in_another_container_by_its_last_sign_of_life(self):
        now = timezone.now()
        self.assertFalse(jobs.gone("elsewhere:7:100"))  # can't be told
        other = Worker.objects.create(key="elsewhere:7:100", seen=now - timedelta(seconds=15))
        self.assertFalse(jobs.gone(other.key))
        Worker.objects.filter(pk=other.pk).update(seen=now - timedelta(seconds=60))
        self.assertTrue(jobs.gone(other.key))

    def test_a_process_waits_for_its_work_before_it_goes(self):
        calls = []
        with mock.patch("travel.jobs.time.sleep"):
            jobs.wait(lambda: calls.append(1))
            self.assertEqual(calls, [])
            with jobs.working():
                self.assertEqual(Worker.objects.get().key, jobs.me())

                def notify():
                    calls.append(1)
                    if len(calls) == 3:
                        jobs._active.clear()

                jobs.wait(notify)
        self.assertEqual(len(calls), 3)


class LostTests(Base):
    def working(self, chat=None, process=None, cost="0.05"):
        chat = chat or assistant.chats(self.ann).create(user=self.ann, title="Spring")
        run = agent.start(self.ann, AgentRun.Purpose.CHAT)
        AgentRun.objects.filter(pk=run.pk).update(
            process=process or jobs.me(), input_tokens=10000, model="claude-opus-5-6", cost_usd=cost
        )
        return AssistantTurn.objects.create(chat=chat, asked="Where am I in May?", run=run)

    def test_the_cost_is_kept_after_every_call(self):
        seen = []

        def died(*args, **kwargs):
            seen.append(AgentRun.objects.get())
            raise KeyboardInterrupt  # as when the process is killed

        with self.assertRaises(KeyboardInterrupt), mock.patch.object(assistant, "_run_tool", died):
            self.ask("Hi", reply(use("get_overview", {}), stop="tool_use"))
        run = AgentRun.objects.get()
        self.assertIsNone(run.finished)
        self.assertEqual((run.input_tokens, run.output_tokens), (1000, 200))
        self.assertGreater(run.cost_usd, 0)
        self.assertEqual(seen[0].cost_usd, run.cost_usd)
        self.assertEqual(agent.spent_this_month(self.ann), run.cost_usd)

    def test_research_keeps_its_cost_too(self):
        run = agent.start(self.ann, AgentRun.Purpose.GUIDE)
        client = mock.Mock()
        client.beta.messages.create.side_effect = [
            reply(text("…"), stop="pause_turn"),
            KeyboardInterrupt,
        ]
        with (
            mock.patch("travel.agent._client", return_value=client),
            self.assertRaises(KeyboardInterrupt),
        ):
            agent.call("Write", run)
        self.assertGreater(AgentRun.objects.get().cost_usd, 0)

    def test_an_answer_of_a_dead_process_is_given_up_at_once_and_only_that(self):
        lost, alive = self.working(process=dead()), self.working()
        state = assistant.state(self.ann, lost.chat_id)
        (turn,) = state["turns"]
        self.assertEqual(turn["status"], "failed")
        self.assertEqual(turn["error"], "Vagemo restarted while I was working. Ask again.")
        lost.run.refresh_from_db()
        self.assertIsNotNone(lost.run.finished)
        self.assertEqual(lost.run.cost_usd, Decimal("0.0400"))  # its tokens, priced
        alive.refresh_from_db()
        self.assertEqual(alive.status, "working")
        self.assertIsNone(AgentRun.objects.get(pk=alive.run_id).finished)

    def test_it_can_be_asked_again_as_it_was(self):
        lost = self.working(process=dead())
        assistant.state(self.ann, lost.chat_id)
        with mock.patch("travel.assistant.launch"):
            turn = assistant.again(self.ann, lost.pk)
        self.assertEqual((turn.asked, turn.chat_id), (lost.asked, lost.chat_id))
        with self.assertRaises(assistant.AssistantError):
            assistant.again(self.bob, lost.pk)
        with self.assertRaises(assistant.AssistantError):  # that one is being answered
            assistant.again(self.ann, turn.pk)

    def test_another_conversation_takes_a_question_meanwhile(self):
        busy = self.working()
        with self.assertRaises(assistant.AssistantError):
            self.ask("And June?", reply(text("x")), chat=busy.chat_id)
        turn, _script = self.ask("Something else", reply(text("Yes.")), chat=None)
        self.assertEqual(turn.status, "done")

    def test_a_stopped_answer_says_first_what_it_had_changed(self):
        start = self.today + timedelta(30)
        stay = {
            "place": "Lisbon",
            "start": start.isoformat(),
            "end": (start + timedelta(6)).isoformat(),
        }
        turn, _script = self.ask(
            "Add a week in Lisbon",
            reply(use("plan_stay", stay), stop="tool_use"),
            RuntimeError("boom"),
        )
        self.assertEqual(turn.status, "failed")
        self.assertTrue(turn.error.startswith("I was stopped, but I had already changed Lisbon"))
        self.assertIn("Keep it or undo it?", turn.error)
        self.assertEqual(Stay.objects.count(), 1)
        shown = assistant.state(self.ann, turn.chat_id)["turns"][0]
        self.assertEqual(len(shown["changes"]), 1)  # with its Undo
        # The same for one lost to a restart.
        AssistantTurn.objects.filter(pk=turn.pk).update(status="working", error="")
        AgentRun.objects.update(process=dead())
        shown = assistant.state(self.ann, turn.chat_id)["turns"][0]
        self.assertIn("already changed Lisbon", shown["error"])
        self.assertTrue(shown["error"].endswith("Ask again."))

    def test_an_error_before_the_first_call_leaves_no_answer_waiting(self):
        with mock.patch("travel.assistant._content", side_effect=RuntimeError("boom")):
            turn, _script = self.ask("Hi", reply(text("x")))
        self.assertEqual(turn.status, "failed")

    def test_guides_and_the_hourly_job_give_up_lost_work(self):
        run = agent.start(self.ann, AgentRun.Purpose.GUIDE)
        AgentRun.objects.update(process=dead())
        row = GuideRequest.objects.create(
            user=self.ann, country="PT", city="Lisbon", season="jun-aug", run=run
        )
        self.assertIsNone(guides.working(self.ann, "PT", "Lisbon", "jun-aug"))
        row.refresh_from_db()
        self.assertIn("restarted", row.error)
        plan = agent.start(self.ann, AgentRun.Purpose.PLAN)
        self.assertTrue(agent.running(self.ann))
        AgentRun.objects.filter(pk=plan.pk).update(process=dead())
        self.assertFalse(agent.running(self.ann))
        with override_settings(AGENT_ENABLED=False):
            call_command("run_agent", stdout=SimpleNamespace(write=lambda *a, **k: None))
        plan.refresh_from_db()
        self.assertEqual((plan.status, plan.error), ("failed", "The server restarted."))
