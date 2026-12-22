"""deploy/env.sh reads .env for the backup and restore scripts."""

import os
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ENV_SH = Path(settings.BASE_DIR) / "deploy" / "env.sh"


class LoadEnvTests(SimpleTestCase):
    def load(self, text, name="VALUE", **environ):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / ".env").write_text(text)
            result = subprocess.run(
                ["sh", "-euc", f'. "$0"; load_env {name}; printf %s "${{{name}-unset}}"', ENV_SH],
                cwd=folder,
                env={"PATH": os.environ["PATH"], **environ},
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(os.listdir(folder), [".env"])
            return result.stdout

    def test_reads_values_like_compose(self):
        for line, expected in [
            ("VALUE=plain", "plain"),
            ("VALUE=Vagemo <hello@vagemo.com>", "Vagemo <hello@vagemo.com>"),
            ("VALUE='Vagemo <hello@vagemo.com>'", "Vagemo <hello@vagemo.com>"),
            ('VALUE="two words" # note', "two words"),
            ("VALUE=7   # days", "7"),
            ("VALUE=a#b=c/+==", "a#b=c/+=="),
            ("VALUE=windows\r", "windows"),
            ("VALUE=", ""),
            ("VALUE= # nothing yet", ""),
            ("VALUE=old\nVALUE=new", "new"),
            ("# VALUE=commented\nOTHER_VALUE=x", "unset"),
        ]:
            with self.subTest(line=line):
                self.assertEqual(self.load(line + "\n"), expected)

    def test_other_lines_cannot_break_it(self):
        text = "DEFAULT_FROM_EMAIL=Vagemo <hello@vagemo.com>\nODD=a (b; c & 'd\nVALUE=fine\n"
        self.assertEqual(self.load(text), "fine")

    def test_values_are_never_run(self):
        value = "$(touch hacked)`touch hacked`; touch hacked"
        self.assertEqual(self.load(f"VALUE={value}\n"), value)

    def test_keeps_the_environment_when_env_has_no_value(self):
        self.assertEqual(self.load("OTHER=x\n", VALUE="kept"), "kept")
