"""How one row of a screen is worded: pure decisions on the values the screens already carry.

`since_text` says since when a row waits; `row_parts` splits the lines of a Now item
into a command to copy, the text to show and the one action the row offers; `pull_state` and
`other_repository` word a pull request; `comment_heading` keeps a comment's first line from being shown
twice. A string from the data is never followed or run: a line becomes a command to copy only when it has
the shape `row_parts` names, and is text otherwise.
"""

from fell.core.screens import PR_SECTIONS, shown_time, ticket_url

ANSWER_SECTIONS = ("answer a question", "wait unanswered")
RELEASE_SECTION = "release"
MERGE_SECTION = "merge a pull request"

COMMAND_START = "scripts/"
COMMAND_CHARACTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ./:-_=#@"


def since_text(since, read_at):
    """`07:30` for a TIME on the day of the read, else `4 Mar, 16:30`, with the year when it is another."""
    if since[:10] == read_at[:10]:
        return since[11:16]
    return shown_time(since, read_at)


def pull_state(state):
    """The state of a pull request in lower case; `not read` when the data has none."""
    return "not read" if state is None else state.lower()


def other_repository(repository, home):
    """The name part of a repository that is not `home`, or None when it is `home`."""
    return None if repository == home else repository.split("/")[-1]


def comment_heading(entry):
    """The heading of a comment, or None when it is already the first line of its text."""
    heading = entry["heading"]
    if heading is None or entry["body"].strip().split("\n")[0].strip() == heading.strip():
        return None
    return heading


def text_below_heading(entry):
    """The text of a comment to show under its heading: without its first line when that is the heading."""
    if comment_heading(entry) is not None or entry["heading"] is None:
        return entry["body"]
    return entry["body"].strip().partition("\n")[2].strip()


def pull_url(number, repo):
    """The pull request URL of a number in a repository, or None where `ticket_url` gives None."""
    issue = ticket_url(number, repo)
    return None if issue is None else f"https://github.com/{repo}/pull/{number}"


def _pull_url_read(item):
    """The address of the item's pull request as one of its lines begins with it, or None: only a
    `https://github.com/` address of a plain repository name and the item's own number."""
    for line in item["lines"]:
        address = line.split(" ")[0]
        if address == pull_url(item["number"], "/".join(address.split("/")[3:5])):
            return address
    return None


def _command_and_rest(line):
    """(command, rest) of a line that starts with a command of the checkout, the rest being what follows
    the first `; `; (None, line) for any other line, or one with a character no such command needs."""
    command, _, rest = line.partition("; ")
    if not command.startswith(COMMAND_START) or not all(c in COMMAND_CHARACTERS for c in command):
        return None, line
    return command, rest


def _without_address(line, addresses, comments_of):
    """The line without a leading address the row already links to: one of `addresses`, or a comment on
    the ticket `comments_of`. The brackets round what follows go with it."""
    address, _, rest = line.partition(" ")
    is_comment = comments_of is not None and address.startswith(comments_of + "#issuecomment-")
    if address not in addresses and not is_comment:
        return line
    if rest.startswith("(") and rest.endswith(")") and rest.count("(") == 1:
        return rest[1:-1]
    return rest


def row_parts(item, repo, acts=True):
    """What a Now item shows beside its title, `acts` being False in a list that offers no action, whose
    rows then keep a command and a comment's address in their text: `command` to copy or None, `text` or None, `sentence`
    (False when the text starts with a path or an address, whose first letter must stay as it is),
    `action` (`answer`, `merge`, `open` or None), and `pull_url`, the address of the pull request a
    pull request row is about, None for a ticket's row."""
    kind = item["kind"]
    own = None
    action = None
    if kind in PR_SECTIONS:
        own = item["prs"][0]["url"] if item["prs"] else _pull_url_read(item) or pull_url(item["number"], repo)
        if own is not None and acts:
            action = "merge" if kind == MERGE_SECTION else "open"
    elif kind in ANSWER_SECTIONS and acts:
        action = "answer"
    addresses = [url for url in [item["ticket_url"], own] + [pr["url"] for pr in item["prs"]] if url is not None]
    comments_of = item["ticket_url"] if action == "answer" else None
    command = None
    texts = []
    for line in item["lines"]:
        if command is None and kind == RELEASE_SECTION and acts:
            command, line = _command_and_rest(line)
        line = _without_address(line, addresses, comments_of)
        if line != "":
            texts.append(line)
    text = "; ".join(texts)
    return {
        "command": command, "text": text or None, "sentence": "/" not in text.split(" ")[0],
        "action": action, "pull_url": own,
    }
