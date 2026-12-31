"""Runs the private-text scan on the new content of every staged entry, read from the index.
Used by the pre-commit hook (and so by pre-merge-commit).

Usage: staged_scan.py <scan program>

Every staged entry is listed (no status filter) and `what_to_do` names what happens to it:
  let through  a deletion: it has no new content
  scan         added, copied, modified, renamed or type-changed, with the mode of a file, an
               executable file or a symlink
  pixels       as `scan`, but a file or executable file whose new path is directly in
               docs/screenshots/ and ends `.png`: it is not scanned, and is committed only when
               `pixel_png` finds pixel data and nothing else. No scan reads what a picture shows.
  refuse       a submodule, and any status, mode or blob id there is no branch for
An entry to be scanned is still refused when the staged object is not a blob (`why_not_a_blob`).
Every git call runs with replace refs off, so each reads the objects the commit will hold.

The staged list is read NUL-delimited from `git diff --cached --raw -z`, so any file name is
handled as it is. Each file is read by its staged blob id, never by name (git would read a name
such as `0:x` as stage 0 of `x`); the name goes only into messages. A staged file whose content
cannot be read, and a listing that cannot be understood, are refusals, never a clean commit.
Exit 0 when nothing is refused and every scanned file passes, 1 otherwise. Standard library only.

`what_to_do`, `why_not_a_blob`, `staged_entries` and `pixel_png` are plain functions on values;
`main` runs git and the scan.
"""

import os
import struct
import subprocess
import sys
import zlib
from typing import NamedTuple

SCAN, LET_THROUGH, REFUSE, PIXELS = "scan", "let through", "refuse", "pixels"

SCANNED_STATUSES = ("A", "C", "M", "R", "T")
SCANNED_MODES = ("100644", "100755", "120000")  # file, executable file, symlink
SUBMODULE_MODE = "160000"
NO_MODE = "000000"
FILE_MODES = ("100644", "100755")
SCREENSHOT_FOLDER = b"docs/screenshots/"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CHUNK_HEAD = struct.Struct(">I4s")  # a chunk's length and type
WORD = struct.Struct(">I")  # its CRC
MAX_SIDE = 4096


class Entry(NamedTuple):
    """One entry of `git diff --raw`: the fields of its line, and the new path."""

    status: str  # the letter, then the similarity score where git prints one
    old_mode: str
    new_mode: str
    old_id: str
    new_id: str
    path: bytes


def is_screenshot_path(path):
    """Whether these path bytes name a `.png` directly in docs/screenshots/, matched as written."""
    if not path.startswith(SCREENSHOT_FOLDER):
        return False
    name = path[len(SCREENSHOT_FOLDER):]
    return name.endswith(b".png") and b"/" not in name


def what_to_do(entry):
    """(SCAN, PIXELS, LET_THROUGH or REFUSE, why) for one staged entry. The why is empty unless refused."""
    letter, score = entry.status[:1], entry.status[1:]
    no_new_id = not entry.new_id.strip("0")
    unknown = (
        REFUSE,
        f"no rule for status {entry.status!r} with new mode {entry.new_mode}, so it is refused "
        "(resolve a conflict and git add the file, or unstage it)",
    )
    if score and not score.isdigit():
        return unknown
    if letter == "D":
        return (LET_THROUGH, "") if entry.new_mode == NO_MODE and no_new_id else unknown
    if letter not in SCANNED_STATUSES:
        return unknown
    if entry.new_mode == SUBMODULE_MODE:
        return REFUSE, f"a staged submodule is not scanned, so it is refused (status {entry.status!r}; unstage it)"
    if entry.new_mode not in SCANNED_MODES or no_new_id:
        return unknown
    if entry.new_mode in FILE_MODES and is_screenshot_path(entry.path):
        return PIXELS, ""
    return SCAN, ""


def pixel_png(data):
    """((width, height), "") when `data` is a PNG that holds pixel data and nothing else, else
    (None, why not).

    Pixel data only: the chunks IHDR, IDAT and IEND with right CRCs, nothing after IEND, 8-bit RGB
    without interlace, each side 1 to MAX_SIDE, and one zlib stream, with nothing after it, that
    unpacks to the image's scanlines, each with a filter type of 0 to 4."""
    if not data.startswith(PNG_SIGNATURE):
        return None, "not a PNG"
    size = None
    packed = []
    at = len(PNG_SIGNATURE)
    total = len(data)
    crc32, head, word = zlib.crc32, CHUNK_HEAD.unpack_from, WORD.unpack_from
    while True:
        if total - at < 12:  # less than the smallest chunk
            return None, "a truncated chunk" if total - at else "no IEND chunk"
        length, kind = head(data, at)
        end = at + 12 + length
        if end > total:
            return None, "a truncated chunk"
        if crc32(data[at + 4:end - 4]) != word(data, end - 4)[0]:
            return None, "a wrong CRC"
        if kind not in (b"IHDR", b"IDAT", b"IEND"):
            return None, f"a chunk that is not IHDR, IDAT or IEND ({kind!r})"
        if size is None:
            if kind != b"IHDR":
                return None, "IHDR is not the first chunk"
            if length != 13:
                return None, "an IHDR chunk that is not 13 bytes"
            width, height, depth, colour, compression, filtering, interlace = struct.unpack(
                ">IIBBBBB", data[at + 8:end - 4])
            if (depth, colour, compression, filtering, interlace) != (8, 2, 0, 0, 0):
                return None, "not an 8-bit RGB image without interlace"
            if not (1 <= width <= MAX_SIDE and 1 <= height <= MAX_SIDE):
                return None, f"a width or height outside 1 to {MAX_SIDE} pixels"
            size = (width, height)
        elif kind == b"IHDR":
            return None, "IHDR is repeated"
        elif kind == b"IDAT":
            # Every other chunk that could come between two IDAT chunks is refused above, so
            # IDAT chunks are consecutive here. A list joined once: adding to bytes is quadratic.
            packed.append(data[at + 8:end - 4])
        else:
            if length:
                return None, "an IEND chunk that is not empty"
            if end != len(data):
                return None, "bytes after IEND"
            break
        at = end
    if not packed:
        return None, "no IDAT chunk"
    width, height = size
    line_length = 1 + 3 * width  # the filter type byte, then three bytes a pixel
    expected = height * line_length
    unpacker = zlib.decompressobj()
    try:
        raw = unpacker.decompress(b"".join(packed), expected + 1)
    except zlib.error:
        return None, "a zlib stream that cannot be unpacked"
    if len(raw) > expected:
        return None, "pixel data of the wrong length"
    if not unpacker.eof:
        return None, "a zlib stream that does not end"
    if unpacker.unused_data:
        return None, "bytes after the zlib stream"
    if len(raw) != expected:
        return None, "pixel data of the wrong length"
    if max(raw[::line_length]) > 4:
        return None, "a scanline filter type above 4"
    return size, ""


def why_not_a_blob(object_type):
    """The refusal for a staged object of this git type; empty for a blob.

    Read as a blob, a tag id gives the content it points at, while the commit holds the tag."""
    if object_type == "blob":
        return ""
    return f"the staged object is a {object_type}, not a blob, so it is refused (unstage it)"


def staged_entries(raw_output):
    """The entries of `git diff --raw -z` output. ValueError for output not wholly understood."""
    if not raw_output:
        return []
    tokens = raw_output.split(b"\0")
    if tokens.pop() != b"":
        raise ValueError("the listing does not end with NUL")
    found = []
    i = 0
    while i < len(tokens):
        fields = tokens[i].split()
        if len(fields) != 5 or not fields[0].startswith(b":"):
            raise ValueError("a line of the listing is not an entry")
        old_mode, new_mode, old_id, new_id, status = (f.decode("ascii") for f in fields)
        paths = 2 if status[:1] in ("R", "C") else 1
        if i + paths >= len(tokens):
            raise ValueError("an entry of the listing has no path")
        found.append(Entry(status, old_mode[1:], new_mode, old_id, new_id, tokens[i + paths]))
        i += 1 + paths
    return found


def refuse(text):
    print(f"commit refused: {text}", file=sys.stderr)


def main(argv):
    if len(argv) != 2:
        refuse("staged_scan.py needs the scan program as its one argument")
        return 1
    scan = argv[1]
    # With a replace ref honoured, git would list and read other objects than the commit holds.
    git_env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1")
    # The two options after --no-abbrev stop git configuration from leaving entries out.
    listing = subprocess.run(
        ["git", "diff", "--cached", "--raw", "-z", "--no-abbrev",
         "--ignore-submodules=none", "--no-relative"],
        stdout=subprocess.PIPE, env=git_env,
    )
    if listing.returncode != 0:
        refuse("cannot list the staged files")
        return 1
    try:
        entries = staged_entries(listing.stdout)
    except ValueError as error:
        refuse(f"nothing was scanned: cannot understand the list of staged files: {error} "
               "(tell the owner; the hook needs a change)")
        return 1
    bad = False
    for entry in entries:
        shown = ascii(entry.path.decode("utf-8", "backslashreplace"))
        action, why = what_to_do(entry)
        if action == LET_THROUGH:
            continue
        if action not in (SCAN, PIXELS):
            refuse(f"{why}: {shown}")
            bad = True
            continue
        kind = subprocess.run(
            ["git", "cat-file", "-t", entry.new_id],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_env,
        )
        if kind.returncode == 0:
            why = why_not_a_blob(kind.stdout.decode("ascii", "replace").strip())
            if why:
                refuse(f"{why}: {shown}")
                bad = True
                continue
        blob = subprocess.run(
            ["git", "cat-file", "blob", entry.new_id],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=git_env,
        )
        if kind.returncode != 0 or blob.returncode != 0:
            refuse(f"cannot read the staged content of: {shown}")
            bad = True
            continue
        if action == PIXELS:
            try:
                why = pixel_png(blob.stdout)[1]
            except BaseException as error:  # whatever it raises, the picture is not committed
                why = f"the pixel check failed ({type(error).__name__})"
            if why:
                refuse(f"{why}: {shown}")
                bad = True
            continue  # a picture is never also given to the text scan
        done = subprocess.run([scan, "-"], input=blob.stdout, stdout=sys.stderr)
        if done.returncode != 0:
            refuse(f"the private-text scan failed on the staged content of: {shown}")
            bad = True
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
