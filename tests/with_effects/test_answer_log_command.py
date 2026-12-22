"""The Answers page command reads a Home log and refuses a FIFO without blocking."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fell.core import environment

ROOT = Path(__file__).resolve().parents[2]


class AnswerLogCommand(unittest.TestCase):
    def test_home_page_with_a_regular_log_and_a_fifo(self):
        with tempfile.TemporaryDirectory() as checkout, tempfile.TemporaryDirectory() as folder:
            env = environment.git_environment(os.environ, os.devnull)
            env.update(FELL_SOURCE="home", FELL_HOME_CHECKOUT=checkout, FELL_STATE_DIR=folder)
            log = Path(folder) / "answers.log"
            log.write_text(
                "2031-03-04T16:20:00Z\t5012\thttps://github.com/sample-org/sample-home/issues/5012#issuecomment-5001\tvia: fell\n"
                "2031-03-05T08:05:00Z\t5017\thttps://github.com/sample-org/sample-home/issues/5017#issuecomment-5002\tvia: command line\n",
                encoding="utf-8",
            )
            for kind, words in (("regular", ("Ticket 5012", "Ticket 5017", "2 new lines")),
                                ("fifo", ('class="read failed"', "not a regular file"))):
                with self.subTest(kind=kind):
                    if kind == "fifo":
                        log.unlink()
                        os.mkfifo(log)
                    result = subprocess.run(
                        [sys.executable, "-B", "-m", "fell.shell.app", "page", "answers"],
                        cwd=ROOT, env=env, capture_output=True, text=True, timeout=10, check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr, "")
                    for word in words:
                        self.assertIn(word, result.stdout)
