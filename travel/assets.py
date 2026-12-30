"""The built front end (frontend/, built by Vite into frontend/dist/app).

The build writes a manifest that says which files the app's entry needs.
With VITE_DEV_SERVER set (development), pages load from Vite's dev server
instead, with hot reloading. With neither (tests), pages get no scripts.
"""

import hashlib
import json
from functools import lru_cache

from django.conf import settings
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

ENTRY = "src/app/main.tsx"


def _read(path, changed) -> tuple[dict, str]:
    try:
        raw = path.read_bytes()
    except OSError:
        return {}, "none"
    return json.loads(raw), hashlib.sha256(raw).hexdigest()[:12]


_read_once = lru_cache(maxsize=2)(_read)


def _manifest() -> tuple[dict, str]:
    """Read once in production; again after each build in development."""
    path = settings.FRONTEND_DIST / ".vite" / "manifest.json"
    changed = 0
    if settings.DEBUG:
        try:
            changed = path.stat().st_mtime_ns
        except OSError:
            changed = -1
    return _read_once(path, changed)


def version() -> str:
    """Changes with every build, so an open tab can tell it is out of date."""
    if settings.VITE_DEV_SERVER:
        return "dev"
    return _manifest()[1]


def _url(file: str) -> str:
    # Vite names files by their content, so the name can be used as it is
    # (and cached for good: see WHITENOISE_IMMUTABLE_FILE_TEST).
    return f"{settings.STATIC_URL}app/{file}"


def module(entry: str) -> str:
    """The address of another entry of the build: a script that a page names,
    and that nothing else in the app mentions."""
    if settings.VITE_DEV_SERVER:
        return f"{settings.VITE_DEV_SERVER}/{entry}"
    found = _manifest()[0].get(entry)
    return _url(found["file"]) if found else ""


def styles() -> str:
    """The stylesheet alone, for pages rendered by Django (sign-in, errors)."""
    if settings.VITE_DEV_SERVER:
        return format_html(
            '<link rel="stylesheet" href="{}/src/styles/app.css">', settings.VITE_DEV_SERVER
        )
    entry = _manifest()[0].get(ENTRY, {})
    return format_html_join(
        "", '<link rel="stylesheet" href="{}">', ((_url(c),) for c in entry.get("css", []))
    )


def scripts() -> str:
    if settings.VITE_DEV_SERVER:
        return format_html(
            '<script type="module">import R from "{0}/@react-refresh";'
            "R.injectIntoGlobalHook(window);window.$RefreshReg$=()=>{{}};"
            "window.$RefreshSig$=()=>(t)=>t;window.__vite_plugin_react_preamble_installed__=true;"
            '</script><script type="module" src="{0}/@vite/client"></script>'
            '<script type="module" src="{0}/{1}"></script>',
            settings.VITE_DEV_SERVER,
            ENTRY,
        )
    manifest = _manifest()[0]
    entry = manifest.get(ENTRY)
    if not entry:
        return ""
    preload = format_html_join(
        "",
        '<link rel="modulepreload" href="{}">',
        ((_url(manifest[name]["file"]),) for name in entry.get("imports", []) if name in manifest),
    )
    return mark_safe(
        preload + format_html('<script type="module" src="{}"></script>', _url(entry["file"]))
    )
