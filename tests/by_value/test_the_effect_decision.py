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


OK_ENTRIES = [
    ("tests/by_value", "dir"), ("tests/with_effects", "dir"),
    ("tests/by_value/test_a.py", "file"), ("tests/with_effects/test_b.py", "file"),
    ("tests/by_value/sample_fixtures.py", "file"), ("tests/by_value/core_check_data.json", "file"),
    ("tests/by_value/__pycache__", "dir"), ("tests/by_value/__pycache__/test_a.cpython-314.pyc", "file"),
    ("tests/helper.py", "file"),
]


class LayoutProblems(unittest.TestCase):
    """`layout_problems`: one row per form of path under `tests/`. Red on the base: no such function."""

    def problems(self, *extra):
        return runner.layout_problems(OK_ENTRIES + list(extra))

    def test_the_two_folders_their_tests_modules_data_and_caches_are_fine(self):
        self.assertEqual(runner.layout_problems(OK_ENTRIES), [])

    def test_a_subfolder_of_a_test_folder_is_a_problem(self):
        self.assertEqual(len(self.problems(("tests/by_value/sub", "dir"))), 1)
        self.assertEqual(len(self.problems(("tests/with_effects/sub", "dir"))), 1)

    def test_what_is_inside_a_problem_folder_is_not_reported_again(self):
        found = self.problems(("tests/by_value/sub", "dir"), ("tests/by_value/sub/test_deep.py", "file"),
                              ("tests/by_value/sub/__init__.py", "file"))
        self.assertEqual(len(found), 1)
        self.assertIn("tests/by_value/sub is not loaded", found[0])

    def test_a_link_in_a_test_folder_is_a_problem_whatever_it_points_at(self):
        self.assertEqual(len(self.problems(("tests/by_value/linked", "link"))), 1)
        self.assertEqual(len(self.problems(("tests/with_effects/linked", "link"))), 1)

    def test_a_link_in_place_of_a_test_folder_is_a_problem(self):
        found = runner.layout_problems([("tests/by_value", "link"), ("tests/with_effects", "dir")])
        self.assertEqual(len(found), 1)

    def test_a_folder_under_tests_other_than_the_two_is_a_problem(self):
        self.assertEqual(len(self.problems(("tests/third", "dir"))), 1)

    def test_an_init_file_in_a_test_folder_or_under_tests_is_a_problem(self):
        self.assertEqual(len(self.problems(("tests/by_value/__init__.py", "file"))), 1)
        self.assertEqual(len(self.problems(("tests/__init__.py", "file"))), 1)

    def test_a_test_name_that_is_not_test_underscore_is_a_problem_in_either_folder(self):
        for path in ("tests/by_value/testshort.py", "tests/with_effects/testshort.py", "tests/by_value/test.py"):
            with self.subTest(path=path):
                self.assertEqual(len(self.problems((path, "file"))), 1)

    def test_a_test_file_directly_under_tests_is_a_problem(self):
        self.assertEqual(len(self.problems(("tests/test_top.py", "file"))), 1)

    def test_only_compiled_files_may_be_inside_a_cache_folder(self):
        for path in ("tests/by_value/__pycache__/__init__.py", "tests/by_value/__pycache__/test_x.py",
                     "tests/with_effects/__pycache__/helper.py"):
            with self.subTest(path=path):
                self.assertEqual(len(self.problems((path, "file"))), 1)
        self.assertEqual(len(self.problems(("tests/by_value/__pycache__/sub", "dir"))), 1)
        self.assertEqual(len(self.problems(("tests/by_value/__pycache__/x.pyc", "link"))), 1)

    def test_a_cache_folder_that_is_a_link_or_a_file_is_a_problem(self):
        self.assertEqual(len(self.problems(("tests/with_effects/__pycache__", "link"))), 1)
        self.assertEqual(len(self.problems(("tests/with_effects/__pycache__", "file"))), 1)

    def test_a_module_of_one_name_in_both_folders_is_a_problem_test_file_or_helper(self):
        for name in ("test_same.py", "helper.py"):
            with self.subTest(name=name):
                found = self.problems((f"tests/by_value/{name}", "file"), (f"tests/with_effects/{name}", "file"))
                self.assertEqual(len(found), 1)
                self.assertIn(f"{name} is in both folders", found[0])

    def test_a_problem_names_its_path_and_the_fix(self):
        found = self.problems(("tests/third", "dir"))[0]
        self.assertTrue(found.startswith("tests/third is not loaded"))
        self.assertIn("tests/by_value/test_*.py", found)


class CpuUsed(unittest.TestCase):
    """`cpu_used`: the process's CPU seconds plus its waited-for children's, each over the stretch.
    Red on the base: `cpu_used` does not exist there."""

    def test_the_process_alone(self):
        self.assertEqual(runner.cpu_used(1.0, 2.0, 0.0, 0.0), 1.0)

    def test_the_children_term_counts(self):
        self.assertEqual(runner.cpu_used(1.0, 2.0, 0.0, 3.5), 4.5)

    def test_children_are_the_change_over_the_stretch_not_the_total(self):
        self.assertEqual(runner.cpu_used(1.0, 2.0, 10.0, 11.5), 2.5)

    def test_no_work_costs_nothing(self):
        self.assertEqual(runner.cpu_used(5.0, 5.0, 2.0, 2.0), 0.0)


class TheLimits(unittest.TestCase):
    """The runner's limits are 3.0 CPU seconds by value and 30.0 with effects. A test pins them so that a
    loosened limit cannot pass unseen. Red on the base: `LIMITS` does not exist there."""

    def test_the_limits_are_three_and_thirty_cpu_seconds(self):
        self.assertEqual(runner.LIMITS, {"tests/by_value": 3.0, "tests/with_effects": 30.0})


class SlowFiles(unittest.TestCase):
    """`slow_files`: the lines for a file over its folder's limit, in a folder with no limit, or with no
    timing. Red on the base: `slow_files` does not exist there."""

    LIMITS = {"tests/by_value": 3.0, "tests/with_effects": 30.0}

    def test_a_file_exactly_at_its_limit_passes(self):
        self.assertEqual(runner.slow_files({"tests/by_value/test_a.py": 3.0, "tests/with_effects/test_b.py": 30.0}, self.LIMITS), [])

    def test_a_file_a_hundredth_over_fails_with_its_path_time_and_limit(self):
        self.assertEqual(
            runner.slow_files({"tests/by_value/test_a.py": 3.01}, self.LIMITS),
            ["slow: tests/by_value/test_a.py took 3.01 s, the limit is 3.0 s: make it effect-free and quicker, "
             "or (by-value only) move it to tests/with_effects/"],
        )

    def test_the_same_time_fails_by_value_and_passes_with_effects(self):
        self.assertEqual(len(runner.slow_files({"tests/by_value/test_a.py": 3.5}, self.LIMITS)), 1)
        self.assertEqual(runner.slow_files({"tests/with_effects/test_a.py": 3.5}, self.LIMITS), [])

    def test_an_effects_file_over_thirty_seconds_fails(self):
        found = runner.slow_files({"tests/with_effects/test_a.py": 30.5}, self.LIMITS)
        self.assertEqual(len(found), 1)
        self.assertIn("took 30.50 s, the limit is 30.0 s", found[0])

    def test_a_file_in_neither_folder_fails(self):
        found = runner.slow_files({"tests/third/test_a.py": 0.1}, self.LIMITS)
        self.assertEqual(found, ["slow: tests/third/test_a.py is in no test folder with a limit"])

    def test_a_file_with_no_timing_fails(self):
        found = runner.slow_files({"tests/by_value/test_a.py": None}, self.LIMITS)
        self.assertEqual(found, ["slow: tests/by_value/test_a.py has no timing"])

    def test_every_slow_file_is_named_in_path_order(self):
        found = runner.slow_files({"tests/by_value/test_b.py": 4.0, "tests/by_value/test_a.py": 5.0}, self.LIMITS)
        self.assertEqual([line.split()[1] for line in found], ["tests/by_value/test_a.py", "tests/by_value/test_b.py"])


if __name__ == "__main__":
    unittest.main()
