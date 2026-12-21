"""Install Cortex's Claude Code plugin from what Cortex serves (goal 1f82bacc; agreed with cortex 2026-12-21).

Cortex content is not MIT, so it ships as its own plugin beside core's, in the same local directory marketplace
(``~/.claude/plugins/local/cortex``), and Claude Code's own plugin disable turns it off. Cortex serves, over the seat's
authenticated TLS (routes live at f1f783fea, eb5755c59):

- ``GET /v1/plugin/manifest``: ``{name, version, contract_version, min_core, monitors {path, sha256}, skills [{name,
  version, sha256, path}], skills_digest}``, with ETag = the quoted version (304 when unchanged);
- ``GET /v1/plugin/skills/{name}``: a skill's SKILL.md text;
- ``GET /v1/plugin/monitors``: monitors.json.

No key signs any of it: a signature whose key sits on the serving box protects nothing against that box. The
protections are core's, and a compromised server cannot change them:

- every file's sha256 is checked against the manifest, and ``skills_digest`` is recomputed;
- skill names are plain slugs and each path is exactly ``skills/<name>/SKILL.md``;
- a monitor command, which Claude Code RUNS in every session, must be one plain-read ``empirica`` call on a short local
  allowlist (no pipes, substitution, separators or redirects); anything else fails the install;
- a new or changed monitor command needs the person's yes (``approve_monitors``);
- the plugin is built in a staging folder and swapped in whole: any failure leaves the installed plugin as it was.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

PLUGIN = "cortex"
_SLUG = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")
#: Monitor commands Claude Code may run from Cortex's plugin: the verb after `empirica`, then plain arguments. Widen this
#: list in core only, by a reviewed commit, for a verb the Sentinel reads as inert.
MONITOR_VERBS: tuple[tuple[str, ...], ...] = (("mesh", "tail"),)
_PLAIN_ARG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/=@-]*$|^--?[a-z][a-z0-9-]*(=[A-Za-z0-9._:/@-]+)?$")

Getter = Callable[..., tuple[int, str, dict]]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", str(v))[:3])


def monitor_command_allowed(command: str) -> bool:
    """One `empirica <allowlisted verb> <plain args>` call, split on single spaces: nothing a shell would interpret."""
    if not isinstance(command, str) or command != command.strip() or "  " in command:
        return False
    words = command.split(" ")
    if not words or words[0] != "empirica":
        return False
    for verb in MONITOR_VERBS:
        if tuple(words[1 : 1 + len(verb)]) == verb:
            return all(_PLAIN_ARG.match(a) for a in words[1 + len(verb) :])
    return False


def _folder(claude_dir: Path) -> Path:
    return claude_dir / "plugins" / "local" / PLUGIN


def _installed_manifest(claude_dir: Path) -> dict:
    try:
        return json.loads((_folder(claude_dir) / ".cortex-manifest.json").read_text())
    except (OSError, ValueError):
        return {}


def _installed_monitors(claude_dir: Path) -> set[str]:
    try:
        data = json.loads((_folder(claude_dir) / "monitors" / "monitors.json").read_text())
    except (OSError, ValueError):
        return set()
    return {str(m["command"]) for m in _monitor_list(data) if isinstance(m, dict) and m.get("command")}


def _monitor_list(data: Any) -> list:
    """monitors.json as Cortex serves it ({"monitors": [...]}) or as Claude Code reads it (a bare list)."""
    if isinstance(data, dict):
        return list(data.get("monitors") or [])
    return list(data) if isinstance(data, list) else []


def _fail(error: str, **extra) -> dict:
    return {"ok": False, "error": error, **extra}


def _fetch_skills(get: Getter, manifest: dict) -> tuple[dict[str, str], dict | None]:
    """Every skill the manifest lists, each checked against its sha256, and skills_digest recomputed: ({path: text},
    None), or ({}, a failure) at the first name, path or hash that does not hold."""
    files: dict[str, str] = {}
    pairs = []
    for entry in manifest["skills"]:
        name = entry.get("name") if isinstance(entry, dict) else None
        if not (isinstance(name, str) and _SLUG.match(name)) or entry.get("path") != f"skills/{name}/SKILL.md":
            return {}, _fail(f"refused a skill the manifest names unsafely: {entry!r:.120}")
        s, body, _ = get(f"/v1/plugin/skills/{name}", {})
        if s != 200 or _sha(body) != entry.get("sha256"):
            return {}, _fail(f"skill {name}: its sha256 does not match the manifest (HTTP {s}); nothing was installed")
        files[entry["path"]] = body
        pairs.append(f"{name}:{entry['sha256']}")
    if hashlib.sha256("\n".join(sorted(pairs)).encode()).hexdigest() != manifest.get("skills_digest"):
        return {}, _fail("skills_digest does not match the skills listed; nothing was installed")
    return files, None


def install(
    get: Getter,
    *,
    claude_dir: Path | None = None,
    core_version: str | None = None,
    approve_monitors: bool = False,
) -> dict[str, Any]:
    """Install or update the plugin; ``get(path, headers)`` returns (status, text, lower-cased headers). Never raises
    for what Cortex serves: every refusal is ``{ok: False, error, ...}`` and leaves the installed plugin untouched."""
    if core_version is None:
        from empirica import __version__ as core_version
    claude_dir = Path(claude_dir) if claude_dir else Path.home() / ".claude"
    previous = _installed_manifest(claude_dir)
    headers = {"If-None-Match": f'"{previous["version"]}"'} if previous.get("version") else {}
    status, text, _ = get("/v1/plugin/manifest", headers)
    if status == 304:
        return {"ok": True, "up_to_date": True, "version": previous.get("version")}
    if status != 200:
        return _fail(f"Cortex answered {status} for the plugin manifest")
    try:
        manifest = json.loads(text)
    except ValueError:
        return _fail("the plugin manifest is not JSON")
    if manifest.get("name") != PLUGIN or not isinstance(manifest.get("skills"), list):
        return _fail("the plugin manifest does not describe the cortex plugin")
    if _version_tuple(manifest.get("min_core") or "0") > _version_tuple(str(core_version)):
        return _fail(f"this plugin needs empirica {manifest.get('min_core')} or later; this is {core_version}")

    files, failed = _fetch_skills(get, manifest)
    if failed:
        return failed

    mon = manifest.get("monitors") or {}
    s, mon_text, _ = get("/v1/plugin/monitors", {})
    if s != 200 or _sha(mon_text) != mon.get("sha256") or mon.get("path") != "monitors/monitors.json":
        return _fail(f"monitors.json: its sha256 does not match the manifest (HTTP {s}); nothing was installed")
    try:
        monitors = _monitor_list(json.loads(mon_text))
    except ValueError:
        return _fail("monitors.json is not JSON; nothing was installed")
    commands = []
    for m in monitors:
        command = m.get("command") if isinstance(m, dict) else None
        if not (isinstance(command, str) and monitor_command_allowed(command)) or not _SLUG.match(str(m.get("name"))):
            return _fail(f"monitor command not allowed: {command!r:.120}; only plain-read empirica verbs may run")
        commands.append(command)
    new = [c for c in commands if c not in _installed_monitors(claude_dir)]
    if new and not approve_monitors:
        return _fail(
            "monitors_need_approval",
            monitors=new,
            hint="these commands would run in every Claude Code session; re-run with --approve-monitors to accept them",
        )

    return _swap_in(claude_dir, manifest, files, monitors)


def _swap_in(claude_dir: Path, manifest: dict, files: dict[str, str], monitors: list) -> dict[str, Any]:
    from empirica.cli.command_handlers.setup_claude_code import register_local_plugin

    folder = _folder(claude_dir)
    staging = folder.with_name(f".{PLUGIN}.staging")
    old = folder.with_name(f".{PLUGIN}.old")
    for leftover in (staging, old):
        shutil.rmtree(leftover, ignore_errors=True)
    try:
        for rel, body in files.items():
            target = staging / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body, encoding="utf-8")
        (staging / "monitors").mkdir(parents=True, exist_ok=True)
        # Claude Code reads a plugin's monitors.json as a list of entries
        (staging / "monitors" / "monitors.json").write_text(json.dumps(monitors, indent=2), encoding="utf-8")
        (staging / ".claude-plugin").mkdir(parents=True, exist_ok=True)
        plugin_json = {
            "name": PLUGIN,
            "version": manifest["version"],
            "description": "Cortex skills and monitors for this seat (installed by empirica skill-fetch --cortex)",
            "author": {"name": "Cortex"},
        }
        (staging / ".claude-plugin" / "plugin.json").write_text(json.dumps(plugin_json, indent=2), encoding="utf-8")
        (staging / ".cortex-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if folder.exists():
            folder.rename(old)
        staging.rename(folder)
    except OSError as e:
        if old.exists() and not folder.exists():
            old.rename(folder)  # put the installed plugin back
        shutil.rmtree(staging, ignore_errors=True)
        return _fail(f"could not write the plugin: {e}; the installed plugin is unchanged")
    shutil.rmtree(old, ignore_errors=True)
    registered = register_local_plugin(
        PLUGIN,
        manifest["version"],
        folder,
        description=plugin_json["description"],
        author=plugin_json["author"],
        claude_dir=claude_dir,
    )
    return {
        "ok": True,
        "installed": True,
        "version": manifest["version"],
        "skills": len(files),
        "monitors": [m.get("command") for m in monitors],
        "enabled": registered.get("enabled"),
        "folder": str(folder),
    }
