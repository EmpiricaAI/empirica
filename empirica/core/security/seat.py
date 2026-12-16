"""Turning a practice's security seat on and off (goal 60433401; David 2026-12-16: the seat is a practice plus hooks).

The seat's state is ``.empirica/security.yaml`` (``seat: on``). Turning it on also registers the install gate as a
PreToolUse hook on Bash in the practice's ``.claude/settings.local.json``: the hook names this machine's Python, so it
belongs in the personal, uncommitted settings file, not the team's ``settings.json``. Turning it off removes only that
hook; every other setting and hook in the file is left as it was.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from empirica.core.security.install_gate import SEAT_FILE, seat_on

GATE_MODULE = "empirica.core.security.install_gate"
SETTINGS = Path(".claude") / "settings.local.json"


def _gate_command(python: str) -> str:
    return f'"{python}" -m {GATE_MODULE}'


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8") or "{}")  # a broken file raises: never overwrite it blind
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object")
    return data


def _is_gate(entry: Any) -> bool:
    return isinstance(entry, dict) and any(
        isinstance(h, dict) and GATE_MODULE in str(h.get("command", "")) for h in entry.get("hooks") or []
    )


def _gitignored(root: Path, rel: Path) -> bool | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-q", str(rel)], capture_output=True, timeout=5, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return {0: True, 1: False}.get(r.returncode)


def status(root: Path) -> dict[str, Any]:
    settings = root / SETTINGS
    try:
        hooked = any(_is_gate(e) for e in (_load(settings).get("hooks", {}).get("PreToolUse") or []))
    except (ValueError, OSError):
        hooked = False
    return {"seat": "on" if seat_on(root) else "off", "install_gate_hook": hooked, "settings": str(settings)}


def set_seat(root: Path, on: bool, python: str | None = None) -> dict[str, Any]:
    """Turn the seat on or off for the practice at ``root``. Idempotent."""
    settings_path = root / SETTINGS
    settings = _load(settings_path)
    hooks = settings.setdefault("hooks", {})
    pre = [e for e in (hooks.get("PreToolUse") or []) if not _is_gate(e)]
    if on:
        pre.append(
            {
                "matcher": "Bash",
                "hooks": [{"type": "command", "command": _gate_command(python or sys.executable), "timeout": 15}],
            }
        )
    if pre:
        hooks["PreToolUse"] = pre
    else:
        hooks.pop("PreToolUse", None)
    if not hooks:
        settings.pop("hooks", None)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    seat_file = root / SEAT_FILE
    seat_file.parent.mkdir(parents=True, exist_ok=True)
    seat_file.write_text(
        f"# The security seat (empirica security-audit --seat on|off).\nseat: {'on' if on else 'off'}\n"
    )
    result = status(root)
    if on and _gitignored(root, SETTINGS) is False:
        result["warning"] = f"{SETTINGS} is not git-ignored; it names this machine's Python, so add it to .gitignore"
    return result
