"""MCP pinning of the security seat: refuse a silent change to an approved MCP server (goal d928f87c).

An MCP server's registration (the command it runs, its arguments, its URL and transport, the names of its environment
variables and headers) can change without anyone noticing, and a changed server can expose different tools under names the
AI already trusts (MCP tool-name spoofing). With the seat on, each registered server's registration is pinned (a sha256 of
those fields; values of environment variables and headers are never read, so rotating a token does not trip it), and a
PreToolUse hook on MCP tools:

- **denies** a pinned server whose registration has changed, until it is re-approved (``security-audit --mcp-pin NAME``);
- **asks** for a registered server that was never pinned;
- stays **silent** for a server that matches its pin, and for MCP tools that do not come from these registration files
  (plugin servers, claude.ai connectors): those are outside the pin's reach for now.

Pinning the tool definitions themselves (via each server's tools/list) is the next step (David 2026-12-16: config now,
definitions next). Registrations are read in Claude Code's precedence: this practice's entry in ``~/.claude.json``, the
repo's ``.mcp.json``, then the user's global servers.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from empirica.core.security import install_gate

CLAUDE_JSON = Path.home() / ".claude.json"


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _local_keys(root: Path, cwd: Path | None) -> list[str]:
    """The ~/.claude.json project keys whose local servers a session may have: Claude Code keys them by the folder it was
    started in, which can be a subfolder of the practice (1.20.0 sweep). Shallowest first, so the deepest wins."""
    keys = [str(root)]
    if cwd is not None:
        cwd = Path(cwd)
        chain = [cwd, *cwd.parents]
        under = [p for p in chain if p == root or root in p.parents]
        keys += [str(p) for p in reversed(under) if p != root] if under else [str(cwd)]
    return keys


def registrations(root: Path, claude_json: Path | None = None, cwd: Path | None = None) -> dict[str, dict[str, Any]]:
    """The MCP servers a Claude Code session in ``root`` (started in ``cwd``) gets from the registration files, by name,
    winner by precedence."""
    cj = _load_json(claude_json or CLAUDE_JSON)
    layers: list[dict] = []
    if isinstance(cj.get("mcpServers"), dict):
        layers.append(cj["mcpServers"])  # user (lowest)
    mcp_json = _load_json(root / ".mcp.json").get("mcpServers")
    if isinstance(mcp_json, dict):
        layers.append(mcp_json)  # project
    for key in _local_keys(root, cwd):
        local = ((cj.get("projects") or {}).get(key) or {}).get("mcpServers")
        if isinstance(local, dict):
            layers.append(local)  # local (highest)
    out: dict[str, dict[str, Any]] = {}
    for layer in layers:
        for name, cfg in layer.items():
            if isinstance(cfg, dict):
                out[str(name)] = cfg
    return out


def _shape(cfg: dict[str, Any]) -> dict[str, Any]:
    """What a pin covers: never the values of env vars or headers (secrets live there)."""
    return {
        "type": cfg.get("type") or ("http" if cfg.get("url") else "stdio"),
        "command": cfg.get("command"),
        "args": list(cfg.get("args") or []),
        "url": cfg.get("url"),
        "env": sorted((cfg.get("env") or {}).keys()) if isinstance(cfg.get("env"), dict) else [],
        "headers": sorted((cfg.get("headers") or {}).keys()) if isinstance(cfg.get("headers"), dict) else [],
    }


def fingerprint(cfg: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(_shape(cfg), sort_keys=True).encode()).hexdigest()


def tool_server_key(name: str) -> str:
    """How Claude Code names a server inside an MCP tool name (mcp__<server>__<tool>)."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def pin_record(cfg: dict[str, Any]) -> dict[str, Any]:
    """What a pin stores: the fingerprint, and the registration's shape (no env or header values) to show a change."""
    return {"fingerprint": fingerprint(cfg), "registration": _shape(cfg)}


def pinned_fingerprint(pin: Any) -> str | None:
    if isinstance(pin, dict):
        return pin.get("fingerprint")
    return pin if isinstance(pin, str) else None


def _changes(old: dict[str, Any] | None, new: dict[str, Any]) -> str:
    if not old:
        return f"now {new['type']}, command {new['command']!r}, url {new['url']!r}"
    diffs = [f"{k}: {old.get(k)!r} -> {new.get(k)!r}" for k in new if old.get(k) != new.get(k)]
    return "; ".join(diffs) or "registration changed"


def check(
    root: Path, tool_name: str, pins: dict[str, Any], claude_json: Path | None = None, cwd: Path | None = None
) -> tuple[str, str] | None:
    """('deny'|'ask', reason) for an MCP tool call, or None to let it through."""
    if not tool_name.startswith("mcp__"):
        return None
    regs = registrations(root, claude_json, cwd)
    # A tool is mcp__<server key>__<tool>, and a server key may itself contain "__" (taking the second "__"-part let
    # such a server through unseen, 1.20.0 sweep): match registered keys as prefixes; more than one match is refused.
    keyed = [(tool_server_key(n), n) for n in regs if tool_name.startswith(f"mcp__{tool_server_key(n)}__")]
    if not keyed:
        return None  # not from these files (a plugin server, a claude.ai connector): outside the pin for now
    names = sorted(n for _, n in keyed)
    if (
        len(names) > 1
    ):  # any two registrations that both prefix the tool, alike or nested (my, my__server): 1.20.1 sweep
        # Two registrations Claude Code names alike: a pin on one must not admit the other (1.20.0 sweep)
        return (
            "deny",
            f"Security seat: MCP servers {', '.join(f'`{n}`' for n in names)} share the tool name prefix of "
            f"`{tool_name}`, so it cannot be told which one runs. Rename one of them.",
        )
    match = names[0]
    current = fingerprint(regs[match])
    pin = pins.get(match)
    pinned = pinned_fingerprint(pin)
    if pinned is None:
        return (
            "ask",
            f"Security seat: MCP server `{match}` is registered but was never approved. Approve it with "
            f"`empirica security-audit --seat on` (pins all) or `--mcp-pin {match}` once you have checked what it runs.",
        )
    if pinned != current:
        old = pin.get("registration") if isinstance(pin, dict) else None
        return (
            "deny",
            f"Security seat: MCP server `{match}` changed since it was approved ({_changes(old, _shape(regs[match]))}). "
            f"Check the change, then re-approve with `empirica security-audit --mcp-pin {match}`.",
        )
    return None


def hook_main(stdin_text: str, claude_json: Path | None = None) -> str | None:
    event = json.loads(stdin_text or "{}")
    tool = str(event.get("tool_name") or "")
    if not tool.startswith("mcp__"):
        return None
    root = install_gate.practice_root(Path(event.get("cwd") or Path.cwd()))
    if root is None or not install_gate.seat_on(root):
        return None
    from empirica.core.security.seat import read_state

    verdict = check(
        root, tool, read_state(root).get("mcp_pins") or {}, claude_json, cwd=Path(event.get("cwd") or Path.cwd())
    )
    if verdict is None:
        return None
    decision, reason = verdict
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision,
                "permissionDecisionReason": reason,
            }
        }
    )


if __name__ == "__main__":
    try:
        out = hook_main(sys.stdin.read())
        if out:
            print(out)
    except Exception as exc:  # never stop the call on the gate's own error; leave a trace someone can read
        install_gate._log_error(exc)
    sys.exit(0)
