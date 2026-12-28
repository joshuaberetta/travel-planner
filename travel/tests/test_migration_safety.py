"""Which migrations can run while the previous version still answers."""

from io import StringIO

from django.core.management import call_command
from django.db import migrations, models
from django.test import TestCase

from travel.management.commands.migration_safety import unsafe_steps, why_unsafe


def plan(*operations):
    step = migrations.Migration("0999_made_up", "travel")
    step.operations = list(operations)
    return [(step, False)]


class SafetyTests(TestCase):
    def test_adding_is_safe(self):
        steps = plan(
            migrations.CreateModel("Thing", [("id", models.AutoField(primary_key=True))]),
            # On the new table, anything goes.
            migrations.AddField("thing", "size", models.IntegerField()),
            migrations.AddField("stay", "nickname", models.CharField(max_length=9, null=True)),
            migrations.AddField("stay", "seen", models.BooleanField(db_default=False)),
            migrations.AddIndex("stay", models.Index(fields=["nickname"], name="made_up_idx")),
            migrations.RunPython(migrations.RunPython.noop),
        )
        self.assertEqual(unsafe_steps(steps), [])

    def test_a_column_the_old_code_cant_fill_is_not(self):
        steps = plan(migrations.AddField("stay", "seen", models.BooleanField(default=False)))
        self.assertEqual(
            unsafe_steps(steps),
            ["travel.0999_made_up: a new column the previous version can't fill"],
        )

    def test_taking_away_or_changing_is_not(self):
        for operation in (
            migrations.RemoveField("stay", "title"),
            migrations.RenameField("stay", "title", "name"),
            migrations.DeleteModel("Stay"),
            migrations.AlterField("stay", "title", models.CharField(max_length=5)),
            migrations.RunSQL("SELECT 1"),
        ):
            self.assertIn(type(operation).__name__, why_unsafe(operation, set()))

    def test_what_the_database_does_is_what_counts(self):
        only_state = migrations.SeparateDatabaseAndState(
            state_operations=[migrations.RemoveField("stay", "title")]
        )
        self.assertEqual(why_unsafe(only_state, set()), "")
        both = migrations.SeparateDatabaseAndState(
            database_operations=[migrations.RemoveField("stay", "title")]
        )
        self.assertIn("RemoveField", why_unsafe(both, set()))

    def test_going_backwards_is_not(self):
        step = migrations.Migration("0999_made_up", "travel")
        self.assertEqual(len(unsafe_steps([(step, True)])), 1)

    def test_nothing_waiting(self):
        out = StringIO()
        call_command("migration_safety", stdout=out)
        self.assertIn("Nothing to migrate", out.getvalue())
