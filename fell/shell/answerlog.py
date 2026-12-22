"""Read the answer log without following its last component or waiting on a FIFO."""

import errno
import os
import stat

from fell.core.answerlog import LOG_NAME

MAX_BYTES = 1000000


def read_answer_log(folder):
    """Return (read, bytes), (missing, empty bytes), or (failed, a reason without the path)."""
    if folder is None:
        return "failed", "The answer log folder could not be established."
    try:
        fd = os.open(os.path.join(folder, LOG_NAME), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return "missing", b""
    except OSError as error:
        if error.errno == errno.ELOOP:
            return "failed", "The answer log could not be opened without following a symbolic link."
        return "failed", "The answer log could not be opened."
    except ValueError:
        return "failed", "The answer log could not be opened."
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return "failed", "The answer log is not a regular file."
        with os.fdopen(fd, "rb", closefd=False) as log:
            data = log.read(MAX_BYTES + 1)
    except OSError:
        return "failed", "The answer log could not be read."
    finally:
        os.close(fd)
    if len(data) > MAX_BYTES:
        return "failed", f"The answer log exceeds {MAX_BYTES} bytes."
    return "read", data
