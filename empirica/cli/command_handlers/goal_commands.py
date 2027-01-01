"""
Goal Commands - MCP v2 Integration Commands

Handles CLI commands for:
- goals-create: Create new goal
- goals-add-task: Add task to existing goal
- goals-complete-task: Mark task as complete
- goals-get-tasks: List tasks for a goal
- goals-progress: Get goal completion progress
- goals-list: List goals
- sessions-resume: Resume previous sessions

These commands provide JSON output for MCP v2 server integration.
"""

import json
import logging
import os
import re
import subprocess
import sys
import time

from empirica.data import goal_status_events as _gse
from empirica.utils.session_resolver import InstanceResolver as R

from ..cli_utils import handle_cli_error, parse_json_safely, printed

logger = logging.getLogger(__name__)


_CRITERION_RE = re.compile(
    r"^\s*(?P<method>[a-z_]+)"
    r"\s*:\s*(?P<metric>[A-Za-z0-9_\-./]+)"
    r"\s*@\s*(?P<op>>=|<=)"
    r"\s*(?P<threshold>-?\d+(?:\.\d+)?)\s*$"
)


def _parse_criterion_entry(entry):
    """Build a SuccessCriterion from a CLI entry.

    Supports three input forms:

    1. Bare string ("All subtasks complete") → completion criterion with
       no threshold. Backward-compatible default for users who don't care
       about the typed syntax.

    2. Typed expression "method:metric@op:threshold" — e.g.
         "quality_gate:prose_stylometry_composite_drift@<=0.25"
         "completion:subtask_ratio@>=0.9"
       Parsed into SuccessCriterion(validation_method=method,
       description=metric, threshold=threshold, operator=op). The op is kept
       and every threshold evaluator (quality_gate, completion, tests_pass,
       committed) compares with it, against the quantity the metric's name
       promises: ruff_violation_density@<=0.25 reads the per-100-lines density
       in raw_value, not the higher-is-better score stored as value
       (criterion_evaluators.builtin.NAMED_MEASURE_KEYS). A metric stored only
       as a transformed score (SCORE_VALUED_METRICS: radon_avg_complexity,
       test_coverage_percent, ...) cannot honour an operator: such a criterion
       is skipped with the reason, not compared on the wrong quantity.

    3. dict {description, validation_method, threshold, is_required} —
       passed through directly. Used by programmatic callers.

    Falls back to bare-string completion criterion on any parse failure.
    """
    import uuid as _uuid

    from empirica.core.goals.types import SuccessCriterion

    if isinstance(entry, dict):
        return SuccessCriterion(
            id=entry.get("id") or str(_uuid.uuid4()),
            description=str(entry.get("description", "")),
            validation_method=entry.get("validation_method", "completion"),
            threshold=entry.get("threshold"),
            is_required=entry.get("is_required", True),
            is_met=entry.get("is_met", False),
            operator=entry.get("operator") if entry.get("operator") in ("<=", ">=") else None,
        )

    raw = str(entry)
    m = _CRITERION_RE.match(raw)
    if not m:
        return SuccessCriterion(
            id=str(_uuid.uuid4()),
            description=raw,
            validation_method="completion",
            is_required=True,
            is_met=False,
        )

    try:
        threshold = float(m.group("threshold"))
    except ValueError:
        return SuccessCriterion(
            id=str(_uuid.uuid4()),
            description=raw,
            validation_method="completion",
            is_required=True,
            is_met=False,
        )

    return SuccessCriterion(
        id=str(_uuid.uuid4()),
        description=m.group("metric"),
        validation_method=m.group("method"),
        threshold=threshold,
        is_required=True,
        is_met=False,
        operator=m.group("op"),
    )


def _check_for_similar_goals_helper(cursor, db, objective, session_id, similar, threshold):
    """Extracted from _check_for_similar_goals to reduce complexity."""
    if not similar:
        try:
            # Auto-detect project ID from session
            project_id = None
            try:
                from empirica.data.session_database import SessionDatabase

                db = SessionDatabase()
                cursor = db.conn.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
                row = cursor.fetchone()
                if row:
                    project_id = row[0]
                db.close()
            except Exception:
                pass

            if project_id:
                result = subprocess.run(
                    [
                        "empirica",
                        "goals-search",
                        objective[:100],
                        "--project-id",
                        project_id,
                        "--status",
                        "in_progress",
                        "--limit",
                        "3",
                        "--threshold",
                        str(threshold),
                        "--output",
                        "json",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    cwd=os.getcwd(),
                )
                if result.returncode == 0:
                    search_result = json.loads(result.stdout)
                    for goal in search_result.get("results", []):
                        score = goal.get("score", 0)
                        if score >= threshold:
                            similar.append(
                                {
                                    "goal_id": goal.get("id"),
                                    "objective": goal.get("objective"),
                                    "session_id": goal.get("session_id"),
                                    "match_type": "semantic",
                                    "score": score,
                                }
                            )
        except Exception as e:
            logger.debug(f"Semantic duplicate check failed: {e}")


def _check_for_similar_goals(objective: str, session_id: str | None = None, threshold: float = 0.85) -> list:
    """Check for similar existing goals using text matching and semantic search.

    Args:
        objective: The new goal's objective text
        session_id: Optional session ID for context
        threshold: Similarity threshold (0.0-1.0)

    Returns:
        List of similar goals found, empty if none
    """
    import re

    similar = []

    # Normalize objective text for comparison
    def normalize(text: str) -> str:
        """Normalize text for comparison by removing special characters and lowercasing."""
        return re.sub(r"[^\w\s]", "", text.lower().strip())

    normalized_objective = normalize(objective)

    # Strategy 1: Check database for exact/near-exact text matches
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        # open-goal-ok: duplicate-objective check; a recently abandoned objective is a duplicate worth seeing
        cursor = db.conn.execute("""
            SELECT id, objective, session_id, is_completed, created_timestamp
            FROM goals
            WHERE is_completed = 0
            ORDER BY created_timestamp DESC
            LIMIT 50
        """)
        for row in cursor.fetchall():
            existing_obj = normalize(row[1] or "")
            # Check for exact match or high substring overlap
            if existing_obj == normalized_objective:
                similar.append(
                    {"goal_id": row[0], "objective": row[1], "session_id": row[2], "match_type": "exact", "score": 1.0}
                )
            elif normalized_objective in existing_obj or existing_obj in normalized_objective:
                # Substring match - one contains the other
                similar.append(
                    {
                        "goal_id": row[0],
                        "objective": row[1],
                        "session_id": row[2],
                        "match_type": "substring",
                        "score": 0.9,
                    }
                )
        db.close()
    except Exception as e:
        logger.debug(f"Database duplicate check failed: {e}")

    # Strategy 2: Semantic search via Qdrant (if available)
    _check_for_similar_goals_helper(cursor, db, objective, session_id, similar, threshold)

    # Deduplicate by goal_id
    seen = set()
    unique = []
    for s in similar:
        if s["goal_id"] not in seen:
            seen.add(s["goal_id"])
            unique.append(s)

    return unique


def _link_goal_to_beads(args, config_data, goal, objective, scope_breadth, scope_duration, output_format):
    """Create linked BEADS issue for a goal. Returns issue_id or None."""
    use_beads = getattr(args, "use_beads", False) or (config_data and config_data.get("use_beads", False))
    if not use_beads and not hasattr(args, "use_beads"):
        try:
            from empirica.config.project_config_loader import load_project_config

            project_config = load_project_config()
            if project_config and project_config.default_use_beads:
                use_beads = True
        except Exception:
            pass

    if not use_beads:
        return None

    try:
        from empirica.integrations.beads import BeadsAdapter

        beads = BeadsAdapter()
        if not beads.is_available():
            msg = (
                "⚠️  BEADS integration requested but 'bd' CLI not found.\n\n"
                "To use BEADS: pip install beads-project && bd init\n"
                "Or omit --use-beads to create goal without issue tracking."
            )
            logger.warning("BEADS not available")
            print(f"\n{msg}", file=sys.stderr)
            return None

        priority = 1 if scope_breadth > 0.7 else (2 if scope_breadth > 0.3 else 3)
        issue_type = "epic" if scope_breadth > 0.7 else "feature"
        issue_id = beads.create_issue(
            title=objective,
            description=f"Empirica Goal {goal.id[:8]}\nScope: breadth={scope_breadth:.2f}, duration={scope_duration:.2f}",
            priority=priority,
            issue_type=issue_type,
            labels=["empirica"],
        )

        if issue_id:
            from empirica.data.session_database import SessionDatabase

            temp_db = SessionDatabase()
            temp_db.conn.execute("UPDATE goals SET beads_issue_id = ? WHERE id = ?", (issue_id, goal.id))
            temp_db.conn.commit()
            temp_db.close()
            logger.info(f"Linked goal {goal.id[:8]} to BEADS issue {issue_id}")
        return issue_id
    except Exception as e:
        logger.warning(f"BEADS integration failed: {e}")
        return None


_INITIAL_STATUSES = ("planned", "in_progress", "blocked")


def _initial_status(args, config_data: dict | None) -> str:
    """The goal's starting status: an explicit --status, else the config's, else in_progress. An explicit flag wins over
    the config, as flags usually do (before goal 3043656d the flag was never read in config mode, so piping JSON with
    --status planned made an in_progress goal). An unknown config status is refused, not ignored."""
    flag = getattr(args, "status", None)
    if flag:
        return flag
    status = (config_data or {}).get("status")
    if status is None:
        return "in_progress"
    if status not in _INITIAL_STATUSES:
        raise ValueError(f"config status {status!r} is not one of {', '.join(_INITIAL_STATUSES)}")
    return status


def _parse_goal_config(args):
    """Parse goal config from file/stdin or legacy CLI flags.

    Returns:
        dict with keys: session_id, objective, scope_breadth, scope_duration,
        scope_coordination, success_criteria_list, estimated_complexity,
        constraints, metadata, output_format, config_data
    """
    import os

    config_data = None
    if hasattr(args, "config") and args.config:
        if args.config == "-":
            config_data = parse_json_safely(sys.stdin.read())
        else:
            if not os.path.exists(args.config):
                print(json.dumps({"ok": False, "error": f"Config file not found: {args.config}"}))
                sys.exit(1)
            with open(args.config) as f:
                config_data = parse_json_safely(f.read())

    if config_data:
        session_id = config_data.get("session_id")
        objective = config_data.get("objective")
        description = config_data.get("description")

        scope_config = config_data.get("scope", {})
        if isinstance(scope_config, dict):
            scope_breadth = scope_config.get("breadth", 0.3)
            scope_duration = scope_config.get("duration", 0.2)
            scope_coordination = scope_config.get("coordination", 0.1)
        else:
            scope_breadth = 0.3
            scope_duration = 0.2
            scope_coordination = 0.1

        success_criteria_list = config_data.get("success_criteria", [])
        estimated_complexity = config_data.get("estimated_complexity")
        constraints = config_data.get("constraints")
        metadata = config_data.get("metadata")
        engagement_id = config_data.get("engagement_id")
        output_format = "json"
    else:
        session_id = args.session_id
        objective = args.objective
        description = getattr(args, "description", None)
        scope_breadth = float(args.scope_breadth) if hasattr(args, "scope_breadth") and args.scope_breadth else 0.3
        scope_duration = float(args.scope_duration) if hasattr(args, "scope_duration") and args.scope_duration else 0.2
        scope_coordination = (
            float(args.scope_coordination) if hasattr(args, "scope_coordination") and args.scope_coordination else 0.1
        )
        estimated_complexity = getattr(args, "estimated_complexity", None)
        constraints = _json_option("--constraints", args.constraints, list, '["no network"]')
        metadata = _json_option("--metadata", args.metadata, dict, '{"team": "core"}')
        engagement_id = getattr(args, "engagement_id", None)
        output_format = getattr(args, "output", "json")

        success_criteria_list = _parse_legacy_success_criteria(args)

    if not engagement_id:
        engagement_id = _inherit_engagement_from_transaction()

    kind = (config_data or {}).get("kind") if config_data else getattr(args, "kind", None)
    if kind:
        from empirica.core.work_kinds import KINDS

        if kind not in KINDS:
            raise ValueError(f"kind {kind!r} is not one of {', '.join(KINDS)}")
        metadata = {**(metadata if isinstance(metadata, dict) else {}), "kind": kind}

    return {
        "session_id": session_id,
        "objective": objective,
        "description": description,
        "scope_breadth": scope_breadth,
        "scope_duration": scope_duration,
        "scope_coordination": scope_coordination,
        "success_criteria_list": success_criteria_list,
        "estimated_complexity": estimated_complexity,
        "constraints": constraints,
        "metadata": metadata,
        "engagement_id": engagement_id,
        "output_format": output_format,
        "config_data": config_data,
    }


def _inherit_engagement_from_transaction():
    """Engagement reference declared at PREFLIGHT, inherited by the window's goals.

    `preflight-submit` accepts `engagement_id` and persists it on the active
    transaction file; a goal created inside that window without its own
    `--engagement-id` carries the same reference. This is the habit-path fix
    autonomy asked for (prop_764q2pdzgzfo5hzn4v6xxopywm): `goals-create
    --engagement-id` existed and was populated 0 of 186 times, because a
    separate stamping step after work starts is a chore that gets skipped.

    Core treats the id as an opaque foreign key — engagement entities, their
    types, and what those types mean are the workspace layer's (David's
    boundary ruling, 2026-09-11: no business semantics in the open core).

    Only an OPEN transaction donates — POSTFLIGHT preserves enrichment fields
    on the closed file, and a goal created between transactions must not
    inherit the previous window's engagement.
    """
    try:
        tx = R.transaction_read()
        if tx and tx.get("status") == "open":
            return tx.get("engagement_id")
    except Exception as e:
        # Debug-visible, not silent: an unreadable transaction file otherwise
        # renders identically to "no transaction open", and the goal quietly
        # files as engagement-less.
        logger.debug(f"engagement inheritance skipped (transaction file unreadable): {e}")
    return None


#: Shown when goals-create fills in the default success criterion, which no evaluator can check.
DEFAULT_CRITERION_HINT = (
    "no success criteria given, so the default 'Goal completion achieved' was recorded, which nothing can check. Where a "
    "check can reach it, pass --success-criteria-file with typed criteria (tests_pass, committed, artifact_exists, "
    "quality_gate), or 'undetermined' when none can; /epistemic-transaction has the table"
)


def _parse_legacy_success_criteria(args):
    """Parse success criteria from legacy CLI flags (file, stdin, or inline).

    Returns:
        list of success criteria strings/dicts
    """
    import os

    success_criteria_list = []
    if hasattr(args, "success_criteria_file") and args.success_criteria_file:
        if not os.path.exists(args.success_criteria_file):
            print(f"❌ Error: File not found: {args.success_criteria_file}", file=sys.stderr)
            sys.exit(1)
        with open(args.success_criteria_file) as f:
            success_criteria_list = parse_json_safely(f.read())
    elif hasattr(args, "success_criteria") and args.success_criteria:
        if args.success_criteria == "-":
            success_criteria_list = parse_json_safely(sys.stdin.read())
        elif args.success_criteria.strip().startswith("["):
            success_criteria_list = parse_json_safely(args.success_criteria)
        else:
            success_criteria_list = [args.success_criteria]

    if isinstance(success_criteria_list, str):
        success_criteria_list = [success_criteria_list]

    return success_criteria_list


def _resolve_goal_session(session_id, config_data, args):
    """Resolve session_id, target_project_id, and validate required fields.

    Returns:
        (session_id, target_project_id, is_cross_project)
    Exits on validation failure.
    """
    target_project_id = None
    if config_data:
        target_project_id = config_data.get("project_id")
    elif hasattr(args, "project_id") and args.project_id:
        target_project_id = args.project_id

    if not session_id:
        session_id = R.session_id()

    is_cross_project = bool(target_project_id)
    if not session_id and is_cross_project:
        session_id = "cross-project"

    return session_id, target_project_id, is_cross_project


def _check_goal_duplicates(objective, session_id, output_format, args, config_data):
    """Check for duplicate goals (unless --force). Exits if duplicates found."""
    force_create = getattr(args, "force", False) or (config_data and config_data.get("force", False))
    if not force_create:
        similar_goals = _check_for_similar_goals(objective, session_id)
        if similar_goals:
            if output_format == "json":
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "error": "Similar goal(s) already exist",
                            "similar_goals": similar_goals,
                            "hint": "Use --force to create anyway, or continue the existing goal",
                            "objective": objective,
                        }
                    )
                )
            else:
                print("⚠️  Similar goal(s) found:")
                for sg in similar_goals:
                    print(f"   - {sg['objective'][:60]}... (score: {sg.get('score', 'N/A')})")
                print("\n   Use --force to create anyway")
            sys.exit(1)


def _build_and_save_goal(
    objective,
    success_criteria_list,
    scope_breadth,
    scope_duration,
    scope_coordination,
    estimated_complexity,
    constraints,
    metadata,
    session_id,
    is_cross_project,
    target_project_id,
    config_data,
    args,
    description=None,
    engagement_id=None,
):
    """Build Goal object and save to database.

    Returns:
        (goal, goal_repo, success_criteria_objects, scope, success, target_project_id)
    """
    from empirica.core.goals.repository import GoalRepository
    from empirica.core.goals.types import Goal, ScopeVector

    scope = ScopeVector(breadth=scope_breadth, duration=scope_duration, coordination=scope_coordination)

    if not success_criteria_list:
        success_criteria_list = ["Goal completion achieved"]

    # Resolve cross-project DB path
    goal_repo_db_path = None
    if is_cross_project and target_project_id:
        from empirica.cli.command_handlers.artifact_log_commands import UnresolvableProjectError, _get_db_for_project

        # SIBLING of the artifact fail-open. `if cross_db:` with no else meant an
        # unresolvable target fell through to the LOCAL repository with
        # target_project_id still the unresolved string — a goal stranded under an
        # unregistered key, exit 0. Fixing only the artifact site would have left
        # this one: same shape, different file, and the reporter only hit the first.
        cross_db = _get_db_for_project(target_project_id)
        if cross_db is None:
            raise UnresolvableProjectError(target_project_id)
        resolved_pid = cross_db.resolve_project_id(target_project_id)
        from .artifact_log_commands import _own_copy_in_target

        resolved_pid = _own_copy_in_target(cross_db, resolved_pid)  # a shared clone's own copy (goal c4714d29)
        if not resolved_pid:
            cross_db.close()
            raise UnresolvableProjectError(target_project_id)
        target_project_id = resolved_pid
        goal_repo_db_path = cross_db.db_path
        cross_db.close()
    goal_repo = GoalRepository(db_path=goal_repo_db_path)

    # Create SuccessCriterion objects.
    # Each entry can be either:
    #   1. A bare string (e.g. "All subtasks complete") → completion criterion
    #   2. A typed expression "method:metric@op:threshold" e.g.
    #      "quality_gate:prose_stylometry_composite_drift@<=0.25"
    #      "completion:subtask_ratio@>=1.0"
    #   3. A pre-built dict {description, validation_method, threshold, ...}
    success_criteria_objects = []
    for entry in success_criteria_list:
        success_criteria_objects.append(_parse_criterion_entry(entry))

    initial_status = _initial_status(args, config_data)  # before saving: a bad config status writes nothing

    # Create Goal object
    goal = Goal.create(
        objective=objective,
        success_criteria=success_criteria_objects,
        scope=scope,
        description=description,
        estimated_complexity=estimated_complexity,
        constraints=constraints,
        metadata=metadata,
        engagement_id=engagement_id,
    )

    # Auto-derive transaction_id
    transaction_id = None
    try:
        transaction_id = R.transaction_id()
    except Exception:
        pass

    success = goal_repo.save_goal(
        goal,
        session_id,
        transaction_id=transaction_id,
        project_id=target_project_id if is_cross_project else None,
        status=initial_status,
    )

    return goal, goal_repo, success_criteria_objects, scope, success, target_project_id


def _goal_post_create_integrations(
    goal,
    session_id,
    objective,
    scope,
    success_criteria_objects,
    scope_breadth,
    scope_duration,
    scope_coordination,
    estimated_complexity,
    constraints,
    metadata,
    args,
    config_data,
    output_format,
    result,
    due_at=None,
):
    """Run post-creation integrations: BEADS, git notes, Qdrant. Mutates result dict. ``due_at`` is the date the row carries,
    written into the note so a rebuild restores it (1.16, D3)."""
    # BEADS
    beads_issue_id = _link_goal_to_beads(
        args, config_data, goal, objective, scope_breadth, scope_duration, output_format
    )
    result["beads_issue_id"] = beads_issue_id

    # CHECK recommendation for high-scope goals
    if scope_breadth >= 0.6 or scope_duration >= 0.5:
        result["check_recommendation"] = {
            "type": "check_recommendation",
            "reason": "high_scope",
            "message": "High-scope goal: Consider running CHECK after initial investigation",
            "scope_trigger": {
                "breadth": scope_breadth if scope_breadth >= 0.6 else None,
                "duration": scope_duration if scope_duration >= 0.5 else None,
            },
            "suggested_timing": "after 1-2 tasks or 30+ minutes",
            "command": "empirica check-submit -",  # the gate; `empirica check` is a probe that certifies nothing
        }

    # Git notes storage
    try:
        from empirica.core.canonical.empirica_git import GitGoalStore

        ai_id = getattr(args, "ai_id", "empirica_cli")
        goal_store = GitGoalStore()
        goal_data = {
            "objective": objective,
            "scope": scope.to_dict(),
            "success_criteria": [sc.description for sc in success_criteria_objects],
            "estimated_complexity": estimated_complexity,
            "constraints": constraints,
            "metadata": metadata,
        }
        if due_at:
            goal_data["due_at"] = due_at
        goal_store.store_goal(goal_id=goal.id, session_id=session_id, ai_id=ai_id, goal_data=goal_data)
        logger.debug(f"Goal {goal.id[:8]} stored in git notes for cross-AI discovery")
    except Exception as e:
        logger.debug(f"Git goal storage skipped: {e}")

    # Qdrant embedding
    try:
        from empirica.core.qdrant.vector_store import embed_goal
        from empirica.data.session_database import SessionDatabase as GoalDB

        goal_db = GoalDB()
        from empirica.utils.yaml_cache import correct_session_row

        correct_session_row(goal_db.conn, session_id)  # a shared practice's stale binding first (goal c4714d29)
        cursor = goal_db.conn.cursor()
        cursor.execute("SELECT project_id, ai_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        goal_db.close()

        if row and row[0]:
            project_id = row[0]
            ai_id = row[1] or getattr(args, "ai_id", "empirica_cli")
            qdrant_embedded = embed_goal(
                project_id=project_id,
                goal_id=goal.id,
                objective=objective,
                description=goal.description,
                session_id=session_id,
                ai_id=ai_id,
                scope_breadth=scope_breadth,
                scope_duration=scope_duration,
                scope_coordination=scope_coordination,
                estimated_complexity=estimated_complexity,
                success_criteria=[sc.description for sc in success_criteria_objects],
                status="in_progress",
                timestamp=goal.created_timestamp,
            )
            if qdrant_embedded:
                result["qdrant_embedded"] = True
    except Exception as e:
        logger.debug(f"Goal Qdrant embedding skipped: {e}")

    return beads_issue_id


def _format_goal_output(output_format, result, objective, scope, estimated_complexity, beads_issue_id, use_beads):
    """Format and print goal creation output."""
    if output_format == "json":
        print(json.dumps(result, indent=2))
        if result["ok"] and not beads_issue_id and not use_beads:
            print("\n💡 Tip: Add --use-beads flag to track this goal in BEADS issue tracker", file=sys.stderr)
    else:
        if result["ok"]:
            print("✅ Goal created successfully")
            print(f"   Goal ID: {result['goal_id']}")
            print(f"   Objective: {objective[:80]}..." if len(objective) > 80 else f"   Objective: {objective}")
            print(f"   Scope: breadth={scope.breadth}, duration={scope.duration}, coordination={scope.coordination}")
            if estimated_complexity:
                print(f"   Complexity: {estimated_complexity:.2f}")
            if beads_issue_id:
                print(f"   BEADS Issue: {beads_issue_id}")
            elif not use_beads:
                print("\n💡 Tip: Add --use-beads flag to track goals in BEADS issue tracker")
        else:
            print(f"❌ {result.get('message', 'Failed to create goal')}")


_RULING_PREFIXES = ("DECISION NEEDED", "RULING NEEDED", "RULING:")


def _ruling_prediction_warning(objective: str | None, description: str | None) -> str | None:
    """A goal that waits on a ruling should carry the predicted answer.

    Rulings are asked as predictions — question, predicted answer and reason,
    room to override (David, 2026-09-18). The prediction belongs in the goal
    body so it survives compaction and whoever raises it next inherits it.
    Returns a warning when a ruling goal's description has no ``Predicted:``
    line, else None. Advisory only: the goal is created either way.
    """
    if not objective or not objective.strip().upper().startswith(_RULING_PREFIXES):
        return None
    if description and "predicted:" in description.lower():
        return None
    return (
        "ruling goal has no 'Predicted:' line in its description — add your predicted answer "
        "and the reason it rests on, so the ruling can be answered with one word"
    )


def handle_goals_create_command(args):
    """Handle goals-create command - AI-first with legacy flag support"""
    try:
        # Stage 1: Parse config
        cfg = _parse_goal_config(args)
        session_id = cfg["session_id"]
        objective = cfg["objective"]
        description = cfg.get("description")
        scope_breadth = cfg["scope_breadth"]
        scope_duration = cfg["scope_duration"]
        scope_coordination = cfg["scope_coordination"]
        success_criteria_list = cfg["success_criteria_list"]
        estimated_complexity = cfg["estimated_complexity"]
        constraints = cfg["constraints"]
        metadata = cfg["metadata"]
        engagement_id = cfg.get("engagement_id")
        output_format = cfg["output_format"]
        config_data = cfg["config_data"]

        # Stage 2: Resolve session and project
        session_id, target_project_id, is_cross_project = _resolve_goal_session(session_id, config_data, args)

        # Validate required fields
        if not session_id or not objective:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "No active transaction and --session-id not provided",
                        "hint": "Either run PREFLIGHT first, or provide --session-id explicitly",
                    }
                )
            )
            sys.exit(1)

        # Stage 3: Duplicate detection
        _check_goal_duplicates(objective, session_id, output_format, args, config_data)

        # A due date is read before anything is written: a bad one refuses the create rather than half-saving it.
        from empirica.data.due import DueDateError, due_fields, due_option, stamp_due

        try:
            due_at = due_option(config_data, args)
        except DueDateError as e:
            print(json.dumps({"ok": False, "error": str(e)}) if output_format == "json" else f"❌ {e}")
            return 1

        # Stage 4: Build and save goal
        goal, goal_repo, success_criteria_objects, scope, success, target_project_id = _build_and_save_goal(
            objective,
            success_criteria_list,
            scope_breadth,
            scope_duration,
            scope_coordination,
            estimated_complexity,
            constraints,
            metadata,
            session_id,
            is_cross_project,
            target_project_id,
            config_data,
            args,
            description=description,
            engagement_id=engagement_id,
        )

        # Stage 5: Post-creation integrations and result building
        use_beads = getattr(args, "use_beads", False) or (config_data and config_data.get("use_beads", False))  # type: ignore[reportAttributeAccessIssue]
        beads_issue_id = None

        if success:
            # Backward-wire: attach THIS transaction's already-logged artifacts (the
            # log-then-create-goal order) to the new goal, so both orders connect and
            # the weave-gate stops false-blocking. Forward-attach (log under an existing
            # goal) is handled at log time in breadcrumbs. Best-effort — never fails create.
            attached_orphans = 0
            bound_exposures = 0
            try:
                from empirica.data.session_database import SessionDatabase
                from empirica.utils.session_resolver import InstanceResolver as _R

                _txid = _R.transaction_id()
                if _txid:
                    # Local DB holds the transaction's artifacts; the attached_to edge
                    # (local artifact → goal_id) is written locally regardless of where
                    # the goal itself lives, which is what the weave-gate counts.
                    _bf_db = SessionDatabase()
                    attached_orphans = _bf_db.breadcrumbs.backfill_goal_attachment(goal.id, session_id, _txid)
                    # Prevention exposures fire at PREFLIGHT, before any goal
                    # exists, so they are written subjectless. This is where a
                    # subject first becomes available — bind them now or their
                    # verdict falls back to a session-wide predicate that
                    # cannot discriminate.
                    bound_exposures = _bf_db.breadcrumbs.bind_prevention_subjects(goal.id, session_id, _txid)
                    _bf_db.close()
            except Exception:
                pass
            result = {
                "ok": True,
                "goal_id": goal.id,
                "session_id": session_id,
                "attached_orphans": attached_orphans,
                "bound_exposures": bound_exposures,
                "message": "Goal created successfully",
                "objective": objective,
                "description": description,
                "scope": scope.to_dict(),
                "timestamp": goal.created_timestamp,
            }
            stamped_due = stamp_due(goal_repo.db.conn, "goal", goal.id, due_at)
            row = goal_repo.db.conn.execute("SELECT status FROM goals WHERE id = ?", (goal.id,)).fetchone()
            result.update(due_fields("goal", stamped_due, hint=bool(row and row[0] == "planned")))
            beads_issue_id = _goal_post_create_integrations(
                goal,
                session_id,
                objective,
                scope,
                success_criteria_objects,
                scope_breadth,
                scope_duration,
                scope_coordination,
                estimated_complexity,
                constraints,
                metadata,
                args,
                config_data,
                output_format,
                result,
                due_at=stamped_due.get("due_at"),
            )
        else:
            result = {
                "ok": False,
                "goal_id": None,
                "session_id": session_id,
                "message": "Failed to save goal to database",
                "objective": objective,
                "scope": scope.to_dict(),
            }

        ruling_warning = _ruling_prediction_warning(objective, description)
        if ruling_warning:
            result["ruling_warning"] = ruling_warning
            print(f"⚠️  {ruling_warning}", file=sys.stderr)
        if not success_criteria_list and isinstance(result, dict):
            # Said where it happens: 461 of 462 goals since 2026-10-01 carried the silent default (goal c561c5a5).
            result["criteria_hint"] = DEFAULT_CRITERION_HINT
            print(f"ℹ️  {DEFAULT_CRITERION_HINT}", file=sys.stderr)

        # Stage 6: Format output
        _format_goal_output(output_format, result, objective, scope, estimated_complexity, beads_issue_id, use_beads)
        if output_format != "json" and result.get("due_at"):
            print(f"   Due: {result['due_at']}")
        elif output_format != "json" and result.get("due_hint"):
            print(f"💡 {result['due_hint']}")

        goal_repo.close()
        # `return None` here discarded the ok:False built four lines up — the
        # handler correctly decided FAILURE, printed it, and then returned the
        # dispatcher's word for success. Observed: a UNIQUE-constraint violation
        # on success_criteria.id printed "Error saving goal ..." and exited 0.
        #
        # Returning the int rather than the dict because `_format_goal_output`
        # has already printed; handing the dict back would print it twice.
        return None if success else 1

    except Exception as e:
        handle_cli_error(e, "Create goal", getattr(args, "verbose", False))
        return 1


def _correct_goal_session(conn, goal_id: str) -> None:
    """Correct the binding of the session a goal was created in, before reading its project for a Qdrant write: an old,
    ended session in a shared practice can still name the tracked id (goal c4714d29)."""
    try:
        from empirica.utils.yaml_cache import correct_session_row

        row = conn.execute("SELECT session_id FROM goals WHERE id = ?", (goal_id,)).fetchone()
        correct_session_row(conn, row[0] if row else None)
    except Exception:
        pass


def _json_option(flag: str, value: str | None, kind: type, example: str):
    """The value of an option that takes JSON, or a refusal that shows how it looks. It used to be dropped: the command said ok, and in
    front of its answer stood a warning that made the answer unreadable for a program."""
    if not value:
        return None
    try:
        said = json.loads(value)
    except ValueError:
        said = None
    if not isinstance(said, kind):
        raise ValueError(
            f"{flag} takes a JSON {'list' if kind is list else 'object'}, such as '{example}'; got {value[:80]!r}"
        )
    return said


def _task_ids(wanted: list) -> list[str]:
    """The tasks a new one depends on, by whole ids; first characters are enough. An id that names no task is refused: nothing would
    ever complete it."""
    from empirica.data.session_database import SessionDatabase

    if not wanted:
        return []
    db, found = SessionDatabase(), []
    try:
        for task_id in map(str, wanted):
            query = "SELECT id FROM subtasks WHERE id = ? OR (length(?) >= 8 AND substr(id, 1, length(?)) = ?) LIMIT 2"
            rows = db.conn.execute(query, (task_id,) * 4).fetchall()
            if len(rows) != 1:
                raise ValueError(
                    f"--dependencies: {'no task' if not rows else 'more than one task'} has the id {task_id!r}"
                )
            found.append(rows[0][0])
    finally:
        db.close()
    return found


def _depends_on(conn, goal_id: str, other: str) -> list[str]:
    """The way from one goal to another over dependencies, ends included; empty when there is none."""
    ways, seen = [[goal_id]], {goal_id}
    while ways:
        way = ways.pop(0)
        if way[-1] == other:
            return way
        for (following,) in conn.execute(
            "SELECT depends_on_goal_id FROM goal_dependencies WHERE goal_id = ?", (way[-1],)
        ).fetchall():
            if following not in seen:
                seen.add(following)
                ways.append([*way, following])
    return []


def handle_goals_add_task_command(args):
    """Handle goals-add-task command"""
    try:
        from empirica.core.goals.repository import GoalRepository
        from empirica.core.tasks.repository import TaskRepository
        from empirica.core.tasks.types import EpistemicImportance, SubTask

        # Parse arguments
        goal_id = args.goal_id
        description = args.description
        importance = EpistemicImportance[args.importance.upper()] if args.importance else EpistemicImportance.MEDIUM
        wanted = _json_option("--dependencies", args.dependencies, list, '["<task id>"]') or []
        estimated_tokens = getattr(args, "estimated_tokens", None)

        # Resolve short ID prefix to full ID
        goal_repo = GoalRepository()
        goal = goal_repo.get_goal(goal_id)
        if not goal:
            goal_repo.close()
            result = {"ok": False, "error": f"Goal not found: {goal_id}"}
            if hasattr(args, "output") and args.output == "json":
                print(json.dumps(result))
            else:
                print(f"❌ Goal not found: {goal_id}")
            return printed(result, args)
        goal_id = resolved_goal_id = goal.id
        goal_repo.close()
        dependencies = _task_ids(wanted)

        # Use the real Task repository
        task_repo = TaskRepository()

        # Create real SubTask object
        subtask = SubTask.create(
            goal_id=resolved_goal_id,
            description=description,
            epistemic_importance=importance,
            dependencies=dependencies,
            estimated_tokens=estimated_tokens,
            kind=getattr(args, "kind", None),
        )

        # Save to database
        success = task_repo.save_subtask(subtask)

        if success:
            # BEADS Integration (Optional): Create child issue with dependency
            beads_subtask_id = None
            use_beads = getattr(args, "use_beads", False)

            if use_beads:
                try:
                    from empirica.data.session_database import SessionDatabase
                    from empirica.integrations.beads import BeadsAdapter

                    # Get parent goal's BEADS ID
                    db = SessionDatabase()
                    cursor = db.conn.execute("SELECT beads_issue_id FROM goals WHERE id = ?", (goal_id,))
                    row = cursor.fetchone()
                    parent_beads_id = row[0] if row and row[0] else None

                    if parent_beads_id:
                        beads = BeadsAdapter()
                        if beads.is_available():
                            # Map importance to BEADS priority
                            priority_map = {
                                EpistemicImportance.CRITICAL: 1,
                                EpistemicImportance.HIGH: 1,
                                EpistemicImportance.MEDIUM: 2,
                                EpistemicImportance.LOW: 3,
                            }
                            priority = priority_map.get(importance, 2)

                            # Create BEADS child issue (gets hierarchical ID like bd-a1b2.1)
                            beads_subtask_id = beads.create_issue(
                                title=description,
                                description=f"Empirica Task {subtask.id[:8]}\nParent Goal: {goal_id[:8]}",
                                priority=priority,
                                issue_type="task",
                                labels=["empirica", "task"],
                            )

                            if beads_subtask_id:
                                # Add dependency: subtask blocks parent
                                beads.add_dependency(
                                    child_id=beads_subtask_id, parent_id=parent_beads_id, dep_type="blocks"
                                )

                                # Store BEADS link in subtask_data
                                db.conn.execute(
                                    """
                                    UPDATE subtasks
                                    SET subtask_data = json_set(subtask_data, '$.beads_issue_id', ?)
                                    WHERE id = ?
                                """,
                                    (beads_subtask_id, subtask.id),
                                )
                                db.conn.commit()
                                logger.info(f"Linked task {subtask.id[:8]} to BEADS issue {beads_subtask_id}")
                    else:
                        logger.warning("Parent goal has no BEADS issue - cannot create linked task")

                    db.close()
                except Exception as e:
                    logger.warning(f"BEADS task integration failed: {e}")
                    # Continue without BEADS - it's optional

            # Qdrant embedding (safe degradation)
            try:
                from empirica.core.qdrant.vector_store import embed_subtask
                from empirica.data.session_database import SessionDatabase as SubtaskDB

                # Get goal's session and project info
                st_db = SubtaskDB()
                _correct_goal_session(st_db.conn, goal_id)
                cursor = st_db.conn.execute(
                    """
                    SELECT g.objective, g.session_id, s.project_id, s.ai_id
                    FROM goals g
                    LEFT JOIN sessions s ON g.session_id = s.session_id
                    WHERE g.id = ?
                """,
                    (goal_id,),
                )
                row = cursor.fetchone()
                st_db.close()

                if row:
                    goal_objective, session_id, project_id, ai_id = row
                    if project_id:
                        embed_subtask(
                            project_id=project_id,
                            subtask_id=subtask.id,
                            description=description,
                            goal_id=goal_id,
                            goal_objective=goal_objective,
                            session_id=session_id,
                            ai_id=ai_id,
                            epistemic_importance=importance.value,
                            status=subtask.status.value,
                            timestamp=subtask.created_timestamp,
                        )
            except Exception as e:
                logger.debug(f"Subtask Qdrant embedding skipped: {e}")

            result = {
                "ok": True,
                "task_id": subtask.id,
                "goal_id": goal_id,
                "message": "Subtask added successfully",
                "description": description,
                "importance": importance.value,
                "status": subtask.status.value,
                "timestamp": subtask.created_timestamp,
                "beads_issue_id": beads_subtask_id,  # Include BEADS link
            }
        else:
            result = {
                "ok": False,
                "task_id": None,
                "goal_id": goal_id,
                "message": "Failed to save task to database",
                "description": description,
                "importance": importance.value,
            }

        # Format output
        if hasattr(args, "output") and args.output == "json":
            print(json.dumps(result, indent=2))
        else:
            print("✅ Task added successfully")
            print(f"   Task ID: {result['task_id']}")
            print(f"   Goal: {goal_id[:8]}...")
            print(f"   Description: {description[:80]}...")
            print(f"   Importance: {importance}")
            if estimated_tokens:
                print(f"   Estimated tokens: {estimated_tokens}")

        task_repo.close()
        return None

    except Exception as e:
        handle_cli_error(e, "Add task", getattr(args, "verbose", False))


def handle_goals_add_dependency_command(args):
    """Handle goals-add-dependency command - add goal-to-goal dependency"""
    try:
        import uuid

        from empirica.data.session_database import SessionDatabase

        # Parse arguments
        goal_id = args.goal_id
        depends_on_goal_id = args.depends_on
        dependency_type = getattr(args, "type", "blocks")
        description = getattr(args, "description", None)
        output_format = getattr(args, "output", "human")

        from empirica.core.goals.repository import GoalRepository

        repository = GoalRepository()  # an id's first characters are enough, as for the other goal commands
        named = repository.get_goal(goal_id)
        other = repository.get_goal(depends_on_goal_id)
        repository.close()
        goal_id = named.id if named else goal_id
        depends_on_goal_id = other.id if other else depends_on_goal_id

        db = SessionDatabase()
        cursor = db.conn.cursor()

        # Verify both goals exist
        cursor.execute("SELECT id, objective FROM goals WHERE id = ?", (goal_id,))
        goal_row = cursor.fetchone()
        if not goal_row:
            result = {
                "ok": False,
                "error": f"Goal not found: {goal_id}",
                "hint": "Use 'empirica goals-list --all-projects' to see available goals",
            }
            print(json.dumps(result, indent=2) if output_format == "json" else f"Error: {result['error']}")
            db.close()
            return 1

        cursor.execute("SELECT id, objective FROM goals WHERE id = ?", (depends_on_goal_id,))
        depends_row = cursor.fetchone()
        if not depends_row:
            result = {
                "ok": False,
                "error": f"Dependency goal not found: {depends_on_goal_id}",
                "hint": "Use 'empirica goals-list --all-projects' to see available goals",
            }
            print(json.dumps(result, indent=2) if output_format == "json" else f"Error: {result['error']}")
            db.close()
            return 1

        # Check for circular dependency (simple check: A depends on B, B depends on A)
        way = _depends_on(db.conn, depends_on_goal_id, goal_id)
        if way:
            result = {
                "ok": False,
                "error": "Circular dependency detected",
                "detail": "a goal cannot wait for itself: " + " -> ".join(g[:8] for g in [goal_id, *way]),
            }
            print(json.dumps(result, indent=2) if output_format == "json" else f"Error: {result['error']}")
            db.close()
            return 1

        # Check if dependency already exists
        cursor.execute(
            """
            SELECT id FROM goal_dependencies
            WHERE goal_id = ? AND depends_on_goal_id = ?
        """,
            (goal_id, depends_on_goal_id),
        )
        if cursor.fetchone():
            result = {
                "ok": False,
                "error": "Dependency already exists",
                "goal_id": goal_id,
                "depends_on": depends_on_goal_id,
            }
            print(json.dumps(result, indent=2) if output_format == "json" else f"Error: {result['error']}")
            db.close()
            return 1

        # Insert dependency
        dep_id = str(uuid.uuid4())
        cursor.execute(
            """
            INSERT INTO goal_dependencies (id, goal_id, depends_on_goal_id, dependency_type, description)
            VALUES (?, ?, ?, ?, ?)
        """,
            (dep_id, goal_id, depends_on_goal_id, dependency_type, description),
        )
        db.conn.commit()

        result = {
            "ok": True,
            "dependency_id": dep_id,
            "goal_id": goal_id,
            "goal_objective": goal_row[1][:50] + "..." if len(goal_row[1]) > 50 else goal_row[1],
            "depends_on": depends_on_goal_id,
            "depends_on_objective": depends_row[1][:50] + "..." if len(depends_row[1]) > 50 else depends_row[1],
            "type": dependency_type,
            "description": description,
            "message": f"Dependency added: {goal_id[:8]}... {dependency_type} {depends_on_goal_id[:8]}...",
        }

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            type_labels = {"blocks": "is blocked by", "informs": "is informed by", "extends": "extends"}
            print("Goal dependency added")
            print(f"  {result['goal_objective']}")
            print(f"    {type_labels.get(dependency_type, dependency_type)}")
            print(f"  {result['depends_on_objective']}")
            if description:
                print(f"  Reason: {description}")

        db.close()
        return None

    except Exception as e:
        handle_cli_error(e, "Add goal dependency", getattr(args, "verbose", False))


def handle_goals_complete_task_command(args):
    """Handle goals-complete-task command"""
    try:
        from empirica.core.tasks.repository import TaskRepository
        from empirica.core.tasks.types import TaskStatus

        task_id = args.task_id
        evidence = args.evidence

        task_repo = TaskRepository()

        # update_subtask_status keeps its internal name (DB column is `subtasks.id`);
        # the user-facing vocabulary is `task` everywhere.
        success = task_repo.update_subtask_status(task_id, TaskStatus.COMPLETED, evidence)

        if success:
            result = {
                "ok": True,
                "task_id": task_id,
                "message": "Task marked as complete",
                "evidence": evidence,
                "timestamp": time.time(),
            }
        else:
            result = {
                "ok": False,
                "task_id": task_id,
                "error": "task_not_found",
                "message": f"No task matches id '{task_id}' (full UUID or unambiguous prefix required)",
                "hint": "Verify with: empirica goals-get-tasks --goal-id <goal-id>",
            }

        # Format output
        if hasattr(args, "output") and args.output == "json":
            print(json.dumps(result, indent=2))
        elif success:
            print("✅ Task marked as complete")
            print(f"   Task ID: {task_id}")
            if evidence:
                print(f"   Evidence: {evidence[:80]}...")
        else:
            print(f"❌ {result['message']}", file=sys.stderr)
            print(f"   {result['hint']}", file=sys.stderr)

        task_repo.close()
        return 0 if success else 1

    except Exception as e:
        handle_cli_error(e, "Complete task", getattr(args, "verbose", False))


def handle_goals_progress_command(args):
    """Handle goals-progress command"""
    try:
        from empirica.core.goals.repository import GoalRepository
        from empirica.core.tasks.repository import TaskRepository

        # Parse arguments
        goal_id = args.goal_id

        # Use the repositories to get real data
        goal_repo = GoalRepository()
        task_repo = TaskRepository()

        # Get the goal (supports short ID prefix matching)
        goal = goal_repo.get_goal(goal_id)
        if not goal:
            result = {
                "ok": False,
                "goal_id": goal_id,
                "message": "Goal not found (check ID or use longer prefix if ambiguous)",
                "timestamp": time.time(),
            }
        else:
            # Get all subtasks using the resolved full goal ID
            subtasks = task_repo.get_goal_subtasks(goal.id)

            # Calculate real progress
            total_subtasks = len(subtasks)
            completed_subtasks = sum(1 for task in subtasks if task.status.value == "completed")
            completion_percentage = (completed_subtasks / total_subtasks * 100) if total_subtasks > 0 else 0.0

            result = {
                "ok": True,
                "goal_id": goal_id,
                "message": "Progress retrieved successfully",
                "completion_percentage": completion_percentage,
                "total_subtasks": total_subtasks,
                "completed_subtasks": completed_subtasks,
                "remaining_subtasks": total_subtasks - completed_subtasks,
                "timestamp": time.time(),
            }

        # Format output
        if hasattr(args, "output") and args.output == "json":
            print(json.dumps(result, indent=2))
        else:
            if result.get("ok"):
                print("✅ Goal progress retrieved")
                print(f"   Goal: {goal_id[:8]}...")
                print(f"   Completion: {result['completion_percentage']:.1f}%")
                print(f"   Progress: {result['completed_subtasks']}/{result['total_subtasks']} subtasks")
                print(f"   Remaining: {result['remaining_subtasks']} subtasks")
            else:
                print(f"❌ {result.get('message', 'Error retrieving goal progress')}")
                print(f"   Goal ID: {goal_id}")

        goal_repo.close()
        return 0 if result.get("ok") else 1

    except Exception as e:
        handle_cli_error(e, "Get goal progress", getattr(args, "verbose", False))


# open-goal-ok: the drift predicate looks for status and is_completed disagreeing, so it names both on purpose
_DRIFT_PREDICATE = (
    "((g.status = 'completed' AND g.is_completed = 0) "
    "OR (g.status IN ('in_progress','planned') AND g.is_completed = 1))"
)


def _count_goal_drift(cursor, project_id, status_filter, show_completed) -> int | None:
    """Return drift count for the project, 0 if not applicable to this view, or
    None if the count failed — which must not read as "no drift"."""
    if not project_id or show_completed or status_filter in ("completed", "drift", "all"):
        return 0
    try:
        # open-goal-ok: the drift count looks for status and is_completed disagreeing
        cursor.execute(
            "SELECT COUNT(*) FROM goals WHERE project_id = ? "
            "AND ((status = 'completed' AND is_completed = 0) "
            "OR (status IN ('in_progress','planned') AND is_completed = 1))",
            (project_id,),
        )
        return cursor.fetchone()[0]
    except Exception as e:
        logger.warning(f"goal drift count failed: {e}")
        return None


#: Filters that are AGGREGATES rather than literal status values — they answer a
#: question about completion state, not "which status string does this row hold".
_GOAL_STATUS_AGGREGATES = frozenset({"all", "completed", "drift"})


def _explain_empty_status_filter(cursor, goals, status_filter) -> str | None:
    """Name the statuses that DO exist when a literal status filter matches nothing.

    An empty set is the correct answer to "which goals are blocked?" when none
    are — and on its own it is indistinguishable from a filter that did not
    work, which is the failure this whole change is about, inverted. Listing the
    statuses actually present makes the vocabulary visible from the tool instead
    of only from a schema comment that had itself drifted.

    Annotation only: never fails the listing.
    """
    if goals or not status_filter or status_filter in _GOAL_STATUS_AGGREGATES:
        return None
    try:
        # `archived` is migration-added; referencing it unconditionally here
        # would raise on a pre-056 database — and this function's own `except`
        # would turn that into a silent None, making the note vanish on exactly
        # the databases where the vocabulary question is most open. That is the
        # swallowed-detector shape again, one layer down.
        where = " WHERE COALESCE(archived,0)=0" if "archived" in _goals_columns(cursor) else ""
        present = [
            f"{r[0]}={r[1]}"
            for r in cursor.execute(
                f"SELECT COALESCE(status,'<null>'), COUNT(*) FROM goals{where} GROUP BY 1 ORDER BY 2 DESC"
            ).fetchall()
        ]
    except Exception:
        return None
    return f"no goals carry status={status_filter!r}. Statuses present: " + ", ".join(present)


def _goals_columns(cursor) -> set[str]:
    """The columns THIS database's goals table actually has.

    Asked per-database rather than assumed, because `--all-projects` opens other
    practices' `sessions.db` files, and this process cannot migrate them — they
    apply their own migrations when their own practitioner next runs a command.
    So a listing verb has to work against both shapes, indefinitely.

    A set rather than a per-column predicate, because the per-column form
    (`_goals_has_completion_reason`) invited exactly one check — and `archived`
    (migration 056) had the same latent break in the same query, found the
    moment a fixture built the true base schema instead of a hand-rolled one.
    """
    try:
        return {r[1] for r in cursor.execute("PRAGMA table_info(goals)")}
    except Exception:
        return set()


def _annotate_goals_result(result, empty_status_note, drift_count) -> None:
    """Attach the notes that make a listing's SHAPE legible. Mutates ``result``.

    Takes the note ALREADY COMPUTED rather than a cursor, deliberately. The
    first version queried here, and this runs after the caller has closed the
    connection — so it raised on a dead cursor every time and its own `except`
    turned that into a silent None. Taking a plain string removes the failure
    mode instead of guarding against it: there is no connection left to be
    wrong about.
    """
    if empty_status_note:
        result["note"] = empty_status_note
    if drift_count is None:
        result["drift_count"] = None
        result["drift_hint"] = "status/is_completed drift could not be counted (query failed); treat as unknown."
    elif drift_count:
        result["drift_count"] = drift_count
        result["drift_hint"] = (
            f"{drift_count} goal(s) have status/is_completed mismatch — "
            "run `empirica goals-list --status drift` to inspect."
        )


def _build_goals_status_filter(status_filter, show_completed):
    """Return (sql_fragment, extra_params) for the chosen status filter.

    The literal branch is an ALLOW-ANY, not an enumeration, and that is the fix.
    It used to read ``if status_filter in ("in_progress", "planned")``, so every
    other status fell through to the not-completed default and
    ``goals-list --status blocked`` returned **the entire open backlog** —
    confidently, where an empty set was the correct and instructive answer.

    Enumerating was right for the two statuses that existed when it was written
    and silently mis-files each one added since. Measured on this practice:
    ``abandoned`` holds 9 rows and was mis-filed exactly like ``blocked``, so
    fixing the reported value alone would have left a live one broken — which is
    why this branch stopped enumerating rather than gaining a third case.

    Unknown values now filter literally and return nothing, which is honest: a
    status no row carries SHOULD produce an empty set. The caller annotates that
    empty set with the statuses actually present, so "none are blocked" cannot be
    mistaken for "the filter did not work".
    """
    if status_filter == "all":
        return "", []
    if status_filter == "completed":
        return " AND g.is_completed = 1", []
    if status_filter == "drift":
        return f" AND {_DRIFT_PREDICATE}", []
    if status_filter and status_filter not in _GOAL_STATUS_AGGREGATES:
        return " AND g.status = ? AND g.is_completed = 0", [status_filter]
    if show_completed:
        return " AND g.is_completed = 1", []
    # The default view is live work. Abandoned keeps is_completed = 0 on purpose (it is not done), so is_completed alone listed every
    # abandoned goal as active: 87 shown against 68 live rows. `--status abandoned` lists them.
    return " AND g.is_completed = 0 AND COALESCE(g.status, '') != 'abandoned'", []


def _handle_goals_list_command_helper(cursor, project_id, session_id):
    """Auto-derive project_id from session/context when not explicitly supplied.

    Returns the resolved project_id (caller must assign — strings don't pass by reference).
    Priority: explicit --project-id → --session-id → unified context resolver.
    """
    if project_id:
        return project_id
    # Priority 1: From session_id if provided
    if session_id:
        cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        if row and row[0]:
            return row[0]

    # Priority 2: From unified context resolver (transaction → active_work)
    try:
        context = R.context()
        ctx_session = context.get("empirica_session_id")
        if ctx_session:
            cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (ctx_session,))
            row = cursor.fetchone()
            if row and row[0]:
                return row[0]
    except Exception:
        pass
    return None


def _dbs_for_scope(scope: str) -> list[tuple[str, str]]:
    """Resolve a --scope to the (db_path, label) pairs to read.

    Why this exists: `--all-projects` crossed `project_id` groups inside ONE
    sessions.db and was read as "the whole fleet". Measured 2026-08-07 — it reached
    1520 goals in one practice while the fleet held 726 OPEN goals across 25
    practices, unreachable by any flag. The name promised fleet scope and delivered
    drift scope.

    READ-ONLY across practices, always. Listing a peer's goals is fine; resolving,
    archiving or editing them is not — a peer's graph is never gardened from here.
    """
    from pathlib import Path

    from empirica.config.path_resolver import get_session_db_path

    try:
        own_db = str(get_session_db_path())
    except Exception as e:
        logger.debug(f"own session db unresolvable: {e}")
        return []
    own = [(own_db, "this practice")]
    if scope in ("project", "practice"):
        return own

    try:
        import yaml

        reg = yaml.safe_load((Path.home() / ".empirica" / "registry.yaml").read_text()) or {}
        entries = reg.get("projects") or []
    except Exception as e:
        logger.debug(f"registry unreadable, falling back to this practice: {e}")
        return own

    out = []
    for entry in entries:
        path, slug = entry.get("path"), entry.get("slug") or "?"
        if not path:
            continue
        db = Path(path) / ".empirica" / "sessions" / "sessions.db"
        if db.exists() and str(db) != own_db:
            out.append((str(db), slug))
    return own + out


def _print_fleet_goal_summary(output_format: str) -> int:
    """Per-practice OPEN-goal counts across every registered practice.

    A summary, not a merged listing: the fleet held 726 open goals when measured,
    and a flat list of those answers no question anyone asks. "Where is the work"
    does. Read-only by construction — this opens each db for a COUNT and nothing
    else.
    """
    import sqlite3

    rows = []
    for db_path, label in _dbs_for_scope("fleet"):
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            n = conn.execute(
                "SELECT COUNT(*) FROM goals WHERE COALESCE(is_completed,0)=0 AND status IN ('in_progress','planned')"
            ).fetchone()[0]
            conn.close()
        except Exception as e:  # a practice mid-migration must not break the sweep
            logger.debug(f"fleet summary skipped {label}: {e}")
            continue
        if n:
            rows.append({"practice": label, "open_goals": n})
    rows.sort(key=lambda r: -r["open_goals"])
    total = sum(r["open_goals"] for r in rows)

    if output_format == "json":
        print(json.dumps({"ok": True, "scope": "fleet", "total_open": total, "practices": rows}, indent=2))
        return 0
    print(f"{'=' * 70}")
    print(f"🌍 FLEET OPEN GOALS — {total} across {len(rows)} practices (read-only)")
    print(f"{'=' * 70}\n")
    for r in rows:
        print(f"  {r['open_goals']:>5}  {r['practice']}")
    print("\n  Listing another practice's goals is fine; resolving them is not.")
    return 0


def handle_goals_list_command(args):
    """Handle goals-list command - list goals with optional filters

    Scoping:
    - Goals are PROJECT-SCOPED (structural), not session-scoped (temporal)
    - --project-id: filter by project (primary filter)
    - --session-id: derives project_id from session (convenience)
    - --ai-id: filter by AI that created the goal
    - --completed: show completed goals instead of active

    Session_id on goals is metadata about creation context, not a filter boundary.
    """
    try:
        from empirica.data.session_database import SessionDatabase

        # Parse arguments
        session_id = getattr(args, "session_id", None)
        project_id = getattr(args, "project_id", None)
        transaction_id = getattr(args, "transaction_id", None)
        ai_id = getattr(args, "ai_id", None)
        show_completed = getattr(args, "completed", False)
        status_filter = getattr(args, "status", None)  # planned|in_progress|completed|all
        output_format = getattr(args, "output", "human")
        limit = getattr(args, "limit", 20) if hasattr(args, "limit") else 20

        # --all: cross-project view (gardening). Bypasses the active-project scope so
        # the whole goal graph is visible — the active-project filter otherwise hides
        # goals stranded under other/divergent project_ids. Raise the default cap so a
        # cross-project sweep isn't silently truncated at 20 (explicit --limit wins).
        # --scope folds into the existing flags rather than adding a branch:
        # `practice` IS what --all-projects always did, and `fleet` short-circuits
        # to a summary because a merged 726-row listing answers nobody's question.
        scope = getattr(args, "scope", None)
        if scope == "fleet":
            return _print_fleet_goal_summary(output_format)
        all_projects = getattr(args, "all_projects", False) or scope == "practice"
        if all_projects and limit == 20:
            limit = 2000
        # --uncapped: this project's full backlog, project scope UNCHANGED. The
        # truncation notice previously pointed at --all-projects, which also widens
        # the project scope — an advertised remedy that does something other than
        # what the reader wanted. Explicit --limit still wins over both.
        if getattr(args, "uncapped", False) and limit == 20:
            limit = 2000

        db = SessionDatabase()
        cursor = db.conn.cursor()

        # GOALS ARE PROJECT-SCOPED: auto-derive project_id from context — unless --all,
        # which deliberately shows every project's goals.
        project_id = None if all_projects else _handle_goals_list_command_helper(cursor, project_id, session_id)

        # Migration-added columns MUST be optional in this query. Naming one
        # unconditionally makes the whole verb fail with `no such column` on any
        # database that has not run that migration — which includes every OTHER
        # practice's db reached by `--all-projects`, since this reads their
        # files and cannot migrate them. Found twice, a week apart in origin and
        # an hour apart in discovery: `completion_reason` (068) broke the verb
        # in review, and the moment a fixture built the TRUE base schema instead
        # of a hand-rolled one, `archived` (056) turned out to have the same
        # latent break — invisible until then because every hand-written test
        # schema had helpfully included the column.
        goal_cols = _goals_columns(cursor)
        reason_col = ", g.completion_reason" if "completion_reason" in goal_cols else ""
        due_col = ", g.due_at" if "due_at" in goal_cols else ""  # migration 079
        due_idx = 11 + (1 if reason_col else 0)

        # Build query based on filters
        base_query = f"""
            SELECT g.id, g.objective, g.status, g.is_completed,
                   g.created_timestamp, g.session_id, s.ai_id,
                   (SELECT COUNT(*) FROM subtasks WHERE goal_id = g.id) as total_subtasks,
                   (SELECT COUNT(*) FROM subtasks WHERE goal_id = g.id AND status = 'completed') as completed_subtasks,
                   g.project_id, g.description{reason_col}{due_col}
            FROM goals g
            LEFT JOIN sessions s ON g.session_id = s.session_id
            WHERE 1=1
        """
        params = []

        # Apply filters - PROJECT is the primary structural scope, TRANSACTION is measurement scope
        if project_id:
            base_query += " AND g.project_id = ?"
            params.append(project_id)

        if transaction_id:
            base_query += " AND g.transaction_id = ?"
            params.append(transaction_id)

        if ai_id:
            base_query += " AND s.ai_id = ?"
            params.append(ai_id)

        engagement_id = getattr(args, "engagement_id", None)
        if engagement_id:  # remote client work: the goals of one CRM engagement (prop_w5px4oq7)
            base_query += " AND g.engagement_id = ?"
            params.append(engagement_id)

        # Filter by completion status. is_completed BOOLEAN is canonical; status
        # text has historical drift. Helper keeps complexity down.
        status_sql, status_params = _build_goals_status_filter(status_filter, show_completed)
        base_query += status_sql
        params.extend(status_params)

        # `archived` is migration-056: filter on it only where it exists. A world
        # without the column has no archived goals, so skipping the clause IS the
        # correct filter there, not a degraded one.
        # Hide archived goals by default (archive-after-X hygiene); --include-archived
        # surfaces them. Placed BEFORE the count_query so the "N of M" total also
        # excludes archived. COALESCE handles pre-migration-056 NULLs.
        if not getattr(args, "include_archived", False) and "archived" in goal_cols:
            base_query += " AND COALESCE(g.archived, 0) = 0"

        # Full match count (pre-LIMIT) for "N of M" truncation transparency.
        total_matching = None
        try:
            count_query = (
                "SELECT COUNT(*) FROM goals g "
                "LEFT JOIN sessions s ON g.session_id = s.session_id "
                "WHERE 1=1" + base_query.split("WHERE 1=1", 1)[1]
            )
            cursor.execute(count_query, list(params))
            total_matching = cursor.fetchone()[0]
        except Exception:
            total_matching = None

        base_query += " ORDER BY g.created_timestamp DESC LIMIT ?"
        params.append(limit)

        cursor.execute(base_query, params)
        rows = cursor.fetchall()

        drift_count = _count_goal_drift(cursor, project_id, status_filter, show_completed)

        # Build results
        # Row: 0=id, 1=objective, 2=status, 3=is_completed, 4=created, 5=session_id,
        #      6=ai_id, 7=total, 8=completed, 9=project_id, 10=description
        goals = []
        for row in rows:
            total = row[7] or 0
            completed = row[8] or 0
            progress_pct = (completed / total * 100) if total > 0 else 0.0

            goals.append(
                {
                    "goal_id": row[0],
                    "objective": row[1],
                    # The SELECT did not fetch this, so every JSON consumer saw
                    # title-only goals and could not tell a goal with a rich
                    # spec from one with none. It cost me twice in one session:
                    # I re-derived a goal's scope from conversation while its
                    # 2,440-character description sat in the row, and I deleted
                    # a goal believing the body had been eaten by a shell quote.
                    # An omitted field reads as an absent value.
                    "description": row[10],
                    "status": row[2],
                    "is_completed": bool(row[3]),
                    "created_at": row[4],
                    "session_id": row[5],
                    "ai_id": row[6],
                    "progress": f"{completed}/{total}",
                    "progress_pct": progress_pct,
                    "project_id": row[9],
                    # WHY it closed. Emitted only when present, so a NULL reads
                    # as "no reason was recorded" rather than as a field the
                    # projection forgot — the exact confusion the `description`
                    # note above documents one line up.
                    **({"completion_reason": row[11]} if reason_col and row[11] else {}),
                    # When the goal comes back up (due.py); null is "no date set", the column exists.
                    **({"due_at": row[due_idx]} if due_col else {}),
                }
            )

        # Computed HERE: after `goals` exists, and BEFORE the connection closes.
        # The first version ran it from the annotator further down, which is past
        # `db.close()`, so every call raised on a dead cursor and the helper's own
        # `except` turned that into a silent None — the note never appeared and
        # nothing said why. A swallowed failure indistinguishable from "nothing to
        # report" is the exact defect this change fixes, so it does not get to
        # live inside the fix. Live verification caught it; the unit tests did
        # not, because they call the helper with an open connection.
        empty_status_note = _explain_empty_status_filter(cursor, goals, status_filter)

        db.close()

        # Build filter description for output
        filters_applied = []
        if project_id:
            filters_applied.append(f"project={project_id[:8]}...")
        if ai_id:
            filters_applied.append(f"ai={ai_id}")
        filter_desc = "ALL project_ids (cross-project)" if all_projects else (", ".join(filters_applied) or "all")
        # Echo the filter that was APPLIED, not a two-way guess. This read
        # "completed" or "active" whatever `--status` carried, so a request for
        # `blocked` was answered by a payload announcing `active` — the response
        # described a filter that had not been used.
        status_desc = status_filter or ("completed" if show_completed else "active")

        result = {
            "ok": True,
            "goals_count": len(goals),
            "total_matching": total_matching,
            "truncated": bool(total_matching is not None and total_matching > len(goals)),
            "truncation_notice": _truncation_notice(len(goals), total_matching, limit),
            "limit": limit,
            "goals": goals,
            "filters": {
                "project_id": project_id,
                "session_id": session_id,  # Keep for reference (used to derive project)
                "ai_id": ai_id,
                "status": status_desc,
            },
            "timestamp": time.time(),
        }
        _annotate_goals_result(result, empty_status_note, drift_count)

        if output_format == "json":
            # Return result - CLI core will print as JSON
            return result
        # Human format - print here and return None so CLI core doesn't double-print
        _print_goals_list_human(goals, status_desc, filter_desc, total_matching, limit, all_projects)
        return None

    except Exception as e:
        handle_cli_error(e, "List goals", getattr(args, "verbose", False))


def _truncation_notice(shown: int, total_matching, limit) -> str | None:
    """What to do about a capped list, in the same words for both outputs.

    The human header named the remedies and the JSON carried only `truncated`
    and `total_matching`, so the reader that most needed the remedy (an AI
    parsing JSON) was the one never told `--uncapped` exists
    (empirica-workspace, prop_g6biqcvzoraklgokljypyptihe).
    """
    if total_matching is None or total_matching <= shown:
        return None
    return (
        f"showing {shown} of {total_matching} · CAPPED at {limit} — use --uncapped for this project's "
        f"full backlog, --all-projects to also cross project scope, or raise --limit"
    )


def _print_goals_list_human(goals, status_desc, filter_desc, total_matching, limit, all_projects):
    """Render goals-list human output. Extracted to keep the handler under the
    complexity gate; `all_projects` adds a per-goal project column (gardening)."""
    print(f"{'=' * 70}")
    notice = _truncation_notice(len(goals), total_matching, limit)
    if notice:
        print(f"🎯 GOALS ({status_desc.upper()}) [{filter_desc}] - {notice}")
    else:
        print(f"🎯 GOALS ({status_desc.upper()}) - {len(goals)} found [{filter_desc}]")
    print(f"{'=' * 70}")
    print()

    if not goals:
        print("   (No goals found)")
        return
    for i, g in enumerate(goals, 1):
        status_emoji = "✅" if g["is_completed"] else ("🔄" if g["progress"] != "0/0" else "⏳")
        print(f"{status_emoji} {i}. {g['objective'][:65]}")
        ai_info = f" | AI: {g['ai_id']}" if g["ai_id"] else ""
        proj_info = f" | proj: {(g['project_id'] or '(null)')[:8]}" if all_projects else ""
        due_info = f" | due: {g['due_at']}" if g.get("due_at") else ""
        print(
            f"   ID: {g['goal_id'][:8]}... | Progress: {g['progress']} ({g['progress_pct']:.0f}%){ai_info}{proj_info}{due_info}"
        )
        print()


def handle_goals_get_tasks_command(args):
    """Handle goals-get-tasks command - get detailed task information"""
    try:
        from empirica.core.goals.repository import GoalRepository
        from empirica.core.tasks.repository import TaskRepository

        # Parse arguments
        goal_id = args.goal_id

        # Resolve short ID prefix to full ID first
        goal_repo = GoalRepository()
        goal = goal_repo.get_goal(goal_id)
        resolved_goal_id = goal.id if goal else goal_id
        goal_repo.close()

        # Repository method name stays internal (get_goal_subtasks); the
        # CLI/JSON-output vocabulary is `task` everywhere.
        task_repo = TaskRepository()
        tasks = task_repo.get_goal_subtasks(resolved_goal_id)

        if not tasks:
            result = {
                "ok": False,
                "goal_id": goal_id,
                "message": "No tasks found for goal",
                "tasks": [],
                "timestamp": time.time(),
            }
        else:
            tasks_dict = []
            for task in tasks:
                tasks_dict.append(
                    {
                        "task_id": task.id,
                        "description": task.description,
                        "status": task.status.value,
                        "importance": task.epistemic_importance.value,
                        "created_at": task.created_timestamp,
                        "completed_at": task.completed_timestamp if hasattr(task, "completed_timestamp") else None,
                        "dependencies": task.dependencies if hasattr(task, "dependencies") else [],
                        "estimated_tokens": task.estimated_tokens if hasattr(task, "estimated_tokens") else None,
                        "actual_tokens": task.actual_tokens if hasattr(task, "actual_tokens") else None,
                        "completion_evidence": task.completion_evidence
                        if hasattr(task, "completion_evidence")
                        else None,
                        "notes": task.notes if hasattr(task, "notes") else "",
                        "findings": task.findings if hasattr(task, "findings") else [],
                        "unknowns": task.unknowns if hasattr(task, "unknowns") else [],
                        "dead_ends": task.dead_ends if hasattr(task, "dead_ends") else [],
                    }
                )

            completed_count = sum(1 for t in tasks if t.status.value == "completed")

            result = {
                "ok": True,
                "goal_id": goal_id,
                "message": "Tasks retrieved successfully",
                "tasks_count": len(tasks),
                "completed_count": completed_count,
                "in_progress_count": len(tasks) - completed_count,
                "tasks": tasks_dict,
                "timestamp": time.time(),
            }

        # Format output
        if hasattr(args, "output") and args.output == "json":
            print(json.dumps(result, indent=2))
        else:
            if result.get("ok"):
                print(f"✅ Found {result['tasks_count']} task(s) for goal {goal_id[:8]}...")
                print(f"   Progress: {result['completed_count']}/{result['tasks_count']} completed")
                print()
                for i, task in enumerate(result["tasks"], 1):
                    status_icon = "✅" if task["status"] == "completed" else "⏳"
                    print(f"{status_icon} {i}. {task['description']}")
                    print(f"   Status: {task['status']} | Importance: {task.get('importance', 'medium')}")
                    print(f"   Task ID: {task['task_id'][:8]}...")
                    if task.get("findings"):
                        print(f"   Findings: {len(task['findings'])} discovered")
                    if task.get("unknowns"):
                        print(f"   Unknowns: {len(task['unknowns'])} remaining")
                    if task.get("dead_ends"):
                        print(f"   Dead ends: {len(task['dead_ends'])} avoided")
            else:
                print(f"❌ {result.get('message', 'Error retrieving tasks')}")

        task_repo.close()
        return 0 if result.get("ok") else 1

    except Exception as e:
        handle_cli_error(e, "Get tasks", getattr(args, "verbose", False))


def handle_sessions_resume_command(args):
    """Handle sessions-resume command"""
    try:
        from empirica.data.session_database import SessionDatabase

        # Parse arguments
        ai_id = getattr(args, "ai_id", None)
        count = args.count
        detail_level = getattr(args, "detail_level", "summary")

        # Use real database queries
        db = SessionDatabase()

        # Query real sessions from database
        cursor = db.conn.cursor()

        if ai_id:
            # Get sessions for specific AI
            cursor.execute(
                """
                SELECT session_id, ai_id, start_time, end_time,
                       total_cascades, avg_confidence, session_notes
                FROM sessions
                WHERE ai_id = ?
                ORDER BY start_time DESC
                LIMIT ?
            """,
                (ai_id, count),
            )
        else:
            # Get recent sessions for all AIs
            cursor.execute(
                """
                SELECT session_id, ai_id, start_time, end_time,
                       total_cascades, avg_confidence, session_notes
                FROM sessions
                ORDER BY start_time DESC
                LIMIT ?
            """,
                (count,),
            )

        # Convert rows to real session data
        sessions = []
        for row in cursor.fetchall():
            session_data = dict(row)

            # Calculate current phase from cascades if available
            cascade_cursor = db.conn.cursor()
            cascade_cursor.execute(
                """
                SELECT preflight_completed, think_completed, plan_completed,
                       investigate_completed, check_completed, act_completed, postflight_completed
                FROM cascades
                WHERE session_id = ? ORDER BY started_at DESC LIMIT 1
            """,
                (session_data["session_id"],),
            )

            cascade_row = cascade_cursor.fetchone()
            if cascade_row:
                # Determine current phase based on completion status
                if cascade_row[6]:  # postflight_completed
                    current_phase = "POSTFLIGHT"
                elif cascade_row[5]:  # act_completed
                    current_phase = "ACT"
                elif cascade_row[4]:  # check_completed
                    current_phase = "CHECK"
                elif cascade_row[3]:  # investigate_completed
                    current_phase = "INVESTIGATE"
                elif cascade_row[2]:  # plan_completed
                    current_phase = "PLAN"
                elif cascade_row[1]:  # think_completed
                    current_phase = "THINK"
                else:
                    current_phase = "PREFLIGHT"
            else:
                current_phase = "PREFLIGHT"

            sessions.append(
                {
                    "session_id": session_data["session_id"],  # Real UUID!
                    "ai_id": session_data["ai_id"],
                    "start_time": session_data["start_time"],
                    "end_time": session_data["end_time"],
                    "status": "completed" if session_data["end_time"] else "active",
                    "phase": current_phase,
                    "total_cascades": session_data["total_cascades"],
                    "avg_confidence": session_data["avg_confidence"],
                    "last_activity": session_data["start_time"],  # Real timestamp!
                }
            )

        result = {
            "ok": True,
            "ai_id": ai_id,
            "sessions_count": len(sessions),
            "detail_level": detail_level,
            "sessions": sessions,
            "timestamp": time.time(),
        }

        # Format output
        if hasattr(args, "output") and args.output == "json":
            print(json.dumps(result, indent=2))
        else:
            print(f"✅ Found {len(sessions)} session(s):")
            for i, session in enumerate(sessions, 1):
                print(f"\n{i}. {session['session_id']}")
                print(f"   AI: {session['ai_id']}")
                print(f"   Phase: {session['phase']}")
                print(f"   Status: {session['status']}")
                print(f"   Start time: {str(session['start_time'])[:16]}")
                if session["total_cascades"] > 0:
                    print(f"   Cascades: {session['total_cascades']}")

        db.close()
        # Return None to avoid exit code issues and duplicate output
        return None

    except Exception as e:
        handle_cli_error(e, "Resume sessions", getattr(args, "verbose", False))


def _goals_by_words(
    query: str, item_type: str | None, status: str | None, ai_id: str | None, limit: int, project_id: str | None = None
) -> list[dict]:
    """The practice's goals and tasks whose text has every word of the query, newest first, from the store itself; of one project when
    it was named."""
    from empirica.data.session_database import SessionDatabase

    words = [w for w in query.lower().split() if w]
    if not words:
        return []
    db = SessionDatabase()
    try:
        goals = db.conn.execute(
            "SELECT g.id, 'goal', g.objective, g.objective || ' ' || COALESCE(g.description, ''), g.status, s.ai_id, g.created_timestamp, "
            "g.id FROM goals g LEFT JOIN sessions s ON s.session_id = g.session_id WHERE ? IS NULL OR g.project_id = ?",
            (project_id, project_id),
        ).fetchall()
        tasks = db.conn.execute(
            "SELECT t.id, 'subtask', t.description, t.description, t.status, s.ai_id, t.created_timestamp, t.goal_id FROM subtasks t "
            "JOIN goals g ON g.id = t.goal_id LEFT JOIN sessions s ON s.session_id = g.session_id WHERE ? IS NULL OR g.project_id = ?",
            (project_id, project_id),
        ).fetchall()
    finally:
        db.close()
    kind = "subtask" if item_type == "task" else item_type
    found = [
        r for r in [*goals, *tasks]
        if all(w in str(r[3] or "").lower() for w in words) and (not kind or r[1] == kind) and (not status or r[4] == status) and (not ai_id or r[5] == ai_id)
    ]  # fmt: skip
    found.sort(key=lambda r: r[6] or 0, reverse=True)
    names = ("id", "type", "objective", "text", "status", "ai_id", "timestamp", "goal_id")
    rows = [dict(zip(names, r, strict=True)) for r in found[:limit]]
    return [
        {
            **r,
            "text": str(r["text"])[:300],
            "description": r["objective"],
            "is_completed": r["status"] == "completed",
            "score": 1.0,
        }
        for r in rows
    ]


def handle_goals_search_command(args):
    """Handle goals-search command - semantic search for goals across sessions.

    Uses Qdrant vector search to find goals similar to a query.
    Enables post-compact context recovery and cross-session goal discovery.
    """
    try:
        from empirica.core.qdrant.vector_store import search_goals, sync_goals_to_qdrant
        from empirica.data.session_database import SessionDatabase

        query = args.query
        project_id = asked_project = getattr(args, "project_id", None)
        item_type = getattr(args, "type", None)  # 'goal' or 'subtask'
        status = getattr(args, "status", None)
        ai_id = getattr(args, "ai_id", None)
        limit = getattr(args, "limit", 10)
        sync_first = getattr(args, "sync", False)
        output = getattr(args, "output", "human")

        # Auto-detect project_id if not provided
        if not project_id:
            db = SessionDatabase()
            cursor = db.conn.cursor()
            # Get the most recently active project
            cursor.execute("""
                SELECT DISTINCT project_id FROM sessions
                WHERE project_id IS NOT NULL
                ORDER BY start_time DESC LIMIT 1
            """)
            row = cursor.fetchone()
            project_id = row[0] if row else None
            db.close()

            if not project_id:
                result = {
                    "ok": False,
                    "error": "No project found. Run empirica session-create first.",
                    "hint": "Or specify --project-id explicitly",
                }
                print(json.dumps(result, indent=2) if output == "json" else f"Error: {result['error']}")
                return 1

        # Optionally sync SQLite goals to Qdrant first
        if sync_first:
            synced = sync_goals_to_qdrant(project_id)
            if output != "json":
                print(f"📦 Synced {synced} goals/tasks to Qdrant")

        # Perform semantic search
        results = search_goals(
            project_id=project_id,
            query=query,
            item_type=item_type,
            status=status,
            ai_id=ai_id,
            include_subtasks=True,
            limit=limit,
        )
        searched = "meaning"
        if not results:  # nothing close, nothing indexed, or no index to ask: the answer looked the same
            results, searched = _goals_by_words(query, item_type, status, ai_id, limit, asked_project), "words"

        if output == "json":
            print(
                json.dumps(
                    {
                        "ok": True,
                        "query": query,
                        "searched_by": searched,
                        "project_id": project_id,
                        "results_count": len(results),
                        "results": results,
                    },
                    indent=2,
                )
            )
        else:
            if not results:
                print(f'\n🔍 No goals found for: "{query}"')
                print(f"   Project: {project_id[:8]}...")
                print("\n💡 Tips:")
                print("   - Run with --sync to sync SQLite goals to Qdrant first")
                print("   - Try a different query")
                print("   - Check Qdrant is running (EMPIRICA_QDRANT_URL)")
                return 0

            print(f'\n🔍 Found {len(results)} result(s) for: "{query}"')
            print(f"   Project: {project_id[:8]}...\n")

            for i, r in enumerate(results, 1):
                score = r.get("score", 0)
                item_type = r.get("type", "unknown")
                is_completed = r.get("is_completed", False)

                # Status icon
                if is_completed:
                    status_icon = "✅"
                else:
                    status_icon = "⏳"

                # Type badge
                type_badge = "📋" if item_type == "goal" else "📝"

                if item_type == "goal":
                    objective = r.get("objective", "No objective")
                    print(f"{status_icon} {i}. {type_badge} {objective[:70]}")
                else:
                    description = r.get("description", "No description")
                    goal_id = r.get("goal_id", "")
                    print(f"{status_icon} {i}. {type_badge} {description[:70]}")
                    if goal_id:
                        print(f"      Goal: {goal_id[:8]}...")

                print(f"      Score: {score:.2f} | Status: {r.get('status', 'unknown')}")
                if r.get("session_id"):
                    print(f"      Session: {r['session_id'][:8]}...")
                if r.get("ai_id"):
                    print(f"      AI: {r['ai_id']}")
                print()

        return None

    except Exception as e:
        handle_cli_error(e, "Search goals", getattr(args, "verbose", False))


def handle_goals_mark_stale_command(args):
    """Handle goals-mark-stale command.

    With --goal-id it ABANDONS that one goal (status='abandoned', is_completed=0):
    the verb keeps its old name, but the 'stale' status was removed in migration 038.
    Without --goal-id it annotates the session's open goals with stale_since
    metadata and leaves their status alone. No hook calls it.
    """
    try:
        from empirica.core.goals.repository import GoalRepository

        session_id = getattr(args, "session_id", None)
        reason = getattr(args, "reason", None)
        output_format = getattr(args, "output", "json")
        goal_id = getattr(args, "goal_id", None)

        # Per-goal mode: record that ONE goal is dead but NOT delivered.
        #
        # The lifecycle had no terminal state for that, so an abandoned goal
        # could only be closed as `completed` — false, and counted as delivered
        # work by every status='completed' query including grounded calibration.
        # The session-wide branch below is unchanged: despite this verb's name it
        # only annotates compaction metadata and leaves status alone.
        if goal_id:
            from empirica.data.session_database import SessionDatabase

            db = SessionDatabase()
            _mark = _gse.event_mark(db.conn)
            ok = db.goals.abandon_goal(goal_id, reason)
            reason = reason or "no reason given (--reason says why; one given before stays)"
            if ok:
                _stamp_status_events(db.conn, goal_id, _mark, to_status="abandoned")
            db.close()
            result = (
                {
                    "ok": True,
                    "goal_id": goal_id,
                    "status": "abandoned",
                    "reason": reason,
                    "note": "is_completed stays 0 — abandoned is not delivered",
                }
                if ok
                else {
                    "ok": False,
                    "goal_id": goal_id,
                    "error": "no open goal matched that id (already completed, ambiguous, or absent)",
                }
            )
            if output_format == "json":
                print(json.dumps(result, indent=2))
            elif ok:
                print(f"🗑️  Goal {goal_id} marked abandoned (not delivered) — {reason}")
            else:
                print(f"❌ {result['error']}", file=sys.stderr)
            return 0 if ok else 1

        # Fall back to the active session, the way every other verb does. This was
        # `required=True` because the pre-compact hook — its original and only
        # caller — always knows its own session id. A human or AI running it by hand
        # does not, and got an argparse usage error for a value the resolver has
        # been able to supply all along.
        if not session_id:
            session_id = R.session_id()

        if not session_id:
            msg = "No session to mark stale — pass --session-id, or run inside a session (empirica session-create)."
            if output_format == "json":
                print(json.dumps({"ok": False, "error": msg}))
            else:
                print(f"Error: {msg}")
            return 1

        # Mark goals stale
        repo = GoalRepository()
        try:
            reason = reason or "marked by hand"
            count = repo.mark_goals_stale(session_id, stale_reason=reason)
        finally:
            repo.close()

        if output_format == "json":
            print(
                json.dumps(
                    {
                        "ok": True,
                        "session_id": session_id,
                        "goals_marked_stale": count,
                        "reason": reason,
                        "message": f"Marked {count} in_progress goal(s) as stale",
                    }
                )
            )
        else:
            if count > 0:
                print(f"✅ Marked {count} in_progress goal(s) as stale")
                print(f"   Reason: {reason}")
                print(f"   Session: {session_id[:8]}...")
            else:
                print(f"ℹ️  No in_progress goals to mark stale for session {session_id[:8]}...")

        return 0

    except Exception as e:
        handle_cli_error(e, "Mark goals stale", getattr(args, "verbose", False))


def _goal_miss_reason(goal_id: str, expected_status: str, cursor=None) -> str:
    """Why a goal id selected nothing to change: too short, ambiguous, absent, or present but in the wrong state.

    The repository methods answer a bare False for all four, and the handlers said "not found or not in 'planned' status" for each,
    which sends a user with an ambiguous prefix looking for a goal that exists. The id resolver already knows the reason. This only
    builds a message, so it never raises: any failure falls back to the old wording rather than hiding the original error."""
    fallback = f"Goal {goal_id} not found or not in '{expected_status}' status"
    own = None
    try:
        from empirica.data.id_guard import resolve_id_prefix

        if cursor is None:
            from empirica.data.session_database import SessionDatabase

            own = SessionDatabase()
            cursor = own.conn.cursor()
        _full, why = resolve_id_prefix(cursor, "goals", "id", goal_id)
    except Exception:
        return fallback
    finally:
        if own is not None:
            try:
                own.close()
            except Exception:
                pass
    if why:
        return f"Goal {goal_id}: {why}"
    return f"Goal {goal_id} is not in '{expected_status}' status"


def handle_goals_activate_command(args):
    """Handle goals-activate command — transition a planned goal to in_progress.

    Links the goal to the current transaction so the Sentinel can track it.
    """
    try:
        from empirica.data.repositories.goals import GoalDataRepository
        from empirica.data.session_database import SessionDatabase

        goal_id = args.goal_id
        output_format = getattr(args, "output", "json")

        # Link only to an OPEN transaction. The tracking file outlives POSTFLIGHT with status "closed", and reading
        # just the id linked a goal activated between transactions to the previous one, so the new transaction
        # showed no goal (ecodex, 2026-10-03). PREFLIGHT first, then activate.
        transaction_id = None
        try:
            tx = R.transaction_read()
            if isinstance(tx, dict) and tx.get("status") == "open":
                transaction_id = tx.get("transaction_id")
                # The pointer file is a cache and caches lie (a restored snapshot read "open" for 48 days): the
                # reflexes table has the last word. Only a definite "closed" overrides it; an unanswerable question
                # (None) leaves the pointer's answer standing.
                from empirica.utils.session_resolver import transaction_open_in_db

                if transaction_open_in_db(transaction_id) is False:
                    transaction_id = None
        except Exception:
            pass

        db = SessionDatabase()
        repo = GoalDataRepository(db.conn)
        _mark = _gse.event_mark(db.conn)
        activated = repo.activate_goal(goal_id, transaction_id=transaction_id)
        if activated:
            _stamp_status_events(db.conn, goal_id, _mark, transaction_id, to_status="in_progress")
        current_status = None if activated else repo.goal_status(goal_id)
        db.close()

        if activated:
            result = {
                "ok": True,
                "goal_id": goal_id,
                "status": "in_progress",
                "transaction_id": transaction_id,
                "transaction_linked": transaction_id is not None,
                "message": (
                    f"Goal {goal_id[:8]} activated — now in_progress and linked to current transaction"
                    if transaction_id
                    else f"Goal {goal_id[:8]} activated — now in_progress, NOT linked to a transaction"
                ),
            }
            if not transaction_id:
                result["warning"] = (
                    "no open transaction to link to: run PREFLIGHT first, then goals-activate (or goals-add-task on "
                    "an in-progress goal, which the Sentinel also counts as a goal in play)"
                )
            if output_format == "json":
                print(json.dumps(result))
            else:
                print(f"✅ Activated goal: {goal_id[:8]}")
                if transaction_id:
                    print(f"   Linked to transaction: {transaction_id[:8]}")
                else:
                    print(f"   ⚠️  {result['warning']}")
        else:
            if current_status == "in_progress":
                error = (
                    f"Goal {goal_id} is already in_progress; goals-activate moves a planned goal only. To count it "
                    "as in play for the current transaction, run goals-add-task on it AFTER PREFLIGHT (a task "
                    "created or completed since PREFLIGHT is what the Sentinel counts)."
                )
            elif current_status:
                error = (
                    f"Goal {goal_id} is {current_status}, not planned. Continue the work under a new goal: "
                    "goals-create framed on the current work."
                )
            else:
                error = _goal_miss_reason(goal_id, "planned")
            print(json.dumps({"ok": False, "error": error}))
            sys.exit(1)

    except Exception as e:
        from empirica.cli.cli_utils import handle_cli_error

        handle_cli_error(e, "Activate goal", getattr(args, "verbose", False))


def handle_goals_reopen_command(args):
    """Handle goals-reopen command — transition a COMPLETED goal back to in_progress.

    **This is a repair verb, not a workflow verb** (David, 2026-07-31): reopening a
    completed goal is wrong as a practice, not merely when the id is blank. When live
    work touches a closed goal's territory, the correct move is ``goals-create`` framed
    on the *current* work. Completed goals exist as similarity references for
    retrieval, not as a backlog to reactivate — dragging one back into the active set
    injects its stale tasks and framing alongside the live problem and competes with it
    for attention.

    ``goals-list`` hiding completed goals by default IS that doctrine. The blank-id
    casualty this fix responds to began with a practitioner working around that default
    to scrape an id the list had correctly declined to show.

    So the legitimate use is narrow: undoing an accident or a premature close. The
    reopen records the completion state it clears (see ``reopen_goal``) so that undo is
    exact rather than approximate.
    """
    try:
        from empirica.data.repositories.goals import GoalDataRepository
        from empirica.data.session_database import SessionDatabase

        goal_id = args.goal_id
        reason = getattr(args, "reason", None)
        output_format = getattr(args, "output", "json")

        transaction_id = None
        try:
            transaction_id = R.transaction_id()
        except Exception:
            pass

        db = SessionDatabase()
        repo = GoalDataRepository(db.conn)
        _mark = _gse.event_mark(db.conn)
        reopened = repo.reopen_goal(goal_id, reason=reason, transaction_id=transaction_id)
        if reopened:
            _stamp_status_events(db.conn, goal_id, _mark, transaction_id, to_status="in_progress")
        db.close()

        if reopened:
            result = {
                "ok": True,
                "goal_id": goal_id,
                "status": "in_progress",
                "reason": reason,
                "transaction_id": transaction_id,
                "message": f"Goal {goal_id[:8]} reopened — back to in_progress",
            }
            if output_format == "json":
                print(json.dumps(result))
            else:
                print(f"✅ Reopened goal: {goal_id[:8]} — now in_progress")
                if reason:
                    print(f"   Reason: {reason}")
                if transaction_id:
                    print(f"   Linked to transaction: {transaction_id[:8]}")
                print(
                    "   Note: reopen is for undoing an accidental or premature close.\n"
                    "   If live work merely touches this goal's territory, prefer\n"
                    "   goals-create framed on the current work — completed goals are\n"
                    "   similarity references, and reactivating one competes with the\n"
                    "   live problem for attention."
                )
        else:
            result = {"ok": False, "error": _goal_miss_reason(goal_id, "completed")}
            print(json.dumps(result))
            sys.exit(1)

    except Exception as e:
        from empirica.cli.cli_utils import handle_cli_error

        handle_cli_error(e, "Reopen goal", getattr(args, "verbose", False))


def handle_goals_archive_command(args):
    """Handle goals-archive command — archive completed and abandoned goals that ended more than N days ago.

    Goal-lifecycle hygiene (mirrors source-archive): archived goals drop out of
    the lists unless `goals-list --include-archived`. Dry-run by default;
    pass --apply to actually archive. goals-reopen un-archives.
    """
    try:
        from empirica.data.repositories.goals import GoalDataRepository
        from empirica.data.session_database import SessionDatabase

        older_than = getattr(args, "older_than", 30)
        apply = bool(getattr(args, "apply", False))
        goal_id = getattr(args, "goal_id", None)
        output_format = getattr(args, "output", "json")

        db = SessionDatabase()
        repo = GoalDataRepository(db.conn)
        affected = repo.archive_stale_completed(older_than_days=older_than, apply=apply, goal_id=goal_id)
        db.close()

        result = {
            "ok": True,
            "dry_run": not apply,
            "older_than_days": older_than,
            "count": len(affected),
            "archived": affected if apply else [],
            "would_archive": [] if apply else affected,
        }
        if output_format == "json":
            print(json.dumps(result))
        else:
            verb = "Archived" if apply else "Would archive"
            icon = "✅" if apply else "📋"
            print(f"{icon} {verb} {len(affected)} completed goal(s) older than {older_than}d")
            for g in affected[:15]:
                print(f"   • {g['id'][:8]} — {(g['objective'] or '')[:60]}")
            if not apply and affected:
                print("   (dry-run — pass --apply to archive)")

    except Exception as e:
        from empirica.cli.cli_utils import handle_cli_error

        handle_cli_error(e, "Archive goals", getattr(args, "verbose", False))


# --- Merged from goals_ready_command.py ---


def _latest_recorded_vector(db, session_id: str, column: str) -> float | None:
    """The newest non-NULL value of one vector column for a session, or None if it was never recorded."""
    if column not in ("know", "uncertainty"):  # the column name is interpolated: only the two this module needs
        raise ValueError(f"unsupported vector column {column!r}")
    row = db.conn.execute(
        f"SELECT {column} FROM reflexes WHERE session_id = ? AND {column} IS NOT NULL ORDER BY timestamp DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    return row[0] if row else None


def _handle_goals_ready_command_helper(
    beads_ready, cursor, db, max_uncertainty, min_confidence, ready_work, session_id
):
    """Extracted from handle_goals_ready_command to reduce complexity."""
    for beads_issue in beads_ready:
        beads_id = beads_issue.get("id")

        # Find Empirica goal with this beads_issue_id
        cursor = db.conn.execute(
            """
            SELECT id, objective, scope, status
            FROM goals
            WHERE beads_issue_id = ? AND session_id = ?
        """,
            (beads_id, session_id),
        )

        goal_row = cursor.fetchone()

        if not goal_row:
            # BEADS issue not linked to Empirica goal
            continue

        goal_id = goal_row[0]
        objective = goal_row[1]
        scope_json = goal_row[2]
        status = goal_row[3]

        # Parse scope
        scope = json.loads(scope_json) if scope_json else {}

        # The newest RECORDED know and uncertainty. The latest row is often a CHECK that omits one of them (NULL = not assessed), and
        # comparing None with a threshold raised TypeError for every candidate item.
        last_confidence = _latest_recorded_vector(db, session_id, "know")
        last_uncertainty = _latest_recorded_vector(db, session_id, "uncertainty")
        epistemic_ready = True
        why_not_ready = None

        if last_confidence is None or last_uncertainty is None:
            # Nothing to judge readiness on: assume not ready, and say which value is missing.
            epistemic_ready = False
            missing = [n for n, v in (("know", last_confidence), ("uncertainty", last_uncertainty)) if v is None]
            why_not_ready = f"No {' or '.join(missing)} value recorded yet for this session"
        else:
            if last_confidence < min_confidence:
                epistemic_ready = False
                why_not_ready = f"Confidence too low ({last_confidence:.2f} < {min_confidence})"

            if last_uncertainty > max_uncertainty:
                epistemic_ready = False
                why_not_ready = f"Uncertainty too high ({last_uncertainty:.2f} > {max_uncertainty})"

        # Build ready work item
        ready_item = {
            "goal_id": goal_id,
            "beads_issue_id": beads_id,
            "objective": objective,
            "priority": beads_issue.get("priority", 2),
            "no_blockers": True,  # BEADS already filtered for this
            "epistemic_ready": epistemic_ready,
            "last_check_confidence": last_confidence,
            "preflight_uncertainty": last_uncertainty,
            "scope": scope,
            "status": status,
        }

        if epistemic_ready:
            ready_item["why_ready"] = "High confidence, low uncertainty, no blockers"
        else:
            ready_item["why_not_ready"] = why_not_ready

        ready_work.append(ready_item)


def _workload_messages(no_mail: bool) -> tuple[list[dict], str | None]:
    """Accepted proposals awaiting this seat, from a bounded mailbox poll; ([], why) when it could not be read."""
    if no_mail:
        return [], "mailbox skipped (--no-mail)"
    try:
        r = subprocess.run(
            ["empirica", "mailbox", "poll", "--status", "accepted", "--limit", "100", "--output", "json"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        data = json.loads(r.stdout or "{}")
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        return [], f"mailbox not checked: {type(e).__name__}"
    if not data.get("ok", True) or "proposals" not in data:
        return [], f"mailbox not checked: {data.get('error') or 'no proposals in the answer'}"
    _workload_messages.queried_as = data.get("queried_as")  # type: ignore[attr-defined]
    note = "more mail than one page: some messages are not ranked" if data.get("has_more") else None
    return list(data.get("proposals") or []), note


def _workload_answered(since: str | None) -> set[str] | None:
    """Proposals this seat has replied to (parents of its outbox since the oldest inbox item), or None when the outbox could
    not be read: then answered mail may show as waiting, and the mail note says so (1.18.4 second pass)."""
    command = ["empirica", "mailbox", "poll", "--outbox", "--limit", "500", "--output", "json"]
    try:
        r = subprocess.run(
            [*command, *(["--since", since] if since else [])], capture_output=True, text=True, timeout=10
        )
        data = json.loads(r.stdout or "{}")
        if "proposals" not in data or data.get("has_more"):
            return None  # unread, or only partly read: answered mail could show as waiting either way
        return {p["parent_id"] for p in data.get("proposals") or [] if p.get("parent_id")}
    except (subprocess.SubprocessError, OSError, ValueError, TypeError):
        return None


def _workload_outbox() -> tuple[list[dict], str | None]:
    """This seat's open requests (accepted outbox proposals), for mutual-wait detection; ([], why) when unread."""
    command = ["empirica", "mailbox", "poll", "--outbox", "--status", "accepted", "--limit", "200", "--output", "json"]
    try:
        r = subprocess.run(command, capture_output=True, text=True, timeout=10)
        data = json.loads(r.stdout or "{}")
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        return [], f"outbox not checked, so waits on each other are not shown: {type(e).__name__}"
    if "proposals" not in data:
        return [], "outbox not checked, so waits on each other are not shown"
    note = "more open requests than one page: a wait on each other may be missed" if data.get("has_more") else None
    return [p for p in data.get("proposals") or [] if p.get("type") != "collab_brief"], note


def _own_ai_id() -> str | None:
    """This practice's ai_id, found as `mailbox poll` finds it (walking up from the working directory), so a subdirectory
    does not turn off the read and acked filters (1.18.4 third pass)."""
    try:
        from empirica.cli.command_handlers.mailbox_commands import _default_resolve_ai_id

        return _default_resolve_ai_id()
    except Exception:
        return None


def _handle_workload(args) -> int:
    """`goals-ready --workload`: collect, rank, print (goal 6d62b917)."""
    from empirica.core.workload import rank
    from empirica.data.session_database import SessionDatabase
    from empirica.data.workload_items import collect

    output_format = getattr(args, "output", "human")
    db = SessionDatabase()
    try:
        project_id = _resolve_project_id_for_prune(args, db)
        if not project_id:
            row = db.conn.execute(
                "SELECT project_id FROM sessions WHERE project_id IS NOT NULL ORDER BY start_time DESC LIMIT 1"
            ).fetchone()
            project_id = row[0] if row else None
        if not project_id:
            print(json.dumps({"ok": False, "error": "no project resolved: open a session in the practice first"}))
            return 1
        messages, mail_note = _workload_messages(getattr(args, "no_mail", False))
        root = os.getcwd()
        answered, is_self, read = set(), None, set()
        if messages:
            oldest = min((str(m.get("created_at") or "") for m in messages), default="") or None
            replied = _workload_answered(oldest)
            if replied is None:
                mail_note = "replies not fully read: mail already answered may show as waiting"
            answered = replied or set()
            ai_id = _own_ai_id()
            if ai_id:
                from empirica.core.cockpit.bar import _names
                from empirica.core.mailbox_seen import seen_ids

                queried_as = getattr(_workload_messages, "queried_as", None)
                is_self = lambda wire: _names(ai_id, wire, queried_as)  # noqa: E731
                read = seen_ids(ai_id)
        outbox: list[dict] = []
        if messages:  # nothing waits on this seat, so nothing can be mutual: skip the second poll
            outbox, outbox_note = _workload_outbox()
            mail_note = "; ".join(n for n in (mail_note, outbox_note) if n) or None
        ranked = rank(
            collect(
                db.conn, project_id, messages=messages, outbox=outbox, answered=answered, is_self=is_self, read=read,
                root=root,
            )
        )  # fmt: skip
    finally:
        db.close()
    counts: dict[str, int] = {}
    for r in ranked:
        counts[r["action"]] = counts.get(r["action"], 0) + 1
    if output_format == "json":
        print(json.dumps({"ok": True, "project_id": project_id, "counts": counts, "mail": mail_note, "items": ranked}))
        return 0
    print(
        f"Workload for {project_id[:8]}: "
        + (", ".join(f"{n} {a}" for a, n in sorted(counts.items())) or "nothing open")
    )
    if mail_note:
        print(f"  ({mail_note})")
    for r in ranked[:15]:
        print(f"  {r['action']:<7} {r['kind']:<14} {str(r['id'])[:8]}  {(r.get('title') or '')[:70]}")
        print(f"          {'; '.join(r['reasons'])}")
    if len(ranked) > 15:
        print(f"  … {len(ranked) - 15} more: --output json lists all")
    return 0


def handle_goals_ready_command(args):
    """Query BEADS ready work + filter by Empirica epistemic criteria

    Returns tasks that are:
    1. Dependency-ready (BEADS: no open blockers)
    2. Epistemically-ready (Empirica: confidence/uncertainty thresholds)
    """
    # The ranked workload is the default; the beads view only when asked for (goal 275ab726: plain goals-ready ran `bd`,
    # 5 s here, and answered "BEADS not available" where bd is not installed).
    # A beads filter asks for the beads view: ignoring it under the workload returned an unfiltered list (1.18.10 sweep).
    beads_filter = any(
        getattr(args, k, None) is not None for k in ("min_confidence", "max_uncertainty", "min_priority")
    )
    if getattr(args, "workload", False) or not (getattr(args, "beads", False) or beads_filter):
        return _handle_workload(args)
    try:
        from empirica.data.session_database import SessionDatabase
        from empirica.integrations.beads import BeadsAdapter

        # Session ID is optional - auto-detect active session if not provided
        session_id = getattr(args, "session_id", None)
        min_confidence = 0.7 if getattr(args, "min_confidence", None) is None else args.min_confidence
        max_uncertainty = 0.3 if getattr(args, "max_uncertainty", None) is None else args.max_uncertainty
        min_priority = getattr(args, "min_priority", None)
        output_format = getattr(args, "output", "json")

        # Initialize adapters
        beads = BeadsAdapter()
        db = SessionDatabase()

        # Auto-detect active session if not provided
        if not session_id:
            cursor = db.conn.cursor()
            cursor.execute("""
                SELECT session_id FROM sessions
                WHERE end_time IS NULL
                ORDER BY start_time DESC
                LIMIT 1
            """)
            row = cursor.fetchone()
            if row:
                session_id = row["session_id"]
                if getattr(args, "verbose", False):
                    print(f"📍 Auto-detected active session: {session_id[:8]}...", file=sys.stderr)
            else:
                result = {
                    "ok": False,
                    "error": "No active session found",
                    "hint": "Create a session: empirica session-create --ai-id <YOUR_AI_ID>",
                }
                if output_format == "json":
                    print(json.dumps(result, indent=2))
                else:
                    print("❌ No active session found")
                    print("   Hint: Create a session: empirica session-create --ai-id <YOUR_AI_ID>")
                db.close()
                return 0

        ready_work = []

        # Check if BEADS available
        if not beads.is_available():
            result = {
                "ok": False,
                "error": "BEADS not available",
                "hint": "Install bd CLI or use goals without --use-beads",
                "ready_work": [],
            }

            if output_format == "json":
                print(json.dumps(result, indent=2))
            else:
                print("❌ BEADS not available")
                print(
                    "   Hint: Install bd CLI: curl -fsSL https://raw.githubusercontent.com/steveyegge/beads/main/scripts/install.sh | bash"
                )

            db.close()
            # Return 0 to indicate success
            return 0

        # Query BEADS for ready work
        beads_ready = beads.get_ready_work(limit=50, priority=min_priority)

        if not beads_ready:
            result = {"ok": True, "ready_work": [], "message": "No ready work found in BEADS"}

            if output_format == "json":
                print(json.dumps(result, indent=2))
            else:
                print("📭 No ready work found")

            db.close()
            # Return 0 to indicate success
            return 0

        # Map BEADS issues to Empirica goals
        _handle_goals_ready_command_helper(
            beads_ready, cursor, db, max_uncertainty, min_confidence, ready_work, session_id
        )

        # Filter to only epistemically-ready items
        epistemically_ready_work = [item for item in ready_work if item["epistemic_ready"]]

        result = {
            "ok": True,
            "ready_work": epistemically_ready_work,
            "total_beads_ready": len(beads_ready),
            "total_mapped_to_goals": len(ready_work),
            "epistemically_ready_count": len(epistemically_ready_work),
            "filters": {
                "min_confidence": min_confidence,
                "max_uncertainty": max_uncertainty,
                "min_priority": min_priority,
            },
        }

        # Format output
        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            print("📋 Ready Work (Dependency + Epistemic)")
            print(f"   BEADS ready: {len(beads_ready)}")
            print(f"   Mapped to goals: {len(ready_work)}")
            print(f"   Epistemically ready: {len(epistemically_ready_work)}")
            print()

            if epistemically_ready_work:
                for item in epistemically_ready_work:
                    print(f"✅ {item['beads_issue_id']}: {item['objective']}")
                    print(
                        f"   Priority: {item['priority']}, Confidence: {item['last_check_confidence']:.2f}, Uncertainty: {item['preflight_uncertainty']:.2f}"
                    )
                    print(f"   Why ready: {item['why_ready']}")
                    print()
            else:
                print("📭 No epistemically-ready work found")
                print("   (Tasks may have BEADS blockers cleared but epistemic confidence too low)")

        db.close()
        print(json.dumps(result, indent=2))
        return 0

    except Exception as e:
        logger.error(f"goals-ready error: {e}", exc_info=True)
        result = {"ok": False, "error": str(e)}
        print(json.dumps(result, indent=2))
        return 1


# --- Merged from goal_claim_command.py ---


def _handle_goals_claim_command_helper(ai_id, beads_issue_id, create_branch, goal_id, result, session_id):
    """Extracted from handle_goals_claim_command to reduce complexity."""
    if create_branch:
        try:
            # Generate branch name
            if beads_issue_id:
                branch_name = f"epistemic/reasoning/issue-{beads_issue_id}"
            else:
                branch_name = f"epistemic/reasoning/goal-{goal_id[:8]}"

            # Check if branch already exists
            check_result = subprocess.run(["git", "rev-parse", "--verify", branch_name], capture_output=True, text=True)

            if check_result.returncode == 0:
                # Branch exists, just checkout
                subprocess.run(["git", "checkout", branch_name], check=True, capture_output=True)
                result["branch_action"] = "checked_out_existing"
            else:
                # Create new branch
                subprocess.run(["git", "checkout", "-b", branch_name], check=True, capture_output=True)
                result["branch_action"] = "created_new"

            result["branch_name"] = branch_name
            result["branch_created"] = True
            result["head_moved"] = True  # say it: the caller's next commits land on this branch

            # Add branch mapping
            try:
                from empirica.integrations.branch_mapping import get_branch_mapping

                branch_mapping = get_branch_mapping()
                branch_mapping.add_mapping(
                    branch_name=branch_name,
                    goal_id=goal_id,
                    beads_issue_id=beads_issue_id,
                    ai_id=ai_id,
                    session_id=session_id,
                )
                result["branch_mapping_saved"] = True
            except Exception as e:
                logger.warning(f"Failed to save branch mapping: {e}")
                result["branch_mapping_saved"] = False

        except subprocess.CalledProcessError as e:
            result["branch_created"] = False
            result["head_moved"] = False  # absent read as "unknown"; a failed checkout did not move it
            stderr = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
            result["branch_error"] = stderr.strip() or str(e)
            result["ok"] = False  # the claim stands, the branch the caller asked for does not
    else:
        result["branch_created"] = False
        result["branch_skipped"] = True
        result["head_moved"] = False


def _print_goals_claim_human(result: dict, goal_id: str, beads_issue_id) -> None:
    """Human output for goals-claim; any move of HEAD is named, never implied."""
    print(f"✅ Claimed goal: {goal_id[:8]}")
    if beads_issue_id and result.get("beads_status_updated"):
        print("✅ Updated BEADS status: in_progress")
    if result.get("branch_created"):
        made = "created and " if result["branch_action"] == "created_new" else ""
        print(f"⚠️  Switched to branch {result['branch_name']} ({made}checked out — your next commits land here)")
    elif result.get("branch_error"):
        print(f"❌ Branch not created: {result['branch_error']}")
    if result.get("branch_mapping_saved"):
        print("✅ Branch mapping saved")
    if result.get("branch_error"):
        print("⚠️  Goal claimed, but the branch you asked for was not created; HEAD did not move.")
        return
    print("✅ Ready to start work!")


def handle_goals_claim_command(args):
    """Handle goals-claim command - Claim goal and create git branch"""
    try:
        from empirica.core.goals.repository import GoalRepository
        from empirica.data.session_database import SessionDatabase

        goal_id = args.goal_id
        create_branch = getattr(args, "create_branch", False)
        output_format = getattr(args, "output", "json")

        # Validate goal exists
        goal_repo = GoalRepository()
        goal = goal_repo.get_goal(goal_id)

        if not goal:
            result = {"ok": False, "error": f"Goal not found: {goal_id}"}
            print(json.dumps(result) if output_format == "json" else f"❌ {result['error']}")
            sys.exit(1)
        goal_id = goal.id  # an id's first characters are enough, as for the other goal commands

        # Get session_id from the database (not stored in the Goal object itself)
        db = SessionDatabase()
        cursor = db.conn.execute("SELECT session_id FROM goals WHERE id = ?", (goal_id,))
        row = cursor.fetchone()
        if not row:
            result = {"ok": False, "error": f"Goal session not found in database: {goal_id}"}
            print(json.dumps(result) if output_format == "json" else f"❌ {result['error']}")
            db.close()
            sys.exit(1)
        session_id = row[0]

        # Get AI ID from session
        cursor = db.conn.execute("SELECT ai_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        ai_id = row[0] if row else "unknown"

        # Get BEADS issue ID
        cursor = db.conn.execute("SELECT beads_issue_id FROM goals WHERE id = ?", (goal_id,))
        row = cursor.fetchone()
        beads_issue_id = row[0] if row and row[0] else None
        db.close()

        result = {"ok": True, "goal_id": goal_id, "session_id": session_id, "beads_issue_id": beads_issue_id}

        # Update BEADS status to in_progress
        if beads_issue_id:
            try:
                from empirica.integrations.beads import BeadsAdapter

                beads = BeadsAdapter()
                if beads.is_available():
                    beads.update_status(beads_issue_id, "in_progress")
                    result["beads_status_updated"] = True
            except Exception as e:
                logger.warning(f"Failed to update BEADS status: {e}")
                result["beads_status_updated"] = False

        # Create git branch
        _handle_goals_claim_command_helper(ai_id, beads_issue_id, create_branch, goal_id, result, session_id)

        # Output result
        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            _print_goals_claim_human(result, goal_id, beads_issue_id)
        if result.get("branch_error"):
            sys.exit(1)

    except Exception as e:
        handle_cli_error(e, "goals-claim", getattr(args, "output", "json"))


# --- Merged from goal_complete_command.py ---


def _gc_resolve_goal(goal_id, output_format):
    """Resolve goal by exact or prefix match. Returns (goal_row, full_goal_id) or exits."""
    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase()
    cursor = db.conn.cursor()

    cursor.execute("SELECT * FROM goals WHERE id = ?", (goal_id,))
    goal = cursor.fetchone()

    if not goal:
        cursor.execute("SELECT * FROM goals WHERE id LIKE ?", (f"{goal_id}%",))
        matches = cursor.fetchall()

        if len(matches) == 0:
            result = {"ok": False, "error": f"Goal not found: {goal_id}"}
            print(json.dumps(result) if output_format == "json" else f"❌ {result['error']}")
            sys.exit(1)
        elif len(matches) > 1:
            match_ids = [m["id"][:12] for m in matches]
            result = {
                "ok": False,
                "error": f"Ambiguous goal prefix '{goal_id}' matches {len(matches)} goals",
                "matches": match_ids,
                "hint": "Provide more characters to disambiguate",
            }
            if output_format == "json":
                print(json.dumps(result))
            else:
                print(f"❌ Ambiguous prefix '{goal_id}' matches {len(matches)} goals:")
                for mid in match_ids:
                    print(f"   - {mid}...")
            sys.exit(1)
        else:
            goal = matches[0]
            goal_id = goal["id"]

    # Get BEADS issue ID
    cursor = db.conn.execute("SELECT beads_issue_id FROM goals WHERE id = ?", (goal_id,))
    row = cursor.fetchone()
    beads_issue_id = row[0] if row and row[0] else None
    db.close()

    return goal, goal_id, beads_issue_id


def _stamp_status_events(conn, goal_id, mark, transaction_id=None, to_status=None) -> None:
    """Stamp this transaction onto the goal_status_events rows written since ``mark`` (migration 087). Best-effort:
    stamping must never fail the verb that changed the goal."""
    try:
        if _gse.stamp(conn, goal_id, mark, transaction_id, to_status=to_status):
            conn.commit()
    except Exception as e:
        logger.warning(f"goal status event not stamped: {e}")


def _gc_mark_completed(goal_id, close_reason=None):
    """Update goal status to completed in the database, then mirror to Qdrant.

    ``close_reason`` is persisted here because it previously was not persisted
    anywhere. It reached exactly one consumer — ``_gc_close_beads``, guarded by
    ``if beads_issue_id`` — so for any goal not linked to BEADS the flag was
    accepted, documented and discarded with no error. What is lost is the only
    thing separating *achieved* from *abandoned* from *superseded* on a closed
    goal, which is precisely what carries work into the next session.

    Written on the column rather than into ``goal_data`` JSON so it is queryable
    and mirrors ``subtasks.completion_evidence``, the sibling that has been
    persisting its rationale correctly for 1197 rows.

    The Qdrant mirror is the retrieval-hygiene half: the goal's embedded payload
    carries ``status``/``is_completed`` frozen at embed time, and PREFLIGHT/CHECK
    inject goals from that payload. Without this propagation a completed goal
    keeps resurfacing as ``in_progress`` in every later transaction's injected
    context (update_goal_status existed for exactly this and had zero callers).
    Best-effort — Qdrant down must never fail the completion.

    Returns whether the reason was actually stored, so the caller can report it
    rather than assert it. A completion that silently fails to record its reason
    is the bug this function is fixing; reporting an unverified success would
    reproduce it one layer up.
    """
    from empirica.data.session_database import SessionDatabase

    db2 = SessionDatabase()
    _mark = _gse.event_mark(db2.conn)
    reason_stored = False
    has_column = False
    try:
        has_column = any(r[1] == "completion_reason" for r in db2.conn.execute("PRAGMA table_info(goals)"))
    except Exception:
        has_column = False

    if has_column and close_reason:
        db2.conn.execute(
            "UPDATE goals SET status = 'completed', is_completed = 1, completed_timestamp = ?, "
            "completion_reason = ? WHERE id = ?",
            (time.time(), close_reason, goal_id),
        )
        reason_stored = True
    else:
        db2.conn.execute(
            "UPDATE goals SET status = 'completed', is_completed = 1, completed_timestamp = ? WHERE id = ?",
            (time.time(), goal_id),
        )
    db2.conn.commit()
    _stamp_status_events(db2.conn, goal_id, _mark, to_status="completed")
    # The note is the canonical log: a rebuild must be able to tell this goal was completed, and why.
    from empirica.core.canonical.empirica_git.goal_note_state import restamp_goal_note

    restamp_goal_note(db2.conn, goal_id, "completed")
    # Resolve the project for the Qdrant collection before closing the handle.
    project_id = None
    try:
        _correct_goal_session(db2.conn, goal_id)
        row = db2.conn.execute(
            "SELECT s.project_id FROM goals g JOIN sessions s ON g.session_id = s.session_id WHERE g.id = ?",
            (goal_id,),
        ).fetchone()
        project_id = row[0] if row else None
    except Exception:
        project_id = None
    db2.close()

    if project_id:
        try:
            from empirica.core.qdrant.goals import update_goal_status

            update_goal_status(project_id, goal_id, "completed")
        except Exception as e:
            logger.debug(f"goal completion Qdrant mirror skipped (non-fatal): {e}")

    return reason_stored


def _gc_run_postflight(goal, result):
    """--run-postflight cannot close the transaction for the AI: POSTFLIGHT is the AI's own assessment (vectors, claims), which
    a command cannot supply. It imported a module that no longer exists and failed on every call; it now says what to run.
    Mutates result dict."""
    result["postflight_started"] = False
    result["postflight_hint"] = (
        "POSTFLIGHT is your own assessment, so it is not run for you: close the transaction with `empirica postflight-submit -`"
    )


def _gc_close_beads(beads_issue_id, close_reason, result):
    """Close BEADS issue if linked. Mutates result dict."""
    if beads_issue_id:
        try:
            from empirica.integrations.beads import BeadsAdapter

            beads = BeadsAdapter()
            if beads.is_available():
                beads.close_issue(beads_issue_id, reason=close_reason)
                result["beads_issue_closed"] = True
        except Exception as e:
            logger.warning(f"Failed to close BEADS issue: {e}")
            result["beads_issue_closed"] = False
            result["beads_error"] = str(e)
    else:
        result["beads_issue_closed"] = False
        result["beads_not_linked"] = True


def _gc_handle_branch(goal_id, goal, args, get_branch_mapping, result):
    """Handle branch merge, delete, and mapping cleanup. Mutates result dict."""
    try:
        branch_mapping = get_branch_mapping()
        branch_name = branch_mapping.get_branch_for_goal(goal_id)
    except Exception as e:
        logger.debug(f"Git operations unavailable: {e}")
        branch_mapping = None
        branch_name = None
        result["git_available"] = False

    if not branch_name:
        result["branch_found"] = False
        result["branch_merged"] = False
        return None

    result["branch_name"] = branch_name
    merge_branch = getattr(args, "merge_branch", False)

    if merge_branch:
        _gc_merge_branch(branch_name, goal, args, result)
    else:
        result["branch_merged"] = False
        result["merge_skipped"] = True

    try:
        if branch_mapping:
            branch_mapping.remove_mapping(branch_name, archive=True)
            result["branch_mapping_removed"] = True
    except Exception as e:
        logger.warning(f"Failed to remove branch mapping: {e}")
        result["branch_mapping_removed"] = False

    return branch_name


def _gc_merge_branch(branch_name, goal, args, result):
    """Perform the git merge operation. Mutates result dict."""
    try:
        current_branch_result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, check=True
        )
        current_branch = current_branch_result.stdout.strip()

        if current_branch == branch_name:
            subprocess.run(["git", "checkout", "main"], check=True, capture_output=True)

        merge_result = subprocess.run(
            ["git", "merge", "--no-ff", branch_name, "-m", f"Merge goal: {goal['objective']}"],
            capture_output=True,
            text=True,
        )

        if merge_result.returncode == 0:
            result["branch_merged"] = True
            result["merge_commit"] = subprocess.run(
                ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
            ).stdout.strip()

            if getattr(args, "delete_branch", False):
                subprocess.run(["git", "branch", "-d", branch_name], check=True, capture_output=True)
                result["branch_deleted"] = True
        else:
            result["branch_merged"] = False
            result["merge_error"] = merge_result.stderr

    except subprocess.CalledProcessError as e:
        result["branch_merged"] = False
        result["merge_error"] = str(e)


def _gc_create_handoff(goal, result):
    """Create handoff report. Mutates result dict."""
    try:
        from .handoff_commands import handle_handoff_create_command

        class MockArgs:
            """Mock arguments for calling handoff create handler."""

            def __init__(self, session_id: str, task_summary: str) -> None:
                """Initialize mock args with session ID and task summary."""
                self.session_id = session_id
                self.task_summary = task_summary
                self.key_findings = None
                self.remaining_unknowns = None
                self.next_session_context = None
                self.artifacts_created = None
                self.output = "json"

        # The current session, not the goal's creation one: a goal opened before a compaction is completed in a later
        # session, and the handoff belongs to the work being handed off now (1.19, b7b089cf). goal is a dict here; reading
        # goal.session_id failed on every call.
        current = R.session_id() or goal.get("session_id")
        handoff_args = MockArgs(session_id=current, task_summary=f"Completed goal: {goal.get('objective', '')}")
        handle_handoff_create_command(handoff_args)
        result["handoff_created"] = True

    except Exception as e:
        logger.warning(f"Failed to create handoff: {e}")
        result["handoff_created"] = False
        result["handoff_error"] = str(e)


def _gc_print_human_output(result, goal_id, beads_issue_id, branch_name):
    """Print human-readable output for goals-complete."""
    print(f"✅ Completed goal: {goal_id[:8]}")
    if result.get("postflight_started"):
        print("🧠 POSTFLIGHT completed")
    if result.get("postflight_hint"):
        print(f"ℹ️  {result['postflight_hint']}")
    if result.get("beads_issue_closed"):
        print(f"✅ Closed BEADS issue: {beads_issue_id}")
    if result.get("branch_merged"):
        print(f"✅ Merged branch: {branch_name}")
        if result.get("branch_deleted"):
            print(f"✅ Deleted branch: {branch_name}")
    if result.get("branch_mapping_removed"):
        print("✅ Branch mapping archived")
    if result.get("handoff_created"):
        print("✅ Handoff report created")
    print("✅ Goal complete!")


def handle_goals_complete_command(args):
    """Handle goals-complete command - Complete goal, merge branch, close BEADS"""
    try:
        from empirica.integrations.branch_mapping import get_branch_mapping

        goal_id = args.goal_id
        run_postflight = getattr(args, "run_postflight", False)
        close_reason = getattr(args, "reason", "completed")
        output_format = getattr(args, "output", "json")

        goal, goal_id, beads_issue_id = _gc_resolve_goal(goal_id, output_format)

        reason_stored = _gc_mark_completed(goal_id, close_reason)

        result = {
            "ok": True,
            "goal_id": goal_id,
            "objective": goal["objective"],
            "session_id": goal["session_id"],
            "beads_issue_id": beads_issue_id,
            "status_updated": True,
            # Reported from what the WRITE returned, never from what the flag
            # carried. The bug being fixed here is a value accepted and silently
            # dropped; echoing the input would say "reason recorded" with equal
            # confidence whether or not anything was written, which is the same
            # defect wearing the fix's clothes.
            "reason_stored": reason_stored,
            "completion_reason": close_reason if reason_stored else None,
        }
        if close_reason and not reason_stored:
            # Only reachable on a DB predating migration 068. Say so out loud:
            # a dropped reason that announces itself is recoverable, and the
            # entire history of this bug is that it never did.
            result["reason_not_stored"] = (
                "goals.completion_reason is missing on this database (pre-migration-068) — "
                "the reason was NOT saved; run any empirica command to apply pending migrations"
            )

        if run_postflight:
            _gc_run_postflight(goal, result)
        else:
            result["postflight_started"] = False

        _gc_close_beads(beads_issue_id, close_reason, result)

        branch_name = _gc_handle_branch(goal_id, goal, args, get_branch_mapping, result)

        if getattr(args, "create_handoff", False):
            _gc_create_handoff(goal, result)
        else:
            result["handoff_created"] = False

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            _gc_print_human_output(result, goal_id, beads_issue_id, branch_name)

    except Exception as e:
        handle_cli_error(e, "goals-complete", getattr(args, "output", "json"))


# --- Merged from goal_discovery_commands.py ---


def handle_goals_discover_command(args):
    """Discover goals from other AIs via git notes"""
    try:
        from empirica.core.canonical.empirica_git import GitGoalStore

        goal_store = GitGoalStore()

        from_ai_id = getattr(args, "from_ai_id", None)
        session_id = getattr(args, "session_id", None)

        # Discover goals
        goals = goal_store.discover_goals(from_ai_id=from_ai_id, session_id=session_id)

        result = {
            "ok": True,
            "count": len(goals),
            "goals": goals,
            "filter": {"from_ai_id": from_ai_id, "session_id": session_id},
        }

        # Format output
        if hasattr(args, "output") and args.output == "json":
            print(json.dumps(result, indent=2))
        else:
            if not goals:
                print("🔍 No goals found")
                if from_ai_id:
                    print(f"   Searched for goals from: {from_ai_id}")
                if session_id:
                    print(f"   Searched in session: {session_id}")
                print("\n💡 Tip: Goals are stored in git notes when created")
                print("   Make sure you've run 'git fetch' to get latest goals")
            else:
                print(f"🔍 Discovered {len(goals)} goal(s):\n")
                for i, goal_data in enumerate(goals, 1):
                    print(f"{i}. Goal ID: {goal_data['goal_id'][:8]}...")
                    print(f"   Created by: {goal_data['ai_id']}")
                    print(f"   Session: {goal_data['session_id'][:8]}...")
                    print(f"   Objective: {goal_data['goal_data']['objective'][:80]}")
                    print(f"   Scope: {goal_data['goal_data']['scope']}")

                    # Show lineage
                    if "lineage" in goal_data and len(goal_data["lineage"]) > 1:
                        print(f"   Lineage: {len(goal_data['lineage'])} action(s)")
                        for entry in goal_data["lineage"]:
                            print(f"     • {entry['ai_id']} - {entry['action']} at {entry['timestamp'][:10]}")

                    print()

                print("💡 To resume a goal, use:")
                print("   empirica goals-resume <goal-id> --ai-id <your-ai-id>")

        return printed(result, args)

    except Exception as e:
        handle_cli_error(e, "Goal discovery", getattr(args, "verbose", False))
        # Error handler already manages output, return None to avoid duplicate output
        return None


def handle_goals_resume_command(args):
    """Resume another AI's goal with epistemic handoff"""
    try:
        from empirica.core.canonical.empirica_git import GitGoalStore

        goal_id = args.goal_id
        ai_id = getattr(args, "ai_id", "empirica_cli")

        goal_store = GitGoalStore()

        # Load goal from git
        goal_data = goal_store.load_goal(goal_id)

        if not goal_data:
            result = {"ok": False, "error": f"Goal {goal_id} not found in git notes"}

            if hasattr(args, "output") and args.output == "json":
                print(json.dumps(result, indent=2))
            else:
                print(f"❌ Goal {goal_id[:8]}... not found")
                print("\n💡 Try:")
                print("   1. empirica goals-discover --from-ai-id <other-ai>")
                print("   2. git fetch  # Pull latest goals from remote")

            return printed(result, args)

        # Add lineage entry
        goal_store.add_lineage(goal_id, ai_id, "resumed")

        result = {
            "ok": True,
            "goal_id": goal_id,
            "ai_id": ai_id,
            "original_ai": goal_data["ai_id"],
            "message": "Goal resumed successfully",
            "objective": goal_data["goal_data"]["objective"],
            "epistemic_state": goal_data.get("epistemic_state", {}),
        }

        # Format output
        if hasattr(args, "output") and args.output == "json":
            print(json.dumps(result, indent=2))
        else:
            print("✅ Goal resumed successfully")
            print(f"   Goal ID: {goal_id[:8]}...")
            print(f"   Original AI: {goal_data['ai_id']}")
            print(f"   Resuming as: {ai_id}")
            print(f"   Objective: {goal_data['goal_data']['objective'][:80]}")

            # Show epistemic handoff
            epistemic_state = goal_data.get("epistemic_state", {})
            if epistemic_state:
                print(f"\n📊 Epistemic State from {goal_data['ai_id']}:")
                for key, value in epistemic_state.items():
                    if isinstance(value, (int, float)):
                        print(f"   • {key.upper()}: {value:.2f}")

            print("\n💡 Next steps:")
            print("   1. Review original AI's epistemic state")
            print(f'   2. Run your own preflight: empirica preflight "<task>" --ai-id {ai_id}')
            print("   3. Compare your vectors with original AI's")

        return printed(result, args)

    except Exception as e:
        handle_cli_error(e, "Goal resume", getattr(args, "verbose", False))
        # Error handler already manages output, return None to avoid duplicate output
        return None


# ─── goals prune ───────────────────────────────────────────────────────────


def _resolve_project_id_for_prune(args, db) -> str | None:
    """Resolve project_id for prune scope. Order: --project-id flag → resolver
    via session → workspace.db active project."""
    pid = getattr(args, "project_id", None)
    if pid:
        return pid
    try:
        ctx = R.context()
        sid = ctx.get("empirica_session_id")
        if sid:
            session = db.get_session(sid)
            if session:
                return session.get("project_id")
    except Exception:
        pass
    return None


def _prune_by_status_planned(cursor, project_id: str, dry_run: bool) -> list[dict]:
    """Close all goals with status='planned' in the project. Goals that
    were planned but never activated are noise — collaboratively-defined
    futures that the team chose not to pursue."""
    # open-goal-ok: status literal, the pruning names the status it closes
    cursor.execute(
        "SELECT id, objective, created_timestamp FROM goals "
        "WHERE is_completed = 0 AND status = 'planned' AND project_id = ?",
        (project_id,),
    )
    rows = cursor.fetchall()
    pruned = []
    for goal_id, objective, _created in rows:
        pruned.append(
            {
                "id": goal_id,
                "objective": objective[:80],
                "mode": "by-status:planned",
                "reason": "Planned goal never activated — closed via goals-prune sweep",
            }
        )
        if not dry_run:
            cursor.execute(
                "UPDATE goals SET is_completed = 1, status = 'completed', completed_timestamp = ? WHERE id = ?",
                (time.time(), goal_id),
            )
    return pruned


def _prune_test_pollution(cursor, project_id: str, dry_run: bool) -> list[dict]:
    """Close goals that look like test-runner pollution.

    Patterns: objectives starting with 'Test '/'test '/'E2E test',
    objectives containing 'test issue'/'test goal', ai_id starting with
    'test-' or exactly 'test'. Conservative — only matches obvious
    test-runner patterns; legitimate goals about testing (e.g.
    'Test cockpit TUI buttons + keys end-to-end') stay open.
    """
    # Test pollution often has NULL project_id (test runner doesn't set it).
    # Match on the test-pattern AND (project matches OR project is NULL).
    # Patterns split into two families:
    #   prefix forms — 'Test ...', 'E2E test ...', 'Final test ...'
    #   suffix forms — '... test', 'No X test', 'Post-fix test', 'Invalid X test'
    # Suffix forms catch the throwaway names test runners and old
    # development phases leave behind.
    # ai_id lives on sessions, not goals — LEFT JOIN so test-pollution goals
    # with a NULL session_id still match on the objective patterns.
    # open-goal-ok: gardening finds test-pollution goals in any unfinished state
    cursor.execute(
        "SELECT g.id, g.objective, s.ai_id FROM goals g "
        "LEFT JOIN sessions s ON g.session_id = s.session_id "
        "WHERE g.is_completed = 0 "
        "AND (g.project_id = ? OR g.project_id IS NULL) "
        "AND ("
        "     g.objective LIKE 'Test %' OR g.objective LIKE 'test %' "
        "     OR g.objective LIKE 'E2E test%' "
        "     OR g.objective LIKE 'Final test%' "
        "     OR g.objective LIKE 'Post-fix test%' "
        "     OR g.objective LIKE 'Invalid % test%' "
        "     OR g.objective LIKE 'No % test%' "
        "     OR g.objective LIKE '% test goal%' "
        "     OR g.objective LIKE '% test issue%' "
        "     OR g.objective LIKE '%smoke test%' "
        "     OR s.ai_id LIKE 'test-%' OR s.ai_id = 'test'"
        ")",
        (project_id,),
    )
    rows = cursor.fetchall()
    pruned = []
    for goal_id, objective, ai_id in rows:
        # Exclude legitimate goals about testing — heuristic: real
        # objectives tend to be longer (≥80 chars). Pure test-runner
        # pollution like 'E2E test goal workflow' (22 chars) clears
        # the bar; 'Test cockpit TUI buttons + keys end-to-end...'
        # (200+ chars) doesn't.
        if len(objective or "") >= 80:
            continue
        pruned.append(
            {
                "id": goal_id,
                "objective": objective[:80],
                "mode": "test-pollution",
                "ai_id": ai_id or "(none)",
                "reason": "Test-runner pollution pattern (E2E/test-prefixed objective or test ai_id) — closed via goals-prune sweep",
            }
        )
        if not dry_run:
            cursor.execute(
                "UPDATE goals SET is_completed = 1, status = 'completed', completed_timestamp = ? WHERE id = ?",
                (time.time(), goal_id),
            )
    return pruned


def _prune_auto_stale(cursor, project_id: str, days: int, dry_run: bool) -> list[dict]:
    """Close in_progress goals older than N days with no activity.

    'Activity' here = created_timestamp (we don't track touch timestamps
    on goals directly). A goal that was created N+ days ago and never
    completed is effectively stale.
    """
    cutoff = time.time() - (days * 86400)
    # Match unscoped (NULL project_id) goals too — those accumulate from
    # one-off test runs and CLI invocations outside any project context,
    # and are exactly the noise this command exists to clean up.
    # open-goal-ok: status literal, the pruning names the status it closes
    cursor.execute(
        "SELECT id, objective, created_timestamp FROM goals "
        "WHERE is_completed = 0 AND status = 'in_progress' "
        "AND created_timestamp < ? "
        "AND (project_id = ? OR project_id IS NULL)",
        (cutoff, project_id),
    )
    rows = cursor.fetchall()
    pruned = []
    for goal_id, objective, created in rows:
        age_days = int((time.time() - float(created or 0)) / 86400)
        pruned.append(
            {
                "id": goal_id,
                "objective": objective[:80],
                "mode": f"auto-stale:{days}d",
                "age_days": age_days,
                "reason": f"No activity in {age_days} days (cutoff {days}d) — closed via goals-prune sweep",
            }
        )
        if not dry_run:
            cursor.execute(
                "UPDATE goals SET is_completed = 1, status = 'completed', completed_timestamp = ? WHERE id = ?",
                (time.time(), goal_id),
            )
    return pruned


def _prune_duplicates_via_qdrant(cursor, project_id: str, threshold: float, dry_run: bool) -> list[dict]:
    """Detect goals with similar objectives via Qdrant embedding similarity.

    For each open goal, find others above similarity threshold; keep the
    OLDEST (first-described) and propose closing the others. Conservative:
    only same-status goals are considered duplicates.
    """
    try:
        from empirica.core.qdrant.connection import _get_qdrant_client
    except Exception as e:
        return [{"mode": "duplicates", "error": f"Qdrant unavailable: {e}"}]

    client = _get_qdrant_client()
    if client is None:
        return [{"mode": "duplicates", "error": "Qdrant not running — start with empirica-server"}]

    # open-goal-ok: gardening duplicate detection across every unfinished goal
    cursor.execute(
        "SELECT id, objective, created_timestamp FROM goals "
        "WHERE is_completed = 0 AND project_id = ? "
        "ORDER BY created_timestamp ASC",
        (project_id,),
    )
    goals = list(cursor.fetchall())
    if len(goals) < 2:
        return []

    # Lazy embed via Qdrant collection if available; otherwise use a simple
    # token-overlap heuristic (Jaccard) as fallback. For v1 we use the
    # heuristic — Qdrant similarity here would require embedding queries
    # at runtime, which is heavier than the benefit.
    pruned: list[dict] = []
    seen_kept: list[tuple[str, set[str]]] = []
    for goal_id, objective, _ in goals:
        tokens = {t.lower() for t in (objective or "").split() if len(t) > 3}
        if not tokens:
            continue
        merged = False
        for kept_id, kept_tokens in seen_kept:
            if not kept_tokens:
                continue
            jaccard = len(tokens & kept_tokens) / max(1, len(tokens | kept_tokens))
            if jaccard >= threshold:
                pruned.append(
                    {
                        "id": goal_id,
                        "objective": objective[:80],
                        "mode": "duplicate",
                        "similar_to": kept_id,
                        "similarity": round(jaccard, 2),
                        "reason": f"Duplicate of {kept_id[:8]} (Jaccard {jaccard:.2f}) — closed via goals-prune sweep",
                    }
                )
                if not dry_run:
                    cursor.execute(
                        "UPDATE goals SET is_completed = 1, status = 'completed', completed_timestamp = ? WHERE id = ?",
                        (time.time(), goal_id),
                    )
                merged = True
                break
        if not merged:
            seen_kept.append((goal_id, tokens))
    return pruned


def _write_prune_receipt(pruned: list[dict], modes_run: list[str], dry_run: bool):
    """Write a transparent receipt of what got pruned to git notes."""
    try:
        receipt = {
            "event": "goals-prune",
            "modes": modes_run,
            "dry_run": dry_run,
            "pruned_count": len([p for p in pruned if "error" not in p]),
            "errors": [p for p in pruned if "error" in p],
            "timestamp": time.time(),
        }
        # stdin, like every other note writer: argv caps one string at 128 KB and
        # a receipt grows with the prune (6a53e8c53 converted the `add` writers;
        # the two `append` ones were missed and the commit claimed all of them).
        # Receipts go to their own ref: `breadcrumbs` is the session narrative
        # and pre-compact writes it with `add -f`, which REPLACES whatever was
        # appended there.
        subprocess.run(
            ["git", "notes", "--ref=empirica/receipts", "append", "-F", "-"],
            input=json.dumps(receipt),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except Exception:
        pass


def _restamp_pruned_goal_notes(conn, pruned: list[dict]) -> None:
    """Pruning closes goals in bulk with raw SQL; their notes learn it here (best-effort, one restamp each)."""
    from empirica.core.canonical.empirica_git.goal_note_state import restamp_goal_note

    for item in pruned:
        if "error" not in item and item.get("id"):
            restamp_goal_note(conn, item["id"], "pruned")


def handle_goals_prune_command(args):
    """Handle goals-prune command — bulk cleanup of stale/duplicate/planned goals.

    Three modes (combinable; first-match wins per goal):
      --by-status planned   Close all planned goals (never activated)
      --auto-stale [N]      Close in_progress goals older than N days (default 30)
      --duplicates [thresh] Close goals whose objective text is ≥ threshold
                            similar to another (Jaccard token overlap, default 0.7)

    Dry-run is the DEFAULT — pass --apply to actually mutate. Receipt
    written to git notes (breadcrumbs ref) for audit trail.
    """
    try:
        from empirica.data.session_database import SessionDatabase

        modes_run: list[str] = []
        if getattr(args, "test_pollution", False):
            modes_run.append("test-pollution")
        if getattr(args, "by_status_planned", False):
            modes_run.append("by-status:planned")
        if getattr(args, "auto_stale", None) is not None:
            modes_run.append(f"auto-stale:{args.auto_stale}d")
        if getattr(args, "duplicates", None) is not None:
            modes_run.append(f"duplicates:{args.duplicates}")

        if not modes_run:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "Specify at least one mode: --test-pollution, --by-status-planned, --auto-stale [N], --duplicates [thresh]",
                        "hint": "Quick start: `empirica goals-prune --test-pollution` (dry-run by default; pass --apply to mutate).",
                    }
                )
            )
            return 1

        # Default to dry-run unless --apply explicitly given.
        dry_run = not getattr(args, "apply", False)

        db = SessionDatabase()
        project_id = _resolve_project_id_for_prune(args, db)
        if not project_id:
            db.close()
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "Could not resolve project_id. Pass --project-id explicitly.",
                    }
                )
            )
            return 1

        cursor = db.conn.cursor()
        all_pruned: list[dict] = []

        if getattr(args, "test_pollution", False):
            all_pruned.extend(_prune_test_pollution(cursor, project_id, dry_run))
        if getattr(args, "by_status_planned", False):
            all_pruned.extend(_prune_by_status_planned(cursor, project_id, dry_run))
        if getattr(args, "auto_stale", None) is not None:
            all_pruned.extend(_prune_auto_stale(cursor, project_id, args.auto_stale, dry_run))
        if getattr(args, "duplicates", None) is not None:
            all_pruned.extend(
                _prune_duplicates_via_qdrant(
                    cursor,
                    project_id,
                    args.duplicates,
                    dry_run,
                )
            )

        if not dry_run:
            db.conn.commit()
            _restamp_pruned_goal_notes(db.conn, all_pruned)
        db.close()

        _write_prune_receipt(all_pruned, modes_run, dry_run)

        successful = [p for p in all_pruned if "error" not in p]
        errors = [p for p in all_pruned if "error" in p]

        result = {
            "ok": True,
            "dry_run": dry_run,
            "modes_run": modes_run,
            "project_id": project_id,
            "pruned_count": len(successful),
            "pruned": successful[:50],  # Cap output
            "errors": errors,
        }
        if len(successful) > 50:
            result["truncated_count"] = len(successful) - 50
        print(json.dumps(result, indent=2, default=str))
        return 0

    except Exception as e:
        handle_cli_error(e, "Goals prune", getattr(args, "verbose", False))
        return 1
