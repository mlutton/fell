"""Which source the reader takes: the FELL_SOURCE decision, and `read_all` with a handed-in `run_home`, its values parsed."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sample_fixtures as fx
from fell.core.picture import NOT_JSON
from fell.core.source import ALLOWED_SOURCES, HOME_READS, sample_folder, source_of
from fell.shell import sample as shell

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "sample"


class Refusing:
    """A `run_home` that fails the test if it is called."""

    def __init__(self, test):
        self.test = test

    def __call__(self, argv):
        self.test.fail(f"run_home was called with {argv!r}")


class SourceOf(unittest.TestCase):
    def test_source_of_takes_exactly_sample_or_home(self):
        self.assertEqual(source_of({"FELL_SOURCE": "sample"}), ("sample", None))
        self.assertEqual(source_of({"FELL_SOURCE": "home"}), ("home", None))

    def test_source_of_refuses_unset_and_other_values(self):
        for env in ({}, {"FELL_SOURCE": "Sample"}, {"FELL_SOURCE": " sample"}, {"FELL_SOURCE": "samples"},
                    {"FELL_SOURCE": ""}, {"FELL_SOURCE": "sample "}, {"FELL_SOURCE": "HOME"}, {"FELL_SOURCE": "sample\n"}):
            with self.subTest(env=env):
                source, problem = source_of(env)
                self.assertIsNone(source)
                self.assertIn("'sample'", problem)
                self.assertIn("'home'", problem)
                if "FELL_SOURCE" in env:
                    self.assertIn(repr(env["FELL_SOURCE"]), problem)
                else:
                    self.assertIn("not set", problem)

    def test_the_allowed_sources_are_the_two_named(self):
        self.assertEqual(set(ALLOWED_SOURCES), {"sample", "home"})

    def test_sample_folder_defaults_to_sample_and_follows_the_setting(self):
        self.assertEqual(sample_folder({}), "sample")
        self.assertEqual(sample_folder({"FELL_SAMPLE_DIR": ""}), "sample")
        self.assertEqual(sample_folder({"FELL_SAMPLE_DIR": "other"}), "other")


class ReadAll(unittest.TestCase):
    def env(self, **more):
        return {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE), **more}

    def test_sample_source_never_calls_home(self):
        reads = shell.read_all(self.env(), Refusing(self), "2031-03-05T12:00:00Z")
        manifest = json.loads((SAMPLE / "reads.json").read_text(encoding="utf-8"))
        self.assertEqual(len(reads), len(manifest["reads"]))
        for read, entry in zip(reads, manifest["reads"]):
            self.assertEqual(read[:3], (entry["feed"], entry["at"], entry["exit"]))
            if entry["file"] is None:
                self.assertIsNone(read[3])
            else:
                self.assertEqual(read[3], json.loads((SAMPLE / entry["file"]).read_text(encoding="utf-8")))

    def test_sample_source_ignores_now(self):
        first = shell.read_all(self.env(), Refusing(self), "2031-03-05T12:00:00Z")
        second = shell.read_all(self.env(), Refusing(self), "2099-01-01T00:00:00Z")
        self.assertEqual(first, second)

    def test_home_source_calls_two_commands(self):
        calls = []

        def run_home(argv):
            calls.append(argv)
            return (0, "{}")

        reads = shell.read_all({"FELL_SOURCE": "home"}, run_home, "2031-03-05T12:00:00Z")
        self.assertEqual(len(calls), 2)
        self.assertIn("work-status", calls[0])
        self.assertIn("plan-view", calls[1])
        self.assertTrue(all(isinstance(argv, tuple) for argv in calls))
        self.assertEqual(calls, [argv for _, argv in HOME_READS])
        self.assertEqual(reads, [("work-status-both", "2031-03-05T12:00:00Z", 0, {}), ("plan-view", "2031-03-05T12:00:00Z", 0, {})])

    def test_home_source_parses_the_text_and_marks_text_that_does_not_parse(self):
        texts = {"work-status": '{"a": [1, 2]}', "plan-view": "not json"}
        reads = shell.read_all({"FELL_SOURCE": "home"}, lambda argv: (0, texts[argv[0]]), fx.NOW)
        self.assertEqual([read[3] for read in reads], [{"a": [1, 2]}, NOT_JSON])

    def test_home_source_gives_none_for_no_text_and_not_json_for_an_empty_string(self):
        reads = shell.read_all({"FELL_SOURCE": "home"}, lambda argv: (1, None), fx.NOW)
        self.assertEqual([read[3] for read in reads], [None, None])
        reads = shell.read_all({"FELL_SOURCE": "home"}, lambda argv: (0, ""), fx.NOW)
        self.assertEqual([read[3] for read in reads], [NOT_JSON, NOT_JSON])

    def test_home_source_treats_a_duplicate_key_and_nan_as_not_json(self):
        for text in ('{"a": 1, "a": 2}', '{"a": NaN}'):
            with self.subTest(text=text):
                reads = shell.read_all({"FELL_SOURCE": "home"}, lambda argv: (0, text), fx.NOW)
                self.assertEqual([read[3] for read in reads], [NOT_JSON, NOT_JSON])

    def test_home_source_never_raises_on_deeply_nested_text(self):
        """A parser may refuse the depth (`NOT_JSON`) or, on a newer Python, read it; either way no exception.

        The result is not compared or printed as a whole: a deep value breaks the test runner's own diff.
        """
        text = "[" * 100000 + "]" * 100000
        reads = shell.read_all({"FELL_SOURCE": "home"}, lambda argv: (0, text), fx.NOW)
        for read in reads:
            self.assertTrue(read[3] is NOT_JSON or isinstance(read[3], list))

    def test_home_source_keeps_a_failed_exit(self):
        reads = shell.read_all({"FELL_SOURCE": "home"}, lambda argv: (1, ""), "2031-03-05T12:00:00Z")
        self.assertEqual([read[2] for read in reads], [1, 1])

    def test_an_unset_or_wrong_source_refuses_and_calls_nothing(self):
        for env in ({}, {"FELL_SOURCE": "Sample"}, {"FELL_SOURCE": "samples"}, {"FELL_SOURCE": ""}):
            with self.subTest(env=env):
                with self.assertRaises(shell.SourceRefused):
                    shell.read_all(env, Refusing(self), "2031-03-05T12:00:00Z")

    def test_sample_source_with_the_real_run_command_starts_no_process(self):
        with mock.patch.object(shell.subprocess, "run", side_effect=AssertionError("a process was started")) as run:
            reads = shell.read_all(self.env(), shell.run_command, "2031-03-05T12:00:00Z")
        self.assertEqual(run.call_count, 0)
        self.assertEqual(len(reads), 5)

    def test_home_source_with_the_real_run_command_calls_it_once_per_command(self):
        done = mock.Mock(returncode=0, stdout="{}")
        with mock.patch.object(shell.subprocess, "run", return_value=done) as run:
            shell.read_all({"FELL_SOURCE": "home"}, shell.run_command, "2031-03-05T12:00:00Z")
        self.assertEqual(run.call_count, 2)

    def test_run_command_returns_exit_1_when_the_command_cannot_start(self):
        with mock.patch.object(shell.subprocess, "run", side_effect=FileNotFoundError("none")):
            self.assertEqual(shell.run_command(("work-status",)), (1, None))

    def test_run_command_passes_no_folder_and_no_environment_by_default(self):
        done = mock.Mock(returncode=0, stdout="x")
        with mock.patch.object(shell.subprocess, "run", return_value=done) as run:
            self.assertEqual(shell.run_command(("work-status",)), (0, "x"))
        self.assertIsNone(run.call_args.kwargs["cwd"])
        self.assertIsNone(run.call_args.kwargs["env"])

    def test_run_command_passes_the_folder_and_the_environment_it_is_given(self):
        done = mock.Mock(returncode=0, stdout="x")
        with mock.patch.object(shell.subprocess, "run", return_value=done) as run:
            shell.run_command(("work-status",), cwd="a-folder", env={"K": "v"})
        self.assertEqual(run.call_args.kwargs["cwd"], "a-folder")
        self.assertEqual(run.call_args.kwargs["env"], {"K": "v"})

    def test_only_the_shells_real_run_command_starts_a_process(self):
        found = []
        for path in sorted((ROOT / "fell").rglob("*.py")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "subpro" + "cess" in line:
                    found.append((str(path.relative_to(ROOT)), number))
        self.assertTrue(found)
        self.assertEqual({name for name, _ in found}, {"fell/shell/sample.py"}, found)

    def test_a_manifest_file_name_that_leaves_the_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "sample"
            shutil.copytree(SAMPLE, folder)
            manifest = json.loads((folder / "reads.json").read_text(encoding="utf-8"))
            manifest["reads"][0]["file"] = "../reads.json"
            (folder / "reads.json").write_text(json.dumps(manifest), encoding="utf-8")
            (Path(scratch) / "reads.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(shell.Unreadable):
                shell.read_all({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(folder)}, Refusing(self), fx.NOW)

    def test_a_manifest_file_that_is_a_link_is_unreadable(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "sample"
            shutil.copytree(SAMPLE, folder)
            target = Path(scratch) / "outside.json"
            shutil.copy(folder / "plan-view.json", target)
            (folder / "plan-view.json").unlink()
            (folder / "plan-view.json").symlink_to(target)
            with self.assertRaises(shell.Unreadable) as caught:
                shell.read_all({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(folder)}, Refusing(self), fx.NOW)
            self.assertEqual(str(caught.exception), "plan-view.json: not a regular file")

    def test_a_listed_file_that_is_a_link_but_not_a_kind_file_keeps_its_line(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "sample"
            shutil.copytree(SAMPLE, folder)
            shutil.copy(folder / "plan-view.json", folder / "extra.json")
            (folder / "extra.json").unlink()
            (folder / "extra.json").symlink_to(folder / "plan-view.json")
            manifest = json.loads((folder / "reads.json").read_text(encoding="utf-8"))
            manifest["reads"][1]["file"] = "extra.json"
            (folder / "reads.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(shell.Unreadable) as caught:
                shell.read_all({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(folder)}, Refusing(self), fx.NOW)
            self.assertEqual(str(caught.exception), "extra.json: not a regular file")

    def test_a_listed_file_that_is_not_in_the_folder_is_unreadable(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "sample"
            shutil.copytree(SAMPLE, folder)
            manifest = json.loads((folder / "reads.json").read_text(encoding="utf-8"))
            manifest["reads"][1]["file"] = "absent.json"
            (folder / "reads.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(shell.Unreadable) as caught:
                shell.read_all({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(folder)}, Refusing(self), fx.NOW)
            self.assertEqual(str(caught.exception), f"absent.json: missing from {folder}")

    def test_a_file_over_the_size_limit_or_a_missing_kind_file_is_unreadable_for_read_all_too(self):
        for name in ("plan-view.json", "work-status-spend.json"):
            with self.subTest(name=name, case="oversize"):
                with tempfile.TemporaryDirectory() as scratch:
                    folder = Path(scratch) / "sample"
                    shutil.copytree(SAMPLE, folder)
                    (folder / name).write_text(" " * (shell.MAX_FILE_BYTES + 1), encoding="utf-8")
                    with self.assertRaises(shell.Unreadable) as caught:
                        shell.read_all({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(folder)}, Refusing(self), fx.NOW)
                    self.assertIn(name, str(caught.exception))
            with self.subTest(name=name, case="missing"):
                with tempfile.TemporaryDirectory() as scratch:
                    folder = Path(scratch) / "sample"
                    shutil.copytree(SAMPLE, folder)
                    (folder / name).unlink()
                    with self.assertRaises(shell.Unreadable) as caught:
                        shell.read_all({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(folder)}, Refusing(self), fx.NOW)
                    self.assertEqual(str(caught.exception), f"{name}: missing from {folder}")

    def test_a_kind_file_that_is_a_folder_is_not_a_regular_file(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "sample"
            shutil.copytree(SAMPLE, folder)
            (folder / "plan-view.json").unlink()
            (folder / "plan-view.json").mkdir()
            with self.assertRaises(shell.Unreadable) as caught:
                shell.read_all({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(folder)}, Refusing(self), fx.NOW)
            self.assertEqual(str(caught.exception), "plan-view.json: not a regular file")

    def test_a_bad_manifest_is_unreadable(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch) / "sample"
            shutil.copytree(SAMPLE, folder)
            (folder / "reads.json").write_text('{"version": 2}', encoding="utf-8")
            with self.assertRaises(shell.Unreadable):
                shell.read_all({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(folder)}, Refusing(self), fx.NOW)


if __name__ == "__main__":
    unittest.main()
