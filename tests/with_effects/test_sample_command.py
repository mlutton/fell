"""The command `python3 -m fell.shell.sample`, run as a real process: exit codes, lines and the refusal of bad folders."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fell.core import environment
from fell.shell import sample as shell

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "sample"


def run(args, extra_env=None, drop=("FELL_SOURCE", "FELL_SAMPLE_DIR")):
    """(exit code, standard output, standard error) of the command with a built environment."""
    env = environment.git_environment(os.environ, os.devnull)
    for name in drop:
        env.pop(name, None)
    env.update(extra_env or {})
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(
        [sys.executable, "-m", "fell.shell.sample", *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60, check=False
    )
    return done.returncode, done.stdout, done.stderr


class Folder(unittest.TestCase):
    """A scratch copy of the sample folder, changed by a test."""

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.folder = Path(self.scratch.name) / "sample"
        shutil.copytree(SAMPLE, self.folder)

    def load(self, name):
        return json.loads((self.folder / name).read_text(encoding="utf-8"))

    def save(self, name, value):
        (self.folder / name).write_text(json.dumps(value, indent=2), encoding="utf-8")


class Check(Folder):
    def test_the_real_sample_is_ok(self):
        code, out, err = run(["check", "sample"])
        self.assertEqual((code, err), (0, ""))
        manifest = json.loads((SAMPLE / "reads.json").read_text(encoding="utf-8"))
        self.assertEqual(out.splitlines()[-1], f"sample ok: {len(manifest['reads'])} reads, 0 problems")

    def test_check_takes_the_folder_from_the_setting_when_none_is_given(self):
        code, out, _ = run(["check"], {"FELL_SAMPLE_DIR": str(self.folder)})
        self.assertEqual(code, 0)
        self.assertTrue(out.splitlines()[-1].startswith("sample ok: "))

    def test_a_missing_key_exits_1_and_names_the_file_and_path(self):
        value = self.load("work-status-both.json")
        del value["needs"][0]["since"]
        self.save("work-status-both.json", value)
        code, out, err = run(["check", str(self.folder)])
        self.assertEqual((code, err), (1, ""))
        lines = out.splitlines()
        self.assertTrue(any(line.startswith("work-status-both.json: needs[0].since: missing key") for line in lines), lines)
        self.assertEqual(lines[-1], "sample refused: 1 problems")

    def test_a_file_of_100001_bytes_exits_2_with_one_line_on_standard_error(self):
        path = self.folder / "plan-view.json"
        value = self.load("plan-view.json")
        value["period"]["goals"][0]["title"] = "x" * 100001
        self.save("plan-view.json", value)
        self.assertGreater(path.stat().st_size, 100001)
        code, out, err = run(["check", str(self.folder)])
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("plan-view.json", err)
        self.assertIn("over 100000 bytes", err)

    def test_a_file_of_exactly_100000_bytes_is_read(self):
        (self.folder / "plan-view.json").write_bytes(b" " * 99999 + b"{")
        code, _, err = run(["check", str(self.folder)])
        self.assertEqual(code, 2)  # read, then refused as bad JSON, not as too large
        self.assertNotIn("over 100000", err)

    def test_a_missing_folder_exits_2(self):
        code, out, err = run(["check", str(self.folder / "nowhere")])
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)

    def test_a_key_that_cannot_be_printed_is_shown_escaped_and_exits_1(self):
        value = self.load("work-status-spend.json")
        value["\ud800"] = 1
        self.save("work-status-spend.json", value)
        code, out, err = run(["check", str(self.folder)])
        self.assertEqual((code, err), (1, ""))
        self.assertIn("work-status-spend.json: \\ud800: extra key", out)
        self.assertEqual(out.splitlines()[-1], "sample refused: 1 problems")

    def test_a_key_is_shown_escaped_on_every_kind_of_stream(self):
        keys = {"ascii": "plain", "bmp": "\u65e5", "latin1": "\u00e9", "astral": "\U0001f331", "surrogate": "\ud800"}
        for encoding in ("utf-8", "ascii", "latin-1", "cp437"):
            for kind, key in keys.items():
                with self.subTest(encoding=encoding, kind=kind):
                    value = json.loads((SAMPLE / "work-status-spend.json").read_text(encoding="utf-8"))
                    value[key] = 1
                    self.save("work-status-spend.json", value)
                    out = io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors="strict")
                    err = io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors="strict")
                    code = shell.main(["check", str(self.folder)], {}, out, err)
                    out.flush()
                    text = out.buffer.getvalue().decode(encoding)
                    self.assertEqual(code, 1)
                    self.assertIn("extra key", text)
                    self.assertEqual(text.splitlines()[-1], "sample refused: 1 problems")
                    if kind == "bmp" and encoding in ("ascii", "latin-1", "cp437"):
                        self.assertIn("\\u65e5: extra key", text)
                    if kind == "astral" and encoding in ("ascii", "latin-1", "cp437"):
                        self.assertIn("\\U0001f331: extra key", text)

    def test_a_control_character_in_a_key_cannot_split_or_steer_a_problem_line(self):
        value = self.load("work-status-spend.json")
        value["x\nsample ok: 5 reads, 0 problems\n\x1b[31mred\x7f"] = 1
        self.save("work-status-spend.json", value)
        code, out, err = run(["check", str(self.folder)])
        self.assertEqual((code, err), (1, ""))
        lines = out.splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x7f", out)
        self.assertEqual(lines[-1], "sample refused: 1 problems")

    def test_a_stream_with_an_unknown_encoding_name_still_prints(self):
        class Odd:
            encoding = "no-such-codec"

            def __init__(self):
                self.text = ""

            def write(self, text):
                self.text += text

        stream = Odd()
        shell._say(stream, "a \u65e5 b")
        self.assertEqual(stream.text, "a \\u65e5 b\n")

    def test_a_missing_required_file_exits_2(self):
        for name in ("reads.json", "plan-view.json", "work-status-spend.json", "work-status-both.json"):
            with self.subTest(name=name):
                folder = Path(self.scratch.name) / ("without-" + name)
                shutil.copytree(self.folder, folder)
                (folder / name).unlink()
                code, out, err = run(["check", str(folder)])
                self.assertEqual((code, out), (2, ""))
                self.assertIn(name, err)

    def test_bad_json_exits_2(self):
        (self.folder / "plan-view.json").write_text("{not json", encoding="utf-8")
        code, _, err = run(["check", str(self.folder)])
        self.assertEqual(code, 2)
        self.assertEqual(len(err.splitlines()), 1, err)

    def test_a_duplicate_key_exits_2(self):
        text = (self.folder / "work-status-spend.json").read_text(encoding="utf-8")
        (self.folder / "work-status-spend.json").write_text(text.replace('"days": 7,', '"days": 7, "days": 8,', 1), encoding="utf-8")
        code, _, err = run(["check", str(self.folder)])
        self.assertEqual(code, 2)
        self.assertIn("duplicate key", err)

    def test_not_a_number_exits_2(self):
        text = (self.folder / "work-status-spend.json").read_text(encoding="utf-8")
        (self.folder / "work-status-spend.json").write_text(text.replace('"days": 7,', '"days": NaN,', 1), encoding="utf-8")
        code, _, err = run(["check", str(self.folder)])
        self.assertEqual(code, 2)
        self.assertIn("NaN", err)

    def test_a_file_that_is_not_utf8_exits_2(self):
        (self.folder / "plan-view.json").write_bytes(b'{"a": "\xff"}')
        code, _, err = run(["check", str(self.folder)])
        self.assertEqual(code, 2)
        self.assertIn("UTF-8", err)

    def test_a_link_in_place_of_a_file_is_refused_and_not_followed(self):
        target = Path(self.scratch.name) / "outside.json"
        shutil.copy(self.folder / "plan-view.json", target)
        (self.folder / "plan-view.json").unlink()
        (self.folder / "plan-view.json").symlink_to(target)
        code, out, err = run(["check", str(self.folder)])
        self.assertIn(code, (1, 2))
        self.assertNotIn("sample ok", out)

    def test_an_unlisted_file_exits_1(self):
        shutil.copy(self.folder / "plan-view.json", self.folder / "extra.json")
        code, out, _ = run(["check", str(self.folder)])
        self.assertEqual(code, 1)
        self.assertIn("extra.json: a sample file that no read in reads.json lists", out)

    def test_a_removed_case_exits_1_and_names_it(self):
        value = self.load("work-status-both.json")
        value["needs"] = [item for item in value["needs"] if item["section"] != "release"]
        self.save("work-status-both.json", value)
        code, out, _ = run(["check", str(self.folder)])
        self.assertEqual(code, 1)
        self.assertIn("blocker-release", out)

    def test_a_shape_problem_is_reported_for_every_file_at_once(self):
        for name, key in (("work-status-both.json", "days"), ("plan-view.json", "not_read")):
            value = self.load(name)
            del value[key]
            self.save(name, value)
        code, out, _ = run(["check", str(self.folder)])
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[-1], "sample refused: 2 problems")


class Source(unittest.TestCase):
    def test_source_prints_sample(self):
        self.assertEqual(run(["source"], {"FELL_SOURCE": "sample"}), (0, "source: sample\n", ""))

    def test_source_prints_home(self):
        self.assertEqual(run(["source"], {"FELL_SOURCE": "home"}), (0, "source: home\n", ""))

    def test_source_refuses_a_wrong_value_with_one_line_on_standard_error(self):
        code, out, err = run(["source"], {"FELL_SOURCE": "samples"})
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("'samples'", err)

    def test_source_refuses_when_the_setting_is_unset(self):
        code, out, err = run(["source"])
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn("not set", err)

    def test_the_setting_decides_nothing_else_about_check(self):
        code, _, _ = run(["check", "sample"], {"FELL_SOURCE": "samples"})
        self.assertEqual(code, 0)


class Usage(unittest.TestCase):
    def test_a_wrong_command_line_exits_3(self):
        for args in ([], ["nonsense"], ["source", "extra"], ["check", "a", "b"], ["--help"]):
            with self.subTest(args=args):
                code, out, err = run(args)
                self.assertEqual((code, out), (3, ""))
                self.assertIn("usage:", err)

    def test_main_in_process_matches_the_process(self):
        out, err = io.StringIO(), io.StringIO()
        self.assertEqual(shell.main(["check", str(SAMPLE)], {}, out, err), 0)
        self.assertEqual(err.getvalue(), "")
        self.assertTrue(out.getvalue().splitlines()[-1].startswith("sample ok: "))


if __name__ == "__main__":
    unittest.main()
