"""Web pages fetched during a transaction, ranked as source candidates (goal 34b9961d, David 2026-12-08).

Measured 2026-12-08: 129 web pages fetched across the practices in five days, none registered as a source. Not every
page should be: most are glances. These signals, all from data already recorded, rank the pages a transaction fetched
so the practitioner links the ones its work rested on and skips the rest; nothing registers automatically.

- named_in_claim: an artifact logged in this session within 30 minutes after the read names the site or a distinctive
  word of its address (the strongest signal short of a citation: in a browsing session every page is near some claim);
- just_before_claim / before_claim: an artifact followed within 10 / 30 minutes, with search_tagged and high_impact when
  that artifact says so;
- fetched_again: read more than once in this conversation;
- read_elsewhere: read in another conversation on this machine;
- reference_page: documentation, a specification, a paper, a standard, a pricing or data page (a weight, not a rule).

A page already registered is not a candidate. Online pages are already public, so a link registers the page as shared
(decision a7e2f353); a page read through the browser tools may have been signed in, so it stays local.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from empirica.core import source_prompt as sp

_WINDOW = 30 * 60
_WEIGHTS = {
    "named_in_claim": 0.4,
    "just_before_claim": 0.3,
    "before_claim": 0.15,
    "search_tagged": 0.2,
    "high_impact": 0.1,
    "fetched_again": 0.1,
    "read_elsewhere": 0.15,
    "reference_page": 0.15,
}
_REFERENCE = re.compile(
    r"(//docs\.|//developer\.|/docs?/|/documentation|/reference/|/api/|/specs?/|/spec\b|rfc-editor\.org|/rfc\d|"
    r"//(?:[^/]*\.)?(?:w3|iso|arxiv|doi)\.org(?:/|$)|/papers?/|\.pdf(?:$|\?)|github\.com/[^/]+/[^/]+/(?:blob|tree)/|"
    r"/pricing|/datasheet|/benchmarks?)",
    re.IGNORECASE,
)
_BROWSER_PREFIX = "mcp__claude-in-chrome__"
#: Artifact tables, their text column, and whether they carry impact.
_ARTIFACTS = (
    ("finding", "project_findings", "finding"),
    ("unknown", "project_unknowns", "unknown"),
    ("assumption", "assumptions", "assumption"),
    ("decision", "decisions", "choice"),
    ("dead_end", "project_dead_ends", "approach"),
    ("mistake", "mistakes_made", "mistake"),
)


def _is_google_doc(url: str) -> bool:
    return "//docs.google.com/" in url.lower()


def _is_web(ref: str) -> bool:
    """A web page: http(s), and not a claude.ai link in any spelling (1.18.2 sweep)."""
    from urllib.parse import urlparse

    if not ref.lower().startswith(("http://", "https://")):
        return False
    return (urlparse(ref).hostname or "").lower() not in ("claude.ai", "www.claude.ai")


def _fetched(conversation: str, since: float) -> dict[str, dict]:
    """url -> {first ts, count, browser} for this conversation's web reads since ``since``."""
    out: dict[str, dict] = {}
    for e in sp.entries(conversation, since, "read"):
        ref = str(e.get("ref") or "")
        if not _is_web(ref):
            continue
        page = out.setdefault(ref, {"ts": float(e.get("ts") or 0), "count": 0, "browser": False})
        page["count"] += 1
        page["browser"] = page["browser"] or str(e.get("tool") or "").startswith(_BROWSER_PREFIX)
    return out


def _read_elsewhere(urls: list[str], conversation: str) -> set[str]:
    """The urls another conversation on this machine read in the last 30 days (a plain text scan of the read logs)."""
    found: set[str] = set()
    if not urls:
        return found
    try:
        recent = time.time() - 30 * 86400  # file age is real time, whatever ``now`` the ranking uses
        files = [f for f in sp._dir().glob("*.jsonl") if f.stem != conversation and f.stat().st_mtime > recent]
    except OSError:
        return found
    needles = {u: f'"ref": {json.dumps(u)}' for u in urls}
    for f in files:
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        found.update(u for u, n in needles.items() if u not in found and n in text)
        if len(found) == len(urls):
            break
    return found


def _artifacts_after(conn, session_id: str, ts: float) -> list[dict]:
    """The artifacts this session logged within the window after ``ts``, earliest first."""
    found = []
    for kind, table, text_col in _ARTIFACTS:
        for cols in (f"id, {text_col}, created_timestamp, epistemic_source, impact", f"id, {text_col}, created_timestamp, epistemic_source"):  # fmt: skip
            try:
                rows = conn.execute(
                    f"SELECT {cols} FROM {table} WHERE session_id = ? AND created_timestamp >= ? "
                    "AND created_timestamp <= ? ORDER BY created_timestamp LIMIT 20",
                    (session_id, ts, ts + _WINDOW),
                ).fetchall()
            except Exception:
                continue
            for row in rows:
                found.append({"type": kind, "id": str(row[0]), "text": str(row[1] or ""), "at": float(row[2]),
                              "epistemic_source": row[3], "impact": row[4] if len(row) > 4 else None})  # fmt: skip
            break
    return sorted(found, key=lambda a: a["at"])


#: Words too common in URLs to say which page an artifact is about.
_COMMON = frozenset(
    [
        "pricing",
        "about",
        "index",
        "docs",
        "help",
        "blog",
        "home",
        "products",
        "product",
        "features",
        "policies",
        "policy",
        "content",
        "support",
        "search",
        "articles",
        "article",
        "news",
        "contact",
        "login",
        "signup",
        "terms",
        "privacy",
        "english",
        "spanish",
        # address words too common to say which page a claim is about (1.18.2 sweep)
        "library",
        "latest",
        "reference",
        "install",
        "installation",
        "document",
        "documents",
        "documentation",
        "getting",
        "started",
        "overview",
        "introduction",
        "readme",
        "guides",
    ]
)
#: Hosts of platforms whose name says nothing about which page (someone.github.io, docs.google.com).
_PLATFORMS = frozenset(
    ["github", "gitlab", "google", "youtube", "medium", "linkedin", "twitter", "reddit", "substack", "notion",
     "microsoft", "amazon", "apple", "facebook", "readthedocs", "wikipedia", "stackoverflow", "huggingface"]
)  # fmt: skip


def _names(url: str) -> set[str]:
    """Words that identify the page in prose: the site's own name (zapier from www.zapier.com) and distinctive path
    words of six or more letters."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    labels = [x for x in (parsed.hostname or "").lower().split(".") if x and x != "www"]
    site = labels[-2] if len(labels) >= 2 else ""
    names = {site} if len(site) >= 4 and site not in _PLATFORMS else set()
    for word in re.split(r"[^a-z0-9]+", parsed.path.lower()):
        if len(word) >= 6 and word not in _COMMON and not word.isdigit():
            names.add(word)
    return names


def _signals(page: dict, url: str, after: list[dict]) -> tuple[list[str], dict | None]:
    """The claim signals for one page and the artifact it most likely supports."""
    if not after:
        return [], None
    names = _names(url)
    named = next((a for a in after if names and any(n in a["text"].lower() for n in names)), None)
    near = named or after[0]
    reasons = ["named_in_claim"] if named else []
    reasons.append("just_before_claim" if near["at"] - page["ts"] <= 10 * 60 else "before_claim")
    if near.get("epistemic_source") in ("search", "mixed"):
        reasons.append("search_tagged")
    if isinstance(near.get("impact"), (int, float)) and near["impact"] >= 0.7:
        reasons.append("high_impact")
    return reasons, near


def link_command(url: str, artifact_id: str | None, visibility: str, title: str | None = None) -> str:
    """The one call that registers the page and links it to the artifact that rests on it."""
    payload = {
        "nodes": [
            {"ref": "s1", "type": "source", "data": {"title": title or url, "url": url, "visibility": visibility}}
        ],
        "edges": [{"from": artifact_id or "<artifact id>", "to": "s1", "relation": "sourced_from"}],
    }
    return "empirica log-artifacts - <<'EOF'\n" + json.dumps(payload) + "\nEOF"


def candidates(conn, conversation: str, session_id: str, since: float, now: float | None = None, limit: int = 3):
    """The pages this conversation fetched since ``since`` that are not yet sources, ranked by the signals above:
    [{url, score, reasons, near, visibility, command}], at most ``limit``. Never raises."""
    try:
        now = now or time.time()
        pages = {u: p for u, p in _fetched(conversation, since).items() if not sp.registered(conn, u)}
        elsewhere = _read_elsewhere(list(pages), conversation)
        ranked = []
        for url, page in pages.items():
            reasons, near = _signals(page, url, _artifacts_after(conn, session_id, page["ts"]))
            if page["count"] > 1:
                reasons.append("fetched_again")
            if url in elsewhere:
                reasons.append("read_elsewhere")
            if _REFERENCE.search(url) and not _is_google_doc(url):
                reasons.append("reference_page")
            visibility = "local" if page["browser"] else "shared"
            ranked.append({
                "url": url,
                "score": round(sum(_WEIGHTS[r] for r in reasons), 2),
                "reasons": reasons,
                "near": {"type": near["type"], "id": near["id"], "text": near["text"][:120]} if near else None,
                "visibility": visibility,
                "browser": page["browser"],
                "command": link_command(url, near["id"] if near else None, visibility),
                "_ts": page["ts"],
            })  # fmt: skip
        ranked.sort(key=lambda c: (-c["score"], c["_ts"]))
        for c in ranked:
            c.pop("_ts", None)
        return ranked[:limit]
    except Exception:
        return []


# --- gardening and calibration (tasks 5-6) -------------------------------------------------------------------------


def _empirica_home() -> Path:
    return Path.home() / ".empirica"


def _conversation_practice(conversation: str, cache: dict) -> str | None:
    """The practice a conversation last worked in, from its active_work file (reads recorded before the hook kept the
    working folder)."""
    if conversation not in cache:
        try:
            data = json.loads((_empirica_home() / f"active_work_{conversation}.json").read_text(encoding="utf-8"))
            cache[conversation] = str(data.get("project_path") or "") or None
        except (OSError, ValueError, AttributeError):
            cache[conversation] = None
    return cache[conversation]


def _in_practice(path: str | None, root: Path) -> bool:
    if not path:
        return False
    try:
        Path(path).resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def practice_reads(root: Path, days: int = 30) -> dict[str, dict]:
    """url -> {conversations, reads} for the web pages read for this practice in the last ``days``: a read counts when
    the working folder the hook recorded is inside the practice, else when its conversation's active_work file names
    the practice."""
    root = Path(root)
    out: dict[str, dict] = {}
    cache: dict = {}
    recent = time.time() - days * 86400
    try:
        files = [f for f in sp._dir().glob("*.jsonl") if f.stat().st_mtime > recent]
    except OSError:
        return out
    for f in files:
        try:
            lines = f.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            if '"kind": "read"' not in line or '"ref": "http' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            url = str(e.get("ref") or "")
            if not _is_web(url) or float(e.get("ts") or 0) < recent:
                continue
            cwd = e.get("cwd")
            mine = _in_practice(cwd, root) if cwd else _in_practice(_conversation_practice(f.stem, cache), root)
            if mine:
                page = out.setdefault(url, {"conversations": set(), "reads": 0})
                page["conversations"].add(f.stem)
                page["reads"] += 1
    return out


def recurring_unregistered(conn, root: Path, min_conversations: int = 2, min_reads: int = 3, limit: int = 5):
    """Pages this practice keeps reading (in ``min_conversations`` conversations, or ``min_reads`` times) that no source
    names, most read first, each with the command that registers it (shared: an online page is already public)."""
    import shlex

    ranked = []
    for url, page in practice_reads(root).items():
        n = len(page["conversations"])
        if (n >= min_conversations or page["reads"] >= min_reads) and not sp.registered(conn, url):
            command = f"empirica source-add --url {shlex.quote(url)} --title '<title>' --visibility shared --noetic"
            ranked.append({"url": url, "conversations": n, "reads": page["reads"], "command": command})
    ranked.sort(key=lambda r: (-r["conversations"], -r["reads"], r["url"]))
    return ranked[:limit]


def suggest_urls(titles: list[str], root, limit: int = 3) -> dict[str, list[str]]:
    """For each title-only source, the pages this practice read in 90 days that it most likely names (goal e48f3a0f).
    A page qualifies when the title names its site AND a word of its address (or it is the site's home page), or names
    two words of its address; naming the site alone is not enough (four different Mistral pages would all get the same
    one). Best first (site counts two, each address word one), then the more-read. A suggestion only, never applied."""
    reads = practice_reads(root, days=90)
    out: dict[str, list[str]] = {}
    for title in titles:
        words = _words(str(title or ""))
        scored = []
        for url, page in reads.items():
            site = _site(url)
            path_words = _path_words(url) - {site}  # the site's own name in its address is not a second match
            site_hit = bool(site) and site in words
            path_hits = len(path_words & words)
            telling = len((path_words - _GENERIC_PATH) & words)  # 'docs' and 'api' alone say nothing (1.18.2 sweep)
            if (site_hit and (path_hits or not path_words)) or telling >= 2:
                scored.append((2 * site_hit + path_hits, page["reads"], url))
        scored.sort(key=lambda t: (-t[0], -t[1], t[2]))
        out[title] = [u for _s, _r, u in scored[:limit]]
    return out


#: Address words that appear on every site: two of them do not make a match without the site's name.
_GENERIC_PATH = frozenset(
    {"docs", "doc", "api", "blog", "guide", "guides", "help", "news", "about", "home", "page", "pages", "latest",
     "reference", "overview", "getting", "started", "introduction", "intro", "readme", "wiki", "faq", "support", "v1",
     "v2", "learn", "tutorial", "tutorials", "articles", "article", "posts", "post"}
)  # fmt: skip

_FILLER = frozenset(
    {"www", "com", "org", "net", "html", "htm", "php", "index", "the", "and", "for", "with", "en", "es"}
)


def _words(text: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", text.lower()) if len(w) >= 3 and not w.isdigit() and w not in _FILLER}


def _path_words(url: str) -> set[str]:
    from urllib.parse import urlparse

    return _words(urlparse(url).path)


def _site(url: str) -> str:
    """The site's own name: zapier from www.zapier.com (empty when too short to identify it)."""
    from urllib.parse import urlparse

    labels = [x for x in (urlparse(url).hostname or "").lower().split(".") if x and x != "www"]
    return labels[-2] if len(labels) >= 2 and len(labels[-2]) >= 4 else ""


def _shown_log() -> Path:
    return _empirica_home() / "web_source_candidates.jsonl"


def record_shown(shown: list[dict], conversation: str, root: Path | None) -> None:
    """Append the candidates a POSTFLIGHT showed, so how many get linked can be measured. Never raises."""
    if not shown or root is None:
        return
    try:
        path = _shown_log()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            for c in shown:
                row = {"ts": time.time(), "conversation": conversation, "root": str(root), "url": c.get("url"),
                       "score": c.get("score"), "reasons": c.get("reasons")}  # fmt: skip
                f.write(json.dumps(row) + "\n")
    except OSError:
        pass


def candidate_outcomes(conn, root: Path) -> dict:
    """Of the candidates POSTFLIGHT showed in this practice (each url once, its highest score), how many are now sources,
    in total and by score band: the evidence the signal weights are to be fitted on."""
    best: dict[str, float] = {}
    try:
        lines = _shown_log().read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not row.get("url") or not _in_practice(row.get("root"), Path(root)):
            continue
        best[row["url"]] = max(best.get(row["url"], 0.0), float(row.get("score") or 0.0))
    bands = {"0.6+": {"shown": 0, "linked": 0}, "<0.6": {"shown": 0, "linked": 0}}
    linked = 0
    for url, score in best.items():
        band = bands["0.6+" if score >= 0.6 else "<0.6"]
        band["shown"] += 1
        if sp.registered(conn, url):
            band["linked"] += 1
            linked += 1
    return {"shown": len(best), "linked": linked, "by_band": bands}


def candidate_count(root: Path | None, default: int = 3) -> int:
    """How many candidates POSTFLIGHT lists: `sources: {web_candidates: N}` in .empirica/project.yaml (1 to 50), else
    3. A research practice reads far more pages that matter (84 of 139 in one session)."""
    if root is None:
        return default
    try:
        import yaml

        data = yaml.safe_load((Path(root) / ".empirica" / "project.yaml").read_text(encoding="utf-8")) or {}
        value = int(((data.get("sources") or {}) if isinstance(data, dict) else {}).get("web_candidates") or default)
    except Exception:
        return default
    return max(1, min(value, 50))


def postflight_candidates(conn, session_id: str, since: float) -> list[dict]:
    """The candidates for this POSTFLIGHT's conversation, or [] outside Claude Code. Never raises."""
    try:
        from empirica.utils.session_resolver import get_claude_session_id

        conversation = get_claude_session_id()
        if not conversation:
            return []
        root = sp._db_practice_root(conn)
        found = candidates(conn, conversation, session_id, since, limit=candidate_count(root))
        record_shown(found, conversation, root)
        return found
    except Exception:
        return []


__all__ = ["candidates", "link_command", "postflight_candidates"]
