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


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    try:
        from empirica.core import source_prompt as sp
    except Exception:
        return 0
    tool = payload.get("tool_name") or ""
    tool_input = payload.get("tool_input") or {}
    session = payload.get("session_id") or ""
    try:
        read = sp.read_from_tool(tool, tool_input)
        if read:
            sp.record(session, "read", read)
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
