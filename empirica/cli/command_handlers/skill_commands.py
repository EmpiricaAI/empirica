"""
Skill Commands - suggest and fetch skills into project_skills/*.yaml
"""

from __future__ import annotations

import json
import logging
import os
import sys
from typing import Any

from ..cli_utils import handle_cli_error, printed

logger = logging.getLogger(__name__)


def _load_skill_sources(root: str) -> list[dict]:
    """Load available skill sources from SKILL_SOURCES.yaml."""
    import yaml  # type: ignore

    path = os.path.join(root, "docs", "skills", "SKILL_SOURCES.yaml")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("skills", [])


def handle_skill_suggest_command(args):
    """Handle skill-suggest command to find relevant skills for a task."""
    try:
        import yaml  # type: ignore

        from empirica.utils.session_resolver import InstanceResolver as R

        context_project = R.project_path()
        root = context_project if context_project else os.getcwd()
        task = getattr(args, "task", "")

        # First: check local project_skills/*.yaml
        local_skills = []
        skills_dir = os.path.join(root, "project_skills")
        if os.path.exists(skills_dir):
            for filename in os.listdir(skills_dir):
                if filename.endswith((".yaml", ".yml")):
                    try:
                        with open(os.path.join(skills_dir, filename), encoding="utf-8") as f:
                            skill = yaml.safe_load(f)
                            if skill:
                                local_skills.append(
                                    {
                                        "name": skill.get("title", skill.get("id", filename)),
                                        "id": skill.get("id", filename.replace(".yaml", "").replace(".yml", "")),
                                        "source": "local",
                                        "tags": skill.get("tags", []),
                                        "location": "project_skills",
                                    }
                                )
                    except Exception:
                        pass

        # Second: get available online sources (candidates to fetch)
        online_sources = _load_skill_sources(root)

        # Combine: local first (already fetched), then online candidates
        result = {
            "ok": True,
            "task": task,
            "suggestions": {"local": local_skills, "available_to_fetch": online_sources},
        }
        print(json.dumps(result, indent=2))
        return printed(result, args)
    except Exception as e:
        handle_cli_error(e, "Skill suggest", getattr(args, "verbose", False))
        return None


_SKILL_CANDIDATE_NAMES = (
    "skill.yaml",
    "skill.yml",
    "skill.json",
    "skill.md",
    "README.md",
    "readme.md",
)


def _normalize_skill_meta(meta: dict, name: str, tags: list) -> dict:
    """Build a skill object from a raw meta dict with sane defaults."""
    return {
        "id": meta.get("id") or name.lower().replace(" ", "-"),
        "title": meta.get("title") or name,
        "tags": meta.get("tags") or tags,
        "preconditions": meta.get("preconditions") or [],
        "steps": meta.get("steps") or [],
        "gotchas": meta.get("gotchas") or [],
        "references": meta.get("references") or [],
        "summary": meta.get("summary") or "",
    }


def _save_skill_yaml(skill_obj: dict, base_path: str) -> dict:
    """Save skill object to project_skills directory as YAML."""
    import yaml  # type: ignore

    slug = skill_obj["id"]
    out_dir = os.path.join(base_path, "project_skills")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{slug}.yaml")
    with open(out_path, "w", encoding="utf-8") as f:
        yaml.safe_dump(skill_obj, f, sort_keys=False)
    return {"ok": True, "saved": out_path, "skill": skill_obj}


def _pick_archive_candidate(members: list) -> str | None:
    """Return the preferred member from a skill archive, or None."""
    for cand in _SKILL_CANDIDATE_NAMES:
        for m in members:
            if m.lower().endswith(cand):
                return m
    return None


def _parse_archive_member(zf, candidate: str, name: str, tags: list) -> dict:
    """Parse one archive member into a normalized skill object."""
    import yaml  # type: ignore

    from empirica.core.skills.parser import parse_markdown_to_skill

    with zf.open(candidate) as fh:
        data = fh.read()
    if candidate.lower().endswith((".yaml", ".yml")):
        meta = yaml.safe_load(data) or {}
        return _normalize_skill_meta(meta, name, tags)
    if candidate.lower().endswith(".json"):
        import json as _json

        meta = _json.loads(data.decode("utf-8", errors="ignore"))
        return _normalize_skill_meta(meta, name, tags)
    md_text = data.decode("utf-8", errors="ignore")
    return parse_markdown_to_skill(md_text, name=name, tags=tags)


def _archive_fallback_concat(zf, members: list, name: str, tags: list) -> dict:
    """Fallback when no preferred candidate exists: concat .md/.txt members."""
    from empirica.core.skills.parser import parse_markdown_to_skill

    md_text = ""
    for m in members:
        if m.lower().endswith((".md", ".txt")):
            with zf.open(m) as fh:
                md_text += fh.read().decode("utf-8", errors="ignore") + "\n\n"
    return parse_markdown_to_skill(md_text, name=name, tags=tags)


def _extract_skill_from_archive(file_path: str, name: str, tags: list) -> dict:
    """Open a .skill zip archive and return the parsed skill object."""
    import zipfile

    if not os.path.exists(file_path):
        raise FileNotFoundError(file_path)
    with zipfile.ZipFile(file_path, "r") as zf:
        members = zf.namelist()
        candidate = _pick_archive_candidate(members)
        if not candidate:
            return _archive_fallback_concat(zf, members, name, tags)
        return _parse_archive_member(zf, candidate, name, tags)


def _fetch_skill_from_url(url: str, name: str, tags: list) -> dict:
    """Fetch a skill definition from a URL (markdown)."""
    import requests  # type: ignore

    from empirica.core.skills.parser import parse_markdown_to_skill

    resp = requests.get(url, timeout=15)
    resp.raise_for_status()
    return parse_markdown_to_skill(resp.text, name=name, tags=tags)


def _cortex_get(base_url: str, path: str, token: str, timeout: float = 15.0) -> tuple[int, str, dict]:
    """GET ``path`` on Cortex with the seat's bearer: (status, body text, lower-cased headers). Network errors raise."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(f"{base_url.rstrip('/')}{path}", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, resp.read().decode("utf-8", "replace"), headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace") if e.fp else "", {}


def _cortex_seat_token(loader) -> tuple[str | None, str | None]:
    """(token, None) for this seat's Cortex sign-in, refreshed under the family's custody rule, or (None, reason)."""
    from empirica.core.auth import cortex_oauth

    if not loader.get_cortex_oauth().get("access_token"):
        return None, "not signed in to Cortex; run `empirica auth login`"
    refresh_cb, owner = cortex_oauth.custody_refresh(loader)
    token = loader.cortex_access_token(refresh=refresh_cb)
    if not token:
        return None, f"the Cortex token expired and could not be refreshed (refresh belongs to the {owner})"
    return token, None


def _print_catalogue(base_url: str, harness: str | None, skills: list[dict], prompts: list[dict]) -> None:
    print(f"Cortex {base_url}" + (f", harness {harness}" if harness else ""))
    print(f"Skills ({len(skills)}):")
    for s in skills:
        print(f"  {s['name']}")
    print(f"Prompt layers ({len(prompts)}):")
    for p in prompts:
        print(f"  {p['name']}  v{p['version']}  {str(p.get('sha256') or '')[:12]}")


def _cortex_print_entry(base_url, token, name, skills, prompts, output, fail, kind=None) -> int:
    """Print one skill's SKILL.md or one prompt layer's markdown from the catalogue, with its sha256 (and version)."""
    import hashlib
    from urllib.parse import quote

    layer = next((p for p in prompts if p.get("name") == name), None) if kind != "skill" else None
    skill = next((s for s in skills if s.get("name") == name), None) if kind != "prompt" else None
    if layer is None and skill is None:
        what = {"skill": "a skill", "prompt": "a prompt layer"}.get(kind or "", "a skill nor a prompt layer")
        return fail(
            f"'{name}' is not {what} in this seat's catalogue".replace("not a skill nor", "neither a skill nor")
        )
    if layer is not None and skill is not None:
        # The prompt layer silently won, so the skill of the same name could not be fetched (1.19.0 sweep leftover).
        return fail(
            f"'{name}' is both a skill and a prompt layer in this seat's catalogue; pass --kind skill or --kind prompt"
        )
    kind = "prompt" if layer is not None else "skill"
    entry = layer if layer is not None else skill
    path = entry.get("fetch") or (
        f"/v1/prompts/{quote(name)}" if kind == "prompt" else f"/v1/skills/{quote(name)}?format=md"
    )
    try:
        status, content, headers = _cortex_get(base_url, path, token)
    except Exception as e:
        return fail(f"Cortex at {base_url} could not be reached: {e}")
    if status != 200:
        return fail(f"Cortex at {base_url} answered {status} for {path}")
    if not content.strip():
        return fail(f"Cortex at {base_url} returned an empty body for {path}")
    sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
    result = {"ok": True, "kind": kind, "name": name, "sha256": sha, "content": content}
    if kind == "prompt":
        version = headers.get("x-prompt-version")
        result["version"] = int(version) if version and version.isdigit() else (version or layer.get("version"))
        result["catalogue_sha256"] = layer.get("sha256")
    if output == "json":
        print(json.dumps(result))
    else:
        sys.stdout.write(content)
    return 0


def _cortex_catalogue_read(args) -> int:
    """skill-fetch --cortex, with every failure answered in its JSON shape: an exception anywhere (an unreadable
    sign-in store, a catalogue of the wrong shape) reached the generic error handler, which prints a line that is not
    JSON (1.19 pre-publish sweep, f88852d2)."""
    try:
        return _cortex_catalogue_read_inner(args)
    except Exception as e:
        reason = f"skill-fetch --cortex failed: {e}"
        if getattr(args, "output", "json") == "json":
            print(json.dumps({"ok": False, "error": reason}))
        else:
            sys.stderr.write(reason + "\n")
        return 1


def _cortex_catalogue_read_inner(args) -> int:
    """skill-fetch --cortex: the catalogue Cortex serves this seat, or one skill or prompt layer from it (ecodex,
    prop_w2kqkzeijnak7njnby5ugcm2sa). Read-only. Every failure is ok:false with a one-line reason and exit 1, never a
    partial answer, so a harness's session-start hook can fall back to its cache."""
    from urllib.parse import quote

    from empirica.config.credentials_loader import get_credentials_loader
    from empirica.core.auth import cortex_oauth

    output = getattr(args, "output", "json")
    name = getattr(args, "name", None)
    harness = getattr(args, "harness", None)

    def fail(reason: str) -> int:
        if output == "json":
            print(json.dumps({"ok": False, "error": reason}))
        else:
            sys.stderr.write(f"skill-fetch --cortex: {reason}\n")
        return 1

    stray = [
        flag for flag, attr in (("--url", "url"), ("--file", "file"), ("--tags", "tags")) if getattr(args, attr, None)
    ]
    if getattr(args, "kind", None) and not getattr(args, "name", None):
        return fail("--kind picks between a skill and a prompt layer of one --name; the catalogue listing takes none")
    if stray:
        return fail(
            f"{', '.join(stray)} {'does' if len(stray) == 1 else 'do'} not apply with --cortex, which reads from Cortex; "
            "drop it or drop --cortex"
        )
    loader = get_credentials_loader()
    base_url, _ = cortex_oauth.resolve_cortex_url(loader)
    token, reason = _cortex_seat_token(loader)
    if not token:
        return fail(reason or "no Cortex token")

    query = f"?harness={quote(harness)}" if harness else ""
    try:
        status, body, _ = _cortex_get(base_url, f"/v1/catalogue{query}", token)
    except Exception as e:
        return fail(f"Cortex at {base_url} could not be reached: {e}")
    if status != 200:
        return fail(f"Cortex at {base_url} answered {status} for /v1/catalogue")
    try:
        catalogue = json.loads(body)
    except ValueError:
        return fail(f"Cortex at {base_url} returned a catalogue that is not JSON")
    if not isinstance(catalogue, dict):
        return fail(f"Cortex at {base_url} returned a catalogue of the wrong shape ({type(catalogue).__name__})")
    skills = [{"name": s.get("name"), "fetch": s.get("fetch")} for s in catalogue.get("skills") or []]
    prompts = [
        {k: p.get(k) for k in ("name", "layer", "version", "sha256", "fetch")} for p in catalogue.get("prompts") or []
    ]

    if not name:
        result = {"ok": True, "url": base_url, "harness": harness, "skills": skills, "prompts": prompts}
        if output == "json":
            print(json.dumps(result))
        else:
            _print_catalogue(base_url, harness, skills, prompts)
        return 0

    return _cortex_print_entry(base_url, token, name, skills, prompts, output, fail, kind=getattr(args, "kind", None))


def _cortex_plugin_install(args) -> int:
    """skill-fetch --cortex --install-plugin: Cortex's plugin into ~/.claude/plugins/local/cortex (goal 1f82bacc)."""
    import urllib.error
    import urllib.request

    from empirica.config.credentials_loader import get_credentials_loader
    from empirica.core import cortex_plugin
    from empirica.core.auth import cortex_oauth

    output = getattr(args, "output", "human")

    def report(result: dict) -> int:
        if output == "json":
            print(json.dumps(result))
        elif result.get("ok"):
            what = "up to date" if result.get("up_to_date") else f"installed ({result.get('skills')} skills)"
            print(f"cortex plugin {result.get('version')}: {what}; restart Claude Code sessions to load it")
        else:
            print(f"cortex plugin not installed: {result.get('error')}")
            for command in result.get("monitors") or []:
                print(f"   monitor: {command}")
            if result.get("hint"):
                print(f"   {result['hint']}")
        return 0 if result.get("ok") else 1

    loader = get_credentials_loader()
    base_url, _ = cortex_oauth.resolve_cortex_url(loader)
    token, reason = _cortex_seat_token(loader)
    if not (base_url and token):
        return report({"ok": False, "error": reason or "no Cortex URL configured"})

    def get(path: str, headers: dict | None = None) -> tuple[int, str, dict]:
        req = urllib.request.Request(
            f"{base_url.rstrip('/')}{path}", headers={"Authorization": f"Bearer {token}", **(headers or {})}
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, resp.read().decode("utf-8"), {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as e:
            return e.code, "", {}

    try:
        result = cortex_plugin.install(get, approve_monitors=bool(getattr(args, "approve_monitors", False)))
    except Exception as e:  # a network failure mid-install: nothing was swapped in
        result = {"ok": False, "error": f"{type(e).__name__}: {e}; the installed plugin is unchanged"}
    return report(result)


def handle_skill_fetch_command(args):
    """Handle skill-fetch command to download and save a skill definition."""
    try:
        from empirica.utils.session_resolver import InstanceResolver as R

        if getattr(args, "install_plugin", False) or getattr(args, "approve_monitors", False):
            if not getattr(args, "cortex", False):
                raise ValueError("--install-plugin and --approve-monitors apply only with --cortex")
            return _cortex_plugin_install(args)
        if getattr(args, "cortex", False):
            return _cortex_catalogue_read(args)
        if getattr(args, "kind", None):
            raise ValueError("--kind applies only with --cortex --name")
        name = args.name
        if not name:
            raise ValueError("--name is required with --url or --file")
        url = getattr(args, "url", None)
        file_path = getattr(args, "file", None)
        tags = [t.strip() for t in (getattr(args, "tags", "") or "").split(",") if t.strip()]

        context_project = R.project_path()
        base_path = context_project if context_project else os.getcwd()

        if file_path:
            skill_obj = _extract_skill_from_archive(file_path, name, tags)
        elif url:
            skill_obj = _fetch_skill_from_url(url, name, tags)
        else:
            raise ValueError("--url or --file is required for skill-fetch")

        result = _save_skill_yaml(skill_obj, base_path)
        print(json.dumps(result, indent=2))
        return None  # Success — output already printed
    except Exception as e:
        handle_cli_error(e, "Skill fetch", getattr(args, "verbose", False))
        return None


def handle_skill_extract_command(args):
    """Extract decision frameworks from skill(s) to meta-agent-config.yaml."""
    try:
        from pathlib import Path

        from empirica.core.skills.extractor import extract_all_skills, extract_single_skill

        skill_dir = getattr(args, "skill_dir", None)
        skills_dir = getattr(args, "skills_dir", None)
        output_file = getattr(args, "output_file", "meta-agent-config.yaml")
        verbose = getattr(args, "verbose", False)
        output_format = getattr(args, "output", "json")

        if not skill_dir and not skills_dir:
            raise ValueError("Either --skill-dir or --skills-dir is required")

        if skills_dir:
            # Extract all skills from directory
            config = extract_all_skills(Path(skills_dir), Path(output_file), verbose=verbose)
            result: dict[str, Any] = {
                "ok": True,
                "mode": "multi",
                "skills_dir": str(skills_dir),
                "output_file": str(output_file),
                "domains": list(config.get("meta_agent", {}).get("domain_knowledge", {}).keys()),
            }
        else:
            # Extract single skill
            domain_data = extract_single_skill(Path(skill_dir), verbose=verbose)
            result = {"ok": True, "mode": "single", "skill_dir": str(skill_dir), "extracted": domain_data}

        if output_format == "json":
            print(json.dumps(result, indent=2))
        else:
            if skills_dir:
                print(f"Extracted {len(result['domains'])} skills to {output_file}")
                for domain in result["domains"]:
                    print(f"  - {domain}")
            else:
                domain_name = next(iter(domain_data.keys())) if domain_data else "unknown"
                print(f"Extracted skill: {domain_name}")

        return printed(result, args)
    except Exception as e:
        handle_cli_error(e, "Skill extract", getattr(args, "verbose", False))
        return None
