"""`empirica practice state`: read or declare a practice's state (practice-states spec v1.0, goal 512d7727)."""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _this_practice() -> str | None:
    from empirica.utils.yaml_cache import _practice_root, load_project_yaml

    root = _practice_root(Path.cwd())
    return str(load_project_yaml(root).get("ai_id") or "").strip() or None if root else None


def handle_practice_state_command(args) -> int:
    from empirica.core import practice_state as ps
    from empirica.core.practice_state import STATES

    name, state = getattr(args, "name", None), getattr(args, "state", None)
    if name in STATES and state is None:  # `practice state dormant`: argparse fills the optional name first
        name, state = None, name
    name = name or _this_practice()
    as_json = getattr(args, "output", "human") == "json"
    if state is None and (
        getattr(args, "until", None) or getattr(args, "reason", None) or getattr(args, "pinned", False)
    ):
        msg = "--until, --reason and --pinned need a state to set (active, standby or dormant)"
        print(
            json.dumps({"ok": False, "error": msg}) if as_json else f"error: {msg}",
            file=None if as_json else sys.stderr,
        )
        return 1
    if not name:
        msg = "no practice named, and this folder is not in one"
        print(
            json.dumps({"ok": False, "error": msg}) if as_json else f"error: {msg}",
            file=None if as_json else sys.stderr,
        )
        return 1
    if state:
        try:
            ps.set_state(
                name,
                state,
                until=getattr(args, "until", None),
                reason=getattr(args, "reason", None),
                pinned=True if getattr(args, "pinned", False) else None,
            )
        except ValueError as e:
            print(json.dumps({"ok": False, "error": str(e)}) if as_json else f"error: {e}")
            return 1
    current = ps.state_of(name)
    if as_json:
        print(json.dumps({"ok": True, "practice": name, **current, "file": str(ps.state_file())}))
        return 0
    extra = "".join(f"  {k}: {current[k]}" for k in ("until", "reason") if current.get(k)) + (
        "  pinned" if current["pinned"] else ""
    )
    print(f"{name}: {current['state']}{extra}{'' if current['declared'] else '  (nothing declared)'}")
    return 0


def handle_practice_group_command(args) -> int:
    if getattr(args, "practice_action", None) == "state":
        return handle_practice_state_command(args)
    sys.stderr.write("usage: empirica practice state [name] [active|standby|dormant] [--until DATE] [--reason TEXT]\n")
    return 2
