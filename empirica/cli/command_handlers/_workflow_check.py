"""CHECK phase — gate the noetic → praxic transition with vector + drift evidence."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from empirica.utils.session_resolver import InstanceResolver as R

from ..cli_utils import handle_cli_error, parse_json_safely
from ._workflow_shared import (
    _auto_bootstrap,
    _build_retrospective,
    _build_weave_guidance,
    _check_bootstrap_status,
    _get_db_for_session,
    _numeric,
    _parse_workflow_input,
    _resolve_and_validate_session,
    register_window_falsifiers,
)

logger = logging.getLogger(__name__)


def _check_patterns_for_warnings(project_id, config_data, checkpoints, current_vectors, suggestions):
    """Check current approach against known failure patterns. Returns warnings or None."""
    if not project_id:
        return None
    try:
        from empirica.core.qdrant.pattern_retrieval import check_against_patterns

        approach = None
        if config_data:
            approach = config_data.get("approach") or config_data.get("reasoning")
        if not approach and checkpoints:
            approach = checkpoints[0].get("metadata", {}).get("reasoning")
        warnings = check_against_patterns(project_id, approach or "", current_vectors)
        if warnings and warnings.get("has_warnings"):
            for de in warnings.get("dead_end_matches", []):
                suggestions.append(
                    f"⚠️ Similar to dead end: {de.get('approach', '')[:50]}... (why: {de.get('why_failed', '')[:50]})"
                )
            if warnings.get("mistake_risk"):
                suggestions.append(f"⚠️ {warnings['mistake_risk']}")
        return warnings
    except Exception:
        return None


def _profile_base_thresholds(loader) -> dict:
    """The know and uncertainty bars of the profile the loader has loaded.

    Only the `default` profile defines `ready_know_threshold`; every other profile carries the know bar under its legacy name,
    `ready_confidence_threshold` (cascade_styles.yaml marks it the deprecated alias). Reading the new name alone missed for every
    non-default profile, applied a hardcoded 0.70, and logged it as the profile's own value.
    """
    from empirica.config.threshold_loader import ready_know_bar

    return {
        "ready_know_threshold": ready_know_bar(loader, 0.70),
        "ready_uncertainty_threshold": loader.get("cascade.ready_uncertainty_threshold", 0.35),
    }


def _compute_check_decision(confidence: float, drift: float, unknowns_count: int) -> tuple:
    """Compute CHECK gate decision from confidence, drift, and unknowns.

    Returns (decision, strength, reasoning, suggestions).
    """
    if confidence >= 0.70:
        if drift > 0.3 or unknowns_count > 5:
            return (
                "proceed",
                "moderate",
                f"Readiness sufficient, but {unknowns_count} unknowns and drift ({drift:.2f}) suggest caution",
                [
                    "Readiness met - you may proceed",
                    f"Be aware: {unknowns_count} unknowns remain and drift is {drift:.2f}",
                ],
            )
        return (
            "proceed",
            "strong",
            f"Readiness strong, low drift ({drift:.2f}), {unknowns_count} unknowns",
            ["Evidence supports proceeding to action phase"],
        )
    if unknowns_count > 5 or drift > 0.3:
        return (
            "investigate",
            "strong",
            f"Readiness insufficient with {unknowns_count} unknowns and drift ({drift:.2f}) - investigation required",
            ["More investigation needed before proceeding", f"Address {unknowns_count} unknowns to increase readiness"],
        )
    return (
        "investigate",
        "moderate",
        f"Readiness insufficient, but only {unknowns_count} unknowns and drift ({drift:.2f}) - investigate to validate",
        ["Investigate further or recalibrate your assessment", "Evidence doesn't fully explain low readiness"],
    )


def _check_cmd_parse_inputs(args):
    """Parse CHECK command inputs from config/stdin/CLI flags.

    Returns dict with session_id, cycle, round_num, verbose, explicit_confidence,
    config_data, output_format.
    """
    config_data, output_format = _parse_workflow_input(args, "CHECK")

    session_id = getattr(args, "session_id", None) or (config_data.get("session_id") if config_data else None)
    cycle = getattr(args, "cycle", None) or (config_data.get("cycle") if config_data else None)
    round_num = getattr(args, "round", None) or (config_data.get("round") if config_data else None)
    verbose = getattr(args, "verbose", False) or (config_data.get("verbose", False) if config_data else False)
    # The --confidence flag is documented and registered, and was never read here: accepted, discarded, no error. The flag wins over
    # the payload (like the other inputs); `is not None` because 0.0 is a real value.
    cli_confidence = getattr(args, "confidence", None)
    explicit_confidence = (
        cli_confidence if cli_confidence is not None else (config_data.get("confidence") if config_data else None)
    )
    if explicit_confidence is not None and not (
        isinstance(explicit_confidence, (int, float))
        and not isinstance(explicit_confidence, bool)
        and 0.0 <= explicit_confidence <= 1.0
    ):
        # It becomes the readiness the decision runs on, and `nan` would reach the result as invalid JSON.
        from empirica.cli.cli_utils import InvalidInputError

        raise InvalidInputError(f"confidence must be a number between 0 and 1, got {explicit_confidence!r}")
    # Per-claim grounding (migration 062). Optional — a CHECK without claims
    # behaves exactly as before.
    claims = (config_data.get("claims") if config_data else None) or []
    if not isinstance(claims, list):
        claims = []
    falsifiers = (config_data.get("falsifiers") if config_data else None) or []
    if not isinstance(falsifiers, list):
        falsifiers = []

    return {
        "session_id": session_id,
        "cycle": cycle,
        "round_num": round_num,
        "verbose": verbose,
        "explicit_confidence": explicit_confidence,
        "config_data": config_data,
        "output_format": output_format,
        "claims": claims,
        "falsifiers": falsifiers,
    }


def _check_cmd_compute_drift(baseline_vectors, checkpoints):
    """Calculate drift from baseline using latest checkpoint.

    Returns (current_vectors, drift, deltas).
    """
    if not checkpoints:
        current_vectors = baseline_vectors
        drift = 0.0
        deltas = {k: 0.0 for k in baseline_vectors if isinstance(baseline_vectors.get(k), (int, float))}
        return current_vectors, drift, deltas

    current_vectors = checkpoints[0].get("vectors", {})
    deltas = {}
    drift_sum = 0.0
    drift_count = 0

    for key in ["know", "uncertainty", "engagement", "impact", "completion"]:
        before, now = _numeric(baseline_vectors.get(key)), _numeric(current_vectors.get(key))
        if before is not None and now is not None:  # a vector unassessed on either side has no delta
            delta = now - before
            deltas[key] = delta
            drift_sum += abs(delta)
            drift_count += 1

    drift = drift_sum / drift_count if drift_count > 0 else 0.0
    return current_vectors, drift, deltas


def _check_cmd_load_evidence(db, session_id):
    """Load findings and unknowns from database.

    Returns (findings, unknowns, project_id).
    """
    try:
        session_data = db.get_session(session_id)
        project_id = session_data.get("project_id") if session_data else None

        if project_id:
            findings_list = db.breadcrumbs.get_project_findings(project_id)
            unknowns_list = db.breadcrumbs.get_project_unknowns(project_id, resolved=False)
            findings = [{"finding": f.get("finding", ""), "impact": f.get("impact")} for f in findings_list]
            unknowns = [u.get("unknown", "") for u in unknowns_list]
        else:
            findings, unknowns = [], []
    except Exception as e:
        logger.warning(f"Could not load findings/unknowns: {e}")
        findings, unknowns, project_id = [], [], None

    return findings, unknowns, project_id


def _check_readiness(explicit_confidence, uncertainty):
    """The number the legacy `check` decision runs on: the caller's asserted confidence, else the complement of uncertainty.

    This is an input to the decision, not something reported as a measurement; reporting it as `confidence` was the relabelling.
    With neither an asserted confidence nor an assessed uncertainty it is 0.0: nothing was assessed, so it must not read as ready."""
    if explicit_confidence is not None:
        return explicit_confidence
    return 0.0 if uncertainty is None else 1.0 - uncertainty


def _legacy_check_confidence_fields(explicit_confidence, claims_block):
    """The confidence-related keys of the legacy `check` result: `confidence` only when the caller supplied one (information a
    derived `1 - uncertainty` never was), plus `claim_confidence`, null when no claim was declared."""
    fields = {} if explicit_confidence is None else {"confidence": explicit_confidence}
    fields["claim_confidence"] = _claim_confidence_block(claims_block)
    return fields


def _claim_confidence_block(claims_block):
    """The labelled claim_confidence block from a claims echo (value, claims, rates, self_graded, assumes), or None when no claim was
    declared. The whole block, not a bare float: a number alone would drop the caveats that it is self-graded and assumes independence."""
    if not isinstance(claims_block, dict):
        return None
    return claims_block.get("claim_confidence") or None


def _check_declare_claims(session_id, transaction_id, claims):
    """Persist claims declared at CHECK; return the echo block (or None).

    Shared by BOTH check paths. `check-submit` routes to
    ``handle_check_submit_command`` and the `check` alias routes to
    ``handle_check_command`` — wiring only one of them is how a feature ships
    looking complete and writes nothing, which is exactly what happened on the
    first attempt here: unit tests passed against the core module while the live
    verb stored zero rows.

    Fail-soft: an advisory record must never be able to block the noetic→praxic
    gate. Fail-soft is also what HID the mis-wiring, so the debug log line is the
    only thing standing between a silent no-op and a diagnosable one — keep it.
    """
    if not claims:
        return None
    db = None
    try:
        from empirica.core import claims as _claims

        db = _get_db_for_session(session_id)
        declared, skipped = _claims.declare_reporting(
            db, session_id=session_id, transaction_id=transaction_id, claims=claims
        )
        block = _claims.summarize_for_check(declared, skipped=skipped, submitted=len(claims))
        if block is not None and declared:
            # How likely the declared claims all hold, from their grounding and how often such claims held: information the
            # uncertainty vector does not contain. Advisory, self-graded, and it says so.
            block["claim_confidence"] = _claims.claim_confidence(declared, _claims.hold_rates(db))
        return block
    except Exception as e:
        logger.debug(f"claim declaration skipped: {e}")
        return None
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                pass


def handle_check_command(args):
    """
    Handle CHECK command - Evidence-based mid-session grounding

    Auto-loads PREFLIGHT baseline, current checkpoint, and accumulated
    findings/unknowns. Returns evidence-based decision, drift analysis,
    and reasoning.
    """
    db = None
    try:
        import sys
        import time

        from empirica.core.canonical.git_enhanced_reflex_logger import GitEnhancedReflexLogger

        inputs = _check_cmd_parse_inputs(args)
        session_id = inputs["session_id"]

        if not session_id:
            print(json.dumps({"ok": False, "error": "session_id is required"}))
            sys.exit(1)

        db = _get_db_for_session(session_id)
        git_logger = GitEnhancedReflexLogger(session_id=session_id, enable_git_notes=True)

        # 1. Load PREFLIGHT baseline
        preflight = db.get_preflight_vectors(session_id)
        if not preflight:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "No PREFLIGHT found for session",
                        "hint": "Run PREFLIGHT first to establish baseline",
                    }
                )
            )
            sys.exit(1)

        baseline_vectors = preflight.get("vectors", preflight) if isinstance(preflight, dict) else preflight

        # 2. Compute drift
        checkpoints = git_logger.list_checkpoints(limit=1)
        current_vectors, drift, deltas = _check_cmd_compute_drift(baseline_vectors, checkpoints)

        # 3. Load evidence
        findings, unknowns, project_id = _check_cmd_load_evidence(db, session_id)
        findings_count = len(findings)
        unknowns_count = len(unknowns)
        uncertainty = _gate_vector(current_vectors, "uncertainty", None)

        readiness = _check_readiness(inputs["explicit_confidence"], uncertainty)

        # 4. Gate logic
        decision, strength, reasoning, suggestions = _compute_check_decision(readiness, drift, unknowns_count)
        drift_level = "high" if drift > 0.3 else ("medium" if drift > 0.1 else "low")

        _check_patterns_for_warnings(project_id, inputs["config_data"], checkpoints, current_vectors, suggestions)

        # 5. A probe persists nothing. It used to write a CHECK reflex with the transaction id, which the Sentinel accepts
        # as the CHECK, and to declare claims and falsifiers for the window, so "see whether I would pass" certified the
        # transaction (0f68032f #2). Gating is check-submit's job.
        checkpoint_id = None
        claims_block: dict = {}
        falsifiers_block: dict = {}

        # 6. Build result
        result = {
            "ok": True,
            "session_id": session_id,
            "checkpoint_id": checkpoint_id,
            "persisted": False,  # a probe: nothing stored, nothing certified; use check-submit to gate
            "decision": decision,
            "suggestion_strength": strength,
            **_legacy_check_confidence_fields(inputs["explicit_confidence"], claims_block),
            "drift_analysis": {
                "overall_drift": drift,
                "drift_level": drift_level,
                "baseline": baseline_vectors,
                "current": current_vectors,
                "deltas": deltas,
            },
            "evidence": {"findings_count": findings_count, "unknowns_count": unknowns_count},
            "claims": claims_block,
            "falsifiers": falsifiers_block,
            "investigation_progress": {
                "cycle": inputs["cycle"],
                "round": inputs["round_num"],
                "total_checkpoints": len(git_logger.list_checkpoints(limit=100)),
            },
            "recommendation": {
                "type": "suggestive",
                "message": reasoning,
                "suggestions": suggestions,
                "note": "This is an evidence-based suggestion. Override if task context warrants it.",
            },
            "pattern_warnings": None,
            "timestamp": time.time(),
        }

        if inputs["verbose"]:
            result["evidence"]["findings"] = findings
            result["evidence"]["unknowns"] = unknowns

        if inputs["output_format"] == "json":
            print(json.dumps(result, indent=2))
        else:
            print("\n🔍 CHECK - Mid-Session Grounding")
            print("=" * 70)
            print(f"Session: {session_id}")
            print(f"Decision: {decision.upper()} ({strength} suggestion)")
            print(f"\n📊 Drift Analysis:\n   Overall drift: {drift:.2%} ({drift_level})")
            print(f"   Know: {deltas.get('know', 0):+.2f}\n   Uncertainty: {deltas.get('uncertainty', 0):+.2f}")
            print(f"   Completion: {deltas.get('completion', 0):+.2f}")
            print(f"\n📚 Evidence:\n   Findings: {findings_count}\n   Unknowns: {unknowns_count}")
            print(f"\n💡 Recommendation:\n   {reasoning}")
            for suggestion in suggestions:
                print(f"   • {suggestion}")

    except Exception as e:
        handle_cli_error(e, "CHECK", getattr(args, "verbose", False))
    finally:
        # The handle lived for the whole 140-line handler and was never closed,
        # on the success path, the early exits and the error path alike. A
        # finally covers all three, including sys.exit, which passes through it.
        if db is not None:
            try:
                db.close()
            except Exception as exc:
                logger.debug("db close failed: %s", exc)


def _check_parse_inputs(args):
    """Parse and resolve CHECK inputs from config/stdin/CLI flags.

    Returns a dict with keys: session_id, vectors, decision, reasoning, cycle,
    output_format.
    """
    config_data, output_format = _parse_workflow_input(args, "CHECK")

    if config_data:
        session_id = config_data.get("session_id") or getattr(args, "session_id", None)
        vectors = config_data.get("vectors")
        decision = config_data.get("decision")
        reasoning = config_data.get("reasoning", "")
        config_data.get("approach", reasoning)
    else:
        session_id = args.session_id
        vectors = parse_json_safely(args.vectors) if isinstance(args.vectors, str) else args.vectors
        decision = args.decision
        reasoning = args.reasoning
        getattr(args, "approach", reasoning)
        output_format = getattr(args, "output", "human")
    cycle = getattr(args, "cycle", 1)

    # Auto-resolve session_id
    if not session_id:
        try:
            session_id = R.session_id()
        except Exception:
            pass

    session_id = _resolve_and_validate_session(session_id, "CHECK")

    # Per-claim grounding (migration 062). Optional — a CHECK without claims
    # behaves exactly as before.
    _claims_in = (config_data.get("claims") if config_data else None) or []
    if not isinstance(_claims_in, list):
        _claims_in = []
    _falsifiers_in = (config_data.get("falsifiers") if config_data else None) or []
    if not isinstance(_falsifiers_in, list):
        _falsifiers_in = []

    return {
        "session_id": session_id,
        "vectors": vectors,
        "decision": decision,
        "reasoning": reasoning,
        "cycle": cycle,
        "output_format": output_format,
        "claims": _claims_in,
        "falsifiers": _falsifiers_in,
    }


def _gate_vector(vectors, name, default):
    """A vector the bootstrap gate can compare: the number sent, else `default` (which triggers nothing).

    The gate reads the raw payload, where an unassessed vector arrives as null (or as text). Comparing that raised TypeError and
    errored the whole CHECK; "did not assess" must behave like an absent key."""
    value = _numeric(vectors.get(name)) if isinstance(vectors, dict) else None
    return default if value is None else value


def _check_bootstrap_gate(session_id, vectors):
    """Ensure project context is loaded before CHECK.

    Returns (bootstrap_status, bootstrap_result).
    bootstrap_result is None when no re-bootstrap was needed.
    """
    import sys as _sys

    bootstrap_status = _check_bootstrap_status(session_id)
    bootstrap_result = None

    # Parse vectors early to check for reground triggers
    _vectors_for_check = vectors
    if isinstance(_vectors_for_check, str):
        _vectors_for_check = parse_json_safely(_vectors_for_check)
    if isinstance(_vectors_for_check, dict) and "vectors" in _vectors_for_check:
        _vectors_for_check = _vectors_for_check["vectors"]

    context_val = _gate_vector(_vectors_for_check, "context", 0.7)
    uncertainty_val = _gate_vector(_vectors_for_check, "uncertainty", 0.3)

    needs_reground = False
    reground_reason = None
    if not bootstrap_status.get("has_bootstrap"):
        needs_reground = True
        reground_reason = "initial bootstrap"
    elif context_val < 0.5:
        needs_reground = True
        reground_reason = f"low context ({context_val:.2f} < 0.50)"
    elif uncertainty_val > 0.6:
        needs_reground = True
        reground_reason = f"high uncertainty ({uncertainty_val:.2f} > 0.60)"

    if needs_reground:
        print(f"\U0001f504 Auto-running project-bootstrap ({reground_reason})...", file=_sys.stderr)
        bootstrap_result = _auto_bootstrap(session_id)

        if bootstrap_result.get("ok"):
            print(f"\u2705 Bootstrap complete: project_id={bootstrap_result.get('project_id')}", file=_sys.stderr)
        else:
            print(f"\u26a0\ufe0f  Bootstrap failed: {bootstrap_result.get('error', 'unknown')}", file=_sys.stderr)
            print("   CHECK will proceed but vectors may be hollow.", file=_sys.stderr)

    return bootstrap_status, bootstrap_result


def _check_get_round_and_history(session_id, args, transaction_id=None):
    """Get the next CHECK round number and previous CHECK vectors.

    Rounds belong to the transaction: counted over the whole session, the max-rounds and plateau overrides fired on the
    first CHECK of any later transaction (0f68032f #3). The transaction alone, not transaction AND session, because a
    transaction can outlive a compaction and span sessions. With no transaction id the session is the only window left.

    Returns (round_num, previous_check_vectors).
    """
    previous_check_vectors = []
    scope, scope_id = ("transaction_id", transaction_id) if transaction_id else ("session_id", session_id)
    try:
        db = _get_db_for_session(session_id)
        cursor = db.conn.cursor()
        cursor.execute(
            f"""
            SELECT COUNT(*) FROM reflexes
            WHERE {scope} = ? AND phase = 'CHECK'
        """,
            (scope_id,),
        )
        check_count = cursor.fetchone()[0]
        round_num = check_count + 1

        if check_count > 0:
            cursor.execute(
                f"""
                SELECT engagement, know, do, context, clarity, coherence,
                       signal, density, state, change, completion, impact, uncertainty
                FROM reflexes
                WHERE {scope} = ? AND phase = 'CHECK'
                ORDER BY timestamp DESC
                LIMIT 3
            """,
                (scope_id,),
            )
            rows = cursor.fetchall()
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
            for row in rows:
                prev_vectors = {}
                for i, name in enumerate(vector_names):
                    if row[i] is not None:
                        prev_vectors[name] = row[i]
                if prev_vectors:
                    previous_check_vectors.append(prev_vectors)
        db.close()
    except Exception:
        round_num = getattr(args, "round", 1)

    return round_num, previous_check_vectors


def _check_normalize_vectors(vectors):
    """Normalize vectors into a flat dict of 13 canonical keys.

    Accepts flat dict, structured dict with foundation/comprehension/execution
    groups, wrapped {vectors: {...}}, or JSON string.

    Returns the normalized flat dict.
    Raises ValueError if vectors is not a dict after normalization.
    """
    if isinstance(vectors, str):
        vectors = parse_json_safely(vectors)

    if isinstance(vectors, dict) and "vectors" in vectors and isinstance(vectors.get("vectors"), dict):
        vectors = vectors["vectors"]

    if isinstance(vectors, dict) and any(k in vectors for k in ("foundation", "comprehension", "execution")):
        flat = {}
        for k in ("engagement", "uncertainty"):
            if k in vectors:
                flat[k] = vectors[k]
        flat.update(vectors.get("foundation") or {})
        flat.update(vectors.get("comprehension") or {})
        flat.update(vectors.get("execution") or {})
        vectors = flat

    if not isinstance(vectors, dict):
        raise ValueError("Vectors must be a dictionary")

    return vectors


def _check_load_dynamic_thresholds(session_id):
    """Compute dynamic readiness thresholds from Brier score calibration.

    Returns (ready_know_threshold, ready_uncertainty_threshold, dynamic_thresholds_info).
    dynamic_thresholds_info is None when only static defaults are used.
    """
    ready_know_threshold = 0.70
    ready_uncertainty_threshold = 0.35
    dynamic_thresholds_info = None
    profile_base_thresholds = None
    # What the verdict rests on, reported with it. A gated practitioner was told
    # an inflation had been applied and never the value they failed against, nor
    # that `work_type: audit` had selected a 0.20 gate (empirica-cortex,
    # prop_vv5u7l4pr5b6bkfrnbjl4xqhg4): a verdict nobody could check or reconstruct.
    basis: dict[str, Any] = {"cascade_profile": "default", "base_source": "default"}

    # Profile-aware baselines
    try:
        cascade_profile = None
        tx_id = R.transaction_id()
        if tx_id:
            tx_data = R.transaction_read()
            if tx_data:
                cascade_profile = tx_data.get("cascade_profile")
        if cascade_profile and cascade_profile != "default":
            from empirica.config.threshold_loader import ThresholdLoader

            loader = ThresholdLoader.get_instance()
            if loader.load_profile(cascade_profile):
                profile_base_thresholds = _profile_base_thresholds(loader)
                ready_uncertainty_threshold = profile_base_thresholds["ready_uncertainty_threshold"]
                basis.update(cascade_profile=cascade_profile, base_source=f"cascade profile '{cascade_profile}'")
                logger.info(f"CHECK using cascade profile '{cascade_profile}' baselines: {profile_base_thresholds}")
    except Exception:
        pass

    # Calibration-config override (practice → global): explicit per-practice/global
    # tuning becomes the BASE gate; Brier still tightens on top. Fail-safe — a
    # missing/bad calibration.yaml leaves the default 0.35 untouched.
    try:
        from empirica.core.calibration_config import override_thresholds

        _cal = override_thresholds(R.project_path())
        if "ready_uncertainty" in _cal:
            ready_uncertainty_threshold = _cal["ready_uncertainty"]
            profile_base_thresholds = dict(profile_base_thresholds or {})
            profile_base_thresholds["ready_uncertainty_threshold"] = ready_uncertainty_threshold
            basis["base_source"] = "calibration.yaml ready_uncertainty"
    except Exception:
        pass
    basis["base_threshold"] = ready_uncertainty_threshold

    # Dynamic thresholds from calibration history
    try:
        from empirica.core.post_test.dynamic_thresholds import compute_dynamic_thresholds

        dt_db = _get_db_for_session(session_id)
        # The practice's OWN calibration history. This was the literal
        # "claude-code", so every other practice was gated by a trajectory that
        # was not its own, and the loop the module describes (overconfidence ->
        # tighter gate) was disconnected for it. Measured 2026-09-21: cortex's
        # store gives Brier 0.1246 under claude-code and 0.0322 under its own
        # ai_id; core's gives 0.0324 and 0.0718. Wrong in both directions.
        calibration_ai_id = _session_ai_id(dt_db, session_id)
        basis["calibration_ai_id"] = calibration_ai_id
        # Calibration accrues to the practitioner inside the practice (David,
        # 2026-09-21): the gate reads this model's own trajectory when it has
        # enough points, and says when it fell back to the practice's.
        from empirica.utils.practitioner_model import practitioner_model_now

        practitioner_model = practitioner_model_now()
        basis["practitioner_model"] = practitioner_model
        dt_result = compute_dynamic_thresholds(
            ai_id=calibration_ai_id,
            db=dt_db,
            base_thresholds=profile_base_thresholds,
            practitioner_model=practitioner_model,
        )
        dt_db.close()
        basis["calibration_basis"] = dt_result.get("noetic", {}).get("basis", "practice")
        basis["practitioner_points"] = dt_result.get("noetic", {}).get("practitioner_points")

        if dt_result.get("source") == "dynamic":
            noetic = dt_result.get("noetic", {})
            if noetic.get("brier_score") is not None:
                ready_know_threshold = noetic["ready_know_threshold"]
                ready_uncertainty_threshold = noetic["ready_uncertainty_threshold"]
                dynamic_thresholds_info = {
                    "source": "dynamic",
                    "know_threshold": ready_know_threshold,
                    "uncertainty_threshold": ready_uncertainty_threshold,
                    "brier_score": noetic["brier_score"],
                    "brier_reliability": noetic["brier_reliability"],
                    "brier_resolution": noetic["brier_resolution"],
                    "threshold_inflation": noetic["threshold_inflation"],
                    "transactions_analyzed": noetic["transactions_analyzed"],
                }
                logger.info(
                    f"Dynamic thresholds: know>={ready_know_threshold:.3f}, "
                    f"uncertainty<={ready_uncertainty_threshold:.3f} "
                    f"(brier={noetic['brier_score']:.3f}, "
                    f"reliability={noetic['brier_reliability']:.3f}, "
                    f"inflation={noetic['threshold_inflation']:.3f}, "
                    f"n={noetic['transactions_analyzed']})"
                )
    except Exception as e:
        logger.debug(f"Dynamic thresholds unavailable (using static): {e}")

    basis["uncertainty_threshold"] = ready_uncertainty_threshold
    basis["threshold_source"] = "dynamic" if dynamic_thresholds_info else "static"
    dynamic_thresholds_info = {**(dynamic_thresholds_info or {}), "basis": basis}
    return ready_know_threshold, ready_uncertainty_threshold, dynamic_thresholds_info


def _session_ai_id(db, session_id: str) -> str:
    """The ai_id this session logs under; "claude-code" only when it has none."""
    try:
        cursor = db.conn.cursor()
        cursor.execute("SELECT ai_id FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
        value = (row["ai_id"] if hasattr(row, "keys") else row[0]) if row else None
        if value:
            return str(value)
    except Exception as e:
        logger.warning(f"CHECK could not resolve the session's ai_id, calibrating on claude-code: {e}")
    return "claude-code"


def _gate_reason(uncertainty, threshold, diminishing_returns, round_num) -> str:
    """Why the gate computed what it did, in the terms the gate itself uses."""
    if uncertainty is None:
        return "uncertainty not assessed"
    if uncertainty <= threshold:
        return f"uncertainty {uncertainty:.3f} <= threshold {threshold:.3f}"
    if diminishing_returns.get("recommend_proceed"):
        return f"uncertainty {uncertainty:.3f} > threshold {threshold:.3f}, passed on diminishing returns"
    if round_num >= 5 and uncertainty <= 0.40:
        return f"uncertainty {uncertainty:.3f} > threshold {threshold:.3f}, passed on max rounds (round {round_num})"
    return f"uncertainty {uncertainty:.3f} > threshold {threshold:.3f}"


def _check_detect_diminishing_returns(previous_check_vectors, know, uncertainty):
    """Analyze whether investigation is still improving across rounds.

    Returns a diminishing_returns dict with detection results.
    """
    diminishing_returns: dict[str, Any] = {
        "detected": False,
        "rounds_analyzed": 0,
        "know_deltas": [],
        "uncertainty_deltas": [],
        "reason": None,
        "recommend_proceed": False,
    }

    if len(previous_check_vectors) < 2:
        return diminishing_returns

    know, uncertainty = _numeric(know), _numeric(uncertainty)

    # Compute deltas between consecutive rounds (newest first). A delta needs a value on BOTH sides: a CHECK that did not assess
    # know or uncertainty (NULL) used to be read as 0.5, and rounds of unassessed values looked like stagnation.
    def _delta(newer, older):
        newer, older = _numeric(newer), _numeric(older)
        return None if newer is None or older is None else newer - older

    for i in range(len(previous_check_vectors)):
        if i == 0:
            newer_know, newer_unc = know, uncertainty
        else:
            newer_know = previous_check_vectors[i - 1].get("know")
            newer_unc = previous_check_vectors[i - 1].get("uncertainty")
        delta_know = _delta(newer_know, previous_check_vectors[i].get("know"))
        delta_uncertainty = _delta(newer_unc, previous_check_vectors[i].get("uncertainty"))
        if delta_know is not None:
            diminishing_returns["know_deltas"].append(delta_know)
        if delta_uncertainty is not None:
            diminishing_returns["uncertainty_deltas"].append(delta_uncertainty)

    diminishing_returns["rounds_analyzed"] = len(previous_check_vectors) + 1

    if len(diminishing_returns["know_deltas"]) >= 2 and len(diminishing_returns["uncertainty_deltas"]) >= 2:
        recent_know_deltas = diminishing_returns["know_deltas"][:2]
        recent_uncertainty_deltas = diminishing_returns["uncertainty_deltas"][:2]

        DELTA_THRESHOLD = 0.05

        know_stagnant = all(abs(d) < DELTA_THRESHOLD for d in recent_know_deltas)
        uncertainty_stagnant = all(d >= -DELTA_THRESHOLD for d in recent_uncertainty_deltas)

        if know_stagnant and uncertainty_stagnant:
            diminishing_returns["detected"] = True
            diminishing_returns["reason"] = (
                f"know stagnant ({recent_know_deltas}), uncertainty not decreasing ({recent_uncertainty_deltas})"
            )

            # Per the meta-uncertainty design (2026-04-07): the gate is
            # uncertainty-only — uncertainty IS the meta confidence summary.
            if uncertainty is None:
                # the plateau is visible from the history alone, but a proceed override needs THIS round's uncertainty
                diminishing_returns["reason"] += " - uncertainty not assessed, no proceed override"
            elif uncertainty <= 0.45:
                diminishing_returns["recommend_proceed"] = True
                diminishing_returns["reason"] += " - uncertainty acceptable, investigation plateaued"
            else:
                diminishing_returns["reason"] += " - uncertainty too high for proceed override"

    return diminishing_returns


def _check_gate_decision(vectors, ready_uncertainty_threshold, diminishing_returns, round_num, decision):
    """Compute the CHECK gate decision and apply autopilot enforcement.

    Gate semantic (2026-04-07): The CHECK gate uses META UNCERTAINTY ONLY.
    Uncertainty is the unified confidence summary -- it subsumes the AI's
    epistemic state across all 12 other vectors.

    NOTE: Use RAW vectors, not bias-corrected. Biases are INFORMATIONAL.

    Returns (decision, computed_decision, autopilot_mode, decision_binding).
    """

    uncertainty = _gate_vector(vectors, "uncertainty", None)

    # Compute gate decision
    computed_decision = None
    if uncertainty is None:
        # Not assessed (absent, null or not a number): the gate cannot certify what was not assessed, and the two overrides below are
        # exceptions to a number that is too high, not to one that is missing. It used to default to 0.5 or raise TypeError on a null.
        computed_decision = "investigate"
    elif uncertainty <= ready_uncertainty_threshold:
        computed_decision = "proceed"
    elif diminishing_returns["recommend_proceed"]:
        computed_decision = "proceed"
        logger.info(f"CHECK decision override: proceed due to diminishing returns ({diminishing_returns['reason']})")
    elif round_num >= 5 and uncertainty <= 0.40:
        computed_decision = "proceed"
        logger.info(
            f"CHECK decision override: proceed due to max investigate rounds (round={round_num}, uncertainty={uncertainty:.2f})"
        )
    else:
        computed_decision = "investigate"

    # AUTOPILOT MODE
    autopilot_mode = os.getenv("EMPIRICA_AUTOPILOT_MODE", "false").lower() in ("true", "1", "yes")
    decision_binding = autopilot_mode

    if not decision or (autopilot_mode and decision != computed_decision):
        if autopilot_mode and decision and decision != computed_decision:
            logger.info(f"AUTOPILOT override: {decision} → {computed_decision} (autopilot enforcement)")
        decision = computed_decision
        logger.info(
            f"CHECK auto-computed decision: {decision} (uncertainty={'not assessed' if uncertainty is None else f'{uncertainty:.2f}'} "
            f"vs threshold={ready_uncertainty_threshold:.2f}, gate uses META uncertainty only)"
        )

    return decision, computed_decision, autopilot_mode, decision_binding


def _persist_weave_event(session_id, transaction_id, block, decision_in, decision_out):
    """Record the weave-enforce verdict to ``weave_enforce_events`` (migration 052).

    Durable telemetry: one row per CHECK that produced a weave verdict — the
    source for enforcement-report block-rate / self-resolve-rate and the
    consecutive-miss history adaptive ``patience`` consumes. FAIL-OPEN: a
    persistence error must never affect the CHECK decision (the CHECK path is
    fleet-critical since enforce-by-default shipped), so every error is swallowed.
    A missing table (un-migrated DB) simply drops the row.
    """
    db = None
    try:
        import time

        from ._workflow_shared import _get_db_for_session

        scalars = block.get("scalars") or {}
        db = _get_db_for_session(session_id)
        db.conn.execute(
            """INSERT INTO weave_enforce_events
               (session_id, transaction_id, created_timestamp, connectivity_ratio,
                connectivity_floor, strictness, response_band, enforced,
                decision_in, decision_out)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session_id,
                transaction_id,
                time.time(),
                block.get("connected_ratio"),
                scalars.get("connectivity_floor"),
                scalars.get("strictness"),
                block.get("response"),
                1 if block.get("enforced") else 0,
                decision_in,
                decision_out,
            ),
        )
        db.conn.commit()
    except Exception as e:
        logger.debug(f"weave-event persist skipped (non-fatal): {e}")
    finally:
        # Releases a write the INSERT left pending if commit failed. Guarded
        # because this function is FAIL-OPEN end to end, and logged because a
        # close that cannot run is how the lock comes back.
        if db is not None:
            try:
                db.close()
            except Exception as close_error:
                logger.warning(f"weave-event: could not close its connection: {close_error}")


def _check_apply_weave_enforce(result, decision, session_id, transaction_id):
    """Artifact-graph weave-gate enforce-half (map work-stream 1).

    Attaches the weave-gate verdict to the CHECK result (report) and, when the
    gate is ENFORCED — strictness in the ``enforce`` band (≥0.70) AND the
    transaction's artifacts below the connectivity floor — overrides a
    ``proceed`` to ``investigate``, blocking the noetic→praxic transition until
    the artifacts are woven.

    ENFORCE BY DEFAULT (since #276): the ecosystem default strictness (0.75)
    lands in the enforce band, so a below-floor transaction blocks unless a
    practice dials strictness down. Every verdict is persisted to
    ``weave_enforce_events`` (fail-open) for telemetry + adaptive patience.
    Best-effort and fail-open — a measurement error never blocks CHECK (mirrors
    the P1 lesson: gating machinery must not brick the loop it gates).
    """
    try:
        from ._workflow_shared import _weave_enforcement_block

        block = _weave_enforcement_block(session_id, transaction_id)
        if not block:
            return decision
        decision_in = decision
        result["weave_gate"] = block
        if block.get("enforced") and decision == "proceed":
            decision = "investigate"
            result["decision"] = decision
            result["weave_enforce"] = {
                "blocked": True,
                "reason": block.get("note", "weave more artifacts before proceeding to praxic"),
            }
            logger.info("CHECK weave-enforce override: proceed → investigate (artifact-graph gate enforced)")
        _persist_weave_event(session_id, transaction_id, block, decision_in, decision)
    except Exception as e:
        logger.debug(f"weave-enforce check skipped (non-fatal): {e}")
    return decision


def _check_surface_blindspots(result, session_id, transaction_id):
    """Advisory: surface active-goal intent-gap blindspots in the CHECK response.

    ADVISORY ONLY — never touches ``decision``. Unlike weave-enforce (which gates
    on a *measured fact*), a blindspot is a *prediction*; you never block real work
    on a guess. Attaches ``result['intent_gaps']`` (distinct from the external
    predictor's ``result['blindspots']``) and persists each NEW candidate to
    ``blindspot_events`` (surfaced_at='check') for telemetry + the regret loop —
    deduped against already-surfaced-unresolved rows so repeated CHECKs don't
    duplicate. Fail-open: any error yields no advisory and never affects CHECK.
    """
    db = None
    try:
        from empirica.core.blindspots import (
            detect_intent_gaps,
            persist_blindspot_candidates,
            read_blindspot_events,
        )

        from ._workflow_shared import _get_db_for_session

        db = _get_db_for_session(session_id)
        gaps = detect_intent_gaps(db.goals.get_goal_tree(session_id), active_only=True)
        if not gaps:
            return
        result["intent_gaps"] = {
            "predicted": gaps[:5],
            "note": (
                "Predicted blindspots — stated tasks with no coverage and no acknowledging "
                "unknown. ADVISORY (not a block): log an `unknown` to acknowledge one, "
                "cover it with a finding, or dismiss it."
            ),
        }
        already = {
            r.get("subtask_id")
            for r in read_blindspot_events(db, session_id)
            if (r.get("outcome") or "surfaced") == "surfaced"
        }
        fresh = [g for g in gaps if g.get("subtask_id") not in already]
        if fresh:
            persist_blindspot_candidates(db, session_id, transaction_id, fresh, "check")
    except Exception as e:
        logger.debug(f"blindspot surface skipped (non-fatal): {e}")
    finally:
        if db is not None:
            try:
                db.close()
            except Exception as exc:
                logger.debug("db close failed: %s", exc)


def _check_store_and_publish(session_id, round_num, vectors, decision, reasoning, cycle, gate: dict | None = None):
    """Store CHECK checkpoint (3-layer) and publish bus event.

    Returns (checkpoint_id, check_transaction_id, gaps). It no longer writes or returns a `confidence`: that was `1 - uncertainty`
    (1,933 of 1,933 rows), the uncertainty vector under another name. `claim_confidence` (core/claims.py) is the figure that carries
    something the vectors do not.
    """
    from empirica.core.canonical.git_enhanced_reflex_logger import GitEnhancedReflexLogger

    logger_instance = GitEnhancedReflexLogger(session_id=session_id, enable_git_notes=True)

    gaps = []
    for key, value in vectors.items():
        if isinstance(value, (int, float)) and value < 0.5:
            gaps.append(f"{key}: {value:.2f}")

    check_transaction_id = None
    try:
        check_transaction_id = R.transaction_id()
        if check_transaction_id is None:
            logger.warning(
                "R.transaction_id() returned None — CHECK will be stored without transaction_id. "
                "This may cause Sentinel to not find this CHECK. Check instance_projects/ state."
            )
    except Exception as e:
        logger.warning(f"Failed to read active transaction: {e}")

    checkpoint_id = logger_instance.add_checkpoint(
        phase="CHECK",
        round_num=round_num,
        vectors=vectors,
        metadata={
            "decision": decision,
            "reasoning": reasoning,
            "gaps": gaps,
            "cycle": cycle,
            "round": round_num,
            "transaction_id": check_transaction_id,
            # The gate this CHECK applied: printed under metacog, and stored so it can be read afterwards (goal ae8b676e).
            **(gate or {}),
        },
    )

    # EPISTEMIC BUS: Publish CHECK_COMPLETE event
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
                event_type=EventTypes.CHECK_COMPLETE,
                agent_id="claude-code",
                session_id=session_id,
                data={
                    "transaction_id": check_transaction_id,
                    "vectors": vectors,
                    "decision": decision,
                    "round": round_num,
                },
            )
        )
    except Exception as e:
        logger.debug(f"Bus publish (CHECK) failed (non-fatal): {e}")

    return checkpoint_id, check_transaction_id, gaps


def _check_auto_checkpoint(session_id, vectors, decision, gaps, cycle, round_num):
    """Create git checkpoint if uncertainty > 0.5 (risky decision).

    Non-fatal — failures are logged and swallowed.
    """
    import json
    import subprocess

    uncertainty = _gate_vector(vectors, "uncertainty", 0.5)  # unassessed is not evidence of a risky decision
    if uncertainty > 0.5:
        try:
            subprocess.run(
                [
                    "empirica",
                    "checkpoint-create",
                    "--session-id",
                    session_id,
                    "--phase",
                    "CHECK",
                    "--round",
                    str(round_num),
                    "--metadata",
                    json.dumps(
                        {
                            "auto_checkpoint": True,
                            "reason": "risky_decision",
                            "uncertainty": uncertainty,
                            "decision": decision,
                            "gaps": gaps,
                            "cycle": cycle,
                            "round": round_num,
                        }
                    ),
                ],
                capture_output=True,
                timeout=10,
            )
        except Exception as e:
            logger.warning(f"Auto-checkpoint after CHECK (uncertainty > 0.5) failed (non-fatal): {e}")


def _check_create_snapshot(session_id, vectors, decision, reasoning, round_num, checkpoint_id):
    """Capture CHECK phase vectors as an epistemic snapshot for calibration.

    Returns snapshot_id or None on failure.
    """
    try:
        from empirica.data.epistemic_snapshot import ContextSummary
        from empirica.data.snapshot_provider import EpistemicSnapshotProvider

        db = _get_db_for_session(session_id)
        snapshot_provider = EpistemicSnapshotProvider()

        context_summary = ContextSummary(
            semantic={"phase": "CHECK", "decision": decision},
            narrative=reasoning or f"CHECK round {round_num}: {decision}",
            evidence_refs=[checkpoint_id] if checkpoint_id else [],
        )

        snapshot = snapshot_provider.create_snapshot_from_session(
            session_id=session_id,
            context_summary=context_summary,
            cascade_phase="CHECK",
            domain_vectors={"round": round_num, "decision": decision} if round_num else None,
        )

        snapshot.vectors = vectors
        snapshot_provider.save_snapshot(snapshot)
        snapshot_id = snapshot.snapshot_id

        logger.debug(f"Created CHECK epistemic snapshot {snapshot_id} for session {session_id}")
        db.close()
        return snapshot_id
    except Exception as e:
        logger.debug(f"CHECK epistemic snapshot creation skipped: {e}")
        return None


def _check_run_blindspot_scan(result, decision, session_id, bootstrap_result, bootstrap_status):
    """Run negative-space inference on knowledge topology.

    Modifies result in-place. Returns updated decision.
    """
    try:
        from empirica_prediction.blindspots.predictor import BlindspotPredictor  # pyright: ignore[reportMissingImports]

        project_id = (bootstrap_result or {}).get("project_id") or bootstrap_status.get("project_id")
        if project_id:
            bs_predictor = BlindspotPredictor(project_id=project_id)
            bs_report = bs_predictor.predict(
                session_id=session_id,
                max_predictions=5,
                min_confidence=0.5,
            )
            bs_predictor.close()

            if bs_report.predictions:
                result["blindspots"] = {
                    "count": len(bs_report.predictions),
                    "critical_count": bs_report.critical_count,
                    "high_count": bs_report.high_count,
                    "uncertainty_adjustment": bs_report.uncertainty_adjustment,
                    "missing_layers": bs_report.missing_layers,
                    "predictions": [
                        {
                            "severity": p.severity,
                            "description": p.description,
                            "suggested_action": p.suggested_action,
                            "confidence": p.confidence,
                        }
                        for p in bs_report.predictions[:5]
                    ],
                }

                if bs_report.critical_count > 0 and decision == "proceed":
                    result["blindspots"]["override"] = {
                        "original_decision": decision,
                        "new_decision": "investigate",
                        "reason": f"{bs_report.critical_count} critical blindspot(s) detected",
                    }
                    decision = "investigate"
                    result["decision"] = decision

                logger.info(
                    f"Blindspot scan: {len(bs_report.predictions)} predictions, "
                    f"uncertainty_adj={bs_report.uncertainty_adjustment}"
                )
    except ImportError:
        pass  # empirica-prediction not installed
    except Exception as e:
        logger.debug(f"Blindspot scan skipped: {e}")

    return decision


def _check_enrich_patterns(result, check_project_id, vectors, reasoning):
    """Enrich result with pattern retrieval from Qdrant. Modifies result in-place."""
    if not check_project_id:
        return
    try:
        from empirica.core.qdrant.pattern_retrieval import check_against_patterns

        check_patterns = check_against_patterns(
            check_project_id,
            reasoning or "",
            vectors=vectors,
            include_findings=True,
            include_eidetic=True,
            include_goals=True,
            include_assumptions=True,
        )
        if check_patterns and check_patterns.get("has_warnings"):
            result["patterns"] = check_patterns
        elif check_patterns and check_patterns.get("not_searched"):
            result["patterns"] = {
                "state": "unavailable",
                "reason": check_patterns["not_searched"],
                "impact": "Earlier dead ends and mistakes were NOT compared with this approach. No warning here means nobody looked.",
            }
    except Exception as e:
        logger.debug(f"CHECK pattern retrieval failed (optional): {e}")


def _check_enrich_codebase_model(result, check_project_id):
    """Enrich result with codebase model entity/constraint context. Modifies result in-place."""
    if not check_project_id:
        return
    try:
        from empirica.config.path_resolver import get_session_db_path
        from empirica.data.session_database import SessionDatabase

        codebase_db_path = get_session_db_path()
        if not codebase_db_path:
            return
        codebase_db = SessionDatabase(codebase_db_path)
        try:
            entity_count = codebase_db.codebase_model.count_entities(check_project_id, active_only=True)
            if entity_count > 0:
                result["codebase_context"] = {"active_entities": entity_count}
        finally:
            codebase_db.close()
    except Exception as e:
        logger.debug(f"Codebase context injection skipped: {e}")


def _check_enrich_context(result, bootstrap_result, bootstrap_status, vectors, reasoning):
    """Enrich result with pattern retrieval and codebase model context.

    Modifies result in-place.
    """
    check_project_id = (bootstrap_result or {}).get("project_id") or bootstrap_status.get("project_id")
    _check_enrich_patterns(result, check_project_id, vectors, reasoning)
    _check_enrich_codebase_model(result, check_project_id)


def _check_build_praxic_reminders(session_id, check_transaction_id):
    """Build proceed advisory reminders including calibration nudge.

    Returns reminders dict.
    """
    reminders = {
        "commit": "Commit before POSTFLIGHT — uncommitted edits are invisible to grounded calibration (change/state/do will ground near-zero).",
        "artifacts": "Log the full breadth: assumption-log (beliefs), decision-log (choices), deadend-log (failures), mistake-log (errors) — not just findings.",
        "sources": "When findings/decisions come from external material (docs, URLs, papers, conversations, attachments) — log the origin via source-add and link with sourced_from in log-artifacts. Especially important on Claude Desktop where artifacts often originate outside code that git already tracks.",
        "completion": "Rate completion for THIS TRANSACTION only, not the overall plan. If the transaction's objective is met, completion = 1.0 regardless of remaining transactions.",
    }

    try:
        current_tx = check_transaction_id
        if current_tx:
            retro = _build_retrospective(session_id, current_tx)
            counts = retro.get("artifact_counts", {})
            total_artifacts = sum(counts.values())

            if total_artifacts == 0:
                reminders["calibration_nudge"] = (
                    "\u26a0 Current transaction has 0 epistemic artifacts logged. "
                    "Your grounded calibration score depends on artifact breadth — "
                    "zero artifacts means grounded verification has nothing to check "
                    "your self-assessment against, which inflates perceived competence "
                    "and leaves calibration gaps uncorrected. Log at least one finding "
                    'before POSTFLIGHT: empirica finding-log --finding "..." --impact 0.5'
                )
            elif total_artifacts < 3 and len([k for k, v in counts.items() if v > 0]) == 1:
                types_used = [k for k, v in counts.items() if v > 0]
                reminders["calibration_nudge"] = (
                    f"\u26a0 Only {total_artifacts} {types_used[0]} logged in this transaction. "
                    "Breadth matters: assumptions, decisions, and dead-ends each ground "
                    "different aspects of calibration. Consider what you're assuming "
                    "(assumption-log), what you've chosen (decision-log), and what "
                    "didn't work (deadend-log)."
                )

            # Edge-density nudge: complements breadth, fires when artifacts exist
            # but none declare edges. Walker reach scales with edge declaration.
            if total_artifacts >= 2 and retro.get("edges_with_artifacts") == 0:
                reminders["edge_density_nudge"] = (
                    f"\u26a0 {total_artifacts} artifacts in this transaction declare 0 edges. "
                    "Anchor them in the graph: --related-to <id> for soft links, "
                    "--edge ID:RELATION for typed (supports/contradicts/derives/...). "
                    "Without edges, artifacts are unreachable from the commit-context walker."
                )

            # Sources discipline nudge: same pattern, different dimension.
            if total_artifacts >= 2 and retro.get("artifacts_with_sources") == 0:
                reminders["sources_discipline_nudge"] = (
                    f"\u26a0 {total_artifacts} artifacts in this transaction declare 0 source_refs. "
                    "Where did this evidence come from? Use --source <id> to anchor in "
                    "external material, or `empirica source-add` to register a source first. "
                    "Compliance audits and provenance trails depend on sourced evidence."
                )
    except Exception as e:
        logger.debug(f"Calibration nudge computation failed (non-fatal): {e}")

    return reminders


def _check_format_output(output_format, result, session_id, decision, cycle, vectors, reasoning):
    """Format and print CHECK output in JSON or human-readable format."""
    import json

    if output_format == "json":
        print(json.dumps(result, indent=2))
    else:
        print("\u2705 CHECK assessment submitted successfully")
        print(f"   Session: {session_id[:8]}...")
        print(f"   Decision: {decision.upper()}")
        print(f"   Cycle: {cycle}")
        print(f"   Vectors: {len(vectors)} submitted")
        print("   Storage: SQLite + Git Notes + JSON")
        if reasoning:
            print(f"   Reasoning: {reasoning[:80]}...")


def handle_check_submit_command(args):
    """Handle check-submit command.

    Orchestrates sequential stages: parse inputs, bootstrap gate, round history,
    vector normalization, dynamic thresholds, diminishing returns detection,
    gate decision, checkpoint storage, sentinel override, snapshot, enrichment,
    and output formatting.
    """
    try:
        # Stage 1: Parse and resolve inputs
        inputs = _check_parse_inputs(args)
        session_id = inputs["session_id"]
        from ._workflow_shared import correct_session_binding

        correct_session_binding(session_id)  # a shared practice's stale binding names the clone's copy (c4714d29)
        vectors = inputs["vectors"]
        decision = inputs["decision"]
        reasoning = inputs["reasoning"]
        cycle = inputs["cycle"]
        output_format = inputs["output_format"]

        # Stage 2: Bootstrap gate — ensure project context is loaded
        bootstrap_status, bootstrap_result = _check_bootstrap_gate(session_id, vectors)

        # Stage 3: Get round number and previous CHECK vectors
        try:
            _round_tx = R.transaction_id()
        except Exception:
            _round_tx = None
        round_num, previous_check_vectors = _check_get_round_and_history(session_id, args, transaction_id=_round_tx)

        # Stage 4: Normalize vectors to flat canonical dict
        vectors = _check_normalize_vectors(vectors)

        # Stage 5: Compute dynamic readiness thresholds
        _, ready_uncertainty_threshold, dynamic_thresholds_info = _check_load_dynamic_thresholds(session_id)

        # Stage 6: Detect diminishing returns across rounds
        know = _gate_vector(vectors, "know", None)
        uncertainty = _gate_vector(vectors, "uncertainty", None)
        diminishing_returns = _check_detect_diminishing_returns(previous_check_vectors, know, uncertainty)

        # Stage 7: Compute gate decision (proceed/investigate) + autopilot
        decision, computed_decision, _, _ = _check_gate_decision(
            vectors, ready_uncertainty_threshold, diminishing_returns, round_num, decision
        )

        # Stage 8: Store checkpoint + publish bus event (inner try for storage errors)
        try:
            # Stages 13 and 13.5 run BEFORE the store: they may override the decision, and the stored CHECK row is what the
            # Sentinel reads. Run after it, they changed only the response, so a blocked CHECK was stored as proceed
            # (0f68032f #1). They write only their own keys, merged into the result below.
            _overrides: dict = {}
            decision = _check_run_blindspot_scan(_overrides, decision, session_id, bootstrap_result, bootstrap_status)
            decision = _check_apply_weave_enforce(_overrides, decision, session_id, _round_tx)

            basis = (dynamic_thresholds_info or {}).get("basis")
            basis = basis if isinstance(basis, dict) else {}
            gate = {
                "threshold_used": ready_uncertainty_threshold,
                "base_threshold": basis.get("base_threshold"),
                "threshold_source": basis.get("threshold_source"),
                "computed_decision": computed_decision,
                "decision_overridden": bool(computed_decision and decision != computed_decision),
            }
            checkpoint_id, check_transaction_id, gaps = _check_store_and_publish(
                session_id,
                round_num,
                vectors,
                decision,
                reasoning,
                cycle,
                gate={k: v for k, v in gate.items() if v is not None},
            )

            # NOTE: Bayesian belief updates during CHECK were REMOVED (2026-01-21)
            # Calibration now uses vector_trajectories table.

            # Stage 10: Auto-checkpoint for risky decisions
            _check_auto_checkpoint(session_id, vectors, decision, gaps, cycle, round_num)

            # Stage 11: Epistemic snapshot
            _check_create_snapshot(session_id, vectors, decision, reasoning, round_num, checkpoint_id)

            # Stage 11b: Per-claim grounding (migration 062). `know` averages
            # heterogeneous beliefs; naming the 2-3 load-bearing ones keeps the
            # ungrounded outlier visible instead of buried in the mean.
            claims_block = _check_declare_claims(session_id, check_transaction_id, inputs.get("claims"))
            falsifiers_block = register_window_falsifiers(
                session_id, check_transaction_id, "check", inputs.get("falsifiers")
            )

            # Stage 12: Build result dict
            result = {
                "ok": True,
                "session_id": session_id,
                "decision": decision,
                "round": round_num,
                "cycle": cycle,
                "metacog": {
                    "computed_decision": computed_decision,
                    "gate_passed": computed_decision == "proceed",
                    "brier_score": dynamic_thresholds_info.get("brier_score") if dynamic_thresholds_info else None,
                    "brier_reliability": dynamic_thresholds_info.get("brier_reliability")
                    if dynamic_thresholds_info
                    else None,
                    "threshold_inflation": dynamic_thresholds_info.get("threshold_inflation")
                    if dynamic_thresholds_info
                    else None,
                    "diminishing_returns": diminishing_returns.get("detected", False),
                    "uncertainty_threshold": ready_uncertainty_threshold,
                    "gate_reason": _gate_reason(
                        _gate_vector(vectors, "uncertainty", None),
                        ready_uncertainty_threshold,
                        diminishing_returns,
                        round_num,
                    ),
                    "basis": (dynamic_thresholds_info or {}).get("basis"),
                },
                "claims": claims_block,
                "claim_confidence": _claim_confidence_block(claims_block),
                "falsifiers": falsifiers_block,
            }

            # Stages 13 and 13.5 (blindspot scan, weave-enforce) ran before the store; carry their keys and decision.
            result.update(_overrides)
            result["decision"] = decision

            # Stage 13.6: Blindspot advisory — surface active-goal intent-gaps.
            # ADVISORY ONLY (never overrides decision — a blindspot is a prediction,
            # not a measured fact). Persists to blindspot_events for telemetry.
            _check_surface_blindspots(result, session_id, check_transaction_id)

            # Stage 14: Pattern retrieval + codebase context
            _check_enrich_context(result, bootstrap_result, bootstrap_status, vectors, reasoning)

            # Stage 15: Praxic reminders + weave guidance (only when proceeding)
            if decision == "proceed":
                result["praxic_reminders"] = _check_build_praxic_reminders(session_id, check_transaction_id)
                # Gated Artifact-Graph map, work-stream 2 (schema-injection): give
                # the log-artifacts node/relation vocabulary at the gate so weaving
                # is cheap (no more guessing the shape / unknown-relation errors).
                result["weave_guidance"] = _build_weave_guidance()

            # AUTO-POSTFLIGHT REMOVED (2026-03-02):
            # CHECK is a noetic->praxic gate, not a completion event.
            # POSTFLIGHT should only happen after actual work is done.

        except Exception as e:
            logger.error(f"Failed to save check assessment: {e}")
            result = {
                "ok": False,
                "session_id": session_id,
                "message": f"Failed to save CHECK assessment: {e!s}",
                "persisted": False,
                "error": str(e),
            }

        # Stage 16: Format output
        _check_format_output(output_format, result, session_id, decision, cycle, vectors, reasoning)

        return 1 if result.get("ok") is False else None  # a failed save exited 0, as POSTFLIGHT did (1.17.9 sweep)

    except Exception as e:
        handle_cli_error(e, "Check submit", getattr(args, "verbose", False))
