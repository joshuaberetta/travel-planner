"""The street map's squares and letters, fetched from OpenFreeMap for the page
that asks (frontend/src/app/lib/streets.ts), so a visitor's browser talks to
nobody but this site: the map's makers see this server and a square, never who
looked. Behind the gate the web server does this by itself
(deploy/gate/Caddyfile) and nothing reaches here; without it, this does.

What has been fetched is kept on disk for a while: people look at the same few
towns again and again. If the map's server doesn't answer, it is left alone
for half a minute, so that slow answers never tie up the app.
"""

import gzip
import logging
import os
import random
import tempfile
import time
from pathlib import Path

import requests
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_safe

log = logging.getLogger(__name__)

SOURCE = "https://tiles.openfreemap.org"
KEEP = 14 * 24 * 3600  # seconds; the map itself is renewed about weekly
MOST = 200 * 1024 * 1024  # bytes on disk, all files together
LARGEST = 8 * 1024 * 1024
REST = 30  # seconds without asking after a failure


def _folder() -> Path:
    return Path(tempfile.gettempdir()) / "vagemo-map-tiles"


def _tidy(folder: Path):
    """Drop the oldest once there is too much."""
    files = []
    for path in folder.glob("*.gz"):
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        files.append((stat.st_mtime, stat.st_size, path))
    total = sum(size for _, size, _ in files)
    if total <= MOST:
        return
    for _, size, path in sorted(files):
        path.unlink(missing_ok=True)
        total -= size
        if total <= MOST * 0.8:
            return


def _resting(folder: Path) -> bool:
    try:
        return time.time() - (folder / "down").stat().st_mtime < REST
    except FileNotFoundError:
        return False


def _fetch(path: str) -> bytes | None:
    """One file, gzipped; None when it can't be had. Says nothing about who asked."""
    folder = _folder()
    folder.mkdir(exist_ok=True)
    kept = folder / f"{path.replace('/', '_')}.gz"
    try:
        if time.time() - kept.stat().st_mtime < KEEP:
            return kept.read_bytes()
    except FileNotFoundError:
        pass
    if _resting(folder):
        return None
    try:
        reply = requests.get(
            f"{SOURCE}/{path}", timeout=(2, 5), headers={"User-Agent": "street-map/1.0"}
        )
    except requests.RequestException as exc:
        log.warning("Street map: %s", type(exc).__name__)
        (folder / "down").touch()
        return None
    if reply.status_code >= 500 or reply.status_code == 429:
        log.warning("Street map: HTTP %s", reply.status_code)
        (folder / "down").touch()
        return None
    if reply.status_code != 200 or len(reply.content) > LARGEST:
        return None
    data = gzip.compress(reply.content, 5)
    handle, name = tempfile.mkstemp(dir=folder)
    with os.fdopen(handle, "wb") as file:
        file.write(data)
    os.replace(name, kept)  # whole or not at all: the other worker may be reading
    if random.random() < 0.05:
        _tidy(folder)
    return data


def _send(request, path: str) -> HttpResponse:
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise Http404  # for this site's own maps
    data = _fetch(path)
    if data is None:
        return HttpResponse(status=404, headers={"Cache-Control": "no-store"})
    return HttpResponse(
        data,
        content_type="application/x-protobuf",
        headers={"Content-Encoding": "gzip", "Cache-Control": "public, max-age=604800"},
    )


@require_safe
def tile(request, z: int, x: int, y: int):
    if z > 14 or x >= 2**z or y >= 2**z:
        raise Http404
    return _send(request, f"planet/latest/{z}/{x}/{y}.pbf")


@require_safe
def letters(request, font: str, start: int, end: int):
    if font not in ("Noto Sans Regular", "Noto Sans Bold", "Noto Sans Italic"):
        raise Http404
    if start % 256 or end != start + 255 or end > 65535:
        raise Http404
    return _send(request, f"fonts/{font}/{start}-{end}.pbf")
