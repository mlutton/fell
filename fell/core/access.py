"""Who may read Fell's pages and what becomes a link: pure decisions on values.

`safe_url(text)` is the text itself when it is a plain `https://` URL, else `None`: a string from the
data becomes a link only through it. `host_allowed(host, port)` is true only when a request's `Host`
header names the machine's own loopback address on the app's port: any other name, a missing header
or a port that does not match is refused, so a page another site makes the browser ask for (a
rebinding of a name to this machine) is never answered.

Remote access is one extra HTTPS host, served by `tailscale serve` on this machine, for listed devices
only. `remote_of(env)` reads the two settings from a mapping, and `admitted(...)` answers with the
origin scheme (`http` or `https`) for a request that may be served, or `None`. A request that carries
any of the four forwarding headers, even empty, came through a proxy: the loopback `Host` it may carry
says nothing about where it started, so it is judged by the remote settings alone.

No function reads a clock, a file, the environment or the network. Escaping a string for a page is the
template's, not these.
"""

SCHEME = "https://"

LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
LABEL_CHARACTERS = LETTERS + "0123456789-"
DEVICE_CHARACTERS = "0123456789abcdef.:"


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


def _is_device(text):
    return ("." in text or ":" in text) and all(c in DEVICE_CHARACTERS for c in text)


def remote_of(env):
    """`(None, None)` when `FELL_REMOTE_HOST` and `FELL_REMOTE_DEVICES` are both unset (remote access is
    off); `((host, devices), None)` for a good pair, the host in lower case and the devices a tuple;
    else `(None, line)`. The host is a DNS name of at least two labels whose last holds a letter, so an
    address is refused. Each device is an address written with `0123456789abcdef.:` only."""
    host, devices = env.get("FELL_REMOTE_HOST"), env.get("FELL_REMOTE_DEVICES")
    if host is None and devices is None:
        return (None, None)
    if host is None or devices is None:
        return (None, "FELL_REMOTE_HOST and FELL_REMOTE_DEVICES turn remote access on together; set both or neither")
    if not _is_host_name(host):
        return (None, f"FELL_REMOTE_HOST is {host!r}; set it to one DNS name such as fell.example, with no scheme, port or final dot, not an address")
    listed = tuple(devices.split(","))
    if not all(_is_device(device) for device in listed):
        return (None, f"FELL_REMOTE_DEVICES is {devices!r}; set it to device addresses in lower case, comma-separated, with no spaces")
    return ((host.lower(), listed), None)


def admitted(host, port, remote, forwarded_for, forwarded_host, forwarded_proto, funnel):
    """The origin scheme of a request that may be served, else `None`. `host` is the request's `Host`
    header; `remote` is `None` or `(host, devices)` from `remote_of`; each forwarded value is the header's
    text, or `None` when the request does not carry it.

    With none of the four headers, the request is from this machine: `http` when `host_allowed`. With
    any of them it is forwarded: `https` only when remote access is on, `host` in lower case is the remote
    host, `forwarded_proto` is exactly `https`, `forwarded_for` is exactly one listed address and there
    is no `funnel` header."""
    if all(value is None for value in (forwarded_for, forwarded_host, forwarded_proto, funnel)):
        return "http" if host_allowed(host, port) else None
    if remote is None or funnel is not None or forwarded_proto != "https":
        return None
    remote_host, devices = remote
    if not isinstance(host, str) or host.lower() != remote_host or forwarded_for not in devices:
        return None
    return "https"
