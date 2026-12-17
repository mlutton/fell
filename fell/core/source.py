"""Where Fell's reads come from: the `FELL_SOURCE` setting, as decisions on values.

`source_of(env)` is the whole decision. `FELL_SOURCE` must be exactly `sample` or `home`. Unset,
empty or anything else (`Sample`, ` sample`, `samples`) is a problem that names the value and the
two allowed ones: the setting fails closed, so a screenshot taken without it cannot show real data.

`newest_per_source(reads)` says, for each source, which read is the newest good one and which is
the newest attempt. A read is the tuple `(source, at, exit, text)`: `at` a TIME string, `exit` the
code of the read (0 or 3 is a good read; 3 means part of it was not read), `text` the printed text
or None. Time is a value: nothing here reads a clock.
"""

from fell.core.shapes import parse_time

SOURCE_SAMPLE = "sample"
SOURCE_HOME = "home"
ALLOWED_SOURCES = (SOURCE_SAMPLE, SOURCE_HOME)
DEFAULT_SAMPLE_DIR = "sample"

# The commands a read of the Home source runs, one per source: the words of each, in order.
HOME_READS = (
    ("work-status-both", ("work-status", "--json", "--view", "both")),
    ("plan-view", ("plan-view", "--json")),
)

GOOD_EXITS = (0, 3)


def source_of(env):
    """(source, None) for a good setting, else (None, one line naming the value and the allowed ones)."""
    value = env.get("FELL_SOURCE")
    allowed = " or ".join(repr(name) for name in ALLOWED_SOURCES)
    if value is None:
        return (None, f"FELL_SOURCE is not set; set it to {allowed}")
    if value not in ALLOWED_SOURCES:
        return (None, f"FELL_SOURCE is {value!r}, which is not one of the allowed values; set it to {allowed}")
    return (value, None)


def sample_folder(env):
    """The folder of the sample: `FELL_SAMPLE_DIR`, or `sample` when it is unset or empty."""
    value = env.get("FELL_SAMPLE_DIR")
    return value if value else DEFAULT_SAMPLE_DIR


def is_good_read(read):
    """True for a read whose exit is 0 or 3 (it has a file or text to look at)."""
    return read[2] in GOOD_EXITS


def newest_per_source(reads):
    """{source: (newest good read or None, newest attempt)} for every source that has a read.

    The newest is the latest `at`; of two reads at the same time the one later in the list wins.
    A read whose `at` is not a TIME is left out: the manifest check names it.
    """
    result = {}
    for read in reads:
        seconds = parse_time(read[1])
        if seconds is None:
            continue
        good, attempt = result.get(read[0], (None, None))
        if attempt is None or seconds >= parse_time(attempt[1]):
            attempt = read
        if is_good_read(read) and (good is None or seconds >= parse_time(good[1])):
            good = read
        result[read[0]] = (good, attempt)
    return result
