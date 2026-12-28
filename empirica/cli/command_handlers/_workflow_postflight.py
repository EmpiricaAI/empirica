"""POSTFLIGHT phase — close the measurement window, compute deltas, run the
storage pipeline (Qdrant + breadcrumbs + Cortex + global learnings + snapshots),
run grounded verification, evaluate goal criteria, run compliance loop."""

from __future__ import annotations

import json
import logging
import os
import pickle
import sys
import time
from pathlib import Path
from typing import Any

from empirica.core.project_types import calibration_domain, project_file_labels
from empirica.utils.session_resolver import InstanceResolver as R

from ..cli_utils import handle_cli_error, parse_json_safely
from ._workflow_shared import (
    _build_retrospective,
    _extract_all_vectors,
    _get_db_for_session,
    _numeric,
    _parse_workflow_input,
    _resolve_and_validate_session,
    _soft_run,
)

logger = logging.getLogger(__name__)

#: The only top-level keys `postflight-submit` accepts. Anything else is refused before anything is recorded (GH #409). Callers that
#: build a payload, and text that teaches one, are tested against this set so the two cannot drift apart unseen.
POSTFLIGHT_TOP_LEVEL_KEYS = frozenset(
    {
        "source_exemptions",
        "session_id",
        "vectors",
        "reasoning",
        "grounded_vectors",
        "grounded_rationale",
        "coverage",
        "claims",
        "falsifiers",
        "preflight_session_id",
        "work_type",
        "output",
    }
)


def _pipeline_embed_grounded_calibration(
    session_id,
    vectors,
    grounded_verification,
    project_id,
    ai_id,
    goal_id,
    now,
):
    """Stage 1: Grounded calibration embedding to Qdrant."""
    import uuid as uuid_mod

    try:
        if not grounded_verification or grounded_verification.get("evidence_count", 0) <= 0:
            return
        from empirica.core.qdrant.vector_store import (
            _check_qdrant_available,
            embed_calibration_trajectory,
            embed_grounded_verification,
        )

        if not _check_qdrant_available():
            return

        grounded_vectors = {}
        for v_name, gap in grounded_verification.get("gaps", {}).items():
            grounded_vectors[v_name] = round(vectors.get(v_name, 0.5) - gap, 4)

        embed_grounded_verification(
            project_id=project_id,
            verification_id=str(uuid_mod.uuid4()),
            session_id=session_id,
            ai_id=ai_id,
            self_assessed=vectors,
            grounded_vectors=grounded_vectors,
            calibration_gaps=grounded_verification.get("gaps", {}),
            grounded_coverage=grounded_verification.get("grounded_coverage", 0),
            calibration_score=_summary_score(grounded_verification),
            evidence_count=grounded_verification.get("evidence_count", 0),
            sources=grounded_verification.get("sources", []),
            goal_id=goal_id,
            timestamp=now,
        )
        embed_calibration_trajectory(
            project_id=project_id,
            session_id=session_id,
            ai_id=ai_id,
            self_assessed=vectors,
            grounded_vectors=grounded_vectors,
            calibration_gaps=grounded_verification.get("gaps", {}),
            goal_id=goal_id,
            timestamp=now,
        )
        logger.debug(f"Embedded grounded calibration for {session_id[:8]}")
    except Exception as e:
        logger.debug(f"Grounded calibration embedding skipped: {e}")


def _summary_score(grounded_verification: dict | None) -> float:
    """The calibration score a grounded-verification summary carries. The summary keeps it as _internal_calibration_score
    and has no top-level calibration_score, so these readers always read 0 (0f68032f #4/#21). Deliberately not added to the
    summary: _pipeline_cortex_cache_feedback gates its HTTP call on that key, and it stays off until a consumer exists."""
    gv = grounded_verification or {}
    return float(gv.get("calibration_score", gv.get("_internal_calibration_score", 0)) or 0)


def _pipeline_cortex_cache_feedback(session_id, vectors, grounded_verification):
    """Stage 2: Cortex cache feedback for low-calibration sessions."""

    try:
        if not grounded_verification or grounded_verification.get("calibration_score", 1.0) >= 0.3:
            return
        import urllib.request

        # Opt-in on purpose, not an oversight: do not switch this to the credentials URL. POST /postflight runs Cortex's
        # prediction engine and stores suggestions for the user; cortex measured (2026-11-07) that nothing consumes them yet,
        # that the engine reads vectors, not calibration_score, so this filter skews it on the wrong quantity, and that
        # repeated predictions overwrote dismissed suggestions. Reopen when a consumer surfaces suggestions, and then send
        # every POSTFLIGHT, not only the poorly calibrated ones.
        cortex_url = os.environ.get("EMPIRICA_CORTEX_URL", "http://localhost:8420")
        payload = json.dumps(
            {
                "session_id": session_id,
                "calibration_score": grounded_verification.get("calibration_score"),
                "grounded_coverage": grounded_verification.get("grounded_coverage"),
                "evidence_count": grounded_verification.get("evidence_count"),
                "vectors": vectors,
                "gaps": grounded_verification.get("gaps", {}),
                "sources": grounded_verification.get("sources", []),
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}  # no key: core carries none (goal 739e47b2)
        req = urllib.request.Request(f"{cortex_url}/postflight", data=payload, headers=headers, method="POST")
        urllib.request.urlopen(req, timeout=1.0)
        logger.debug("Wrote verified predictions to Cortex cache")
    except Exception as e:
        # Best-effort: no cortex on localhost is the normal state. Debug-level like the sibling stages, so a persistent failure
        # (a wrong EMPIRICA_CORTEX_URL) is at least findable with --verbose.
        logger.debug(f"Cortex cache feedback skipped: {e}")


def _pipeline_trajectory_storage(session_id, project_id):
    """Stage 3: Epistemic trajectory storage."""
    try:
        db = _get_db_for_session(session_id)
        from empirica.core.epistemic_trajectory import store_trajectory

        store_trajectory(project_id, session_id, db)
        db.close()
    except Exception as e:
        logger.debug(f"Trajectory storage skipped: {e}")


def _build_episodic_narrative(reasoning, deltas, grounded_verification):
    """Build narrative string for episodic memory: the reasoning, without calibration numbers (see below)."""
    narrative = reasoning or f"Session completed with learning delta: {deltas}"

    # No calibration score or per-vector gaps: episodic memory is retrieved back to the AI (project-search), and the
    # Goodhart rule keeps both from it, as the AI-facing POSTFLIGHT copy does. This enrichment never ran while the
    # summary had no gaps; once it had them (1.17.9) it would have leaked them (second review pass).
    return narrative


def _pipeline_episodic_memory(
    session_id,
    vectors,
    deltas,
    reasoning,
    grounded_verification,
    project_id,
    ai_id,
    goal_id,
    now,
):
    """Stage 4: Episodic memory embedding."""
    import uuid as uuid_mod

    try:
        db = _get_db_for_session(session_id)
        from empirica.core.qdrant.vector_store import embed_episodic

        try:
            findings = db.get_project_findings(project_id, limit=5)
        except Exception:
            findings = []

        outcome = (
            "success"
            if deltas.get("know", 0) > 0.1
            else ("partial" if deltas.get("completion", 0) > 0 else "abandoned")
        )
        narrative = _build_episodic_narrative(reasoning, deltas, grounded_verification)

        embed_episodic(
            project_id=project_id,
            episode_id=str(uuid_mod.uuid4()),
            narrative=narrative,
            episode_type="session_arc",
            session_id=session_id,
            ai_id=ai_id,
            goal_id=goal_id,
            learning_delta=deltas,
            outcome=outcome,
            key_moments=[f.get("finding", "")[:100] for f in findings[:3]] if findings else [],
            tags=[ai_id],
            timestamp=now,
        )
        db.close()
    except Exception as e:
        logger.debug(f"Episodic memory skipped: {e}")


def _pipeline_auto_embed_memories(session_id, project_id):
    """Stage 5: Auto-embed findings/unknowns to Qdrant."""
    try:
        from empirica.core.qdrant.vector_store import _check_qdrant_available, init_collections, upsert_memory

        db = _get_db_for_session(session_id)
        if not _check_qdrant_available():
            db.close()
            return

        init_collections(project_id)
        try:
            sf = db.get_project_findings(project_id, limit=10)
            su = db.get_project_unknowns(project_id, resolved=False, limit=10)
        except Exception:
            sf, su = [], []

        mem_items = []
        for f in sf:
            fid = f.get("finding_id") or str(f.get("id", ""))
            if fid:
                mem_items.append(
                    {
                        "id": fid,
                        "text": f.get("finding", ""),
                        "type": "finding",
                        "session_id": f.get("session_id", session_id),
                        "goal_id": f.get("goal_id"),
                        "timestamp": f.get("created_timestamp"),
                    }
                )
        for u in su:
            uid = u.get("unknown_id") or str(u.get("id", ""))
            if uid:
                mem_items.append(
                    {
                        "id": uid,
                        "text": u.get("unknown", ""),
                        "type": "unknown",
                        "session_id": u.get("session_id", session_id),
                        "goal_id": u.get("goal_id"),
                        "timestamp": u.get("created_timestamp"),
                        "is_resolved": u.get("is_resolved", False),
                    }
                )
        if mem_items:
            upsert_memory(project_id, mem_items)
            logger.debug(f"Auto-embedded {len(mem_items)} memory items")
        db.close()
    except Exception as e:
        logger.debug(f"Memory sync skipped: {e}")


def _pipeline_workspace_index_sync(session_id, project_id):
    """Stage 6: Workspace index sync."""
    try:
        from empirica.core.qdrant.connection import _check_qdrant_available as _ws_check
        from empirica.utils.session_resolver import InstanceResolver as _R

        _ws_tx = _R.transaction_read()
        _ws_tx_id = _ws_tx.get("transaction_id") if _ws_tx else None
        if _ws_check() and _ws_tx_id:
            from empirica.core.qdrant.workspace_index import sync_transaction_to_index

            sync_transaction_to_index(project_id=project_id, session_id=session_id, transaction_id=_ws_tx_id)
    except Exception as e:
        logger.debug(f"Workspace index sync skipped: {e}")


def _pipeline_graph_notes_export(session_id, project_id) -> dict | None:
    """Stage: links, falsifiers and lessons into the git notes, incremental and bounded (goal 966808c0, David 2026-11-12).
    The rebuild reads them back; without this they lived in SQLite only."""
    try:
        from empirica.core.canonical.empirica_git.goal_note_state import _project_root
        from empirica.core.canonical.empirica_git.graph_note_export import export_graph_notes

        db = _get_db_for_session(session_id)
        try:
            root = _project_root(db.conn)
            if not root:  # a database outside any project: never write into the working directory's repository
                return None
            return export_graph_notes(db.conn, root)
        finally:
            db.close()
    except Exception as e:
        logger.debug(f"Graph notes export skipped: {e}")
        return None


def _pipeline_decay_and_global_sync(session_id, project_id):
    """Stage 7: Decay triggers + global sync."""
    try:
        from empirica.core.qdrant.vector_store import (
            _check_qdrant_available,
            apply_staleness_signal,
            auto_sync_session_to_global,
            update_assumption_urgency,
        )

        if not _check_qdrant_available():
            return
        try:
            auto_sync_session_to_global(project_id, session_id)
        except Exception:
            pass
        try:
            # Lessons federate on the AUTHORED sharing policy, not on impact —
            # the finding sync above is impact-gated because impact is the right
            # question about an observation, while sharing is a decision the
            # practitioner already made. Until this ran, global_learnings held
            # 954 findings and zero lessons: the one type defined to cross the
            # practice boundary was the one type that never did.
            from empirica.core.qdrant.global_sync import sync_lessons_to_global

            _lesson_sync = sync_lessons_to_global(project_id)
            if _lesson_sync.get("failed") or _lesson_sync.get("skipped_reason"):
                logger.debug(f"lesson global-sync: {_lesson_sync}")
        except Exception:
            pass
        try:
            apply_staleness_signal(project_id)
        except Exception:
            pass
        try:
            update_assumption_urgency(project_id)
        except Exception:
            pass
    except Exception:
        pass


def _pipeline_epistemic_snapshot(
    session_id,
    vectors,
    deltas,
    reasoning,
    checkpoint_id,
):
    """Stage 8: Epistemic snapshot creation."""
    try:
        from empirica.data.epistemic_snapshot import ContextSummary
        from empirica.data.snapshot_provider import EpistemicSnapshotProvider

        db = _get_db_for_session(session_id)
        session = db.get_session(session_id)
        if session:
            provider = EpistemicSnapshotProvider()
            context_summary = ContextSummary(
                semantic={"phase": "POSTFLIGHT"},  # the old "confidence" was 1 - uncertainty, not a measurement
                narrative=reasoning or "Session completed",
                evidence_refs=[checkpoint_id] if checkpoint_id else [],
            )
            snapshot = provider.create_snapshot_from_session(
                session_id=session_id,
                context_summary=context_summary,
                cascade_phase="POSTFLIGHT",
                domain_vectors={"deltas": deltas} if deltas else None,
            )
            snapshot.vectors = vectors
            snapshot.delta = deltas
            provider.save_snapshot(snapshot)
            logger.debug(f"Created epistemic snapshot for {session_id[:8]}")
        db.close()
    except Exception as e:
        logger.debug(f"Snapshot creation skipped: {e}")


def _postflight_goal_for_session(db, session_id: str) -> str | None:
    """A goal bound to the transaction of this session's LATEST POSTFLIGHT, an open one first; None when that row has no
    transaction (skipping it bound an older transaction's goal: 1.17.9 sweep)."""
    try:
        row = db.conn.execute(
            "SELECT transaction_id FROM reflexes WHERE session_id = ? AND phase = 'POSTFLIGHT' ORDER BY timestamp DESC LIMIT 1",
            (session_id,),
        ).fetchone()
        if not row or not row[0]:
            return None
        goal = db.conn.execute(
            "SELECT id FROM goals WHERE transaction_id = ? ORDER BY COALESCE(is_completed, 0) ASC, created_timestamp DESC LIMIT 1",
            (row[0],),
        ).fetchone()
        return goal[0] if goal else None
    except Exception as e:
        logger.debug(f"goal for the closed transaction not found: {e}")
        return None


def _run_postflight_storage_pipeline(
    session_id: str,
    vectors: dict,
    deltas: dict,
    reasoning: str,
    grounded_verification: dict | None,
    checkpoint_id: str | None,
    project_path: str | None = None,
) -> None:
    """Run all POSTFLIGHT storage operations: Qdrant embedding, Cortex push,
    trajectory, episodic memory, auto-embed, workspace index, decay, snapshot.

    All operations are non-fatal — failures are logged and skipped. Nothing here
    writes Claude Code's MEMORY.md or memory folder: the focus block it kept there
    duplicated the session-start block, and the promoted fact files were never
    indexed, so never loaded (goal ea3335ec). ``project_path`` is accepted for
    payloads staged by older versions.
    """
    _run_storage_stages(session_id, vectors, deltas, reasoning, grounded_verification, checkpoint_id)


def _run_storage_stages(
    session_id: str,
    vectors: dict,
    deltas: dict,
    reasoning: str,
    grounded_verification: dict | None,
    checkpoint_id: str | None,
) -> None:

    # Get session context (shared across all stages)
    try:
        db = _get_db_for_session(session_id)
        session = db.get_session(session_id)
        project_id = session.get("project_id") if session else None
        ai_id = session.get("ai_id", "claude-code") if session else "claude-code"
        # sessions has no current_goal_id column (0f68032f #6): the goal is the one bound to the transaction this
        # session last closed, when there is one.
        goal_id = _postflight_goal_for_session(db, session_id)
        db.close()
    except Exception:
        return  # Can't do anything without session

    if not project_id:
        return

    now = time.time()

    # Opt-in per-stage timing (EMPIRICA_POSTFLIGHT_TIMING=1) — zero overhead when
    # unset. Every stage here is a side-effect (embed / store / snapshot) that
    # produces nothing the POSTFLIGHT response consumes, so this is where to look
    # when POSTFLIGHT feels slow.
    _timing = os.environ.get("EMPIRICA_POSTFLIGHT_TIMING")

    def _stage(name, fn, *args, **kwargs):
        if not _timing:
            return fn(*args, **kwargs)
        t0 = time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            # stderr-direct, not logger.* — an opt-in diagnostic must surface
            # regardless of the CLI's log level.
            print(f"[postflight-timing] {name}: {(time.perf_counter() - t0) * 1000:.0f}ms", file=sys.stderr)

    _stage(
        "embed_grounded_calibration",
        _pipeline_embed_grounded_calibration,
        session_id,
        vectors,
        grounded_verification,
        project_id,
        ai_id,
        goal_id,
        now,
    )
    _stage("cortex_cache_feedback", _pipeline_cortex_cache_feedback, session_id, vectors, grounded_verification)
    _stage("trajectory_storage", _pipeline_trajectory_storage, session_id, project_id)
    _stage(
        "episodic_memory",
        _pipeline_episodic_memory,
        session_id,
        vectors,
        deltas,
        reasoning,
        grounded_verification,
        project_id,
        ai_id,
        goal_id,
        now,
    )
    _stage("auto_embed_memories", _pipeline_auto_embed_memories, session_id, project_id)
    _stage("workspace_index_sync", _pipeline_workspace_index_sync, session_id, project_id)
    _stage("decay_and_global_sync", _pipeline_decay_and_global_sync, session_id, project_id)
    _stage("graph_notes_export", _pipeline_graph_notes_export, session_id, project_id)
    _stage(
        "epistemic_snapshot",
        _pipeline_epistemic_snapshot,
        session_id,
        vectors,
        deltas,
        reasoning,
        checkpoint_id,
    )


def _spawn_detached_storage_pipeline(
    session_id: str,
    vectors: dict,
    deltas: dict,
    reasoning: str,
    grounded_verification: dict | None,
    checkpoint_id: str | None,
    project_path: str | None = None,
) -> None:
    """Run the storage pipeline OFF the POSTFLIGHT response critical path.

    Writes the pipeline inputs to a temp JSON payload and spawns
    ``_postflight_storage_worker`` detached (``start_new_session``), so the
    ~5.7s of embeds + global sync doesn't block the POSTFLIGHT response. Falls
    back to a synchronous run if staging or spawning fails — correctness over
    latency; the storage work is never silently dropped.
    """
    import subprocess
    import tempfile

    def _inline():
        _run_postflight_storage_pipeline(
            session_id=session_id,
            vectors=vectors,
            deltas=deltas,
            reasoning=reasoning,
            grounded_verification=grounded_verification,
            checkpoint_id=checkpoint_id,
            project_path=project_path,
        )

    payload = {
        "session_id": session_id,
        "vectors": vectors,
        "deltas": deltas,
        "reasoning": reasoning,
        "grounded_verification": grounded_verification,
        "checkpoint_id": checkpoint_id,
        "project_path": project_path,
    }
    # pickle, not json: grounded_verification is an EvidenceBundle object (+
    # other rich values) that json can't serialize — json.dump would fail on
    # every real POSTFLIGHT and silently fall back to inline (no detach). It's
    # our own 0600 temp file, consumed once by our own worker: no untrusted input.
    path = None
    try:
        fd, path = tempfile.mkstemp(prefix="empirica_pf_storage_", suffix=".pkl")
        with os.fdopen(fd, "wb") as f:
            pickle.dump(payload, f)
    except Exception:
        if path:
            try:
                os.unlink(path)
            except Exception:
                pass
        _inline()  # can't stage payload → run inline (never drop the work)
        return

    try:
        subprocess.Popen(
            [sys.executable, "-m", "empirica.cli.command_handlers._postflight_storage_worker", path],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        try:
            os.unlink(path)
        except Exception:
            pass
        _inline()  # spawn failed → run inline


def _claude_session_id_for_stamp() -> str | None:
    """The Claude Code session id, from whichever record actually holds it.

    The tty session file is the usual source and is often empty: on the first
    live POSTFLIGHT after this shipped, the tty files on the box held a null id
    while the transaction file written at PREFLIGHT held the real one. So the
    transaction file is the fallback, and it is read even after it is closed.
    """
    from empirica.utils import session_resolver as sr

    found = sr.get_claude_session_id()
    if found:
        return found
    tx = sr.read_active_transaction_full() or {}
    return tx.get("claude_session_id") or None


def _stamp_practitioner_model(db, transaction_id: str | None) -> str | None:
    """Record which model was measured on this transaction's calibration rows.

    Calibration accrues to the practitioner, and `ai_id` names the practice, so
    without this a row cannot say who it graded. Keyed by transaction id, never
    by session: the model can change inside one session. Returns what was
    recorded; None means the rows keep NULL, which reads as "not recorded".
    """
    if not transaction_id:
        return None
    try:
        from empirica.utils.practitioner_model import current_practitioner_model

        model = current_practitioner_model(_claude_session_id_for_stamp())
        if not model:
            return None
        db.conn.execute(
            "UPDATE calibration_trajectory SET practitioner_model = ? WHERE transaction_id = ?",
            (model, transaction_id),
        )
        db.conn.execute(
            "UPDATE grounded_verifications SET practitioner_model = ? WHERE transaction_id = ?",
            (model, transaction_id),
        )
        db.conn.commit()
        return model
    except Exception as exc:
        logger.warning("practitioner model not recorded for %s: %s", transaction_id, exc)
        return None


def _verification_goal_and_criticality(tx: dict, conn, transaction_id: str | None) -> tuple[str | None, str | None]:
    """The goal a grounded verification graded and the stakes its transaction declared (goal dffe317d).

    The goal: the first one PREFLIGHT named in ``goal_ids`` that resolves (a unique prefix is enough), else the newest goal
    created in this transaction; None when neither, never a guess. The criticality: PREFLIGHT's, as the transaction file
    carries it. Both were empty in every grounded row before this, so expertise could not be joined to goals or stakes.
    """
    goal_id = None
    named_ids = tx.get("goal_ids")
    for named in named_ids if isinstance(named_ids, list) else []:  # a string would be read a character at a time
        if not isinstance(named, str) or not named.strip():
            continue
        try:
            # The canonical resolver: exact id first, then a unique prefix with LIKE's wildcards escaped (1.16.3 sweep).
            from types import SimpleNamespace

            from empirica.cli.command_handlers.artifact_log_commands import _canonical_goal_id

            goal_id = _canonical_goal_id(named.strip(), SimpleNamespace(conn=conn))
            break
        except Exception:
            continue
    if goal_id is None and transaction_id:
        try:
            row = conn.execute(
                "SELECT id FROM goals WHERE transaction_id = ? ORDER BY created_timestamp DESC LIMIT 1",
                (transaction_id,),
            ).fetchone()
            goal_id = row[0] if row else None
        except Exception:
            goal_id = None
    # PREFLIGHT stores criticality only when declared or not the project's medium default, so an empty value from a
    # transaction file is medium; rows written before this have NULL, which reads as "not recorded" (1.17.13 sweep).
    criticality = (
        tx.get("criticality") if isinstance(tx.get("criticality"), str) and tx.get("criticality") else "medium"
    )
    return goal_id, criticality


def _run_grounded_verification(
    session_id: str,
    vectors: dict,
    phase_tool_counts: dict,
    work_context: str | None,
    work_type: str | None,
    transaction_id: str | None,
    project_path: str | None = None,
    edited_files: list[str] | None = None,
    tx_meta: dict | None = None,
) -> dict | None:
    """Run grounded verification: phase-aware evidence collection + calibration.

    Args:
        project_path: Canonical project root (typically resolved_project_path
            from tx_info — the path the open transaction is bound to). Used
            to scope EvidenceProfile.resolve and the project.yaml read.
            Falls back to os.getcwd() only when unset, mirroring the cortex
            sync fix (T7) — avoids the multi-.empirica CWD-misroute hazard.

    Returns grounded_verification dict or None if unavailable. Non-fatal.
    """
    db = None
    try:
        import os

        from empirica.core.post_test.collector import EvidenceProfile
        from empirica.core.post_test.grounded_calibration import run_grounded_verification
        from empirica.core.post_test.phase_boundary import detect_phase_boundary

        db = _get_db_for_session(session_id)
        session = db.get_session(session_id)
        project_id = session.get("project_id") if session else None

        # Prefer caller-supplied project_path (tx-bound, canonical); only fall
        # back to cwd when unset. Same shape as T7's cortex_read_calibration
        # fix — eliminates the CWD-misroute pattern from #95.
        _resolve_path = project_path or os.getcwd()
        evidence_profile = EvidenceProfile.resolve(project_path=_resolve_path)

        # Detect CHECK phase boundary for noetic/praxic split
        phase_boundary = None
        try:
            phase_boundary = detect_phase_boundary(session_id, db, transaction_id=transaction_id)
            if phase_boundary and phase_boundary.get("has_check"):
                logger.debug(f"Phase boundary: check_count={phase_boundary['check_count']}")
        except Exception as e:
            logger.debug(f"Phase boundary detection failed (non-fatal): {e}")

        # Resolve domain + Tier 2 weights
        # The type lives in the project's own project.yaml; sessions has no project_type column, so the domain was
        # always 'default' (0f68032f #6). A line match, under 0.1 ms, as PREFLIGHT reads it.
        project_type = project_file_labels(_resolve_path)[0] or ""
        domain = calibration_domain(project_type)

        tier2_weights = None
        try:
            from pathlib import Path as _Path

            # Same canonical-path principle: project.yaml lives next to the
            # transaction-bound project, not the calling cwd.
            proj_yaml = _Path(_resolve_path) / ".empirica" / "project.yaml"
            if proj_yaml.exists():
                import yaml

                with open(proj_yaml) as _f:
                    tier2_weights = (yaml.safe_load(_f) or {}).get("calibration_weights")
            if not tier2_weights:
                from .project_init import _seed_calibration_weights

                tier2_weights = _seed_calibration_weights(project_type or "software")
        except Exception:
            pass

        # From the transaction as POSTFLIGHT captured it before closing it: the file is closed by now.
        verified_goal, criticality = _verification_goal_and_criticality(
            tx_meta or {}, getattr(db, "conn", None), transaction_id
        )
        result = run_grounded_verification(
            session_id=session_id,
            postflight_vectors=vectors,
            goal_id=verified_goal,
            criticality=criticality,
            db=db,
            project_id=project_id,
            domain=domain,
            phase_boundary=phase_boundary,
            evidence_profile=evidence_profile,
            phase_tool_counts=phase_tool_counts,
            work_context=work_context,
            work_type=work_type,
            per_vector_weights=tier2_weights,
            transaction_id=transaction_id,
            edited_files=edited_files,
            project_path=project_path,  # the breadcrumbs export writes this project's file, not cwd's (0f68032f #23)
        )

        if result:
            logger.debug(f"Grounded verification: {result['evidence_count']} evidence items")
            result["practitioner_model"] = _stamp_practitioner_model(db, transaction_id)
        db.close()
        return result
    except Exception as e:
        import traceback

        tb = traceback.format_exc()
        logger.warning(f"Grounded verification failed (non-fatal): {e}")
        logger.debug(f"Grounded verification traceback:\n{tb}")
        # Write traceback to file for debugging (visible to user)
        try:
            from pathlib import Path

            crash_log = Path.home() / ".empirica" / "grounded_verification_error.log"
            crash_log.parent.mkdir(parents=True, exist_ok=True)
            with open(crash_log, "w") as f:
                f.write(f"Error: {e}\n\n{tb}")
        except Exception:
            pass
        if db is not None:
            try:
                db.close()  # the re-raise must not leave the connection open (second review pass)
            except Exception:
                pass
        raise  # _soft_run records it as a POSTFLIGHT warning; returning None hid the failure (0f68032f #9)


def _postflight_parse_config_or_legacy(args):
    """Parse postflight input from config data or legacy CLI flags.

    Returns (session_id, vectors, reasoning, grounded_vectors,
    grounded_rationale, coverage, claims, output_format). Exits on validation
    failure. ``coverage`` and ``claims`` are optional structured blocks, only
    available via the JSON-input path because legacy CLI flags don't carry nested
    data — ``claims`` carries the POSTFLIGHT verdicts for claims declared at CHECK
    (migration 062).
    """
    import sys

    config_data, output_format = _parse_workflow_input(args, "POSTFLIGHT")

    if config_data:
        # Reject unknown top-level keys BEFORE anything is recorded (GH #409,
        # same class as #402): a payload keyed `claims_adjudication` instead of
        # `claims` was silently accepted, ok:true, and every claim then read
        # `untested` — a dropped payload wearing a discipline-failure's clothes.
        # Naming the offender + the accepted set turns a mystery into a typo fix.
        _known = POSTFLIGHT_TOP_LEVEL_KEYS
        unknown = sorted(k for k in config_data if k not in _known)
        if unknown:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": f"Unknown POSTFLIGHT key(s): {', '.join(unknown)}",
                        "hint": (
                            "Claim verdicts go under 'claims' as "
                            "[{claim|index|id, verdict: held|refuted|untested, evidence}]. "
                            f"Accepted top-level keys: {', '.join(sorted(_known))}."
                        ),
                    }
                )
            )
            sys.exit(1)
        session_id = config_data.get("session_id") or getattr(args, "session_id", None)
        vectors = config_data.get("vectors")
        reasoning = config_data.get("reasoning", "")
        grounded_vectors = config_data.get("grounded_vectors")
        grounded_rationale = config_data.get("grounded_rationale")
        coverage = config_data.get("coverage")
        claims = config_data.get("claims")
        if not isinstance(claims, list):
            claims = None
        args.source_exemptions = config_data.get("source_exemptions")  # read by the produced-documents check
        falsifiers = config_data.get("falsifiers")
        if not isinstance(falsifiers, list):
            falsifiers = None

        if not session_id or not vectors:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "Config file must include 'vectors' field"
                        + (
                            " and 'session_id' (could not auto-derive from active transaction)"
                            if not session_id
                            else ""
                        ),
                        "hint": "Run PREFLIGHT first to open a transaction, or provide session_id explicitly",
                    }
                )
            )
            sys.exit(1)
    else:
        session_id = args.session_id
        vectors = parse_json_safely(args.vectors) if isinstance(args.vectors, str) else args.vectors
        reasoning = args.reasoning
        output_format = getattr(args, "output", "json")
        grounded_vectors = None
        grounded_rationale = None
        coverage = None
        claims = None
        falsifiers = None

        if not session_id:
            try:
                session_id = R.session_id()
            except Exception:
                pass

        if not session_id or not vectors:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "Legacy mode requires --vectors flag (--session-id auto-derived if in transaction)",
                        "hint": "For AI-first mode, use: empirica postflight-submit config.json",
                    }
                )
            )
            sys.exit(1)

    return (
        session_id,
        vectors,
        reasoning,
        grounded_vectors,
        grounded_rationale,
        coverage,
        claims,
        output_format,
        falsifiers,
    )


def _postflight_resolve_preflight_session(session_id):
    """The session that opened this transaction's PREFLIGHT, for continuity across a compaction.

    It comes from this instance's own transaction file. It used to come from the first ``~/.empirica/active_work_*.json``
    holding a PREFLIGHT, from any instance on the machine, so a POSTFLIGHT could be paired with another practitioner's
    PREFLIGHT (0f68032f #7). One file read instead of a glob and a database open per file.
    """
    try:
        tx = R.transaction_read()
        if tx and tx.get("session_id") and tx.get("status", "open") == "open":
            return tx["session_id"]
    except Exception as e:
        logger.debug(f"Transaction context lookup failed (using current session): {e}")
    return session_id


def _parse_postflight_input(args) -> dict[str, Any]:
    """Parse and validate postflight input from config file or CLI args.

    Returns dict with keys: session_id, vectors, reasoning, preflight_session_id,
    grounded_vectors, grounded_rationale, coverage, output_format.
    """
    (
        session_id,
        vectors,
        reasoning,
        grounded_vectors,
        grounded_rationale,
        coverage,
        claims,
        output_format,
        falsifiers,
    ) = _postflight_parse_config_or_legacy(args)

    # Transaction continuity: override session_id from active transaction
    try:
        tx_data = R.transaction_read()
        if tx_data and tx_data.get("session_id"):
            tx_session_id = tx_data["session_id"]
            if tx_session_id != session_id:
                logger.debug(f"POSTFLIGHT: Overriding session_id: {session_id[:8]}... -> {tx_session_id[:8]}...")
                session_id = tx_session_id
    except Exception as e:
        logger.debug(f"Transaction session lookup failed (using provided session_id): {e}")

    if not isinstance(vectors, dict):
        raise ValueError("Vectors must be a dictionary")

    session_id = _resolve_and_validate_session(session_id, "POSTFLIGHT")
    vectors = _extract_all_vectors(vectors)

    preflight_session_id = _postflight_resolve_preflight_session(session_id)

    return {
        "session_id": session_id,
        "vectors": vectors,
        "reasoning": reasoning,
        "preflight_session_id": preflight_session_id,
        "grounded_vectors": grounded_vectors,
        "grounded_rationale": grounded_rationale,
        "coverage": coverage,
        "claims": claims,
        "falsifiers": falsifiers,
        "output_format": output_format,
    }


def _calculate_postflight_deltas(logger_instance, vectors, preflight_session_id):
    """Calculate deltas from preflight vectors and detect trajectory issues.

    Returns:
        tuple of (preflight_vectors, deltas, trajectory_issues)
    """
    deltas = {}
    trajectory_issues = []  # Learning trajectory pattern issues (NOT calibration)
    preflight_vectors = None

    try:
        # Get preflight checkpoint from git notes or SQLite for delta calculation
        preflight_checkpoint = logger_instance.get_last_checkpoint(phase="PREFLIGHT")

        # Fallback: Query SQLite reflexes table directly if git notes unavailable
        # Use preflight_session_id to handle cross-session transactions (compaction)
        if not preflight_checkpoint:
            db = _get_db_for_session(preflight_session_id)
            cursor = db.conn.cursor()
            cursor.execute(
                """
                SELECT engagement, know, do, context, clarity, coherence, signal, density,
                       state, change, completion, impact, uncertainty
                FROM reflexes
                WHERE session_id = ? AND phase = 'PREFLIGHT'
                ORDER BY timestamp DESC LIMIT 1
            """,
                (preflight_session_id,),
            )
            preflight_row = cursor.fetchone()
            db.close()

            if preflight_row:
                vector_names = [
                    "engagement",
                    "know",
                    "do",
                    "context",
                    "clarity",
                    "coherence",
                    "signal",
                    "density",
                    "state",
                    "change",
                    "completion",
                    "impact",
                    "uncertainty",
                ]
                # NULL = not assessed at PREFLIGHT: leave it out, so no delta is computed against an invented value
                preflight_vectors = {
                    name: preflight_row[i] for i, name in enumerate(vector_names) if preflight_row[i] is not None
                }
            else:
                preflight_vectors = None
        elif "vectors" in preflight_checkpoint:
            preflight_vectors = preflight_checkpoint["vectors"]
        else:
            preflight_vectors = None

        if preflight_vectors:
            # Calculate deltas (system calculates growth, not AI's claimed growth)
            for key in vectors:
                if key in preflight_vectors:
                    pre_val, post_val = _numeric(preflight_vectors.get(key)), _numeric(vectors.get(key))
                    if pre_val is None or post_val is None:
                        continue  # unassessed on either side (null, text): no delta against an invented value, and the loop goes on
                    delta = post_val - pre_val
                    deltas[key] = round(delta, 3)

                    # Note: Within-session vector decreases removed
                    # (PREFLIGHT->POSTFLIGHT decreases are calibration corrections, not memory gaps)
                    # True memory gap detection requires cross-session comparison:
                    # Previous session POSTFLIGHT -> Current session PREFLIGHT
                    # This requires forced session restart before context fills and using
                    # handoff-query/project-bootstrap to measure retention

                    # TRAJECTORY ISSUE DETECTION: Identify learning patterns in PREFLIGHT->POSTFLIGHT deltas
                    # Note: These are trajectory issues, NOT calibration (which requires grounded evidence)
                    # Asked at whichever of the two comes last in the payload: `know` nearly always comes first, and `do` was
                    # not counted yet then.
                    if key in ("know", "do") and {"know", "do"} <= deltas.keys():
                        if deltas["know"] > 0.2 and deltas["do"] < -0.1:
                            trajectory_issues.append(
                                {
                                    "pattern": "know_up_do_down",
                                    "description": "Knowledge increased but capability decreased - possible theoretical learning without application",
                                }
                            )

                    # If completion high but uncertainty also high, misalignment
                    if key == "completion" and post_val > 0.8:
                        uncertainty_post = _numeric(vectors.get("uncertainty"))
                        if uncertainty_post is not None and uncertainty_post > 0.5:
                            trajectory_issues.append(
                                {
                                    "pattern": "completion_high_uncertainty_high",
                                    "description": "High completion with high uncertainty - possible overconfidence or incomplete self-assessment",
                                }
                            )
        else:
            logger.warning("No PREFLIGHT checkpoint found - cannot calculate deltas or detect memory gaps")

    except Exception as e:
        logger.debug(f"Delta calculation failed: {e}")
        # Delta calculation is optional

    return preflight_vectors, deltas, trajectory_issues


def _conversation_runs(claude_session_id: str) -> bool:
    """Whether a running claude holds this conversation: SessionStart's own test for an orphaned transaction, from its file, so
    the two cannot differ. A resumed session can have a new conversation id, and its transaction is its own to close."""
    import importlib.util

    file = Path(__file__).parents[2] / "plugins" / "claude-code-integration" / "lib" / "instance_clash.py"
    try:
        spec = importlib.util.spec_from_file_location("empirica_instance_clash", file)
        module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(module)  # type: ignore[union-attr]
        return module.live_claude_pid(claude_session_id) is not None
    except Exception as e:
        logger.debug("whether conversation %s runs is not known: %s", claude_session_id[:8], e)
        return False


def _postflight_close_and_capture_counters(result, resolved_project_path, suffix):
    """Read transaction file, capture counters, close transaction. Modifies result in-place."""
    import json as _json

    if resolved_project_path:
        tx_file = Path(resolved_project_path) / ".empirica" / f"active_transaction{suffix}.json"
    else:
        tx_file = Path.home() / ".empirica" / f"active_transaction{suffix}.json"

    if not tx_file.exists():
        return

    with open(tx_file) as f:
        tx_data = _json.load(f)
    if not suffix:
        # With no terminal every conversation in the practice uses this one file: another's transaction is not this one's to close
        from empirica.utils.session_resolver import get_claude_session_id

        owner, here = tx_data.get("claude_session_id"), get_claude_session_id()
        if owner and here and owner != here and _conversation_runs(owner):
            logger.warning("the open transaction belongs to another conversation (%s): not closed", str(owner)[:8])
            return
    result["transaction_id"] = tx_data.get("transaction_id")
    result["avg_turns"] = tx_data.get("avg_turns", 0)
    result["work_context"] = tx_data.get("work_context")
    result["work_type"] = tx_data.get("work_type")
    # What the grounded verification is stamped with (goal dffe317d): read here, before the file closes.
    result["goal_ids"] = tx_data.get("goal_ids") or []
    result["criticality"] = tx_data.get("criticality")

    # Read hook counters
    from empirica.utils.session_resolver import hook_counters_path_for_transaction

    counters_file = hook_counters_path_for_transaction(tx_file)
    counters = {}
    if counters_file.exists():
        try:
            with open(counters_file) as f:
                counters = _json.load(f)
        except Exception:
            pass

    result["tool_call_count"] = counters.get("tool_call_count", 0)
    result["phase_tool_counts"] = {
        "noetic_tool_calls": counters.get("noetic_tool_calls", 0),
        "praxic_tool_calls": counters.get("praxic_tool_calls", 0),
    }
    result["context_shifts"] = {
        "solicited_prompts": counters.get("solicited_prompt_count", 0),
        "unsolicited_prompts": counters.get("unsolicited_prompt_count", 0),
    }
    result["tool_trace"] = counters.get("tool_trace", [])
    # Captured here because the counters file is deleted below, before the
    # compliance stage that needs it runs.
    result["edited_files"] = counters.get("edited_files", [])

    # Close transaction, preserving enrichment fields
    _enrichment_keys = (
        "domain",
        "criticality",
        "work_type",
        "work_context",
        "cascade_profile",
        "predicted_check_outcomes",
        "engagement_id",
    )
    _saved_enrichment = {k: tx_data[k] for k in _enrichment_keys if tx_data.get(k)}

    R.transaction_write(
        transaction_id=result["transaction_id"],
        session_id=tx_data.get("session_id"),
        preflight_timestamp=tx_data.get("preflight_timestamp"),
        status="closed",
        project_path=tx_data.get("project_path") or resolved_project_path,
    )

    if _saved_enrichment:
        try:
            _closed_tx = R.transaction_read() or {}
            _closed_tx.update(_saved_enrichment)
            _tx_suffix = R.instance_suffix()
            _tx_proj = _closed_tx.get("project_path", resolved_project_path)
            _tx_path = Path(_tx_proj) / ".empirica" / f"active_transaction{_tx_suffix}.json"
            with open(_tx_path, "w") as f:
                _json.dump(_closed_tx, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to preserve enrichment on close: {e}")

    # Delete the counters file that was READ — the one beside the transaction —
    # as well as the instance's own. They differ when the transaction was found
    # under a suffix other than this process's, and clearing only the instance's
    # left the pair's counters behind to be counted into the next transaction.
    try:
        counters_file.unlink(missing_ok=True)
    except OSError as e:
        logger.warning(f"Could not clear hook counters at {counters_file}: {e}")
    R.counters_clear()


def _cascade_elapsed_ms(started_at, now: float) -> int | None:
    """Elapsed ms from a cascades.started_at value of either historical format.

    The PREFLIGHT insert writes epoch floats; CascadeRepository.create_cascade
    writes ISO-8601 strings. Both live in the same column, so per-row arithmetic
    must accept both rather than assuming the format this code path writes.
    """
    from datetime import datetime, timezone

    try:
        return int((now - float(started_at)) * 1000)
    except (TypeError, ValueError):
        pass
    try:
        parsed = datetime.fromisoformat(str(started_at))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int((now - parsed.timestamp()) * 1000)
    except (TypeError, ValueError):
        return None


def _postflight_close_cascade_row(session_id) -> int:
    """Close the session's open cascade rows: completed_at + duration_ms + flag.

    PREFLIGHT reserved these columns at insert and nothing ever wrote them —
    measured by empirica-autonomy at 888/888 NULL (prop_764q2pdzgzfo5hzn4v6xxopywm),
    so native transaction duration was only recoverable by pairing snapshot
    timestamps. completed_at is written as an epoch float to match the
    PREFLIGHT insert's started_at, keeping per-row arithmetic in one format.

    Closes every open row for the session, newest first, so a row orphaned by a
    POSTFLIGHT that died mid-flight is swept by the next one rather than
    accumulating as permanently-open. Returns the number of rows closed.
    """
    db = _get_db_for_session(session_id)
    now = time.time()
    cursor = db.conn.cursor()
    # rowid order, not started_at order: started_at holds mixed epoch/ISO
    # formats and SQLite sorts TEXT above every number.
    cursor.execute(
        "SELECT rowid, started_at FROM cascades WHERE session_id = ? AND completed_at IS NULL",
        (session_id,),
    )
    rows = cursor.fetchall()
    closed = 0
    for row in rows:
        rowid = row["rowid"] if hasattr(row, "keys") else row[0]
        started_at = row["started_at"] if hasattr(row, "keys") else row[1]
        cursor.execute(
            "UPDATE cascades SET completed_at = ?, duration_ms = ?, postflight_completed = 1 WHERE rowid = ?",
            (now, _cascade_elapsed_ms(started_at, now), rowid),
        )
        closed += 1
    try:
        if closed:
            db.conn.commit()
    finally:
        db.close()  # a failed commit must not leave the UPDATEs holding the lock
    return closed


def _close_postflight_transaction(session_id):
    """Read and close active transaction, capture counters, entity context.

    Returns dict with transaction_id, tool_call_count, avg_turns, phase_tool_counts,
    context_shifts, tool_trace, work_context, work_type, entity_context,
    resolved_project_path.
    """
    result: dict[str, Any] = {
        "transaction_id": None,
        "tool_call_count": 0,
        "avg_turns": 0,
        "phase_tool_counts": None,
        "context_shifts": {"solicited_prompts": 0, "unsolicited_prompts": 0},
        "tool_trace": [],
        "edited_files": [],
        "work_context": None,
        "work_type": None,
        "entity_context": [],
        "resolved_project_path": None,
    }

    try:
        from empirica.utils.session_resolver import get_claude_session_id

        suffix = R.instance_suffix()
        # By the conversation too: with no terminal nothing else names the practice, and the transaction stayed open on disk
        resolved_project_path = R.project_path(get_claude_session_id())
        result["resolved_project_path"] = resolved_project_path
        _postflight_close_and_capture_counters(result, resolved_project_path, suffix)
    except Exception as e:
        logger.debug(f"Transaction close failed (non-fatal): {e}")
        result["tool_call_count"] = 0
        result["avg_turns"] = 0

    # Collect entity context for git notes (cross-project provenance)
    try:
        from empirica.data.repositories.workspace_db import WorkspaceDBRepository

        _pf_tx = R.transaction_read()
        if _pf_tx and _pf_tx.get("transaction_id"):
            with WorkspaceDBRepository.open() as _pf_ws:
                _pf_links = _pf_ws.get_entity_artifacts_by_transaction(_pf_tx["transaction_id"])
                seen = set()
                for _l in _pf_links:
                    key = f"{_l['entity_type']}:{_l['entity_id']}"
                    if key not in seen:
                        seen.add(key)
                        result["entity_context"].append(
                            {
                                "entity_type": _l["entity_type"],
                                "entity_id": _l["entity_id"],
                                "artifact_type": _l["artifact_type"],
                            }
                        )
    except Exception:
        pass

    return result


def _run_postflight_beliefs_and_exports(session_id, preflight_vectors, vectors):
    """Run Bayesian belief updates and breadcrumbs export.

    Returns:
        tuple of (belief_updates, calibration_exported)
    """
    import uuid

    belief_updates = {}
    calibration_exported = False
    try:
        if preflight_vectors:
            from empirica.core.bayesian_beliefs import BayesianBeliefManager

            db = _get_db_for_session(session_id)
            belief_manager = BayesianBeliefManager(db)

            # Get cascade_id and ai_id for this session
            cursor = db.conn.cursor()
            cursor.execute(
                """
                SELECT cascade_id FROM cascades
                WHERE session_id = ?
                ORDER BY started_at DESC LIMIT 1
            """,
                (session_id,),
            )
            cascade_row = cursor.fetchone()
            cascade_id = cascade_row[0] if cascade_row else str(uuid.uuid4())

            # Get ai_id for calibration export
            cursor.execute("SELECT ai_id FROM sessions WHERE session_id = ?", (session_id,))
            ai_row = cursor.fetchone()
            ai_id = ai_row[0] if ai_row else "claude-code"

            # Update beliefs with PREFLIGHT -> POSTFLIGHT comparison
            belief_updates = belief_manager.update_beliefs(
                cascade_id=cascade_id,
                session_id=session_id,
                preflight_vectors=preflight_vectors,
                postflight_vectors=vectors,
            )

            if belief_updates:
                logger.debug(f"Updated Bayesian beliefs for {len(belief_updates)} vectors")

                # BREADCRUMBS CALIBRATION EXPORT: Write to .breadcrumbs.yaml for instant session-start
                # This creates a calibration cache layer - no DB queries needed at startup
                try:
                    from empirica.core.bayesian_beliefs import export_calibration_to_breadcrumbs

                    calibration_exported = export_calibration_to_breadcrumbs(ai_id, db)
                    if calibration_exported:
                        logger.debug(f"Exported calibration to .breadcrumbs.yaml for {ai_id}")
                except Exception as cal_e:
                    logger.debug(f"Calibration export to breadcrumbs skipped: {cal_e}")

                # BRIER CALIBRATION EXPORT: Write Brier decomposition to .breadcrumbs.yaml
                try:
                    from empirica.core.post_test.dynamic_thresholds import export_brier_to_breadcrumbs

                    brier_exported = export_brier_to_breadcrumbs(ai_id, db)
                    if brier_exported:
                        logger.debug(f"Exported Brier calibration to .breadcrumbs.yaml for {ai_id}")
                except Exception as brier_e:
                    logger.debug(f"Brier calibration export to breadcrumbs skipped: {brier_e}")

            db.close()
    except Exception as e:
        logger.debug(f"Bayesian belief update failed (non-fatal): {e}")

    return belief_updates, calibration_exported


def _run_postflight_compliance(session_id, transaction_id, work_type, resolved_project_path, edited_files=None):
    """Run compliance loop execution.

    Returns:
        tuple of (compliance_result, compliance_error)
    """
    compliance_result = None
    compliance_error = None
    try:
        from empirica.config.service_registry import ServiceRegistry
        from empirica.core.post_test.compliance_loop import run_compliance_checks

        if not ServiceRegistry.list_all():
            ServiceRegistry.load_builtins()
        # Read domain/criticality from transaction file
        _tx = R.transaction_read() or {}
        _pf_domain = _tx.get("domain")
        _pf_criticality = _tx.get("criticality")
        _pf_work_type = _tx.get("work_type", work_type)
        if _pf_domain or _pf_criticality:
            # Goal-scoped: the files this transaction edited, captured from the
            # hook counters at close. This read `R.hook_counters_read()` behind a
            # hasattr guard; no such method exists, so it always fell back to the
            # transaction file, which has not carried edited_files since the
            # counters were split out. Every check then ran unscoped: the tests
            # check ran the full suite under a 300s timeout, lint the whole repo.
            _edited = list(edited_files or []) or list(_tx.get("edited_files") or [])
            compliance_result = run_compliance_checks(
                session_id=session_id,
                transaction_id=transaction_id,
                work_type=_pf_work_type,
                domain=_pf_domain,
                criticality=_pf_criticality,
                project_path=resolved_project_path,
                changed_files=_edited,
            )
    except Exception as e:
        import traceback

        logger.warning(f"Compliance loop failed: {e}")
        logger.debug(traceback.format_exc())
        # Surface the error so the AI knows compliance didn't run
        compliance_result = None
        compliance_error = str(e)

    return compliance_result, compliance_error


def _postflight_add_compliance_block(result, compliance_result, compliance_error):
    """Add compliance and Brier blocks to postflight result. Modifies result in-place."""
    if compliance_result is None and compliance_error:
        result["compliance_error"] = compliance_error
        return

    if compliance_result is None:
        return

    compliance_dict = compliance_result.to_dict()
    _tx = R.transaction_read() or {}
    _predictions = _tx.get("predicted_check_outcomes", {})
    if _predictions and compliance_result.check_results:
        for cr in compliance_result.check_results:
            check_id = cr.get("check_id")
            if check_id and check_id in _predictions:
                cr["predicted_pass"] = _predictions[check_id]
        try:
            from empirica.core.post_test.dynamic_thresholds import compute_check_brier

            check_brier = compute_check_brier(compliance_result.check_results)
            if check_brier:
                compliance_dict["check_brier"] = check_brier
        except Exception:
            pass
    result["compliance"] = compliance_dict


# The moment the reply gets written passes through here. /reporting-discipline was loaded 3 times against ~4,970 POSTFLIGHTs when
# its trigger was "notice you are about to report"; a static line in the response costs nothing and cannot be missed.
_REPLY_SHAPE = (
    "Reply as Done (one line per goal/task with its evidence) / Next (each citing a goal id) / Waiting (question + your "
    "predicted answer); the route lives in artifacts, not prose. Depth: /reporting-discipline."
)


_CONSISTENCY_BASIS = (
    "gap between completion and 1 - uncertainty, both self-reported: under 0.2 good, under 0.4 moderate, otherwise poor; "
    "not_assessed when either vector was not supplied"
)


def _internal_consistency(vectors: dict) -> tuple[str, str]:
    """Do `completion` and `1 - uncertainty`, two self-reports that ought to agree, agree? Returns (label, basis).

    This replaces a `postflight_confidence = 1 - uncertainty` that was reported and stored as if it were a measured confidence (3,244 of
    3,244 stored rows equalled it). The comparison is legitimate; the derived scalar was not. A vector that was not supplied (or is not a
    number) makes the answer `not_assessed`: it used to be scored against an invented 0.5.
    """
    completion = vectors.get("completion") if isinstance(vectors, dict) else None
    uncertainty = vectors.get("uncertainty") if isinstance(vectors, dict) else None
    numeric = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    if not (numeric(completion) and numeric(uncertainty)):
        return "not_assessed", _CONSISTENCY_BASIS
    diff = abs(completion - (1.0 - uncertainty))
    return ("good" if diff < 0.2 else ("moderate" if diff < 0.4 else "poor")), _CONSISTENCY_BASIS


def _build_postflight_result(
    session_id,
    internal_consistency,
    deltas,
    trajectory_issues,
    grounded_verification,
    compliance_result,
    compliance_error,
    postflight_grounded_vectors,
    postflight_grounded_rationale,
    vectors,
    resolved_project_path,
    postflight_coverage=None,
    goal_criteria=None,
):
    """Build the postflight result dict including compliance and three-vector.

    Returns result dict.
    """
    # Extract evidence_summary from grounded verification to surface
    # prominently — this is what the AI should attend to for calibration,
    # not the per-vector observation scores buried in the calibration dict.
    evidence_summary = None
    calibration_for_ai = None
    if grounded_verification:
        evidence_summary = grounded_verification.get("evidence_summary")
        # Strip _internal_* keys from AI-facing output.
        # These go to DB/breadcrumbs for trajectory tracking, not to the AI.
        # The AI should calibrate from evidence_summary + calibration_reflection,
        # not from per-vector divergence scores (Goodhart's Law).
        # Also no per-vector gaps/updates: the summary carries them for the readers since 1.17.9 (sweep finding).
        from empirica.core.post_test.grounded_calibration import ai_facing_summary

        calibration_for_ai = ai_facing_summary(grounded_verification)

    result = {
        "ok": True,
        "session_id": session_id,
        "internal_consistency": internal_consistency,
        "internal_consistency_basis": _CONSISTENCY_BASIS,
        "evidence_summary": evidence_summary,
        "deltas": deltas,
        "trajectory_issues": trajectory_issues if trajectory_issues else None,
        "calibration": calibration_for_ai,
        "reply_shape": _REPLY_SHAPE,
    }

    _postflight_add_compliance_block(result, compliance_result, compliance_error)

    if postflight_grounded_vectors:
        result["three_vector"] = {
            "self_assessed": vectors,
            "grounded": postflight_grounded_vectors,
            "rationale_present": bool(postflight_grounded_rationale),
        }

    # Phase 2 T3: echo claimed agent self-coverage back to the AI.
    # Informative, not gating — the AI can see "95% confidence with 8%
    # file coverage" plainly so subsequent transactions self-correct.
    if postflight_coverage:
        result["coverage"] = postflight_coverage

    if goal_criteria:
        result["goal_criteria"] = goal_criteria

    return result


def _cortex_resolve_project_id(session_id: str) -> str:
    """Resolve project UUID from the session row for Cortex sync.

    The session row's project_id is the canonical source — set at session
    creation, validated and healed at session boundaries (post-compact +
    session-init), and pre-validated at POSTFLIGHT Stage 0 before this
    function ever runs. The DB-of-record is authoritative.

    Previous implementation read project.yaml from Path.cwd() and routed
    the UUID through resolve_project_id() (a CLI helper that calls
    sys.exit(1) on miss). That introduced (a) a CWD-dependent leak that
    misrouted to sibling-folder project.yaml files and (b) a SystemExit
    propagation path that escaped every `except Exception` wrapper above
    it. Both were exercised by #95 (pschwinger). Reading from the session
    row eliminates both failure modes.
    """
    if not session_id:
        return ""
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            cursor = db.conn.cursor()
            cursor.execute(
                "SELECT project_id FROM sessions WHERE session_id = ?",
                (session_id,),
            )
            row = cursor.fetchone()
            pid = row[0] if row and row[0] else ""
            from empirica.utils.yaml_cache import own_copy_for_store

            applies, own = own_copy_for_store(getattr(db, "db_path", None), pid)
            return (own or "") if applies else pid  # a shared practice: its own copy, or no sync (goal c4714d29)
        finally:
            db.close()
    except Exception:
        return ""


def _cortex_resolve_project_metadata(session_id: str) -> dict:
    """Resolve {project_id, name, repo_url} for the session's project.

    Sent with the Cortex /v1/sync payload. Cortex does NOT auto-create an unknown project from it (it answers 400
    Unknown project_id; register first, cortex D6), so these fields only label a project cortex already holds. Without
    this enrichment, every POSTFLIGHT for a fresh project seeds Cortex with
    UUID-named rows that bulk-register later can't override (the existing
    idempotent register_or_get_project skips already-existing IDs).

    Returns empty dict on any miss — caller treats missing fields as
    "Cortex will use whatever default it has", which preserves backward-
    compat for older Cortex versions that don't honor the extra fields.
    """
    if not session_id:
        return {}
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            from empirica.utils.yaml_cache import correct_session_row

            correct_session_row(db.conn, session_id)  # a shared practice's stale binding first (goal c4714d29)
            cursor = db.conn.cursor()
            cursor.execute(
                "SELECT p.id, p.name, p.repos "
                "FROM sessions s JOIN projects p ON s.project_id = p.id "
                "WHERE s.session_id = ?",
                (session_id,),
            )
            row = cursor.fetchone()
            if not row:
                return {}
            project_id, name, repos_json = row
            repo_url = None
            if repos_json:
                try:
                    repos = json.loads(repos_json)
                    if repos and isinstance(repos, list):
                        raw = repos[0]
                        if raw.endswith(".git"):
                            raw = raw[:-4]
                        repo_url = raw
                except (json.JSONDecodeError, AttributeError):
                    pass
            return {"project_id": project_id, "name": name, "repo_url": repo_url}
        finally:
            db.close()
    except Exception:
        return {}


def _cortex_format_rows(rows, table, key):
    """Format DB rows for a specific artifact table into sync-ready dicts."""
    if table == "project_findings":
        return [{"id": r["id"], "finding": r[key], "impact": r["impact"] or 0.5} for r in rows if r[key]]
    if table == "decisions":
        return [{"id": r["id"], "choice": r[key], "rationale": r["rationale"] or ""} for r in rows if r[key]]
    return [{"id": r["id"], "unknown": r[key]} for r in rows if r[key]]


def _close_quietly(db) -> None:
    """Close a read-only handle; a failure to close is logged, never raised.

    Four workflow helpers opened a SessionDatabase and returned without closing
    it. They only read, so they held no write lock, but under WAL a long-lived
    reader pins the WAL and every call leaked a handle (AST sweep, 2026-09-21).
    """
    if db is None:
        return
    try:
        db.close()
    except Exception as exc:
        logger.debug("db close failed: %s", exc)


def _cortex_extract_transaction_delta(session_id):
    """Extract this transaction's artifacts for Cortex sync. Returns dict."""
    _tx_delta = {}
    _sdb = None
    try:
        _tx_data = R.transaction_read()
        _tx_id = _tx_data.get("transaction_id", "") if _tx_data else ""
        if not _tx_id:
            return _tx_delta
        _sdb = _get_db_for_session(session_id)
        tables = [
            ("project_findings", "finding", "findings", ", impact"),
            ("project_unknowns", "unknown", "unknowns", ""),
            ("decisions", "choice", "decisions", ", rationale"),
        ]
        for _tbl, _key, _delta_key, extra_col in tables:
            # visibility=local is a no-egress tier: never sync its content to cortex. The default is 'local' (normalize_visibility),
            # and COALESCE reads a legacy NULL as local too, so only rows explicitly shared or public are sent.
            _rows = _sdb.conn.execute(
                f"SELECT id, {_key}{extra_col} FROM {_tbl} "
                f"WHERE transaction_id = ? AND COALESCE(visibility, 'local') != 'local' LIMIT 20",
                (_tx_id,),
            ).fetchall()
            if _rows:
                _tx_delta[_delta_key] = _cortex_format_rows(_rows, _tbl, _key)
    except Exception:
        pass
    finally:
        _close_quietly(_sdb)
    return _tx_delta


# (table, node_type, [(db_column, node_data_key), ...]). Mirrors the canonical
# log-artifacts node schema (graph_commands._create_node) so Cortex's
# process_artifact_graph ingests the payload with no shape translation.
_CORTEX_GRAPH_SPECS = (
    ("project_findings", "finding", (("finding", "finding"), ("impact", "impact"), ("subject", "subject"))),
    ("project_unknowns", "unknown", (("unknown", "unknown"), ("subject", "subject"))),
    (
        "project_dead_ends",
        "dead_end",
        (("approach", "approach"), ("why_failed", "why_failed"), ("impact", "impact"), ("subject", "subject")),
    ),
    ("mistakes_made", "mistake", (("mistake", "mistake"), ("why_wrong", "why_wrong"), ("prevention", "prevention"))),
    ("assumptions", "assumption", (("assumption", "assumption"), ("confidence", "confidence"), ("status", "status"))),
    (
        "decisions",
        "decision",
        (
            ("choice", "choice"),
            ("rationale", "rationale"),
            ("alternatives", "alternatives"),
            ("reversibility", "reversibility"),
        ),
    ),
    # bead removed 2026-06-02 — cortex retired the artifact-graph bead node
    # type three-way 2026-06-01. Cross-practitioner coordination state moved to cortex, first as
    # Shared Epistemic Records (retired 2026-10-24) and now as multi-target proposals with a per-target ack.
    # See cortex b6071ff + empirica 1.11.0 docs/human/end-users/MESH_CONCEPTS.md for the migration story.
)

_CORTEX_GRAPH_PER_TYPE_CAP = 20


def _cortex_graph_artifact_nodes(sdb, tx_id):
    """Nodes + per-artifact goal edges for a transaction's artifacts.

    Returns (nodes, seen_ids, goal_edges). Each node uses the artifact's own
    UUID as `ref` (Cortex resolves ref->UUID) with per-type `data` fields
    matching the *-log commands. A missing column on an old DB skips that type.
    """
    nodes: list[dict] = []
    goal_edges: list[dict] = []
    seen_ids: set[str] = set()
    for _tbl, _ntype, _cols in _CORTEX_GRAPH_SPECS:
        _col_sql = ", ".join(c for c, _ in _cols)
        try:
            # visibility=local is a no-egress tier — excluded from the cortex
            # graph sync (COALESCE keeps default 'shared' + legacy NULL flowing).
            _rows = sdb.conn.execute(
                f"SELECT id, goal_id, {_col_sql} FROM {_tbl} "
                f"WHERE transaction_id = ? AND COALESCE(visibility, 'local') != 'local' "
                f"LIMIT {_CORTEX_GRAPH_PER_TYPE_CAP}",
                (tx_id,),
            ).fetchall()
        except Exception:
            continue
        for _r in _rows:
            _aid = _r["id"]
            if not _aid:
                continue
            _data = {dk: _r[c] for c, dk in _cols if _r[c] is not None}
            nodes.append({"ref": _aid, "type": _ntype, "data": _data})
            seen_ids.add(_aid)
            if _r["goal_id"]:
                # `attached_to` is cortex's existing any->goal relation
                # (artifacts.py EDGE_RELATIONS). Earlier `addresses_goal`
                # was empirica-local and cortex silently rejected the
                # entire graph submission containing it.
                goal_edges.append({"from": _aid, "to": _r["goal_id"], "relation": "attached_to"})
    return nodes, seen_ids, goal_edges


def _cortex_local_source_ids(sdb, targets) -> set[str]:
    """The edge targets marked visibility='local' (no-egress): sources and artifacts alike. A shared artifact's edge to a
    local one carried the local id off the machine though its node stayed (second review pass, 2026-11-18)."""
    ids = [t for t in targets if t]
    if not ids:
        return set()
    local: set[str] = set()
    for i in range(0, len(ids), 500):  # in chunks, like _cortex_graph_edges: past SQLite's variable limit it found none
        local |= _local_ids_in(sdb, ids[i : i + 500])
    return local


def _local_ids_in(sdb, ids: list[str]) -> set[str]:
    """One chunk of _cortex_local_source_ids. A query that fails for any reason but a missing table or column counts
    every id in the chunk as local, so an edge is withheld rather than sent (fail closed, 1.18.9 sweep)."""
    ph = ",".join("?" * len(ids))
    local: set[str] = set()
    for table in (
        "epistemic_sources",
        "goals",  # 205 local goals in core; their attached_to edges carried the ids out (third review pass)
        "project_findings",
        "project_unknowns",
        "project_dead_ends",
        "mistakes_made",
        "assumptions",
        "decisions",
    ):
        try:
            rows = sdb.conn.execute(
                f"SELECT id FROM {table} WHERE id IN ({ph}) AND COALESCE(visibility, 'local') = 'local'", tuple(ids)
            ).fetchall()
            local.update(r[0] for r in rows)
        except Exception as e:
            if "no such column" in str(e) or "no such table" in str(e):
                continue  # a table without the column (pre-visibility databases) has no local rows
            logger.warning("local-id lookup failed on %s, withholding %d edge target(s): %s", table, len(ids), e)
            return set(ids)
    return local


def _cortex_graph_edges(sdb, seen_ids):
    """Canonical artifact_edges rows from the given artifacts.

    Returns (edges, edge_targets). Empty on a pre-041 DB (no artifact_edges) —
    the per-artifact goal edges still ship regardless.
    """
    edges: list[dict] = []
    targets: set[str] = set()
    ids = list(seen_ids)
    try:
        for i in range(
            0, len(ids), 500
        ):  # under SQLite's bound-variable limit: one IN list over it raised and lost every edge
            chunk = ids[i : i + 500]
            _erows = sdb.conn.execute(
                f"SELECT from_id, to_id, relation FROM artifact_edges WHERE from_id IN ({','.join('?' * len(chunk))})",
                tuple(chunk),
            ).fetchall()
            for _e in _erows:
                edges.append({"from": _e["from_id"], "to": _e["to_id"], "relation": _e["relation"]})
                targets.add(_e["to_id"])
    except Exception as e:
        if "no such table" not in str(e):  # a pre-041 store has no artifact_edges: normal, not a failure
            logger.warning("graph edges not sent to Cortex: %s", e)
    return edges, targets


def _cortex_graph_source_nodes(sdb, targets, seen_ids):
    """Source nodes for edge targets that resolve to an epistemic_source.

    Mutates seen_ids to include any source added (so callers can dedupe).
    """
    from empirica.core.sources import outgoing

    nodes: list[dict] = []
    _unknown = [t for t in targets if t and t not in seen_ids]
    if not _unknown:
        return nodes
    try:
        _rows: list = []
        _names: list[str] = []
        for _i in range(0, len(_unknown), 500):  # in chunks, like the edge query (1.18.9 second pass)
            _chunk = _unknown[_i : _i + 500]
            _cur = sdb.conn.execute(
                # visibility='local' is no-egress, as for the artifacts above (0f68032f #8); NULL reads as local (1.17.12 sweep).
                f"SELECT * FROM epistemic_sources WHERE id IN ({','.join('?' * len(_chunk))}) "
                "AND COALESCE(visibility, 'local') != 'local'",
                tuple(_chunk),
            )
            _names = [d[0] for d in _cur.description]
            _rows.extend(_cur.fetchall())
        for _raw in _rows:
            # sqlite3.Row or a plain tuple, whichever row factory the connection has (second sweep B8)
            _s = dict(_raw) if hasattr(_raw, "keys") else dict(zip(_names, _raw, strict=False))
            if _s["id"] in seen_ids:
                continue
            _sd = {"title": outgoing.text(_s["title"])}
            if _s.get("source_type"):
                _sd["source_type"] = _s["source_type"]
            if _s.get("description"):
                _sd["description"] = outgoing.text(_s["description"])
            # Cortex names a source node by its address or title; without these a registered source got a second
            # catalogue row per transaction (pass-1 audit). A web address only: a local path never leaves the machine.
            if str(_s.get("source_url") or "").startswith(("http://", "https://")):
                _address = outgoing.address(_s["source_url"])
                if _address:
                    _sd["source_url"] = _address
            if _s.get("visibility"):
                _sd["visibility"] = _s["visibility"]
            if _s.get("cortex_uuid"):
                _sd["cortex_uuid"] = _s["cortex_uuid"]
            nodes.append({"ref": _s["id"], "type": "source", "data": _sd})
            seen_ids.add(_s["id"])
    except Exception:
        pass
    return nodes


def _cortex_extract_transaction_graph(session_id):
    """Build {nodes, edges} for the transaction's FULL artifact set.

    Companion to _cortex_extract_transaction_delta: the flat delta carries the
    legacy 3 types for backward-compat; this graph carries the whole set
    (findings/unknowns/dead_ends/mistakes/assumptions/decisions + sources) plus
    edges, so Cortex's graph receiver (process_artifact_graph) embeds everything.
    Edges = per-artifact `attached_to` (any->goal) edges + the canonical artifact_edges
    rows. Wholly best-effort: any failure degrades to a partial/empty graph.
    """
    _sdb = None
    try:
        _tx_data = R.transaction_read()
        _tx_id = _tx_data.get("transaction_id", "") if _tx_data else ""
        if not _tx_id:
            return {}
        _sdb = _get_db_for_session(session_id)
        nodes, seen_ids, goal_edges = _cortex_graph_artifact_nodes(_sdb, _tx_id)
        if not nodes:
            return {}
        edges, targets = _cortex_graph_edges(_sdb, seen_ids)
        nodes += _cortex_graph_source_nodes(_sdb, targets, seen_ids)
        local = _cortex_local_source_ids(_sdb, set(targets) | {e["to"] for e in goal_edges})
        # a local target's id must not leave either: sources, artifacts and goals (1.17.9 sweep, third pass)
        edges = [e for e in goal_edges + edges if e["to"] not in local]
        return {"nodes": nodes, "edges": edges}
    except Exception:
        return {}
    finally:
        _close_quietly(_sdb)


def _postflight_resolve_blindspots(session_id) -> int:
    """Stage 5c helper: advance surfaced blindspots to acknowledged/dismissed.

    Best-effort — the blindspot machinery must never affect POSTFLIGHT. Returns
    the number of blindspot_events rows transitioned.
    """
    from empirica.core.blindspots import apply_blindspot_regret, resolve_blindspot_outcomes

    from ._workflow_shared import _get_db_for_session

    db = _get_db_for_session(session_id)
    try:
        resolved = resolve_blindspot_outcomes(db, session_id)
        # Then the regret pass: dismissed blindspots whose gap later bit (a mistake /
        # dead-end on the same goal after the dismissal) become the training label.
        regretted = apply_blindspot_regret(db, session_id)
        return resolved + regretted
    finally:
        # Same hazard as prevention detection: both callees write, the regret
        # pass queried a dropped table, and an unclosed connection with a
        # pending write holds sessions.db's lock for the rest of POSTFLIGHT.
        # close() discards anything uncommitted and releases it.
        db.close()


def _postflight_prevention_detection(session_id) -> int:
    """Stage 5c helper: advance ``exposed`` prevention_events (the positive mirror).

    An exposed anti-pattern prior that was acknowledged and did NOT lead to a
    same-subject failure within the observation window becomes ``prevented``; one
    that did becomes ``failed`` (a measured miss). Best-effort — the prevention
    machinery must never affect POSTFLIGHT. Returns rows advanced.
    """
    from empirica.core.prevention import apply_prevention_detection

    from ._workflow_shared import _get_db_for_session

    db = _get_db_for_session(session_id)
    try:
        return apply_prevention_detection(db, session_id)
    finally:
        # Never leave this connection open: under IMMEDIATE isolation a write it
        # still holds blocks every later stage of this same process.
        db.close()


def _write_auto_structural_edges(session_id, transaction_id) -> int:
    """Auto-edge (Gated Artifact-Graph map, work-stream 3): persist each
    artifact's structural edge to its goal in the canonical ``artifact_edges``
    table, so the local graph is connected with ZERO AI effort.

    The cortex-sync path already *computes* these ``attached_to`` (artifact→goal)
    edges but only ships them to cortex — they never land in the local table the
    walker / connectivity checks / retrospective read. This persists them
    locally. Idempotent via the PK ``(from_id, to_id, relation)``; best-effort
    (a pre-041 DB with no ``artifact_edges`` degrades to a no-op). Returns the
    number of edges ensured.
    """
    if not transaction_id:
        return 0
    _sdb = _get_db_for_session(session_id)
    _nodes, _seen, goal_edges = _cortex_graph_artifact_nodes(_sdb, transaction_id)
    if not goal_edges:
        return 0
    ensured = 0
    for _e in goal_edges:
        try:
            _sdb.conn.execute(
                "INSERT OR IGNORE INTO artifact_edges (from_id, to_id, relation) VALUES (?, ?, ?)",
                (_e["from"], _e["to"], _e["relation"]),
            )
            ensured += 1
        except Exception:
            continue
    try:
        _sdb.conn.commit()
    except Exception as e:
        logger.warning(f"auto structural edges: commit failed, {ensured} edge(s) not persisted: {e}")
        ensured = 0
    finally:
        _sdb.close()  # never leave a pending write holding the lock
    return ensured


def _cortex_read_calibration_summary(project_path: str | None = None) -> dict:
    """Read calibration summary from .breadcrumbs.yaml. Returns dict.

    Reads from project_path/.breadcrumbs.yaml when provided, falling back
    to Path.cwd() only when project_path is unset (last-resort path,
    matches the resolved_project_path that POSTFLIGHT itself uses).
    Avoids the CWD-dependence that caused the multi-.empirica misroute.
    """

    try:
        import yaml as _yaml

        _root = Path(project_path) if project_path else Path.cwd()
        _bcf = _root / ".breadcrumbs.yaml"
        if _bcf.exists():
            with open(_bcf) as _bf:
                _bcd = _yaml.safe_load(_bf) or {}
            _gc = _bcd.get("grounded_calibration", {})
            if _gc:
                return {
                    "calibration_score": _gc.get(
                        "_internal_calibration_score", _gc.get("holistic_calibration_score", 0.5)
                    ),
                    "observations": _gc.get("observations", 0),
                    "grounded_coverage": _gc.get("grounded_coverage", 0),
                }
    except Exception:
        pass
    return {}


def _extract_evidence_bundle(grounded_verification):
    """Pull a real EvidenceBundle out of the grounded_verification result.

    The bundle lives at grounded_verification['_internal_phases'][phase]
    ['_internal_bundle']. Prefers praxic > combined > noetic since praxic
    has the broadest evidence (code_quality, git, etc). Returns None if
    no bundle is available — caller falls back to empty bundle.
    """
    if not grounded_verification:
        return None
    phases = grounded_verification.get("_internal_phases", {})
    for phase_name in ("praxic", "combined", "noetic"):
        phase = phases.get(phase_name)
        if phase and phase.get("_internal_bundle") is not None:
            return phase["_internal_bundle"]
    return None


def _run_postflight_goal_criteria(session_id, transaction_id, evidence_bundle=None):
    """Evaluate active goals' success_criteria against POSTFLIGHT state.

    Bridge from goal-declared criteria → live POSTFLIGHT signal. Loads
    active criteria for the session, dispatches each to its registered
    evaluator (keyed on validation_method), persists is_met. Returns
    the goal_criteria response block, or None if nothing was evaluated.

    `evidence_bundle` should be the bundle collected during grounded
    verification (extracted via _extract_evidence_bundle). When None or
    when grounded_verification failed, an empty bundle is used —
    quality_gate evaluators that need named metrics will skip cleanly.
    """
    try:
        from empirica.core.post_test.collector import EvidenceBundle
        from empirica.core.post_test.criterion_evaluators import evaluate_goal_criteria

        bundle = evidence_bundle if evidence_bundle is not None else EvidenceBundle(session_id=session_id)
        block = evaluate_goal_criteria(
            session_id=session_id,
            evidence=bundle,
            transaction_id=transaction_id,
        )
        return block if block.get("evaluated", 0) > 0 else None
    except Exception as e:
        # Raised, not swallowed: _soft_run turns it into a POSTFLIGHT warning; returning None looked like "nothing to
        # evaluate" (0f68032f #9).
        logger.warning(f"Goal-criteria evaluation failed: {e}")
        raise


def _sync_unregistered_message(code: int, body_text: str) -> str | None:
    """The warning for cortex refusing a sync because it does not know the project, or None for any other answer.

    Cortex does not create a project from /v1/sync (register first is the contract); it answers 400 "Unknown project_id"."""
    if code == 400 and "unknown project_id" in (body_text or "").lower():
        return (
            "cortex sync dropped: cortex does not know this practice (400 Unknown project_id). "
            "Register it once with `empirica project-register`, then later POSTFLIGHTs sync."
        )
    return None


def _run_postflight_cortex_sync(session_id, reasoning, resolved_project_path):
    """Push this transaction's artifacts to remote Cortex.

    Each POSTFLIGHT is a sync boundary -- artifacts flow to the
    cloud intelligence layer at the natural measurement cadence. A sync for a practice cortex does not know is refused,
    not auto-created, and raised so POSTFLIGHT shows it.
    """
    unregistered = None

    try:
        from empirica.config.credentials_loader import get_credentials_loader

        # EITHER credential. Gating on api_key silently skipped this sync for a
        # seat authenticated by `empirica auth login` — the request below already
        # sends the value as a Bearer, so a token is a drop-in. Resolving here is
        # safe on the POSTFLIGHT path because the HTTP call is the next thing it
        # does; the refresh cost lands where the network cost already is.
        from empirica.core.auth.cortex_oauth import cortex_bearer

        _resolved = cortex_bearer(get_credentials_loader())
        _cortex_url = _resolved.get("url") or ""
        _cortex_key = _resolved.get("bearer") or ""
        if not (_cortex_url and _cortex_key):
            return

        import urllib.error
        import urllib.request

        _meta = _cortex_resolve_project_metadata(session_id)
        _sync_pid = _meta.get("project_id") or _cortex_resolve_project_id(session_id)
        _tx_delta = _cortex_extract_transaction_delta(session_id)
        _tx_graph = _cortex_extract_transaction_graph(session_id)
        _cal = _cortex_read_calibration_summary(resolved_project_path)

        _body = {
            "project_id": _sync_pid,
            "task_context": reasoning[:200] if reasoning else "",
            "calibration_summary": _cal,
            "delta": _tx_delta,
        }
        # Full-set graph payload — process_artifact_graph ingests the whole
        # artifact set + edges. Additive: delta stays for backward-compat;
        # the content-hash upsert on the receiver makes the overlap idempotent.
        if _tx_graph.get("nodes"):
            _body["graph"] = _tx_graph
        # Enrich with name + repo_url so Cortex's auto-create path on
        # unknown project_ids gets proper metadata instead of name=<UUID>.
        # Fix for the bulk-register / postflight-sync contamination bug
        # (v0.7.8 extension handoff EC-2).
        if _meta.get("name"):
            _body["name"] = _meta["name"]
        if _meta.get("repo_url"):
            from empirica.core.sources import outgoing

            _body["repo_url"] = outgoing.remote(_meta["repo_url"])
        _payload = json.dumps(_body).encode("utf-8")

        _req = urllib.request.Request(
            f"{_cortex_url.rstrip('/')}/v1/sync",
            data=_payload,
            headers={"Authorization": f"Bearer {_cortex_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(_req, timeout=5)
        except urllib.error.HTTPError as http_err:
            body_text = http_err.read().decode("utf-8", "replace") if hasattr(http_err, "read") else ""
            unregistered = _sync_unregistered_message(http_err.code, body_text) or (
                f"Cortex sync failed: HTTP {http_err.code}; this transaction did not reach Cortex"
            )
        logger.debug("Cortex sync push at POSTFLIGHT boundary")
    except Exception as e:
        # Any other failure was swallowed, so a sync that never happened looked like one that did (0f68032f #9).
        unregistered = unregistered or f"Cortex sync failed: {e}; this transaction did not reach Cortex"
    if unregistered:
        # Raised so _soft_run shows it as a POSTFLIGHT warning: the sync was dropped, and saying nothing made an
        # unregistered practice look synced (cortex D6, prop_ezqtrzl7hvag5j25rrh6wwxdhq).
        raise RuntimeError(unregistered)


def _postflight_publish_bus_event(session_id, transaction_id, vectors, deltas, internal_consistency):
    """Publish POSTFLIGHT_COMPLETE event on epistemic bus. Non-fatal."""
    try:
        from empirica.core.bus_persistence import wire_persistent_observers
        from empirica.core.epistemic_bus import EpistemicEvent, EventTypes, get_global_bus

        wire_persistent_observers(session_id=session_id)
        bus = get_global_bus()
        bus.publish(
            EpistemicEvent(
                event_type=EventTypes.POSTFLIGHT_COMPLETE,
                agent_id="claude-code",
                session_id=session_id,
                data={
                    "transaction_id": transaction_id,
                    "vectors": vectors,
                    "deltas": deltas,
                    "internal_consistency": internal_consistency,
                },
            )
        )
    except Exception as e:
        logger.debug(f"Bus publish (POSTFLIGHT) failed (non-fatal): {e}")


def _postflight_print_project_context(session_id):
    """Print project context summary for next session. Non-fatal."""
    try:
        db = _get_db_for_session(session_id)
        cursor = db.conn.cursor()
        cursor.execute("SELECT project_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        if row and row["project_id"]:
            breadcrumbs = db.bootstrap_project_breadcrumbs(row["project_id"], mode="session_start")
            db.close()
            if "error" not in breadcrumbs:
                print("\n📚 Project Context (for next session):")
                if breadcrumbs.get("findings"):
                    print(f"   Recent findings recorded: {len(breadcrumbs['findings'])}")
                if breadcrumbs.get("unknowns"):
                    unresolved = [u for u in breadcrumbs["unknowns"] if not u["is_resolved"]]
                    if unresolved:
                        print(f"   Unresolved unknowns: {len(unresolved)}")
        else:
            db.close()
    except Exception:
        pass


def _postflight_format_human_output(
    result, session_id, vectors, reasoning, deltas, trajectory_issues, grounded_verification
):
    """Print human-readable POSTFLIGHT output with project context."""
    if result["ok"]:
        print("✅ POSTFLIGHT assessment submitted successfully")
        print(f"   Session: {session_id[:8]}...")
        print(f"   Vectors: {len(vectors)} submitted")
        print("   Storage: Database + Git Notes")
        if reasoning:
            print(f"   Reasoning: {reasoning[:80]}...")
        if deltas:
            print(f"   Learning deltas: {len(deltas)} vectors changed")
        if grounded_verification:
            cal_score = _summary_score(grounded_verification)
            print(f"   Grounded calibration: {cal_score:.2f}")
            # Display evidence summary signals if available
            evidence_summary = grounded_verification.get("evidence_summary", {})
            signals = evidence_summary.get("signals", [])
            if signals:
                print("   Evidence signals:")
                for signal in signals:
                    print(f"     • {signal}")
        if trajectory_issues:
            print(f"\n⚠️  Trajectory issues detected: {len(trajectory_issues)}")
            for issue in trajectory_issues:
                print(f"   • {issue['pattern']}: {issue['description']}")
        # Soft failures (a refused Cortex sync among them) were in the JSON only: the human view dropped them (1.15.0 sweep).
        for warning in result.get("warnings") or []:
            print(f"⚠️  {warning if isinstance(warning, str) else json.dumps(warning, default=str)}")
    else:
        print(f"❌ {result.get('message', 'Failed to submit POSTFLIGHT assessment')}")

    _postflight_print_project_context(session_id)


def _near_miss_session(cursor, session_id: str) -> str | None:
    """A stored session_id exactly one edit away from this one, if any.

    The corruption vector is a pointer file holding a UUID with a single dropped
    character. Naming the real row turns "not found" into "here is the row you
    meant" — the difference between a message that misdirects and one that fixes.
    """
    from empirica.utils.session_resolver import within_one_edit

    if not session_id or len(session_id) < 12:
        return None

    try:
        rows = [
            r[0]
            for r in cursor.execute("SELECT session_id FROM sessions WHERE session_id LIKE ?", (session_id[:8] + "%",))
        ]
    except Exception:
        return None

    return next((c for c in rows if c and within_one_edit(str(c), session_id)), None)


def _session_not_found_message(cursor, session_id: str) -> str:
    msg = f"session {session_id!r} ({len(session_id)} chars) not found in project DB"
    near = _near_miss_session(cursor, session_id)
    if near:
        msg += (
            f"\n  A stored session differs by one character: {near!r} ({len(near)} chars).\n"
            "  The session row is almost certainly fine and the POINTER is malformed — "
            "check .empirica/active_transaction_*.json for a truncated id."
        )
    return msg


def _validate_postflight_preconditions(session_id: str) -> tuple[bool, str | None]:
    """Pre-mutation validation for POSTFLIGHT.

    Checks session row exists and resolves to a valid project context.
    Runs BEFORE any state mutation (transaction close, reflex write) so
    a precondition failure leaves the loop open and the user can fix
    context with project-switch.

    Returns (ok, error_msg). On success, error_msg is None.
    """
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            cursor = db.conn.cursor()
            cursor.execute(
                "SELECT project_id FROM sessions WHERE session_id = ?",
                (session_id,),
            )
            row = cursor.fetchone()
            if row is None:
                # Print the id IN FULL, and name the near-miss.
                #
                # This used to print `session_id[:8]`. Reported by cortex after a
                # malformed pointer file dropped one character from the LAST
                # segment of a UUID: the message printed the real session's
                # prefix, so everyone who read it checked whether that prefix
                # existed, found it intact and correctly bound, and concluded the
                # resolver was broken. Three practices searched the wrong
                # component.
                #
                # An error that identifies a record by a prefix cannot report a
                # mismatch occurring outside that prefix. It does not merely fail
                # to help — it reliably accuses the wrong thing, because the part
                # it shows IS correct.
                return False, _session_not_found_message(cursor, session_id)
            project_id = row[0]
            if not project_id:
                return False, (
                    f"session {session_id} has no project_id — run "
                    "'empirica project-switch <project>' before POSTFLIGHT"
                )
            return True, None
        finally:
            db.close()
    except Exception as e:
        # Validation failure shouldn't itself block POSTFLIGHT — fail open.
        # The downstream stages will still gracefully handle their errors
        # via the soft-warn wrappers below.
        return True, f"precondition check skipped ({type(e).__name__}: {e})"


def unregistered_sources_refusal(conn, session: str, since: float, exemptions) -> dict | None:
    """A refusal when documents produced in this transaction (recorded by the hook) are neither registered as sources
    nor exempted with a one-line reason, else None (goal 26056aa1, David 2026-12-03: prompt at the moment, check at
    POSTFLIGHT). Documents that arrived by shell are listed after the save instead (shell_arrivals), never refused."""
    from empirica.core.source_prompt import register_command, unregistered_produced

    exempt = {
        e["ref"]
        for e in (exemptions if isinstance(exemptions, list) else [])
        if isinstance(e, dict) and e.get("ref") and str(e.get("reason") or "").strip()
    }
    missing = [ref for ref in unregistered_produced(conn, session, since) if ref not in exempt]
    if not missing:
        return None
    commands = "\n".join(f"  {register_command(ref)}" for ref in missing)
    return {
        "unregistered": missing,
        "message": (
            f"{len(missing)} document(s) produced in this transaction are not registered as sources. Register each:\n"
            f"{commands}\nor, if one is not a source, list it under source_exemptions with a one-line reason: "
            '[{"ref": "<path or url>", "reason": "..."}]. Nothing was recorded; fix and submit again.'
        ),
    }


def shell_arrivals(conn, since: float) -> list[dict]:
    """Documents that arrived in the repository by shell (cp, mv, git mv, scripts, commits) since PREFLIGHT and are not
    sources, each with the command that registers it (or re-points the source of the file it was moved from). Listed,
    never refused: what arrived by shell is inferred from git and file times, and another session's commit or an old
    file edited in the window would read the same (goal 29e55107, 1.18.2 sweep)."""
    import shlex

    from empirica.core.source_prompt import arrived_in_repo, register_command, source_id_for

    out = []
    for path, old in arrived_in_repo(conn, since):
        old_id = source_id_for(conn, old) if old else None
        command = (
            f"empirica source-update --source-id {old_id} --url {shlex.quote(path)}"
            if old_id
            else register_command(path)
        )
        out.append({"path": path, "moved_from": old, "command": command})
    return out


def uncited_artifacts_refusal(conn, session_id: str, since: float, exemptions) -> dict | None:
    """With held citations on (goal 26056aa1): a refusal while search-tagged artifacts logged in this transaction link no
    source and are not exempted (an id prefix with a one-line reason under source_exemptions), else None."""
    from empirica.core.source_prompt import uncited_search_artifacts

    exempt = [
        str(e["ref"])
        for e in (exemptions if isinstance(exemptions, list) else [])
        # at least 8 characters, the prefix floor used elsewhere: 'a' would exempt about 1 in 16 artifacts (1.18.1 sweep)
        if isinstance(e, dict) and len(str(e.get("ref") or "")) >= 8 and str(e.get("reason") or "").strip()
    ]
    missing = [
        (k, i, t)
        for k, i, t in uncited_search_artifacts(conn, session_id, since)
        if not any(i.startswith(x) for x in exempt)
    ]
    ignored = [
        str(e.get("ref"))
        for e in (exemptions if isinstance(exemptions, list) else [])
        if isinstance(e, dict) and e.get("ref") and len(str(e.get("ref"))) < 8
    ]
    if not missing:
        return None
    lines = "\n".join(f"  {k} {i}: {t[:80]}" for k, i, t in missing)  # full ids: edges do not resolve a prefix
    example = (
        '  echo \'{"nodes": [{"ref": "s", "type": "source", "data": {"title": "<title>", "url": "<path or url>"}}], '
        '"edges": [{"from": "<artifact id>", "to": "s", "relation": "sourced_from"}]}\' | empirica log-artifacts -'
    )
    return {
        "uncited": [i for _k, i, _t in missing],
        "message": (
            f"This practice holds citations: {len(missing)} search-tagged artifact(s) logged in this transaction name no "
            f"source.\n{lines}\nLink each to what it came from (an existing source id works as the 'to' too):\n{example}\n"
            "or, if one came from no source, list it under source_exemptions with a one-line reason: "
            '[{"ref": "<artifact id, at least 8 characters>", "reason": "..."}]. Nothing was recorded; fix and submit again.'
            + (f" Ignored exemptions shorter than 8 characters: {', '.join(ignored)}." if ignored else "")
        ),
    }


def _held_citations_check(session_id: str, args) -> dict | None:
    """The held-citations refusal for this POSTFLIGHT when the practice turned it on, else None. Never raises."""
    try:
        from empirica.core.source_prompt import _db_practice_root, citations_held
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            root = _db_practice_root(db.conn)
            if root is None or not citations_held(root):
                return None
            row = db.conn.execute(
                "SELECT MAX(timestamp) FROM reflexes WHERE session_id = ? AND phase = 'PREFLIGHT'", (session_id,)
            ).fetchone()
            since = float(row[0]) if row and isinstance(row[0], (int, float)) else 0.0
            return uncited_artifacts_refusal(db.conn, session_id, since, getattr(args, "source_exemptions", None))
        finally:
            db.close()
    except Exception as e:
        print(f"⚠ POSTFLIGHT held-citations check did not run ({type(e).__name__}: {e})", file=sys.stderr)
        return None


def _produced_documents_check(session_id: str, args) -> dict | None:
    """The refusal for this POSTFLIGHT, or None. Window: since this session's latest PREFLIGHT. Never raises."""
    try:
        from empirica.data.session_database import SessionDatabase
        from empirica.utils.session_resolver import get_claude_session_id

        conversation = get_claude_session_id()
        if not conversation:
            # Outside Claude Code, or the conversation could not be told: nothing was recorded to check. Said, not silent.
            if os.environ.get("CLAUDECODE"):  # inside Claude Code an id is expected: its absence is worth saying
                print(
                    "⚠ POSTFLIGHT produced-documents check skipped: this conversation's id was not found",
                    file=sys.stderr,
                )
            return None
        db = SessionDatabase()
        try:
            row = db.conn.execute(
                "SELECT MAX(timestamp) FROM reflexes WHERE session_id = ? AND phase = 'PREFLIGHT'", (session_id,)
            ).fetchone()
            since = float(row[0]) if row and isinstance(row[0], (int, float)) else 0.0
            return unregistered_sources_refusal(db.conn, conversation, since, getattr(args, "source_exemptions", None))
        finally:
            db.close()
    except Exception as e:
        # Fail open (POSTFLIGHT must not break on its own check), but visibly (1.17.22 sweep B7/C7).
        print(f"⚠ POSTFLIGHT produced-documents check did not run ({type(e).__name__}: {e})", file=sys.stderr)
        return None


def _accepted_exemptions(exemptions) -> list[dict]:
    """The source exemptions a POSTFLIGHT can accept: a path, or an artifact ref of at least 8 characters (the gate ignores
    shorter ones), and a
    non-empty reason, capped at 500 characters since both land in the checkpoint and its git note (goal 8f534de8; 1.18.3
    sweep: refs the gate ignored were recorded as accepted)."""
    out = []
    for e in exemptions if isinstance(exemptions, list) else []:
        if not isinstance(e, dict):
            continue
        ref, reason = str(e.get("ref") or "").strip(), str(e.get("reason") or "").strip()
        # an artifact id needs 8 characters, as the citations gate requires; a document exemption names a path
        if (len(ref) >= 8 or "/" in ref) and reason:
            out.append({"ref": ref[:512], "reason": reason[:500]})
    return out


def _attach_subagent_transcripts(result: dict, session_id: str, output_format: str) -> None:
    """With capture listed (the default), the untriaged subagent transcripts of this transaction, after the save."""
    mode, found = _subagent_transcripts(session_id)
    if mode == "unreadable":
        result["subagent_transcripts"] = "unreadable"
        if output_format != "json":
            print(
                "Subagent transcripts could not be read, so none were listed or held (see the warning above).",
                file=sys.stderr,
            )
        return
    if mode != "listed" or not found:
        return
    result["subagent_transcripts"] = [{"id": i, "title": t} for i, t in found]
    if output_format != "json":
        print(
            f"Subagent transcripts to triage ({len(found)}): log what you verified, then source-update --review",
            file=sys.stderr,
        )
        for i, t in found:
            print(f"  {i[:8]}  {t}", file=sys.stderr)


def _attach_shell_arrivals(result: dict, session_id: str, output_format: str) -> None:
    """Documents that arrived by shell in this transaction and are not sources: listed after the save (1.18.2 sweep:
    advisory, since the inference can catch another session's files). Never raises."""
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            row = db.conn.execute(
                "SELECT MAX(timestamp) FROM reflexes WHERE session_id = ? AND phase = 'PREFLIGHT'", (session_id,)
            ).fetchone()
            since = float(row[0]) if row and isinstance(row[0], (int, float)) else 0.0
            found = shell_arrivals(db.conn, since) if since else []
        finally:
            db.close()
    except Exception as e:
        print(f"⚠ POSTFLIGHT shell-arrival check did not run ({type(e).__name__}: {e})", file=sys.stderr)
        return
    if not found:
        return
    result["unregistered_arrivals"] = found
    if output_format != "json":
        print("📄 Documents that arrived by shell in this transaction and are not sources (register the ones that are):",
              file=sys.stderr)  # fmt: skip
        for f in found:
            print(f"  {f['command']}", file=sys.stderr)


def _attach_web_source_candidates(result: dict, session_id: str, output_format: str) -> None:
    """Pages this transaction fetched that may be sources, ranked (goal 34b9961d): listed, never required. Never raises:
    a failure is said on stderr, POSTFLIGHT is already saved."""
    try:
        from empirica.core.web_sources import postflight_candidates
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            row = db.conn.execute(
                "SELECT MAX(timestamp) FROM reflexes WHERE session_id = ? AND phase = 'PREFLIGHT'", (session_id,)
            ).fetchone()
            since = float(row[0]) if row and isinstance(row[0], (int, float)) else 0.0
            found = postflight_candidates(db.conn, session_id, since) if since else []
        finally:
            db.close()
    except Exception as e:
        print(f"⚠ POSTFLIGHT web-source candidates not computed ({type(e).__name__}: {e})", file=sys.stderr)
        return
    if not found:
        return
    result["web_source_candidates"] = found
    if output_format != "json":
        print(
            "🌐 Pages fetched in this transaction that may be sources (link the ones the work rested on):",
            file=sys.stderr,
        )
        for c in found:
            near = f" before {c['near']['type']} {c['near']['id'][:8]}" if c.get("near") else ""
            print(f"  {c['url']}  [{', '.join(c['reasons']) or 'no signal'}]{near}", file=sys.stderr)


def _subagent_transcripts(session_id: str) -> tuple[str, list[tuple[str, str]]]:
    """(capture mode, untriaged transcripts of this session); ('unreadable', []) when they cannot be read.

    'off' was returned on any error, which is also what a practice that turned capture off looks like, so with held
    configured a broken read dropped the refusal without a word (silent-handler pass, goal 61da889f). 'unreadable' never
    refuses (POSTFLIGHT must not hang on its own error) but is said in the output."""
    try:
        from empirica.core.source_prompt import _db_practice_root, subagent_capture, untriaged_subagent_transcripts
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            root = _db_practice_root(db.conn)  # the connection: passing the object fell back to 'listed' (1.18.6 sweep)
            mode = subagent_capture(root) if root is not None else "listed"
            found = untriaged_subagent_transcripts(db.conn, session_id) if mode != "off" else []
        finally:
            db.close()
        return mode, found
    except Exception as e:
        logger.warning("subagent transcripts unreadable: %s", e)
        return "unreadable", []


def subagent_triage_refusal(found: list[tuple[str, str]], exemptions) -> dict | None:
    """With `subagents: {capture: held}`, POSTFLIGHT refuses while a subagent transcript of this transaction is neither
    triaged nor exempted (goal 3e1112c0)."""
    exempt = [
        str(e.get("ref"))
        for e in (exemptions if isinstance(exemptions, list) else [])
        if isinstance(e, dict) and len(str(e.get("ref") or "")) >= 8 and str(e.get("reason") or "").strip()
    ]
    open_ = [(i, t) for i, t in found if not any(i.startswith(x) for x in exempt)]
    if not open_:
        return None
    lines = "\n".join(f"  {i[:8]}  {t}" for i, t in open_)
    return {
        "untriaged": [{"id": i, "title": t} for i, t in open_],
        "message": (
            "This practice holds subagent triage (subagents: {capture: held}): the transcripts of subagents run in this "
            f"transaction are not triaged yet:\n{lines}\nRead each, log what you verified (or nothing), then: "
            "empirica source-update --source-id <id> --review valid. Or list it under source_exemptions with a reason. "
            "Nothing was recorded; submit again."
        ),
    }


def _refuse_on_sources(session_id: str, args, output_format: str) -> int | None:
    """Exit code 1 after printing the refusal when produced documents are unregistered, or (held citations on) when
    search-tagged artifacts name no source; None when POSTFLIGHT may proceed."""
    sources_refusal = _produced_documents_check(session_id, args)
    citations_refusal = None if sources_refusal else _held_citations_check(session_id, args)
    refusal = sources_refusal or citations_refusal
    if not refusal:
        mode, found = _subagent_transcripts(session_id)
        if mode == "held":
            refusal = subagent_triage_refusal(found, getattr(args, "source_exemptions", None))
    if not refusal:
        return None
    result = {
        "ok": False,
        "session_id": session_id,
        "message": refusal["message"],
        "persisted": False,
        "loop_state": "open",
    }
    if sources_refusal:
        result["unregistered_sources"] = sources_refusal["unregistered"]
    elif citations_refusal:
        result["uncited_artifacts"] = citations_refusal["uncited"]
    else:  # the subagent triage refusal carries the transcripts, not 'uncited' (1.18.6 second pass: a KeyError hid it)
        result["untriaged_subagent_transcripts"] = refusal.get("untriaged", [])
    if output_format == "json":
        print(json.dumps(result, indent=2))
    else:
        print(f"❌ {result['message']}")
    return 1


def handle_postflight_submit_command(args):
    """Handle postflight-submit command - AI-first with config file support.

    Pipeline restructure (#95 Issue 3):
      Stage 0: Pre-validation (no state mutation)
      Stages 1-4: Hard mutation (close transaction + write reflex)
      Stages 5-7: Soft mutation (downstream pipeline; failures collected as
                  warnings, never erase the reflex from stages 3-4)
    """
    try:
        from empirica.core.canonical.git_enhanced_reflex_logger import GitEnhancedReflexLogger

        # Stage 1: Parse and validate input
        parsed = _parse_postflight_input(args)
        session_id = parsed["session_id"]
        from ._workflow_shared import correct_session_binding

        correct_session_binding(session_id)  # a shared practice's stale binding names the clone's copy (c4714d29)
        vectors = parsed["vectors"]
        reasoning = parsed["reasoning"]
        output_format = parsed["output_format"]

        # Stage 0: Pre-validation — fail BEFORE any state mutation
        precondition_ok, precondition_error = _validate_postflight_preconditions(session_id)
        if not precondition_ok:
            result = {
                "ok": False,
                "session_id": session_id,
                "message": f"POSTFLIGHT pre-validation failed: {precondition_error}",
                "persisted": False,
                "error": precondition_error,
                "loop_state": "open",  # unchanged — user can fix and retry
            }
            if output_format == "json":
                print(json.dumps(result, indent=2))
            else:
                print(f"❌ {result['message']}")
            return 1  # a failed POSTFLIGHT exited 0 (0f68032f #5); nothing was written, the user can fix and retry

        refused = _refuse_on_sources(session_id, args, output_format)
        if refused is not None:
            return refused

        # warnings: collects soft-failures from stages 5-7
        warnings: list[dict] = []
        if precondition_error:  # validator skipped (not a fail) — log it
            warnings.append(
                {
                    "stage": "pre-validation",
                    "error_type": "skipped",
                    "error": precondition_error,
                }
            )

        try:
            logger_instance = GitEnhancedReflexLogger(session_id=session_id, enable_git_notes=True)

            internal_consistency, _consistency_basis = _internal_consistency(vectors)

            # Stage 2: Deltas
            preflight_vectors, deltas, trajectory_issues = _calculate_postflight_deltas(
                logger_instance, vectors, parsed["preflight_session_id"]
            )

            # ─── HARD MUTATION (stages 3-4) ───
            # Stage 3: Close transaction
            tx_info = _close_postflight_transaction(session_id)
            resolved_project_path = tx_info["resolved_project_path"]

            # Stage 4: Checkpoint
            # `adjudicate_claims=True` is passed ONLY here. The CHECK path calls the
            # same builder for artifact counts, and adjudicating there would force
            # every just-declared claim to `untested` before any praxic work could
            # test it (migration 062).
            retrospective = _build_retrospective(
                session_id,
                tx_info["transaction_id"],
                claim_adjudications=parsed.get("claims") or [],
                adjudicate_claims=True,
                falsifier_verdicts=parsed.get("falsifiers") or [],
            )
            postflight_coverage = parsed.get("coverage")
            checkpoint_id = logger_instance.add_checkpoint(
                phase="POSTFLIGHT",
                vectors=vectors,
                metadata={
                    "reasoning": reasoning,
                    "task_summary": reasoning or "Task completed",
                    "internal_consistency": internal_consistency,
                    "deltas": deltas,
                    "trajectory_issues": trajectory_issues,
                    "transaction_id": tx_info["transaction_id"],
                    "tool_call_count": tx_info["tool_call_count"],
                    # Persisted for the next PREFLIGHT's prior-tx feedback + the
                    # retrospective gate: work_type (mechanical-exemption) and
                    # phase_tool_counts (praxic_tool_calls = the "was there
                    # substantive praxic activity" signal). Both come from the
                    # already-loaded tx_info — no git read, no reordering.
                    "work_type": tx_info["work_type"],
                    # The exemptions this POSTFLIGHT accepted, with their reasons: auditable and countable (8f534de8).
                    "source_exemptions": _accepted_exemptions(getattr(args, "source_exemptions", None)),
                    "phase_tool_counts": tx_info["phase_tool_counts"],
                    "avg_turns_at_start": tx_info["avg_turns"],
                    "context_shifts": tx_info["context_shifts"]
                    if tx_info["context_shifts"].get("unsolicited_prompts", 0) > 0
                    else None,
                    "entity_context": tx_info["entity_context"] or None,
                    "tool_trace": tx_info["tool_trace"] if tx_info["tool_trace"] else None,
                    "retrospective": retrospective if retrospective else None,
                    # Phase 2 T3 — agent self-coverage (paper section 4.1).
                    # Informative; not gating. Persisted alongside the
                    # retrospective so future PREFLIGHTs can recall it.
                    "coverage": postflight_coverage if postflight_coverage else None,
                },
            )

            # ─── SOFT MUTATION (stages 5-7) — failures become warnings ───
            # Stage 5-pre: close the cascade row (completed_at + duration_ms) —
            # the DB-side counterpart of the Stage 3 transaction-file close.
            _soft_run("cascade_close", warnings, _postflight_close_cascade_row, session_id)

            # Stage 5: Bus + Sentinel
            _soft_run(
                "bus_publish",
                warnings,
                _postflight_publish_bus_event,
                session_id,
                tx_info["transaction_id"],
                vectors,
                deltas,
                internal_consistency,
            )
            # Stage 5b: Auto-edges — persist each artifact's structural goal-edge
            # to artifact_edges so the local graph is connected with zero AI
            # effort (Gated Artifact-Graph map, work-stream 3). Runs BEFORE the
            # grounded verification below so the edges are counted this tx.
            _soft_run(
                "auto_structural_edges",
                warnings,
                _write_auto_structural_edges,
                session_id,
                tx_info["transaction_id"],
            )

            # Stage 5c: Blindspot outcomes — advance surfaced blindspots to
            # acknowledged/dismissed based on whether their flagged task got
            # engaged this session (the POSTFLIGHT learning half). Fail-open.
            _soft_run("blindspot_outcomes", warnings, _postflight_resolve_blindspots, session_id)

            # Stage 5c (positive polarity): Prevention detection — advance exposed
            # anti-pattern priors to prevented/failed (the measured inverse of the
            # regret loop). Fail-open. See PREVENTION_MEASUREMENT_SPEC.md.
            _soft_run("prevention_detection", warnings, _postflight_prevention_detection, session_id)

            # Stage 6: Beliefs + Grounded verification + Storage pipeline
            _soft_run(
                "beliefs_export",
                warnings,
                _run_postflight_beliefs_and_exports,
                session_id,
                preflight_vectors,
                vectors,
            )
            grounded_verification = _soft_run(
                "grounded_verification",
                warnings,
                _run_grounded_verification,
                session_id,
                vectors,
                tx_info["phase_tool_counts"],
                tx_info["work_context"],
                tx_info["work_type"],
                tx_info["transaction_id"],
                project_path=resolved_project_path,
                edited_files=tx_info.get("edited_files"),
                tx_meta={"goal_ids": tx_info.get("goal_ids"), "criticality": tx_info.get("criticality")},
            )
            goal_criteria_block = _soft_run(
                "goal_criteria",
                warnings,
                _run_postflight_goal_criteria,
                session_id,
                tx_info["transaction_id"],
                _extract_evidence_bundle(grounded_verification),
            )
            # Detached: the ~5.7s storage pipeline (embeds + global sync) runs
            # off the response critical path via _postflight_storage_worker.
            # Falls back to synchronous inside the spawn helper if it can't
            # detach, so the work is never dropped.
            _soft_run(
                "storage_pipeline",
                warnings,
                _spawn_detached_storage_pipeline,
                session_id=session_id,
                vectors=vectors,
                deltas=deltas,
                reasoning=reasoning,
                grounded_verification=grounded_verification,
                checkpoint_id=checkpoint_id,
                project_path=resolved_project_path,
            )

            # Stage 7: Compliance + Result
            compliance_outcome = _soft_run(
                "compliance_check",
                warnings,
                _run_postflight_compliance,
                session_id,
                tx_info["transaction_id"],
                tx_info["work_type"],
                resolved_project_path,
                tx_info.get("edited_files"),
            )
            if compliance_outcome:
                compliance_result, compliance_error = compliance_outcome
            else:
                compliance_result, compliance_error = None, None

            result = _build_postflight_result(
                session_id=session_id,
                internal_consistency=internal_consistency,
                deltas=deltas,
                trajectory_issues=trajectory_issues,
                grounded_verification=grounded_verification,
                compliance_result=compliance_result,
                compliance_error=compliance_error,
                postflight_grounded_vectors=parsed["grounded_vectors"],
                postflight_grounded_rationale=parsed["grounded_rationale"],
                postflight_coverage=parsed.get("coverage"),
                vectors=vectors,
                resolved_project_path=resolved_project_path,
                goal_criteria=goal_criteria_block,
            )
            if retrospective:
                result["retrospective"] = retrospective
            _soft_run(
                "cortex_sync",
                warnings,
                _run_postflight_cortex_sync,
                session_id,
                reasoning,
                resolved_project_path,
            )
            if warnings:
                # Soft-failures: visible to AI without erasing the closed loop. Attached after the sync, so a sync
                # warning is kept (it was added to the list after the list had been attached only when non-empty).
                result["warnings"] = warnings

        except Exception as e:
            logger.error(f"Failed to save postflight assessment: {e}")
            result = {
                "ok": False,
                "session_id": session_id,
                "message": f"Failed to save POSTFLIGHT assessment: {e!s}",
                "persisted": False,
                "error": str(e),
            }

        # Auto-push CODE, if this project opted in. A closed transaction is a coherent
        # unit, which is what a backup boundary wants — see empirica/core/auto_push.py
        # for why session_end is deliberately not a trigger.
        #
        # Wrapped because a backup convenience must never be able to fail a POSTFLIGHT:
        # the measurement is the point and the push is the extra. But the failure is
        # REPORTED rather than swallowed, because a trigger that fires and pushes
        # nothing in silence is the exact defect this feature exists to remove.
        try:
            from empirica.cli.command_handlers.sync_commands import _get_workspace_root, _load_sync_config
            from empirica.core.auto_push import auto_push
            from empirica.core.auto_push import render as _render_push

            _push_outcome = auto_push(Path(_get_workspace_root()), _load_sync_config(), "postflight")
            result["auto_push"] = _push_outcome
            _line = _render_push(_push_outcome)
            if _line and output_format != "json":
                print(_line, file=sys.stderr)
        except Exception as e:
            logger.warning(f"auto-push skipped: {e}")
            result["auto_push"] = {"outcome": "error", "pushed": False, "reason": str(e)[:200]}
            if output_format != "json":
                print(f"⚠️  auto-push errored (POSTFLIGHT unaffected): {e}", file=sys.stderr)

        if result.get("ok") is not False:
            _attach_shell_arrivals(result, session_id, output_format)
            _attach_subagent_transcripts(result, session_id, output_format)
            _attach_web_source_candidates(result, session_id, output_format)

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            _postflight_format_human_output(
                result,
                session_id,
                vectors,
                reasoning,
                deltas if "deltas" in dir() else {},
                trajectory_issues if "trajectory_issues" in dir() else [],
                grounded_verification if "grounded_verification" in dir() else None,
            )

        return 1 if result.get("ok") is False else None  # the save failed: say so in the exit status too (#5)

    except Exception as e:
        handle_cli_error(e, "Postflight submit", getattr(args, "verbose", False))
