"""Source importance and relevance (goal 17ef026d, David 2026-12-09).

Importance is a person's judgement in three levels (core, supporting, peripheral): the AI predicts it at registration
(stored unconfirmed) and a person confirms it per folder group in the gardening pass, at most four groups a pass,
starting where the prediction and measured use disagree. Relevance is measured, never self-assigned: a band over 90
days from citations, reads and opens (active: used in the window; dormant: used before, not since; unused: never).

Measured 2026-12-09: outreach's 242 sources showed 4 used in 30 days, so use is too thin for a score yet; its 242 fall
into folder groups whose top ten cover 214, so a person answers about ten questions, not 242.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from empirica.core import source_prompt as sp
from empirica.core import web_sources as ws

WINDOW_DAYS = 90
#: A folder group larger than this, with subfolders, is split by its subfolders so one question stays one decision.
_SPLIT_ABOVE = 25


def _live_sources(conn) -> list[tuple]:
    try:
        return conn.execute(
            "SELECT id, source_url, canonical_path, importance, COALESCE(importance_confirmed, 0) "
            "FROM epistemic_sources WHERE COALESCE(archived, 0) = 0"
        ).fetchall()
    except Exception:
        return []


def _ref(root: Path, url, cpath) -> str:
    loc = str(url or cpath or "")
    if loc.startswith(("http://", "https://")):
        return loc
    p = Path(loc.removeprefix("file://"))
    return str(p if p.is_absolute() else Path(root) / p)


def _last_reads(root: Path) -> dict[str, float]:
    """ref -> the latest time it was read or opened for this practice, from every read log on this machine."""
    out: dict[str, float] = {}
    cache: dict = {}
    try:
        files = list(sp._dir().glob("*.jsonl"))
    except OSError:
        return out
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            if '"kind": "read"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            cwd = e.get("cwd")
            mine = (
                ws._in_practice(cwd, root) if cwd else ws._in_practice(ws._conversation_practice(f.stem, cache), root)
            )
            ref = str(e.get("ref") or "")
            if mine and ref:
                out[ref] = max(out.get(ref, 0.0), float(e.get("ts") or 0))
    return out


def _last_citations(conn) -> dict[str, float]:
    out: dict[str, float] = {}
    try:
        rows = conn.execute(
            "SELECT to_id, MAX(created_at) FROM artifact_edges WHERE relation = 'sourced_from' GROUP BY to_id"
        ).fetchall()
    except Exception:
        return out
    for sid, stamp in rows:
        try:
            out[str(sid)] = datetime.fromisoformat(str(stamp)).replace(tzinfo=timezone.utc).timestamp()
        except (TypeError, ValueError):
            continue
    return out


def relevance_bands(conn, root: Path, now: float | None = None) -> dict[str, str]:
    """source id -> active | dormant | unused, from citations, reads and opens over WINDOW_DAYS."""
    now = now or time.time()
    since = now - WINDOW_DAYS * 86400
    reads, cited = _last_reads(Path(root)), _last_citations(conn)
    bands = {}
    for sid, url, cpath, _imp, _conf in _live_sources(conn):
        last = max(reads.get(_ref(root, url, cpath), 0.0), cited.get(str(sid), 0.0))
        bands[str(sid)] = "active" if last >= since else ("dormant" if last else "unused")
    return bands


def _group_keys(root: Path, sources: list[tuple]) -> dict[str, str]:
    """source id -> its group: 'web pages', its top folder, or top/sub folder when the top folder is large."""
    first: dict[str, tuple[str, ...]] = {}
    for sid, url, cpath, _imp, _conf in sources:
        ref = _ref(root, url, cpath)
        if ref.startswith(("http://", "https://")):
            first[str(sid)] = ("web pages",)
            continue
        try:
            parts: tuple[str, ...] = Path(ref).relative_to(Path(root)).parts
        except ValueError:
            parts = ("outside the practice", "")
        folder: tuple[str, ...] = tuple(parts[:-1]) if len(parts) > 1 else ("(practice root)",)
        first[str(sid)] = folder
    top = Counter(p[0] for p in first.values())
    subs: dict[str, set] = {}
    for p in first.values():
        if len(p) > 1:
            subs.setdefault(p[0], set()).add(p[1])
    keys = {}
    for sid, folder_parts in first.items():
        head, *rest = folder_parts
        split = bool(rest) and top[head] > _SPLIT_ABOVE and len(subs.get(head, ())) > 1
        keys[sid] = f"{head}/{rest[0]}" if split else head
    return keys


def importance_groups(conn, root: Path, now: float | None = None) -> list[dict]:
    """Per group: count, the predicted level of its unconfirmed sources (the most common), how many are unconfirmed and
    which, the levels held, and the relevance bands; largest first."""
    sources = _live_sources(conn)
    keys = _group_keys(Path(root), sources)
    bands = relevance_bands(conn, root, now)
    groups: dict[str, dict] = {}
    for sid, _url, _cpath, imp, conf in sources:
        sid = str(sid)
        g = groups.setdefault(keys[sid], {"group": keys[sid], "count": 0, "ids": [], "unconfirmed_ids": [],
                                          "levels": Counter(), "predictions": Counter(),
                                          "bands": {"active": 0, "dormant": 0, "unused": 0}})  # fmt: skip
        g["count"] += 1
        g["ids"].append(sid)
        g["bands"][bands.get(sid, "unused")] += 1
        if imp:
            g["levels"][imp] += 1
        if not conf:
            g["unconfirmed_ids"].append(sid)
            if imp:
                g["predictions"][imp] += 1
    out = []
    for g in groups.values():
        g["unconfirmed"] = len(g["unconfirmed_ids"])
        g["predicted"] = g["predictions"].most_common(1)[0][0] if g["predictions"] else None
        g["levels"] = dict(g["levels"])
        del g["predictions"]
        out.append(g)
    return sorted(out, key=lambda g: (-g["count"], g["group"]))


def groups_to_ask(groups: list[dict], limit: int = 4) -> list[dict]:
    """The groups to ask a person about this pass: unconfirmed ones, where prediction and use disagree first (predicted
    core but unused in 90 days; predicted peripheral but in use), then those with no prediction, then the rest."""
    ranked = []
    for g in groups:
        if not g["unconfirmed"]:
            continue
        active = g["bands"]["active"]
        if g["predicted"] == "core" and not active:
            score, why = 3, "predicted core, none used in 90 days"
        elif g["predicted"] == "peripheral" and active:
            score, why = 3, f"predicted peripheral, {active} used in 90 days"
        elif g["predicted"] is None:
            score, why = 2, "no prediction yet"
        else:
            score, why = 1, f"predicted {g['predicted']}, not yet confirmed"
        ranked.append({**g, "why": why, "_score": score})
    ranked.sort(key=lambda g: (-g["_score"], -g["unconfirmed"], g["group"]))
    return [{k: v for k, v in g.items() if k != "_score"} for g in ranked[:limit]]
