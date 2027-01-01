"""Take back every "looked up, no official source found" mark.

Until now a rule that shared a look-up with another could come back as
"nothing found" when the searches had run out on the first. Those marks
can't be told from true ones, and each holds off a new look-up for a week.
Only the mark goes: no row and no rule that was found is touched, and the
next research run looks these up again.
"""

from django.db import migrations


def clear(apps, schema_editor):
    visas = apps.get_model("travel", "VisaRules")
    vaccines = apps.get_model("travel", "VaccineRules")
    a = visas._base_manager.filter(rule={}).exclude(tried_at=None).update(tried_at=None)
    b = vaccines._base_manager.filter(rules=[], sources=[]).exclude(tried_at=None).update(tried_at=None)
    print(f" cleared nothing-found marks: visas={a} vaccines={b}", end="")


class Migration(migrations.Migration):
    dependencies = [("travel", "0129_run_no_notes")]

    operations = [migrations.RunPython(clear, migrations.RunPython.noop)]
