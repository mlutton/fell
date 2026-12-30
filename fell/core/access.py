"""Who may read Fell's pages and what becomes a link: pure decisions on values.

`safe_url(text)` is the text itself when it is a plain `https://` URL, else `None`: a string from the
data becomes a link only through it. `host_allowed(host, port)` is true only when a request's `Host`
header names the machine's own loopback address on the app's port: any other name, a missing header
or a port that does not match is refused, so a page another site makes the browser ask for (a
rebinding of a name to this machine) is never answered.

Remote access is one extra plain-HTTP host, served by `tailscale serve --http` on this machine. Fell
checks no caller: which devices get in is the Tailscale access rule's to decide. `remote_of(env)` reads
the setting from a mapping, and `admitted(...)` says whether a request may be served. A request that
carries any of the four forwarding headers, even empty, came through a proxy: the loopback `Host` it
may carry says nothing about where it started, so it is judged by the remote setting alone.

No function reads a clock, a file, the environment or the network. Escaping a string for a page is the
template's, not these.
"""

SCHEME = "https://"

LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
LABEL_CHARACTERS = LETTERS + "0123456789-"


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


def _is_host_name(text):
    labels = text.split(".")
    if len(labels) < 2 or not all(label and all(c in LABEL_CHARACTERS for c in label) for label in labels):
        return False
    return any(c in LETTERS for c in labels[-1])


def _is_port(text):
    """1 to 65535 in ASCII digits with no leading zero, and not 80: a browser never sends `:80`."""
    if not 0 < len(text) <= 5 or not (text.isascii() and text.isdigit()) or text.startswith("0"):
        return False
    return int(text) <= 65535 and text != "80"


def _is_remote_host(text):
    name, colon, port = text.partition(":")
    return _is_host_name(name) and (not colon or _is_port(port))


def remote_of(env):
    """`(None, None)` when `FELL_REMOTE_HOST` is unset (remote access is off); `(host, None)` for a good
    one, in lower case with any port; else `(None, line)`. The host is a DNS name of at least two labels
    whose last holds a letter, so an address is refused, with an optional `:<port>`. `FELL_REMOTE_DEVICES`
    set to anything, even empty, is refused first: a device list that Fell no longer applies must not
    look as if it did."""
    if env.get("FELL_REMOTE_DEVICES") is not None:
        return (None, "FELL_REMOTE_DEVICES is set, so Fell did not run the command: Fell no longer limits devices, "
                      "the Tailscale access rule does")
    host = env.get("FELL_REMOTE_HOST")
    if host is None:
        return (None, None)
    if not _is_remote_host(host):
        return (None, f"FELL_REMOTE_HOST is {host!r}, so Fell did not run the command: set it to one DNS name, with "
                      "an optional port from 1 to 65535 other than 80, such as fell.example:8430, with no scheme or "
                      "final dot, not an address")
    return (host.lower(), None)


def admitted(host, port, remote, forwarded_for, forwarded_host, forwarded_proto, funnel):
    """True only for a request that may be served. `host` is the request's `Host` header; `remote` is
    `None` or the host from `remote_of`; each forwarded value is the header's text, or `None` when the
    request does not carry it.

    With none of the four headers, the request is from this machine: `host_allowed`. With any of them it
    is forwarded: admitted only when remote access is on, `host` in lower case is the remote host,
    `forwarded_for` is present, not empty and holds no comma, and there is neither a `forwarded_proto`
    header (`tailscale serve` sends one only over HTTPS) nor a `funnel` header."""
    if all(value is None for value in (forwarded_for, forwarded_host, forwarded_proto, funnel)):
        return host_allowed(host, port)
    if remote is None or funnel is not None or forwarded_proto is not None:
        return False
    if not isinstance(host, str) or host.lower() != remote:
        return False
    return isinstance(forwarded_for, str) and forwarded_for != "" and "," not in forwarded_for
