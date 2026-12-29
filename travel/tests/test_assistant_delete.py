"""Deleting a message to the assistant, or the conversation, erases the words for good."""

import importlib
import json
from unittest import mock

from django.apps import apps
from django.db import connection
from django.utils import timezone

from travel import agent, assistant, assistant_consent
from travel.models import AgentRun, AssistantChat, AssistantTurn

from .factories import make_stay
from .test_assistant import Base, reply, text, use

ASKED, ANSWERED = "tangerine", "marmalade"


def anywhere(word) -> list[str]:
    """Every table and column that holds this word."""
    found = []
    with connection.cursor() as cursor:
        for table in connection.introspection.table_names(cursor):
            columns = connection.introspection.get_table_description(cursor, table)
            for column in columns:
                q = connection.ops.quote_name
                cursor.execute(
                    f"SELECT COUNT(*) FROM {q(table)} WHERE CAST({q(column.name)} AS TEXT) LIKE %s",
                    [f"%{word}%"],
                )
                if cursor.fetchone()[0]:
                    found.append(f"{table}.{column.name}")
    return found


class DeleteTests(Base):
    def exported(self, user) -> str:
        return json.dumps(assistant.export_for(user), default=str)

    def test_the_words_go_everywhere_and_the_cost_stays(self):
        stay = make_stay(self.ann.person, self.lisbon)
        turn, _script = self.ask(
            f"Where is the {ASKED}?", reply(text(f"In the {ANSWERED}.")),
            context=[{"kind": "stay", "id": stay.pk}],
        )  # fmt: skip
        assistant_consent_ask = [{"code": "abc", "name": "plan_stay", "arguments": {"x": ASKED}}]
        AssistantTurn.objects.update(
            pending=assistant_consent_ask, error=ANSWERED, extras={"replies": [ASKED]}
        )
        kept, _script = self.ask("Another marker, kumquat", reply(text("Yes.")))
        theirs, _script = self.ask("persimmon", reply(text("Yes.")), user=self.bob)
        self.assertTrue(anywhere(ASKED) and anywhere(ANSWERED))
        spent = agent.usage(self.ann)
        runs = list(AgentRun.objects.values())

        assistant.delete_turn(self.ann, turn.pk)

        self.assertEqual(anywhere(ASKED) + anywhere(ANSWERED), [])
        out = assistant.export_for(self.ann)
        gone = next(c for c in out if c["deleted"])
        self.assertEqual(set(gone), {"at", "deleted"})
        self.assertNotIn(ASKED, self.exported(self.ann))
        self.assertEqual(agent.usage(self.ann), spent)
        self.assertEqual(list(AgentRun.objects.values()), runs)
        for other in (kept, theirs):
            before = (other.asked, other.reply)
            other.refresh_from_db()
            self.assertEqual((other.asked, other.reply), before)
            self.assertTrue(other.chat.messages)
        assistant.clear(self.ann)
        self.assertEqual(anywhere("kumquat"), [])
        self.assertTrue(anywhere("persimmon"))
        self.assertEqual(list(AgentRun.objects.values()), runs)

    def test_what_it_saved_in_the_plans_stays(self):
        stay = {"place": "Lisbon", "start": "2027-03-01", "end": "2027-03-05"}
        turn, _script = self.ask(
            "Add it", reply(use("plan_stay", stay), stop="tool_use"), reply(text("Added."))
        )
        before = self.ann.person.stays.count()
        assistant.clear(self.ann)
        self.assertEqual(self.ann.person.stays.count(), before)

    def test_deleting_while_an_answer_is_written(self):
        for error in (None, RuntimeError("boom")):
            with self.subTest(error=error):

                def look(user, name, arguments, channel, turn, error=error):
                    assistant.clear(user)
                    if error:
                        raise error
                    return json.dumps({"found": ASKED}), False

                with mock.patch.object(assistant, "_run_tool", side_effect=look):
                    turn, _script = self.ask(
                        f"Where is the {ASKED}?",
                        reply(use("get_overview", {}), stop="tool_use"),
                        reply(text(f"In the {ANSWERED}.")),
                    )
                self.assertEqual(anywhere(ASKED) + anywhere(ANSWERED), [])
                turn.refresh_from_db()
                self.assertNotEqual(turn.status, "working")
                self.assertGreater(turn.run.input_tokens, 0)

    def test_a_question_waiting_for_a_yes_is_not_written_back(self):
        chat = AssistantChat.objects.create(user=self.ann, title="")
        turn = AssistantTurn.objects.create(chat=chat, asked=ASKED)
        assistant.clear(self.ann)
        # The same object, still at work.
        stay = {"place": f"{ASKED}", "start": "2027-03-01", "end": "2027-03-05"}
        with mock.patch.object(assistant_consent, "_opens", return_value=(True, [])):
            assistant._run_tool(self.ann, "plan_stay", stay, f"assistant:{turn.pk}", turn)
        turn.refresh_from_db()
        self.assertIsNone(turn.pending or None)

    def test_an_answer_lost_to_a_restart_after_it_was_deleted(self):
        chat = AssistantChat.objects.create(user=self.ann)
        run = AgentRun.objects.create(user=self.ann, purpose="chat", process="gone:1:2")
        turn = AssistantTurn.objects.create(chat=chat, asked=ASKED, run=run)
        AssistantTurn.objects.filter(pk=turn.pk).update(
            started=timezone.now() - 2 * assistant.STALE
        )
        assistant.clear(self.ann)
        assistant.state(self.ann)
        turn.refresh_from_db()
        self.assertEqual((turn.status, turn.error, turn.asked), ("failed", "", ""))

    def test_conversations_deleted_before(self):
        old = AssistantChat.objects.create(
            user=self.ann, title=ASKED, closed=True, messages=[{"content": ASKED}]
        )
        AssistantTurn.objects.create(
            chat=old, asked=ASKED, reply=ASKED, context=[{"label": ASKED}], error=ASKED
        )
        kept = AssistantChat.objects.create(user=self.ann, title="kumquat")
        AssistantTurn.objects.create(chat=kept, asked="kumquat", reply="kumquat")
        AssistantTurn.objects.create(chat=kept, asked=ASKED, reply=ASKED, hidden=True)
        migration = importlib.import_module("travel.migrations.0114_erase_deleted_messages")
        migration.erase(apps, None)
        self.assertEqual(anywhere(ASKED), [])
        self.assertEqual(AssistantTurn.objects.get(chat=kept, hidden=False).reply, "kumquat")
        self.assertEqual(AssistantChat.objects.get(pk=kept.pk).title, "kumquat")
