"""`refused_effect` in `checks/run_tests.py`, by value: one test per row of its table.

The decision is made from an audit event's name and the runner's phase alone. Red on the base: the
file under test, `checks/run_tests.py`, does not exist there, so this file cannot load.

| Input | Answer |
|---|---|
| an event of the refused list, phase `by value` | refuse |
| the same event, phase `with effects` | pass |
| the same event, no phase | pass |
| an event not in the list, phase `by value` | pass |
| an event name that is not text, phase `by value` | refuse (fails closed) |
| an event whose name only contains a refused one | pass |

The row "an effect while no test is running" is the shell's: the hook names `(outside a test)`
when it formats the line, and `test_the_check_command.py` runs it through the command line.
"""

import importlib.util
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[2] / "checks" / "run_tests.py"
spec = importlib.util.spec_from_file_location("run_tests_under_test", RUNNER)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

BY_VALUE = "by value"
WITH_EFFECTS = "with effects"

REFUSED_EVENTS = (
    "subprocess.Popen", "_posixsubprocess.fork_exec", "os.system", "os.exec", "os.posix_spawn",
    "os.spawn", "os.fork", "os.forkpty", "os.kill", "os.killpg", "signal.pthread_kill",
    "ctypes.dlopen", "ctypes.call_function", "sys.remote_exec",
    "socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
    "socket.gethostbyaddr", "socket.getnameinfo", "socket.getservbyname", "socket.getservbyport",
    "_thread.start_new_thread", "_thread.start_joinable_thread",
    "time.sleep", "webbrowser.open",
)
HARMLESS_EVENTS = ("import", "open", "compile", "exec", "os.listdir", "os.mkdir", "tempfile.mkdtemp", "os.scandir")


class RefusedEffect(unittest.TestCase):
    def test_every_refused_event_is_refused_in_the_by_value_phase(self):
        for event in REFUSED_EVENTS:
            with self.subTest(event=event):
                reason = runner.refused_effect(event, BY_VALUE)
                self.assertIsNotNone(reason)
                self.assertIn(event, reason)

    def test_the_refusal_names_the_fix(self):
        self.assertIn("goes in tests/with_effects/", runner.refused_effect("subprocess.Popen", BY_VALUE))

    def test_the_same_events_pass_in_the_effects_phase(self):
        for event in REFUSED_EVENTS:
            with self.subTest(event=event):
                self.assertIsNone(runner.refused_effect(event, WITH_EFFECTS))

    def test_the_same_events_pass_with_no_phase(self):
        for event in REFUSED_EVENTS:
            with self.subTest(event=event):
                self.assertIsNone(runner.refused_effect(event, None))

    def test_an_event_that_is_not_listed_passes_in_the_by_value_phase(self):
        for event in HARMLESS_EVENTS:
            with self.subTest(event=event):
                self.assertIsNone(runner.refused_effect(event, BY_VALUE))

    def test_an_event_name_that_is_not_text_is_refused(self):
        for event in (None, 5, b"subprocess.Popen", ("subprocess.Popen",)):
            with self.subTest(event=event):
                self.assertIsNotNone(runner.refused_effect(event, BY_VALUE))

    def test_an_event_name_that_is_not_text_passes_outside_the_by_value_phase(self):
        self.assertIsNone(runner.refused_effect(None, WITH_EFFECTS))
        self.assertIsNone(runner.refused_effect(None, None))

    def test_a_name_that_only_contains_a_refused_one_passes(self):
        for event in ("subprocess.Popen2", "mysocket.bind", "xsubprocess.Popen", "socket.bind.more", "time.sleeper"):
            with self.subTest(event=event):
                self.assertIsNone(runner.refused_effect(event, BY_VALUE))

    def test_the_list_holds_exactly_the_events_of_the_table(self):
        self.assertEqual(set(REFUSED_EVENTS), set(runner.REFUSED))


if __name__ == "__main__":
    unittest.main()
