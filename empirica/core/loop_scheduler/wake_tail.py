"""Follow ~/.empirica/loop_fires.log from its current end (prop_zipslstpsbhbxmtt7o6fh7l62i).

The session Monitor used ``tail -F -n 0 loop_fires.log | grep ...``. On uutils/rust-coreutils 0.2.2 (Ubuntu 25.10) that
tail keeps its offset at 0 and prints the whole file at the first appended line, so every arm delivered the log's history
as one burst (mesh-support, measured on Francisco's practices). The byte-offset form that fixes it in shell,
``tail -c +$(( $(wc -c < log) + 1 )) -F log``, needs a command substitution, and the Sentinel cannot read a substitution as
inert, so arming before CHECK was refused (found 2026-12-20, the day it shipped).

So core follows the log itself, in Python: no tail, no shell, the same on every platform. The Monitor runs
``empirica mesh tail <ai_id>``, a read the Sentinel lists. Nothing that was in the file is printed; each appended line is,
once; a rotation by rename or a truncation is followed by reading the new file from its start; a log that does not exist
yet is waited for.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path


def monitor_command(ai_id: str) -> str:
    """The session Monitor's command for ``ai_id``'s wake lines (a plain read: no substitution, no pipe)."""
    import shlex

    return f"empirica mesh tail {shlex.quote(ai_id)}"


def follow_from_end(
    path: Path,
    *,
    poll: float = 0.5,
    stop: Callable[[], bool] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[str]:
    """Each line appended to ``path`` after the call, in order, as it arrives. ``stop`` ends the loop (tests and probes)."""
    handle = None
    inode = None
    pending = b""
    try:
        try:
            handle = open(path, "rb")  # noqa: SIM115 - held across the loop; bytes, so tell() is a byte offset
            handle.seek(0, os.SEEK_END)
            inode = os.fstat(handle.fileno()).st_ino
        except FileNotFoundError:
            handle = None  # wait for it; once it appears, read it from its start
        while not (stop and stop()):
            if handle is None:
                try:
                    handle = open(path, "rb")  # noqa: SIM115
                    inode = os.fstat(handle.fileno()).st_ino
                except FileNotFoundError:
                    sleep(poll)
                    continue
            chunk = handle.read()
            if chunk:
                pending += chunk
                *lines, pending = pending.split(b"\n")
                yield from (line.decode("utf-8", "replace") + "\n" for line in lines)
                continue
            try:
                st = os.stat(path)
            except FileNotFoundError:
                st = None
            if st is None or st.st_ino != inode or st.st_size < handle.tell():
                handle.close()  # rotated, removed or truncated: the next file is read from its start
                handle, pending = None, b""
                continue
            sleep(poll)
    finally:
        if handle is not None:
            handle.close()
