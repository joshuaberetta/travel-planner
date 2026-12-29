"""Work that goes on after the page has come back: answers and research, each
in a thread of the server process that took the request. Not a queue: when
that process goes (a deploy, a worker recycled), its work is lost.

So each run says which process does it. While a process has work it writes
down every few seconds that it is there, and `gone` tells whether another
one still is. Work of a process that has gone can then be given up at once,
and nobody else's with it.
"""

import logging
import os
import socket
import threading
import time
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from django.db import connection
from django.utils import timezone

log = logging.getLogger(__name__)

BEAT = 10  # seconds between two signs of life
SILENT = timedelta(seconds=40)  # no sign for this long: gone
WAIT = 180  # seconds a process that is being recycled waits for its work

_lock = threading.Lock()
_active: set = set()
_quiet = threading.Event()  # set when nothing is left to do


def _started(pid) -> str:
    """When a process of this machine began, "" if there is none. With the
    id it names one process: ids are used again."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return ""
    return stat.rsplit(")", 1)[-1].split()[19]


def me() -> str:
    """This process: host (one container), id and start."""
    pid = os.getpid()
    return f"{socket.gethostname()[:60]}:{pid}:{_started(pid)}"


def gone(key: str) -> bool:
    """Whether that process is known to be gone. False when that can't be told."""
    from .models import Worker

    if not key:
        return False
    host, pid, started = key.rsplit(":", 2)
    if started and host == socket.gethostname()[:60]:
        return _started(pid) != started
    # Another container: all there is to go by is its last sign of life.
    seen = Worker.objects.filter(key=key).values_list("seen", flat=True).first()
    return seen is not None and seen < timezone.now() - SILENT


def _sign() -> None:
    from .models import Worker

    now = timezone.now()
    Worker.objects.update_or_create(key=me(), defaults={"seen": now})
    Worker.objects.filter(seen__lt=now - timedelta(days=1)).delete()


def _beat() -> None:
    try:
        while not _quiet.wait(BEAT):
            try:
                _sign()
            except Exception:  # noqa: BLE001 - a blip: the next one is in a moment
                log.warning("couldn't write a sign of life", exc_info=True)
    finally:
        connection.close()


def _begin(token) -> None:
    _sign()
    with _lock:
        first = not _active
        _active.add(token)
        if first:
            _quiet.clear()
            threading.Thread(target=_beat, name="jobs-beat", daemon=True).start()


def _end(token) -> None:
    with _lock:
        _active.discard(token)
        if not _active:
            _quiet.set()


@contextmanager
def working():
    """For a command that researches in its own process."""
    token = object()
    _begin(token)
    try:
        yield
    finally:
        _end(token)


def launch(name: str, work) -> None:
    """Do `work()` in the background, so the page comes back at once and polls."""
    token = object()
    _begin(token)

    def run():
        try:
            work()
        except Exception:
            log.exception("background work %s failed", name)
        finally:
            connection.close()
            _end(token)

    threading.Thread(target=run, name=name, daemon=True).start()


def wait(notify, limit: int = WAIT) -> None:
    """Let this process's work finish before it goes, calling `notify` so its
    parent knows it isn't stuck (config/gunicorn.py)."""
    until = time.monotonic() + limit
    while _active and time.monotonic() < until:
        notify()
        time.sleep(0.5)
