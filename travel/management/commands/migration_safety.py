"""Can the migrations that are waiting run while the previous version of the
app is still answering?

An update starts the new version next to the old one, and the new one
migrates the database as it starts (deploy/travel-deploy.sh). For those few
seconds the old code reads and writes the new tables. That is fine when the
change only adds: a new table, a column that may be empty or that the
database fills in, an index. It is not when something the old code uses
goes or changes, or when a new column has to be filled by code the old
version doesn't have.

Exit 0: nothing is waiting, or all of it is safe. Exit 3: something is not,
and the update should stop the old version first.
"""

from django.core.management.base import BaseCommand
from django.db import DEFAULT_DB_ALIAS, connections
from django.db.migrations import operations as ops
from django.db.migrations.executor import MigrationExecutor
from django.db.models import NOT_PROVIDED

UNSAFE = 3
# These change nothing the old code touches.
HARMLESS = (
    ops.AddIndex,
    ops.RemoveIndex,
    ops.RenameIndex,
    ops.AddConstraint,
    ops.RemoveConstraint,
    ops.AlterModelOptions,
    ops.AlterModelManagers,
    ops.RunPython,
)


def why_unsafe(operation, new_models: set) -> str:
    """Empty when the old code can live with this step; else the reason."""
    if isinstance(operation, ops.CreateModel):
        new_models.add(operation.name.lower())
        return ""
    if isinstance(operation, ops.SeparateDatabaseAndState):
        for inner in operation.database_operations:
            reason = why_unsafe(inner, new_models)
            if reason:
                return reason
        return ""
    if isinstance(operation, ops.AddField):
        field = operation.field
        if (
            operation.model_name.lower() in new_models
            or field.null
            or field.many_to_many
            or getattr(field, "db_default", NOT_PROVIDED) is not NOT_PROVIDED
        ):
            return ""
        return "a new column the previous version can't fill"
    if isinstance(operation, HARMLESS):
        return ""
    return f"{type(operation).__name__} changes what the previous version uses"


def unsafe_steps(plan) -> list[str]:
    """One line per step of the plan that the old code can't live with."""
    out, new_models = [], set()
    for migration, backwards in plan:
        if backwards:
            out.append(f"{migration}: going backwards")
            continue
        for operation in migration.operations:
            reason = why_unsafe(operation, new_models)
            if reason:
                out.append(f"{migration.app_label}.{migration.name}: {reason}")
    return out


class Command(BaseCommand):
    help = "Says whether the waiting migrations can run while the previous version answers."

    def handle(self, *args, **options):
        executor = MigrationExecutor(connections[DEFAULT_DB_ALIAS])
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        if not plan:
            self.stdout.write("Nothing to migrate.")
            return
        unsafe = unsafe_steps(plan)
        if not unsafe:
            self.stdout.write(f"{len(plan)} to apply, all safe next to the previous version.")
            return
        for line in unsafe:
            self.stdout.write(line)
        raise SystemExit(UNSAFE)
