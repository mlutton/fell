"""The loader behind `check`, through the command line: what a kind file that cannot be read does, and one line for each refusal.

The loader is `load_folder` in `fell/shell/sample.py`; `read_all` uses the same one (see
`test_sample_source.py`). Here the real command runs, so the exit code and the line on standard
error are the ones a caller sees.

The first two tests are new behaviour (a kind file that is a link or a folder); the others, whose names
begin `test_still_`, pin behaviour that was already there.
"""

import shutil
import unittest
from pathlib import Path

from fell.shell import sample as shell
from test_sample_command import Folder, run

KIND_FILES = ("work-status-both.json", "work-status-spend.json", "plan-view.json", "work-status-cost.json")


class Loader(Folder):
    def refused(self):
        code, out, err = run(["check", str(self.folder)])
        self.assertEqual((code, out), (2, ""))
        return err

    def test_a_link_as_a_kind_file_exits_2_with_the_not_a_regular_file_line(self):
        for name in KIND_FILES:
            with self.subTest(name=name):
                target = Path(self.scratch.name) / "outside.json"
                shutil.copy(self.folder / name, target)
                (self.folder / name).unlink()
                (self.folder / name).symlink_to(target)
                self.assertEqual(self.refused(), f"fell: sample could not be read: {name}: not a regular file\n")
                (self.folder / name).unlink()
                shutil.copy(target, self.folder / name)

    def test_a_folder_in_place_of_a_kind_file_exits_2_with_the_same_line(self):
        (self.folder / "plan-view.json").unlink()
        (self.folder / "plan-view.json").mkdir()
        self.assertEqual(self.refused(), "fell: sample could not be read: plan-view.json: not a regular file\n")

    def test_still_a_kind_file_over_the_limit_exits_2_and_names_it(self):
        for name in KIND_FILES:
            with self.subTest(name=name):
                path = self.folder / name
                kept = path.read_text(encoding="utf-8")
                path.write_text(" " * (shell.MAX_FILE_BYTES + 1), encoding="utf-8")
                self.assertEqual(self.refused(), f"fell: sample could not be read: {name}: is over {shell.MAX_FILE_BYTES} bytes\n")
                path.write_text(kept, encoding="utf-8")

    def test_still_a_missing_kind_file_exits_2_and_names_it(self):
        for name in KIND_FILES:
            with self.subTest(name=name):
                path = self.folder / name
                kept = path.read_text(encoding="utf-8")
                path.unlink()
                self.assertEqual(self.refused(), f"fell: sample could not be read: {name}: missing from {self.folder}\n")
                path.write_text(kept, encoding="utf-8")

    def test_still_a_link_that_is_not_a_kind_file_is_reported_by_the_core_with_exit_1(self):
        target = Path(self.scratch.name) / "outside.json"
        shutil.copy(self.folder / "plan-view.json", target)
        (self.folder / "extra.json").symlink_to(target)
        code, out, err = run(["check", str(self.folder)])
        self.assertEqual((code, err), (1, ""))
        self.assertIn("extra.json/: unexpected file in the sample folder (only JSON files, README.md and answers.log)", out)

    def test_still_the_good_sample_prints_its_one_line(self):
        self.assertEqual(run(["check", str(self.folder)]), (0, "sample ok: 6 reads, 0 problems\n", ""))


if __name__ == "__main__":
    unittest.main()
