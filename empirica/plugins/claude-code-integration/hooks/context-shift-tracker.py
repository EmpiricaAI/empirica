#!/usr/bin/env python3
"""UserPromptSubmit hook: Track context shifts in epistemic transactions.

Classifies user prompts as:
- SOLICITED: AI asked a question (AskUserQuestion) → user responded
- UNSOLICITED: User initiated a new prompt without being asked

Uses a purely structural signal — no keyword matching:
- sentinel-gate.py sets pending_user_response=True when AskUserQuestion fires
- This hook checks that flag on each UserPromptSubmit event

Counts are stored in the hook_counters file (separate from transaction lifecycle).
POSTFLIGHT reads counters for calibration; next-PREFLIGHT uses them for divergence.
"""

import json
import os
import re
import sys
import tempfile
from pathlib import Path

# Add lib folder to path for shared modules
_lib_path = Path(__file__).parent.parent / "lib"
if str(_lib_path) not in sys.path:
    sys.path.insert(0, str(_lib_path))

from project_resolver import _get_instance_suffix, get_instance_id  # noqa: E402 — after sys.path setup


def _find_transaction_file(claude_session_id: "str | None" = None) -> "Path | None":
    """Find the active transaction file using the same priority as sentinel-gate."""
    instance_id = get_instance_id()
    suffix = _get_instance_suffix()

    # Try 1: active_work file for project_path
    if claude_session_id:
        aw_file = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
        if aw_file.exists():
            try:
                with open(aw_file) as f:
                    pp = json.load(f).get("project_path")
                if pp:
                    candidate = Path(pp) / ".empirica" / f"active_transaction{suffix}.json"
                    if candidate.exists():
                        return candidate
            except Exception:
                pass

    # Try 2: instance_projects mapping
    if instance_id:
        ip_file = Path.home() / ".empirica" / "instance_projects" / f"{instance_id}.json"
        if ip_file.exists():
            try:
                with open(ip_file) as f:
                    pp = json.load(f).get("project_path")
                if pp:
                    candidate = Path(pp) / ".empirica" / f"active_transaction{suffix}.json"
                    if candidate.exists():
                        return candidate
            except Exception:
                pass

    # Try 3: global fallback
    candidate = Path.home() / ".empirica" / f"active_transaction{suffix}.json"
    if candidate.exists():
        return candidate

    return None


def _build_context_usage_output(claude_session_id):
    """Read context window usage from statusline state file.

    Returns a hook output dict with context percentage info, or empty dict.

    The number is labeled unambiguously as USED (it grows toward 100%) —
    practitioners have repeatedly misread a bare "context: 42%" as
    remaining and rushed/deferred work off a miscalibrated budget feeling.
    At high usage the message carries the lossless-compaction reminder so
    self-assessment tracks the actual recovery model, not compaction fear.
    """
    import time as _time

    try:
        suffix = _get_instance_suffix()
        state_file = Path.home() / ".empirica" / f"context_usage{suffix}.json"
        if not state_file.exists():
            return {}

        state = json.loads(state_file.read_text())
        used_pct = state.get("used_percentage", 0)
        state_age = _time.time() - state.get("timestamp", 0)

        if state_age >= 60 or used_pct <= 0:
            return {}

        ctx_msg = f"context: {int(used_pct)}% used"

        # High usage: compaction may be near. State the abundance model
        # affirmatively — the % is informational, not a deadline — so the
        # practitioner keeps working at full quality instead of rushing.
        if used_pct > 80:
            ctx_msg += (
                " | this is a buffer reading, not a deadline. If compaction "
                "comes it's lossless: your logged goals/artifacts/git-notes "
                "persist and bootstrap re-grounds you. Keep working at full "
                "quality and keep logging — the log is the durable copy."
            )

        # At >85% context, advise auto-switching to CWD project
        # if CWD differs from active transaction project
        if used_pct > 85:
            ctx_msg = _maybe_append_project_switch_hint(ctx_msg, claude_session_id)

        return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": ctx_msg}}
    except Exception:
        return {}


def _maybe_append_project_switch_hint(ctx_msg, claude_session_id):
    """Append a project-switch hint to ctx_msg if CWD differs from transaction project."""
    try:
        cwd = str(Path.cwd().resolve())
        tx_file = _find_transaction_file(claude_session_id)
        if tx_file:
            tx_data = json.loads(Path(tx_file).read_text())
            tx_project = tx_data.get("project_path", "")
            if tx_project and str(Path(tx_project).resolve()) != cwd:
                ctx_msg += (
                    f" | CWD project differs from transaction project"
                    f" — project-switch to {Path(cwd).name} when convenient"
                    f" to keep artifacts attributed correctly"
                )
    except Exception:
        pass
    return ctx_msg


def _append_to_output(output, message):
    """Append a message to the hookSpecificOutput additionalContext, or create it."""
    existing = output.get("hookSpecificOutput", {}).get("additionalContext")
    if existing:
        output["hookSpecificOutput"]["additionalContext"] += f" | {message}"
    else:
        output.setdefault("hookSpecificOutput", {})
        output["hookSpecificOutput"]["hookEventName"] = "UserPromptSubmit"
        output["hookSpecificOutput"]["additionalContext"] = message


# Whole words: as substrings, "plan" and "spec" fired on "explanation", "airplane", "inspect", "respect" and "special"
# (goal 546e7c33). A nudge that fires on ordinary words trains the reader to skip it.
_COMPLEX_WORK = re.compile(
    r"\b(?:plan|plans|planning|implement|implementation|implementing|spec|specs|specification|transactions?"
    r"|preflight|artifacts?|epistemic|decompose|complex|multi-step)\b|break this down|how should i approach",
    re.IGNORECASE,
)


#: What makes a prompt planned work for the Sentinel (no out-of-loop budget): a request to plan, specify, implement or break
#: down work. Not Empirica's vocabulary: transaction, preflight, artifact and epistemic are in nearly every prompt here, and
#: with them 29% of typed prompts lost the budget, 19% for those words alone (14 days on one machine, goal b55139fd: David,
#: "I still don't see the trivial tasks not requiring a transaction"). "complex" describes work rather than asking for a
#: plan. _COMPLEX_WORK keeps the wide list for the /epistemic-transaction nudge, which only suggests.
# The 1.17.18 word-match: it over-fires on mentions, which only removes the discipline budget (the safe side). Two
# request-shape rewrites in the 1.17.19 sweep each opened new misses and false positives, so it stays until a matcher is
# measured on real prompts (goal 5d950388). One narrow exclusion: a file name (plan.md, docs/spec.md); bounded, so linear.
#: Planned work, measured on real prompts (goal 5d950388, 2026-11-30): 240 sampled from 11,069 distinct prompts on David's
#: machine, labelled by two independent labellers (agreement 0.95, kappa 0.89), 195 agreed. The word-match alone caught 3
#: of 66 planned prompts (recall 0.05, precision 0.43). Adding requests to carry out work, by a leading verb that does not
#: also start small tasks (no fix/add/update/write/make/create) or a go-ahead phrase, scored on the half it was not shaped
#: on: precision 0.88, recall 0.20, against 0.00 and 0.00; over all agreed prompts 0.68 and 0.32. It flags 10 of 129 prompts
#: that were not planned work (the word-match: 4), which only asks for a PREFLIGHT, the safe side.
_PLAN_REQUEST = re.compile(
    r"\b(?:plan|plans|planning|implement|implementation|implementing|spec|specs|specification|decompose|multi-step)\b"
    r"(?![.\w]{0,40}\.(?:md|txt|ya?ml|json)\b)"
    r"|break this down|how should i approach"
    # [^\S\n]* after the boundary (any space but a newline, NBSP included), not \s*: \s also matches newlines, so each
    # newline of a blank run started a scan across the rest of it (16,000 newlines took 30 s, the hook's timeout; 1.17.21
    # sweep). The last newline is the boundary.
    r"|(?:^|[.!?\n][^\S\n]*)(?:ok(?:ay)?[, ]+|yes[, ]+|great[, ]+|please[^\S\n]+|now[^\S\n]+|then[^\S\n]+|let'?s[^\S\n]+)*"
    r"(?:build|refactor|ship|release|publish|migrate|wire|set up|rework|rewrite|port|"
    r"continue|proceed|go (?:ahead|on)|carry on|work on|do (?:the|all)|start (?:on|with)|tackle|finish)\b"
    r"|\bgo ahead\b|\bnext goals?\b",
    re.IGNORECASE,
)


def _mark_plan_shaped(prompt: str, claude_session_id: str | None = None, cwd: str | None = None) -> None:
    """Keep the Sentinel's plan-shaped flag in step with the latest prompt (core/sentinel_discipline.py, goal 543fd1c6): in
    discipline mode, planned or multi-step work gets no out-of-loop budget. Loaded by file path; never raises."""
    try:
        import importlib.util

        from empirica.utils.session_resolver import InstanceResolver

        spec = importlib.util.find_spec("empirica")
        if spec is None or not spec.submodule_search_locations:
            return
        path = Path(next(iter(spec.submodule_search_locations))) / "core" / "sentinel_discipline.py"
        module_spec = importlib.util.spec_from_file_location("_empirica_sentinel_discipline", path)
        if module_spec is None or module_spec.loader is None:
            return
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        # The practice found the way the gate finds it (decision_record.project_path_for), so the mark and the ledger share
        # a key when there is no instance id (goal c6a1fdca).
        root = module._decision_record().project_path_for(claude_session_id, cwd or os.getcwd())
        module.mark_plan_shaped(InstanceResolver.instance_suffix(), bool(_PLAN_REQUEST.search(prompt)), root)
    except Exception:
        pass


def _build_no_transaction_nudge(hook_input):
    """Build a skill nudge message when no active transaction exists."""
    skill_nudge = (
        "no active transaction — open one with PREFLIGHT before praxic work (declare "
        "`claims` if you are already grounded); /empirica-constitution is the index if "
        "you are unsure which Empirica skill fits"
    )

    user_prompt = str(hook_input.get("prompt") or "")  # null prompt crashed the regex (goal befb499f)
    if _COMPLEX_WORK.search(user_prompt):
        skill_nudge += " | complex work detected — consider /epistemic-transaction for structured decomposition"

    return skill_nudge


def _atomic_write_counters(counters, counters_path):
    """Atomically write counters dict to counters_path."""
    fd, tmp = tempfile.mkstemp(dir=str(counters_path.parent))
    try:
        with os.fdopen(fd, "w") as tf:
            json.dump(counters, tf, indent=2)
        os.replace(tmp, str(counters_path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _get_reminder_turns(tx_path):
    """Read configurable artifact reminder turn threshold from project config."""
    reminder_turns = 15
    try:
        import yaml

        for cfg_path in [
            tx_path.parent.parent / ".empirica-project" / "PROJECT_CONFIG.yaml",
            tx_path.parent.parent / "PROJECT_CONFIG.yaml",
        ]:
            if cfg_path.exists():
                with open(cfg_path) as f:
                    cfg = yaml.safe_load(f) or {}
                reminder_turns = int(cfg.get("transaction", {}).get("log_artifacts_reminder_turns", reminder_turns))
                break
    except Exception:
        pass
    return reminder_turns


def _check_artifact_reminder(tx, tx_path, counters, counters_path, output):
    """Check if an artifact reminder should be emitted for this transaction.

    Mutates output and counters in-place if a reminder is needed.
    """
    tool_calls = counters.get("tool_call_count", 0)
    reminder_turns = _get_reminder_turns(tx_path)

    if tool_calls < reminder_turns or counters.get("artifact_reminded"):
        return

    try:
        tx_id = tx.get("transaction_id")
        session_id = tx.get("session_id")
        if not (tx_id and session_id):
            return

        sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent.parent))
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        cursor = db.conn.cursor()
        total = 0
        for table in (
            "project_findings",
            "project_unknowns",
            "project_dead_ends",
            "mistakes_made",
            "assumptions",
            "decisions",
        ):
            try:
                cursor.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE session_id = ? AND transaction_id = ?", (session_id, tx_id)
                )
                total += cursor.fetchone()[0]
            except Exception:
                pass
        db.close()

        if total != 0:
            return

        goal_hint = _get_goal_hint(tx_id)
        reminder = (
            f"Artifact reminder: {tool_calls} tool calls, 0 artifacts logged "
            f"in this transaction.{goal_hint} "
            f"Commands: finding-log, decision-log, assumption-log, unknown-log"
        )
        _append_to_output(output, reminder)

        counters["artifact_reminded"] = True
        _atomic_write_counters(counters, counters_path)
    except Exception:
        pass


def _get_goal_hint(tx_id):
    """Get a goal-aware hint for the artifact reminder."""
    try:
        sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent.parent))
        from empirica.data.session_database import SessionDatabase

        cursor2 = SessionDatabase().conn.cursor()
        cursor2.execute(
            """
            SELECT objective, scope FROM goals
            WHERE transaction_id = ? AND status = 'in_progress'
            LIMIT 1
        """,
            (tx_id,),
        )
        row = cursor2.fetchone()
        if row:
            scope = json.loads(row[1]) if row[1] else {}
            breadth = scope.get("breadth", 0.3)
            if breadth >= 0.5:
                return f" Working on '{row[0][:50]}...' (breadth {breadth}) — decisions and assumptions are likely worth capturing."
            return f" Working on '{row[0][:50]}...' — at minimum log a finding."
    except Exception:
        pass
    return ""


def _refresh_presence(claude_session_id):
    """Best-effort per-turn presence refresh: re-stamp last_heartbeat=now so the
    persistent-service heartbeat emitter keeps forwarding a NON-STALE record to
    cortex.

    session-init writes presence once at session start; without a per-turn
    refresh the record goes stale after the active window (180s) and a live
    session stops emitting — the mesh's busy/free/blocked active-state signal
    goes dark on any session older than 3 minutes. `practitioner write` resolves
    ai_id / location / empirica-session / active-transaction from the running
    context, so only --session is needed. Fire-and-forget (detached Popen) so it
    never adds latency to — or fails — the user turn.

    We also re-supply --session-pid (this hook is spawned by Claude Code, so
    getppid() is CC): it makes the per-turn refresh self-healing for the daemon's
    liveness anchor — any session that emits a prompt gets its session_pid set or
    corrected, even one created before the anchor existed. (write_presence also
    preserves an existing anchor across rewrites, so this is belt-and-suspenders.)
    A prompt submission also means the practitioner is active again, so this
    naturally clears any status=blocked the AskUserQuestion gate stamped.
    """
    if not claude_session_id:
        return
    try:
        import subprocess

        subprocess.Popen(
            [
                "empirica",
                "practitioner",
                "write",
                "--session",
                claude_session_id,
                "--session-pid",
                str(os.getppid()),
                "--output",
                "json",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def _clear_pane_waiting() -> None:
    """Clear this cockpit pane's waiting mark, if one is set (pane_waiting.py beside this hook). One stat when none is.

    Claude Code has no hook for a permission dialog or a question being answered, so whatever the pane does next clears it. The
    same function is copied into each hook that clears; tests/test_cockpit_pane_waiting.py keeps the copies identical."""
    import os
    from pathlib import Path

    pane = os.environ.get("TMUX_PANE", "")
    if not pane.startswith("%"):
        return
    try:
        import zlib  # not hashlib: 1.8 ms to import on every hook call, against 0.05 ms

        sock = os.environ.get("TMUX", "").split(",")[0]  # per tmux server: pane numbers repeat across servers
        name = f"{zlib.crc32(sock.encode()):08x}_{pane[1:]}" if sock else pane[1:]
        if not (Path.home() / ".empirica" / "pane_waiting" / name).exists():  # inside the try: a stat can raise
            return
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "_empirica_pane_waiting", Path(__file__).with_name("pane_waiting.py")
        )
        if spec is not None and spec.loader is not None:
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.clear_if_waiting(pane)
    except Exception:
        pass


#: How the harness opens a message it injects on its own behalf (a background task, a monitor event): not a person's prompt.
_NOTIFICATION_STARTS = ("<task-notification>", "[SYSTEM NOTIFICATION")


def main():
    _clear_pane_waiting()
    try:
        hook_input = json.loads(sys.stdin.read() or "{}")
    except ValueError:  # a malformed hook payload must not crash the prompt (ecodex sweep, goal befb499f)
        hook_input = {}
    if not isinstance(hook_input, dict):
        hook_input = {}
    claude_session_id = hook_input.get("session_id")
    prompt = str(hook_input.get("prompt") or "")
    # A task notification wakes the AI (so presence and the context gauge still apply) but nobody wrote it: it is not a
    # context shift, not a plan, and not a turn for the artifact reminder. Counted as an unsolicited prompt it inflated
    # the context-shift tally PREFLIGHT reports (goal 3fcde812: notifications outnumber prompts on this seat).
    is_notification = prompt.lstrip().startswith(_NOTIFICATION_STARTS)
    if not is_notification:
        _mark_plan_shaped(prompt, claude_session_id, hook_input.get("cwd"))

    # Keep practitioner presence fresh each turn (the mesh active-state signal) —
    # best-effort, non-blocking. See _refresh_presence.
    _refresh_presence(claude_session_id)

    # Context window monitoring
    output = _build_context_usage_output(claude_session_id)
    if is_notification:
        print(json.dumps(output))
        return

    tx_path = _find_transaction_file(claude_session_id)
    if not tx_path:
        # No active transaction — suggest constitution skill for orientation
        _append_to_output(output, _build_no_transaction_nudge(hook_input))
        print(json.dumps(output))
        return

    try:
        with open(tx_path) as f:
            tx = json.load(f)

        if tx.get("status") != "open":
            print(json.dumps({}))
            return

        # READ-MODIFY-WRITE the hook counters file (hook-owned, no race with POSTFLIGHT)
        from empirica.utils.session_resolver import hook_counters_path_for_transaction

        counters_path = hook_counters_path_for_transaction(tx_path)
        counters = {}
        if counters_path.exists():
            try:
                with open(counters_path) as f:
                    counters = json.load(f)
            except Exception:
                counters = {}

        was_solicited = counters.pop("pending_user_response", False)
        if was_solicited:
            counters["solicited_prompt_count"] = counters.get("solicited_prompt_count", 0) + 1
        else:
            counters["unsolicited_prompt_count"] = counters.get("unsolicited_prompt_count", 0) + 1

        _atomic_write_counters(counters, counters_path)

        # Artifact reminder check
        _check_artifact_reminder(tx, tx_path, counters, counters_path, output)

    except Exception:
        pass

    print(json.dumps(output))


if __name__ == "__main__":
    main()
