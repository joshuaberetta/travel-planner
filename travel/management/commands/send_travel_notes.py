"""Travel-day notes and the day-before email. Run every ten minutes from
cron: a "setting off" note should go out close to the booked departure.

- "setting off", to the people each traveller chose, for journeys due to
  leave in the last few hours;
- the day-before email, to travellers whose stay starts tomorrow;
- "Tomas is in Japan", to the followers of someone whose shown city has
  moved to another country (travel/whereabouts.py);
- a getting-started email, to new accounts that haven't done the next thing
  yet (travel/onboarding.py);
- reminders of an insurance claim's dates, which name nothing of the claim
  (travel/claim_reminders.py).

Each is recorded as it goes, so running this often sends nothing twice.
"""

from travel import claim_reminders, notes, onboarding, whereabouts
from travel.management.logged import LoggedCommand


class Command(LoggedCommand):
    help = "Send travel-day notes and day-before emails that are due."

    def run(self, *args, **opts):
        leaving = sum(1 for booking in notes.due() if notes.send_leaving(booking))
        before = sum(1 for stay in notes.tomorrow() if notes.send_day_before(stay))
        friends = whereabouts.send()
        started = onboarding.send()
        claims = claim_reminders.send()
        self.stdout.write(
            f"Travel notes: {leaving} setting off, {before} day-before emails, "
            f"{friends} about where friends are, {started} getting-started emails, "
            f"{claims} claim reminders."
        )
