"""Base for the scheduled commands (cron): each run is logged with how long it
took, and a crash is logged as an error, so it reaches Sentry when that is on,
instead of only the cron mail nobody reads."""

import logging
import time

from django.core.management.base import BaseCommand

log = logging.getLogger("travel.jobs")


class LoggedCommand(BaseCommand):
    def run(self, *args, **options):
        raise NotImplementedError

    def handle(self, *args, **options):
        name = self.__module__.rsplit(".", 1)[-1]
        started = time.monotonic()
        try:
            self.run(*args, **options)
        except Exception:
            log.exception("job %s failed after %.1fs", name, time.monotonic() - started)
            raise
        log.info("job %s finished in %.1fs", name, time.monotonic() - started)
