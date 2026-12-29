"""Check a few season-bank destinations against sources, the least recently
checked first. Run weekly from cron. Needs AGENT_ENABLED and an API key;
each destination costs about as much as one user's research run."""

from travel import agent, jobs, seasons, seasons_research
from travel.management.logged import LoggedCommand
from travel.services import ServiceError


class Command(LoggedCommand):
    help = "Research season notes for the destinations most in need of it."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=3)
        parser.add_argument("--dry-run", action="store_true", help="Only list them")

    def run(self, *args, limit=3, dry_run=False, **options):
        todo = seasons.stale(limit)
        if dry_run:
            for d in todo:
                self.stdout.write(d.name)
            return
        if not agent.configured():
            self.stdout.write("The research agent is off (AGENT_ENABLED, ANTHROPIC_API_KEY).")
            return
        with jobs.working():
            done = self.research(todo)
        self.stdout.write(f"Researched {done} of {len(todo)}.")

    def research(self, todo) -> int:
        done = 0
        for d in todo:
            if reason := agent.paused_for_everyone():
                self.stderr.write(str(reason))
                break
            try:
                seasons_research.research(d)
                done += 1
            except (agent.AgentError, ServiceError) as exc:
                self.stderr.write(f"{d.name}: {exc}")
        return done
