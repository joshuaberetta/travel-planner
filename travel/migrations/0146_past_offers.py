"""Work out what was offered before offers were kept one by one: a contact had
a single time for it. What was offered waited as drafts made in that moment, so
they say which account it went to, whoever the contact is linked to now. Only
adds rows."""

from datetime import timedelta

from django.db import migrations


def fill(apps, schema_editor):
    get = apps.get_model
    offers, drafts = get("travel", "ContactOffer"), get("travel", "Draft").objects
    for contact in get("travel", "Person").objects.filter(
        plans_shared_at__isnull=False, owner__isnull=False
    ):
        at = contact.plans_shared_at
        stays = list(get("travel", "Stay").objects.filter(person=contact, created__lte=at))
        events = list(
            get("travel", "Event").objects.filter(person=contact, created__lte=at, only_me=False)
        )
        kept = {("stay", str(s.start_date), s.title) for s in stays}
        kept |= {("event", str(e.start_date), e.title) for e in events}
        given = {}
        for d in drafts.filter(
            channel__in=["contact", "friend"], created__gte=at - timedelta(minutes=1), created__lte=at
        ):
            given.setdefault(d.user_id, set()).add(
                (d.kind, d.data.get("start_date"), d.data.get("title", ""))
            )
        for user_id, rows in given.items():
            if user_id != contact.linked_user_id and not rows & kept:
                continue  # someone else's, in the same minute
            offers.objects.bulk_create(
                [offers(contact=contact, user_id=user_id, stay=s) for s in stays]
                + [offers(contact=contact, user_id=user_id, event=e) for e in events],
                ignore_conflicts=True,
            )


class Migration(migrations.Migration):
    dependencies = [("travel", "0145_contact_offers")]

    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
