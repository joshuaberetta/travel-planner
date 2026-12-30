"""Gunicorn settings (the Dockerfile starts it with -c config/gunicorn.py).

The access log keeps who asked for what, but not the secrets in it: links
here carry their key in the path (boards, calendars, invitations, follow
links), and a search carries what someone typed in its query. A long run of
link characters is replaced, and the query is dropped.
"""

import re

from gunicorn.glogging import Logger
from gunicorn.workers.sync import SyncWorker

bind = "0.0.0.0:8000"
workers = 2
accesslog = "-"
timeout = 60
graceful_timeout = 30
# A request line or header far beyond what the app uses is refused early.
limit_request_line = 4094
limit_request_fields = 60
# Recycle workers now and then, so a slow leak never builds up.
max_requests = 2000
max_requests_jitter = 200


class Worker(SyncWorker):
    """Before it goes, a worker finishes what it does in the background (an
    answer, a guide): a few minutes when it is recycled, the graceful timeout
    when the app stops."""

    def run(self):
        super().run()
        from travel import jobs  # here: only once the app is loaded

        jobs.wait(self.notify)


worker_class = Worker

_KEY = re.compile(r"[A-Za-z0-9_-]{20,}")


def without_secrets(path: str) -> str:
    path = path.split("?", 1)[0]
    if path.startswith("/map-tiles/"):
        return "/map-tiles/[square]"  # where someone is looking on the map
    return _KEY.sub("[key]", path)


class AccessLog(Logger):
    def atoms(self, resp, req, environ, request_time):
        atoms = super().atoms(resp, req, environ, request_time)
        path = without_secrets(environ.get("RAW_URI") or environ.get("PATH_INFO") or "")
        atoms["r"] = (
            f"{environ.get('REQUEST_METHOD', '-')} {path} {environ.get('SERVER_PROTOCOL', '-')}"
        )
        atoms["U"] = path
        atoms["q"] = ""
        atoms["f"] = (
            without_secrets(atoms.get("f") or "-") if atoms.get("f") not in (None, "-") else "-"
        )
        return atoms


logger_class = AccessLog
