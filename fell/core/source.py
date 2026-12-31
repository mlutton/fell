"""Where Fell's reads come from: the `FELL_SOURCE` setting, as decisions on values.

`source_of(env)` is the whole decision. `FELL_SOURCE` must be exactly `sample` or `home`. Unset,
empty or anything else (`Sample`, ` sample`, `samples`) is a problem that names the value and the
two allowed ones: the setting fails closed, so a screenshot taken without it cannot show real data.

The word "source" here is the setting's: where Fell's reads come from. One read of Home, such as
`plan-view`, is a "feed" (`fell.core.picture`). `GOOD_EXITS` are the exit codes of a read that
printed something to look at: 0, or 3 when part of it was not read. Nothing here reads a clock.
"""

from fell.core.shapes import KIND_COST

SOURCE_SAMPLE = "sample"
SOURCE_HOME = "home"
ALLOWED_SOURCES = (SOURCE_SAMPLE, SOURCE_HOME)
DEFAULT_SAMPLE_DIR = "sample"

# The commands the `home` source runs, one per feed: the words of each, in order.
HOME_READS = (
    ("work-status-both", ("work-status", "--json", "--view", "both")),
    ("plan-view", ("plan-view", "--json")),
)
HOME_COST_READ = ("work-status", "--json", "--view", "cost", "--cost-cache")

GOOD_EXITS = (0, 3)


def home_read_kind(argv):
    """The feed for an allowed Home command, or None when no command matches."""
    command = tuple(argv)
    for kind, words in HOME_READS + ((KIND_COST, HOME_COST_READ),):
        if command == words:
            return kind
    return None


def ticket_argv(number):
    """The command and its one argument for a validated ticket number."""
    return ["ticket-view", str(number)]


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
