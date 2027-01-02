"""The to-do list's scheduled work. Run hourly from cron:

- the local checks (Schengen, passport) for everyone with a plan;
- a research run for Plus users who turned it on, when one is due (weekly,
  after a stay changes, or when asked), within their monthly budget;
- research on bucket list adventures that was asked for (bucket_research);
- files sent to Vee that nobody put anywhere within a day are deleted;
- urgent findings emailed straight away to people who want that;
- events in the cities people will be in soonest (whatson_research), a
  city-month or so each run.

The weekly digest of the rest goes out with send_digests.
"""

from django.contrib.auth import get_user_model

from travel import (
    agent,
    agent_rules,
    bucket_research,
    chat_files,
    jobs,
    notifications,
    wall,
    whatson_research,
)
from travel.management.logged import LoggedCommand


class Command(LoggedCommand):
    help = "Update to-do lists: local checks, due research runs, urgent emails."

    def add_arguments(self, parser):
        parser.add_argument("--no-research", action="store_true", help="Local checks only.")
        parser.add_argument("--user", help="Only this username.")
        parser.add_argument(
            "--force", action="store_true", help="Research even if not due (budget still applies)."
        )

    def run(self, *args, **opts):
        agent.settle_runs()
        # First, and whatever becomes of the rest: nothing waits longer than was said.
        swept = chat_files.sweep()
        if swept:
            self.stdout.write(f"Files sent to Vee: {swept} deleted, put nowhere within a day.")
        with jobs.working():
            self.work(**opts)

    def work(self, **opts):
        checked = researched = adventures = emailed = cost = 0
        users = (
            get_user_model()
            .objects.filter(wall.real(), is_active=True, person__isnull=False)
            .select_related("profile", "person")
        )
        if opts["user"]:
            users = users.filter(username=opts["user"])
        for user in users:
            agent_rules.sync(user)
            checked += 1
            reason = agent.blocked(user)
            if opts["user"] and reason:
                self.stderr.write(f"No research for {user.username}: {reason}")
            wanted = opts["force"] and agent.upcoming(user) or agent.due(user)
            if not opts["no_research"] and not reason and wanted and not agent.running(user):
                run = agent.research(user)
                researched += 1
                cost += run.cost_usd
                if run.error:
                    self.stderr.write(f"Research for {user.pk} failed: {run.error}")
            if not opts["no_research"]:
                for run in bucket_research.run_waiting(user):
                    adventures += 1
                    cost += run.cost_usd
                    if run.error:
                        self.stderr.write(f"Adventure research for {user.pk} failed: {run.error}")
            emailed += notifications.send_findings(user, digest=False)
        if not opts["no_research"] and not opts["user"] and agent.configured():
            places, events = whatson_research.run_due()
            self.stdout.write(f"What's on: {places} city-months searched, {events} events.")
        self.stdout.write(
            f"To-do lists: {checked} checked, {researched} researched, "
            f"{adventures} adventures researched (${cost:.2f}), {emailed} urgent emailed."
        )
