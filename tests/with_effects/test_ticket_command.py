"""The sample Ticket page command through a real Python process."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

from fell.core import environment

ROOT = Path(__file__).resolve().parents[2]


class TicketCommand(unittest.TestCase):
    def test_page_ticket_and_refused_number(self):
        env = environment.git_environment(os.environ, os.devnull)
        env.update(FELL_SOURCE="sample", FELL_SAMPLE_DIR=str(ROOT / "sample"))
        for number, expected in (("5012", 0), ("05012", 3)):
            with self.subTest(number=number):
                done = subprocess.run(
                    [sys.executable, "-B", "-m", "fell.shell.app", "page", "ticket", number],
                    cwd=ROOT, env=env, capture_output=True, text=True, timeout=60, check=False,
                )
                self.assertEqual(done.returncode, expected)
                if expected == 0:
                    self.assertIn("Are names that differ only in capitals duplicates?", done.stdout)
                    self.assertEqual(done.stdout.count('<form method="post" action="/ticket/5012/answer"'), 1)
                    self.assertEqual(done.stderr, "")
                else:
                    self.assertEqual(done.stdout, "")
                    self.assertEqual(done.stderr, "usage: python3 -m fell.shell.app (serve | page now | page work | page ticket <number> | page answers)\n")
