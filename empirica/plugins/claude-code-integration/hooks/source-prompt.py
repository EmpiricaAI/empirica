#!/usr/bin/env python3
"""Sources at the moment they arise (goal 26056aa1, David 2026-12-03: prompt now, check at POSTFLIGHT).

PostToolUse. Records what this conversation reads (Read, WebFetch, WebSearch), so a log command can suggest what an
artifact came from; and when a document is produced (a Write that creates a document file outside code and scratch
folders, an Artifact publish, a Claude Docs create), records it and tells the model the exact command that registers
it as a source. POSTFLIGHT lists produced documents still unregistered.

The notice goes in additionalContext, the channel that reaches the model. Never fails the tool call: any error is
swallowed after the record attempt, because a missing prompt costs less than a broken tool.
"""

from __future__ import annotations

import json
import sys


def _core_module(name: str):
    """empirica.core.<name>, loaded from its file: importing it through the package runs empirica.core's __init__
    (about 20 ms of context_budget and logging) on every matched tool call, and this module needs none of it."""
    import importlib.util

    spec = importlib.util.find_spec("empirica")  # locates the package without executing its __init__
    if spec is None or not spec.submodule_search_locations:
        raise ImportError("empirica not installed")
    path = __import__("pathlib").Path(next(iter(spec.submodule_search_locations))) / "core" / f"{name}.py"
    mod_spec = importlib.util.spec_from_file_location(f"_empirica_{name}", path)
    if mod_spec is None or mod_spec.loader is None:
        raise ImportError(str(path))
    module = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(module)
    return module


def _source_prompt():
    return _core_module("source_prompt")


def _feed_docs_pane(tool: str, tool_input: dict) -> None:
    """A markdown file written inside a tmux cockpit goes to the docs pane (goal d7e52f5f). Loaded only when the cheap
    conditions hold, so every other tool call pays one string test; it starts a detached child and never waits."""
    import os

    try:  # all of it: a payload of an odd shape must never make this hook exit non-zero (the v1.20.1 hook returned 0)
        if tool not in ("Write", "Edit") or not os.environ.get("TMUX_PANE") or not isinstance(tool_input, dict):
            return
        if not str(tool_input.get("file_path") or "").lower().endswith(".md"):
            return
        feed = _core_module("docs_feed")
        path = feed.should_feed(tool, tool_input, os.environ)
        if path:
            feed.start_feed(path)
    except Exception:
        return


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    if not isinstance(payload, dict):  # a list, a string or null: nothing here to read
        return 0
    try:
        sp = _source_prompt()
    except Exception:
        return 0
    tool = payload.get("tool_name")
    tool = tool if isinstance(tool, str) else ""
    tool_input = payload.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    session = payload.get("session_id") or ""
    _feed_docs_pane(tool, tool_input)
    try:
        read = sp.read_from_tool(tool, tool_input)
        if read:
            # the tool says whether it may have been signed in; the working folder, which practice it was read for
            sp.record(session, "read", read, tool=tool, cwd=payload.get("cwd"))
            return 0
        produced = sp.produced_from_tool(tool, tool_input, payload.get("tool_response"))
        if not produced:
            return 0
        sp.record(session, "produced", produced, tool=tool)
        text = (
            f"📎 You produced a document: {produced}. Register it as a source, so it is found, cited and shown later "
            f"(POSTFLIGHT lists produced documents still unregistered):\n  {sp.register_command(produced)}\n"
            "Add --description with what it is for. If it is not a source (a scratch or throwaway file), give the reason "
            "at POSTFLIGHT under source_exemptions."
        )
    except Exception:
        return 0
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
