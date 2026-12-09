"""
Checkpoint Storage Module

Handles SQLite and JSON file storage for epistemic checkpoints.
Provides queryable index with pointers to git commits.

Part of the GitEnhancedReflexLogger refactoring (extracted from 1,156 line file).
"""

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

UTC = timezone.utc

logger = logging.getLogger(__name__)


class CheckpointStorage:
    """
    SQLite and JSON file storage for epistemic checkpoints.

    Architecture (Pointer-based):
    - Git: Authoritative source for signed epistemic states (immutable, verifiable)
    - SQLite: Queryable index with pointers to git commits + noema metadata
    The JSON copy under .empirica_reflex_logs/checkpoints was retired (goal 51fbf923, David 2026-12-09): no UI read it,
    and git notes plus the reflexes table hold every checkpoint.
    """

    def __init__(self, session_id: str, base_log_dir: Path):
        """
        Initialize checkpoint storage.

        Args:
            session_id: Session identifier
            base_log_dir: Base directory for checkpoint logs
        """
        self.session_id = session_id
        self.base_log_dir = base_log_dir  # kept for callers; nothing is written there any more

    def save_to_sqlite(
        self, checkpoint: dict[str, Any], git_commit_sha: str | None = None, git_notes_ref: str | None = None
    ) -> bool:
        """
        Save checkpoint pointer to SQLite reflexes table.

        Args:
            checkpoint: Compressed checkpoint dictionary containing:
                - session_id, phase, round, timestamp
                - vectors (all 13 epistemic dimensions)
                - noema (epistemic signature, learning efficiency, etc.)
                - metadata (task, decision, etc.)
            git_commit_sha: Git commit SHA (pointer to authoritative source)
            git_notes_ref: Git notes reference path for retrieval

        Returns:
            True if successful, False otherwise
        """
        try:
            from empirica.data.session_database import SessionDatabase

            # Extract data from checkpoint
            session_id = checkpoint.get("session_id")
            phase = checkpoint.get("phase")
            round_num = checkpoint.get("round", 1)
            vectors = checkpoint.get("vectors", {})

            if not session_id or not phase:
                logger.error("Cannot save checkpoint: missing session_id or phase")
                return False

            # An automatic checkpoint (check-submit, after a risky CHECK) is a git-note anchor, not an
            # assessment: the CHECK that triggered it has already written its own row. A second CHECK-phase
            # row, with no reasoning and no transaction, is what the Sentinel and every "latest CHECK"
            # reader then take as the practitioner's current state.
            if (checkpoint.get("meta") or {}).get("auto_checkpoint"):
                logger.debug(f"Auto-checkpoint for {session_id} phase={phase}: git note only, no reflexes row")
                return True

            db = SessionDatabase()

            try:
                # Extract noema metadata for quick filtering
                noema = checkpoint.get("noema", {})
                epistemic_signature = noema.get("epistemic_signature")

                # Prepare metadata with git pointers
                metadata_dict = checkpoint.get("meta", {})
                metadata_dict["git_commit_sha"] = git_commit_sha
                metadata_dict["git_notes_ref"] = git_notes_ref
                # What the retired JSON copy alone kept, so the database fallback returns the whole checkpoint
                # (goal 51fbf923): git state at the checkpoint, the learning delta, the noema.
                for key in ("git_state", "learning_delta", "noema", "timestamp"):
                    if key in checkpoint and key not in metadata_dict:
                        metadata_dict[key] = checkpoint[key]

                # Store pointer + noema metadata in reflexes table
                db.store_vectors(
                    session_id=session_id,
                    phase=phase,
                    vectors=vectors,
                    cascade_id=metadata_dict.get("cascade_id"),
                    round_num=round_num,
                    metadata=metadata_dict,
                    reasoning=metadata_dict.get("reasoning"),
                    transaction_id=metadata_dict.get("transaction_id"),
                )

                logger.debug(
                    f"Checkpoint pointer saved to SQLite: "
                    f"session={session_id}, phase={phase}, round={round_num}, "
                    f"git_commit={git_commit_sha[:7] if git_commit_sha else 'none'}, "
                    f"noema_sig={epistemic_signature}"
                )
                return True

            finally:
                db.close()

        except Exception as e:
            logger.error(f"Failed to save checkpoint to SQLite: {e}", exc_info=True)
            return False

    def load_from_sqlite(self, phase: str | None = None, max_age_hours: int = 24) -> dict[str, Any] | None:
        """The session's latest checkpoint within ``max_age_hours`` from the reflexes table (optionally of one phase):
        the fallback when git notes are unavailable. It used to read the retired JSON copy under its SQLite name."""
        try:
            from empirica.data.session_database import SessionDatabase

            db = SessionDatabase()
        except Exception as e:
            logger.debug(f"checkpoint fallback: no database ({e})")
            return None
        try:
            cutoff = (datetime.now(UTC) - timedelta(hours=max_age_hours)).timestamp()
            sql = "SELECT reflex_data, timestamp, phase, round FROM reflexes WHERE session_id = ? AND timestamp >= ?"
            params: list[Any] = [self.session_id, cutoff]
            if phase:
                sql += " AND phase = ?"
                params.append(phase)
            row = db.conn.execute(sql + " ORDER BY timestamp DESC LIMIT 1", params).fetchone()
        except Exception as e:
            logger.debug(f"checkpoint fallback query failed: {e}")
            return None
        finally:
            db.close()
        if not row:
            return None
        try:
            checkpoint = json.loads(row[0]) if row[0] else {}
        except (TypeError, ValueError):
            checkpoint = {}
        if not isinstance(checkpoint, dict):
            checkpoint = {}
        checkpoint.setdefault("session_id", self.session_id)
        checkpoint.setdefault("phase", row[2])
        checkpoint.setdefault("round", row[3])
        checkpoint.setdefault("timestamp", datetime.fromtimestamp(float(row[1]), tz=UTC).isoformat())
        return checkpoint
