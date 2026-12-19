"""Who may read Fell's pages and what becomes a link: two pure decisions on values.

`safe_url(text)` is the text itself when it is a plain `https://` URL, else `None`: a string from the
data becomes a link only through it. `host_allowed(host, port)` is true only when a request's `Host`
header names the machine's own loopback address on the app's port: any other name, a missing header
or a port that does not match is refused, so a page another site makes the browser ask for (a
rebinding of a name to this machine) is never answered. Neither function reads a clock, a file, the
environment or the network. Escaping a string for a page is the template's, not these.
"""

SCHEME = "https://"


def safe_url(text):
    """`text` when it is a string that starts with `https://`, has at least one character after that,
    and holds only printable ASCII (`!` to `~`: no space, control or non-ASCII character); else `None`.
    A quote passes: the template escapes it."""
    if not isinstance(text, str) or not text.startswith(SCHEME) or len(text) == len(SCHEME):
        return None
    if all("!" <= c <= "~" for c in text):
        return text
    return None


def host_allowed(host, port):
    """True only when `port` is an int (not a bool), `host` is a string and `host` in lower case is
    `127.0.0.1:<port>`, `localhost:<port>` or `[::1]:<port>`; every other input is False."""
    if not isinstance(port, int) or isinstance(port, bool) or not isinstance(host, str):
        return False
    return host.lower() in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}")
