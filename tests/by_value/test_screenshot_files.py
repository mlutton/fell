"""The README's screenshots: its links, their captions and the files themselves.

What a picture shows is checked by eye, not here (`AGENTS.md`)."""

import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "docs" / "screenshots"
_spec = importlib.util.spec_from_file_location("staged_scan", ROOT / ".githooks" / "staged_scan.py")
staged_scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(staged_scan)

# name, and what its caption line also says is part of the sample
PICTURES = (("now.png", "not read"), ("ticket.png", "failed read"))
NAMES = [name for name, _ in PICTURES]
LINK = re.compile(r"!\[([^\]]*)\]\(docs/screenshots/([^)]*)\)")


def readme_links():
    """(alt text, file name, the next line that is not blank) for each image link."""
    lines = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines):
        for alt, name in LINK.findall(line):
            yield alt, name, next((later for later in lines[number + 1:] if later.strip()), "")


class Screenshots(unittest.TestCase):
    def test_the_readme_links_and_the_folder_hold_the_same_two_pictures(self):
        self.assertEqual([name for _, name, _ in readme_links()], NAMES)
        self.assertEqual(sorted(path.name for path in FOLDER.glob("*")), NAMES)

    def test_each_picture_has_alt_text_and_a_caption_that_says_sample_data(self):
        links = {name: (alt, caption) for alt, name, caption in readme_links()}
        for name, part in PICTURES:
            with self.subTest(name):
                self.assertIn(name, links)
                alt, caption = links[name]
                self.assertTrue(alt.strip())
                self.assertIn("sample data", caption)
                self.assertIn(part, caption)

    def test_each_picture_is_a_small_pixel_only_png_of_the_stated_size(self):
        for name in NAMES:
            with self.subTest(name):
                self.assertTrue((FOLDER / name).is_file())
                data = (FOLDER / name).read_bytes()
                self.assertLessEqual(len(data), 300_000)
                self.assertEqual(staged_scan.pixel_png(data), ((1240, 1100), ""))


if __name__ == "__main__":
    unittest.main()
