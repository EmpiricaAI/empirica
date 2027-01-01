"""PREFLIGHT phase — open the measurement window, retrieve patterns, surface
behavioral feedback from prior transactions."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from empirica.core.project_types import default_work_frame, project_file_labels
from empirica.utils.session_resolver import InstanceResolver as R

from ..cli_utils import handle_cli_error, parse_json_safely
from ..validation import PreflightInput, safe_validate
from ._workflow_shared import (
    _build_noetic_guidance,
    _build_voice_guidance,
    _extract_all_vectors,
    _get_db_for_session,
    _parse_workflow_input,
    _remap_trajectory_summary,
    _resolve_and_validate_session,
    open_falsifiers_block,
    register_window_falsifiers,
)

logger = logging.getLogger(__name__)


def _preflight_parse_and_validate(args):
    """Parse input and validate for PREFLIGHT. Returns dict with parsed fields.

    Returns:
        dict with keys: session_id, vectors, reasoning, task_context,
        work_context, work_type, domain, criticality, predicted_check_outcomes,
        output_format
    """
    import sys

    config_data, output_format = _parse_workflow_input(args, "PREFLIGHT")

    if config_data:
        validated, error = safe_validate(config_data, PreflightInput)
        if error:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": f"Invalid input: {error}",
                        "hint": "Required: session_id (str), vectors (dict with know, uncertainty)",
                    }
                )
            )
            sys.exit(1)
        session_id = validated.session_id
        vectors = validated.vectors
        reasoning = validated.reasoning or ""
        task_context = validated.task_context or ""
        work_context = getattr(validated, "work_context", None)
        work_type = getattr(validated, "work_type", None)
        domain = getattr(validated, "domain", None)
        criticality = getattr(validated, "criticality", None)
        predicted_check_outcomes = getattr(validated, "predicted_check_outcomes", None)
        voice = getattr(validated, "voice", None)
        retrospective_reason = getattr(validated, "retrospective_reason", None)
        claims = getattr(validated, "claims", None) or []
        falsifiers = getattr(validated, "falsifiers", None) or []
        engagement_id = getattr(validated, "engagement_id", None)
        goal_ids = getattr(validated, "goal_ids", None) or []
    else:
        session_id = args.session_id
        vectors = parse_json_safely(args.vectors) if isinstance(args.vectors, str) else args.vectors
        reasoning = args.reasoning
        task_context = getattr(args, "task_context", "") or ""
        work_context = None
        work_type = None
        domain = None
        criticality = None
        predicted_check_outcomes = None
        voice = getattr(args, "voice", None)
        retrospective_reason = getattr(args, "retrospective_reason", None)
        claims = []
        falsifiers = []
        engagement_id = None
        goal_ids = []

        if not session_id or not vectors:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "Legacy mode requires --session-id and --vectors flags",
                        "hint": "For AI-first mode, use: empirica preflight-submit config.json",
                    }
                )
            )
            sys.exit(1)

        legacy_data = {"session_id": session_id, "vectors": vectors, "reasoning": reasoning}
        validated, error = safe_validate(legacy_data, PreflightInput)
        if error:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": f"Invalid vectors: {error}",
                        "hint": "Vectors must include 'know' and 'uncertainty' (0.0-1.0)",
                    }
                )
            )
            sys.exit(1)
        vectors = validated.vectors

    session_id = _resolve_and_validate_session(session_id, "PREFLIGHT")
    vectors = _extract_all_vectors(vectors)

    return {
        "session_id": session_id,
        "vectors": vectors,
        "reasoning": reasoning,
        "task_context": task_context,
        "work_context": work_context,
        "work_type": work_type,
        "domain": domain,
        "criticality": criticality,
        "predicted_check_outcomes": predicted_check_outcomes,
        "voice": voice,
        "retrospective_reason": retrospective_reason,
        "claims": claims if isinstance(claims, list) else [],
        "falsifiers": falsifiers if isinstance(falsifiers, list) else [],
        "engagement_id": engagement_id,
        "goal_ids": goal_ids,
        "output_format": output_format,
    }


def _preflight_check_unclosed_transaction():
    """Check for unclosed transaction and return warning dict or None.

    Auto-closing would poison vector states (fabricated POSTFLIGHT vectors),
    so we warn but don't block.
    """

    try:
        existing_tx = R.transaction_read()
        if existing_tx and existing_tx.get("status") == "open":
            existing_tx_id = existing_tx.get("transaction_id", "unknown")
            # The pointer file is a cache of the reflexes table, and a stale
            # pre-compact snapshot restored into it made this warning report a
            # transaction as unclosed for 47 days when its POSTFLIGHT row had
            # existed for all of them. Ask the table; only warn when it agrees.
            from empirica.utils.session_resolver import transaction_open_in_db

            if transaction_open_in_db(existing_tx_id) is False:
                return None
            existing_tx_time = existing_tx.get("preflight_timestamp", 0)
            age_minutes = int((time.time() - existing_tx_time) / 60) if existing_tx_time else 0
            return {
                "previous_transaction_id": existing_tx_id[:12] + "...",
                "age_minutes": age_minutes,
                "message": "Previous transaction was not closed with POSTFLIGHT. Learning delta from that work is lost. Run POSTFLIGHT before PREFLIGHT to measure learning.",
                "impact": "Unmeasured work = epistemic dark matter. Calibration cannot improve without POSTFLIGHT.",
            }
    except Exception:
        pass  # Non-fatal — proceed with new transaction
    return None


def _preflight_check_session_exists(session_id):
    """Warn when the session this transaction attaches to has no row.

    Reported by cortex: a pointer file held a UUID with one dropped character.
    PREFLIGHT accepted the 35-char id and returned ok:true, the transaction opened
    against a session that did not exist, and the failure only surfaced at
    POSTFLIGHT — where the error truncated the id and pointed at the wrong
    component. The corruption entered here, silently.

    WARNS rather than blocks, deliberately. PREFLIGHT is hot-path: a validation
    regression that refuses legitimate work is worse than the bug it prevents.
    Note also that `session_id` is documented as a UUID but is not one in
    practice — `latest`, `investigation-cli-mapping` and a bare 8-char prefix are
    all live rows here, so validating the SHAPE would reject real sessions.
    Existence is the invariant; shape is not.
    """
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            cur = db.conn.cursor()
            cur.execute("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,))
            if cur.fetchone():
                return None

            # A local miss is two situations and only one is an error. If the
            # session is real and lives in ANOTHER registered practice, this
            # transaction would write into that practice's store from this
            # checkout — refuse (David, via mesh-support prop_337a3aqsffem7a7ozcbruc3vba;
            # it already happened and left an orphan row here, unknown 4ca7fcc7).
            # If it exists nowhere, warn exactly as before: that is a first
            # transaction on a session created outside the CLI.
            # Ownership is read from workspace.db `entity_registry`, NOT from the
            # projects-list manifest. The manifest is the more obvious choice and
            # it is wrong: a test suite can write into it, and on core it holds
            # zero projects and one leaked pytest tmp root. A registry a test can
            # write into is not a registry (mesh-support measured the same class
            # on their side). If this lookup ever moves, keep the source.
            #
            # And keep the integration test with it: this blanket except cannot be
            # verified by "it did not raise" — a swallowed NameError looks exactly
            # like a working channel. The test that fails when the call below is
            # replaced with `pass` is the control (mesh-support shipped that exact
            # bug four hours before reviewing this).
            try:
                from empirica.core.practice_ownership import find_owning_practice

                owner = find_owning_practice(session_id, exclude_db=getattr(db, "db_path", None))
            except Exception as exc:  # a diagnostic must never block PREFLIGHT
                logger.debug(f"owning-practice lookup skipped: {exc}")
                owner = None
            if owner:
                return {
                    "refuse": True,
                    "session_id": session_id,
                    "owning_practice": owner["name"],
                    "owning_project_id": owner["project_id"],
                    "owning_store": owner["db_path"],
                    "message": (
                        f"Session {session_id!r} belongs to the practice {owner['name']!r}, not to this "
                        "checkout. Opening it here would write that practice's transaction into this "
                        "store. Refused before any write."
                    ),
                    "fix": (
                        "Run this from that practice's checkout, or start a transaction for THIS practice "
                        "with `empirica session-create`."
                    ),
                }

            warning = {
                "session_id": session_id,
                "length": len(session_id or ""),
                "message": (
                    f"No session row for {session_id!r}. This transaction will open, but POSTFLIGHT "
                    "will fail its precondition check and the measurement window will be lost."
                ),
                "fix": "Run `empirica session-create`, or correct the id — see below if a near-match exists.",
            }
            from empirica.cli.command_handlers._workflow_postflight import _near_miss_session

            near = _near_miss_session(cur, session_id)
            if near:
                warning["near_miss"] = near
                warning["message"] += (
                    f" A stored session differs by one character: {near!r}. The row is almost "
                    "certainly fine and the POINTER is malformed — check .empirica/active_transaction_*.json."
                )
            return warning
        finally:
            db.close()
    except Exception:
        return None  # Never let a diagnostic block PREFLIGHT.


def _project_root_of(path: Path) -> Path | None:
    """The nearest ancestor of ``path`` that is a project: it holds ``.empirica/project.yaml``.

    ``project.yaml`` and not just a ``.empirica`` directory, because the user's home carries a
    ``.empirica`` of its own, and a working directory anywhere under it would otherwise "belong" to
    the home directory.
    """
    home = Path.home().resolve()
    for d in (path, *path.parents):
        if d.resolve() == home:
            return None
        if (d / ".empirica" / "project.yaml").is_file():
            return d
    return None


def _same_git_repo(a: Path, b: Path) -> bool:
    """Do two directories share one git repository (a main checkout and its linked worktrees)?

    Asked only when the project roots already differ, so the subprocess is off the common path. A
    linked worktree of a repo that tracks `.empirica/project.yaml` carries its own copy, and without
    this it reads as a different project from the store in the main checkout.
    """
    import subprocess

    def common_dir(d: Path) -> Path | None:
        try:
            out = subprocess.run(
                ["git", "-C", str(d), "rev-parse", "--git-common-dir"], capture_output=True, text=True, timeout=3
            ).stdout.strip()
        except Exception:
            return None
        return (d / out).resolve() if out else None

    ca, cb = common_dir(a), common_dir(b)
    return ca is not None and ca == cb


def _session_chose_store(store_root: Path) -> bool:
    """Did THIS claude session deliberately switch to ``store_root``?

    Two records, either counts: the marker `project-switch` writes and no hook ever rewrites, and the
    older `active_work` record with source `project-switch`, which post-compact and session-init
    overwrite (so a switch recorded only there decayed at the next compaction).
    """
    claude_session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not claude_session:
        return False
    home = Path.home() / ".empirica"
    for name, needs_source in (
        (f"deliberate_switch_{claude_session}.json", False),
        (f"active_work_{claude_session}.json", True),
    ):
        try:
            record = json.loads((home / name).read_text())
            if needs_source and record.get("source") != "project-switch":
                continue
            if Path(str(record.get("project_path", ""))).resolve() == store_root:
                return True
        except (OSError, ValueError, AttributeError, TypeError):
            continue
    return False


def _preflight_check_project_matches_cwd():
    """Refuse when the store this PREFLIGHT would write to is not the project the caller stands in.

    Every resolver routes by the instance pointer, not by the working directory. When two claudes
    share an instance id (2026-09-29 and 10-01: a claude in empirica-nle carrying the id `empirica`),
    the one that did not choose that pointer writes its transaction into the other's store, with
    nothing refusing it: the session it used existed there, so `_preflight_check_session_exists`
    had nothing to object to.

    Refuses only when both roots are known and differ. A working directory outside any project, or
    a match, never refuses. Two ways through, both deliberate: this claude SESSION switched on
    purpose (`project-switch --claude-session-id`, recorded in its own active_work record, so
    another session's switch does not count), or `EMPIRICA_ALLOW_PROJECT_MISMATCH=1`. An explicit
    `EMPIRICA_SESSION_DB` is also a stated choice of store, and is left alone.

    Never raises: a guard on the hot path must not become the outage.
    """
    if os.environ.get("EMPIRICA_ALLOW_PROJECT_MISMATCH") == "1" or os.environ.get("EMPIRICA_SESSION_DB"):
        return None
    try:
        from empirica.config.path_resolver import get_session_db_path

        store_root = get_session_db_path().resolve().parents[2]  # <root>/.empirica/sessions/sessions.db
        cwd_root = _project_root_of(Path.cwd().resolve())
        if cwd_root is None or cwd_root.resolve() == store_root:
            return None

        if _session_chose_store(store_root) or _same_git_repo(cwd_root, store_root):
            return None  # this session chose that store, or cwd is a worktree of the store's repo

        return {
            "refuse": True,
            "store_root": str(store_root),
            "cwd_project": str(cwd_root),
            "message": (
                f"This PREFLIGHT would write to {store_root.name!r} ({store_root}) but you are standing in "
                f"{cwd_root.name!r} ({cwd_root}). Instance routing, not your working directory, picked that "
                "store; the usual cause is a shell or pane that carries another practice's EMPIRICA_INSTANCE_ID. "
                "Refused before any write."
            ),
            "fix": (
                f"If you work in {cwd_root.name!r}: restart this claude from a shell without the wrong id "
                f"(`unset EMPIRICA_INSTANCE_ID; EMPIRICA_INSTANCE_ID={cwd_root.name} claude --continue`), or run "
                f'`empirica project-switch {cwd_root.name} --claude-session-id "$CLAUDE_CODE_SESSION_ID"`. '
                f"If you meant {store_root.name!r}: `empirica project-switch {store_root.name} --claude-session-id "
                '"$CLAUDE_CODE_SESSION_ID"` records that as deliberate, or set EMPIRICA_ALLOW_PROJECT_MISMATCH=1 '
                "for this command."
            ),
        }
    except Exception as exc:  # a guard must never block PREFLIGHT by failing
        # ...but a guard that fails every time must not look like a guard that passes every time:
        # the skip is returned, and the handler puts it in the PREFLIGHT response.
        logger.warning(f"project/cwd guard skipped: {exc}")
        return {"skipped": f"{type(exc).__name__}: {exc}"}


def _preflight_create_checkpoint(session_id, vectors, reasoning, transaction_id, task_context=None, goal_ids=None):
    """Create GitEnhancedReflexLogger checkpoint for PREFLIGHT.

    Writes to ALL 3 storage layers (SQLite + Git Notes + JSON).
    Returns checkpoint_id.

    ``task_context`` rides the metadata into ``reflexes.reflex_data`` — until
    2026-08-16 the practitioner's own statement of the work was never durably
    persisted anywhere (it flowed through the retrieval query + bus event and
    evaporated), so the post-compact EPISTEMIC FOCUS relevance query had no
    task statement to run against and degraded to recency+impact ranking.
    """
    from empirica.core.canonical.git_enhanced_reflex_logger import GitEnhancedReflexLogger

    logger_instance = GitEnhancedReflexLogger(
        session_id=session_id,
        enable_git_notes=True,  # Enable git notes for cross-AI features
    )

    metadata = {
        "reasoning": reasoning,
        "prompt": reasoning or "Preflight assessment",
        "transaction_id": transaction_id,
    }
    if task_context:
        metadata["task_context"] = task_context
    if goal_ids:
        metadata["goal_ids"] = list(goal_ids)  # the durable record of what the window worked on
    return logger_instance.add_checkpoint(
        phase="PREFLIGHT",
        vectors=vectors,
        metadata=metadata,
    )


def _project_type_of(project_path) -> str | None:
    """The top-level `type:` in the project's .empirica/project.yaml, or None (unclassified, no file, unreadable)."""
    return project_file_labels(project_path)[0]


def _project_domain_of(project_path) -> str | None:
    """The top-level `domain:` in the project's .empirica/project.yaml when it names a domain file, else None.

    Free text left from before the domain was a list (`ai/measurement`) names no file and is ignored here; `project-update` moves it to
    the project's tags."""
    value = project_file_labels(project_path)[1]
    if not value:
        return None
    from empirica.config.domain_registry import known_domain_names

    return value if value in known_domain_names(project_path) else None


def _default_work_frame_of(project_path) -> tuple[str, str]:
    """(domain, criticality) a transaction of this project starts from when it declares none.

    The domain is the project's own when it has one, else the project type's default. Criticality comes from the type."""
    type_domain, criticality = default_work_frame(_project_type_of(project_path))
    return _project_domain_of(project_path) or type_domain, criticality


def _preflight_resolve_goal_ids(goal_ids, session_id, db=None) -> list[str]:
    """The full ids of the goals PREFLIGHT names, in order and without repeats; ValueError for one that cannot be worked.

    Each must exist (a full id or unique prefix), be neither completed nor abandoned, and belong to the session's project. A
    planned goal is accepted and stays planned: binding it does not change its status (goals-activate does).
    """
    if not goal_ids:
        return []
    from empirica.cli.command_handlers.artifact_log_commands import _canonical_goal_id

    own = db is None
    if own:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
    try:
        cursor = db.conn.cursor()
        cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        project_id = (row[0] if row else None) or None
        resolved: list[str] = []
        for given in goal_ids:
            gid = _canonical_goal_id(given, db)
            cursor.execute("SELECT is_completed, status, project_id FROM goals WHERE id = ?", (gid,))
            is_completed, status, goal_project = cursor.fetchone()
            if is_completed or status == "completed":
                raise ValueError(f"goal {gid[:8]} is completed: reopen it (goals-reopen) to work on it again")
            if status == "abandoned":
                raise ValueError(f"goal {gid[:8]} is abandoned")
            if project_id and goal_project and goal_project != project_id:
                raise ValueError(f"goal {gid[:8]} belongs to another project ({goal_project[:8]})")
            if gid not in resolved:
                resolved.append(gid)
        return resolved
    finally:
        if own:
            db.close()


def _preflight_bind_goal_ids(parsed, session_id) -> dict | None:
    """Resolve ``parsed["goal_ids"]`` to full ids in place; a refusal dict when one cannot be worked here, else None."""
    if not parsed.get("goal_ids"):
        return None
    try:
        parsed["goal_ids"] = _preflight_resolve_goal_ids(parsed["goal_ids"], session_id)
    except ValueError as e:
        return {"refuse": True, "message": f"goal_ids: {e}"}
    return None


_GOAL_IDS_STORED = "_goal_ids_stored"  # set on ``parsed`` by enrichment: True, or the reason the ids did not land


def _attach_goal_ids(result: dict, parsed: dict) -> None:
    """Echo the full ids PREFLIGHT bound, only when the transaction file holds them.

    The Sentinel and the artifact resolver read goal_ids from the transaction file, so an echo after enrichment skipped
    (no file) or swallowed an error would tell the caller the goals are in play when nothing downstream can see them.
    Then the ids go under ``goal_ids_not_stored`` with the reason instead (1.16.3 sweep B5).
    """
    if not parsed.get("goal_ids"):
        return
    stored = parsed.get(_GOAL_IDS_STORED)
    if stored is True:
        result["goal_ids"] = parsed["goal_ids"]
        return
    result["goal_ids_not_stored"] = {
        "goal_ids": parsed["goal_ids"],
        "reason": stored or "transaction file enrichment did not run",
        "effect": "the Sentinel will not count these goals as in play; name them again at the next PREFLIGHT",
    }


def _preflight_enrich_transaction_file(resolved_project_path, parsed):
    """Inject work parameters and cascade profile into the transaction file. Non-fatal."""
    import json as _json

    work_context = parsed["work_context"]
    work_type = parsed["work_type"]
    domain = parsed["domain"]
    criticality = parsed["criticality"]
    predicted_check_outcomes = parsed["predicted_check_outcomes"]
    engagement_id = parsed.get("engagement_id")

    # What the transaction does not declare starts from its project: the project's domain, then its type's default
    # (empirica.core.project_types). Only a value that differs from the baseline is written, so a project whose type implies
    # default/medium and that names no domain behaves exactly as before.
    try:
        default_domain, default_criticality = _default_work_frame_of(resolved_project_path)
    except Exception:  # non-fatal by contract: enrichment is never a reason for PREFLIGHT to fail
        default_domain, default_criticality = "default", "medium"
    if not domain and default_domain != "default":
        domain = default_domain
    if not criticality and default_criticality != "medium":
        criticality = default_criticality

    if not (
        work_context
        or work_type
        or domain
        or criticality
        or engagement_id
        or parsed.get("task_context")
        or parsed.get("goal_ids")
    ):
        return

    try:
        suffix = R.instance_suffix()
        tx_file = Path(resolved_project_path) / ".empirica" / f"active_transaction{suffix}.json"
        if not tx_file.exists():
            logger.warning(f"Transaction file not found for enrichment: {tx_file}")
            parsed[_GOAL_IDS_STORED] = f"transaction file not found: {tx_file}"
            return

        with open(tx_file) as f:
            tx_d = _json.load(f)
        for key, val in [
            ("work_context", work_context),
            ("work_type", work_type),
            ("domain", domain),
            ("criticality", criticality),
            ("predicted_check_outcomes", predicted_check_outcomes),
            # The practitioner's statement of the work — makes the transaction
            # file self-describing (cockpit, post-compact continue prompt).
            ("task_context", parsed.get("task_context")),
            # Opaque engagement reference for the window: goals-create inherits
            # it when the goal carries none of its own, so one field at
            # PREFLIGHT replaces a separate stamping command that measurement
            # showed nobody runs. Core never interprets the id — engagement
            # semantics live in the workspace layer.
            ("engagement_id", engagement_id),
            # The goals this transaction works on (PREFLIGHT goal_ids): the Sentinel counts them as in play and an
            # artifact without its own goal attaches to the first one still open. goals.transaction_id is not
            # rewritten, so where each goal was created stays recorded (prop_bb7zspcksngi5ismdssij3uq2i).
            ("goal_ids", parsed.get("goal_ids")),
        ]:
            if val:
                tx_d[key] = val

        from empirica.config.threshold_loader import ThresholdLoader

        selected_profile = ThresholdLoader.select_profile_for_work(work_type=work_type, work_context=work_context)
        tx_d["cascade_profile"] = selected_profile
        with open(tx_file, "w") as f:
            _json.dump(tx_d, f, indent=2)
        parsed[_GOAL_IDS_STORED] = True
        logger.debug(f"Transaction enriched: work_type={work_type}, domain={domain}, criticality={criticality}")
        if selected_profile != "default":
            logger.info(
                f"Cascade profile: {selected_profile} (from work_type={work_type}, work_context={work_context})"
            )
    except Exception as e:
        logger.warning(f"Transaction enrichment failed: {e}")
        parsed[_GOAL_IDS_STORED] = f"transaction enrichment failed: {e}"


def _preflight_take_out_of_loop(resolved_project_path) -> list[dict]:
    """The changes discipline mode let run outside a transaction since the last one (core/sentinel_discipline.py's ledger).

    Taken, so the budget starts again, and written into this transaction's file as ``prior_untracked``: they are this
    transaction's work, made before it opened (goal 543fd1c6). Non-fatal: PREFLIGHT never fails over the ledger.
    """
    import json as _json

    try:
        from empirica.core import sentinel_discipline as sd

        entries = sd.ledger(R.instance_suffix(), resolved_project_path)
    except Exception:
        return []
    if not entries or not resolved_project_path:
        return entries  # reported, but kept until a transaction file can hold them
    try:
        tx_file = Path(resolved_project_path) / ".empirica" / f"active_transaction{R.instance_suffix()}.json"
        data = _json.loads(tx_file.read_text())
        data["prior_untracked"] = entries
        tmp = tx_file.with_suffix(".json.tmp")
        tmp.write_text(_json.dumps(data, indent=2))
        tmp.replace(tx_file)
    except Exception as e:
        logger.warning("prior_untracked not written to the transaction file, ledger kept: %s", e)
        return entries
    sd.take_ledger(
        R.instance_suffix(), resolved_project_path, count=len(entries)
    )  # only once they are in the transaction
    return entries


def _attach_prior_untracked(result: dict, resolved_project_path) -> None:
    """Report the out-of-loop changes PREFLIGHT took, so the practitioner declares them."""
    prior_untracked = _preflight_take_out_of_loop(resolved_project_path)
    if prior_untracked:
        result["prior_untracked"] = {
            "count": len(prior_untracked),
            "acts": prior_untracked,
            "note": (
                "Changes made outside a transaction under the Sentinel's discipline mode, before this PREFLIGHT. "
                "They are this transaction's work: name them in your reasoning or claims. The budget starts again."
            ),
        }


def _preflight_promote_pending_calibration(resolved_project_path):
    """Apply a calibration override that was queued (deferred-to-boundary) while a
    prior transaction was open. Called at PREFLIGHT — the transaction boundary.
    Best-effort: never blocks PREFLIGHT (a bad/missing pending file is a no-op)."""
    try:
        from empirica.core import calibration_config as cc

        promoted = cc.promote_pending(resolved_project_path)
        if promoted:
            logger.info("PREFLIGHT: promoted deferred calibration override %s", promoted)
    except Exception as e:
        logger.debug("calibration pending-promote skipped: %s", e)


def _transaction_file_visible(project_path, transaction_id) -> bool:
    """Is this transaction findable the way the Sentinel finds it?

    The firewall does not read one known filename — it globs
    ``active_transaction*.json`` and ranks candidates, because the instance
    suffix rotates. So the honest check is "does any of those files carry my
    transaction_id", not "does the file I expected to write exist".
    """
    try:
        empirica_dir = Path(project_path) / ".empirica"
        for tx_file in empirica_dir.glob("active_transaction*.json"):
            try:
                with open(tx_file) as f:
                    if json.load(f).get("transaction_id") == transaction_id:
                        return True
            except Exception:
                continue
    except Exception:
        return False
    return False


class TransactionFileNotWritten(Exception):
    """The active_transaction file — the Sentinel firewall's ONLY input — was not written.

    Raised rather than returned so the caller cannot mistake it for an ordinary
    "no path resolved" and continue reporting success.
    """


def _preflight_write_transaction_file(session_id, transaction_id, parsed):
    """Persist active transaction file and enrich with work parameters.

    Includes session_id and project_path so operations work regardless of CWD.
    Returns resolved_project_path.

    Raises:
        TransactionFileNotWritten: when no project_path can be resolved. This
            used to `return None` behind a `logger.warning`, which is invisible
            in normal CLI output — so PREFLIGHT printed ``ok: true`` with a
            transaction_id while the firewall's only input did not exist.
    """

    from empirica.utils.session_resolver import get_claude_session_id, update_active_context

    context = R.context()
    # The context knows the conversation only through a terminal. With none (headless, a container, CI) Claude Code still names
    # it in the environment, and SessionStart filed the practice under that name; without this the Sentinel saw no transaction.
    claude_session_id = context.get("claude_session_id") or get_claude_session_id()
    resolved_project_path = context.get("project_path") or R.project_path(claude_session_id)
    if not resolved_project_path:
        raise TransactionFileNotWritten(
            "cannot determine project_path (no claude_session_id in context and no registered "
            "active work) — nowhere to write active_transaction.json"
        )

    # Defer-to-boundary: promote any calibration override queued while a PRIOR
    # transaction was open (the extension's Sentinel-tuning pane queues rather
    # than applying mid-work). This PREFLIGHT is that boundary — apply it now so
    # the new transaction runs under the promoted config. Best-effort.
    _preflight_promote_pending_calibration(resolved_project_path)

    R.transaction_write(
        transaction_id=transaction_id,
        session_id=session_id,
        preflight_timestamp=time.time(),
        status="open",
        project_path=resolved_project_path,
        claude_session_id=claude_session_id,
    )

    # Verify through the surface the CONSUMER reads, not the producer's receipt.
    # `transaction_write` returns None and swallows its own IO errors, so a
    # successful call is not evidence that a file exists. The Sentinel resolves
    # by scanning `active_transaction*.json` for this transaction, so that is
    # what gets checked here — a write that landed under an unexpected instance
    # suffix still satisfies the firewall and must not be reported as a failure.
    if not _transaction_file_visible(resolved_project_path, transaction_id):
        raise TransactionFileNotWritten(
            f"transaction_write reported no error but no active_transaction*.json under "
            f"{resolved_project_path}/.empirica carries transaction_id={transaction_id}"
        )

    _preflight_enrich_transaction_file(resolved_project_path, parsed)

    # CRITICAL: Update active context with the session_id used by PREFLIGHT
    # This ensures sentinel reads the SAME session_id that PREFLIGHT wrote to
    if claude_session_id:
        update_active_context(
            claude_session_id=claude_session_id, empirica_session_id=session_id, project_path=resolved_project_path
        )

    # AUTONOMY CALIBRATION: Calculate avg_turns from past transactions
    # and inject into the new transaction for Sentinel nudge thresholds
    _preflight_inject_avg_turns(session_id, resolved_project_path)

    return resolved_project_path


def _preflight_inject_avg_turns(session_id, resolved_project_path):
    """Calculate avg_turns from past transactions and inject into transaction file."""
    import json as _json
    from pathlib import Path

    from empirica.data.session_database import SessionDatabase

    try:
        avg_db = SessionDatabase()
        avg_cursor = avg_db.conn.cursor()
        # Query past POSTFLIGHT reflex_data for tool_call_count
        # The practice's last 20, not only this session's (1.19, b7b089cf). The newest 60 POSTFLIGHT rows come off an index
        # (migration 088) before any JSON is read: sorting every POSTFLIGHT the practice ever wrote, blob and all, cost
        # 47 ms per PREFLIGHT on core's store and grew with history (1.19 pre-publish sweep, f88852d2).
        row = avg_cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        project_id = row[0] if row else None
        scope, key = ("project_id", project_id) if project_id else ("session_id", session_id)
        avg_cursor.execute(
            f"""
            SELECT json_extract(reflex_data, '$.tool_call_count')
            FROM reflexes
            WHERE rowid IN (
                SELECT rowid FROM reflexes WHERE {scope} = ? AND phase = 'POSTFLIGHT'
                ORDER BY timestamp DESC LIMIT 60
            )
              AND json_extract(reflex_data, '$.tool_call_count') IS NOT NULL
            ORDER BY timestamp DESC
            LIMIT 20
        """,
            (key,),
        )
        past_counts = [row[0] for row in avg_cursor.fetchall() if row[0] and row[0] > 0]
        avg_db.close()

        if past_counts:
            avg_turns = int(sum(past_counts) / len(past_counts))
        else:
            avg_turns = 0  # No history yet — nudge disabled until first complete cycle

        # Update the transaction file with avg_turns
        tx_data = R.transaction_read()
        if tx_data:
            tx_data["avg_turns"] = avg_turns
            suffix = R.instance_suffix()
            tx_path = Path(resolved_project_path) / ".empirica" / f"active_transaction{suffix}.json"
            if tx_path.exists():
                import tempfile as _tempfile

                fd, tmp = _tempfile.mkstemp(dir=str(tx_path.parent))
                with os.fdopen(fd, "w") as tf:
                    _json.dump(tx_data, tf, indent=2)
                os.replace(tmp, str(tx_path))
    except Exception as e_avg:
        logger.debug(f"Avg turns calculation failed (non-fatal): {e_avg}")


def _preflight_publish_bus_event(session_id, transaction_id, vectors, task_context, work_type, work_context):
    """Wire persistent observers and publish PREFLIGHT event on the epistemic bus.

    This enables cross-instance event subscription via SQLite + Qdrant.
    """
    try:
        from empirica.core.bus_persistence import wire_persistent_observers
        from empirica.core.epistemic_bus import (
            EpistemicEvent,
            EventTypes,
            get_global_bus,
        )

        wire_persistent_observers(session_id=session_id)
        bus = get_global_bus()
        bus.publish(
            EpistemicEvent(
                event_type=EventTypes.PREFLIGHT_COMPLETE,
                agent_id="claude-code",
                session_id=session_id,
                data={
                    "transaction_id": transaction_id,
                    "vectors": vectors,
                    "task_context": task_context,
                    "work_type": work_type,
                    "work_context": work_context,
                },
            )
        )
    except Exception as e:
        logger.debug(f"Bus publish (PREFLIGHT) failed (non-fatal): {e}")


def _preflight_load_calibration(db, session_id):
    """Load Bayesian calibration adjustments and project_id from DB.

    Returns dict with keys: calibration_adjustments, calibration_report,
    ai_id, project_id.
    """
    calibration_adjustments = {}
    calibration_report = None
    ai_id = "unknown"

    # BAYESIAN CALIBRATION: Load calibration adjustments based on historical performance
    # This informs the AI about its known biases from past sessions
    try:
        from empirica.core.bayesian_beliefs import BayesianBeliefManager

        # Get AI ID from session
        cursor = db.conn.cursor()
        cursor.execute("SELECT ai_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        ai_id = row[0] if row else "unknown"

        if ai_id != "unknown":
            belief_manager = BayesianBeliefManager(db)
            calibration_adjustments = belief_manager.get_calibration_adjustments(ai_id)
            calibration_report = belief_manager.get_calibration_report(ai_id)

            if calibration_adjustments:
                logger.debug(f"Loaded calibration adjustments for {len(calibration_adjustments)} vectors")
    except Exception as e:
        logger.debug(f"Calibration loading failed (non-fatal): {e}")

    # Get project_id for pattern retrieval
    project_id = None
    try:
        cursor = db.conn.cursor()
        cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        project_id = row[0] if row else None
    except Exception:
        pass

    return {
        "calibration_adjustments": calibration_adjustments,
        "calibration_report": calibration_report,
        "ai_id": ai_id,
        "project_id": project_id,
    }


def _feedback_extract_retrospective(cursor, session_id):
    """Extract behavioral feedback from last POSTFLIGHT retrospective.

    Returns (feedback_dict, pf_meta) or (None, None) if no retrospective found.
    """
    # The previous transaction may have closed in an earlier session (a compaction starts a new one): the latest POSTFLIGHT
    # by this AI in this practice, not only this session's, so its feedback and gate survive a compaction (1.19, b7b089cf).
    # The newest row is picked from the covering (session_id, phase, timestamp) index before its JSON is read (migration
    # 088). `+phase` keeps the planner off idx_reflexes_phase, which sorted every POSTFLIGHT in the store: 13 ms to 0.7 ms
    # on core's store, same row (1.19 pre-publish sweep, f88852d2).
    # This conversation's sessions when it records one: another pane with the same ai_id has its own (6e15d0d4); a
    # compaction keeps the conversation id, so carry-over still works. Only where the column exists (stores before 1.17.23).
    cols = {r[1] for r in cursor.execute("PRAGMA table_info(sessions)").fetchall()}
    same_conversation = (
        "AND (s1.practitioner_id IS NULL OR s2.practitioner_id = s1.practitioner_id)"
        if "practitioner_id" in cols
        else ""
    )
    cursor.execute(
        f"""
        SELECT reflex_data FROM reflexes WHERE rowid = (
            SELECT rowid FROM reflexes
            WHERE +phase = 'POSTFLIGHT' AND session_id IN (
                SELECT ?
                UNION
                SELECT s2.session_id FROM sessions s1
                JOIN sessions s2 ON s2.ai_id = s1.ai_id AND s2.project_id = s1.project_id
                    {same_conversation}
                WHERE s1.session_id = ? AND s1.project_id IS NOT NULL
            )
            ORDER BY timestamp DESC LIMIT 1
        )
    """,
        (session_id, session_id),
    )
    pf_row = cursor.fetchone()
    if not (pf_row and pf_row[0]):
        return None, None

    pf_meta = json.loads(pf_row[0]) if isinstance(pf_row[0], str) else pf_row[0]
    retro = pf_meta.get("retrospective", {})
    feedback = {}

    artifact_counts = retro.get("artifact_counts", {})
    missing = [k for k, v in artifact_counts.items() if v == 0] if artifact_counts else []
    if missing:
        feedback["artifact_gaps"] = missing

    if retro.get("breadth_note"):
        feedback["breadth_warning"] = retro["breadth_note"]
    if retro.get("edge_density_note"):
        feedback["edge_density_warning"] = retro["edge_density_note"]
    if retro.get("sources_discipline_note"):
        feedback["sources_discipline_warning"] = retro["sources_discipline_note"]
    if retro.get("commit_warning"):
        feedback["commit_discipline"] = retro["commit_warning"]
    if retro.get("stale_artifacts_note"):
        feedback["stale_artifacts_warning"] = retro["stale_artifacts_note"]

    cs = pf_meta.get("context_shifts")
    if cs and cs.get("unsolicited_prompts", 0) > 0:
        feedback["context_shifts"] = (
            f"{cs['unsolicited_prompts']} unsolicited context shift(s) in previous transaction."
        )

    return feedback, pf_meta


def _feedback_collect_suggestions(cursor, session_id, project_id, retro_meta):
    """Collect actionable suggestions from behavioral gaps. Returns list of strings."""
    if not retro_meta:
        return []

    retro = retro_meta.get("retrospective", {})
    artifact_counts = retro.get("artifact_counts", {})
    missing = [k for k, v in artifact_counts.items() if v == 0] if artifact_counts else []

    suggestions = []
    if missing and len(missing) >= 4:
        suggestions.append("Load /epistemic-transaction for artifact discipline guidance")
    if retro.get("commit_warning"):
        suggestions.append("Commit per task — don't batch to end")

    try:
        # Scoped to unknowns under ACTIVE goals (project-wide), not a bare
        # session count. The earlier form counted every open unknown in the
        # session — on a long-lived session that number never changes and the
        # identical line repeats verbatim every PREFLIGHT until it reads as
        # furniture. Scoping to in_progress goals + naming ids makes it both
        # actionable and self-clearing (resolve them, or the goal closes).
        cursor.execute(
            """
            SELECT u.id, u.unknown FROM project_unknowns u
            JOIN goals g ON u.goal_id = g.id
            WHERE u.is_resolved = 0
              AND g.status = 'in_progress'
              AND g.session_id IN (
                SELECT session_id FROM sessions WHERE project_id = (
                  SELECT project_id FROM sessions WHERE session_id = ?
                )
              )
            ORDER BY u.created_timestamp
        """,
            (session_id,),
        )
        rows = cursor.fetchall()
        if len(rows) >= 3:
            sample = "; ".join(f"{r[0][:8]} '{(r[1] or '')[:50]}'" for r in rows[:3])
            suggestions.append(
                f"{len(rows)} open unknowns under active goals (e.g. {sample}) — "
                "resolve what this work answers, or they resurface at POSTFLIGHT"
            )
    except Exception:
        pass

    try:
        if project_id:
            cursor.execute(
                """
                SELECT COUNT(*) FROM goals
                WHERE session_id IN (SELECT session_id FROM sessions WHERE project_id = ?)
                AND status = 'in_progress'
            """,
                (project_id,),
            )
            active_goals = cursor.fetchone()[0]
            if active_goals == 0:
                suggestions.append("No active goals — run: empirica goals-create --objective '...'")
    except Exception:
        pass

    return suggestions


def _feedback_compute_calibration_trend(cursor, ai_id, project_id):
    """Compute calibration trend from recent grounded verifications.

    Returns trend string ('improving', 'widening', 'stable') or None.
    """
    if not project_id:
        return None
    try:
        # grounded_verifications has no project_id column — join through sessions.
        cursor.execute(
            """
            SELECT gv.overall_calibration_score
            FROM grounded_verifications gv
            JOIN sessions s ON gv.session_id = s.session_id
            WHERE gv.ai_id = ? AND s.project_id = ?
            AND gv.overall_calibration_score IS NOT NULL
            AND gv.overall_calibration_score > 0
            ORDER BY gv.created_at DESC LIMIT 10
        """,
            (ai_id, project_id),
        )
        recent_scores = [r[0] for r in cursor.fetchall()]
        if len(recent_scores) < 3:
            return None
        mid = len(recent_scores) // 2
        recent_half = sum(recent_scores[:mid]) / mid
        older_half = sum(recent_scores[mid:]) / (len(recent_scores) - mid)
        if recent_half < older_half * 0.85:
            return "improving"
        elif recent_half > older_half * 1.15:
            return "widening"
        return "stable"
    except Exception:
        return None


# Work types where zero artifacts is expected, not a discipline gap. `release`
# is a scripted mechanical pipeline (all evidence is excluded from its
# calibration anyway). Extend deliberately.
_RETROSPECTIVE_GATE_EXEMPT_WORK_TYPES = frozenset({"release"})


def _feedback_count_untriaged_notes(cursor, session_id, pf_meta):
    """Count untriaged scratchpad notes for the previous transaction.

    Scoped to pf_meta's transaction_id (the transaction that just POSTFLIGHTed)
    when available, else the session. Tolerates the notes table not existing on
    older DBs. Returns 0 on any error.
    """
    try:
        prev_tx = (pf_meta or {}).get("transaction_id")
        if prev_tx:
            row = cursor.execute(  # a transaction id is unique: its notes, in whichever session they were written
                "SELECT COUNT(*) FROM notes WHERE transaction_id = ? AND triaged = 0",
                (prev_tx,),
            ).fetchone()
        else:
            row = cursor.execute(
                "SELECT COUNT(*) FROM notes WHERE session_id = ? AND triaged = 0",
                (session_id,),
            ).fetchone()
        return row[0] if row else 0
    except Exception:
        return 0


def _feedback_compute_retrospective_gate(pf_meta, retrospective_reason, untriaged_note_count=0):
    """The retrospective soft-gate (Piece 2, Part C).

    A breather between transactions. Fires at PREFLIGHT ONLY on the narrow,
    high-signal pattern: the previous transaction made substantive praxic tool
    calls but logged ZERO epistemic artifacts, on a non-mechanical work_type.
    That combination means real work happened with nothing recorded — invisible
    to grounded calibration.

    Note-aware: scratchpad notes-to-self earn partial credit (intent WAS
    captured, just not yet structured). With notes present the gate softens to
    "promote your notes"; with 0 artifacts AND 0 notes it is the strongest
    "logged literally nothing" signal.

    Deliberately NOT generic PREFLIGHT nagging (a prior decision rejected that):
    the trigger is specific, it is SOFT (a response field, never a hard block),
    it is env-toggleable (EMPIRICA_RETROSPECTIVE_GATE=false), and it is cleared
    either by logging the missed artifacts or by passing `retrospective_reason`
    in this PREFLIGHT to acknowledge.

    Returns a gate dict, or None when it should not fire.
    """
    if os.environ.get("EMPIRICA_RETROSPECTIVE_GATE", "true").lower() != "true":
        return None
    if not pf_meta:
        return None

    work_type = pf_meta.get("work_type")
    # Unknown work_type can't be judged; exempt mechanical pipelines.
    if not work_type or work_type in _RETROSPECTIVE_GATE_EXEMPT_WORK_TYPES:
        return None

    phase_tool_counts = pf_meta.get("phase_tool_counts") or {}
    praxic_calls = phase_tool_counts.get("praxic_tool_calls", 0) or 0

    retro = pf_meta.get("retrospective") or {}
    counts = retro.get("artifact_counts") or {}
    artifact_total = sum(v for v in counts.values() if isinstance(v, (int, float)))

    # The high-signal pattern: real praxic activity, nothing logged.
    if praxic_calls <= 0 or artifact_total > 0:
        return None

    note_count = untriaged_note_count or 0
    gate = {
        "trigger": (
            f"Previous transaction made {praxic_calls} praxic tool call(s) "
            f"(work_type={work_type}) but logged 0 epistemic artifacts. "
            "Substantive work with no findings/decisions/dead-ends/mistakes is "
            "invisible to grounded calibration."
        ),
        "soft": True,
        # Notes earn partial credit: 0 artifacts + 0 notes is the strongest
        # "logged literally nothing" signal; notes mean intent was captured.
        "severity": "strong" if note_count == 0 else "soft",
        "untriaged_note_count": note_count,
        "env_toggle": "Set EMPIRICA_RETROSPECTIVE_GATE=false to disable.",
    }
    if retrospective_reason:
        gate["acknowledged"] = True
        gate["retrospective_reason"] = retrospective_reason
        gate["breather"] = "Acknowledged — proceeding. Reason recorded."
    elif note_count > 0:
        gate["acknowledged"] = False
        gate["breather"] = (
            f"You left {note_count} untriaged note(s)-to-self last transaction "
            "but logged 0 structured artifacts. Promote the keepers to "
            "findings/decisions/goals (then `empirica note --clear`), or pass "
            "retrospective_reason to acknowledge."
        )
    else:
        gate["acknowledged"] = False
        gate["breather"] = (
            "Take a breather before continuing: log what the last transaction "
            "learned — a finding, decision, dead-end, or mistake (empirica "
            "finding-log / decision-log / deadend-log / mistake-log); they "
            "attach to the prior transaction. If there was genuinely nothing "
            "to record, pass retrospective_reason in this PREFLIGHT to "
            "acknowledge and clear."
        )
    return gate


def _preflight_collect_behavioral_feedback(db, session_id, ai_id, project_id, retrospective_reason=None):
    """Pull discipline observations from last POSTFLIGHT.

    Vectors are beliefs about epistemic state -- deterministic services inform
    work discipline, not vector adjustments. The feedback drives work decisions
    (more noetic? another transaction? better artifact discipline?) not scores.

    Returns feedback dict or None.
    """

    calibration_feedback_enabled = os.environ.get("EMPIRICA_CALIBRATION_FEEDBACK", "true").lower() == "true"

    previous_transaction_feedback = None
    try:
        if not (calibration_feedback_enabled and ai_id and ai_id != "unknown"):
            return None

        cursor = db.conn.cursor()

        # 1. Extract retrospective from last POSTFLIGHT
        feedback, pf_meta = _feedback_extract_retrospective(cursor, session_id)
        if feedback is not None:
            previous_transaction_feedback = feedback

            # 2. Collect suggestions
            suggestions = _feedback_collect_suggestions(cursor, session_id, project_id, pf_meta)
            if suggestions:
                previous_transaction_feedback["suggestions"] = suggestions

        # 3. Calibration trend
        trend = _feedback_compute_calibration_trend(cursor, ai_id, project_id)
        if trend:
            if previous_transaction_feedback is None:
                previous_transaction_feedback = {}
            previous_transaction_feedback["calibration_trend"] = trend

        # 4. Retrospective soft-gate — breather on real-work-zero-artifacts.
        #    Note-aware: count the prior transaction's untriaged notes (partial
        #    credit — intent captured even if not yet structured).
        note_count = _feedback_count_untriaged_notes(cursor, session_id, pf_meta)
        gate = _feedback_compute_retrospective_gate(pf_meta, retrospective_reason, untriaged_note_count=note_count)
        if gate:
            if previous_transaction_feedback is None:
                previous_transaction_feedback = {}
            previous_transaction_feedback["retrospective_gate"] = gate

        if previous_transaction_feedback:
            previous_transaction_feedback["note"] = (
                "Behavioral feedback from last transaction. Address through work "
                "discipline (more noetic work, better artifact logging, commit cadence) "
                "— not by adjusting vector values."
            )
            logger.debug(
                f"Previous transaction feedback: gaps={previous_transaction_feedback.get('artifact_gaps', [])}, "
                f"trend={previous_transaction_feedback.get('calibration_trend', 'N/A')}"
            )
    except Exception as e:
        logger.debug(f"Previous transaction feedback lookup failed (non-fatal): {e}")

    return previous_transaction_feedback


def _preflight_get_last_session_ts(db, project_id, session_id):
    """Get the last session timestamp for adaptive pattern retrieval depth."""
    try:
        cursor = db.conn.cursor()
        # sessions has no updated_at column; start_time is the ISO-8601 row time.
        cursor.execute(
            """
            SELECT MAX(start_time) FROM sessions
            WHERE project_id = ? AND session_id != ?
        """,
            (project_id, session_id),
        )
        row = cursor.fetchone()
        if row and row[0]:
            from empirica.utils.session_times import parse_session_time

            parsed = parse_session_time(row[0])  # zoned text, naive text (read as UTC) or an epoch
            return parsed.timestamp() if parsed is not None else None
    except Exception:
        pass
    return None


def _preflight_persist_pattern_count(patterns, resolved_project_path):
    """Persist pattern count + injection measure-view in the transaction file.

    The pattern count is context evidence. The ``injection_budget`` (the 6-field
    measure-view carried on ``patterns["_context_budget"]``) is persisted so the
    daemon (GET /profile/status) and ``empirica status`` can surface it — it's the
    extension panel's only served source (prop_o4g6sag). Absent when nothing was
    injected AND no cap is configured. Non-fatal; active_transaction is
    workflow-owned (single-writer), so this field survives the sentinel's reads.
    """
    if not (patterns and resolved_project_path):
        return
    try:
        import json as _pjson
        from pathlib import Path

        pattern_count = sum(len(v) for k, v in patterns.items() if isinstance(v, list) and k != "time_gap")
        suffix = R.instance_suffix()
        tx_file = Path(resolved_project_path) / ".empirica" / f"active_transaction{suffix}.json"
        if tx_file.exists():
            with open(tx_file) as f:
                tx_d = _pjson.load(f)
            tx_d["preflight_pattern_count"] = pattern_count
            budget = patterns.get("_context_budget")
            if isinstance(budget, dict):
                tx_d["injection_budget"] = budget
            with open(tx_file, "w") as f:
                _pjson.dump(tx_d, f, indent=2)
    except Exception:
        pass


def _preflight_retrieve_patterns(
    db, session_id, project_id, task_context, reasoning, vectors, resolved_project_path, transaction_id=None
):
    """Load relevant patterns based on task_context or reasoning.

    Arms the AI with lessons, dead_ends, and findings BEFORE starting work.
    Returns patterns dict or None.
    """
    search_context = task_context or reasoning
    if not (search_context and project_id):
        return None

    try:
        from empirica.core.qdrant.pattern_retrieval import retrieve_task_patterns

        last_session_ts = _preflight_get_last_session_ts(db, project_id, session_id)

        patterns = retrieve_task_patterns(
            project_id,
            search_context,
            last_session_timestamp=last_session_ts,
            include_eidetic=True,
            include_episodic=True,
            include_related_docs=True,
            include_goals=True,
            include_assumptions=True,
            include_decisions=True,
            vectors=vectors,
        )
        # `retrieved_from` is metadata (always truthy — GH #406's scope label),
        # so it must not satisfy the "did retrieval find anything" test, or every
        # empty retrieval renders as a block.
        if patterns and any(v for k, v in patterns.items() if k not in ("time_gap", "retrieved_from")):
            time_gap = patterns.get("time_gap", {})
            gap_note = time_gap.get("note", "") if time_gap else ""
            logger.debug(
                f"Retrieved patterns ({gap_note}): {len(patterns.get('lessons', []))} lessons, "
                f"{len(patterns.get('dead_ends', []))} dead_ends, "
                f"{len(patterns.get('prior_mistakes', []))} mistakes, "
                f"{len(patterns.get('relevant_findings', []))} findings, "
                f"{len(patterns.get('eidetic_facts', []))} eidetic, "
                f"{len(patterns.get('episodic_narratives', []))} episodic, "
                f"{len(patterns.get('related_docs', []))} docs, "
                f"{len(patterns.get('related_goals', []))} goals, "
                f"{len(patterns.get('unverified_assumptions', []))} assumptions, "
                f"{len(patterns.get('prior_decisions', []))} decisions"
            )

        _preflight_persist_pattern_count(patterns, resolved_project_path)

        # The other half of the prevention pipeline: each surfaced anti-pattern
        # becomes an `exposed` prevention_event the POSTFLIGHT oracle can advance.
        # In EXP-SHADOW control-arm mode the rows are recorded shadow=true and
        # the anti-pattern classes are STRIPPED before they reach the AI — the
        # experiment withholds warnings, never knowledge. Fail-open — measurement
        # must never break PREFLIGHT.
        try:
            from empirica.core.prevention.wiring import (
                emit_preflight_exposures,
                shadow_mode_active,
                suppress_exposure_classes,
            )

            emit_preflight_exposures(db, session_id, transaction_id, patterns)
            if shadow_mode_active():
                patterns = suppress_exposure_classes(patterns)
        except Exception as e:
            logger.debug(f"prevention exposure emission failed (non-fatal): {e}")

        return patterns
    except Exception as e:
        # RETRIEVAL BROKE. Do not return None — None is what an EMPTY graph
        # returns, and collapsing the two lets a practice run with no retrieval
        # at all and never learn it. Raising the reason to the caller is what
        # makes `unavailable` distinguishable from `nothing to report`.
        logger.debug(f"Pattern retrieval failed (optional): {e}")
        return {"__retrieval_error__": f"{type(e).__name__}: {e}"}


def _patterns_block(patterns) -> dict:
    """ALWAYS a dict with an explicit `state`. Never None.

    `patterns: null` meant three different things — retrieval raised, no
    project/context to search on, or the graph genuinely had nothing — and a
    practice could therefore run with **no retrieval at all and never learn it**.
    The broken state and the healthy-but-empty state rendered identically, and
    the broken one looked like the healthy one.

    Unlike the write-side defects fixed this week, this one leaves NO RESIDUE:
    nothing accumulates, so nothing can be enumerated afterwards to discover it
    happened. A whole session of ungrounded work is indistinguishable from a
    session that was correctly told the graph was empty.

    Same shape already shipped three times here — sync's replication verdict,
    doctor's SKIP-not-PASS, the compliance gate naming its failing tests: emit
    the key always, carry an explicit state, and say WHY when degraded.

    States:
      ok          — retrieval ran and returned content
      empty       — retrieval ran and the graph had nothing for this context
      unavailable — retrieval could not run; `reason` says what failed
    """
    if (
        isinstance(patterns, dict)
        and patterns.get("not_searched")
        and not any(patterns.get(k) for k in ("lessons", "dead_ends", "prior_mistakes", "relevant_findings"))
    ):
        patterns = {"__retrieval_error__": patterns["not_searched"]}
    if isinstance(patterns, dict) and patterns.get("__retrieval_error__"):
        return {
            "state": "unavailable",
            "reason": patterns["__retrieval_error__"],
            "impact": (
                "PREFLIGHT surfaced NO prior findings, dead-ends, mistakes or lessons — "
                "not because none exist, but because retrieval failed. Treat this transaction "
                "as ungrounded in the practice's history and re-run once the embedding "
                "backend is reachable (check EMPIRICA_QDRANT_URL)."
            ),
        }

    if patterns is None:
        # No project_id or no search context — retrieval was never attempted.
        # Distinct from both `empty` (it ran, found nothing) and `unavailable`
        # (it ran and broke), because the remedy is different: supply context.
        return {
            "state": "not_attempted",
            "reason": "no project_id or no task_context/reasoning to search on",
        }

    substantive = {k: v for k, v in patterns.items() if k not in ("time_gap", "retrieved_from", "_context_budget")}
    if not any(substantive.values()):
        return {"state": "empty", **patterns}

    return {"state": "ok", **patterns}


def _preflight_build_result(
    session_id,
    transaction_id,
    calibration_adjustments,
    calibration_report,
    previous_transaction_feedback,
    patterns,
    unclosed_transaction_warning,
    work_type=None,
    voice=None,
    session_warning=None,
):
    """Assemble the final PREFLIGHT result dict."""
    result: dict = {
        "ok": True,
        "session_id": session_id,
        "transaction_id": transaction_id,
        "learning_trajectory": {
            "typical_deltas": calibration_adjustments if calibration_adjustments else None,
            "total_observations": calibration_report.get("total_evidence", 0) if calibration_report else 0,
            "summary": _remap_trajectory_summary(calibration_report.get("calibration_summary"))
            if calibration_report
            else None,
            "note": "INFORMATIONAL: How your vectors typically change (PREFLIGHT->POSTFLIGHT deltas). NOT accuracy corrections.",
        }
        if calibration_adjustments or calibration_report
        else None,
        "previous_transaction_feedback": previous_transaction_feedback,
        "patterns": _patterns_block(patterns),
        "unclosed_transaction_warning": unclosed_transaction_warning,
    }
    # Surfaced, not merely computed. A warning built and dropped is the defect
    # this repo keeps producing — the claims adjudication warning had exactly
    # that shape, carefully constructed and unreachable.
    if session_warning:
        result["session_warning"] = session_warning
    noetic_guidance = _build_noetic_guidance(work_type)
    if noetic_guidance is not None:
        result["noetic_guidance"] = noetic_guidance
    voice_guidance = _build_voice_guidance(work_type, voice)
    if voice_guidance is not None:
        result["voice_guidance"] = voice_guidance
    return result


def _preflight_declare_claims(session_id, transaction_id, claims):
    """Record claims declared at PREFLIGHT — the GROUNDED-AT-OPEN path.

    Noetic work is ungated, so grounding routinely happens BEFORE the measurement
    window opens: read the files, then PREFLIGHT. That ordering is correct, and
    until now it had no way to be stated — the practitioner either submitted an
    empty CHECK (ceremony) or skipped CHECK and had praxic denied.

    Declaring claims here makes the skip a POSITIVE recorded act. It also cannot
    be faked by asserting confidence: what gets filed is the claim and HOW it was
    grounded, so an all-`assumed` declaration is visibly not certification and the
    Sentinel does not accept it.

    Fail-soft — this must never be able to block opening a transaction.
    """
    if not claims:
        return None
    try:
        from empirica.core import claims as _claims

        db = _get_db_for_session(session_id)
        try:
            stored, skipped = _claims.declare_reporting(
                db, session_id=session_id, transaction_id=transaction_id, claims=claims
            )
        finally:
            db.close()
        summary = _claims.summarize_for_check(stored, skipped=skipped, submitted=len(claims))
        if summary:
            certified = [c for c in stored if _claims.certifies(c)]
            summary["certifies_transaction"] = bool(certified)
            if certified:
                summary["note_skip"] = "Grounded at open — praxic may proceed without a separate CHECK."
            elif stored:
                summary["note_skip"] = (
                    "No claim certifies: retrieved and assumed never do, and a `ran` claim needs "
                    "a scope and a count. Name them, or submit a CHECK."
                )
            # Nothing stored: `skipped_note` already says why, and the weak-grounding reason would name the wrong cause.
        return summary
    except Exception as e:
        logger.debug(f"PREFLIGHT claim declaration skipped: {e}")
        return None


def _preflight_create_snapshot(session_id, vectors, reasoning, checkpoint_id, transaction_id):
    """Capture PREFLIGHT vectors as an epistemic snapshot. Mirrors _check_create_snapshot.

    Added 2026-07-31. CHECK and POSTFLIGHT have written snapshots for a long time
    and PREFLIGHT never did, so `cascade_phase` carried only those two and the
    **PREFLIGHT→CHECK gap could not be measured** — the join returns zero pairs.

    That gap is the whole subject of the CHECK-ceremony problem, so its absence
    meant the one number that would tell us whether any intervention worked was
    the one number we did not have. Instrument first.

    Fail-soft and non-fatal: a measurement surface must never be able to block the
    transaction it measures.
    """
    try:
        from empirica.data.epistemic_snapshot import ContextSummary
        from empirica.data.snapshot_provider import EpistemicSnapshotProvider

        provider = EpistemicSnapshotProvider()
        context_summary = ContextSummary(
            semantic={"phase": "PREFLIGHT"},  # the old "confidence" was 1 - uncertainty, not a measurement
            narrative=reasoning or "PREFLIGHT: transaction opened",
            evidence_refs=[checkpoint_id] if checkpoint_id else [],
        )
        snapshot = provider.create_snapshot_from_session(
            session_id=session_id,
            context_summary=context_summary,
            cascade_phase="PREFLIGHT",
            domain_vectors={"transaction_id": transaction_id} if transaction_id else None,
        )
        snapshot.vectors = vectors
        provider.save_snapshot(snapshot)
        logger.debug(f"Created PREFLIGHT epistemic snapshot {snapshot.snapshot_id} for session {session_id}")
        return snapshot.snapshot_id
    except Exception as e:
        logger.debug(f"PREFLIGHT epistemic snapshot creation skipped: {e}")
        return None


def handle_preflight_submit_command(args):
    """Handle preflight-submit command - AI-first with config file support"""
    try:
        import time
        import uuid

        # Stage 0: --schema prints the accepted payload shape and exits. This
        # flag did not exist until a peer probed for it (autonomy,
        # prop_764q2pdzgzfo5hzn4v6xxopywm) — the payload contract was only
        # discoverable by reading PreflightInput's source.
        if getattr(args, "schema", False):
            from empirica.cli.validation import PreflightInput

            print(json.dumps(PreflightInput.model_json_schema(), indent=2))
            return 0

        # Stage 1: Parse input, validate, resolve session
        parsed = _preflight_parse_and_validate(args)
        session_id = parsed["session_id"]
        from ._workflow_shared import correct_session_binding

        correct_session_binding(session_id)  # a shared practice's stale binding names the clone's copy (c4714d29)
        vectors = parsed["vectors"]
        reasoning = parsed["reasoning"]
        task_context = parsed["task_context"]
        output_format = parsed["output_format"]

        # Stage 2: Check for unclosed transaction — warn but don't block
        unclosed_transaction_warning = _preflight_check_unclosed_transaction()

        # Stage 2b: Does the session this transaction attaches to actually exist?
        # A session owned by ANOTHER registered practice is refused here, before
        # any write; everything else stays a warning.
        session_warning = _preflight_check_session_exists(session_id)

        # Stage 2c: is the store this would write to the project the caller stands in? A claude that
        # inherited another practice's instance id would otherwise open its window in that practice.
        project_mismatch = _preflight_check_project_matches_cwd()
        # Stage 2d: the goals this transaction says it works on must be open goals of this project, refused before
        # anything is written: a typo would otherwise bind nothing and the window would look goaled.
        goal_refusal = _preflight_bind_goal_ids(parsed, session_id)
        refusal = next(
            (w for w in (session_warning, project_mismatch, goal_refusal) if w and w.get("refuse")),
            None,
        )
        if refusal:
            print(json.dumps({"ok": False, "error": refusal["message"], **refusal}, indent=2))
            return 1

        # Stage 3: Create checkpoint and transaction
        try:
            transaction_id = str(uuid.uuid4())

            # Stage 3a: Write checkpoint to 3-layer storage
            checkpoint_id = _preflight_create_checkpoint(
                session_id,
                vectors,
                reasoning,
                transaction_id,
                task_context=task_context,
                goal_ids=parsed.get("goal_ids"),
            )

            # Stage 3a-bis: Epistemic snapshot for PREFLIGHT.
            #
            # CHECK and POSTFLIGHT have written snapshots for a long time;
            # PREFLIGHT never did, so `epistemic_snapshots.cascade_phase` held only
            # those two phases and the **PREFLIGHT→CHECK gap was unmeasurable** —
            # a join for it returns zero pairs. That is the gap at the centre of
            # the CHECK-ceremony problem (a peer measured 47% of 728 CHECKs
            # arriving within 30s of their PREFLIGHT, and could only do so from a
            # different table). Instrument before intervening: without the opening
            # timestamp there is no way to tell whether any fix worked.
            _preflight_create_snapshot(session_id, vectors, reasoning, checkpoint_id, transaction_id)

            # Stage 3a-ter: GROUNDED AT OPEN. Claims declared here mean the
            # investigation happened BEFORE the window opened — which is normal
            # and correct, since noetic work is ungated and reading the files
            # first is the natural order. Declaring them certifies the
            # transaction, and the Sentinel lets praxic proceed without a
            # separate CHECK.
            #
            # This is the fix for the ceremony problem's second mechanism:
            # skipping CHECK used to read as OMITTING a step (laziness) while
            # submitting an empty one felt like DOING the process. Now skipping
            # is a positive, recorded act with content — and it cannot be faked
            # by asserting confidence, because what you file is what you rely on
            # and how you know it.
            preflight_claims = _preflight_declare_claims(session_id, transaction_id, parsed.get("claims"))

            # Falsifiers: surface the ones still open BEFORE registering new ones,
            # so the list is what earlier transactions committed to, then record
            # this window's (FALSIFIER_SPEC Phase 1).
            open_falsifiers = open_falsifiers_block(session_id)
            preflight_falsifiers = register_window_falsifiers(
                session_id, transaction_id, "preflight", parsed.get("falsifiers")
            )

            # Stage 3b: Persist transaction file.
            #
            # This was `except Exception -> logger.debug(...non-fatal...)`, and it
            # is the opposite of non-fatal: this file is the ONLY input the
            # Sentinel firewall reads. When the write failed, PREFLIGHT still
            # printed ok:true with a transaction_id and a full patterns payload,
            # while the gate stayed pinned to whatever stale transaction the file
            # held — then denied every praxic call with "Epistemic loop closed.
            # Run new PREFLIGHT", i.e. blamed the practitioner for not doing the
            # thing they had just done. Observed: transaction fb91ce0b existed
            # only in sessions.db-wal, with no active_transaction*.json anywhere.
            #
            # Still non-blocking — the DB transaction is real and callers without
            # a firewall (CI, the API) must not be broken by a missing hook file.
            # But it is now IMPOSSIBLE for it to fail invisibly: the failure rides
            # out on the response as `firewall_warning`.
            resolved_project_path = None
            transaction_file_error = None
            try:
                resolved_project_path = _preflight_write_transaction_file(session_id, transaction_id, parsed)
            except Exception as e:
                transaction_file_error = f"{type(e).__name__}: {e}"
                logger.warning("Active transaction file NOT written: %s", transaction_file_error)

            # Stage 5: Create DB transaction record
            db = _get_db_for_session(session_id)
            cascade_id = str(uuid.uuid4())
            now = time.time()

            # work_type rides the row (migration 069): it is validated and in-hand
            # right here, and this INSERT is the only moment it touches the store —
            # the transaction file that also carries it is overwritten per-transaction.
            db.conn.execute(
                """
                INSERT INTO cascades
                (cascade_id, session_id, task, started_at, work_type)
                VALUES (?, ?, ?, ?, ?)
            """,
                (cascade_id, session_id, "PREFLIGHT assessment", now, parsed.get("work_type")),
            )

            db.conn.commit()

            # Stage 6: Publish bus event
            _preflight_publish_bus_event(
                session_id, transaction_id, vectors, task_context, parsed["work_type"], parsed["work_context"]
            )

            # Stage 7: Load calibration and project metadata
            cal = _preflight_load_calibration(db, session_id)

            # Stage 8: Collect behavioral feedback from last transaction
            previous_transaction_feedback = _preflight_collect_behavioral_feedback(
                db,
                session_id,
                cal["ai_id"],
                cal["project_id"],
                retrospective_reason=parsed.get("retrospective_reason"),
            )

            # Stage 9: Retrieve patterns for task context — TIMED, because this
            # is the stage that runs after the transaction row has committed.
            # A win32 install measured MCP preflight timing out at 120s while
            # the row was already open, and nothing in the response could say
            # where the time went — the reporter explicitly declined to guess a
            # number, and so had to eliminate causes one external probe at a
            # time. The timing turns any affected box into the instrument.
            _retrieval_started = time.time()
            patterns = _preflight_retrieve_patterns(
                db,
                session_id,
                cal["project_id"],
                task_context,
                reasoning,
                vectors,
                resolved_project_path,
                transaction_id=transaction_id,
            )
            _retrieval_seconds = round(time.time() - _retrieval_started, 2)

            db.close()

            # Stage 10: Build result
            result = _preflight_build_result(
                session_id,
                transaction_id,
                cal["calibration_adjustments"],
                cal["calibration_report"],
                previous_transaction_feedback,
                patterns,
                unclosed_transaction_warning,
                work_type=parsed.get("work_type"),
                voice=parsed.get("voice"),
                session_warning=session_warning,
            )

            if project_mismatch and project_mismatch.get("skipped"):
                result["project_guard_skipped"] = project_mismatch["skipped"]

            # Echo the grounded-at-open declaration so the practitioner sees
            # immediately whether they may proceed straight to praxic, or whether
            # what they filed was too weak to certify. Attached here rather than
            # threaded through the builder's ten parameters.
            if preflight_claims:
                result["claims"] = preflight_claims
            _attach_prior_untracked(result, resolved_project_path)
            if open_falsifiers:
                result["open_falsifiers"] = open_falsifiers
            if preflight_falsifiers:
                result["falsifiers"] = preflight_falsifiers
            _attach_goal_ids(result, parsed)

            # Emitted only when the tail is SLOW: at normal speed (<5s) the field
            # is noise, and at 60-120s it is the diagnostic — the transaction is
            # already committed by then, so a caller-side timeout misreports
            # success as failure and this number is what says so.
            if _retrieval_seconds >= 5.0:
                result["timings"] = {
                    "pattern_retrieval_s": _retrieval_seconds,
                    "note": (
                        "pattern retrieval dominated this PREFLIGHT; the transaction was "
                        "committed before it began. If a caller (e.g. MCP) timed out, the "
                        "transaction is still open — check `empirica status` before resubmitting. "
                        "A stall here usually means the vector store or embeddings endpoint is "
                        "slow or unreachable from this host."
                    ),
                }

            # The firewall's only input did not land. Say so ON THE RESPONSE —
            # a warning that exists solely in a debug log is the same silence
            # with extra steps, and this one strands the practitioner in a deny
            # whose stated remedy is the command that just "succeeded".
            if transaction_file_error:
                result["firewall_warning"] = {
                    "transaction_file_written": False,
                    "error": transaction_file_error,
                    "impact": (
                        "The Sentinel resolves the active transaction from "
                        ".empirica/active_transaction*.json, not from the database. "
                        "This transaction is open in the DB but INVISIBLE to the firewall, "
                        "so praxic tool calls will be denied with 'Epistemic loop closed'."
                    ),
                    "recovery": (
                        "Re-run PREFLIGHT from the project root. If it recurs, the transaction "
                        "is still valid — pause the gate (empirica off) rather than "
                        "abandoning the measurement window."
                    ),
                }

            # NOTE: Statusline cache was removed (2026-02-06). Statusline reads directly from DB.
        except Exception as e:
            logger.error(f"Failed to save preflight assessment: {e}")
            result = {
                "ok": False,
                "session_id": session_id,
                "message": f"Failed to save PREFLIGHT assessment: {e!s}",
                "vectors_submitted": 0,
                "persisted": False,
                "error": str(e),
            }

        # Format output (AI-first = JSON by default)
        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            # Human-readable output (legacy)
            if result["ok"]:
                print("✅ PREFLIGHT assessment submitted successfully")
                print(f"   Session: {session_id[:8]}...")
                print(f"   Vectors: {len(vectors)} submitted")
                print("   Storage: Database + Git Notes")
                if reasoning:
                    print(f"   Reasoning: {reasoning[:80]}...")
            else:
                print(f"❌ {result.get('message', 'Failed to submit PREFLIGHT assessment')}")

        # Printed above; the exit code says whether it was accepted.
        return 0 if result.get("ok") else 1

    except Exception as e:
        handle_cli_error(e, "Preflight submit", getattr(args, "verbose", False))
