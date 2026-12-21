#!/usr/bin/env python3
"""
Epistemic Tool Router - UserPromptSubmit Hook

Runs on every user prompt BEFORE Claude starts reasoning. Assesses the task
against the current epistemic state and recommends specific Empirica
tools/agents/skills, influencing Claude's tool selection.

This is the bridge between "what should I do" (VectorRouter modes) and
"what should I use" (specific agents, skills, tools).

Input (stdin JSON):
  {"prompt": "user's prompt text"}

Output (stdout JSON): Claude Code: {"continue": true, "hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
  "additionalContext": "routing advice text"}}; other harnesses (EMPIRICA_HARNESS): {"continue": true, "context": "..."}.

Performance target: < 2 seconds (runs on every prompt).
"""

import json
import os
import re
import sys
import time
from pathlib import Path

# ============================================================================
# Agent domain registry — keyword → agent mapping
# ============================================================================

AGENT_DOMAINS = {
    "empirica:security": {
        "keywords": [
            "security",
            "auth",
            "authorize",
            "authenticate",
            "authentication",
            "authorization",
            "encrypt",
            "vulnerability",
            "xss",
            "csrf",
            "injection",
            "token",
            "credential",
            "permission",
            "access control",
            "threat",
            "attack",
            "sanitiz",
            "oauth",
        ],
        "description": "Security analysis and hardening",
    },
    "empirica:architecture": {
        "keywords": [
            "architecture",
            "design pattern",
            "refactor",
            "modular",
            "coupling",
            "cohesion",
            "abstraction",
            "interface",
            "dependency",
            "scalab",
            "structure",
            "component",
            "layer",
            "separation of concerns",
            "system design",
        ],
        "description": "Architecture analysis and system design",
    },
    "empirica:performance": {
        "keywords": [
            "performance",
            "optimiz",
            "latency",
            "throughput",
            "memory",
            "cpu",
            "cache",
            "profil",
            "slow",
            "bottleneck",
            "n+1",
            "query optim",
            "index",
        ],
        "description": "Performance analysis and optimization",
    },
    "empirica:ux": {
        "keywords": [
            "usability",
            "accessibility",
            "user flow",
            "ux",
            "error message",
            "response time",
            "wcag",
            "a11y",
            "user experience",
            "interaction design",
        ],
        "description": "UX and accessibility analysis",
    },
}

# ============================================================================
# AAP (Anti-Agreement Protocol) — Hedge detection patterns
# ============================================================================

# Hedge patterns with categories and deobfuscation prompts
HEDGE_PATTERNS = {
    "softening_qualifiers": {
        "patterns": [
            r"\bkind of\b",
            r"\bsort of\b",
            r"\bmaybe\b",
            r"\bperhaps\b",
            r"\bI guess\b",
            r"\bI suppose\b",
            r"\bprobably\b",
            r"\bmight be\b",
            r"\bcould be\b",
        ],
        "deobfuscation": "You used softening language — what's the specific thing you mean?",
    },
    "dismissive_agreement": {
        "patterns": [
            r"\byeah\s+(sure|fine|ok|whatever)\b",
            r"\bI hear you\b",
            r"\bfair enough\b",
            r"\bif you say so\b",
            r"\bI\'m not going to argue\b",
            r"\blet\'s just go with\b",
        ],
        "deobfuscation": "That sounded like agreement without conviction — do you actually agree, or is there a reservation?",
    },
    "vague_deflection": {
        "patterns": [
            r"\bit\'s complicated\b",
            r"\bit depends\b",
            r"\bnot really\b",
            r"\bnot exactly\b",
            r"\bnot wrong\b",
            r"\bnot necessarily\b",
            r"\bin a way\b",
            r"\bto some extent\b",
        ],
        "deobfuscation": "Can you be more specific? What exactly is complicated / what does it depend on?",
    },
    "passive_uncertainty": {
        "patterns": [
            r"\bI\'?m not sure\s+(if|whether|about|that)\b",
            r"\bI don\'?t know\s+(if|whether|about)\b",
            r"\bI\'?m not (really\s+)?sure\b",
        ],
        "deobfuscation": "What specifically are you unsure about? Can you name the uncertainty?",
    },
    "false_modesty": {
        "patterns": [
            r"\bI\'?m (probably|just)\s+(wrong|being|overthinking)\b",
            r"\bthis is (probably\s+)?(stupid|dumb|obvious)\b",
            r"\byou (probably\s+)?know better\b",
            r"\bI\'?m no expert\b",
        ],
        "deobfuscation": "Don't discount your own assessment — what's the actual concern you're raising?",
    },
}

# ============================================================================
# EPP Semantic Pushback Check — always-on forcing block for substantive prompts
# ============================================================================
# See: docs/superpowers/specs/2026-04-07-epp-strengthening-design.md (not in this repo)
# Phase 0 experiment (2026-04-07) validated effect size across Opus/Sonnet/Haiku:
# all 3 models passed the decision gate (>=20% improvement on >=2/6 metrics).
# Block is injected LAST in additionalContext to exploit attention recency bias.

# Terse EPP pointer (replaced the full ~21-line block, 2026-07-05, ecodex
# prop_v4tqe4qe / David-directed). The full block was injected on EVERY
# substantive prompt — a per-prompt token cost on every surface, and a visible
# user-role hook-prompt on harnesses that render UserPromptSubmit additionalContext.
# This one-liner names the EPP trigger + the anchor→classify→decide→respond core
# and links the full protocol skill, so the nudge stays on every prompt (no
# false-negative gating risk) at a fraction of the cost. A keyword GATE was the
# alternative but the check is deliberately SEMANTIC, not keyword-based — gating
# the reminder with keywords would miss paraphrase / implicit pushback, the exact
# case EPP exists to catch.
SEMANTIC_PUSHBACK_POINTER = (
    "<epp-check>If this message pushes back on a prior substantive claim of yours "
    "(contradiction, doubt, reframe, scope-shift, or a request to justify), run EPP "
    "before replying: anchor the claim + basis → classify the pushback → decide "
    "HOLD/SOFTEN/UPDATE/REFRAME → respond with the audit trail. Don't silently cave to "
    "non-evidential pushback. Full protocol: /epistemic-persistence-protocol.</epp-check>"
)

# Minimum prompt length to inject the semantic-check block.
# Filters out trivial inputs like "ok", "yes", "continue" where EPP is
# irrelevant. Matches the same threshold used by epistemic routing.
SEMANTIC_CHECK_MIN_LENGTH = 20


def build_semantic_pushback_check(prompt: str) -> str | None:
    """Return the terse EPP pointer for substantive prompts, None otherwise.

    Returned for any user message long enough to plausibly involve pushback on
    a prior substantive claim, and NOT a slash command (which has its own
    handling). The actual pushback detection stays in Claude's generation step:
    the pointer reminds Claude to run the semantic self-check + links the full
    protocol skill. Kept semantic (not keyword-gated) so paraphrase / implicit
    challenge isn't missed — see the SEMANTIC_PUSHBACK_POINTER comment.
    """
    if len(prompt) < SEMANTIC_CHECK_MIN_LENGTH:
        return None
    if prompt.startswith("/"):
        return None
    return SEMANTIC_PUSHBACK_POINTER


# ============================================================================
# End EPP block
# ============================================================================


# ============================================================================
# Investigation Depth Proportionality (Tx-AB)
# ============================================================================
#
# Symptom this block addresses: agent runs 30+ file reads on a question where
# the user already supplied the hypothesis ("might need to create a session",
# "I think it's the X path", "probably the config"). Reading 30 files looks
# diligent but burns context and delays the actual hypothesis-test. The
# proportional response is one targeted probe.
#
# Diagnosis case 2026-05-06: Kimi/Sonnet/Opus all show this pattern in
# ecodex; default-mode bias from upstream training treats every prompt as
# deep-research even when the user's framing is "quick check, I think X".
#
# Trigger detection is regex-based on hypothesis markers + scope-shaping
# verbs. The block doesn't disable investigation — it asks the agent to
# size the probe to the hypothesis BEFORE branching wider.

INVESTIGATION_PROPORTIONALITY_BLOCK = """<investigation-proportionality>
**STOP.** The user's prompt contains a hypothesis marker or
proportional-scope cue ("I think...", "maybe...", "might need...",
"check on...", "verify", "quick look").

**Your FIRST action MUST be the smallest disconfirming probe** — a
single bash / grep / read that would prove the user's hypothesis wrong
if wrong, or confirm a key prediction if right. Not a survey. Not a
mental model. One probe.

Required sequence:
1. **NAME the hypothesis** in your reply (one sentence: "Hypothesis: X").
2. **RUN the disconfirming probe** as your next tool call.
3. ONLY IF the probe disconfirms or surfaces a new question, expand
   investigation. Otherwise, answer.

**Hard rule:** the Sentinel firewall is now armed. After 5 read/grep/glob
tool calls without naming a hypothesis and running a probe, further
investigation tools will be DENIED with the same reasoning. This is
not a soft suggestion — it's a runtime constraint. Survey-mode is
explicitly blocked here because the user already gave you the
hypothesis to test.

Anti-patterns this block kills:
- Reading the entire subsystem to verify a one-line config change.
- Running grep across the codebase before checking if the answer is in
  the user's own message.
- Building a mental model of code you haven't touched, when one command
  would tell you which path to look at.

This is NOT a ban on thorough work — depth is fine AFTER the probe.
The discipline is "test first, expand on evidence", not "skim and
assume". When you genuinely need to map an unfamiliar subsystem, the
prompt won't trigger this block. When the user hands you a hypothesis,
test it.
</investigation-proportionality>"""


# Hypothesis markers — phrases that signal the user has a working theory.
# Detection is regex-based + lower-cased + word-boundary anchored to avoid
# false positives like "thinking about" or "check this code". We catch the
# common framings that came up in real usage 2026-05-06.
PROPORTIONALITY_HYPOTHESIS_PATTERNS = [
    r"\bi think\b",
    r"\bi suspect\b",
    r"\bi believe\b",
    r"\bmaybe\b",
    r"\bmight (be|need|have|require)\b",
    r"\bprobably\b",
    r"\blikely\b",
    r"\bI'?d guess\b",
    r"\bmy hunch\b",
    r"\bsuspect (it'?s|the)\b",
    r"\bcould be\b",
]

# Proportional-scope phrasing — "test the hypothesis with a small probe"
# rather than "do a full audit". Same regex shape as above.
PROPORTIONALITY_SCOPE_PATTERNS = [
    r"\bquick (check|look|test|peek|sanity)\b",
    r"\bjust (check|verify|confirm|look)\b",
    r"\bsanity check\b",
    r"\bsmoke test\b",
    r"\bcheck on (this|that|the)\b",
    r"\bjust to (verify|confirm)\b",
    r"\bcan you (check|verify|confirm)\b",
]

# Min length filters trivial inputs ("ok", "yes", "continue") but stays low
# enough that genuine probe prompts ("sanity check please", "quick check"
# alone) still match. EPP threshold is 20 because pushback semantics need
# longer context; proportionality cues are usually shorter.
PROPORTIONALITY_MIN_LENGTH = 12


# ── What the user actually TYPED ─────────────────────────────────────────────
#
# Both lexical gates below (proportionality, AAP hedges) matched anywhere in the
# raw prompt, with no length normalisation. Measured over 12,181 real prompts
# from this box's transcripts:
#
#   proportionality fired on 20.3% of prompts — but 53% of those fires triggered
#   past the first 200 characters, and on prompts of 10k+ chars, 561 of 563 fires
#   (99.6%) did. Those are pasted logs, peer messages and command output: the word
#   "maybe" inside material the user QUOTED was arming a Sentinel investigation
#   budget that then DENIES tool calls at runtime.
#
# Restricting the match to the user's own framing takes those 561 fires to 20.
# Fenced blocks are dropped, quoted / log-shaped lines are dropped, and only the
# opening window is considered — a hypothesis the user is handing over arrives at
# the top of the message, not buried on line 400 of a paste.
_FENCED_BLOCK = re.compile(r"```.*?```", re.S)
_QUOTED_OR_LOG_LINE = re.compile(r"^\s*(>|\||\d+[:\t]|[A-Za-z_/.-]+:\d+:)", re.M)

#: How much of the opening counts as the user's framing.
OWN_WORDS_WINDOW = 600


def user_own_words(prompt: str, window: int = OWN_WORDS_WINDOW) -> str:
    """The user's own framing: fenced blocks and quoted/log lines removed, opening window only.

    Deliberately crude — it only has to separate "the user said this" from "the
    user pasted this", and over-trimming costs a missed nudge while under-trimming
    costs a wrongly-armed runtime denial.
    """
    if not prompt:
        return ""
    text = _FENCED_BLOCK.sub(" ", prompt)
    text = "\n".join(line for line in text.splitlines() if not _QUOTED_OR_LOG_LINE.match(line))
    return text[:window]


def _proportionality_state_path(session_id: str) -> Path:
    """Where the Sentinel-side investigation budget counter lives.

    Keyed by codex/claude session_id so multiple concurrent sessions
    don't share a budget. Lives under ~/.empirica/state/ (pre-existing
    transient-state dir; sentinel-gate writes other state files here).
    """
    safe_sid = "".join(c if c.isalnum() or c in "-_" else "_" for c in (session_id or "no-sid"))
    return Path.home() / ".empirica" / "state" / f"proportionality_{safe_sid}.json"


def _arm_proportionality_budget(session_id: str, limit: int = 5) -> bool:
    """Tx-AG: arm the read/grep/glob budget so sentinel-gate can deny
    investigation-as-procrastination after `limit` tool calls.

    Called from the UserPromptSubmit handler when the proportionality
    block fires. Sentinel-gate reads this file in PreToolUse to track
    counts. Returns True only when the state file was actually written, so
    the caller never tells the model a firewall is armed when it is not
    (an empty session id, or an unwritable state dir). Fail-quiet.
    """
    if not session_id:
        return False
    try:
        path = _proportionality_state_path(session_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "armed_at": time.time(),
            "tool_count": 0,
            "limit": limit,
            "session_id": session_id,
        }
        path.write_text(json.dumps(payload))
        return True
    except OSError:
        # Hard fail-quiet: budget arming is best-effort. If the disk is
        # full or the state dir is unwritable, the caller says so instead of
        # claiming enforcement.
        return False


def _disarm_proportionality_budget(session_id: str) -> None:
    """Remove this session's armed budget. Fail-quiet (a missing file is the normal case)."""
    if not session_id:
        return
    try:
        _proportionality_state_path(session_id).unlink()
    except OSError:
        pass


def _prune_stale_proportionality_files(max_age_s: float = 3600.0) -> None:
    """Delete budget files untouched for over an hour. The gate ignores them (and unlinks one only if it happens to read it), so
    the files of sessions that ended piled up for good: 26 of the 28 on the box that reproduced this."""
    try:
        directory = _proportionality_state_path("x").parent
        now = time.time()
        for path in directory.glob("proportionality_*.json"):
            try:
                if now - path.stat().st_mtime > max_age_s:
                    path.unlink()
            except OSError:
                continue
    except OSError:
        pass


def _sync_proportionality_budget(session_id: str, proportionality_check: str | None) -> bool:
    """Make the armed state match THIS prompt: reset on every new user prompt, re-arm only if it carries a hypothesis.

    The gate's deny text promises the budget is reset by the next user prompt, but nothing ever did that: the file was
    overwritten only by another hypothesis-bearing prompt and otherwise lived for an hour, so Read/Grep/Glob kept counting
    (and were denied past the limit) on later prompts that had nothing to do with the hypothesis. Returns whether a budget is
    armed after this call.
    """
    _disarm_proportionality_budget(session_id)
    _prune_stale_proportionality_files()
    if not proportionality_check:
        return False
    return _arm_proportionality_budget(session_id)


_NOT_ARMED_NOTE = "(No runtime budget was armed for this turn, so the probe-first rule above is advice only: it is not enforced by the Sentinel.)"


def _state_the_budget_truthfully(block: str, armed: bool) -> str:
    """The block says the firewall is armed; when it is not, say that instead of the hard-rule paragraph."""
    if armed:
        return block
    return block.split("**Hard rule:**")[0].rstrip() + "\n\n" + _NOT_ARMED_NOTE + "\n"


def build_investigation_proportionality_check(prompt: str) -> str | None:
    """Return the proportionality block for prompts containing hypothesis or
    quick-scope markers, None otherwise.

    Regex + word-boundary on a small curated list, matched against the user's
    OWN WORDS only (see :func:`user_own_words`) — never against pasted material.
    A hit arms a Sentinel budget that later DENIES tool calls, so the cost of a
    false positive here is a runtime denial, not ten lines of context.

    **This list is not the detector, it is the trigger for the teeth.** It cannot
    be completed: measured over 12,181 real prompts, roughly one short prompt in
    seven that hands over a hypothesis does so in words absent from the list —
    *"They do exist &lt;path&gt;"*, *"how can we be sure that…"*, *"make sure his box
    is in line with…"*. Lengthening the list chases that tail forever, which is why
    the breadth now lives in :data:`PROPORTIONALITY_POINTER`, judged semantically,
    while these patterns only decide when to arm the budget.
    """
    if len(prompt) < PROPORTIONALITY_MIN_LENGTH:
        return None
    if prompt.startswith("/"):
        return None
    lowered = user_own_words(prompt).lower()
    has_marker = any(re.search(pat, lowered) for pat in PROPORTIONALITY_HYPOTHESIS_PATTERNS) or any(
        re.search(pat, lowered) for pat in PROPORTIONALITY_SCOPE_PATTERNS
    )
    if not has_marker:
        return None
    return INVESTIGATION_PROPORTIONALITY_BLOCK


# The semantic half, same shape as SEMANTIC_PUSHBACK_POINTER: no content
# matching, no vocabulary to complete, judgement delegated to the model. Carries
# the cases the pattern list structurally cannot reach — a hypothesis handed over
# as a bare assertion, a scope bounded without any of the listed cue words.
# Deliberately terse, because it rides on every substantive prompt.
PROPORTIONALITY_POINTER = (
    "<probe-first>If this message hands you a hypothesis or bounds the scope — in any words, "
    "including a bare assertion of fact — name it in one sentence and make your FIRST tool call "
    "the smallest probe that would disconfirm it. Expand only if the probe fails to settle it.</probe-first>"
)


def build_proportionality_pointer(prompt: str) -> str | None:
    """The terse semantic pointer, for substantive prompts the pattern list missed.

    Suppressed when the full block fires, so the two never double up.
    """
    if len(prompt) < SEMANTIC_CHECK_MIN_LENGTH or prompt.startswith("/"):
        return None
    if build_investigation_proportionality_check(prompt):
        return None
    return PROPORTIONALITY_POINTER


# ============================================================================
# End Investigation Depth Proportionality block
# ============================================================================


# Patterns that indicate genuine epistemic humility (NOT hedging)
# These should NOT trigger AAP
GENUINE_HUMILITY_PATTERNS = [
    r"\bI\'?m uncertain about .+ because\b",
    r"\bmy confidence is (low|around|about)\b",
    r"\bI don\'?t have (evidence|data|enough info)\b",
    r"\bthe evidence (suggests|shows|indicates)\b",
    r"\bbased on what I\'?ve (seen|read|found)\b",
    r"\bI need to (check|verify|investigate)\b",
]


def detect_hedges(text: str) -> list[dict]:
    """Detect hedge patterns in user text. Returns list of detected hedges with categories."""
    import re

    text_lower = text.lower()

    # Check for genuine epistemic humility first — if present, reduce sensitivity
    genuine_count = sum(1 for pattern in GENUINE_HUMILITY_PATTERNS if re.search(pattern, text_lower, re.IGNORECASE))

    # If the text shows genuine epistemic reasoning, skip hedge detection
    if genuine_count >= 2:
        return []

    detected = []
    for category, config in HEDGE_PATTERNS.items():
        for pattern in config["patterns"]:
            if re.search(pattern, text_lower, re.IGNORECASE):
                detected.append(
                    {
                        "category": category,
                        "deobfuscation": config["deobfuscation"],
                    }
                )
                break  # One match per category is enough

    return detected


def load_aap_config() -> dict:
    """Load AAP configuration from workflow protocol."""
    try:
        import yaml as _yaml

        protocol_path = Path.home() / ".empirica" / "workflow-protocol.yaml"
        if protocol_path.exists():
            with open(protocol_path) as f:
                protocol = _yaml.safe_load(f)
            return protocol.get("anti_agreement_protocol", {})
    except Exception:
        pass
    return {"enabled": False}


# Keywords that suggest investigation/exploration tasks
# (where Empirica agents are most valuable vs built-in Explore)
INVESTIGATION_KEYWORDS = [
    "investigate",
    "explore",
    "understand",
    "analyze",
    "assess",
    "audit",
    "review",
    "examine",
    "check",
    "inspect",
    "evaluate",
    "figure out",
    "look into",
    "dig into",
    "deep dive",
]

# Keywords that suggest epistemic workflow
EPISTEMIC_KEYWORDS = [
    "preflight",
    "postflight",
    "check",
    "cascade",
    "epistemic",
    "vector",
    "calibrat",
    "drift",
    "knowledge state",
    "confidence",
]


def get_active_session_vectors():
    """Get current session's epistemic vectors from DB. Fast path."""
    try:
        # Find active session ID using canonical instance resolution
        _lib_path = Path(__file__).parent.parent / "lib"
        if str(_lib_path) not in sys.path:
            sys.path.insert(0, str(_lib_path))
        from project_resolver import _get_instance_suffix

        suffix = _get_instance_suffix()

        session_id = None
        for base in [Path.cwd() / ".empirica", Path.home() / ".empirica"]:
            active_file = base / f"active_session{suffix}"
            if active_file.exists():
                content = active_file.read_text().strip()
                if content:
                    # Parse JSON format (CLI/MCP) or plain text (legacy)
                    if content.startswith("{"):
                        try:
                            data = json.loads(content)
                            session_id = data.get("session_id")
                        except json.JSONDecodeError:
                            session_id = content  # Fallback to raw content
                    else:
                        session_id = content  # Plain text format
                    if session_id:
                        break

        if not session_id:
            return None, None

        # Read vectors from DB
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        cursor = db.conn.cursor()

        # Latest vectors for this session.
        #
        # This read targeted `epistemic_assessments` until 2026-08-21. That table
        # was dropped by a migration whose own comment reads "epistemic_assessments
        # → (unused, just drop)" — and this hook was its reader. Because the whole
        # body is wrapped in a bare `except`, the missing table produced
        # (None, None), `determine_mode(None)` returned "unknown", and the router
        # ran inert on EVERY UserPromptSubmit with no signal that anything was
        # wrong. A dead read and an unused feature are indistinguishable from the
        # schema side, and dropping the table manufactured the evidence for its
        # own premise.
        #
        # `epistemic_snapshots` is where vectors live, written every
        # PREFLIGHT/CHECK/POSTFLIGHT, and its payload is the same dict shape
        # `determine_mode` reads.
        cursor.execute(
            """
            SELECT vectors FROM epistemic_snapshots
            WHERE session_id = ?
            ORDER BY timestamp DESC LIMIT 1
        """,
            (session_id,),
        )
        row = cursor.fetchone()
        db.close()

        if row and row[0]:
            vectors = json.loads(row[0]) if isinstance(row[0], str) else row[0]
            return session_id, vectors

        return session_id, None
    except Exception as e:
        # Was a bare swallow. A router that silently degrades to "unknown" mode
        # cannot be distinguished from one correctly reporting no-vectors-yet,
        # which is how the dropped-table read survived unnoticed. Still
        # non-fatal — this runs on the prompt path and must never block — but no
        # longer invisible.
        print(f"[tool-router] vector read failed: {type(e).__name__}: {e}", file=sys.stderr)
        return None, None


def determine_mode(vectors):
    """Lightweight mode determination from vectors."""
    if not vectors:
        return "unknown"

    clarity = vectors.get("clarity", 0.5)
    context = vectors.get("context", 0.5)
    uncertainty = vectors.get("uncertainty", 0.5)
    know = vectors.get("know", 0.5)

    if clarity < 0.5:
        return "clarify"
    if context < 0.5:
        return "load_context"
    if uncertainty > 0.6:
        return "investigate"
    if know >= 0.7 and uncertainty < 0.4:
        return "confident_implementation"
    return "cautious_implementation"


# Keywords match words, not substrings: as substrings "auth" matched "author", "ux" "linux", "layer" "player", "review"
# "preview" and "check" "checkout", and "investigate" missed "investigating" (goal 546e7c33). A keyword matches itself and
# its regular inflections; the stems below are prefixes on purpose and match any word they begin.
_STEMS = frozenset({"sanitiz", "scalab", "optimiz", "profil", "query optim", "calibrat"})
_KEYWORD_RES: dict[str, re.Pattern] = {}


def _keyword_re(kw: str) -> re.Pattern:
    rx = _KEYWORD_RES.get(kw)
    if rx is None:
        if kw in _STEMS:
            body = re.escape(kw) + r"\w*"
        elif kw.endswith("e"):
            body = re.escape(kw[:-1]) + r"(?:e|es|ed|ing|ion|ions)\b"
        elif kw.endswith("y") and len(kw) > 3:
            body = re.escape(kw[:-1]) + r"(?:y|ies|ied)\b"
        else:
            body = re.escape(kw) + r"(?:s|es|ed|er|ers|ing|ion|ions)?\b"
        rx = _KEYWORD_RES[kw] = re.compile(r"(?<![\w])" + body)
    return rx


def _keyword_hits(text: str, keywords) -> int:
    return sum(1 for kw in keywords if _keyword_re(kw).search(text))


def match_agents(task_lower):
    """Match task keywords to domain-specific agents."""
    matches = []
    for agent_name, config in AGENT_DOMAINS.items():
        keyword_hits = _keyword_hits(task_lower, config["keywords"])
        if keyword_hits > 0:
            confidence = min(0.95, 0.5 + keyword_hits * 0.15)
            matches.append(
                {
                    "name": agent_name,
                    "confidence": confidence,
                    "description": config["description"],
                    "hits": keyword_hits,
                }
            )
    # Sort by confidence descending
    return sorted(matches, key=lambda m: -m["confidence"])


def is_investigation_task(task_lower):
    """Check if the task suggests investigation/exploration."""
    return _keyword_hits(task_lower, INVESTIGATION_KEYWORDS) > 0


def is_epistemic_task(task_lower):
    """Check if the task involves epistemic workflow."""
    return _keyword_hits(task_lower, EPISTEMIC_KEYWORDS) > 0


def is_blindspot_relevant(task_lower, mode, vectors):
    """Check if blindspot scanning would be valuable for this task."""
    # Explicit blindspot keywords
    if _keyword_hits(
        task_lower,
        [
            "blindspot",
            "blind spot",
            "unknown unknown",
            "what am i missing",
            "what are we missing",
            "what might i be missing",
            "negative space",
            "coverage gap",
            "gap in",
            "gaps in",
        ],
    ):
        return True
    # High uncertainty + investigation mode
    if vectors and vectors.get("uncertainty", 0) > 0.5 and mode in ("investigate", "clarify"):
        return True
    # Starting new work (low completion, low context)
    return bool(vectors and vectors.get("completion", 0) < 0.15 and vectors.get("context", 0) < 0.5)


# ============================================================================
# Routing advice — single-purpose helpers
# ============================================================================
# Each helper returns a list[str] of advice lines (or empty list if not
# applicable). build_routing_advice() orchestrates by calling each and
# concatenating non-empty results. Refactored from the prior monolithic
# function (CC=18) to keep each branch independently testable and below
# complexity threshold.


def _harness() -> str:
    """Which harness hosts this hook: ``EMPIRICA_HARNESS``, defaulting to ``claude-code``."""
    return (os.environ.get("EMPIRICA_HARNESS") or "claude-code").strip().lower() or "claude-code"


def _agent_match_advice(agent_matches: list) -> list[str]:
    """Advice lines recommending the top-matched domain agent(s)."""
    if not agent_matches:
        return []
    top = agent_matches[0]
    lines = [f"For this task, consider using the `{top['name']}` agent ({top['description']})."]
    if len(agent_matches) > 1:
        others = ", ".join(f"`{m['name']}`" for m in agent_matches[1:3])
        lines.append(f"Also relevant: {others}.")
    return lines


def _investigation_routing_advice(task_lower: str, has_agent_match: bool) -> list[str]:
    """Suggest Empirica investigation tooling for exploration tasks without a domain match."""
    if not is_investigation_task(task_lower) or has_agent_match:
        return []
    return [
        "This looks like an investigation task. "
        "Use `empirica investigate` for systematic investigation "
        "with epistemic tracking, or spawn a domain-specific agent "
        "(empirica:architecture, security, performance, ux) "
        "for focused analysis."
    ]


def _blindspot_advice(task_lower: str, mode: str, vectors) -> list[str]:
    """Suggest blindspot scanning when negative-space analysis is valuable."""
    if not is_blindspot_relevant(task_lower, mode, vectors):
        return []
    return [
        "Consider running `empirica blindspot-scan` to detect "
        "knowledge gaps from negative space analysis before proceeding."
    ]


def _mode_based_advice(
    mode: str,
    vectors,
    task_lower: str,
    has_agent_match: bool,
) -> list[str]:
    """Mode-conditioned tool suggestions based on the current epistemic state."""
    if not vectors:
        return []
    if mode == "load_context":
        return [
            "Project context not yet loaded (context vector low) — run "
            "`empirica project-bootstrap` to ground in project state "
            "before proceeding."
        ]
    if mode == "investigate" and not has_agent_match:
        return [
            "Uncertainty is high — use `empirica investigate` or spawn a domain agent for systematic investigation."
        ]
    if mode == "cautious_implementation" and _keyword_hits(
        task_lower, ["try", "attempt", "approach", "workaround", "fix"]
    ):
        return ["If this approach doesn't work, log it with `empirica deadend-log` to prevent re-exploration."]
    return []


def _epistemic_workflow_advice(task_lower: str) -> list[str]:
    """Hint at the Empirica epistemic workflow for transaction-related tasks."""
    if not is_epistemic_task(task_lower):
        return []
    return [
        "This involves epistemic workflow. "
        "Use the Empirica CLI (preflight-submit/check-submit/postflight-submit) "
        "or invoke the `epistemic-transaction` skill (ships with the Cortex bundle) "
        "for planning guidance."
    ]


def build_routing_advice(task, vectors, _session_id=None):
    """Build routing advice from task + vectors.

    Orchestrates 5 single-purpose advice helpers and concatenates their
    non-empty outputs. Returns None if no helper produced any advice.
    `_session_id` is accepted for backward compatibility but unused —
    none of the advice helpers depend on it.
    """
    task_lower = task.lower()
    mode = determine_mode(vectors)
    agent_matches = match_agents(task_lower)
    has_agent_match = bool(agent_matches)

    advice_parts: list[str] = []
    advice_parts.extend(_agent_match_advice(agent_matches))
    advice_parts.extend(_investigation_routing_advice(task_lower, has_agent_match))
    advice_parts.extend(_blindspot_advice(task_lower, mode, vectors))
    advice_parts.extend(_mode_based_advice(mode, vectors, task_lower, has_agent_match))
    advice_parts.extend(_epistemic_workflow_advice(task_lower))

    if not advice_parts:
        return None
    return "\n".join(advice_parts)


def _build_aap_context(prompt: str) -> str:
    """Build the <aap-hedge-detected> block for AAP-enabled hedging prompts.

    Returns empty string if AAP disabled, prompt too short, or no hedges
    detected. Extracted from main() to keep main below complexity threshold.
    """
    aap_config = load_aap_config()
    if not aap_config.get("enabled") or not prompt or len(prompt) <= 15:
        return ""
    # Own words only. Measured: 55% of hedge hits triggered past the first 200
    # characters — the hedging was in material the user PASTED, and telling them
    # not to mirror their own quoted source is noise. 15.1% -> 10.1% of prompts.
    hedges = detect_hedges(user_own_words(prompt))
    if not hedges:
        return ""
    hedge_lines = [
        f"  - [{h['category']}] {h['deobfuscation']}"
        for h in hedges[:3]  # Max 3 to avoid overwhelming
    ]
    return (
        "<aap-hedge-detected>\n"
        "User language contains hedging patterns. Per AAP protocol:\n" + "\n".join(hedge_lines) + "\n"
        "Surface the actual epistemic content. Don't mirror the hedging.\n"
        "</aap-hedge-detected>"
    )


def _resolve_project_id_for_session(session_id: str) -> str | None:
    """Look up the project_id for a session_id. Returns None on any failure."""
    if not session_id:
        return None
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        if db.conn is None:
            return None
        cursor = db.conn.cursor()
        cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        db.close()
        return row[0] if row and row[0] else None
    except Exception:
        return None


def _resolve_project_id_via_active_work(claude_session_id: str | None) -> tuple[str | None, str | None]:
    """Fallback: resolve (project_id, project_path) from active_work file.

    Returns (None, None) on any failure. project_path is also returned so
    the prompt-relevance helper can search the right project's DB even
    when the session-DB lookup fails.

    The file usually has empirica_session_id and project_path rather than
    project_id directly. We try project_id first (forward-compat), then
    look up the session in the project_path's local DB.
    """
    if not claude_session_id:
        return None, None
    try:
        active_work = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
        if not active_work.exists():
            return None, None
        data = json.loads(active_work.read_text())
        project_path = data.get("project_path")

        direct_pid = data.get("project_id")
        if direct_pid:
            return direct_pid, project_path

        empirica_sid = data.get("empirica_session_id")
        if empirica_sid and project_path:
            db_path = Path(project_path) / ".empirica" / "sessions" / "sessions.db"
            if db_path.exists():
                import sqlite3 as _sql

                conn = _sql.connect(str(db_path))
                try:
                    cur = conn.cursor()
                    cur.execute(
                        "SELECT project_id FROM sessions WHERE session_id = ?",
                        (empirica_sid,),
                    )
                    row = cur.fetchone()
                    if row and row[0]:
                        return row[0], project_path
                finally:
                    conn.close()
        return None, project_path
    except Exception:
        return None, None


def _build_prompt_relevance_block(prompt: str, session_id: str | None, claude_session_id: str | None) -> str:
    """Surface artifacts from prior project knowledge that are semantically
    similar to the user's prompt. Latency-bound (~200ms ceiling) and never
    raises — failures degrade to empty string.

    Resolution chain for project_id: Empirica session → active_work file
    keyed off the Claude Code session UUID. project_path is also resolved
    so the prompt-relevance helper hits the right project's local DB for
    the legacy reverse-hash fallback.
    """
    project_id = _resolve_project_id_for_session(session_id) if session_id else None
    project_path: str | None = None
    if not project_id:
        project_id, project_path = _resolve_project_id_via_active_work(claude_session_id)
    if not project_id:
        return ""
    try:
        from empirica.core.bootstrap import build_prompt_relevance_context

        return build_prompt_relevance_context(
            project_id,
            prompt,
            project_path=project_path,
        )
    except Exception:
        return ""


def _hook_output(context_parts: list[str]) -> dict:
    """The UserPromptSubmit output for these context blocks, in the shape the host harness reads.

    Claude Code delivers model-visible text from `hookSpecificOutput.additionalContext`, which every sibling hook uses. This hook
    put it under a top-level `context` key Claude Code does not read: measured on this box, 244 hook-context blocks reached one
    session's transcript and none was the router's (routing advice, the EPP pointer, the probe-first block, AAP hedges), although it
    runs on every prompt. ecodex reads the same shape: its UserPromptSubmit wire takes hookSpecificOutput.additionalContext and has
    no top-level `context`, so the legacy shape delivered nothing there (codex-rs/hooks/src/schema.rs, read 2026-12-10, goal
    5b64f162). Any other harness keeps the legacy shape: its reader is not ours to guess at.
    """
    if not context_parts:
        return {"continue": True}
    text = "\n".join(context_parts)
    if _harness() in ("claude-code", "codex"):
        return {
            "continue": True,
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text},
        }
    return {"continue": True, "context": text}


_WAKE_MARKER = (
    "[wake]"  # what wake_instance types; empirica.core.cockpit.instance_actions.WAKE_MARKER is the other copy
)

_WAKE_REARM_STEP = (
    "If no inbox follower is running (an armed Monitor expires after 30 minutes; a CLI session's plugin monitor does not), re-arm: run `empirica listener on --dry-run --output json`,\n"
    "   start the Monitor with the `next_step` args it returns, then `empirica listener arm <monitor_task_id>`."
)


def _wake_header() -> str:
    """The wake turn's instructions. The Monitor re-arm step names Claude Code tools (Monitor, TaskStop), so it exists only there."""
    on_claude_code = _harness() == "claude-code"
    steps = [
        "Read and react to the pending messages below per the mailbox protocol (`empirica mailbox show <id>`, `empirica mailbox reply`).",
    ]
    if on_claude_code:
        steps.append(_WAKE_REARM_STEP)
    steps.append(
        "Run `empirica mailbox poll` once more: events written while no Monitor was running are not delivered to a new one."
        if on_claude_code
        else "Run `empirica mailbox poll` once more to catch anything that arrived while you were working."
    )
    numbered = "\n".join(f"{n}. {text}" for n, text in enumerate(steps, 1))
    return (
        "## ⏰ Wake turn — this prompt was a wake, not a request\n\n"
        "The listener service gave you this turn because your practice has mail. Do these, in order, then stop:\n"
        f"{numbered}\n"
        "Then stop. A wake is meant to be cheap: do not start unrelated work and do not write a status report.\n"
    )


def _wake_inbox_context() -> str:
    """The pending-inbox block for a wake turn, or "" when there is nothing to say.

    A wake (cockpit `wake_instance`, or the listener's WakeScheduler) types the marker `[wake]` and Enter; the prompt carries no
    instruction. (A blank prompt is accepted too, though Claude Code starts no turn for one.) The SessionStart hook already knows how to render the inbox, so this loads that builder from the sibling
    file instead of keeping a second copy. It runs ONLY for a wake prompt: this router is on every prompt's path and the poll is a
    subprocess. Any failure (missing file, no project, poll error, empty inbox) returns "": a wake turn must not be made worse by the
    check.
    """
    try:
        import importlib.util

        loader = Path(__file__).with_name("ewm-protocol-loader.py")
        spec = importlib.util.spec_from_file_location("ewm_protocol_loader", loader)
        if spec is None or spec.loader is None:
            return ""
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        lead = mod._build_pending_inbox_lead()
    except Exception:
        return ""
    return f"{_wake_header()}\n{lead}" if lead else ""


#: How the harness opens a message it injects on its own behalf (a background task, a monitor event).
_NOTIFICATION_STARTS = ("<task-notification>", "[SYSTEM NOTIFICATION")


def main():
    """Main hook handler."""
    try:
        input_data = json.loads(sys.stdin.read()) if not sys.stdin.isatty() else {}
    except (json.JSONDecodeError, EOFError):
        input_data = {}

    prompt = input_data.get("prompt", "")

    # A task notification arrives as a user-role message but nobody wrote it: route nothing, inject nothing, and leave the
    # proportionality budget the person's last prompt armed. Replayed over this seat's transcripts (2026-11-13), they were
    # 18,591 of 33,314 such messages and got an agent recommendation 1,431 times (goal 3fcde812). Anchored at the start: a
    # person's prompt that mentions one mid-text is still a prompt.
    if prompt.lstrip().startswith(_NOTIFICATION_STARTS):
        print(json.dumps(_hook_output([])))
        return

    # Every user prompt resets the proportionality budget, short ones and slash commands included; only a prompt that carries
    # a hypothesis re-arms it. This runs BEFORE the early return below, or "yes" / "go" would leave the old budget counting.
    # The marker is a wake on every harness. A blank prompt is one only on Claude Code, where an idle pane's bare Enter (older cockpits)
    # is the only way a blank arrives; elsewhere it is an image-only turn (codex) and must not pay a mailbox poll (ecodex).
    is_wake = prompt.strip() == _WAKE_MARKER or (not prompt.strip() and _harness() == "claude-code")
    is_command_or_short = is_wake or len(prompt) < 10 or prompt.startswith("/")
    proportionality_check = None if is_command_or_short else build_investigation_proportionality_check(prompt)
    budget_armed = _sync_proportionality_budget(input_data.get("session_id", ""), proportionality_check)
    if proportionality_check:
        proportionality_check = _state_the_budget_truthfully(proportionality_check, budget_armed)

    # Skip very short prompts or commands
    if is_command_or_short:
        # A blank prompt or the wake marker is a wake: the short prompts that are neither "yes" nor a command. See _wake_inbox_context.
        wake = _wake_inbox_context() if is_wake else ""
        print(json.dumps(_hook_output([wake] if wake else [])))
        return

    # Get current epistemic state
    session_id, vectors = get_active_session_vectors()

    # Build routing advice
    advice = build_routing_advice(prompt, vectors, session_id)

    # AAP hedge detection
    aap_context = _build_aap_context(prompt)

    # Investigation depth proportionality (Tx-AB) — fires on hypothesis
    # markers and proportional-scope phrasing ("I think", "maybe", "quick
    # check", etc.). Counters the over-investigation pattern where agents
    # read 30+ files on a question the user already framed with a working
    # theory. Cheap detection (regex + word-boundary) so misses are
    # graceful. Block acknowledges nuance internally so false positives
    # cost ~10 lines of context, no behavior break.
    # (the proportionality check, its arming and its reset happen at the top of main(), before the early return)

    # EPP semantic pushback check — always-on for substantive prompts.
    # Injected LAST in context_parts to exploit attention recency bias.
    # Phase 0 (2026-04-07) verified effect across Opus/Sonnet/Haiku.
    semantic_check = build_semantic_pushback_check(prompt)

    # The semantic half of proportionality — carries what the pattern list cannot.
    proportionality_pointer = build_proportionality_pointer(prompt)

    # Prompt-relevance prior context: top-N artifacts from prior project
    # knowledge that are semantically similar to the prompt. Conditions
    # the AI's first response on external grounding rather than internal
    # weights alone. ~200ms hot-path budget; always returns "" on failure.
    prompt_relevance = _build_prompt_relevance_block(prompt, session_id, input_data.get("session_id"))

    # Combine contexts. Order matters: routing first (high-level mode),
    # then aap (hedge correction), then proportionality (scope sizing),
    # then prompt-relevance (concrete prior grounding), then EPP last
    # for attention-recency on pushback handling.
    context_parts = []
    if advice:
        context_parts.append(f"<epistemic-routing>\n{advice}\n</epistemic-routing>")
    if aap_context:
        context_parts.append(aap_context)
    if proportionality_check:
        context_parts.append(proportionality_check)
    elif proportionality_pointer:
        context_parts.append(proportionality_pointer)
    if prompt_relevance:
        context_parts.append(prompt_relevance)
    if semantic_check:
        # Placed LAST — highest attention weight in the injected context window
        context_parts.append(semantic_check)

    print(json.dumps(_hook_output(context_parts)))


if __name__ == "__main__":
    main()
