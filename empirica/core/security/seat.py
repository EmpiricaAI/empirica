"""Turning a practice's security seat on and off (goals 60433401, d928f87c; David 2026-12-16: a practice plus hooks).

The seat's state is ``.empirica/security.yaml``: ``seat: on|off`` and ``mcp_pins`` (server name -> registration
fingerprint). Turning the seat on registers its hooks in the practice's ``.claude/settings.local.json`` (they name this
machine's Python, so they belong in the personal, uncommitted settings file): the install gate on Bash, and MCP pinning on
MCP tools. It also pins every MCP server registered at that moment: turning the seat on approves what is there now.
Turning it off removes only the seat's hooks and keeps the pins; every other setting and hook in the file is left as it was.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from empirica.core.security.install_gate import SEAT_FILE

HOOK_MARKER = "empirica.core.security."
HOOKS = (("Bash", "empirica.core.security.install_gate"), ("mcp__.*", "empirica.core.security.mcp_pins"))
SETTINGS = Path(".claude") / "settings.local.json"


def read_state(root: Path) -> dict[str, Any]:
    path = root / SEAT_FILE
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def _write_state(root: Path, state: dict[str, Any]) -> None:
    path = root / SEAT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump(state, sort_keys=False, default_flow_style=False)
    path.write_text(
        "# The security seat (empirica security-audit --seat on|off, --mcp-pin).\n" + body, encoding="utf-8"
    )


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8") or "{}")  # a broken file raises: never overwrite it blind
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object")
    return data


def _is_seat_hook(entry: Any) -> bool:
    return isinstance(entry, dict) and any(
        isinstance(h, dict) and HOOK_MARKER in str(h.get("command", "")) for h in entry.get("hooks") or []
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
    from empirica.core.security import mcp_pins

    settings = root / SETTINGS
    try:
        entries = _load(settings).get("hooks", {}).get("PreToolUse") or []
    except (ValueError, OSError):
        entries = []
    commands = " ".join(json.dumps(e) for e in entries if _is_seat_hook(e))
    state = read_state(root)
    pins = state.get("mcp_pins") or {}
    regs = mcp_pins.registrations(root, cwd=Path.cwd())
    on = str(state.get("seat")).lower() in ("on", "true", "yes")
    return {
        "seat": "on" if on else "off",
        "install_gate_hook": "install_gate" in commands,
        "mcp_pin_hook": "mcp_pins" in commands,
        "mcp_pinned": sorted(
            n for n in regs if mcp_pins.pinned_fingerprint(pins.get(n)) == mcp_pins.fingerprint(regs[n])
        ),
        "mcp_changed": sorted(
            n for n in regs if n in pins and mcp_pins.pinned_fingerprint(pins[n]) != mcp_pins.fingerprint(regs[n])
        ),
        "mcp_unpinned": sorted(n for n in regs if n not in pins),
        "settings": str(settings),
    }


def pin_mcp(root: Path, names: list[str] | None = None) -> list[str]:
    """Pin (approve) the current registration of the named servers, or of all registered ones. Returns the names pinned."""
    from empirica.core.security import mcp_pins

    # the folder this is run from too: a session started in a subfolder has its own local servers (1.20.1 sweep)
    regs = mcp_pins.registrations(root, cwd=Path.cwd())
    chosen = names if names else list(regs)
    unknown = [n for n in chosen if n not in regs]
    if unknown:
        raise ValueError(f"no MCP server registered for this practice named {', '.join(unknown)}")
    state = read_state(root)
    pins = dict(state.get("mcp_pins") or {})
    for n in chosen:
        pins[n] = mcp_pins.pin_record(regs[n])
    state["mcp_pins"] = pins
    _write_state(root, state)
    return sorted(chosen)


def set_seat(root: Path, on: bool, python: str | None = None) -> dict[str, Any]:
    """Turn the seat on or off for the practice at ``root``. Idempotent. On also pins the MCP servers registered now."""
    settings_path = root / SETTINGS
    settings = _load(settings_path)
    hooks = settings.setdefault("hooks", {})
    pre = [e for e in (hooks.get("PreToolUse") or []) if not _is_seat_hook(e)]
    if on:
        py = python or sys.executable
        for matcher, module in HOOKS:
            pre.append(
                {"matcher": matcher, "hooks": [{"type": "command", "command": f'"{py}" -m {module}', "timeout": 15}]}
            )
    if pre:
        hooks["PreToolUse"] = pre
    else:
        hooks.pop("PreToolUse", None)
    if not hooks:
        settings.pop("hooks", None)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    state = read_state(root)
    state["seat"] = "on" if on else "off"
    _write_state(root, state)
    if on:
        pin_mcp(root)
    result = status(root)
    if on and _gitignored(root, SETTINGS) is False:
        result["warning"] = f"{SETTINGS} is not git-ignored; it names this machine's Python, so add it to .gitignore"
    return result
