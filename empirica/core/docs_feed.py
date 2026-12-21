"""Feed the cockpit's docs pane with the markdown a practice writes (goal d7e52f5f; agreed with mesh-support 2026-12-21).

Inside a tmux cockpit, a practice that writes a ``.md`` file under the home folder should see it in the docs pane, with
back and forth. The source-prompt hook already sees every written document, so it asks :func:`should_feed`, and when the
answer is a path it starts ONE detached child (:func:`start_feed`) and returns: the hook never waits on ``cockpit-doc``,
and a missing or slow ``cockpit-doc`` costs it nothing. The child (``python -m empirica.core.docs_feed PATH``) finds the
writer's practice from the pane's ``@empirica_instance_id`` and runs ``cockpit-doc PATH --practice <id>``; which files
are worth showing (CLAUDE.md, hidden folders, node_modules) is ``cockpit-doc``'s filter, not this hook's.

Rules, each one a decision about a near miss:

- a Write of a ``.md`` is fed; an Edit only when the file already has a pointer (it was shown before, so show it again);
- only under the home folder (glow, a snap, cannot read elsewhere);
- only inside tmux with a pane to read the writer from, and only when ``cockpit-doc`` is on PATH.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

_POINTERS_SCANNED = 300  # the newest pointers an Edit is looked up in
_TIMEOUT = 10


def pointer_dir() -> Path:
    return Path(os.environ.get("EMPIRICA_COCKPIT_DOCS") or Path.home() / ".empirica" / "cockpit" / "docs")


def clean_practice(raw: str | None) -> str | None:
    """A practice id as ``cockpit-doc --practice`` takes it: letters, digits, dot, dash, underscore."""
    text = re.sub(r"[^A-Za-z0-9._-]", "-", (raw or "").strip())
    return text or None


def _is_pointed_at(path: str, pointers: Path) -> bool:
    try:
        files = sorted(pointers.glob("*.json"), reverse=True)[:_POINTERS_SCANNED]
    except OSError:
        return False
    for f in files:
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("path") == path:
                return True
        except (OSError, ValueError, AttributeError):
            continue
    return False


def should_feed(
    tool: str,
    tool_input: Mapping,
    env: Mapping[str, str],
    *,
    pointers: Path | None = None,
    have_cockpit_doc: bool | None = None,
) -> str | None:
    """The markdown path to push to the docs pane for this tool call, or None."""
    if tool not in ("Write", "Edit"):
        return None
    path = str((tool_input or {}).get("file_path") or "")
    if not path.lower().endswith(".md"):
        return None
    if not (env.get("TMUX") and env.get("TMUX_PANE")):
        return None
    if have_cockpit_doc is None:
        have_cockpit_doc = shutil.which("cockpit-doc") is not None
    if not have_cockpit_doc:
        return None
    try:
        resolved = Path(path).resolve()
        resolved.relative_to(Path.home().resolve())
        if not resolved.is_file():  # PostToolUse fires for a failed Write too: nothing to show
            return None
    except (OSError, ValueError, RuntimeError):
        return None
    if tool == "Edit" and not (
        _is_pointed_at(str(resolved), pointers or pointer_dir()) or _is_pointed_at(path, pointers or pointer_dir())
    ):
        return None  # a pointer may carry the spelling cockpit-doc was given (a symlink), not the resolved one
    return str(resolved)


def start_feed(path: str) -> None:
    """Start the feed child detached, with no output and no wait. Never raises: a hook must not fail on this."""
    try:
        # By file path with -I: this module needs only the standard library, so the child neither imports the whole empirica
        # package nor puts the working folder (an `empirica/` there would shadow ours) or this file's folder on sys.path.
        subprocess.Popen(
            [sys.executable, "-I", __file__, path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        return


def _pane_practice() -> str | None:
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return None
    try:
        done = subprocess.run(
            ["tmux", "show-options", "-p", "-t", pane, "-v", "@empirica_instance_id"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except Exception:
        return None
    return clean_practice(done.stdout) if done.returncode == 0 else None


def main(argv: list[str]) -> int:
    """The detached child: ``cockpit-doc PATH --practice <id>``, bounded; exit 0 whatever happens."""
    if len(argv) != 1:
        return 0
    exe = shutil.which("cockpit-doc")
    if not exe:
        return 0
    cmd = [exe, argv[0]]
    practice = _pane_practice()
    if practice:
        cmd += ["--practice", practice]
    try:
        subprocess.run(cmd, capture_output=True, timeout=_TIMEOUT, check=False)
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
