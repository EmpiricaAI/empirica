"""`empirica sources-check` — source link-rot detection (artifact-hygiene WS1).

Probes the http(s) URLs in ``epistemic_sources`` and flags dead / auth-walled /
errored links. **SURFACE-ONLY**: it reports rot, it never deletes — per the
ARTIFACT_HYGIENE.md safety rule, "stale" is a judgment and any deletion goes
through ``delete-artifacts`` (dry-run + receipt) or ``source-archive``, the
operator's call. This is the smallest, safest mechanical slice of the
artifact-hygiene design (spec §7, work-stream 1).

Dependency-injected (``_list_sources`` / ``_probe``) so tests never touch the
network.
"""

from __future__ import annotations

import json
import logging
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)

# Status → category. Redirects resolve to live (the link works, maybe moved);
# 401/403 are auth-walled, not rot; 404/410 are the real dead signal; other
# non-2xx are surfaced as errors for review (could be transient 5xx).
_GATED_CODES = frozenset({401, 403})
_DEAD_CODES = frozenset({404, 410})


def _classify_status(status: int) -> tuple[str, str]:
    if 200 <= status < 400:
        return "live", str(status)
    if status in _GATED_CODES:
        return "gated", str(status)
    if status in _DEAD_CODES:
        return "dead", str(status)
    return "error", str(status)


def _default_probe(url: str, timeout: float = 6.0) -> tuple[str, str]:
    """Probe a URL → (category, detail); category ∈ live|dead|gated|error.

    HEAD first (cheap, no body); on 405/501 (server rejects HEAD) retry GET.
    A connection/DNS/timeout failure is treated as ``dead`` (unreachable).
    Caller-agnostic to redirects — urllib follows them, so a 3xx that lands on
    a 2xx reads as live.
    """
    ctx = ssl.create_default_context()
    headers = {"User-Agent": "empirica-sources-check/1.0"}

    def _attempt(method: str) -> tuple[str, str]:
        req = urllib.request.Request(url, method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            return _classify_status(resp.status)

    # HEAD first (cheap); if the server rejects HEAD (405/501) fall through to GET.
    try:
        return _attempt("HEAD")
    except urllib.error.HTTPError as e:
        if e.code not in (405, 501):
            return _classify_status(e.code)
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        return "dead", f"{type(e).__name__}: {e}"
    except Exception as e:  # defensive — a probe must not crash the sweep
        return "error", f"{type(e).__name__}: {e}"

    try:
        return _attempt("GET")
    except urllib.error.HTTPError as e:
        return _classify_status(e.code)
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        return "dead", f"{type(e).__name__}: {e}"
    except Exception as e:  # defensive
        return "error", f"{type(e).__name__}: {e}"


def _default_list_sources(project_id: str) -> list[dict]:
    """List this practice's epistemic_sources (reuses the canonical lister).

    Practice-scoped: a source-rot check that silently skips the rows sitting
    under a drifted project_id reports a clean corpus it never looked at.
    """
    from empirica.cli.command_handlers.artifact_log_commands import _query_epistemic_sources
    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase()
    rows = _query_epistemic_sources(db, project_id, None, "all", include_archived=False, practice_scope=True)
    try:  # the content identity lets a moved file be recognised by its content (goal 55e1b8c3)
        hashes = dict(db.conn.execute("SELECT id, content_hash FROM epistemic_sources").fetchall())
        for r in rows:
            r.setdefault("content_hash", hashes.get(r.get("id")))
    except Exception:
        pass
    return rows


def _git_lines(root: Path, *args: str) -> list[str]:
    import subprocess

    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return []
    return r.stdout.splitlines() if r.returncode == 0 else []


def _repo_key(value: str, root: Path) -> list[str]:
    """The repository-relative paths a source locator may name (as stored, or under the usual source folders)."""
    candidate = _local_path_from(value)
    if candidate.is_absolute():
        try:
            return [str(candidate.relative_to(root))]
        except ValueError:
            return []
    return [str(Path(prefix) / candidate) if prefix else str(candidate) for prefix in _SOURCE_PATH_PREFIXES]


def _file_hash(path: Path) -> str | None:
    import hashlib

    try:
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


#: Names too common to identify a moved document by name alone.
_GENERIC_NAMES = frozenset({"readme.md", "index.md", "index.html", "notes.md", "todo.md", "changelog.md", "skill.md"})


def find_moves(root: Path | None, missing: list[dict], sources: list[dict]) -> list[dict]:
    """Where each missing local source's file went, when that can be told (goal 55e1b8c3), in falling certainty:
    ``git_rename`` (a rename git recorded, followed through later renames); ``same_content`` (exactly one file in the
    repository with the same name and the recorded content_hash); ``same_name`` (exactly one file with that name, not
    a generic one, whose content differs or was never recorded: a suggestion, never applied by --apply). Never
    writes."""
    if root is None or not (root / ".git").exists() or not missing:
        return []
    renames: dict[str, str] = {}
    for line in reversed(_git_lines(root, "log", "-M", "--diff-filter=R", "--name-status", "--format=")):
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].startswith("R"):
            renames[parts[1]] = parts[2]
    by_name: dict[str, list[str]] = {}
    for rel in _git_lines(root, "ls-files", "-co", "--exclude-standard"):
        by_name.setdefault(Path(rel).name, []).append(rel)
    hashes = {s.get("id"): s.get("content_hash") for s in sources}
    moves: list[dict] = []
    for rec in missing:
        found, via = None, None
        for key in _repo_key(str(rec.get("url") or ""), root):
            new, hops = renames.get(key), 0
            while new and not (root / new).exists() and hops < 20:
                new, hops = renames.get(new), hops + 1
            if new and (root / new).exists():
                found, via = new, "git_rename"
                break
        want = hashes.get(rec.get("id"))
        name = _local_path_from(str(rec.get("url") or "")).name
        if not found and want:
            same = [rel for rel in by_name.get(name, []) if _file_hash(root / rel) == want]
            if len(same) == 1:
                found, via = same[0], "same_content"
        if not found and len(by_name.get(name, [])) == 1 and name.lower() not in _GENERIC_NAMES:
            found, via = by_name[name][0], "same_name"  # edited since, or no recorded content: a suggestion only
        if found:
            # new_path is shown; rel_path is what gets stored, repo-relative like every other source (1.18.2 sweep)
            moves.append({**rec, "new_path": str(root / found), "rel_path": found, "via": via})
    return moves


def _default_repoint(source_id: str, new_path: str) -> dict:
    """Re-point one source through source-update (new location, rehash, audit entry, git note restamped)."""
    import contextlib
    import io
    from types import SimpleNamespace

    from empirica.cli.command_handlers.sources_update_commands import handle_source_update_command

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = handle_source_update_command(SimpleNamespace(source_id=source_id, url=new_path, output="json"))
    try:
        result = json.loads(buf.getvalue() or "{}")
    except ValueError:
        result = {"error": buf.getvalue().strip()[:200]}
    result["ok"] = rc == 0 and bool(result.get("ok", rc == 0))
    return result


#: What this run could not read, by part, with the cause. The *_safe helpers degrade to empty so the check still
#: reports, but empty reads as "nothing due / none held" under ok:true: each failure is recorded here and returned as
#: `unreadable` (silent-handler pass, goal 61da889f).
_UNREAD: dict[str, str] = {}


def _unread(part: str, e: BaseException) -> None:
    _UNREAD[part] = f"{type(e).__name__}: {e}"
    logger.warning("sources-check: %s could not be read: %s", part, e)


def _derive_corpus_standing(sources: list[dict]) -> dict:
    """Roll up derived standing across the corpus — the gardening view.

    Computed on read from the outcome trail (never stored). Reports the counts a
    practice can ACT on, and keeps "no evidence yet" visibly distinct from a verdict:
    a corpus of brand-new sources should read as unproven, not as bad.

    Reads the evidence columns DIRECTLY rather than trusting the passed source dicts.
    The injected lister returns a display shape that carries neither
    `lifecycle_audit_log` nor `last_reviewed_at`, so deriving from it reported every
    source as never-reviewed moments after stamping 25 review verdicts — a metric
    confidently contradicting a write it had just made. Fail-open: an empty rollup
    beats a wrong one.
    """
    import json as _json
    import time as _time

    from empirica.core.sources.sanctify import derive_standing

    rollup = {"scored": 0, "uncited": 0, "never_reviewed": 0, "review_overdue": 0, "implicated_failures": 0}
    if not sources:
        return rollup
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
    except Exception as e:
        _unread("standing", e)
        return rollup  # no DB (CI / bare checkout) — report nothing, claim nothing

    try:
        now = _time.time()
        cur = db.conn.cursor()
        rows = cur.execute(
            "SELECT id, lifecycle_audit_log, last_reviewed_at FROM epistemic_sources WHERE COALESCE(archived, 0) = 0"
        ).fetchall()
        cited = {
            r[0]
            for r in cur.execute("SELECT DISTINCT to_id FROM artifact_edges WHERE relation = 'sourced_from'").fetchall()
        }
        for sid, log, reviewed_at in rows:
            try:
                events = _json.loads(log) if log else []
                if not isinstance(events, list):
                    events = []
            except (TypeError, ValueError):
                events = []
            st = derive_standing(
                events,
                citation_count=1 if sid in cited else 0,
                last_reviewed_at=reviewed_at,
                now=now,
            )
            rollup["scored"] += 1
            rollup["uncited"] += 1 if st["relevance"]["status"] == "uncited" else 0
            rollup["never_reviewed"] += 1 if st["never_reviewed"] else 0
            rollup["review_overdue"] += 1 if st["review_overdue"] else 0
            rollup["implicated_failures"] += st["accuracy_basis"]["implicated_failures"]
        return rollup
    except Exception as e:
        _unread("standing", e)
        return rollup
    finally:
        db.close()


def _stamp_checks(verdicts: dict) -> int:
    """Record a TIMESTAMPED check verdict per checked source (`last_checked_at`, `check_verdict`).

    A check says the file is there or the URL answers; it is not a review (goal 15ad49c2): until 2026-12-08 this wrote
    the review columns, so every present source read as reviewed. A review is a practitioner's verdict, recorded with
    `source-update --review`. Writing the check verdict keeps "unchecked since X" queryable (decision f5c59ec8).

    Schema-resilient: DBs predating the check columns are left alone rather than failing the check.
    """
    if not verdicts:
        return 0
    import sqlite3
    from datetime import datetime, timezone

    from empirica.data.session_database import SessionDatabase

    now = datetime.now(timezone.utc).isoformat()
    try:
        db = SessionDatabase()
    except Exception:
        # No resolvable session DB — CI, a bare checkout, or an injected/faked source
        # list. Recording the cadence is a SIDE EFFECT of the audit; it must never
        # decide whether the audit itself can run.
        return 0
    try:
        stamped = 0
        for source_id, verdict in verdicts.items():
            try:
                db.conn.execute(
                    "UPDATE epistemic_sources SET last_checked_at = ?, check_verdict = ? WHERE id = ?",
                    (now, verdict, source_id),
                )
                stamped += 1
            except sqlite3.OperationalError:
                return 0  # pre-check-columns schema — nothing to stamp
        db.conn.commit()
        return stamped
    finally:
        db.close()


def _resolve_project_id(args) -> str | None:
    project_id = getattr(args, "project_id", None)
    if project_id:
        return project_id
    from empirica.utils.session_resolver import InstanceResolver as R

    try:
        root = _practice_root()
        if root:
            return R.project_id_from_db(str(root))
    except Exception:
        pass
    return None


# Conventional locations a stored source path may resolve against, relative to the
# project root — mirrors the daemon's `_SOURCE_PATH_PREFIXES` so a source the daemon
# can serve is never reported rotted here (and vice versa).
_SOURCE_PATH_PREFIXES = ("", ".empirica/sources", "docs", "docs/sources")


def _is_non_local_uri(value: str) -> bool:
    """True for a non-http URI scheme the DISK check cannot speak to
    (mailto:, ftp:, doi:, cortex: ...).

    `file:` is deliberately EXCLUDED: a `file://` URI names a local path, so the
    disk check has plenty to say about it. Exempting it as "out of scope" silently
    excused a whole class of local sources from rot-checking — the opposite of what
    the check exists for. Found during a gardening pass: a source whose target had
    simply moved sat unverifiable behind the exemption.

    Windows drive letters ("C:\\x") are excluded by requiring a multi-character
    scheme.
    """
    v = value.strip()
    if v.lower().startswith("file:"):
        return False
    return bool(re.match(r"^[a-z][a-z0-9+.-]+:", v, re.IGNORECASE))


def _local_path_from(value: str) -> Path:
    """Resolve a source locator to a filesystem path, unwrapping `file://`."""
    v = value.strip()
    if v.lower().startswith("file:"):
        from urllib.parse import unquote, urlparse

        return Path(unquote(urlparse(v).path))
    return Path(v)


def _referent_exists(candidate: Path) -> bool:
    """Is the referent still there?

    `.exists()` rather than `.is_file()`: a source may legitimately point at a
    DIRECTORY (a repo, a docs tree, a practice root). Requiring a regular file
    reported those as rotted while they sat present on disk — a false `missing`
    that sends a gardener to repair something unbroken.
    """
    return candidate.exists()


def _looks_like_a_path(value: str) -> bool:
    """Distinguish a locator from a row where `source_url` holds prose.

    Real rows carry titles in this column — e.g. "LarQL - Neural Model as Database"
    - which can never resolve to a file. Calling those "missing" would send a
    gardener hunting for a file that never existed; they need re-pointing, not a
    search. Treat a value as a path only if it has a separator or a short
    file-extension suffix.
    """
    if _is_non_local_uri(value):
        return False
    if "/" in value or "\\" in value:
        return True
    suffix = Path(value).suffix
    return bool(suffix) and len(suffix) <= 6 and " " not in suffix


def _classify_local_source(value: str, project_root: Path | None) -> tuple[str, str]:
    """Classify a non-URL source: ``ok`` | ``missing`` | ``not_a_locator`` | ``out_of_scope``.

    ``out_of_scope`` is deliberately distinct from ``not_a_locator``: a ``mailto:`` /
    ``ftp:`` / ``doi:`` value IS a valid locator, it simply is not a local file, so
    the disk check has nothing to say about it. Reporting it as a rotted or
    unpointed source would send a gardener to fix something that is not broken.
    """
    if _is_non_local_uri(value):
        return "out_of_scope", "non-http URI — not a local file"
    if not _looks_like_a_path(value):
        return "not_a_locator", "source_url holds a title/label, not a path"
    candidate = _local_path_from(value)
    if candidate.is_absolute():
        if _referent_exists(candidate):
            return "ok", str(candidate)
        return "missing", f"absolute path not on disk: {candidate}"
    if project_root is None:
        return "out_of_scope", "the practice's folder is not known here, so nobody looked"
    tried = 0
    if project_root:
        for prefix in _SOURCE_PATH_PREFIXES:
            resolved = (project_root / prefix / candidate) if prefix else (project_root / candidate)
            tried += 1
            if _referent_exists(resolved):
                return "ok", str(resolved)
    return "missing", f"not found under project root (tried {tried} location(s))"


def _is_probeable(url) -> bool:
    return isinstance(url, str) and url.startswith(("http://", "https://"))


def _parse_discovered_at(value) -> float | None:
    """Best-effort parse of a source's discovered_at into a unix timestamp."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        s = value.strip()
        try:
            return float(s)  # already a unix-ts string
        except ValueError:
            pass
        try:
            from datetime import datetime

            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except (ValueError, OSError):
            return None
    return None


def _should_probe(discovered_at, staleness_days: int, now: float) -> bool:
    """True if a source is due for a re-probe.

    ``staleness_days <= 0`` probes everything. Otherwise a source is probed once
    it's older than the threshold; fresh sources (just added, presumed live) are
    skipped to keep the sweep cheap. An unparseable/absent ``discovered_at``
    probes anyway — never skip on missing data.
    """
    if staleness_days <= 0:
        return True
    ts = _parse_discovered_at(discovered_at)
    if ts is None:
        return True
    return (now - ts) >= staleness_days * 86400


def review_due(conn, limit: int = 5) -> list[dict]:
    """The cited sources nobody has reviewed, most cited first (goal 15ad49c2): where a practitioner's look is worth
    most. An uncited source is not urgent; a reviewed one is not due."""
    rows = conn.execute(
        "SELECT s.id, s.title, COUNT(e.from_id) AS n FROM epistemic_sources s "
        "JOIN artifact_edges e ON e.to_id = s.id AND e.relation = 'sourced_from' "
        "WHERE COALESCE(s.archived, 0) = 0 AND s.last_reviewed_at IS NULL "
        "GROUP BY s.id ORDER BY n DESC, s.title LIMIT ?",
        (limit,),
    ).fetchall()
    return [
        {"id": r[0], "title": r[1], "citations": r[2],
         "command": f"empirica source-update --source-id {r[0]} --review valid   # or stale, superseded, irrelevant"}
        for r in rows
    ]  # fmt: skip


def _review_due_safe(limit: int = 5) -> list[dict]:
    try:
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
    except Exception as e:
        _unread("review_due", e)
        return []
    try:
        return review_due(db.conn, limit)
    except Exception as e:
        _unread("review_due", e)
        return []
    finally:
        db.close()


def _web_garden_safe(project_root: Path | None) -> dict:
    """Web pages this practice keeps reading that are not sources, and how many POSTFLIGHT candidates were later
    linked, by score band (goal 34b9961d). Empty when it cannot be told; never raises."""
    if project_root is None:
        return {}
    try:
        from empirica.core.web_sources import candidate_outcomes, recurring_unregistered
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
    except Exception as e:
        _unread("web", e)
        return {}
    try:
        return {
            "recurring_unregistered": recurring_unregistered(db.conn, project_root),
            "candidates": candidate_outcomes(db.conn, project_root),
        }
    except Exception as e:
        _unread("web", e)
        return {}
    finally:
        db.close()


def _format_web(web: dict) -> list[str]:
    lines = []
    recurring = web.get("recurring_unregistered") or []
    if recurring:
        lines.append(f"  Web pages read again and again, not sources: {len(recurring)}")
        for r in recurring:
            lines.append(f"    - {r['url'][:70]} ({r['conversations']} conversations, {r['reads']} reads)")
        lines.append("    (register the ones the work rests on: empirica source-add --url <url> --visibility shared)")
    cand = web.get("candidates") or {}
    if cand.get("shown"):
        bands = ", ".join(f"{k}: {v['linked']}/{v['shown']}" for k, v in (cand.get("by_band") or {}).items())
        lines.append(f"  POSTFLIGHT web candidates linked since shown: {cand['linked']}/{cand['shown']} ({bands})")
    return lines


def _importance_safe(project_root: Path | None) -> dict:
    """Importance groups and the (at most four) to ask a person this pass, with relevance bands (goal 17ef026d).
    Empty when it cannot be told; never raises."""
    if project_root is None:
        return {}
    try:
        from empirica.core.source_importance import groups_to_ask, importance_groups
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
    except Exception as e:
        _unread("importance", e)
        return {}
    try:
        from empirica.core.source_importance import archive_candidates

        groups = importance_groups(db.conn, project_root)
        bands = {b: sum(g["bands"][b] for g in groups) for b in ("active", "dormant", "unused")}
        return {"groups": len(groups), "relevance": bands, "unconfirmed": sum(g["unconfirmed"] for g in groups),
                "ask": groups_to_ask(groups), "archive_candidates": archive_candidates(db.conn, project_root)}  # fmt: skip
    except Exception as e:
        _unread("importance", e)
        return {}
    finally:
        db.close()


def _backfill_safe() -> int:
    """With --apply: tie past sources to the goals of the transaction open when they were added (inferred)."""
    try:
        from empirica.core.source_importance import backfill_goal_links
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
    except Exception as e:
        _unread("goal_links", e)
        return 0
    try:
        return backfill_goal_links(db.conn)
    except Exception as e:
        _unread("goal_links", e)
        return 0
    finally:
        db.close()


def _held_for_others_safe(project_root: Path | None) -> list[dict]:
    """Sources whose file lives in another practice's repository (goal 5523eef5); never raises."""
    if project_root is None:
        return []
    try:
        from empirica.core.practice_pointer import held_for_others
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
    except Exception as e:
        _unread("held_for_others", e)
        return []
    try:
        return held_for_others(db.conn, project_root)
    except Exception as e:
        _unread("held_for_others", e)
        return []
    finally:
        db.close()


def _format_held(held: list[dict]) -> list[str]:
    if not held:
        return []
    ready = [h for h in held if h.get("command")]
    lines = [f"  Owned by another practice: {len(held)} ({len(ready)} can point at the owner's source now)"]
    for h in held[:6]:
        lines.append(f"    - {str(h.get('title'))[:40]} -> {h['owner']}: {h.get('command') or h.get('action')}")
    return lines


def _format_importance(imp: dict) -> list[str]:
    if not imp.get("groups"):
        return []
    rel = imp.get("relevance") or {}
    lines = [
        f"  Relevance (90 days): {rel.get('active', 0)} active, {rel.get('dormant', 0)} dormant, "
        f"{rel.get('unused', 0)} unused; importance unconfirmed: {imp.get('unconfirmed', 0)} in {imp['groups']} group(s)"
    ]
    for g in imp.get("ask") or []:
        lines.append(
            f"    ask: {g['group']} ({g['unconfirmed']} unconfirmed, predicted {g['predicted'] or '-'}): {g['why']}"
        )
    archive = imp.get("archive_candidates") or []
    if archive:
        lines.append(f"    archive candidates: {len(archive)} (peripheral, no use for 90 days, no open goal); ask, then "
                     "empirica source-archive --source-id <id> --reason user_deleted (a person's choice; reversible)")  # fmt: skip
    if imp.get("ask"):
        lines.append(
            "    (confirm per group with update-artifacts: one {type: source, id, importance} per id in the group's"
            " unconfirmed_ids; the gardening skill asks these as predicted-answer questions)"
        )
    return lines


def _with_url_suggestions(not_a_locator: list[dict], project_root: Path | None) -> list[dict]:
    """Each title-only source with the pages this practice read that it most likely names, and the command that
    re-points it to the first (goal e48f3a0f). Unchanged when nothing can be told; never raises."""
    if not not_a_locator or project_root is None:
        return not_a_locator
    try:
        import shlex

        from empirica.core.web_sources import suggest_urls

        texts = {r.get("id"): f"{r.get('title') or ''} {r.get('url') or ''}" for r in not_a_locator}
        found = suggest_urls(list(texts.values()), project_root)
    except Exception:
        return not_a_locator
    out = []
    for r in not_a_locator:
        urls = found.get(texts[r.get("id")]) or []
        if urls:
            r = {**r, "suggested_urls": urls,
                 "command": f"empirica source-update --source-id {r.get('id')} --url {shlex.quote(urls[0])}"}  # fmt: skip
        out.append(r)
    return out


def _format_moved(moved: list[dict]) -> list[str]:
    if not moved:
        return []
    done = [m for m in moved if m.get("repointed")]
    lines = [f"  MOVED:            {len(moved)}  ({len(done)} re-pointed)"]
    for m in moved[:10]:
        tag = "re-pointed" if m.get("repointed") else m["command"]
        lines.append(f"    - {str(m.get('title'))[:40]} ({m.get('via')}) — {tag}")
    if any(not m.get("repointed") and m.get("via") != "same_name" for m in moved):
        lines.append("    (re-point the git_rename and same_content ones with: empirica sources-check --apply)")
    if any(m.get("via") == "same_name" for m in moved):
        lines.append("    (same_name: same file name, different content; check it, then run its command)")
    return lines


def _format_changed(changed: list[dict]) -> list[str]:
    if not changed:
        return []
    done = [c for c in changed if c.get("refreshed")]
    lines = [f"  CHANGED since registered: {len(changed)}  ({len(done)} refreshed)"]
    for c in changed[:5]:
        lines.append(f"    - {str(c.get('title'))[:44]}" + (" — refreshed" if c.get("refreshed") else ""))
    if len(done) < len(changed):
        lines.append("    (refresh their recorded content with: empirica sources-check --apply)")
    return lines


def _format_human(result: dict) -> str:
    lines = [
        f"🔗 sources-check — {result['checked']} URL(s) probed "
        f"({result['live']} live, {len(result['dead'])} dead, "
        f"{len(result['gated'])} gated, {len(result['errored'])} errored; "
        f"{result['skipped_no_url']} non-URL + {result.get('skipped_fresh', 0)} "
        f"fresh(<{result.get('staleness_days', 0)}d) skipped)",
    ]
    for tag, rows in (("DEAD", result["dead"]), ("GATED", result["gated"]), ("ERROR", result["errored"])):
        for r in rows:
            lines.append(f"  [{tag}] {r['status']:<20} {r.get('title') or '?'} — {r['url']}")
    if not (result["dead"] or result["gated"] or result["errored"]):
        lines.append("  ✅ all probed source links resolve")
    else:
        lines.append(
            "  (surface-only — dead links stay logged. To retire one: "
            "`empirica delete-artifacts` (dry-run+receipt) or `source-archive`.)"
        )

    local_missing = result.get("local_missing") or []
    not_a_locator = result.get("not_a_locator") or []
    if result.get("local_ok") or local_missing or not_a_locator or result.get("moved") or result.get("changed"):
        lines.append(f"  Local files OK:   {result.get('local_ok', 0)}")
        if local_missing:
            lines.append(f"  MISSING on disk:  {len(local_missing)}")
            for r in local_missing[:5]:
                lines.append(f"    - {str(r.get('title'))[:44]} — {r.get('status')}")
        lines.extend(_format_moved(result.get("moved") or []))
        lines.extend(_format_changed(result.get("changed") or []))
    lines.extend(_format_web(result.get("web") or {}))
    lines.extend(_format_importance(result.get("importance") or {}))
    lines.extend(_format_held(result.get("held_for_others") or []))
    due = result.get("review_due") or []
    if due:
        lines.append(f"  Most-cited sources nobody has reviewed: {len(due)}")
        for d in due:
            lines.append(f"    - {str(d.get('title'))[:44]} ({d.get('citations')} citing) — {d['command']}")
        if not_a_locator:
            lines.append(f"  Not a locator:    {len(not_a_locator)}  (source_url holds a title — re-point these)")
            for r in not_a_locator[:5]:
                hint = f" — likely {r['suggested_urls'][0]}" if r.get("suggested_urls") else ""
                lines.append(f"    - {str(r.get('title'))[:44]}{hint}")
            if any(r.get("suggested_urls") for r in not_a_locator):
                lines.append("    (check a suggestion, then run its source-update command from --output json)")

    unreadable = result.get("unreadable") or {}
    if unreadable:
        lines.append(f"  Not read this run, so not judged: {', '.join(f'{k} ({v})' for k, v in unreadable.items())}")
    return "\n".join(lines)


def _practice_root() -> Path | None:
    """The practice whose sources this run reads and may change: the one of the store it opens. Files are looked for there and
    nowhere else, so a store of one practice is never compared with the files of another.

    The session names the practice; with none on file (a plain shell, a scheduled job) the folder this runs in does. None when
    neither is the store's: an old terminal record can name one practice while a person stands in another."""
    try:
        from empirica.config.path_resolver import get_session_db_path
        from empirica.utils.session_resolver import InstanceResolver as _R
        from empirica.utils.yaml_cache import _practice_root as practice_here

        named = [Path(p) for p in (_R.project_path(), practice_here(Path.cwd())) if p]
        store = Path(get_session_db_path()).resolve()
        # By the .empirica folder and not by the practice's: a worktree links to that of the main checkout
        own = next((p for p in named if (p / ".empirica").resolve() == store.parents[1]), None)
        if own or not named or (store.parents[2] / ".empirica" / "project.yaml").exists():
            return own  # the last: the store of another practice, whatever variable names it
        chosen = [os.environ.get(v) for v in ("EMPIRICA_SESSION_DB", "EMPIRICA_DATA_DIR", "EMPIRICA_WORKSPACE_ROOT")]
        elsewhere = [Path(v).expanduser().resolve() for v in chosen if v]
        # A store a person put elsewhere names no folder; the session or the place says whose it is
        return named[0] if any(e == store or e in store.parents for e in elsewhere) else None
    except Exception:
        return None


def _may_apply(root: Path | None, project_id: str | None = None) -> bool:
    """Whether ``--apply`` would change the practice at ``root`` with its own files. source-update finds a relative path through
    the session, or, with none on file, from the repository or folder it runs in; all of them have to be that practice. So has
    a ``project_id`` a person gave: it labels the report and does not choose the store."""
    if root is None:
        return False
    from empirica.utils.session_resolver import InstanceResolver as _R

    if project_id and project_id != _R.project_id_from_db(str(root)):
        return False
    session = _R.project_path()
    acts_in = [Path(session)] if session else [Path.cwd()]
    if not session:
        top = _git_lines(Path.cwd(), "rev-parse", "--show-toplevel")
        acts_in += [Path(top[0])] if top else []
    return all(place.resolve() == root.resolve() for place in acts_in)


def _check_local_sources(sources: list[dict], project_root: Path | None, verdicts: dict):
    """(ok count, missing, not a locator) for the non-URL sources; records each verdict in ``verdicts``."""
    local_ok = 0
    local_missing: list[dict] = []
    not_a_locator: list[dict] = []
    present: list[dict] = []
    for s in sources:
        value = s.get("url") or s.get("source_url")
        if not value or _is_probeable(value):
            continue
        category, detail = _classify_local_source(str(value), project_root)
        if category == "out_of_scope":
            continue  # not a local file — the disk check has nothing to say
        rec = {"id": s.get("id"), "title": s.get("title"), "url": value, "status": detail}
        verdicts[s.get("id")] = category
        if category == "ok":
            local_ok += 1
            present.append({**rec, "path": detail})
        elif category == "missing":
            local_missing.append(rec)
        else:
            not_a_locator.append(rec)
    return local_ok, local_missing, not_a_locator, present


def find_changed(present: list[dict], sources: list[dict]) -> list[dict]:
    """Present local sources whose file no longer matches the recorded content identity (goal 15ad49c2). A source with
    no recorded identity, or a folder, is skipped: there is nothing to compare."""
    hashes = {s.get("id"): s.get("content_hash") for s in sources}
    out = []
    for rec in present:
        old = hashes.get(rec.get("id"))
        path = Path(rec.get("path") or "")
        if not old or not path.is_file():
            continue
        new = _file_hash(path)
        if new and new != old:
            out.append({**rec, "old_hash": old, "new_hash": new})
    return out


def _apply_refresh(changed: list[dict], apply: bool, do_refresh: Callable[[str], dict]) -> list[dict]:
    """Each changed source with the command that refreshes it; with ``apply``, refreshed through ``do_refresh``."""
    out = []
    for c in changed:
        c = {**c, "command": f"empirica source-update --source-id {c.get('id')}"}
        if apply:
            result = do_refresh(str(c.get("id")))
            c["refreshed"] = bool(result.get("ok"))
            if result.get("body_pushed") is not None:
                c["body_pushed"] = result["body_pushed"]
            if not c["refreshed"]:
                c["refresh_error"] = result.get("error")
        out.append(c)
    return out


def _make_default_refresh() -> Callable[[str], dict]:
    """source-update (rehash, audit entry), then, for a shared source whose body Cortex already holds, the new body:
    nothing that was not already on Cortex leaves the machine. The held set is fetched once per run."""
    held_cache: dict = {}

    def refresh(source_id: str) -> dict:
        import contextlib
        import io
        from types import SimpleNamespace

        from empirica.cli.command_handlers.sources_update_commands import handle_source_update_command

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = handle_source_update_command(SimpleNamespace(source_id=source_id, url=None, output="json"))
        try:
            result = json.loads(buf.getvalue() or "{}")
        except ValueError:
            result = {"error": buf.getvalue().strip()[:200]}
        result["ok"] = rc == 0 and bool(result.get("ok", rc == 0))
        if result["ok"]:
            result["body_pushed"] = _push_body_if_held(source_id, held_cache)
        return result

    return refresh


def _push_body_if_held(source_id: str, held_cache: dict) -> bool | None:
    """Push the refreshed body when the source is shared or public, registered on Cortex, and Cortex holds a body for
    it; None when none of that applies, never raises."""
    try:
        from types import SimpleNamespace

        from empirica.cli.command_handlers import sources_reconcile_commands as rc
        from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config
        from empirica.data.session_database import SessionDatabase

        db = SessionDatabase()
        try:
            cur = db.conn.execute(
                "SELECT cortex_uuid, size_bytes, canonical_path, mime_type, source_type, visibility "
                "FROM epistemic_sources WHERE id = ?",
                (source_id,),
            )
            row = cur.fetchone()
            data = dict(zip([d[0] for d in cur.description], row, strict=False)) if row else {}
        finally:
            db.close()
        if not data.get("cortex_uuid") or data.get("visibility") not in ("shared", "public", "people"):
            return None
        cortex_url, bearer = _resolve_cortex_config(SimpleNamespace())
        if not (cortex_url and bearer):
            return None
        if "held" not in held_cache:
            held_cache["held"] = rc._catalogue_held(cortex_url, bearer)
        held = held_cache["held"]
        if rc._held_state(data["cortex_uuid"], data, held) != "stale":
            return None  # not held (not this path's business), or Cortex already holds this text
        pushed = rc._maybe_push_small_body(cortex_url, bearer, data["cortex_uuid"], data, replace=True)
        return bool(pushed and pushed.get("pushed"))
    except Exception:
        return None


def _apply_moves(moves: list[dict], repoint: bool, do_repoint: Callable[[str, str], dict]) -> list[dict]:
    """Each move with the command that re-points it; with ``repoint``, applied through ``do_repoint``."""
    import shlex

    out = []
    for m in moves:
        m = {**m, "command": f"empirica source-update --source-id {m.get('id')} --url {shlex.quote(m['new_path'])}"}
        if repoint and m.get("via") != "same_name":  # a name alone is a suggestion: a person confirms it
            result = do_repoint(str(m.get("id")), m.get("rel_path") or m["new_path"])
            m["repointed"] = bool(result.get("ok"))
            if not m["repointed"]:
                m["repoint_error"] = result.get("error")
        out.append(m)
    return out


def _merge_copies(apply: bool, output_format: str) -> int:
    """`sources-check --merge`: the sources that are registered more than once, and with --apply one of each. What names a copy names the
    one that stays, the copy is archived as superseded by it; nothing is deleted."""
    from empirica.cli.command_handlers.artifact_log_commands import archive_source
    from empirica.core.canonical.empirica_git.due_note import restamp_source
    from empirica.core.source_prompt import _db_practice_root
    from empirica.core.sources.identity import copies, move_references
    from empirica.data.session_database import SessionDatabase

    db = SessionDatabase()
    try:
        groups = copies(db.conn, _db_practice_root(db.conn))
        report, failed = [], []
        shown = ("id", "title", "visibility", "citations")
        for group in groups:
            keep, ready = group["keep"], apply and not group["sharing_differs"]
            entry = {
                "address": keep["source_url"] or keep["canonical_path"],
                "keep": {k: keep[k] for k in shown},
                "copies": [{k: r[k] for k in shown} for r in group["copies"]],
                "sharing_differs": group["sharing_differs"],
                "merged": ready,
            }
            report.append(entry)
            for copy in group["copies"] if ready else ():
                try:
                    move_references(db.conn, copy, keep)
                    row = db.conn.execute(
                        "SELECT id, project_id, title, archived, lifecycle_audit_log FROM epistemic_sources WHERE id = ?",
                        (copy["id"],),
                    ).fetchone()
                    archive_source(db, row, "superseded", keep["id"])
                except Exception as e:
                    entry["merged"] = False
                    failed.append(f"{copy['id']}: {type(e).__name__}: {e}")
            if ready:
                restamp_source(db.conn, keep["id"])
    finally:
        db.close()
    extra = sum(len(e["copies"]) for e in report)
    if output_format == "json":
        answer = {
            "ok": not failed,
            "applied": apply,
            "sources": len(report),
            "copies": extra,
            "groups": report,
            "failed": failed,
        }
        print(json.dumps(answer, indent=2))
        return 1 if failed else 0
    if not report:
        print("Every source is registered once.")
        return 0
    print(f"{len(report)} source(s) are registered more than once, {extra} copies:")
    for entry in report:
        print(f"  {entry['address']}")
        for word, row in (
            ("keeps", entry["keep"]),
            *((("merged" if entry["merged"] else "copy"), r) for r in entry["copies"]),
        ):
            print(
                f"    {word:7} {row['id'][:8]}  {row['visibility'] or 'local'}, cited {row['citations']}x, {row['title'][:60]}"
            )
        if entry["sharing_differs"]:
            print(
                "    not merged: they are shared differently. Give them one visibility (update-artifacts), then merge."
            )
    for line in failed:
        print(f"  not merged: {line}")
    if not apply:
        print("Nothing changed. With --apply the citations move to the one kept and the copies are archived.")
    return 1 if failed else 0


def handle_sources_check_command(
    args,
    *,
    _list_sources: Callable[[str], list[dict]] = _default_list_sources,
    _probe: Callable[[str, float], tuple[str, str]] = _default_probe,
    _project_root: Path | None = None,
    _repoint: Callable[[str, str], dict] = _default_repoint,
    _refresh: Callable[[str], dict] | None = None,
) -> int:
    """`empirica sources-check` — probe source URLs, surface link-rot.

    Exit 1 iff any source URL is confirmed DEAD (404/410/unreachable) — usable
    as a CI/hygiene gate. gated/errored do NOT fail (auth-walled or transient).
    """
    output_format = getattr(args, "output", "human")
    timeout = float(getattr(args, "timeout", 6.0))

    project_id = _resolve_project_id(args)
    if not project_id:
        sys.stderr.write(
            "sources-check: which practice's sources to check is not clear from here. Run it in the practice's own folder (its "
            "root), or in a session of that practice.\n"
        )
        return 1

    if (
        getattr(args, "apply", False)
        and _project_root is None
        and not _may_apply(_practice_root(), getattr(args, "project_id", None))
    ):
        sys.stderr.write(
            "sources-check: --apply changes sources, and from here it could take the files of another practice. Run it in a session "
            "of the practice, or in its root folder. Without --apply it reports what it finds.\n"
        )
        return 1

    if getattr(args, "merge", False):
        return _merge_copies(bool(getattr(args, "apply", False)), output_format)

    try:
        sources = _list_sources(project_id)
    except Exception as e:
        sys.stderr.write(f"sources-check: failed to list sources: {type(e).__name__}: {e}\n")
        return 1

    has_url = [s for s in sources if _is_probeable(s.get("url") or s.get("source_url"))]
    skipped = len(sources) - len(has_url)

    # Per-practice staleness (hygiene_policy WS2): only re-probe sources older
    # than the threshold — fresh ones are presumed live. --staleness-days
    # overrides the policy; 0 probes everything.
    staleness_days = getattr(args, "staleness_days", None)
    if staleness_days is None:
        from empirica.config.hygiene_policy import resolve_hygiene_policy

        staleness_days = int(resolve_hygiene_policy().get("source_staleness_days", 30))
    now = time.time()
    probeable = [s for s in has_url if _should_probe(s.get("discovered_at"), staleness_days, now)]
    fresh_skipped = len(has_url) - len(probeable)

    live = 0
    dead: list[dict] = []
    gated: list[dict] = []
    errored: list[dict] = []
    verdicts: dict = {}
    for s in probeable:
        url = s.get("url") or s.get("source_url")
        category, detail = _probe(url, timeout)
        rec = {"id": s.get("id"), "title": s.get("title"), "url": url, "status": detail}
        verdicts[s.get("id")] = category
        if category == "live":
            live += 1
        elif category == "gated":
            gated.append(rec)
        elif category == "dead":
            dead.append(rec)
        else:
            errored.append(rec)

    # Local (non-URL) sources: the URL probe skips these entirely, so file rot was
    # invisible — measured 25 of 50 unservable on one practice while sources-check
    # reported clean. A source whose file is gone is exactly as dead as a 404.
    project_root = _project_root if _project_root is not None else _practice_root()
    local_ok, local_missing, not_a_locator, present = _check_local_sources(sources, project_root, verdicts)
    not_a_locator = _with_url_suggestions(not_a_locator, project_root)
    apply = bool(getattr(args, "apply", False))
    changed = _apply_refresh(find_changed(present, sources), apply, _refresh or _make_default_refresh())

    moved = _apply_moves(find_moves(project_root, local_missing, sources), apply, _repoint)
    moved_ids = {m.get("id") for m in moved}
    local_missing = [r for r in local_missing if r.get("id") not in moved_ids]
    for m in moved:
        if m.get("repointed"):
            verdicts[m.get("id")] = "ok"

    stamped = _stamp_checks(verdicts)
    _UNREAD.clear()  # this run's record starts here: the parts below are the ones that can fail unread
    standing = _derive_corpus_standing(sources)

    result = {
        "ok": True,
        "project_id": project_id,
        "checked": len(probeable),
        "checks_stamped": stamped,
        "review_due": _review_due_safe(),
        "web": _web_garden_safe(project_root),
        "goal_links_inferred": _backfill_safe() if apply else 0,
        "importance": _importance_safe(project_root),
        "held_for_others": _held_for_others_safe(project_root),
        "standing": standing,
        "local_ok": local_ok,
        "local_missing": local_missing,
        "moved": moved,
        "changed": changed,
        "not_a_locator": not_a_locator,
        "live": live,
        "dead": dead,
        "gated": gated,
        "errored": errored,
        "skipped_no_url": skipped,
        "skipped_fresh": fresh_skipped,
        "staleness_days": staleness_days,
    }
    if _UNREAD:
        result["unreadable"] = dict(_UNREAD)

    if output_format == "json":
        sys.stdout.write(json.dumps(result, indent=2) + "\n")
    else:
        sys.stdout.write(_format_human(result) + "\n")

    unfixed = any(not m.get("repointed") for m in moved) or (apply and any(not c.get("refreshed") for c in changed))
    return 1 if (dead or local_missing or unfixed) else 0  # a refresh --apply could not make fails too (1.18.2 sweep)
