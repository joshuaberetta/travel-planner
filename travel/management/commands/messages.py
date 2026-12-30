"""The back end's translations: collect every text into locale/<language>/,
and compile them.

    python manage.py messages            update the .po files, then compile
    python manage.py messages --check    change nothing; fail if anything is
                                         missing, out of date or not compiled

Like Django's makemessages and compilemessages, but in Python (needs Babel,
in requirements-dev.txt) instead of the gettext programs, and it also picks
up what is translated from data: country names, the season bank's starter
notes and the connector's permissions. The .mo files are committed, so
running the site needs neither. The front end's are `npm run i18n`."""

import ast
import io
import re
from datetime import UTC, datetime
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.translation.template import templatize

KEYWORDS = {
    "_": None,
    "_l": None,
    "noop": None,
    "gettext": None,
    "gettext_noop": None,
    "ngettext": (1, 2),
    "pgettext": ((1, "c"), 2),
    "pgettext_lazy": ((1, "c"), 2),
    "npgettext": ((1, "c"), 2, 3),
}
# How many plural forms, and which one a number takes.
PLURALS = {
    "fr": (2, "n > 1"),
    "es": (2, "n != 1"),
    "ar": (
        6,
        "n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 "
        ": n%100>=11 && n%100<=99 ? 4 : 5",
    ),
}
# What templatize() makes of {% translate %} and {% blocktranslate %}.
_STRING = r"""('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")"""
IN_TEMPLATE = re.compile(rf"\b(?:n?gettext|_)\(\s*u?{_STRING}(?:\s*,\s*u?{_STRING})?", re.S)
PLACEHOLDER = re.compile(r"%\(\w+\)s|%%|</?\w+|\{\{?\s*\w+\s*\}?\}")
ROOT = Path(settings.BASE_DIR)
# Always the same date, so the files only change when a translation does.
EPOCH = datetime(2026, 1, 1, tzinfo=UTC)


def books():
    """(folder of the catalogues, its texts): the app's own, and one for each
    app beside it, which keeps its words with it (travel/plug.py)."""
    yield ROOT / "locale", list(texts())
    for app in apps.get_app_configs():
        folder = Path(app.path)
        if folder.parent == ROOT and app.name != "travel":
            yield folder / "locale", list(texts_in(folder.glob("**/*.py")))


def texts():
    """(where, text or (one, many), context) for everything to translate."""
    yield from texts_in([*ROOT.glob("travel/**/*.py"), *ROOT.glob("templates/**/*.*")])
    from travel import countries
    from travel.seasons_data import STARTER

    for country in countries.ALL.values():
        yield "travel/countries.py", country.name, None
    for row in STARTER:
        for text in (row[0], row[7], row[8], *row[12].values()):
            yield "travel/seasons_data.py", text, None
    for text in settings.OAUTH2_PROVIDER["SCOPES"].values():
        yield "config/settings/base.py", text, None


def texts_in(paths):
    from babel.messages.extract import extract

    for path in sorted(paths):
        where = str(path.relative_to(ROOT))
        if "/tests/" in where or "/migrations/" in where:
            continue
        source = path.read_text(encoding="utf-8")
        if path.suffix != ".py":
            for call in IN_TEMPLATE.finditer(templatize(source, origin=where)):
                one, many = (ast.literal_eval(s) if s else None for s in call.groups())
                yield where, (one, many) if many else one, None
            continue
        for _line, text, _comments, context in extract(
            "python", io.BytesIO(source.encode()), KEYWORDS, options={"encoding": "utf-8"}
        ):
            yield where, text, context


def problem(message) -> str:
    """What is wrong with a translation, or ""."""
    strings = message.string if isinstance(message.string, tuple) else (message.string,)
    ids = message.id if isinstance(message.id, tuple) else (message.id,)
    if not all(strings):
        return "not translated"
    wanted = set(PLACEHOLDER.findall(ids[-1]))
    for string in strings:
        found = set(PLACEHOLDER.findall(string))
        # "one stay" may leave the number out; anything else must be there.
        spare = {"%(count)s", "%(stays)s", "%(more)s"} if len(strings) > 1 else set()
        if found - wanted or wanted - found - spare:
            return f"placeholders differ: {sorted(wanted ^ found)}"
        if string.startswith("\n") != ids[-1].startswith("\n"):
            return "a line break at the start differs"
    return ""


class Command(BaseCommand):
    help = "Collect and compile the back end's translations."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Change nothing, only report")

    def handle(self, *args, check=False, **options):
        try:
            from babel.messages.catalog import Catalog
            from babel.messages.mofile import write_mo
            from babel.messages.pofile import read_po, write_po
        except ImportError as exc:
            raise CommandError("Install requirements-dev.txt first: this needs Babel.") from exc
        wrong = 0
        for home, found, (code, _name) in [(*b, x) for b in books() for x in settings.LANGUAGES]:
            if code == settings.LANGUAGE_CODE:
                continue
            folder = home / code / "LC_MESSAGES"
            po, mo = folder / "django.po", folder / "django.mo"
            old = Catalog(locale=code)
            if po.exists():
                old = read_po(io.BytesIO(po.read_bytes()), locale=code)
            new = Catalog(locale=code, project="Vagemo", fuzzy=False)
            new._num_plurals, new._plural_expr = PLURALS[code]
            new.header_comment = "# Made by `python manage.py messages`; edit the msgstr lines."
            new.creation_date = new.revision_date = EPOCH
            for where, text, context in found:
                message = new.add(text, locations=[(where, None)], context=context)
                before = old.get(message.id, context=context)
                if before is not None and before.string:
                    message.string = before.string
            stale = [m for m in old if m.id and new.get(m.id, context=m.context) is None]
            bad = [(m, problem(m)) for m in new if m.id and problem(m)]
            for m, why in bad if check else ():
                self.stdout.write(f"{code}: {why}: {str(m.id)[:100]}")
            self.stdout.write(
                f"{code}: {len(new)} texts, {len(bad)} to translate or fix, {len(stale)} stale"
            )
            text, compiled = io.BytesIO(), io.BytesIO()
            write_po(text, new, width=0, sort_output=True, include_lineno=False)
            write_mo(compiled, new)
            if check:
                same = (
                    po.exists()
                    and po.read_bytes() == text.getvalue()
                    and mo.exists()
                    and mo.read_bytes() == compiled.getvalue()
                )
                if not same:
                    self.stdout.write(f"{code}: out of date; run python manage.py messages")
                wrong += len(bad) + len(stale) + (not same)
            else:
                folder.mkdir(parents=True, exist_ok=True)
                po.write_bytes(text.getvalue())
                mo.write_bytes(compiled.getvalue())
        if check and wrong:
            raise CommandError("The translations need work.")
