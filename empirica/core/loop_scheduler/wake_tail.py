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
                # rotated, removed or truncated. A writer still holding the old file may have appended after our empty
                # read and before the stat: drain it first, then read the next file from its start.
                tail = handle.read() if st is None or st.st_ino != inode else b""
                handle.close()
                if tail:
                    *lines, rest = (pending + tail).split(b"\n")
                    yield from (line.decode("utf-8", "replace") + "\n" for line in lines)
                    if rest:
                        yield rest.decode("utf-8", "replace") + "\n"
                handle, pending = None, b""
                continue
            sleep(poll)
    finally:
        if handle is not None:
            handle.close()


# ── one follower per practice per Claude process ─────────────────────────────────────────────────────────────────────
# The inbox runs as a plugin monitor in CLI sessions, and the session-start hook still offers a Monitor-tool arm where
# plugin monitors do not run (VS Code, the SDK, -p). Both arms in one session share CLAUDE_PID, and /clear keeps it while
# it changes the session id (mesh-support's real-session probe, prop_ku3jtvgldrb6pi233k4ubk46iu): so the lock is keyed on
# (ai_id, CLAUDE_PID) and held with flock, which frees itself when the follower dies. The second follower exits quietly.


def _lock_path(ai_id: str, claude_pid: str) -> Path:
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in ai_id)
    return Path.home() / ".empirica" / "locks" / f"mesh-tail.{safe}.{claude_pid}.lock"


def claim_follower(ai_id: str, environ=None):
    """Take this Claude process's follower lock for ``ai_id``: an open file to keep for the follower's life, ``None`` when
    there is nothing to lock (no CLAUDE_PID: a person at a terminal; no flock: Windows), or ``False`` when another follower
    already holds it."""
    env = os.environ if environ is None else environ
    claude_pid = (env.get("CLAUDE_PID") or "").strip()
    if not claude_pid:
        return None
    try:
        import fcntl
    except ImportError:
        return None
    path = _lock_path(ai_id, claude_pid)
    _clear_dead_locks(path.parent)
    handle = None
    for attempt in range(4):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(path, "a")  # noqa: SIM115 - held for the follower's life
        except OSError:
            return None
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            # held, or the arm hook's probe (follower_running) holding it for an instant: retry briefly before
            # concluding another follower owns it
            handle.close()
            handle = None
            if attempt < 3:
                time.sleep(0.05)
                continue
            return False
        try:  # a follower releasing unlinks the file: a lock on an unlinked inode is invisible to everyone else
            if os.stat(path).st_ino == os.fstat(handle.fileno()).st_ino:
                break
        except OSError:
            pass
        handle.close()
        handle = None
    if handle is None:
        return False
    try:  # the holder's pid, so `listener off` can stop a plugin monitor, which has no Monitor task id
        os.ftruncate(handle.fileno(), 0)
        os.write(handle.fileno(), str(os.getpid()).encode())
    except OSError:
        pass
    return handle


def follower_running(ai_id: str, claude_pid: str) -> bool:
    """Whether a follower for ``ai_id`` holds this Claude process's lock (the session-start hook's check)."""
    try:
        import fcntl
    except ImportError:
        return False
    path = _lock_path(ai_id, claude_pid)
    if not path.exists():
        return False
    try:
        with open(path, "a") as handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        return False
    return False


def process_alive(pid: str | int | None) -> bool:
    try:
        os.kill(int(pid), 0)  # type: ignore[arg-type]
    except (TypeError, ValueError, ProcessLookupError):
        return False
    except PermissionError:
        return True
    return True


def _clear_dead_locks(folder: Path) -> None:
    """Remove follower lock files whose Claude process is gone. The flock frees itself with its holder but the file stays,
    one per Claude process that ever ran a follower, and pids recycle (mesh-support's probe, prop_fhe54sdkdrfpfos465etaagyfi)."""
    try:
        files = list(folder.glob("mesh-tail.*.lock"))
    except OSError:
        return
    try:
        import fcntl
    except ImportError:
        return
    for f in files:
        pid = f.name.rsplit(".", 2)[-2] if f.name.count(".") >= 3 else ""
        if not pid.isdigit() or process_alive(pid):
            continue
        try:
            with open(f, "a") as handle:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    continue  # held: a live follower's, whatever its pid says
                f.unlink()
        except OSError:
            pass


def release_follower(handle) -> None:
    """Remove this follower's lock file and close it, on a clean exit."""
    if not handle:
        return
    try:
        Path(handle.name).unlink()
    except OSError:
        pass
    handle.close()


#: The idle loop. ``$0`` is the Claude process, the arguments are files that, once one exists, mean there is something to
#: follow. Its first words name it: seen in a process list without them it was taken for a loop a practice had written.
_IDLE_LOOP = (
    ': empirica inbox monitor, idle; while kill -0 "$0" 2>/dev/null; do '
    'for f in "$@"; do if [ -e "$f" ]; then exec empirica mesh tail --here; fi; done; sleep 30; done'
)


def idle_until_claude_exits(environ=None, resume_when: tuple[Path, ...] = ()) -> None:
    """Replace this process with a tiny shell loop that ends with the Claude process (``CLAUDE_PID``). A plugin monitor that
    exits, even with status 0 and no output, is reported to the model, which spends a turn on it; idling costs nothing.
    When one of ``resume_when`` appears the loop becomes `empirica mesh tail --here` again, so a listener installed later is
    followed without a restart (goal b5221d00: five sessions idled for ever). Give only files whose existence makes --here
    find a wake source, or it would start and idle again every 30 seconds.
    Returns only when there is no CLAUDE_PID (a person at a terminal), where exiting is fine."""
    env = os.environ if environ is None else environ
    claude_pid = (env.get("CLAUDE_PID") or "").strip()
    if not claude_pid.isdigit():
        return
    os.execvp("sh", ["sh", "-c", _IDLE_LOOP, claude_pid, *map(str, resume_when)])  # noqa: S606 - a fixed loop, the pid is digits


def stop_follower(ai_id: str, claude_pid: str | None = None) -> int | None:
    """Stop this Claude process's follower for ``ai_id`` (a plugin monitor has no task id to TaskStop): SIGTERM the pid its
    lock file records, which removes the file on the way out. Returns the pid signalled, or None. Never raises."""
    import signal

    claude_pid = claude_pid or os.environ.get("CLAUDE_PID", "")
    if not claude_pid or not follower_running(ai_id, claude_pid):
        return None
    try:
        pid = int(_lock_path(ai_id, claude_pid).read_text().strip())
        os.kill(pid, signal.SIGTERM)
    except (OSError, ValueError):
        return None
    return pid
