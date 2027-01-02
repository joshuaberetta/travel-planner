"""deploy/trim-logs.sh: 14 days of logs, Vagemo's own and nobody else's."""

import os
import subprocess
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = Path(settings.BASE_DIR) / "deploy" / "trim-logs.sh"


class TrimLogsTests(SimpleTestCase):
    def run_it(self, log_path):
        """With a docker and a logrotate that only say what they were asked."""
        with tempfile.TemporaryDirectory() as folder:
            for name, body in (
                ("docker", f"case $1 in compose) echo abc;; *) echo '{log_path}';; esac"),
                ("logrotate", 'cat "$3"'),
            ):
                tool = Path(folder) / name
                tool.write_text(f"#!/bin/sh\n{body}\n")
                tool.chmod(0o755)
            return subprocess.run(
                [SCRIPT],
                env={"PATH": f"{folder}:{os.environ['PATH']}", "STATE": f"{folder}/state"},
                capture_output=True,
                text=True,
            )

    def test_fourteen_days_of_its_own_logs(self):
        done = self.run_it("/containers/abc/abc-json.log")
        self.assertEqual(done.returncode, 0, done.stderr)
        rules = done.stdout.split()
        self.assertEqual(
            rules[: rules.index("{")], ["/var/log/travel-*.log", '"/containers/abc/abc-json.log"']
        )
        # Today's, and 13 days put aside; a quiet log's old days go too.
        for rule in ("daily", "rotate 13", "maxage 13", "ifempty", "copytruncate"):
            self.assertIn(f"  {rule}\n", done.stdout)

    def test_it_says_when_a_log_cannot_be_trimmed(self):
        done = self.run_it("")
        self.assertEqual(done.returncode, 1)
        self.assertIn("nothing trims it", done.stderr)
        self.assertIn("/var/log/travel-*.log", done.stdout)
