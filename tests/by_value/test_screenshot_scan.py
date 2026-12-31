"""Which staged paths the commit hook judges as screenshots, and which bytes it accepts as a
pixel-only PNG (`.githooks/staged_scan.py`), tested by value. No process is started and no
repository is made; every PNG is built here from `struct` and `zlib`.
"""

import importlib.util
import struct
import time
import tracemalloc
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("staged_scan", ROOT / ".githooks" / "staged_scan.py")
staged_scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(staged_scan)

SCAN, LET, NO = staged_scan.SCAN, staged_scan.LET_THROUGH, staged_scan.REFUSE
PIXELS = "pixels"
ZERO = "0" * 40
BLOB = "1" * 40

MODES = ("100644", "100755", "120000", "160000", "000000")  # file, executable, symlink, gitlink, none
#             file    exec    link  gitlink none
SCREENSHOT = {
    "A": (PIXELS, PIXELS, SCAN, NO, NO),
    "C75": (PIXELS, PIXELS, SCAN, NO, NO),
    "M": (PIXELS, PIXELS, SCAN, NO, NO),
    "R100": (PIXELS, PIXELS, SCAN, NO, NO),
    "T": (PIXELS, PIXELS, SCAN, NO, NO),
    "D": (NO, NO, NO, NO, LET),
    "U": (NO, NO, NO, NO, NO),
}
#             file  exec  link  gitlink none
ANY_OTHER = {
    "A": (SCAN, SCAN, SCAN, NO, NO),
    "C75": (SCAN, SCAN, SCAN, NO, NO),
    "M": (SCAN, SCAN, SCAN, NO, NO),
    "R100": (SCAN, SCAN, SCAN, NO, NO),
    "T": (SCAN, SCAN, SCAN, NO, NO),
    "D": (NO, NO, NO, NO, LET),
    "U": (NO, NO, NO, NO, NO),
}
SCREENSHOT_PATHS = (b"docs/screenshots/now.png", b"docs/screenshots/a b.png")
OTHER_PATHS = (
    b"now.png",
    b"docs/now.png",
    b"docs/screenshots/sub/now.png",
    b"Docs/screenshots/now.png",
    b"x/docs/screenshots/now.png",
    b"docs/screenshotsx/now.png",
    b"docs/screenshots/now.PNG",
    b"docs/screenshots/now.png.txt",
    b"docs/screenshots/notes.txt",
)


def entry(status, mode, path):
    new_id = ZERO if mode == "000000" else BLOB
    return staged_scan.Entry(status, "100644", mode, BLOB, new_id, path)


class WhatToDo(unittest.TestCase):
    def check(self, paths, table):
        for path in paths:
            for status, answers in table.items():
                for mode, answer in zip(MODES, answers, strict=True):
                    with self.subTest(path=path, status=status, mode=mode):
                        self.assertEqual(staged_scan.what_to_do(entry(status, mode, path))[0], answer)

    def test_a_png_file_directly_in_the_folder_is_judged_by_its_pixels(self):
        self.check(SCREENSHOT_PATHS, SCREENSHOT)

    def test_any_other_path_is_answered_as_before(self):
        self.check(OTHER_PATHS, ANY_OTHER)


SIGNATURE = b"\x89PNG\r\n\x1a\n"


def chunk(kind, body=b"", crc=None):
    if crc is None:
        crc = zlib.crc32(kind + body)
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)


def header(width=2, height=3, depth=8, colour=2, compression=0, filtering=0, interlace=0):
    return struct.pack(">IIBBBBB", width, height, depth, colour, compression, filtering, interlace)


def scanlines(width=2, height=3, filters=()):
    filters = filters or (0,) * height
    return b"".join(bytes([f]) + bytes(3 * width) for f in filters)


def png(width=2, height=3, raw=None, stream=None, ihdr=None, between=None):
    """A PNG; `between` is the chunks after IHDR, in place of one IDAT holding `stream`."""
    if stream is None:
        stream = zlib.compress(scanlines(width, height) if raw is None else raw)
    if between is None:
        between = chunk(b"IDAT", stream)
    return SIGNATURE + chunk(b"IHDR", header(width, height) if ihdr is None else ihdr) + between + chunk(b"IEND")


RAW = scanlines()
STREAM = zlib.compress(RAW)
IDAT = chunk(b"IDAT", STREAM)
IHDR = chunk(b"IHDR", header())
IEND = chunk(b"IEND")
GOOD = png()

NOT_PNG = "not a PNG"
OTHER_CHUNK = "a chunk that is not IHDR, IDAT or IEND"
CRC = "a wrong CRC"
HEADER_LENGTH = "an IHDR chunk that is not 13 bytes"
HEADER_KIND = "not an 8-bit RGB image without interlace"
SIDE = "a width or height outside 1 to 4096 pixels"
CUT = "a truncated chunk"
UNPACK = "a zlib stream that cannot be unpacked"
OPEN_STREAM = "a zlib stream that does not end"
TRAILING_STREAM = "bytes after the zlib stream"
LENGTH = "pixel data of the wrong length"
FILTER = "a scanline filter type above 4"


def preset_dictionary_stream():
    packer = zlib.compressobj(zdict=b"abc")
    return packer.compress(RAW) + packer.flush()


def split(stream):
    return b"".join(chunk(b"IDAT", stream[i:i + 3]) for i in range(0, len(stream), 3))


ACCEPTED = (
    ("plain", GOOD, (2, 3)),
    ("every filter type", png(2, 5, raw=scanlines(2, 5, (0, 1, 2, 3, 4))), (2, 5)),
    ("IDAT split into several chunks", png(between=split(STREAM)), (2, 3)),
    ("an empty IDAT chunk first", png(between=chunk(b"IDAT") + IDAT), (2, 3)),
    ("the widest", png(4096, 1), (4096, 1)),
    ("the tallest", png(1, 4096), (1, 4096)),
)

# name, bytes, the whole reason (or its start, for a chunk's name)
REFUSED = (
    ("empty", b"", NOT_PNG),
    ("text", b"hello\n", NOT_PNG),
    ("another image format", b"GIF89a" + bytes(20), NOT_PNG),
    ("a signature that is off by one", b"\x88" + GOOD[1:], NOT_PNG),
    ("a signature alone", SIGNATURE, "no IEND chunk"),
    *(
        (f"a {kind.decode()} chunk", png(between=chunk(kind, b"Comment\x00x") + IDAT), OTHER_CHUNK)
        for kind in (b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME", b"pHYs", b"PLTE", b"abCd")
    ),
    ("a tEXt chunk after IDAT", png(between=IDAT + chunk(b"tEXt", b"k\x00v")), OTHER_CHUNK),
    ("a tEXt chunk between two IDAT", png(between=IDAT + chunk(b"tEXt", b"k\x00v") + IDAT), OTHER_CHUNK),
    ("one byte after IEND", GOOD + b"\x00", "bytes after IEND"),
    ("a second IEND", GOOD + IEND, "bytes after IEND"),
    ("no IEND", SIGNATURE + IHDR + IDAT, "no IEND chunk"),
    ("an IEND that is not empty", SIGNATURE + IHDR + IDAT + chunk(b"IEND", b"x"), "an IEND chunk that is not empty"),
    ("no IDAT", SIGNATURE + IHDR + IEND, "no IDAT chunk"),
    ("IDAT before IHDR", SIGNATURE + IDAT + IHDR + IEND, "IHDR is not the first chunk"),
    ("no IHDR", SIGNATURE + IEND, "IHDR is not the first chunk"),
    ("IHDR twice", SIGNATURE + IHDR + IHDR + IDAT + IEND, "IHDR is repeated"),
    ("IHDR between two IDAT", SIGNATURE + IHDR + IDAT + IHDR + IDAT + IEND, "IHDR is repeated"),
    ("a wrong CRC on IHDR", SIGNATURE + chunk(b"IHDR", header(), crc=0) + IDAT + IEND, CRC),
    ("a wrong CRC on IDAT", SIGNATURE + IHDR + chunk(b"IDAT", STREAM, crc=0) + IEND, CRC),
    ("a wrong CRC on IEND", SIGNATURE + IHDR + IDAT + chunk(b"IEND", crc=0), CRC),
    ("cut inside a chunk header", GOOD[:len(SIGNATURE) + 5], CUT),
    ("cut inside the last chunk", GOOD[:-1], CUT),
    ("a chunk length past the end", SIGNATURE + IHDR + struct.pack(">I", 0xFFFFFFFF) + b"IDAT" + bytes(8), CUT),
    ("a short IHDR", png(ihdr=header()[:-1]), HEADER_LENGTH),
    ("a long IHDR", png(ihdr=header() + b"\x00"), HEADER_LENGTH),
    ("16 bits", png(ihdr=header(depth=16)), HEADER_KIND),
    ("RGB with alpha", png(ihdr=header(colour=6)), HEADER_KIND),
    ("grey", png(ihdr=header(colour=0)), HEADER_KIND),
    ("palette", png(ihdr=header(colour=3)), HEADER_KIND),
    ("compression method 1", png(ihdr=header(compression=1)), HEADER_KIND),
    ("filter method 1", png(ihdr=header(filtering=1)), HEADER_KIND),
    ("interlaced", png(ihdr=header(interlace=1)), HEADER_KIND),
    ("width 0", png(0, 3), SIDE),
    ("height 0", png(2, 0), SIDE),
    ("width 4097", png(4097, 1), SIDE),
    ("height 4097", png(1, 4097), SIDE),
    ("a bad zlib header", png(stream=b"\x00\x00" + STREAM[2:]), UNPACK),
    ("a bad zlib checksum", png(stream=STREAM[:-1] + bytes([STREAM[-1] ^ 1])), UNPACK),
    ("a preset dictionary", png(stream=preset_dictionary_stream()), UNPACK),
    ("a corrupt block", png(stream=b"\x78\x9c\x07\x00"), UNPACK),
    ("a stream without its checksum", png(stream=STREAM[:-4]), OPEN_STREAM),
    ("an empty stream", png(stream=b""), OPEN_STREAM),
    ("a byte after the stream", png(stream=STREAM + b"x"), TRAILING_STREAM),
    ("a second stream", png(stream=STREAM + STREAM), TRAILING_STREAM),
    ("one scanline short", png(raw=scanlines(2, 2)), LENGTH),
    ("one byte long", png(raw=RAW + b"\x00"), LENGTH),
    ("filter type 5", png(raw=scanlines(filters=(0, 5, 0))), FILTER),
    ("filter type 255 on the last line", png(raw=scanlines(filters=(0, 0, 255))), FILTER),
)


class PixelPng(unittest.TestCase):
    def test_a_pixel_only_png_is_accepted_with_its_size(self):
        for name, data, size in ACCEPTED:
            with self.subTest(name):
                self.assertEqual(staged_scan.pixel_png(data), (size, ""))

    def test_anything_else_is_refused_with_its_reason(self):
        for name, data, reason in REFUSED:
            with self.subTest(name):
                size, why = staged_scan.pixel_png(data)
                self.assertIsNone(size)
                if reason == OTHER_CHUNK:
                    self.assertTrue(why.startswith(reason + " ("), why)
                else:
                    self.assertEqual(why, reason)
                self.assertNotIn("\n", why)


class Cost(unittest.TestCase):
    # One-byte IDAT chunks: a stored (level 0) stream of just over 400,000 bytes, so that joining
    # the chunks by adding to bytes would be quadratic.
    SIDE = 365
    STREAM = zlib.compress(scanlines(SIDE, SIDE), 0)
    BY_BYTE = [chunk(b"IDAT", bytes([value])) for value in range(256)]

    def timed(self, iend):
        self.assertGreaterEqual(len(self.STREAM), 400_000)
        chunks = b"".join(map(self.BY_BYTE.__getitem__, self.STREAM))
        data = SIGNATURE + chunk(b"IHDR", header(self.SIDE, self.SIDE)) + chunks + iend
        before = time.process_time()
        answer = staged_scan.pixel_png(data)
        self.assertLess(time.process_time() - before, 2.0)
        return answer

    def test_many_chunks_and_a_wrong_last_crc_are_refused_quickly(self):
        self.assertEqual(self.timed(chunk(b"IEND", crc=0)), (None, CRC))

    def test_many_chunks_walked_to_the_end_are_accepted_quickly(self):
        self.assertEqual(self.timed(IEND), ((self.SIDE, self.SIDE), ""))

    def test_a_stream_far_longer_than_the_header_says_is_not_unpacked(self):
        packer = zlib.compressobj(1)
        zeros = bytes(1_000_000)
        stream = b"".join(packer.compress(zeros) for _ in range(50)) + packer.flush()
        data = png(1, 1, stream=stream)
        tracemalloc.start()
        try:
            answer = staged_scan.pixel_png(data)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(answer, (None, LENGTH))
        self.assertLess(peak, 5_000_000)


if __name__ == "__main__":
    unittest.main()
