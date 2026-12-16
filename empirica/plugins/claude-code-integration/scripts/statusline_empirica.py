#!/usr/bin/env python3
"""
Empirica Statusline v2 - Unified Signaling with Moon Phases

Uses the shared signaling module for consistent emoji display.
Reads vectors from DB (real-time).

Display modes:
  - compact (the default): practice | stage + confidence | goals unknowns assumptions findings/decisions |
    Δ learning mark | context | investigate or act - model
  - expanded: the previous default (phase composite, key vectors, open counts); `default` is its old name
  - basic: Just confidence
  - learning: Focus on vector changes
  - full: Everything with values

Switching: Claude Code has no built-in compact/expanded toggle, so the mode is read on EVERY render from
~/.empirica/statusline_mode (`echo expanded > ~/.empirica/statusline_mode`, `echo compact >` to go back; no
restart), and from EMPIRICA_STATUS_MODE when that file is absent or unusable.

Environment:
  EMPIRICA_STATUS_MODE: compact|expanded|basic|learning|full (default: compact; the file above wins)
  EMPIRICA_AI_ID: AI identifier override (default: resolved from project.yaml → basename, then 'claude-code')
  EMPIRICA_SIGNALING_LEVEL: basic|default|full (default: default)
  EMPIRICA_STATUS_MODEL: 0|false|off to hide the active-model tag (default: shown)

Author: Claude Code
Date: 2025-12-30
Version: 2.1.0 (Unified Signaling)
"""

import os
import sys
from pathlib import Path

# Add empirica to path
EMPIRICA_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(EMPIRICA_ROOT))

from empirica.core.signaling import format_vectors_compact  # noqa: E402 — after sys.path setup
from empirica.data.session_database import SessionDatabase  # noqa: E402 — after sys.path setup


# ANSI color codes
class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    RED = "\033[31m"
    BLUE = "\033[34m"
    CYAN = "\033[36m"
    GRAY = "\033[90m"
    WHITE = "\033[37m"
    BRIGHT_GREEN = "\033[92m"
    BRIGHT_CYAN = "\033[96m"
    BLACK_ON_WHITE = "\033[30;47m"  # the practice label


def get_ai_id() -> str:
    """Resolve the AI identifier for session lookup.

    Precedence: explicit EMPIRICA_AI_ID env override > canonical resolver
    (project.yaml → basename) > legacy 'claude-code'. The statusline queries
    sessions WHERE ai_id = ?, so the wrong id silently renders '[inactive]'
    on a multi-practice machine.
    """
    env_id = os.getenv("EMPIRICA_AI_ID")
    if env_id:
        return env_id.strip()
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        resolved = R.ai_id()
        if resolved:
            return resolved
    except Exception:
        pass
    return "claude-code"


def statusline_count_scope(project_path: str | None) -> str:
    """'practice' (default) or 'practitioner', from the practice's .empirica/project.yaml `statusline.counts` (goal 4f71e98b,
    David 2026-11-30: in a shared practice search sees the whole practice; the statusline may count only one's own)."""
    if not project_path:
        return "practice"
    try:
        import yaml

        data = yaml.safe_load((Path(project_path) / ".empirica" / "project.yaml").read_text(encoding="utf-8")) or {}
        value = ((data.get("statusline") or {}) if isinstance(data, dict) else {}).get("counts")
    except Exception:
        return "practice"
    return "practitioner" if str(value).strip().lower() == "practitioner" else "practice"


def count_label(counts: dict, key: str) -> str:
    """A count as shown: '?' when its query failed (get_open_counts lists it under 'unreadable'), else the number."""
    return "?" if key in (counts.get("unreadable") or ()) else str(counts.get(key, 0))


def get_open_counts(
    db: SessionDatabase, session_id: str, project_id: str | None = None, practitioner_id: str | None = None
) -> dict:
    """
    Get counts of open goals, unknowns and assumptions: the project's, or (practitioner_id given) only those logged in that
    practitioner's own sessions, the 'mine' view of a shared practice (goal 4f71e98b).

    Goals and unknowns are project-scoped to prevent cross-project data leakage.
    Goal-linked unknowns indicate blockers that need resolution.

    Returns:
        {
            'open_goals': int,           # Goals not completed and not abandoned
            'open_unknowns': int,        # Unknowns not yet resolved
            'goal_linked_unknowns': int, # Unresolved unknowns linked to goals (blockers)
            'open_assumptions': int,     # Assumptions still unverified
            'completion': float,         # Latest completion vector (0.0-1.0)
        }
    """
    cursor = db.conn.cursor()
    where, params = [], []
    if project_id:
        where.append("project_id = ?")
        params.append(project_id)
    if practitioner_id:
        where.append("session_id IN (SELECT session_id FROM sessions WHERE practitioner_id = ?)")
        params.append(practitioner_id)
    scope = "".join(f" AND {w}" for w in where)

    unreadable: list[str] = []
    # The practitioner is a Claude conversation (sessions.practitioner_id). An id no session belongs to (another harness
    # passing its own session id, or a store whose sessions carry none) would count 0 everywhere and read as a clean
    # practice (ecodex prop_hhkyqwwe): every count is then unreadable, shown '?'.
    stranger = False
    if practitioner_id:
        try:
            stranger = (
                cursor.execute(
                    "SELECT 1 FROM sessions WHERE practitioner_id = ? LIMIT 1", (practitioner_id,)
                ).fetchone()
                is None
            )
        except Exception:
            stranger = True

    def count(name: str, sql: str) -> int:
        if stranger:
            unreadable.append(name)
            return 0
        try:
            return cursor.execute(sql + scope, params).fetchone()[0] or 0
        except Exception:  # e.g. a store without the practitioner column yet: count nothing, never another scope
            unreadable.append(name)  # and say so: a failed count shown as 0 reads as a clean practice (1.17.21 B5)
            return 0

    # is_completed is the source of truth; an ABANDONED goal is dead, not open (a triage that abandoned 14 left G unchanged)
    open_goals = count(
        "open_goals", "SELECT COUNT(*) FROM goals WHERE is_completed = 0 AND COALESCE(status, '') != 'abandoned'"
    )
    open_unknowns = count("open_unknowns", "SELECT COUNT(*) FROM project_unknowns WHERE is_resolved = 0")
    goal_linked_unknowns = count(
        "goal_linked_unknowns", "SELECT COUNT(*) FROM project_unknowns WHERE is_resolved = 0 AND goal_id IS NOT NULL"
    )
    open_assumptions = count("open_assumptions", "SELECT COUNT(*) FROM assumptions WHERE status = 'unverified'")

    # Get completion from latest vector state
    cursor.execute(
        """
        SELECT completion
        FROM reflexes
        WHERE session_id = ? AND completion IS NOT NULL
        ORDER BY timestamp DESC
        LIMIT 1
    """,
        (session_id,),
    )
    reflex_row = cursor.fetchone()
    completion = reflex_row[0] if reflex_row and reflex_row[0] is not None else 0.0

    return {
        "open_goals": open_goals,
        "open_unknowns": open_unknowns,
        "goal_linked_unknowns": goal_linked_unknowns,
        "open_assumptions": open_assumptions,
        "unreadable": unreadable,
        "completion": completion,
    }


def get_latest_transaction_id(
    db: SessionDatabase, session_id: str, transaction_session_id: str | None = None
) -> str | None:
    """The transaction of the most recent reflex: the open one, or the one that just closed."""
    row = (
        db.conn.cursor()
        .execute(
            "SELECT transaction_id FROM reflexes WHERE session_id = ? AND transaction_id IS NOT NULL "
            "AND transaction_id != '' ORDER BY timestamp DESC LIMIT 1",
            (transaction_session_id or session_id,),
        )
        .fetchone()
    )
    return row[0] if row else None


def get_transaction_artifacts(db: SessionDatabase, transaction_id: str | None) -> dict:
    """Findings and decisions logged in ONE transaction.

    Project totals run to thousands and move slowly, so they say nothing about the window you are in; this
    counts what was logged since this PREFLIGHT, which is the artifact breadth the discipline asks for.
    """
    if not transaction_id:
        return {"findings": 0, "decisions": 0}
    cur = db.conn.cursor()
    findings = cur.execute(
        "SELECT COUNT(*) FROM project_findings WHERE transaction_id = ?", (transaction_id,)
    ).fetchone()
    decisions = cur.execute("SELECT COUNT(*) FROM decisions WHERE transaction_id = ?", (transaction_id,)).fetchone()
    return {"findings": findings[0] or 0, "decisions": decisions[0] or 0}


def get_post_test(db: SessionDatabase, transaction_id: str | None) -> dict:
    """Has the post-test graded this transaction, and what did it find?

    ``score`` is the grounded calibration gap (lower is better) and ``coverage`` the share of vectors any
    evidence reached. A transaction carries one `combined` row, or split noetic and praxic rows; the split
    ones are weighted by their coverage, so a 0.03 over 23% of the vectors does not pull down a 0.13 over 85%.
    """
    untested = {"tested": False, "score": None, "coverage": None}
    if not transaction_id:
        return untested
    rows = (
        db.conn.cursor()
        .execute(
            "SELECT phase, overall_calibration_score, grounded_coverage FROM grounded_verifications "
            "WHERE transaction_id = ? AND overall_calibration_score IS NOT NULL ORDER BY created_at DESC",
            (transaction_id,),
        )
        .fetchall()
    )
    if not rows:
        return untested
    combined = [r for r in rows if r[0] == "combined"]
    if combined:
        return {"tested": True, "score": combined[0][1], "coverage": combined[0][2]}
    weight = sum((r[2] or 0.0) for r in rows)
    if weight <= 0:
        return {"tested": True, "score": sum(r[1] for r in rows) / len(rows), "coverage": 0.0}
    return {
        "tested": True,
        "score": sum(r[1] * (r[2] or 0.0) for r in rows) / weight,
        "coverage": weight / len(rows),
    }


#: Below this share of vectors reached by evidence, a calibration score is too thinly grounded to rate.
MIN_RATING_COVERAGE = 0.30


def learning_rating(score: float | None, coverage: float | None) -> str:
    """poor | average | good | great, from the grounded calibration gap of the last closed transaction.

    Not self-reported: the gap is between what was assessed and what the evidence showed, so reporting
    higher numbers cannot raise it. `pending` until the post-test has graded a transaction, and `unrated`
    when too little evidence reached the vectors for the score to mean much. The bands are a first pass.
    """
    if score is None:
        return "pending"
    if coverage is None or coverage < MIN_RATING_COVERAGE:
        return "unrated"
    if score < 0.10:
        return "great"
    if score < 0.20:
        return "good"
    if score < 0.30:
        return "average"
    return "poor"


def cascade_stage(phase: str | None, tested: bool) -> str:
    """PRE, CHECK, POST or TEST: where this transaction is in the cascade.

    POST is POSTFLIGHT submitted and not yet graded; TEST is the post-test having graded it.
    """
    if phase == "POSTFLIGHT":
        return "TEST" if tested else "POST"
    return {"PREFLIGHT": "PRE", "CHECK": "CHECK"}.get(phase or "", "---")


STATUS_MODES = ("compact", "expanded", "basic", "learning", "full")


def resolve_status_mode(home: Path | None = None) -> str:
    """The statusline mode: ~/.empirica/statusline_mode, else EMPIRICA_STATUS_MODE, else compact.

    The file is read on every render so a switch takes effect at once, with no restart (Claude Code has
    no built-in toggle between a compact and an expanded line). `default` is the old name of what is now
    `expanded`. A file that is empty, unreadable or names no mode is ignored, not an error.
    """

    def _norm(raw: str) -> str | None:
        raw = raw.strip().lower()
        raw = "expanded" if raw == "default" else raw
        return raw if raw in STATUS_MODES else None

    try:
        text = ((home or Path.home()) / ".empirica" / "statusline_mode").read_text(encoding="utf-8")
        mode = _norm(text.splitlines()[0]) if text.strip() else None
        if mode:
            return mode
    except (OSError, UnicodeDecodeError, IndexError):
        pass
    return _norm(os.getenv("EMPIRICA_STATUS_MODE", "")) or "compact"


def get_active_goal(db: SessionDatabase, session_id: str) -> dict | None:
    """
    Get the active goal for a session (legacy, kept for 'full' mode).

    Returns:
        {
            'goal_id': str,
            'objective': str,
            'completion': float (0.0-1.0) - from vector state, not subtasks
            'subtask_progress': (completed, total) - for reference only
        }
        or None if no active goal
    """
    cursor = db.conn.cursor()

    # The goal in progress: this session's first, else the practice's newest. A compaction starts a new session, and the
    # bar used to go blank because it read this session's goals only; it also showed planned and abandoned goals, since
    # it excluded 'completed' alone (1.19, goal b7b089cf).
    cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
    project_row = cursor.fetchone()
    project_id = project_row[0] if project_row else None
    cursor.execute(
        """
        SELECT id, objective, status, session_id
        FROM goals
        WHERE status = 'in_progress' AND (session_id = ? OR (? IS NOT NULL AND project_id = ?))
        ORDER BY (session_id = ?) DESC, created_timestamp DESC
        LIMIT 1
    """,
        (session_id, project_id, project_id, session_id),
    )
    row = cursor.fetchone()

    if not row:
        return None

    goal_id, objective, _, goal_session = row  # _ for unused status

    # Get completion from latest vector state (epistemic measure)
    # This is the AI's self-assessed completion, not mechanical subtask checkboxes
    cursor.execute(
        """
        SELECT completion
        FROM reflexes
        WHERE session_id = ? AND completion IS NOT NULL
        ORDER BY timestamp DESC
        LIMIT 1
    """,
        (session_id,),
    )
    reflex_row = cursor.fetchone()
    if reflex_row is None and goal_session and goal_session != session_id:
        # Right after a compaction this session has no measurement yet while its goal was carried over: show this AI's
        # latest completion in the practice, the same thing a normal render shows, not 0.0. Not the goal's opening session
        # (goals.session_id never moves, so a second compaction showed a stale value), not the practice's latest (another
        # AI's). A goal opened in this session with nothing measured stays at 0.0 (1.19.0 leftover cd279a45, 1.19.1 sweep).
        cursor.execute(
            """
            SELECT completion FROM reflexes WHERE rowid = (
                SELECT rowid FROM reflexes WHERE completion IS NOT NULL AND session_id IN (
                    SELECT s2.session_id FROM sessions s1
                    JOIN sessions s2 ON s2.ai_id = s1.ai_id AND s2.project_id = s1.project_id
                    WHERE s1.session_id = ? AND s1.project_id IS NOT NULL
                )
                ORDER BY timestamp DESC LIMIT 1
            )
        """,
            (session_id,),
        )
        reflex_row = cursor.fetchone()
    completion = reflex_row[0] if reflex_row and reflex_row[0] is not None else 0.0

    # Get subtask progress (for reference, not primary measure)
    cursor.execute(
        """
        SELECT
            COUNT(*) as total,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) as completed
        FROM subtasks
        WHERE goal_id = ?
    """,
        (goal_id,),
    )
    subtask_row = cursor.fetchone()

    total_subtasks = subtask_row[0] if subtask_row else 0
    completed_subtasks = subtask_row[1] if subtask_row else 0

    return {
        "goal_id": goal_id,
        "objective": objective,
        "completion": completion,
        "subtask_progress": (completed_subtasks, total_subtasks),
    }


def format_progress_bar(completion: float, width: int = 8) -> str:
    """
    Format completion as ASCII progress bar.

    Args:
        completion: 0.0 to 1.0
        width: number of characters for the bar

    Returns:
        String like "████░░░░ 45%"
    """
    filled = int(completion * width)
    empty = width - filled

    bar = "█" * filled + "░" * empty
    pct = int(completion * 100)

    # Color based on progress
    if completion >= 0.75:
        color = Colors.BRIGHT_GREEN
    elif completion >= 0.5:
        color = Colors.GREEN
    elif completion >= 0.25:
        color = Colors.YELLOW
    else:
        color = Colors.GRAY

    return f"{color}{bar}{Colors.RESET} {pct}%"


def format_open_counts(open_counts: dict | None) -> str:
    """
    Format open goals and unknowns as actionable counts.

    Shows what needs to be closed - useful for peeking into AI reality.

    Returns:
        String like "🎯3 ❓6/4" (3 goals, 6 unknowns total, 4 goal-linked blockers)
    """
    if not open_counts:
        return f"{Colors.GRAY}--{Colors.RESET}"

    goals = open_counts.get("open_goals", 0)
    unknowns = open_counts.get("open_unknowns", 0)
    goal_linked = open_counts.get("goal_linked_unknowns", 0)

    # Color code based on counts
    if goals == 0:
        goal_color = Colors.GREEN
    elif goals <= 2:
        goal_color = Colors.YELLOW
    else:
        goal_color = Colors.CYAN

    # Color unknowns based on goal-linked (blockers) count
    if goal_linked == 0:
        unknown_color = Colors.GREEN
    elif goal_linked <= 5:
        unknown_color = Colors.YELLOW
    else:
        unknown_color = Colors.CYAN

    # Format: ❓total/blockers (e.g., ❓119/70 means 119 unresolved, 70 blocking goals)
    if goal_linked > 0 and goal_linked != unknowns:
        unknown_str = (
            f"❓{count_label(open_counts, 'open_unknowns')}/{count_label(open_counts, 'goal_linked_unknowns')}"
        )
    else:
        unknown_str = f"❓{count_label(open_counts, 'open_unknowns')}"

    return f"{goal_color}🎯{count_label(open_counts, 'open_goals')}{Colors.RESET} {unknown_color}{unknown_str}{Colors.RESET}"


def format_goal_progress(goal: dict, max_name_len: int = 12) -> str:
    """
    Format goal progress for statusline (legacy, used in 'full' mode).

    Returns:
        String like "auth-fix ████░░░░ 45%" or "████░░░░ 45%" if no goal name
    """
    if not goal:
        return f"{Colors.GRAY}no goal{Colors.RESET}"

    objective = goal.get("objective", "")
    completion = goal.get("completion", 0.0)

    # Truncate objective for display
    if len(objective) > max_name_len:
        name = objective[: max_name_len - 2] + ".."
    else:
        name = objective

    # Simplify name: lowercase, replace spaces with dashes
    name = name.lower().replace(" ", "-")[:max_name_len]

    bar = format_progress_bar(completion, width=6)

    if name:
        return f"{name} {bar}"
    else:
        return bar


def calculate_confidence(vectors: dict) -> float:
    """
    Calculate overall confidence score from vectors.

    Formula: weighted average of key epistemic indicators
    - know (40%): How much we understand
    - 1-uncertainty (30%): Inverse of doubt
    - context (20%): How well we understand the situation
    - completion (10%): How much is done

    Returns: 0.0 to 1.0 (displayed as 0-100%)
    """
    if not vectors:
        return 0.0

    know = vectors.get("know", 0.5)
    uncertainty = vectors.get("uncertainty", 0.5)
    context = vectors.get("context", 0.5)
    completion = vectors.get("completion", 0.0)

    confidence = 0.40 * know + 0.30 * (1.0 - uncertainty) + 0.20 * context + 0.10 * completion

    return max(0.0, min(1.0, confidence))


def format_confidence(confidence: float) -> str:
    """Format confidence as colored percentage with tiered emoji."""
    pct = int(confidence * 100)

    if confidence >= 0.75:
        color = Colors.BRIGHT_GREEN
        emoji = "⚡"  # High energy/power
    elif confidence >= 0.50:
        color = Colors.GREEN
        emoji = "💡"  # Good understanding
    elif confidence >= 0.35:
        color = Colors.YELLOW
        emoji = "💫"  # Some uncertainty
    else:
        color = Colors.RED
        emoji = "🌑"  # Low confidence/dark

    return f"{emoji}{color}{pct}%{Colors.RESET}"


def _color_by_value(value: float) -> str:
    """Color a 0-1 value: green >= 0.75, yellow 0.50-0.74, red < 0.50."""
    if value >= 0.75:
        return Colors.BRIGHT_GREEN
    elif value >= 0.50:
        return Colors.YELLOW
    return Colors.RED


def get_dynamic_threshold(db) -> tuple:
    """Get Brier-based dynamic threshold for statusline display.

    Returns (know_threshold, uncertainty_threshold, threshold_color).
    Threshold color indicates calibration quality:
      Green = well-calibrated (threshold at baseline, numbers trusted)
      Yellow = moderate inflation (some miscalibration detected)
      Red = significant inflation (unreliable self-assessment)
    """
    try:
        from empirica.core.post_test.dynamic_thresholds import compute_dynamic_thresholds
        from empirica.utils.session_resolver import InstanceResolver as R

        # The SAME basis the gate enforces. Without the model the statusline
        # showed the practice-wide threshold while sentinel-gate.py enforced the
        # practitioner's own, and those diverge as soon as a model has enough
        # points of its own — a number on screen that is not the number in force.
        try:
            from empirica.utils.practitioner_model import practitioner_model_now

            _model = practitioner_model_now()
        except Exception:
            _model = None
        dt = compute_dynamic_thresholds(ai_id=R.ai_id() or "claude-code", db=db, practitioner_model=_model)
        if dt.get("source") == "dynamic":
            noetic = dt.get("noetic", {})
            if noetic.get("brier_score") is not None:
                know_t = noetic["ready_know_threshold"]
                unc_t = noetic["ready_uncertainty_threshold"]
                inflation = noetic.get("threshold_inflation", 0)
                # Color by inflation level (how much the Sentinel distrusts the AI)
                if inflation <= 0.03:
                    color = Colors.BRIGHT_GREEN  # Trusted — at baseline
                elif inflation <= 0.10:
                    color = Colors.YELLOW  # Moderate inflation
                else:
                    color = Colors.RED  # Significant miscalibration
                return (know_t, unc_t, color)
    except Exception:
        pass
    return (0.70, 0.35, Colors.GRAY)  # Static fallback


def format_threshold(know_threshold: float, color: str) -> str:
    """Format threshold as colored percentage with ↕ indicator."""
    pct = int(know_threshold * 100)
    return f"{color}↕{pct}%{Colors.RESET}"


def calculate_phase_composite(vectors: dict, phase: str) -> float:
    """Calculate composite score for the current workflow phase.

    Noetic (investigating): avg of clarity, coherence, signal, density
    Praxic (acting): avg of state, change, completion, impact
    Check (readiness gate): avg of know, context, clarity, coherence, signal, density
      — CHECK evaluates readiness-to-act, not execution progress
    """
    if not vectors:
        return 0.0

    if phase == "check":
        keys = ["know", "context", "clarity", "coherence", "signal", "density"]
    elif phase == "noetic":
        keys = ["clarity", "coherence", "signal", "density"]
    else:
        keys = ["state", "change", "completion", "impact"]

    values = [vectors.get(k, 0.0) for k in keys if vectors.get(k) is not None]
    return sum(values) / len(values) if values else 0.0


def determine_work_phase(phase: str, gate_decision: str | None = None) -> str:
    """Determine if AI is in noetic (investigating) or praxic (acting) mode.

    Logic:
      PREFLIGHT / CHECK with investigate → noetic
      CHECK with proceed → transitioning to praxic
      POSTFLIGHT → last phase (show praxic since work completed)
      No phase → noetic (default to investigating)
    """
    if not phase:
        return "noetic"
    if phase == "PREFLIGHT":
        return "noetic"
    if phase == "CHECK":
        return "praxic" if gate_decision == "proceed" else "noetic"
    if phase == "POSTFLIGHT":
        return "praxic"  # Work completed
    return "noetic"


def format_phase_state(phase: str, work_phase: str, composite: float, gate_decision: str | None = None) -> str:
    """Format transaction phase + work state as compact indicator.

    Examples: PRE 🔍65% | CHK 🔍82%→ | CHK 🔨65%… | POST 🔨92% Δ ✓

    Praxic emoji is 🔨 (hammer, U+1F528 — east-asian-width: W). Was ⚙
    (U+2699, eaw: N/ambiguous) which terminal-rendered narrow on some
    surfaces and wide on others, causing the digits next to it to overlap
    or clip. 🔨 also matches the existing docs in CLAUDE_CODE_SETUP.md.
    """
    # Phase abbreviation
    phase_abbrev = {
        "PREFLIGHT": "PRE",
        "CHECK": "CHK",
        "POSTFLIGHT": "POST",
    }.get(phase, phase[:3] if phase else "---")

    # Work state emoji + composite
    if work_phase == "noetic":
        emoji = "🔍"
    else:
        emoji = "🔨"

    pct = int(composite * 100)
    color = _color_by_value(composite)

    # CHECK with decision: show percentage AND transition indicator
    if phase == "CHECK" and gate_decision:
        if gate_decision == "proceed":
            return f"{Colors.BLUE}{phase_abbrev}{Colors.RESET} {emoji}{color}{pct}%{Colors.GREEN}→{Colors.RESET}"
        else:
            return f"{Colors.BLUE}{phase_abbrev}{Colors.RESET} {emoji}{color}{pct}%{Colors.YELLOW}…{Colors.RESET}"

    return f"{Colors.BLUE}{phase_abbrev}{Colors.RESET} {emoji}{color}{pct}%{Colors.RESET}"


def format_vector_colored(label: str, value: float) -> str:
    """Format a single vector as colored label:value%."""
    pct = int(value * 100)
    color = _color_by_value(value)
    return f"{color}{label}:{pct}%{Colors.RESET}"


def read_statusline_extensions() -> str:
    """Read extension indicators from ~/.empirica/statusline_ext/*.json.

    External packages (empirica-workspace, etc.) write JSON files here.
    Each file should contain: {"label": "WS:4", "color": "cyan"} or similar.

    Delegates to _read_statusline_extensions_data() for file reading,
    then formats labels with ANSI colors for terminal display.
    """
    extensions = _read_statusline_extensions_data()
    if not extensions:
        return ""

    parts = []
    for data in extensions:
        label = data.get("label", "")
        if label:
            parts.append(f"{Colors.CYAN}{label}{Colors.RESET}")

    return " ".join(parts)


def _read_statusline_extensions_data() -> list:
    """Read raw extension data from ~/.empirica/statusline_ext/*.json.

    Returns a list of extension dicts as written by external packages.
    Used by build_statusline_data() for structured JSON output.

    Returns:
        [{"label": "WS:4", "color": "cyan"}, ...] or [] if none
    """
    ext_dir = Path.home() / ".empirica" / "statusline_ext"
    if not ext_dir.exists():
        return []

    results = []
    try:
        for ext_file in sorted(ext_dir.glob("*.json")):
            try:
                import json as _json

                data = _json.loads(ext_file.read_text())
                if data.get("label"):
                    results.append(data)
            except Exception:
                continue
    except Exception:
        pass

    return results


def _resolve_claude_session_id(stdin_claude_session_id: str | None = None):
    """
    Resolve the Claude session ID from available sources.

    Priority:
    1. stdin JSON (passed by Claude Code to statusline commands)
    2. TTY session (requires TMUX_PANE)

    Returns claude_session_id or None.
    """
    if stdin_claude_session_id:
        return stdin_claude_session_id

    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        tty_session = R.tty_session(warn_if_stale=False)
        if tty_session:
            return tty_session.get("claude_session_id")
    except Exception:
        pass

    return None


def _has_db(path_str: str) -> bool:
    """Check if a project path has a valid sessions.db."""
    return (Path(path_str) / ".empirica" / "sessions" / "sessions.db").exists()


def _read_project_path_from_json(file_path: Path, key: str = "project_path") -> str | None:
    """Read and validate a project_path from a JSON file."""
    try:
        import json as _json

        if file_path.exists():
            with open(file_path) as f:
                pp = _json.load(f).get(key)
            if pp and _has_db(pp):
                return pp
    except Exception:
        pass
    return None


def _prefer_cwd(mapped: str, cwd_root: str | None) -> str:
    """The stale-mapping guard: a checkout you are standing in beats a mapping.

    Same rule as `InstanceResolver.get_active_project_path`, which already does
    this and says so in a log line nobody reading a statusline will ever see.
    """
    if not cwd_root:
        return mapped
    try:
        if Path(mapped).resolve() != Path(cwd_root).resolve():
            return cwd_root
    except OSError:
        pass
    return mapped


def _cwd_project_root() -> str | None:
    """The cwd, when it is itself a project ROOT with its own store.

    Not a walk-up: standing in a subdirectory is not the same claim as standing
    in the checkout, and walking up would pick a parent practice for a worktree.
    """
    here = Path.cwd()
    if (here / ".empirica" / "project.yaml").is_file() and (here / ".empirica" / "sessions" / "sessions.db").exists():
        return str(here)
    return None


def _resolve_project_path(stdin_claude_session_id=None) -> str | None:
    """Resolve project path via 6-tier priority chain. Returns path or None.

    The cwd wins over a mapping that points somewhere else, for the reason
    `InstanceResolver.get_active_project_path` already applies its stale-mapping
    guard: a mapping records where some earlier command ran, and standing in a
    checkout is a present fact about which practice this is.

    Two resolvers, one guarded, was the defect — the library one corrected the
    path and logged that it had, while this one silently opened the other store,
    found no session for this practice in it, and rendered `[empirica:inactive]`.
    A scratch `session-create` elsewhere on the box was enough to blank a working
    practitioner's statusline, twice in one afternoon.
    """
    cwd_root = _cwd_project_root()

    # Priority 0: instance_projects
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        inst_id = R.instance_id()
        if inst_id:
            result = _read_project_path_from_json(Path.home() / ".empirica" / "instance_projects" / f"{inst_id}.json")
            if result:
                return _prefer_cwd(result, cwd_root)
    except Exception:
        pass

    # Priority 1: active_work
    if stdin_claude_session_id:
        result = _read_project_path_from_json(Path.home() / ".empirica" / f"active_work_{stdin_claude_session_id}.json")
        if result:
            return _prefer_cwd(result, cwd_root)

    # Priority 2: env var
    env_path = os.getenv("EMPIRICA_PROJECT_PATH")
    if env_path:
        return env_path

    # Priority 3: TTY session
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        tty = R.tty_session(warn_if_stale=False)
        if tty:
            pp = tty.get("project_path")
            if pp and _has_db(pp):
                return pp
    except Exception:
        pass

    # Priority 4: path_resolver
    try:
        from empirica.config.path_resolver import get_empirica_root

        root = get_empirica_root()
        if root and root.exists() and (root / "sessions" / "sessions.db").exists():
            return str(root.parent)
    except Exception:
        pass

    # Priority 5: upward search
    current = Path.cwd()
    for parent in [current] + list(current.parents):
        if (parent / ".empirica" / "sessions" / "sessions.db").exists():
            return str(parent)
        if parent == Path.home() or parent == parent.parent:
            break
    return None


def _read_session_file(path: Path) -> str | None:
    """Read session_id from a file (JSON or plain text format)."""
    try:
        content = path.read_text().strip()
        if not content:
            return None
        if content.startswith("{"):
            import json as _json

            return _json.loads(content).get("session_id", "")
        return content
    except Exception:
        return None


def _lookup_session_by_id(cursor, session_id: str, require_active: bool = True) -> dict | None:
    """Query sessions table by ID. Returns dict or None."""
    if not session_id:
        return None
    if require_active:
        cursor.execute(
            """
            SELECT session_id, ai_id, start_time FROM sessions
            WHERE session_id = ? AND end_time IS NULL
        """,
            (session_id,),
        )
    else:
        cursor.execute(
            """
            SELECT session_id, ai_id, start_time FROM sessions
            WHERE session_id = ?
        """,
            (session_id,),
        )
    row = cursor.fetchone()
    return dict(row) if row else None


def _search_session_files(cursor, start_dir: Path, filename: str) -> dict | None:
    """Search upward from start_dir for a session file, query DB if found."""
    for parent in [start_dir] + list(start_dir.parents):
        candidate = parent / ".empirica" / filename
        if candidate.exists():
            session_id = _read_session_file(candidate)
            result = _lookup_session_by_id(cursor, session_id)
            if result:
                return result
            break  # Found file but session ended
        if parent == Path.home() or parent == parent.parent:
            break
    return None


def _get_session_from_instance_projects(cursor):
    """Priority 0: instance_projects → empirica_session_id. Returns dict or None."""
    try:
        import json as _json

        from empirica.utils.session_resolver import InstanceResolver as R

        inst_id = R.instance_id()
        if inst_id:
            inst_file = Path.home() / ".empirica" / "instance_projects" / f"{inst_id}.json"
            if inst_file.exists():
                with open(inst_file) as f:
                    session_id = _json.load(f).get("empirica_session_id")
                return _lookup_session_by_id(cursor, session_id, require_active=False)
    except Exception:
        pass
    return None


def _get_session_from_claude_id(cursor, stdin_claude_session_id):
    """Priority 1: Claude session_id → active_work/TTY → empirica_session_id. Returns dict or None."""
    try:
        import json as _json

        claude_session_id = _resolve_claude_session_id(stdin_claude_session_id)
        if not claude_session_id:
            return None

        empirica_session_id = None
        active_work_path = Path.home() / ".empirica" / f"active_work_{claude_session_id}.json"
        if active_work_path.exists():
            with open(active_work_path) as f:
                empirica_session_id = _json.load(f).get("empirica_session_id")

        if not empirica_session_id:
            try:
                from empirica.utils.session_resolver import InstanceResolver as R

                tty_session = R.tty_session(warn_if_stale=False)
                if tty_session:
                    empirica_session_id = tty_session.get("empirica_session_id")
            except Exception:
                pass

        return _lookup_session_by_id(cursor, empirica_session_id, require_active=False)
    except Exception:
        return None


def _get_session_from_files_or_db(cursor, ai_id):
    """Legacy priorities: instance-specific files, then DB query. Returns dict or None."""
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        current_instance_id = R.instance_id()
    except (ImportError, NameError):
        current_instance_id = None

    if current_instance_id:
        safe_instance = current_instance_id.replace(":", "_").replace("%", "")
        instance_suffix = f"_{safe_instance}"
        result = _search_session_files(cursor, Path.cwd(), f"active_session{instance_suffix}")
        if result:
            return result
        global_file = Path.home() / ".empirica" / f"active_session{instance_suffix}"
        if global_file.exists():
            session_id = _read_session_file(global_file)
            result = _lookup_session_by_id(cursor, session_id)
            if result:
                return result
    else:
        result = _search_session_files(cursor, Path.cwd(), "active_session")
        if result:
            return result

    # DB query: exact ai_id + STRICT instance_id (no NULL fallback)
    if current_instance_id:
        cursor.execute(
            """
            SELECT session_id, ai_id, start_time FROM sessions
            WHERE end_time IS NULL AND ai_id = ? AND instance_id = ?
            ORDER BY start_time DESC LIMIT 1
        """,
            (ai_id, current_instance_id),
        )
    else:
        cursor.execute(
            """
            SELECT session_id, ai_id, start_time FROM sessions
            WHERE end_time IS NULL AND ai_id = ?
            ORDER BY start_time DESC LIMIT 1
        """,
            (ai_id,),
        )
    row = cursor.fetchone()
    return dict(row) if row else None


def get_active_session(db: SessionDatabase, ai_id: str, stdin_claude_session_id: str | None = None) -> dict | None:
    """
    Get the active session with strict pane isolation.

    Priority:
    0. instance_projects → empirica_session_id
    1. Claude session_id → active_work → empirica_session_id
    2. Instance-specific active_session files / DB query

    IMPORTANT: Never fall back to instance_id IS NULL - that causes
    cross-pane bleeding where any pane picks up legacy sessions.
    """
    cursor = db.conn.cursor()

    result = _get_session_from_instance_projects(cursor)
    if result:
        return result

    result = _get_session_from_claude_id(cursor, stdin_claude_session_id)
    if result:
        return result

    return _get_session_from_files_or_db(cursor, ai_id)


_VECTOR_COLUMNS = (
    "engagement", "know", "do", "context", "clarity", "coherence", "signal",
    "density", "state", "change", "completion", "impact", "uncertainty",
)  # fmt: skip


def _fill_from_last_recorded(cursor, vectors: dict, session_id: str, transaction_id: str | None) -> None:
    """Add to `vectors` each vector it lacks, taken from the newest earlier row that recorded it (scoped like the caller's query)."""
    where, args = ("session_id = ? AND transaction_id = ?", (session_id, transaction_id)) if transaction_id else (
        "session_id = ?", (session_id,))  # fmt: skip
    cursor.execute(
        f"SELECT {', '.join(_VECTOR_COLUMNS)} FROM reflexes WHERE {where} ORDER BY timestamp DESC LIMIT 20", args
    )
    for row in cursor.fetchall():
        for offset, name in enumerate(_VECTOR_COLUMNS):
            if name not in vectors and row[offset] is not None:
                vectors[name] = row[offset]


def get_latest_vectors(
    db: SessionDatabase, session_id: str, transaction_session_id: str | None = None, transaction_id: str | None = None
) -> tuple:
    """
    Get latest vectors, phase, and gate decision from reflexes table.

    Args:
        db: Database connection
        session_id: Current session ID (for cache compatibility)
        transaction_session_id: The session ID where PREFLIGHT was submitted (survives compaction)
                               If provided, queries this session for vectors instead
        transaction_id: The specific transaction ID to filter by (for multi-instance isolation)
                       CRITICAL: Without this, shared sessions show wrong phase across instances

    This enables cross-session vector lookup when transactions span compaction boundaries.
    """
    cursor = db.conn.cursor()
    # Use transaction's session_id if available (survives compaction)
    lookup_session_id = transaction_session_id or session_id

    # CRITICAL: Filter by transaction_id to prevent cross-instance bleed
    # Without this, two Claudes sharing a session see each other's phases
    if transaction_id:
        cursor.execute(
            """
            SELECT phase, engagement, know, do, context,
                   clarity, coherence, signal, density,
                   state, change, completion, impact, uncertainty,
                   reflex_data
            FROM reflexes
            WHERE session_id = ? AND transaction_id = ?
            ORDER BY timestamp DESC
            LIMIT 1
        """,
            (lookup_session_id, transaction_id),
        )
    else:
        cursor.execute(
            """
            SELECT phase, engagement, know, do, context,
                   clarity, coherence, signal, density,
                   state, change, completion, impact, uncertainty,
                   reflex_data
            FROM reflexes
            WHERE session_id = ?
            ORDER BY timestamp DESC
            LIMIT 1
        """,
            (lookup_session_id,),
        )
    row = cursor.fetchone()

    if not row:
        return None, {}, None

    phase = row[0]
    vectors = {
        "engagement": row[1],
        "know": row[2],
        "do": row[3],
        "context": row[4],
        "clarity": row[5],
        "coherence": row[6],
        "signal": row[7],
        "density": row[8],
        "state": row[9],
        "change": row[10],
        "completion": row[11],
        "impact": row[12],
        "uncertainty": row[13],
    }

    # Filter out None values
    vectors = {k: v for k, v in vectors.items() if v is not None}

    # NULL = not assessed. A CHECK commonly assesses only some vectors; the rest show the value this session/transaction last
    # RECORDED for them rather than a default (a missing vector used to read 0% in red, and before that an invented 50%). One extra
    # query, only when the latest row is sparse; the transaction filter keeps another instance's values out.
    if len(vectors) < 13:
        _fill_from_last_recorded(cursor, vectors, lookup_session_id, transaction_id)

    # Extract gate decision from reflex_data (CHECK phase)
    gate_decision = None
    if row[14]:  # reflex_data column
        try:
            import json

            reflex_data = json.loads(row[14])
            gate_decision = reflex_data.get("decision")
        except Exception:
            pass

    return phase, vectors, gate_decision


def get_vector_deltas(db: SessionDatabase, session_id: str) -> dict:
    """
    Get learning deltas: PREFLIGHT → POSTFLIGHT only.

    This measures actual learning across the session, ignoring CHECK
    phases which are for gating, not learning measurement.
    """
    cursor = db.conn.cursor()

    # Get PREFLIGHT baseline (first PREFLIGHT in session)
    cursor.execute(
        """
        SELECT know, uncertainty, context, completion, engagement
        FROM reflexes
        WHERE session_id = ? AND phase = 'PREFLIGHT'
        ORDER BY timestamp ASC
        LIMIT 1
    """,
        (session_id,),
    )
    preflight = cursor.fetchone()

    # Get latest POSTFLIGHT (final state)
    cursor.execute(
        """
        SELECT know, uncertainty, context, completion, engagement
        FROM reflexes
        WHERE session_id = ? AND phase = 'POSTFLIGHT'
        ORDER BY timestamp DESC
        LIMIT 1
    """,
        (session_id,),
    )
    postflight = cursor.fetchone()

    if not preflight or not postflight:
        # Fallback: if no complete cycle, show sequential delta
        cursor.execute(
            """
            SELECT know, uncertainty, context, completion, engagement
            FROM reflexes
            WHERE session_id = ?
            ORDER BY timestamp DESC
            LIMIT 2
        """,
            (session_id,),
        )
        rows = cursor.fetchall()
        if len(rows) < 2:
            return {}
        postflight = rows[0]
        preflight = rows[1]

    deltas = {}
    keys = ["know", "uncertainty", "context", "completion", "engagement"]

    for i, key in enumerate(keys):
        post_val = postflight[i]
        pre_val = preflight[i]

        if post_val is not None and pre_val is not None:
            delta = post_val - pre_val
            if abs(delta) >= 0.05:  # Only show meaningful changes
                deltas[key] = delta

    return deltas


def format_deltas(deltas: dict) -> str:
    """Format deltas as a single summary symbol to prevent statusline overflow.

    Returns: green ✓ (net positive), red ⚠ (net negative), or white △ (neutral).
    """
    if not deltas:
        return ""

    # Calculate net direction across all vectors
    # For uncertainty, invert sign (lower uncertainty = improvement)
    net = 0.0
    for key, delta in deltas.items():
        if key == "uncertainty":
            net -= delta  # Lower uncertainty is positive
        else:
            net += delta

    if net > 0.05:
        return f"{Colors.GREEN}✓{Colors.RESET}"
    elif net < -0.05:
        return f"{Colors.RED}⚠{Colors.RESET}"
    else:
        return f"{Colors.WHITE}△{Colors.RESET}"


def format_context_window(stdin_context: dict) -> str:
    """Format context window usage from Claude Code stdin data.

    Also writes usage to a state file so other tools can read it without
    receiving CC's stdin payload:
      - ~/.empirica/context_usage.json          (legacy shared, kept for
        backwards-compat with older readers)
      - ~/.empirica/context_usage_{id}.json    (per-instance, what the
        cockpit TUI and context-shift-tracker hook read)
    """
    ctx = stdin_context.get("context_window", {})
    used_pct = ctx.get("used_percentage", 0)
    if not used_pct:
        return ""

    try:
        import json as _json_ctx
        import time as _time

        empirica_dir = Path.home() / ".empirica"
        empirica_dir.mkdir(parents=True, exist_ok=True)
        payload = _json_ctx.dumps(
            {
                "used_percentage": used_pct,
                "timestamp": _time.time(),
            }
        )
        # Legacy shared (for older readers)
        (empirica_dir / "context_usage.json").write_text(payload)
        # Per-instance (cockpit, context-shift-tracker)
        try:
            from project_resolver import get_instance_id  # type: ignore

            instance_id = get_instance_id()
        except Exception:
            try:
                from empirica.utils.session_resolver import get_instance_id

                instance_id = get_instance_id()
            except Exception:
                instance_id = None
        if instance_id:
            safe_id = instance_id.replace("/", "-").replace("%", "")
            (empirica_dir / f"context_usage_{safe_id}.json").write_text(payload)
    except Exception:
        pass

    # Color: green < 50%, yellow 50-80%, red > 80%
    if used_pct >= 80:
        color = Colors.RED
    elif used_pct >= 50:
        color = Colors.YELLOW
    else:
        color = Colors.GREEN
    # The bracketed-cell meter ([####------] 42%) is OPT-IN, not the default: it's
    # an ecodex display preference (open-weights operators watching context
    # headroom). The shared statusline must NOT change Claude Code's existing
    # plain-'%ctx' render for one harness's visual choice — so a harness that
    # wants the meter sets EMPIRICA_CTX_METER; everyone else keeps '%ctx'.
    if os.environ.get("EMPIRICA_CTX_METER", "").strip().lower() in ("1", "true", "bar"):
        cells = 10
        filled = max(0, min(cells, round(used_pct / 10)))
        bar = "#" * filled + "-" * (cells - filled)
        return f"{color}[{bar}] {int(used_pct)}%{Colors.RESET}"
    return f"{color}{int(used_pct)}%ctx{Colors.RESET}"


def _append_postflight_deltas(parts, phase, deltas):
    """Append delta indicator to parts if phase is POSTFLIGHT and deltas exist."""
    if phase == "POSTFLIGHT" and deltas:
        delta_str = format_deltas(deltas)
        if delta_str:
            parts.append(f"Δ {delta_str}")


def format_model(stdin_context: dict | None) -> str:
    """Format the active model as a white 🧠 <name> tag from Claude Code stdin data.

    Francisco wants the glyph; his terminal is the only instrument that can judge
    it, and it reported two distinct failures during tuning:
      - "Fable " — 🧠 is double-cell and some terminals advance only one, so the
        width error eats the last character. A TRAILING space absorbs that
        sacrificially.
      - "F Fable 5" — the glyph collided with the name when they were adjacent.
        A space BETWEEN glyph and name keeps them apart.
    Both paddings are load-bearing; do not "tidy" them away. WHITE, not GRAY:
    GRAY is \033[90m ("bright black"), invisible on a dark terminal.

    LOCAL CUSTOMISATION — re-applied by imac-reapply-local step 10; upstream
    PR #411 proposes it as a built-in option.

    Suppressed when EMPIRICA_STATUS_MODEL is 0|false|off (default: shown).
    """
    if os.environ.get("EMPIRICA_STATUS_MODEL", "").strip().lower() in ("0", "false", "off"):
        return ""
    if not stdin_context:
        return ""
    model = stdin_context.get("model") or {}
    name = model.get("display_name") or model.get("id")
    if not name:
        return ""
    return f"{Colors.WHITE}🧠 {name}{Colors.RESET} "


def _format_statusline_header(project_name, vectors, threshold_info):
    """Build the common header: [label] confidence threshold + extensions.

    Returns (label, parts_list).
    """
    label = project_name or "empirica"
    if len(label) > 20:
        label = label[:18] + ".."

    confidence = calculate_confidence(vectors)
    conf_str = format_confidence(confidence)

    # Threshold (↕XX%) intentionally not rendered in live statusline. It's
    # Sentinel-scoped (set/dynamically-adjusted at session level, not per
    # action) and not actionable for the AI mid-tool-call. Helpers
    # `get_dynamic_threshold` + `format_threshold` remain available for
    # `empirica sentinel-status` and debug surfaces. Pass threshold_info=None
    # from callers to keep the live statusline tight.
    parts = [f"{Colors.GREEN}[{label}]{Colors.RESET} {conf_str}"]

    ext_str = read_statusline_extensions()
    if ext_str:
        parts.append(ext_str)

    return label, parts


def _format_statusline_default(parts, phase, vectors, deltas, gate_decision, open_counts, stdin_context):
    """Format the 'default' mode statusline sections."""
    parts.append(format_open_counts(open_counts))

    composite_phase: str | None = None
    if phase:
        work_phase = determine_work_phase(phase, gate_decision)
        composite_phase = "check" if phase == "CHECK" else work_phase
        composite = calculate_phase_composite(vectors, composite_phase)
        parts.append(format_phase_state(phase, work_phase, composite, gate_decision))

    # Vector pair adjacent to the composite. Drawn from the SAME vector
    # set the composite represents — avoids the "POST 🔨75% │ K:95% C:95%"
    # mis-inference where the eye reads K/C as "ingredients" of the 75%,
    # when in fact POST's composite uses execution vectors
    # (state/change/completion/impact) and K/C are foundation vectors.
    #
    # CHECK composite always uses 'check' formula regardless of gate
    # decision, so K/C stays through CHECK→proceed (matches composite).
    # POSTFLIGHT composite uses execution vectors, pair switches to S/Δ.
    if vectors:
        if composite_phase == "praxic":
            state = vectors.get("state", 0.0)
            change = vectors.get("change", 0.0)
            parts.append(f"{format_vector_colored('S', state)} {format_vector_colored('Δ', change)}")
        else:
            know = vectors.get("know", 0.0)
            context = vectors.get("context", 0.0)
            parts.append(f"{format_vector_colored('K', know)} {format_vector_colored('C', context)}")

    _append_postflight_deltas(parts, phase, deltas)

    if stdin_context:
        ctx_str = format_context_window(stdin_context)
        if ctx_str:
            parts.append(ctx_str)

    return " │ ".join(parts)


_RATING_COLOR = {
    "great": Colors.BRIGHT_GREEN,
    "good": Colors.GREEN,
    "average": Colors.YELLOW,
    "poor": Colors.RED,
}

#: fire for very good, a tick for good, a dash for average, a cross for below average. `pending` (not graded
#: yet) and `unrated` (too little evidence) are not grades, so they get neither a mark of praise nor of failure.
_RATING_SYMBOL = {"great": "🔥", "good": "✓", "average": "-", "poor": "✗", "pending": "…", "unrated": "?"}


def learning_symbol(rating: str) -> str:
    """The mark shown after the delta sign for a learning rating."""
    return _RATING_SYMBOL.get(rating, "?")


def _format_statusline_compact(label, phase, vectors, gate_decision, open_counts, artifacts, post_test, stdin_context):
    """The compact default, one short line.

    practice | stage confidence | G U A F/D | Δ learning mark | context | investigate or act - model
    """
    post_test = post_test or {}
    artifacts = artifacts or {}
    counts = open_counts or {}
    tested = bool(post_test.get("tested"))

    parts = [f"{Colors.BLACK_ON_WHITE} {label} {Colors.RESET}"]

    stage = cascade_stage(phase, tested)
    confidence = calculate_confidence(vectors) if vectors else None
    conf_str = f" {_color_by_value(confidence)}{int(confidence * 100)}%{Colors.RESET}" if confidence is not None else ""
    parts.append(f"{Colors.BLUE}{stage}{Colors.RESET}{conf_str}")

    f_n, d_n = artifacts.get("findings", 0), artifacts.get("decisions", 0)
    artifact_color = Colors.GREEN if (f_n or d_n) else Colors.GRAY
    parts.append(
        f"{Colors.WHITE}G{count_label(counts, 'open_goals')} U{count_label(counts, 'open_unknowns')} "
        f"A{count_label(counts, 'open_assumptions')}{Colors.RESET} {artifact_color}F{f_n}/D{d_n}{Colors.RESET}"
    )

    rating = learning_rating(post_test.get("score"), post_test.get("coverage"))
    rating_color = _RATING_COLOR.get(rating, Colors.GRAY)
    parts.append(f"{Colors.GRAY}Δ{Colors.RESET} {rating_color}{learning_symbol(rating)}{Colors.RESET}")

    if stdin_context:
        ctx_str = format_context_window(stdin_context)
        if ctx_str:
            parts.append(ctx_str)

    work = "act" if determine_work_phase(phase, gate_decision) == "praxic" else "investigate"
    emoji = "🔨" if work == "act" else "🔍"
    model = (format_model(stdin_context) or "").strip()
    tail = f"{emoji} {work} - {model}" if model else f"{emoji} {work}"
    parts.append(tail)
    return " │ ".join(parts)


def compose_output(output: str, mode: str, stdin_context: dict | None) -> str:
    """The final line. The compact layout carries the model inline; every other layout gets the tag after a 3-space gap,
    outside the ' │ '-joined cells, so it reads as harness state."""
    if mode == "compact":
        return output
    model_tag = format_model(stdin_context)
    return f"{output}   {model_tag}" if model_tag else output


def _format_statusline_learning(parts, phase, vectors, deltas, open_counts):
    """Format the 'learning' mode statusline sections."""
    parts.append(format_open_counts(open_counts))

    if phase:
        parts.append(f"{phase}")

    if vectors:
        all_keys = ["know", "uncertainty", "context", "clarity", "completion"]
        parts.append(format_vectors_compact(vectors, keys=all_keys, use_percentage=True))

    _append_postflight_deltas(parts, phase, deltas)
    return " │ ".join(parts)


def _format_statusline_full(label, session, phase, vectors, deltas, goal):
    """Format the 'full' mode statusline."""
    ai_id = session.get("ai_id", "unknown")
    session_id = session.get("session_id", "????")[:4]
    parts = [f"{Colors.BRIGHT_CYAN}[{label}:{ai_id}@{session_id}]{Colors.RESET}"]

    if goal:
        completed, total = goal.get("subtask_progress", (0, 0))
        goal_str = format_goal_progress(goal)
        if total > 0:
            goal_str += f" ({completed}/{total})"
        parts.append(goal_str)
    else:
        parts.append(f"{Colors.GRAY}no goal{Colors.RESET}")

    if phase:
        parts.append(f"{Colors.BLUE}{phase}{Colors.RESET}")

    if vectors:
        all_keys = ["know", "uncertainty", "context", "clarity", "engagement", "completion", "impact"]
        parts.append(format_vectors_compact(vectors, keys=all_keys, use_percentage=True))

    _append_postflight_deltas(parts, phase, deltas)
    return " │ ".join(parts)


def format_statusline(
    session: dict,
    phase: str,
    vectors: dict,
    deltas: dict | None = None,
    mode: str = "default",
    gate_decision: str | None = None,
    goal: dict | None = None,
    open_counts: dict | None = None,
    project_name: str | None = None,
    threshold_info: tuple | None = None,
    stdin_context: dict | None = None,
    artifacts: dict | None = None,
    post_test: dict | None = None,
) -> str:
    """Format the statusline based on mode."""
    if mode == "compact":
        label = project_name or "empirica"
        if len(label) > 20:
            label = label[:18] + ".."
        return _format_statusline_compact(
            label, phase, vectors, gate_decision, open_counts, artifacts, post_test, stdin_context
        )

    label, parts = _format_statusline_header(project_name, vectors, threshold_info)

    if mode == "basic":
        return " ".join(parts)
    elif mode in ("expanded", "default"):
        return _format_statusline_default(parts, phase, vectors, deltas, gate_decision, open_counts, stdin_context)
    elif mode == "learning":
        return _format_statusline_learning(parts, phase, vectors, deltas, open_counts)
    else:
        return _format_statusline_full(label, session, phase, vectors, deltas, goal)


def build_statusline_data(
    session: dict,
    phase: str,
    vectors: dict,
    deltas: dict | None = None,
    gate_decision: str | None = None,
    goal: dict | None = None,
    open_counts: dict | None = None,
    project_name: str | None = None,
    project_path: str | None = None,
    ai_id: str | None = None,
) -> dict:
    """
    Build structured statusline data for JSON output.

    This enables TUI/GUI dashboards to consume statusline state.
    Extensions are read from ~/.empirica/statusline_ext/*.json (the statusline_ext protocol).

    Returns:
        {
            'project': {'name': str, 'path': str},
            'session': {'id': str, 'ai_id': str},
            'epistemic': {'phase': str, 'vectors': dict, 'deltas': dict, 'confidence': float},
            'goals': {'open': int, 'completion': float},
            'unknowns': {'open': int, 'blockers': int},
            'gate': {'decision': str},
            'extensions': [{'label': str, ...}, ...],
            'timestamp': float,
        }
    """
    import time

    confidence = calculate_confidence(vectors) if vectors else 0.0

    # Read extensions from statusline_ext JSON protocol
    extensions = _read_statusline_extensions_data()

    return {
        "project": {
            "name": project_name,
            "path": project_path,
        },
        "session": {
            "id": session.get("session_id") if session else None,
            "ai_id": ai_id or (session.get("ai_id") if session else None),
        },
        "epistemic": {
            "phase": phase,
            "vectors": vectors or {},
            "deltas": deltas or {},
            "confidence": confidence,
        },
        "goals": {
            "open": open_counts.get("open_goals", 0) if open_counts else 0,
            "active": goal.get("objective") if goal else None,
            "completion": open_counts.get("completion", 0.0) if open_counts else 0.0,
        },
        "unknowns": {
            "open": open_counts.get("open_unknowns", 0) if open_counts else 0,
            "blockers": open_counts.get("goal_linked_unknowns", 0) if open_counts else 0,
        },
        "unreadable_counts": list(open_counts.get("unreadable") or []) if open_counts else [],
        "gate": {
            "decision": gate_decision,
        },
        "extensions": extensions,
        "timestamp": time.time(),
    }


def format_tmux_statusline(confidence: float, phase: str) -> str:
    """
    Format a super-compact statusline for tmux status-right.

    Target: ~20 characters max for tmux status bar
    Format: "E:💡63% PRE"
    """
    pct = int(confidence * 100) if confidence else 0

    # Confidence emoji (no ANSI colors for tmux)
    if confidence >= 0.75:
        emoji = "⚡"
    elif confidence >= 0.50:
        emoji = "💡"
    elif confidence >= 0.35:
        emoji = "💫"
    else:
        emoji = "🌑"

    # Phase abbreviation
    phase_abbrev = {
        "PREFLIGHT": "PRE",
        "CHECK": "CHK",
        "POSTFLIGHT": "POST",
        "INVESTIGATE": "INV",
    }.get(phase, phase[:3] if phase else "---")

    return f"E:{emoji}{pct}% {phase_abbrev}"


def _check_off_record() -> bool:
    """Check if Empirica is paused (off-record). Prints status and returns True to exit.

    Resolves the per-instance pause file FIRST (matches sentinel-gate.py
    semantics): TUI / `empirica sentinel pause --instance <ID>` writes
    `~/.empirica/sentinel_paused_{instance_id}`. The global file is the
    fallback for "all instances paused" scope.
    """
    base_dir = Path.home() / ".empirica"
    instance_pause_file: Path | None = None
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        inst_id = R.instance_id()
        if inst_id:
            safe_id = inst_id.replace("/", "-").replace("%", "")
            instance_pause_file = base_dir / f"sentinel_paused_{safe_id}"
    except Exception:
        instance_pause_file = None

    pause_file: Path | None = None
    if instance_pause_file is not None and instance_pause_file.exists():
        pause_file = instance_pause_file
    else:
        global_file = base_dir / "sentinel_paused"
        if global_file.exists():
            pause_file = global_file

    if pause_file is None:
        return False

    try:
        import json as _json
        import time as _time

        text = pause_file.read_text().strip()
        gap_str = ""
        # TUI / CLI write a plain reason string; the legacy global file
        # used a JSON blob with paused_at. Render age from mtime when no
        # JSON is parseable, falling back to no age string.
        try:
            pause_data = _json.loads(text) if text else {}
            paused_at = pause_data.get("paused_at", 0)
        except (ValueError, _json.JSONDecodeError):
            paused_at = pause_file.stat().st_mtime
        if paused_at:
            gap_minutes = int((_time.time() - paused_at) / 60)
            if gap_minutes < 60:
                gap_amount = f"{gap_minutes}m"
            else:
                gap_amount = f"{gap_minutes // 60}h{gap_minutes % 60}m"
            gap_str = f" {Colors.GRAY}({gap_amount}){Colors.RESET}"
        print(f"{Colors.GRAY}[empirica]{Colors.RESET} {Colors.YELLOW}OFF-RECORD{Colors.RESET}{gap_str}")
    except Exception:
        print(f"{Colors.GRAY}[empirica]{Colors.RESET} {Colors.YELLOW}OFF-RECORD{Colors.RESET}")
    return True


def _read_stdin_context() -> tuple:
    """Read Claude Code stdin context (JSON). Returns (stdin_context, claude_session_id)."""
    try:
        import json as _json
        import select

        if not sys.stdin.isatty():
            ready, _, _ = select.select([sys.stdin], [], [], 0.1)
            if ready:
                raw = sys.stdin.read()
                if raw and raw.strip():
                    ctx = _json.loads(raw.strip())
                    return ctx, ctx.get("session_id")
    except Exception:
        pass
    return {}, None


def _resolve_project_name(db, session) -> tuple:
    """Resolve project_id and project_name from session or most recent session.

    Returns (project_id, project_name).
    """
    project_id = None
    project_name = None
    cursor = db.conn.cursor()

    if session:
        cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session["session_id"],))
        row = cursor.fetchone()
        if row and row[0]:
            project_id = row[0]
            cursor.execute("SELECT name FROM projects WHERE id = ?", (project_id,))
            prow = cursor.fetchone()
            if prow:
                project_name = prow[0]

    if not project_name:
        cursor.execute("""
            SELECT p.name FROM projects p
            JOIN sessions s ON s.project_id = p.id
            ORDER BY s.start_time DESC LIMIT 1
        """)
        prow = cursor.fetchone()
        if prow:
            project_name = prow[0]

    return project_id, project_name


def _read_open_transaction(project_path) -> tuple:
    """Read active transaction file for instance isolation.

    Returns (transaction_session_id, transaction_id).
    """
    try:
        import json as _json

        from empirica.utils.session_resolver import InstanceResolver as R

        suffix = R.instance_suffix()
        if project_path:
            tx_path = Path(project_path) / ".empirica" / f"active_transaction{suffix}.json"
        else:
            tx_path = Path.home() / ".empirica" / f"active_transaction{suffix}.json"
        if tx_path and tx_path.exists():
            with open(tx_path) as f:
                tx_data = _json.load(f)
            if tx_data.get("status") == "open":
                return tx_data.get("session_id"), tx_data.get("transaction_id")
    except Exception:
        pass
    return None, None


def main():
    """Main statusline generation."""
    try:
        mode = resolve_status_mode()
        output_json = "--json" in sys.argv or os.getenv("EMPIRICA_STATUS_JSON", "").lower() == "true"
        output_tmux = "--tmux" in sys.argv or os.getenv("EMPIRICA_STATUS_TMUX", "").lower() == "true"
        ai_id = get_ai_id()

        # HEADLESS CHECK
        try:
            from empirica.utils.session_resolver import InstanceResolver as R

            if R.is_headless():
                return
        except ImportError:
            pass

        if _check_off_record():
            return

        stdin_context, stdin_claude_session_id = _read_stdin_context()
        project_path = _resolve_project_path(stdin_claude_session_id)

        if not project_path:
            print(f"{Colors.GRAY}[no project]{Colors.RESET}")
            return

        db_path = Path(project_path) / ".empirica" / "sessions" / "sessions.db"
        db = SessionDatabase(db_path=str(db_path))

        session = get_active_session(db, ai_id, stdin_claude_session_id=stdin_claude_session_id)
        project_id, project_name = _resolve_project_name(db, session)

        if not session:
            label = project_name or ai_id
            if len(label) > 20:
                label = label[:18] + ".."
            print(f"{Colors.GRAY}[{label}:inactive]{Colors.RESET}")
            db.close()
            return

        session_id = session["session_id"]
        transaction_session_id, transaction_id = _read_open_transaction(project_path)

        if transaction_id:
            phase, vectors, gate_decision = get_latest_vectors(db, session_id, transaction_session_id, transaction_id)
        else:
            phase, vectors, gate_decision = get_latest_vectors(db, session_id)

        deltas = get_vector_deltas(db, transaction_session_id or session_id)
        goal = get_active_goal(db, session_id)
        practitioner = (
            _resolve_claude_session_id(stdin_claude_session_id)
            if statusline_count_scope(project_path) == "practitioner"
            else None
        )
        open_counts = get_open_counts(db, session_id, project_id=project_id, practitioner_id=practitioner)
        artifacts = post_test = None
        if mode == "compact":
            # Only the compact line shows these, so only it pays for the three small queries.
            tx_for_counts = transaction_id or get_latest_transaction_id(db, session_id, transaction_session_id)
            artifacts = get_transaction_artifacts(db, tx_for_counts)
            post_test = get_post_test(db, tx_for_counts)
        # threshold_info intentionally not fetched — Sentinel-scoped, not surfaced live
        db.close()

        if output_json:
            import json

            data = build_statusline_data(
                session,
                phase,
                vectors,
                deltas,
                gate_decision=gate_decision,
                goal=goal,
                open_counts=open_counts,
                project_name=project_name,
                project_path=project_path,
                ai_id=ai_id,
            )
            print(json.dumps(data, indent=2))
            return

        if output_tmux:
            confidence = calculate_confidence(vectors) if vectors else 0.0
            print(format_tmux_statusline(confidence, phase))
            return

        output = format_statusline(
            session,
            phase,
            vectors,
            deltas,
            mode,
            gate_decision=gate_decision,
            goal=goal,
            open_counts=open_counts,
            project_name=project_name,
            threshold_info=None,
            stdin_context=stdin_context,
            artifacts=artifacts,
            post_test=post_test,
        )
        # Outside the other layouts the model tag follows a 3-space gap so it reads as harness state;
        # the compact layout carries it inline (see compose_output).
        print(compose_output(output, mode, stdin_context))

    except Exception as e:
        print(f"{Colors.GRAY}[empirica:error]{Colors.RESET}")
        try:
            from empirica.config.path_resolver import get_empirica_root

            with open(get_empirica_root() / "statusline.log", "a") as f:
                f.write(f"ERROR: {e}\n")
        except Exception:
            pass


if __name__ == "__main__":
    main()
