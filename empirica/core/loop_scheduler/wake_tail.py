"""The command that follows ~/.empirica/loop_fires.log from its current end (prop_zipslstpsbhbxmtt7o6fh7l62i).

``tail -F -n 0`` is the obvious form, and on uutils/rust-coreutils 0.2.2 (Ubuntu 25.10) it keeps its offset at 0 and prints
the whole file at the first appended line: every Monitor arm then delivered the log's full history as one burst
(mesh-support, measured on Francisco's practices; 0.10.0 is correct). Starting at a byte offset avoids the follow-from-end
logic entirely: ``tail -c +<size+1> -F`` prints nothing that was there, one line per appended line, follows a rotation by
rename and reads the new file from its start. It also delivers bytes written between measuring the size and starting the
tail, which ``-n 0`` dropped. A log that does not exist yet measures 0, so tail waits for it and reads it from the start.
"""

from __future__ import annotations

import shlex


def tail_from_end_shell(path: str) -> str:
    """Shell text for a follow-from-end tail of ``path`` (``~`` kept unquoted so the shell expands it)."""
    p = path if path.startswith("~/") and " " not in path else shlex.quote(path)
    return f"tail -c +$(( $(wc -c < {p} 2>/dev/null || echo 0) + 1 )) -F {p}"


def tail_from_end_argv(path) -> list[str]:
    """The same, as an argv for subprocess: the size is measured here."""
    from pathlib import Path

    try:
        size = Path(path).stat().st_size
    except OSError:
        size = 0
    return ["tail", "-c", f"+{size + 1}", "-F", str(path)]
