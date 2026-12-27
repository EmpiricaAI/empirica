"""
Git Notes Profile Import - Rebuild SQLite from Git Notes

Reads all epistemic artifacts from git notes and imports them into SQLite.
This is the reverse of the dual-write pattern — given git notes as the
canonical portable format, reconstruct the working database.

Used by:
- `empirica profile-sync` — after fetching notes from remote
- `empirica profile-sync --import-only` — import from local notes without fetch
- Database recovery — rebuild after corruption or fresh machine setup

Design:
- INSERT OR IGNORE — deduplicates by primary key (artifact UUID)
- Preserves all metadata available in notes
- Handles schema gaps gracefully (transaction_id not in notes → NULL)
- Returns import statistics for verification
"""

import json
import logging
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class ProfileImporter:
    """Import epistemic artifacts from git notes into SQLite."""

    def __init__(self, workspace_root: str | None = None):
        self.workspace_root = workspace_root or str(Path.cwd())
        self._stats: dict[str, dict[str, int]] = {}

    def _git_cmd(self, args: list[str]) -> subprocess.CompletedProcess:
        """Run a git command in the workspace."""
        return subprocess.run(["git"] + args, cwd=self.workspace_root, capture_output=True, text=True, timeout=30)

    def _discover_refs(self, prefix: str) -> list[str]:
        """List all git notes refs under a prefix.

        Args:
            prefix: e.g. 'refs/notes/empirica/findings/'

        Returns:
            List of artifact IDs extracted from ref paths.
        """
        result = self._git_cmd(["for-each-ref", prefix])
        if result.returncode != 0:
            return []

        ids = []
        for line in result.stdout.strip().split("\n"):
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            ref = parts[1]
            artifact_id = ref.split("/")[-1]
            if artifact_id:
                ids.append(artifact_id)
        return ids

    def _load_note(self, ref: str) -> dict[str, Any] | None:
        """Load JSON payload from a git note ref."""
        # List which commit has the note
        result = self._git_cmd(["notes", f"--ref={ref}", "list"])
        if result.returncode != 0 or not result.stdout.strip():
            return None

        parts = result.stdout.strip().split()
        if len(parts) < 2:
            return None
        commit_hash = parts[1]

        # Load the note content
        result = self._git_cmd(["notes", f"--ref={ref}", "show", commit_hash])
        if result.returncode != 0:
            return None

        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError:
            logger.warning(f"Invalid JSON in note ref {ref}")
            return None

    def _parse_timestamp(self, iso_str: str | float | None) -> float | None:
        """Convert an ISO timestamp string, or the epoch float the resolve verbs stamp, to epoch float."""
        if isinstance(iso_str, bool):
            return None
        if isinstance(iso_str, (int, float)):
            return float(iso_str)
        if not iso_str:
            return None
        try:
            dt = datetime.fromisoformat(iso_str)
            return dt.timestamp()
        except (ValueError, TypeError):
            return None

    def _resolved_ts(self, data: dict[str, Any]) -> float | None:
        """When a note says it was resolved: `resolved_at`, else `resolved_timestamp` (an unparseable first value falls through to the second)."""
        return self._parse_timestamp(data.get("resolved_at")) or self._parse_timestamp(data.get("resolved_timestamp"))

    def _mark_local(self, cursor, table: str, row_id: str) -> None:
        """An imported row is local: the notes carry no visibility and the table default is 'shared', which made every
        imported goal, finding, unknown, dead end and mistake eligible for Cortex (1.17.13 sweep; decisions and assumptions
        already insert 'local', see import_decisions). A database without the column keeps the row, as for invalidation."""
        try:
            cursor.execute(f"UPDATE {table} SET visibility = 'local' WHERE id = ?", (row_id,))
        except Exception as e:
            logger.debug(f"could not mark {table} {str(row_id)[:8]} local: {e}")

    def _restore_invalidation(self, cursor, table: str, row_id: str, data: dict[str, Any]) -> None:
        """Re-apply the invalidation a dead-end or mistake note carries (migration 060). The insert above writes the row valid.

        A database without the lifecycle columns keeps the row as it was imported: the UPDATE fails and is logged, the row is not lost."""
        if not data.get("is_invalidated"):
            return
        try:
            cursor.execute(
                f"UPDATE {table} SET is_invalidated = 1, invalidation_reason = ?, invalidated_at = ?, invalidated_by = ? WHERE id = ?",
                (
                    data.get("invalidation_reason") or "invalidated",
                    self._parse_timestamp(data.get("invalidated_at")) or datetime.now(timezone.utc).timestamp(),
                    data.get("invalidated_by"),
                    row_id,
                ),
            )
        except Exception as e:
            logger.debug(f"could not restore invalidation on {table} {row_id[:8]}: {e}")

    def import_findings(self, db) -> int:
        """Import findings from git notes into SQLite.

        Returns:
            Number of findings imported (new, not duplicates).
        """
        ids = self._discover_refs("refs/notes/empirica/findings/")
        imported = 0
        skipped = 0

        cursor = db.conn.cursor()
        for finding_id in ids:
            data = self._load_note(f"empirica/findings/{finding_id}")
            if not data:
                continue

            ts = self._parse_timestamp(data.get("created_at"))
            if not ts:
                ts = datetime.now(timezone.utc).timestamp()

            finding_data_json = json.dumps(
                data.get("finding_data", {"finding": data.get("finding"), "impact": data.get("impact")})
            )

            try:
                cursor.execute(
                    """
                    INSERT OR IGNORE INTO project_findings
                    (id, project_id, session_id, goal_id, subtask_id,
                     finding, created_timestamp, finding_data, subject, impact, transaction_id,
                     is_resolved, resolution, resolved_timestamp, superseded_by, resolution_kind)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                    (
                        data.get("finding_id", finding_id),
                        data.get("project_id"),
                        data.get("session_id"),
                        data.get("goal_id"),
                        data.get("subtask_id"),
                        data.get("finding", ""),
                        ts,
                        finding_data_json,
                        data.get("subject"),
                        data.get("impact", 0.5),
                        data.get("transaction_id"),  # May be None — notes don't always have this
                        # The note carries the resolution (finding_store writes it so a rebuild preserves it). Leaving it out
                        # resurrected resolved and retracted findings as open.
                        1 if data.get("is_resolved") else 0,
                        data.get("resolution"),
                        self._resolved_ts(data),
                        data.get("superseded_by"),
                        data.get("resolution_kind"),
                    ),
                )
                if cursor.rowcount > 0:
                    imported += 1
                    self._mark_local(cursor, "project_findings", data.get("finding_id", finding_id))
                else:
                    skipped += 1
            except Exception as e:
                logger.warning(f"Failed to import finding {finding_id[:8]}: {e}")

        db.conn.commit()
        self._stats["findings"] = {"imported": imported, "skipped": skipped, "total": len(ids)}
        return imported

    def import_unknowns(self, db) -> int:
        """Import unknowns from git notes into SQLite."""
        ids = self._discover_refs("refs/notes/empirica/unknowns/")
        imported = 0
        skipped = 0

        cursor = db.conn.cursor()
        for unknown_id in ids:
            data = self._load_note(f"empirica/unknowns/{unknown_id}")
            if not data:
                continue

            ts = self._parse_timestamp(data.get("created_at"))
            if not ts:
                ts = datetime.now(timezone.utc).timestamp()

            resolved_ts = self._resolved_ts(data)
            unknown_data_json = json.dumps({"unknown": data.get("unknown", "")})

            try:
                cursor.execute(
                    """
                    INSERT OR IGNORE INTO project_unknowns
                    (id, project_id, session_id, goal_id, subtask_id,
                     unknown, is_resolved, resolved_by, created_timestamp,
                     resolved_timestamp, unknown_data, subject, impact, transaction_id, due_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                    (
                        data.get("unknown_id", unknown_id),
                        data.get("project_id"),
                        data.get("session_id"),
                        data.get("goal_id"),
                        data.get("subtask_id"),
                        data.get("unknown", ""),
                        data.get("resolved", False),
                        data.get("resolved_by"),
                        ts,
                        resolved_ts,
                        unknown_data_json,
                        data.get("subject"),
                        data.get("impact", 0.5),
                        data.get("transaction_id"),
                        data.get("due_at"),
                    ),
                )
                if cursor.rowcount > 0:
                    imported += 1
                    self._mark_local(cursor, "project_unknowns", data.get("unknown_id", unknown_id))
                else:
                    skipped += 1
            except Exception as e:
                logger.warning(f"Failed to import unknown {unknown_id[:8]}: {e}")

        db.conn.commit()
        self._stats["unknowns"] = {"imported": imported, "skipped": skipped, "total": len(ids)}
        return imported

    def import_dead_ends(self, db) -> int:
        """Import dead ends from git notes into SQLite."""
        ids = self._discover_refs("refs/notes/empirica/dead_ends/")
        imported = 0
        skipped = 0

        cursor = db.conn.cursor()
        for dead_end_id in ids:
            data = self._load_note(f"empirica/dead_ends/{dead_end_id}")
            if not data:
                continue

            ts = self._parse_timestamp(data.get("created_at"))
            if not ts:
                ts = datetime.now(timezone.utc).timestamp()

            dead_end_data_json = json.dumps(
                {"approach": data.get("approach", ""), "why_failed": data.get("why_failed", "")}
            )

            try:
                cursor.execute(
                    """
                    INSERT OR IGNORE INTO project_dead_ends
                    (id, project_id, session_id, goal_id, subtask_id,
                     approach, why_failed, created_timestamp, dead_end_data,
                     subject, transaction_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                    (
                        data.get("dead_end_id", dead_end_id),
                        data.get("project_id"),
                        data.get("session_id"),
                        data.get("goal_id"),
                        data.get("subtask_id"),
                        data.get("approach", ""),
                        data.get("why_failed", ""),
                        ts,
                        dead_end_data_json,
                        data.get("subject"),
                        data.get("transaction_id"),
                    ),
                )
                if cursor.rowcount > 0:
                    imported += 1
                    self._mark_local(cursor, "project_dead_ends", data.get("dead_end_id", dead_end_id))
                    self._restore_invalidation(cursor, "project_dead_ends", data.get("dead_end_id", dead_end_id), data)
                else:
                    skipped += 1
            except Exception as e:
                logger.warning(f"Failed to import dead end {dead_end_id[:8]}: {e}")

        db.conn.commit()
        self._stats["dead_ends"] = {"imported": imported, "skipped": skipped, "total": len(ids)}
        return imported

    def import_mistakes(self, db) -> int:
        """Import mistakes from git notes into SQLite."""
        ids = self._discover_refs("refs/notes/empirica/mistakes/")
        imported = 0
        skipped = 0

        cursor = db.conn.cursor()
        for mistake_id in ids:
            data = self._load_note(f"empirica/mistakes/{mistake_id}")
            if not data:
                continue

            ts = self._parse_timestamp(data.get("created_at"))
            if not ts:
                ts = datetime.now(timezone.utc).timestamp()

            mistake_data_json = json.dumps(
                {
                    "mistake": data.get("mistake", ""),
                    "why_wrong": data.get("why_wrong", ""),
                    "prevention": data.get("prevention"),
                }
            )

            try:
                cursor.execute(
                    """
                    INSERT OR IGNORE INTO mistakes_made
                    (id, session_id, goal_id, project_id,
                     mistake, why_wrong, cost_estimate, root_cause_vector,
                     prevention, created_timestamp, mistake_data, transaction_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                    (
                        data.get("mistake_id", mistake_id),
                        data.get("session_id"),
                        data.get("goal_id"),
                        data.get("project_id"),
                        data.get("mistake", ""),
                        data.get("why_wrong", ""),
                        data.get("cost_estimate"),
                        data.get("root_cause_vector"),
                        data.get("prevention"),
                        ts,
                        mistake_data_json,
                        data.get("transaction_id"),
                    ),
                )
                if cursor.rowcount > 0:
                    imported += 1
                    self._mark_local(cursor, "mistakes_made", data.get("mistake_id", mistake_id))
                    self._restore_invalidation(cursor, "mistakes_made", data.get("mistake_id", mistake_id), data)
                else:
                    skipped += 1
            except Exception as e:
                logger.warning(f"Failed to import mistake {mistake_id[:8]}: {e}")

        db.conn.commit()
        self._stats["mistakes"] = {"imported": imported, "skipped": skipped, "total": len(ids)}
        return imported

    @staticmethod
    def _text(value: Any) -> str | None:
        """A column value from a note field: strings as-is, structures as JSON, absent as NULL."""
        if value is None:
            return None
        return value if isinstance(value, str) else json.dumps(value)

    def import_decisions(self, db) -> int:
        """Import decisions from git notes into SQLite (the notes carry no transaction id).

        `skipped` means the id is already in SQLite. A note the table's constraints refuse is `failed`, not skipped:
        INSERT OR IGNORE reported both as "already there", so a constraint violation looked like a clean re-import.
        Imported rows are `local`: the notes carry no visibility and the table default is `shared`, which would publish
        a decision its author kept local.
        """
        ids = self._discover_refs("refs/notes/empirica/decisions/")
        imported = 0
        skipped = 0
        failed = 0

        cursor = db.conn.cursor()
        for decision_id in ids:
            data = self._load_note(f"empirica/decisions/{decision_id}")
            if not data:
                continue

            ts = self._parse_timestamp(data.get("created_at"))
            if not ts:
                ts = datetime.now(timezone.utc).timestamp()

            row_id = data.get("decision_id", decision_id)
            if cursor.execute("SELECT 1 FROM decisions WHERE id = ?", (row_id,)).fetchone():
                skipped += 1
                continue
            try:
                cursor.execute(
                    """
                    INSERT INTO decisions
                    (id, choice, alternatives, rationale, confidence_at_decision, reversibility,
                     project_id, session_id, transaction_id, goal_id, created_by_ai, created_timestamp, visibility,
                     outcome, outcome_assessed_at, regret_score)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'local', ?, ?, ?)
                """,
                    (
                        row_id,
                        data.get("choice", ""),
                        self._text(data.get("alternatives")),
                        data.get("rationale", ""),
                        data.get("confidence_at_decision"),
                        data.get("reversibility"),
                        data.get("project_id"),
                        data.get("session_id"),
                        data.get("transaction_id"),
                        data.get("goal_id"),
                        data.get("ai_id"),
                        ts,
                        # The assessment rides in the note since 1.16 (restamp_decision); a rebuild restored it, import did not.
                        outcome if (outcome := data.get("outcome")) in ("upheld", "reversed", "mixed") else None,
                        data.get("outcome_assessed_at") if outcome in ("upheld", "reversed", "mixed") else None,
                        regret
                        if isinstance(regret := data.get("regret_score"), (int, float)) and not isinstance(regret, bool)
                        else None,
                    ),
                )
                imported += 1
            except Exception as e:
                failed += 1
                logger.warning(f"Failed to import decision {str(decision_id)[:8]}: {e}")

        db.conn.commit()
        self._stats["decisions"] = {"imported": imported, "skipped": skipped, "total": len(ids), "failed": failed}
        return imported

    def import_assumptions(self, db) -> int:
        """Import assumptions from git notes into SQLite (the notes carry no transaction id).

        Same accounting and visibility rule as import_decisions: `skipped` is an id already present, a refused note is
        `failed`, and imported rows are `local`. An invalid status or confidence is normalised, not refused.
        """
        ids = self._discover_refs("refs/notes/empirica/assumptions/")
        imported = 0
        skipped = 0
        failed = 0

        cursor = db.conn.cursor()
        for assumption_id in ids:
            data = self._load_note(f"empirica/assumptions/{assumption_id}")
            if not data:
                continue

            ts = self._parse_timestamp(data.get("created_at"))
            if not ts:
                ts = datetime.now(timezone.utc).timestamp()

            row_id = data.get("assumption_id", assumption_id)
            if cursor.execute("SELECT 1 FROM assumptions WHERE id = ?", (row_id,)).fetchone():
                skipped += 1
                continue
            conf, status = data.get("confidence"), data.get("status")
            try:
                cursor.execute(
                    """
                    INSERT INTO assumptions
                    (id, assumption, confidence, status, project_id, session_id, transaction_id,
                     goal_id, created_by_ai, created_timestamp, visibility, due_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'local', ?)
                """,
                    (
                        row_id,
                        data.get("assumption", ""),
                        conf
                        if isinstance(conf, (int, float)) and not isinstance(conf, bool) and 0.0 <= conf <= 1.0
                        else None,
                        status if status in ("unverified", "verified", "falsified", "expired") else "unverified",
                        data.get("project_id"),
                        data.get("session_id"),
                        data.get("transaction_id"),
                        data.get("goal_id"),
                        data.get("ai_id"),
                        ts,
                        data.get("due_at"),
                    ),
                )
                imported += 1
            except Exception as e:
                failed += 1
                logger.warning(f"Failed to import assumption {str(assumption_id)[:8]}: {e}")

        db.conn.commit()
        self._stats["assumptions"] = {"imported": imported, "skipped": skipped, "total": len(ids), "failed": failed}
        return imported

    def import_goals(self, db) -> int:
        """Import goals from git notes into SQLite, with the task list each note carries."""
        from empirica.core.canonical.empirica_git.goal_note_state import insert_tasks

        ids = self._discover_refs("refs/notes/empirica/goals/")
        imported = 0
        skipped = 0
        tasks_imported = 0

        cursor = db.conn.cursor()
        for goal_id in ids:
            data = self._load_note(f"empirica/goals/{goal_id}")
            if not data:
                continue

            goal_data = dict(data.get("goal_data", {}))
            tasks = goal_data.pop("tasks", None)  # rows of their own (goal 25f4ab9a), not part of goal_data
            ts = self._parse_timestamp(data.get("created_at"))
            if not ts:
                ts = datetime.now(timezone.utc).timestamp()

            try:
                cursor.execute(
                    """
                    INSERT OR IGNORE INTO goals
                    (id, session_id, objective, scope, is_completed, status,
                     created_timestamp, project_id, transaction_id, goal_data, due_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                    (
                        data.get("goal_id", goal_id),
                        data.get("session_id"),
                        goal_data.get("objective", ""),
                        json.dumps(goal_data.get("scope", {})),
                        goal_data.get("is_completed", False),
                        goal_data.get("status", "in_progress"),
                        ts,
                        goal_data.get("project_id"),
                        goal_data.get("transaction_id"),
                        # goal_data is NOT NULL: without it INSERT OR IGNORE skipped every goal, silently (1.16, D3)
                        json.dumps(goal_data),
                        goal_data.get("due_at"),
                    ),
                )
                if cursor.rowcount > 0:
                    imported += 1
                    self._mark_local(cursor, "goals", data.get("goal_id", goal_id))
                else:
                    skipped += 1
                tasks_imported += insert_tasks(db.conn, data.get("goal_id", goal_id), tasks)
            except Exception as e:
                logger.warning(f"Failed to import goal {goal_id[:8]}: {e}")

        db.conn.commit()
        self._stats["goals"] = {"imported": imported, "skipped": skipped, "total": len(ids)}
        self._stats["tasks"] = {"imported": tasks_imported, "skipped": 0, "total": tasks_imported}
        return imported

    def import_sources(self, db) -> int:
        """Import sources from git notes, archived ones as archived (the rebuild restored them; import did not)."""
        from empirica.core.canonical.empirica_git.source_store import GitSourceStore, insert_source_from_note

        notes = GitSourceStore(workspace_root=self.workspace_root).discover_sources()
        imported = 0
        for note in notes:
            ts = self._parse_timestamp(note.get("created_at")) or datetime.now(timezone.utc).timestamp()
            try:
                imported += insert_source_from_note(db.conn, note, ts)
            except Exception as e:
                logger.warning(f"Failed to import source {str(note.get('source_id'))[:8]}: {e}")
        self._stats["sources"] = {"imported": imported, "skipped": len(notes) - imported, "total": len(notes)}
        return imported

    def import_all(self, db) -> dict[str, dict[str, int]]:
        """Import all artifact types from git notes.

        Args:
            db: SessionDatabase instance (must have open connection)

        Returns:
            Dict of stats per artifact type:
            {
                'findings': {'imported': N, 'skipped': N, 'total': N},
                'unknowns': {...},
                ...
            }
        """
        self._stats = {}
        # Restored rows are born local (_mark_local); the visibility notes then set their tags, exactly as the rebuild does,
        # so an import into an emptied database does not read every share as withdrawn at the next export (goal 8b802b67,
        # review round 8). A failure here is recorded in the stats, not swallowed.
        from empirica.core.canonical.empirica_git import graph_note_export as notes

        held_before: set[str] | None = None
        here_before = notes._held_ids(db.conn)
        began = time.time()
        notes_on = notes.visibility_notes_enabled()
        if notes_on:  # on by default; with EMPIRICA_VISIBILITY_NOTES=0, restored rows stay local (1.17.18 sweep)
            try:
                held_before = notes.prepare_visibility_rebuild(db.conn, self.workspace_root)
            except Exception as e:
                self._visibility_error = f"before import: {e}"

        self.import_findings(db)
        self.import_unknowns(db)
        self.import_dead_ends(db)
        self.import_mistakes(db)
        self.import_decisions(db)
        self.import_assumptions(db)
        self.import_goals(db)
        self.import_sources(db)
        details: dict = {}
        try:  # what was said beyond each entry's text, before the tags (goal 121b04f9)
            from empirica.core.canonical.empirica_git import detail_notes

            details["entries"] = detail_notes.restore_whole_entries(
                db.conn, detail_notes.noted_whole(self.workspace_root)
            )
            details["restored"] = detail_notes.apply_detail_notes(db.conn, self.workspace_root, here_before, began)
        except Exception as e:
            details["error"] = f"applying the detail notes: {e}"

        visibility: dict = {}
        if not notes_on:
            visibility["skipped"] = "visibility notes are off (EMPIRICA_VISIBILITY_NOTES=0)"
        elif held_before is not None:
            try:
                visibility["restored"] = notes.apply_visibility_notes(
                    db.conn, self.workspace_root, held_before=held_before
                )
            except Exception as e:
                visibility["error"] = f"applying the notes: {e}"
        else:
            visibility["error"] = getattr(self, "_visibility_error", "not run")

        total_imported = sum(s["imported"] for s in self._stats.values())
        total_skipped = sum(s["skipped"] for s in self._stats.values())
        total_notes = sum(s["total"] for s in self._stats.values())

        self._stats["_visibility"] = visibility
        self._stats["_details"] = details
        self._stats["_summary"] = {
            "imported": total_imported,
            "skipped": total_skipped,
            "total": total_notes,
        }

        return self._stats

    @property
    def stats(self) -> dict[str, dict[str, int]]:
        """Get import statistics from last run."""
        return self._stats
