#!/usr/bin/env python3
"""
Setup Claude Code Command - Configure Claude Code integration for Empirica

This command configures:
- Plugin files in ~/.claude/plugins/local/empirica/
- CLAUDE.md system prompt in ~/.claude/CLAUDE.md
- Hooks in ~/.claude/settings.json (sentinel, compact, session lifecycle)
- Marketplace registration

Replaces the bash install.sh for Homebrew users who already have empirica installed.

Author: Rovo Dev
Date: 2026-02-10
"""

import hashlib
import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

PLUGIN_NAME = "empirica"
PLUGIN_VERSION = "1.20.5"
# Written into the installed plugin dir; the empirica version its files came
# from. Drives drift-sync (empirica plugin-sync / session-init auto-heal).
PLUGIN_VERSION_STAMP = ".plugin-version"

#: Declares which skills EMPIRICA owns, and at what version.
#:
#: The ownership boundary (David, 2026-09-06): **empirica owns, versions and
#: installs the skills it carries** — that is this file's job. Practice packages,
#: system prompts and every other skill belong to `empirica-mesh-support`'s
#: ecosystem-update lane, and core must not touch them.
#:
#: Before this, ownership was INFERRED: `_snapshot_foreign_skills` treated
#: anything absent from the source dir as somebody else's. Two failures follow
#: from inferring rather than declaring:
#:
#: 1. A skill core STOPS shipping instantly becomes "foreign" and is preserved
#:    forever — a retired skill of ours, kept alive as though it were a peer's,
#:    with nothing able to tell the difference afterwards.
#: 2. A local edit to a skill we DO ship is invisible as such. An unattributed
#:    patch appeared in the shared skills dir on 2026-09-06 and no practice
#:    claimed it; correct and benign, but nothing could say whose it was.
#:
#: The manifest makes both checkable: owned skills are named, each with the
#: content hash we installed, so a later mismatch is a local modification of a
#: KNOWN-OURS skill rather than an anonymous difference.
SKILL_OWNERSHIP_MANIFEST = ".empirica-skills.json"

# Timeout (seconds) for the lightweight per-prompt / per-SessionStart hooks
# (tool-router, context-shift tracker, monitor-arm, the loop/listener pickups).
# Raised from the old 3s/5s: on a many-instance restart-herd box (high load,
# slow cold Python starts) those hooks were timing out and Claude Code
# silently discarded their stdout — i.e. their context injection never landed.
# All are allowFailure=True, so a generous ceiling only helps; the heavy hooks
# (compaction, session-init, postflight) keep their own larger explicit timeouts.
LIGHT_HOOK_TIMEOUT = 30


def _resolve_empirica_version() -> str:
    """Return the installed empirica version, or 'unknown' on miss.

    Used to render `{{ empirica_version }}` placeholders in templates so the
    written system prompt always reflects what's actually installed (rather
    than whatever was hardcoded in the template at template-author time).
    """
    try:
        from empirica import __version__

        return str(__version__).strip() or "unknown"
    except Exception:
        try:
            from importlib.metadata import version

            return version("empirica")
        except Exception:
            return "unknown"


def _is_cortex_configured() -> bool:
    """True iff this seat is cortex-capable by EITHER credential — OAuth or api_key.

    Decides whether the rendered system prompt keeps its cortex guidance: mesh
    addressing, mailbox skills, ECO routing. Base empirica users without cortex
    should not see guidance for primitives that will answer 'cortex config
    missing'.

    It used to test `url and api_key`, which has no OAuth path — so a seat
    authenticated purely by `empirica auth login` installed cleanly, reported no
    error anywhere, and received a prompt that never mentioned the mesh exists.
    That is the worst shape this bug takes: the absence of guidance is
    indistinguishable from the product not having the capability, and nobody
    files a bug about a feature they were never told about. Reported by
    empirica-mesh-support as the fourth instance of the 1.13.19 class and the
    first that degrades silently.

    `cortex_configured` is presence-only and makes no network call — this runs on
    every session auto-heal, so resolving (or refreshing) a token here would put
    an HTTP round-trip in front of every session start.
    """
    try:
        from empirica.core.auth.cortex_oauth import cortex_configured

        return cortex_configured()
    except Exception as e:
        # Still False — setup must not fail on it — but said, because a False
        # here removes the mesh from the rendered prompt with nothing else to show.
        logger.warning(f"could not check cortex configuration, rendering the prompt without the mesh layer: {e}")
        return False


def _strip_cortex_blocks(text: str) -> str:
    """Remove `{% if cortex %}…{% endif %}` chunks; strip the tags around
    `{% if cortex %}…{% endif %}` retentions are handled by the cortex-on
    path (we just drop the tags).

    Cortex-on path: tags stripped, content kept.
    Cortex-off path: tags + content dropped.
    """
    import re

    # DOTALL so .*? spans newlines inside the block.
    return re.sub(
        r"\{%\s*if cortex\s*%\}.*?\{%\s*endif\s*%\}\s*",
        "",
        text,
        flags=re.DOTALL,
    )


def _strip_cortex_tags(text: str) -> str:
    """Cortex-on: drop just the tags, keep the content."""
    import re

    text = re.sub(r"\{%\s*if cortex\s*%\}\s*", "", text)
    text = re.sub(r"\s*\{%\s*endif\s*%\}", "", text)
    return text


def _render_versioned_template(
    src: Path,
    dst: Path,
    cortex_enabled: bool | None = None,
) -> None:
    """Write `src` to `dst` with template placeholders substituted.

    Placeholders:
      {{ empirica_version }}  → installed empirica version (e.g. "1.9.8")

    No date: a render depends on the template and the version only, so the prompt does not change from one day to the next
    (the old ``{{ generated_date }}`` placeholder did; no template used it).

    Conditional blocks (cortex-specific guidance):
      {% if cortex %}…{% endif %} — kept when cortex configured, dropped
      otherwise. Detection via `~/.empirica/credentials.yaml` `cortex:`
      block (url + api_key both present). Override with the
      `cortex_enabled` arg for tests / explicit force.

    Closes Philipp's #100 — without this, the template's hardcoded version
    string drifts every release.
    """
    text = src.read_text(encoding="utf-8")
    version = _resolve_empirica_version()
    text = text.replace("{{ empirica_version }}", version)

    if cortex_enabled is None:
        cortex_enabled = _is_cortex_configured()

    if cortex_enabled:
        text = _strip_cortex_tags(text)
    else:
        text = _strip_cortex_blocks(text)

    dst.write_text(text, encoding="utf-8")


def _find_python() -> str:
    """Find a Python at or above the floor (core/python_floor.py), mimicking install.sh logic"""
    from empirica.core.python_floor import MIN_PYTHON

    candidates = []

    # Prefer plain python3 first (portable, standard)
    if shutil.which("python3"):
        candidates.append("python3")

    # Then check versioned binaries as fallback (highest first)
    for ver in [15, 14, 13, 12, 11]:
        cmd = f"python3.{ver}"
        if shutil.which(cmd):
            candidates.append(cmd)

    # Check macOS framework paths
    for ver in [15, 14, 13, 12, 11]:
        fw = f"/Library/Frameworks/Python.framework/Versions/3.{ver}/bin/python3.{ver}"
        if Path(fw).exists():
            candidates.append(fw)

    # Check Homebrew paths
    for ver in [15, 14, 13, 12, 11]:
        for prefix in ["/opt/homebrew", "/usr/local"]:
            brew = f"{prefix}/bin/python3.{ver}"
            if Path(brew).exists():
                candidates.append(brew)

    # Test each candidate for minimum version
    for py in candidates:
        try:
            result = subprocess.run(
                [py, "-c", "import sys; print('.'.join(map(str, sys.version_info[:3])))"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if result.returncode == 0:
                py_ver = result.stdout.strip()
                if tuple(map(int, py_ver.split("."))) >= MIN_PYTHON:
                    return py
        except Exception:
            continue

    # Fallback to current interpreter
    return sys.executable


def _interpreter_imports_empirica(python: str) -> bool:
    """Whether `python` can import the empirica package — what every hook needs."""
    try:
        result = subprocess.run(
            [python, "-c", "import empirica.config.path_resolver"], capture_output=True, text=True, timeout=15
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _stable_interpreter_path(exe: str) -> str:
    """Map a Homebrew Cellar interpreter to its stable opt/ path.

    The Cellar path is versioned (`…/Cellar/empirica/1.14.2/libexec/bin/python`)
    and is deleted on `brew upgrade`, which would leave every hook pointing at a
    missing binary. `…/opt/empirica/…` follows the installed version.
    """
    import re

    m = re.match(r"^(.*)/Cellar/([^/]+)/[^/]+/(.*)$", exe.replace("\\", "/"))
    if m:
        opt = Path(m.group(1)) / "opt" / m.group(2) / m.group(3)
        if opt.exists():
            return str(opt)
    return exe


def _hook_interpreter() -> str:
    """The interpreter hooks and the statusline run under: the one running this CLI.

    Hooks used to run a bare `python3` (_find_python), which is not the CLI's
    interpreter on a pipx or Homebrew install — those put empirica only in their
    own. There the hooks could not import empirica, and sentinel-gate allowed
    every tool call without a word. Running the CLI's interpreter means hooks run
    exactly what the CLI runs: the working tree on an editable dev install, the
    release everywhere else. (David, 2026-09-25.)

    Falls back to _find_python, loudly, only if this interpreter somehow cannot
    import empirica — which would mean setup is not running from an install.
    """
    exe = _stable_interpreter_path(sys.executable)
    if _interpreter_imports_empirica(exe):
        return f'"{exe}"' if " " in exe else exe
    fallback = _find_python()
    print(
        f"⚠️  {exe} cannot import empirica; hooks will use {fallback}, "
        "which may not have it either. Re-run setup from an empirica install.",
        file=sys.stderr,
    )
    return fallback


def _get_plugin_source_dir() -> Path | None:
    """Find the bundled plugin source directory.

    The canonical source lives inside the empirica package at:
    empirica/plugins/claude-code-integration/
    """
    module_dir = Path(__file__).parent.parent.parent  # empirica/cli/command_handlers -> empirica/
    bundled_path = module_dir / "plugins" / "claude-code-integration"

    if bundled_path.exists() and (bundled_path / "hooks").exists():
        return bundled_path

    return None


class ConcurrentlyModified(Exception):
    """The file changed between our read and our write. Refuse rather than clobber."""


def _ensure_json_file(path: Path, default: dict) -> dict:
    """Return the file's contents, or `default` when it does not exist.

    ABSENT and CORRUPT are different, and conflating them was catastrophic here.
    This used to swallow a JSONDecodeError and return the default — so a read
    that caught `~/.claude.json` MID-WRITE (Claude Code writes it continuously:
    115KB, 100 top-level keys, 21 tracked projects on one box) parsed as garbage,
    fell back to an empty dict, and the caller then atomically wrote a file
    containing only its own entry. The whole of Claude Code's state, replaced,
    silently, by a partial read.

    A missing file genuinely means "start from default". A file that exists and
    will not parse means "I do not know what is in here", and the only safe act
    on that is to refuse.
    """
    if not path.exists():
        return default.copy()
    with open(path) as f:
        return json.load(f)  # OSError / JSONDecodeError propagate — see docstring


def _read_json_with_stamp(path: Path, default: dict) -> tuple[dict, tuple | None]:
    """Contents plus a change-stamp for optimistic-concurrency on write.

    The stamp is taken BEFORE the read. Stat-ing after it let a write that landed between the two be
    absorbed into the stamp, so the later check passed and the other writer's change was overwritten
    (broccoli, 2026-10-03: reproduced against `empirica auth connectors --apply`).
    """
    try:
        st = path.stat()
        stamp: tuple | None = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = None
    return _ensure_json_file(path, default), stamp


def _write_json_file_soft(path: Path, data: dict, stamp: tuple | None, label: str) -> bool:
    """Stamped write that REPORTS a conflict instead of raising.

    For the registries setup shares with Claude Code but does not own: losing our
    write is recoverable (re-run setup); clobbering theirs is not.
    """
    try:
        _write_json_file(path, data, expect_stamp=stamp)
        return True
    except ConcurrentlyModified as e:
        sys.stderr.write(f"   ⚠ {label} changed under setup — NOT written, nothing clobbered. {e}\n")
        return False


def _write_json_file(path: Path, data: dict, expect_stamp: tuple | None = None):
    """Write atomically, refusing if the file moved under us.

    Atomic rename is what makes a read-modify-write LOSSY rather than merely
    racy: the replacement is total, so anything another process wrote between
    our read and our rename is gone with no trace. Running `empirica setup` from
    inside a Claude Code session — the obvious thing to do — is exactly that
    window. Reported by a remote user 2026-09-09; verified.

    `expect_stamp` closes it the only way a single process can: re-stat before
    the rename and refuse when the file has changed. Not a lock — a detector.
    The caller decides whether to re-read and merge again or to tell the human.

    The temp name is per-process. `path.with_suffix('.tmp')` is a FIXED name, so
    two concurrent setups raced on one temp file.
    """
    if expect_stamp is not None and path.exists():
        st = path.stat()
        if (st.st_mtime_ns, st.st_size) != expect_stamp:
            raise ConcurrentlyModified(
                f"{path} changed while setup was preparing its write. Nothing was written. "
                "Claude Code writes this file continuously — re-run `empirica setup-claude-code` "
                "from OUTSIDE a running Claude Code session, or re-run to retry the merge."
            )
    # Write THROUGH a symlink: a dotfile manager may keep ~/.claude.json as a link to the real file,
    # and renaming over the link replaced it with a regular file while the real one went stale.
    path = Path(os.path.realpath(path))
    # The rename replaces the target wholesale, so it carries the TEMP file's mode and discards the
    # target's: a `chmod 600 ~/.claude.json` was undone by the next setup run (empirica-nle), and the
    # file holds static credentials. Keep the existing mode. A file that does not exist yet is made
    # 0600 rather than the umask default, since it can hold credentials too.
    try:
        keep_mode: int = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        keep_mode = 0o600
    # mkstemp: a unique name (a stale temp from a killed process with a reused pid made O_EXCL raise)
    # created 0600, in the target's directory so the rename stays atomic.
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
        try:
            os.chmod(temp_path, keep_mode)
        except OSError:
            pass  # a filesystem that rejects chmod (vfat, some FUSE) keeps its own mode; the write still lands
        temp_path.replace(path)
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


def _hook_exists(hooks_list: list, pattern: str) -> bool:
    """Check if a hook with the given pattern already exists"""
    for hook_entry in hooks_list:
        for hook in hook_entry.get("hooks", []):
            cmd = hook.get("command", "")
            if pattern in cmd:
                return True
    return False


def _register_hook(settings, event, detect_pattern, entries, label, output_format, use_extend=False):
    """Register hook entries for an event if not already present.

    Args:
        settings: The settings dict (must already have 'hooks' key).
        event: Hook event name (e.g. 'PreToolUse').
        detect_pattern: Pattern string to check via _hook_exists.
        entries: List of hook entry dicts to add.
        label: Human-readable label for status messages.
        output_format: 'json' suppresses print output.
        use_extend: If True, use extend() instead of append() for multi-entry hooks.
    """
    if event not in settings["hooks"]:
        settings["hooks"][event] = []

    if not _hook_exists(settings["hooks"][event], detect_pattern):
        if use_extend:
            settings["hooks"][event].extend(entries)
        else:
            for entry in entries:
                settings["hooks"][event].append(entry)
        if output_format != "json":
            print(f"   ✓ {label} configured")
    else:
        if output_format != "json":
            print(f"   {label} already configured")


#: Where a user-scope install runs its hooks and statusline from: the deployed plugin directory, under its current and its
#: legacy name. A hook or statusline is ours when its text names one of these paths, not when it merely contains the word
#: "empirica": a person's own hook under ~/empirica-tools/ is theirs.
PLUGIN_PATH_MARKERS = (f"plugins/local/{PLUGIN_NAME}/", "plugins/local/empirica-integration/")

#: What every project-scope hook and statusline command contains, wherever the package is installed (site-packages of any Python,
#: a pipx venv, an editable checkout): the package-relative plugin directory. Matching on the full current path missed entries
#: written from an older install after an upgrade moved the package (1.14.23 sweep).
PROJECT_PLUGIN_MARKER = "empirica/plugins/claude-code-integration/"

#: The plugin registry names a user-scope install has used (`<name>@<marketplace>` keys).
PLUGIN_REGISTRY_NAMES = (PLUGIN_NAME, "empirica-integration")


def runs_from(entry, markers=PLUGIN_PATH_MARKERS) -> bool:
    """True when a settings entry (a hook entry or the statusLine) names one of ``markers`` as a path.

    Backslashes are read as slashes, so a Windows path matches too, and each marker must end at a separator, so
    ``.../claude-code-integration`` does not match ``.../claude-code-integration-old/``.
    """
    text = json.dumps(entry).replace("\\\\", "/")
    for marker in markers:
        marker = marker.replace("\\", "/")
        if not marker.endswith("/"):
            marker += "/"
        if marker in text:
            return True
    return False


def _force_clean_hooks(settings, output_format, markers=PLUGIN_PATH_MARKERS):
    """Remove only Empirica hooks and statusline from settings, preserving everything else.

    Previously this did settings['hooks'] = {} which nuked ALL hooks including Railway, Superpowers, and custom hooks, and
    then popped any statusLine, the person's own included. Both are now matched on the plugin path (`runs_from`): the
    deployed plugin directory by default, the package's own for a project-scope install.
    """
    for event in list(settings.get("hooks", {}).keys()):
        original_count = len(settings["hooks"][event])
        settings["hooks"][event] = [hook for hook in settings["hooks"][event] if not runs_from(hook, markers)]
        removed = original_count - len(settings["hooks"][event])
        if removed > 0:
            logger.debug(f"--force: removed {removed} Empirica hooks from {event}")
        # Clean up empty event lists
        if not settings["hooks"][event]:
            del settings["hooks"][event]

    if isinstance(settings.get("statusLine"), dict) and runs_from(settings["statusLine"], markers):
        settings.pop("statusLine")
    if output_format != "json":
        print("   --force: cleared Empirica hooks and statusLine (other plugins preserved)")

    # Also clean up legacy plugin name from enabledPlugins
    legacy_key = "empirica-integration@local"
    if legacy_key in settings.get("enabledPlugins", {}):
        del settings["enabledPlugins"][legacy_key]
        if output_format != "json":
            print("   --force: removed legacy empirica-integration@local from enabledPlugins")


# MCP servers whose tools are pre-authorized in the Claude Code permissions
# allow-list, so a mesh-active practice doesn't hit a per-tool "Do you want to
# proceed?" prompt on every cortex_* MCP call. The real gate stays intact —
# cortex ECO gates propose — so the CC prompt is pure redundant friction for
# this trusted server.
# Wildcard form (`mcp__cortex__*`) allows every tool from the server; it's
# equivalent to the bare `mcp__cortex` prefix per Claude Code's permission
# matcher.
MESH_MCP_ALLOW = ("mcp__cortex__*",)


def _configure_permissions(settings, output_format):
    """Pre-authorize the cortex MCP server in settings.json.

    Without this, every cortex_* MCP call in a mesh-active practice
    triggers Claude Code's per-tool permission prompt (the friction David hit
    in empirica-web where cortex_collab + cortex_propose both prompted). The
    real authorization gate is elsewhere — cortex ECO gates propose — so the
    CC prompt is redundant for this server.

    Idempotent, and preserves any allow entries the user accumulated via
    'Yes and don't ask again'. Leaves deny/ask untouched.
    """
    perms = settings.setdefault("permissions", {})
    if not isinstance(perms, dict):
        return  # malformed existing value — don't clobber the user's config
    allow = perms.setdefault("allow", [])
    if not isinstance(allow, list):
        return
    added = [entry for entry in MESH_MCP_ALLOW if entry not in allow]
    allow.extend(added)
    if output_format != "json":
        if added:
            print(f"   ✓ Mesh MCP server pre-authorized: {', '.join(added)}")
        else:
            print("   Mesh MCP server already pre-authorized")


def _configure_statusline(settings, plugin_dir, python_cmd, output_format):
    """Configure StatusLine command in settings.

    Claude Code pipes session JSON to statusline stdin — do NOT redirect stdin.
    """
    # Forward slashes: Claude Code runs `type: command` via Git Bash, which eats
    # Windows backslashes and collapses the path (issue #111). Forward slashes are
    # valid on Windows too, so normalise both the interpreter + script paths.
    python_cmd = python_cmd.replace("\\", "/")
    if "statusLine" not in settings:
        statusline_script = (plugin_dir / "scripts" / "statusline_empirica.py").as_posix()
        settings["statusLine"] = {"type": "command", "command": f"{python_cmd} {statusline_script}"}
        if output_format != "json":
            print("   ✓ StatusLine configured")
    else:
        if output_format != "json":
            print("   StatusLine already configured")


def _register_all_hooks(settings, plugin_dir, python_cmd, output_format):
    """Register all Empirica hooks into settings['hooks']."""
    # Forward slashes: Claude Code runs `type: command` hooks via Git Bash, which
    # eats Windows backslashes -> "command not found" on every event (issue #111).
    # Normalise the interpreter path + use POSIX plugin path (valid on Windows too).
    python_cmd = python_cmd.replace("\\", "/")
    plugin_dir = plugin_dir.as_posix()
    if "hooks" not in settings:
        settings["hooks"] = {}

    sentinel_script = f"{python_cmd} {plugin_dir}/hooks/sentinel-gate.py"
    _register_hook(
        settings,
        "PreToolUse",
        "sentinel-gate",
        [
            {"matcher": "Edit|Write", "hooks": [{"type": "command", "command": sentinel_script, "timeout": 10}]},
            {"matcher": "Bash", "hooks": [{"type": "command", "command": sentinel_script, "timeout": 10}]},
        ],
        "PreToolUse (Sentinel) hooks",
        output_format,
        use_extend=True,
    )

    # Registered on its own detect pattern so an install that already has the
    # Sentinel entries still gains it on the next setup (goal bc7aef96).
    ruling_script = f"{python_cmd} {plugin_dir}/hooks/ruling-shape.py"
    _register_hook(
        settings,
        "PreToolUse",
        "ruling-shape",
        [{"matcher": "AskUserQuestion", "hooks": [{"type": "command", "command": ruling_script, "timeout": 5}]}],
        "PreToolUse (ruling shape) hook",
        output_format,
    )

    # A cockpit pane waiting on its person: marked when a permission dialog is shown, and a desktop notification when
    # Claude Code reports nobody has answered (goal dfa8b484). Both events are rare, so this costs nothing per tool call.
    waiting_script = f"{python_cmd} {plugin_dir}/hooks/pane-waiting.py"
    _register_hook(
        settings,
        "PermissionRequest",
        "pane-waiting",
        [{"matcher": ".*", "hooks": [{"type": "command", "command": waiting_script, "timeout": 5}]}],
        "PermissionRequest (cockpit waiting mark) hook",
        output_format,
    )
    _register_hook(
        settings,
        "Notification",
        "pane-waiting",
        [
            {
                "matcher": "permission_prompt|elicitation_dialog|agent_needs_input",
                "hooks": [{"type": "command", "command": waiting_script, "timeout": 5}],
            }
        ],
        "Notification (cockpit waiting) hook",
        output_format,
    )

    precompact_script = f"{python_cmd} {plugin_dir}/hooks/pre-compact.py"
    _register_hook(
        settings,
        "PreCompact",
        "pre-compact.py",
        [
            {"matcher": "auto|manual", "hooks": [{"type": "command", "command": precompact_script, "timeout": 30}]},
        ],
        "PreCompact hook",
        output_format,
    )

    postcompact_script = f"{python_cmd} {plugin_dir}/hooks/post-compact.py"
    sessioninit_script = f"{python_cmd} {plugin_dir}/hooks/session-init.py"
    ewm_script = f"{python_cmd} {plugin_dir}/hooks/ewm-protocol-loader.py"
    monitor_arm_script = f"{python_cmd} {plugin_dir}/hooks/session-monitor-arm.py"
    _register_hook(
        settings,
        "SessionStart",
        "post-compact.py",
        [
            {
                "matcher": "compact",
                "hooks": [
                    {"type": "command", "command": postcompact_script, "timeout": 30},
                    {"type": "command", "command": ewm_script, "timeout": 10, "allowFailure": True},
                    {
                        "type": "command",
                        "command": monitor_arm_script,
                        "timeout": LIGHT_HOOK_TIMEOUT,
                        "allowFailure": True,
                    },
                ],
            },
            {
                # clear too: a /clear starts a new conversation, and session-init treats it like a startup, so the pane's record
                # (instance_projects) follows the new session and `cockpit refresh` never resumes a cleared one (1.14.23 sweep).
                "matcher": "startup|resume|clear",
                "hooks": [
                    {"type": "command", "command": sessioninit_script, "timeout": 30},
                    {"type": "command", "command": ewm_script, "timeout": 10, "allowFailure": True},
                    {
                        "type": "command",
                        "command": monitor_arm_script,
                        "timeout": LIGHT_HOOK_TIMEOUT,
                        "allowFailure": True,
                    },
                ],
            },
        ],
        "SessionStart hooks",
        output_format,
        use_extend=True,
    )

    postflight_script = f"{python_cmd} {plugin_dir}/hooks/session-end-postflight.py"
    curate_script = f"{python_cmd} {plugin_dir}/hooks/curate-snapshots.py --output json"
    _register_hook(
        settings,
        "SessionEnd",
        "session-end-postflight.py",
        [
            {
                "matcher": ".*",
                "hooks": [
                    {"type": "command", "command": postflight_script, "timeout": 20},
                    {"type": "command", "command": curate_script, "timeout": 15, "allowFailure": True},
                ],
            },
        ],
        "SessionEnd hooks",
        output_format,
    )

    substart_script = f"{python_cmd} {plugin_dir}/hooks/subagent-start.py"
    _register_hook(
        settings,
        "SubagentStart",
        "subagent-start.py",
        [
            {
                "matcher": ".*",
                "hooks": [{"type": "command", "command": substart_script, "timeout": 10, "allowFailure": True}],
            },
        ],
        "SubagentStart hook",
        output_format,
    )

    substop_script = f"{python_cmd} {plugin_dir}/hooks/subagent-stop.py"
    _register_hook(
        settings,
        "SubagentStop",
        "subagent-stop.py",
        [
            {
                "matcher": ".*",
                "hooks": [{"type": "command", "command": substop_script, "timeout": 15, "allowFailure": True}],
            },
        ],
        "SubagentStop hook",
        output_format,
    )

    router_script = f"{python_cmd} {plugin_dir}/hooks/tool-router.py"
    _register_hook(
        settings,
        "UserPromptSubmit",
        "tool-router.py",
        [
            {
                "matcher": ".*",
                "hooks": [
                    {"type": "command", "command": router_script, "timeout": LIGHT_HOOK_TIMEOUT, "allowFailure": True}
                ],
            },
        ],
        "UserPromptSubmit hook",
        output_format,
    )

    # Context-shift tracker (classifies solicited vs unsolicited prompts)
    cs_script = f"{python_cmd} {plugin_dir}/hooks/context-shift-tracker.py"
    if not _hook_exists(settings["hooks"].get("UserPromptSubmit", []), "context-shift-tracker.py"):
        settings["hooks"].setdefault("UserPromptSubmit", []).append(
            {
                "matcher": ".*",
                "hooks": [
                    {"type": "command", "command": cs_script, "timeout": LIGHT_HOOK_TIMEOUT, "allowFailure": True}
                ],
            }
        )
        if output_format != "json":
            print("   ✓ Context-shift tracker configured")

    # Loop install pickup — surfaces pending install requests from cockpit as
    # additionalContext on the next prompt so the running Claude can call
    # CronCreate via /loop.
    install_script = f"{python_cmd} {plugin_dir}/hooks/loop-install-pickup.py"
    if not _hook_exists(settings["hooks"].get("UserPromptSubmit", []), "loop-install-pickup.py"):
        settings["hooks"].setdefault("UserPromptSubmit", []).append(
            {
                "matcher": ".*",
                "hooks": [
                    {"type": "command", "command": install_script, "timeout": LIGHT_HOOK_TIMEOUT, "allowFailure": True}
                ],
            }
        )
        if output_format != "json":
            print("   ✓ Loop install pickup configured")

    # Loop uninstall pickup — symmetric inverse. When `empirica loop pause`
    # writes a pending uninstall request, this hook surfaces it so the
    # owning Claude can call CronDelete from inside that CC session. The
    # body pause-check at next fire is the backstop if Claude doesn't run
    # CronDelete in time.
    uninstall_script = f"{python_cmd} {plugin_dir}/hooks/loop-uninstall-pickup.py"
    if not _hook_exists(settings["hooks"].get("UserPromptSubmit", []), "loop-uninstall-pickup.py"):
        settings["hooks"].setdefault("UserPromptSubmit", []).append(
            {
                "matcher": ".*",
                "hooks": [
                    {
                        "type": "command",
                        "command": uninstall_script,
                        "timeout": LIGHT_HOOK_TIMEOUT,
                        "allowFailure": True,
                    }
                ],
            }
        )
        if output_format != "json":
            print("   ✓ Loop uninstall pickup configured")

    # Listener install pickup — surfaces pending listener install requests
    # from cockpit so the running Claude can arm the listener (curl + Monitor)
    # via the /inbox-listener skill.
    listener_install_script = f"{python_cmd} {plugin_dir}/hooks/listener-install-pickup.py"
    if not _hook_exists(settings["hooks"].get("UserPromptSubmit", []), "listener-install-pickup.py"):
        settings["hooks"].setdefault("UserPromptSubmit", []).append(
            {
                "matcher": ".*",
                "hooks": [
                    {
                        "type": "command",
                        "command": listener_install_script,
                        "timeout": LIGHT_HOOK_TIMEOUT,
                        "allowFailure": True,
                    }
                ],
            }
        )
        if output_format != "json":
            print("   ✓ Listener install pickup configured")

    # Listener uninstall pickup — symmetric inverse. When `empirica listener
    # pause` writes a pending uninstall request (Monitor task id + curl pid),
    # this hook surfaces it so the owning Claude can TaskStop the Monitor and
    # kill the held curl. Body pause-check at next wake is the backstop.
    listener_uninstall_script = f"{python_cmd} {plugin_dir}/hooks/listener-uninstall-pickup.py"
    if not _hook_exists(settings["hooks"].get("UserPromptSubmit", []), "listener-uninstall-pickup.py"):
        settings["hooks"].setdefault("UserPromptSubmit", []).append(
            {
                "matcher": ".*",
                "hooks": [
                    {
                        "type": "command",
                        "command": listener_uninstall_script,
                        "timeout": LIGHT_HOOK_TIMEOUT,
                        "allowFailure": True,
                    }
                ],
            }
        )
        if output_format != "json":
            print("   ✓ Listener uninstall pickup configured")

    entity_script = f"{python_cmd} {plugin_dir}/hooks/entity-extractor.py"
    _register_hook(
        settings,
        "PostToolUse",
        "entity-extractor.py",
        [
            {
                "matcher": "Edit|Write",
                "hooks": [
                    {"type": "command", "command": entity_script, "timeout": LIGHT_HOOK_TIMEOUT, "allowFailure": True}
                ],
            },
        ],
        "PostToolUse (entity extraction) hook",
        output_format,
    )

    # Own detect pattern, so an install that already has entity-extractor
    # still gains it on the next setup (goal 7f7ccb9f).
    truncation_script = f"{python_cmd} {plugin_dir}/hooks/truncation-legibility.py"
    _register_hook(
        settings,
        "PostToolUse",
        "truncation-legibility",
        [
            {
                "matcher": "Bash",
                "hooks": [
                    {
                        "type": "command",
                        "command": truncation_script,
                        "timeout": LIGHT_HOOK_TIMEOUT,
                        "allowFailure": True,
                    }
                ],
            },
        ],
        "PostToolUse (truncation legibility) hook",
        output_format,
    )

    # Sources at the moment they arise (goal 26056aa1): records reads and produced documents, prompts to register them.
    source_prompt_script = f"{python_cmd} {plugin_dir}/hooks/source-prompt.py"
    _register_hook(
        settings,
        "PostToolUse",
        "source-prompt",
        [
            {
                "matcher": "Write|Read|WebFetch|WebSearch|Artifact|mcp__claude_ai_Claude_Docs__batch|mcp__claude_ai_Claude_Docs__create|mcp__claude-in-chrome__navigate|mcp__cortex__scrape_url",
                "hooks": [
                    {
                        "type": "command",
                        "command": source_prompt_script,
                        "timeout": LIGHT_HOOK_TIMEOUT,
                        "allowFailure": True,
                    }
                ],
            },
        ],
        "PostToolUse (source prompt) hook",
        output_format,
    )

    task_script = f"{python_cmd} {plugin_dir}/hooks/task-completed.py"
    _register_hook(
        settings,
        "TaskCompleted",
        "task-completed.py",
        [
            {
                "matcher": ".*",
                "hooks": [{"type": "command", "command": task_script, "timeout": 10, "allowFailure": True}],
            },
        ],
        "TaskCompleted hook",
        output_format,
    )

    failure_script = f"{python_cmd} {plugin_dir}/hooks/tool-failure.py"
    _register_hook(
        settings,
        "PostToolUseFailure",
        "tool-failure.py",
        [
            {
                "matcher": ".*",
                "hooks": [
                    {"type": "command", "command": failure_script, "timeout": LIGHT_HOOK_TIMEOUT, "allowFailure": True}
                ],
            },
        ],
        "PostToolUseFailure hook",
        output_format,
    )

    stop_script = f"{python_cmd} {plugin_dir}/hooks/transaction-enforcer.py"
    _register_hook(
        settings,
        "Stop",
        "transaction-enforcer.py",
        [
            {
                "matcher": ".*",
                "hooks": [
                    {"type": "command", "command": stop_script, "timeout": LIGHT_HOOK_TIMEOUT, "allowFailure": True}
                ],
            },
        ],
        "Stop (transaction enforcer) hook",
        output_format,
    )


def _configure_settings(settings, settings_file, plugin_dir, python_cmd, force, output_format, plugin_key):
    """Configure settings.json: enable plugin, register hooks, set statusline.

    Extracted from handle_setup_claude_code_command to reduce handler complexity.
    """
    if output_format != "json":
        print("\n⚙️  Configuring settings.json...")

    # Stamped: Claude Code writes settings.json during a session (tool
    # permissions accumulate as the user approves them), so the same
    # read-modify-write window applies here as to ~/.claude.json.
    settings, _settings_stamp = _read_json_with_stamp(settings_file, {})

    # Ensure enabledPlugins exists and enable the plugin
    if "enabledPlugins" not in settings:
        settings["enabledPlugins"] = {}
    plugin_key = f"{PLUGIN_NAME}@local"
    settings["enabledPlugins"][plugin_key] = True
    if output_format != "json":
        print("   ✓ Plugin enabled")

    if force:
        _force_clean_hooks(settings, output_format)

    _configure_statusline(settings, plugin_dir, python_cmd, output_format)
    _configure_permissions(settings, output_format)
    _register_all_hooks(settings, plugin_dir, python_cmd, output_format)
    _repair_hook_interpreters(settings, plugin_dir, python_cmd, output_format)

    # Write settings.json
    try:
        _write_json_file(settings_file, settings, expect_stamp=_settings_stamp)
    except ConcurrentlyModified as e:
        sys.stderr.write(f"   ⚠ settings.json changed while setup was preparing its write — NOT written. {e}\n")


def _repair_hook_interpreters(settings, plugin_dir, python_cmd, output_format) -> int:
    """Point every Empirica hook and the statusline at `python_cmd`, in place.

    Registration skips a hook that already exists, so a plain re-run of setup
    never changed an interpreter already written — existing seats would have
    kept `python3 …` for good, and `--force` rewrites everything else too. This
    rewrites only the interpreter of commands that run OUR scripts (under
    <plugin_dir>/hooks/ or /scripts/), keeping everything after the script path.
    Returns how many commands changed.
    """
    python_cmd = python_cmd.replace("\\", "/")
    root = Path(plugin_dir).as_posix()
    markers = (f"{root}/hooks/", f"{root}/scripts/")

    def fixed(cmd: str) -> str | None:
        for marker in markers:
            i = cmd.find(marker)
            if i > 0:
                new = f"{python_cmd} {cmd[i:]}"
                return new if new != cmd else None
        return None

    changed = 0
    for entries in (settings.get("hooks") or {}).values():
        for entry in entries or []:
            for hook in entry.get("hooks") or []:
                new = fixed(hook.get("command") or "")
                if new:
                    hook["command"] = new
                    changed += 1
    status = settings.get("statusLine")
    if isinstance(status, dict):
        new = fixed(status.get("command") or "")
        if new:
            status["command"] = new
            changed += 1
    if changed and output_format != "json":
        print(f"   ✓ {changed} hook command(s) now run {python_cmd}")
    return changed


def _setup_directories(output_format):
    """Create all required directories and bootstrap active_work.json.

    Returns:
        Tuple of (home, claude_dir, plugins_dir, plugin_dir, marketplace_dir, empirica_dir)
    """
    home = Path.home()
    claude_dir = home / ".claude"
    plugins_dir = claude_dir / "plugins" / "local"
    plugin_dir = plugins_dir / PLUGIN_NAME
    marketplace_dir = plugins_dir / ".claude-plugin"
    empirica_dir = home / ".empirica"

    claude_dir.mkdir(parents=True, exist_ok=True)
    plugins_dir.mkdir(parents=True, exist_ok=True)
    marketplace_dir.mkdir(parents=True, exist_ok=True)
    empirica_dir.mkdir(parents=True, exist_ok=True)
    (empirica_dir / "instance_projects").mkdir(exist_ok=True, mode=0o700)
    (empirica_dir / "statusline_cache").mkdir(exist_ok=True, mode=0o700)

    # Bootstrap active_work.json
    active_work_file = empirica_dir / "active_work.json"
    if not active_work_file.exists():
        active_work = {
            "project_path": None,
            "folder_name": None,
            "claude_session_id": None,
            "empirica_session_id": None,
            "source": "setup-claude-code",
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000"),
        }
        _write_json_file(active_work_file, active_work)
        if output_format != "json":
            print("   ✓ Created ~/.empirica/active_work.json")

    return home, claude_dir, plugins_dir, plugin_dir, marketplace_dir, empirica_dir


def _skill_digest(skill_dir: Path) -> str:
    """Content hash of one skill directory — stable across reruns, order-independent."""
    h = hashlib.sha256()
    for f in sorted(p for p in skill_dir.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        h.update(str(f.relative_to(skill_dir)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def _read_skill_manifest(plugin_dir: Path) -> dict:
    """What core declared it owned at the last install. Empty when never written."""
    try:
        return json.loads((plugin_dir / "skills" / SKILL_OWNERSHIP_MANIFEST).read_text())
    except (OSError, ValueError):
        return {}


def _write_skill_manifest(source_dir: Path, plugin_dir: Path, version: str | None = None) -> dict:
    """Declare the skills empirica owns, and the content it installed for each.

    **Names come from SOURCE, digests from the installed copy.** Enumerating the
    installed directory instead looks equivalent and is not: it runs after
    `_restore_foreign_skills`, so core would claim every peer skill sitting
    beside its own — the precise ownership violation this manifest exists to
    prevent. Caught by its own test before it shipped.

    Returns the manifest for the caller to report; a declaration nobody can read
    back is not a declaration.
    """
    source_skills = source_dir / "skills"
    skills_dir = plugin_dir / "skills"
    if not source_skills.is_dir() or not skills_dir.is_dir():
        return {}
    owned = {}
    for p in sorted(source_skills.iterdir()):
        if not p.is_dir() or p.name == "__pycache__":
            continue
        installed = skills_dir / p.name
        if installed.is_dir():
            owned[p.name] = _skill_digest(installed)
    manifest = {
        "owner": "empirica",
        "version": (version or _resolve_empirica_version()).strip(),
        "skills": owned,
        "note": (
            "Empirica owns, versions and installs these skills via setup-claude-code. "
            "Skills NOT listed here belong to empirica-mesh-support's ecosystem-update "
            "lane (practice packages, system prompts) and are preserved untouched."
        ),
    }
    try:
        (skills_dir / SKILL_OWNERSHIP_MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n")
    except OSError:
        pass
    return manifest


def _locally_modified_owned_skills(plugin_dir: Path) -> list[str]:
    """Owned skills whose installed content no longer matches what we installed.

    This is the question the unattributed vendor patch could not answer: is this
    difference a local edit to OUR skill, or someone else's file? Only a
    declaration made at install time can distinguish them afterwards.
    """
    prior = _read_skill_manifest(plugin_dir)
    declared = prior.get("skills") or {}
    if not declared:
        return []
    skills_dir = plugin_dir / "skills"
    modified = []
    for name, digest in declared.items():
        d = skills_dir / name
        if d.is_dir() and _skill_digest(d) != digest:
            modified.append(name)
    return sorted(modified)


def _print_ownership_summary(plugin_dir: Path, manifest: dict, modified_owned: list[str]) -> None:
    """Human-mode view of the ownership boundary after an install."""
    print(f"   ✓ Plugin installed to {plugin_dir}")
    if manifest.get("skills"):
        print(f"   📋 empirica owns {len(manifest['skills'])} skill(s) at {manifest['version']}")
    if modified_owned:
        # Named, because this is the question an unattributed patch could not
        # answer: the edit was to a skill WE ship, not to a peer's file.
        backup = plugin_dir.parent / f"{plugin_dir.name}.bak"
        print(f"   ✏️  {len(modified_owned)} empirica-owned skill(s) had local edits, now replaced:")
        for name in modified_owned:
            print(f"      {name}  (prior copy in {backup}/skills/{name})")


def _skills_cortex_now_carries(plugin_dir) -> set[str]:
    """The skills Cortex's own Claude Code plugin has, when that plugin is switched on. One of them inside Empirica's plugin is an
    old second copy the bundle once put there: nothing updates it, and a session saw both, the old rules beside the new
    (2026-12-23). Empty when Cortex's plugin is absent or off, or the settings cannot be read: then the copy is all there is."""
    try:
        settings = json.loads((plugin_dir.parents[2] / "settings.json").read_text(encoding="utf-8"))
        if settings["enabledPlugins"]["cortex@local"] is not True:
            return set()
        return {p.parent.name for p in (plugin_dir.parent / "cortex" / "skills").glob("*/SKILL.md")}
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return set()


def _snapshot_foreign_skills(source_dir, plugin_dir):
    """Snapshot skill directories the OPEN plugin does not ship — i.e. skills
    installed on top of it by the CORTEX BUNDLE (present in the installed
    skills/ but absent from source skills/) — into a temp dir, BEFORE a
    wholesale rmtree+copytree replace. Returns (tmpdir, names).

    Without this, an open-plugin sync silently drops every bundle skill on every
    update (Philipp mesh-support 2026-08-14: cortex-mailbox-poll/-send,
    empirica-constitution, epistemic-transaction, before-you-assert). The open
    plugin owns the skills it ships; it must leave the rest alone."""
    installed_skills = plugin_dir / "skills"
    if not installed_skills.is_dir():
        return None, []
    source_skills = source_dir / "skills"
    shipped = {p.name for p in source_skills.iterdir()} if source_skills.is_dir() else set()
    # A skill we PREVIOUSLY declared as ours but no longer ship has been RETIRED,
    # not adopted by someone else. Inferring foreign-ness from source-absence
    # alone turns every retirement into a zombie: preserved forever, indefinitely,
    # with nothing afterwards able to say it was once ours. The manifest is what
    # makes retirement expressible.
    previously_owned = set((_read_skill_manifest(plugin_dir).get("skills") or {}).keys())
    retired = previously_owned - shipped
    moved = _skills_cortex_now_carries(plugin_dir)
    foreign = [p for p in installed_skills.iterdir() if p.is_dir() and p.name not in shipped | retired | moved]
    if not foreign:
        return None, []
    import tempfile

    tmp = Path(tempfile.mkdtemp(prefix="empirica-foreign-skills-"))
    names = []
    for p in foreign:
        shutil.copytree(p, tmp / p.name)
        names.append(p.name)
    return tmp, names


def _restore_foreign_skills(tmp, names, plugin_dir, output_format):
    """Restore the skills snapshotted by _snapshot_foreign_skills after the
    replace, so bundle-installed skills survive an open-plugin sync."""
    if not tmp:
        return
    dest = plugin_dir / "skills"
    dest.mkdir(parents=True, exist_ok=True)
    for name in names:
        shutil.copytree(tmp / name, dest / name, dirs_exist_ok=True)
    shutil.rmtree(tmp, ignore_errors=True)
    if output_format != "json" and names:
        print(f"   🛡️  Preserved {len(names)} bundle skill(s) across the sync: {', '.join(sorted(names))}")


def _install_plugin_files(source_dir, plugin_dir, output_format):
    """Install plugin files: migrate old dirs, copy source, set permissions."""
    if output_format != "json":
        print("\n📦 Installing plugin files...")

    # Migration: remove old empirica-integration directory if it exists (renamed to empirica in 1.7.0)
    old_plugin_dir = plugin_dir.parent / "empirica-integration"
    if old_plugin_dir.exists() and old_plugin_dir != plugin_dir:
        shutil.rmtree(old_plugin_dir)
        if output_format != "json":
            print("   🔄 Migrated: removed old empirica-integration plugin directory")

    # Also clean orphaned cache (prevents duplicate hook execution)
    old_cache_dir = Path.home() / ".claude" / "plugins" / "cache" / "local" / "empirica-integration"
    if old_cache_dir.exists():
        shutil.rmtree(old_cache_dir)

    # Always sync plugin files — hooks and scripts must track the installed version.
    # Previous behavior skipped this if directory existed, causing stale scripts.
    #
    # But sync must not be SILENT DESTRUCTION (GH #403): a plain `setup` (no
    # --force) replaced locally-customized plugin scripts with no warning and no
    # backup, and the absence of --force reasonably suggested existing files
    # would be preserved. Skipping the sync is not the fix — a stale vendored
    # hook is a documented fleet-wide hazard worse than a lost local edit — so
    # the sync stays unconditional and the destruction becomes recoverable and
    # loud instead: files that differ from what setup is about to write are
    # backed up with their relative paths, and each one is NAMED in the output.
    # Ask the ownership question BEFORE the rmtree, while the prior install's
    # manifest and content are both still on disk. Afterwards there is nothing
    # left to compare against.
    modified_owned = _locally_modified_owned_skills(plugin_dir)
    preserved = _backup_locally_modified_plugin_files(source_dir, plugin_dir, output_format)
    # Snapshot bundle-installed skills the open plugin does not ship, BEFORE the
    # rmtree destroys them; restored after the copytree (Philipp mesh-support).
    _foreign_tmp, _foreign_names = _snapshot_foreign_skills(source_dir, plugin_dir)
    if plugin_dir.exists():
        shutil.rmtree(plugin_dir)

    # Copy excluding __pycache__ and .git
    def ignore_patterns(directory, files):
        return [f for f in files if f in ("__pycache__", ".git", ".pyc")]

    shutil.copytree(source_dir, plugin_dir, ignore=ignore_patterns)
    _restore_foreign_skills(_foreign_tmp, _foreign_names, plugin_dir, output_format)

    # Make hooks executable
    hooks_dir = plugin_dir / "hooks"
    if hooks_dir.exists():
        for hook_file in hooks_dir.glob("*.py"):
            hook_file.chmod(0o755)
        for hook_file in hooks_dir.glob("*.sh"):
            hook_file.chmod(0o755)

    scripts_dir = plugin_dir / "scripts"
    if scripts_dir.exists():
        for script_file in scripts_dir.glob("*.py"):
            script_file.chmod(0o755)

    # Declare ownership AFTER the copy, so the digests describe what is on disk.
    manifest = _write_skill_manifest(source_dir, plugin_dir)

    if output_format != "json":
        _print_ownership_summary(plugin_dir, manifest, modified_owned)

    # Hand the backup list back so the JSON caller can report it too. The human
    # branch of `_backup_locally_modified_plugin_files` prints each preserved
    # file; the json branch printed nothing and the caller discarded the return
    # into `_preserved`. So under `--output json` the files were backed up and
    # NOTHING said so — in the mode that scripts, CI and other tools consume,
    # which is where a silent backup does the most harm and where a human is
    # least likely to be watching stdout. Reported by cortex, 2026-09-06.
    return {
        "backed_up": preserved,
        "backup_dir": str(plugin_dir.parent / f"{plugin_dir.name}.bak"),
        # Core's half of the ownership boundary, reported so it is auditable:
        # which skills empirica claims, at what version, and which of them a
        # human had edited before this sync replaced them. Skills absent from
        # `owned_skills` are mesh-support's ecosystem-update lane and untouched.
        "owned_skills": sorted((manifest.get("skills") or {}).keys()),
        "owned_version": manifest.get("version"),
        "locally_modified_owned_skills": modified_owned,
    }


def _backup_locally_modified_plugin_files(source_dir: Path, plugin_dir: Path, output_format: str) -> list[str]:
    """Before a plugin sync, save every installed file that differs from source.

    GH #403. The comparison is INSTALLED vs WHAT-SETUP-WOULD-WRITE: a file that
    matches source needs no backup (the sync is a no-op for it), and a file that
    differs is either a stale vendored copy (harmless to back up) or a local
    customization (the case this exists for — twice-reported data loss). The
    backup preserves relative paths under `<plugin_dir>.bak/`, most-recent-wins,
    and every preserved file is NAMED in the output — a backup nobody is told
    about recovers nothing.

    Best-effort by design: a backup failure must not block the sync, because the
    sync is what keeps hooks tracking the installed version — but it fails
    AUDIBLY (the e520028f9 rule: handled is not the same as legible).
    """
    preserved: list[str] = []
    try:
        if not plugin_dir.exists() or not source_dir.exists():
            return preserved
        backup_root = plugin_dir.parent / f"{plugin_dir.name}.bak"
        for installed in plugin_dir.rglob("*"):
            if not installed.is_file():
                continue
            rel = installed.relative_to(plugin_dir)
            # The two stamps setup writes about ITSELF are never local edits —
            # backing them up on every run would bury the files that are.
            if (
                "__pycache__" in rel.parts
                or rel.suffix == ".pyc"
                or rel.name in (PLUGIN_VERSION_STAMP, SKILL_OWNERSHIP_MANIFEST)
            ):
                continue
            src = source_dir / rel
            try:
                if src.exists() and src.read_bytes() == installed.read_bytes():
                    continue  # identical to what the sync writes — nothing to lose
            except OSError:
                continue
            dest = backup_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(installed, dest)
            preserved.append(str(rel))
        if preserved and output_format != "json":
            print(f"   ⚠️  {len(preserved)} installed plugin file(s) differ from this version and were backed up:")
            for rel in preserved:
                print(f"      {rel}  →  {backup_root / rel}")
            print(
                "      The sync overwrites the installed copies — restore any deliberate customization from the backup."
            )
    except Exception as e:
        sys.stderr.write(
            f"setup: plugin backup FAILED ({type(e).__name__}: {e}) — syncing anyway; local edits in {plugin_dir} may be lost\n"
        )
    return preserved


def _installed_plugin_dir() -> Path:
    """The installed plugin location Claude Code loads hooks from."""
    return Path.home() / ".claude" / "plugins" / "local" / PLUGIN_NAME


def _read_plugin_version_stamp(plugin_dir: Path) -> str | None:
    try:
        return (plugin_dir / PLUGIN_VERSION_STAMP).read_text().strip() or None
    except OSError:
        return None


PLUGIN_WRITER_STAMP = ".plugin-writer.json"


def _ai_id_in(root: Path) -> str | None:
    """The `ai_id` in `<root>/.empirica/project.yaml`, or None."""
    try:
        import yaml

        cfg = Path(root) / ".empirica" / "project.yaml"
        if cfg.is_file():
            data = yaml.safe_load(cfg.read_text()) or {}
            return data.get("ai_id") or None
    except Exception as exc:
        logger.debug("no ai_id under %s: %s", root, exc)
    return None


def _deploying_practice(explicit: str | None = None) -> tuple[str | None, str]:
    """Which practice is deploying, and WHERE that answer came from — or neither.

    The cwd's project.yaml was the only source, so a fleet deploy from a neutral
    directory stamped `ai_id: null` (cortex, prop_xjnwejgcnzetdozzlja54kf2ca).
    The first fix added the checkout the package came from. mesh-support refuted
    that with their own tool's comment, and they are right
    (prop_zxpwbp7aibcgdbbzk7plmh3n4u):

        a fleet deploy is performed by an OPERATOR running a script, not by a
        practice, and on a box with several practices there is no right one to
        name. Every path-derived source answers "which practice is associated
        with this location", while the field asks "who deployed this".

    On this box the package is core's editable checkout, so that fallback would
    have attributed every operator deploy to core: a plausible wrong name, which
    is worse than an absent one. So only sources that CARRY the identity count:
    an explicit argument from a caller that knows, or EMPIRICA_AI_ID, or the cwd
    when the deploy really was run from a practice checkout (a linked git worktree
    of one included, source `cwd-worktree`). Otherwise None, and
    `deployed_by` in the record says who actually ran it.
    """
    explicit = (explicit or "").strip()
    if explicit:
        return explicit, "explicit"
    env = (os.environ.get("EMPIRICA_AI_ID") or "").strip()
    if env:
        return env, "env"
    found = _ai_id_in(Path.cwd())
    if found:
        return found, "cwd"
    # A linked git worktree has no `.empirica/` of its own (it is gitignored and lives in the main checkout), yet it IS the practice's
    # checkout, and the likeliest place for an older or divergent copy to revert someone's deploy. The lookup goes through git's common
    # directory and returns nothing unless the main checkout is an initialized Empirica project, so it is as exact as the cwd rule and
    # not a guess from where the package sits (David, 2026-10-26, amending nothing in mesh-support's ruling: still only sources that
    # carry identity). The label says it was derived.
    try:
        from empirica.config.path_resolver import find_worktree_main_empirica

        main_empirica = find_worktree_main_empirica(Path.cwd())
    except Exception as exc:
        logger.debug("worktree lookup failed: %s", exc)
        main_empirica = None
    if main_empirica:
        found = _ai_id_in(main_empirica.parent)
        if found:
            return found, "cwd-worktree"
    return None, "unknown"


def _deploying_operator() -> str:
    """user@host — always resolvable, and true whoever ran the deploy."""
    import getpass
    import socket

    try:
        user = getpass.getuser()
    except Exception:
        user = os.environ.get("USER") or "?"
    try:
        host = socket.gethostname() or "?"
    except Exception:
        host = "?"
    return f"{user}@{host}"


def _deploying_commit() -> str | None:
    """Commit of the empirica checkout the plugin files came from, if it is one."""
    try:
        src = Path(__file__).resolve().parents[3]
        out = subprocess.run(
            ["git", "-C", str(src), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5
        )
        return (out.stdout.strip() or None) if out.returncode == 0 else None
    except Exception as exc:
        logger.debug("deploying commit unknown: %s", exc)
        return None


def _write_plugin_version_stamp(plugin_dir: Path, version: str | None = None, ai_id: str | None = None) -> None:
    """Stamp the installed plugin with the empirica version its files came from,
    and with WHO deployed them.

    The plugin directory is user-global: every practice on a box deploys into
    the one copy, with no lock. A practice running an older checkout can revert
    another's deploy, and the version stamp alone cannot say whose write it is
    (empirica-mesh-support, prop_qrfjuk5clrfwddya63xceuprcy). The sidecar names
    the practice, the version, the source commit when it is a checkout, and the
    time, so doctor's staleness verdict can say who wrote what.
    """
    resolved = (version or _resolve_empirica_version()).strip()
    try:
        (plugin_dir / PLUGIN_VERSION_STAMP).write_text(resolved + "\n")
    except OSError:
        pass
    try:
        import json as _json
        from datetime import datetime, timezone

        resolved_ai_id, ai_id_source = _deploying_practice(ai_id)
        record = {
            "ai_id": resolved_ai_id,
            "ai_id_source": ai_id_source,
            "deployed_by": _deploying_operator(),
            "version": resolved,
            "commit": _deploying_commit(),
            "written_at": datetime.now(timezone.utc).isoformat(),
            "cwd": str(Path.cwd()),
        }
        (plugin_dir / PLUGIN_WRITER_STAMP).write_text(_json.dumps(record, indent=2) + "\n")
    except OSError as exc:
        logger.debug("plugin writer stamp not written: %s", exc)


def _retired_names() -> set[str]:
    """Names config/removed_names.yaml records as removed (the live inventory; nothing here repeats it)."""
    try:
        import yaml

        data = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "removed_names.yaml").read_text()) or {}
        return {str(r.get("name")) for r in data.get("removed") or [] if isinstance(r, dict) and r.get("name")}
    except Exception:
        return set()


def _prune_retired_skills(source_dir: Path, plugin_dir: Path) -> list[str]:
    """Remove an installed skill that Empirica retired: absent from the shipped plugin AND recorded as removed. The
    in-place sync never deletes otherwise, so a skill removed in a release stayed loadable after the upgrade (1.18.0
    sweep). A skill the person added themselves is not in the removed list and is kept."""
    installed, shipped = plugin_dir / "skills", source_dir / "skills"
    if not installed.is_dir():
        return []
    retired = _retired_names()
    owned = _read_skill_manifest(plugin_dir).get("skills")
    if isinstance(owned, dict):
        owned_names = set(owned)
    elif isinstance(owned, list):
        owned_names = {x if isinstance(x, str) else str((x or {}).get("name", "")) for x in owned}
    else:
        owned_names = None  # an install that predates the manifest
    pruned = []
    for d in installed.iterdir():
        if owned_names is not None and d.name not in owned_names:
            continue  # not installed by Empirica (a Cortex-bundle or personal skill): never pruned, whatever its name
        # A skill is recorded by its name, or as skills/<name> when a command of that name stays (message-cleanup)
        if d.is_dir() and (d.name in retired or f"skills/{d.name}" in retired) and not (shipped / d.name).exists():
            shutil.rmtree(d, ignore_errors=True)
            pruned.append(d.name)
    return pruned


def _sync_plugin_files_in_place(source_dir: Path, plugin_dir: Path) -> None:
    """Overwrite installed plugin files from source IN PLACE (no rmtree), so it
    is safe to run from a hook executing inside plugin_dir. Refreshes + adds
    files; prunes only skills Empirica retired (config/removed_names.yaml), never other files removed from source
    (the full clean rebuild is `setup-claude-code --force`, which rmtrees first)."""

    def _ignore(_directory, files):
        return [f for f in files if f in ("__pycache__", ".git", ".pyc")]

    shutil.copytree(source_dir, plugin_dir, ignore=_ignore, dirs_exist_ok=True)
    pruned = _prune_retired_skills(source_dir, plugin_dir)  # reads the manifest of the previous install
    if pruned:
        print(f"plugin-sync: removed retired skills {', '.join(sorted(pruned))}", file=sys.stderr)
    try:
        # Keep the ownership manifest current, so a skill first installed by a sync can be pruned when it is retired
        # (1.18.0 review: only the full setup wrote it). Names come from source, as in the full setup.
        _write_skill_manifest(source_dir, plugin_dir)
    except OSError as exc:
        logger.debug("skill manifest not refreshed by plugin-sync: %s", exc)
    hooks_dir = plugin_dir / "hooks"
    if hooks_dir.exists():
        for h in list(hooks_dir.glob("*.py")) + list(hooks_dir.glob("*.sh")):
            try:
                h.chmod(0o755)
            except OSError:
                pass


def handle_plugin_sync_command(args):
    """Re-sync the installed CC plugin from the bundled package source when the
    installed copy has drifted behind the running empirica version.

    Closes the deploy-staleness gap: hook fixes land in the package on upgrade
    but the installed ~/.claude copy only refreshes on a manual
    setup-claude-code. session-init shells out to this at SessionStart so a pip
    upgrade's hook fixes reach running CC sessions automatically (this is what
    prevents the recovery-verb 'Rushed assessment' deadlock from a stale gate).

    Default: sync only when the stamped version != running version. --force
    always syncs. Lightweight (in-place overwrite, no interactive setup).
    """
    output = getattr(args, "output", "human")
    force = getattr(args, "force", False)
    quiet = getattr(args, "quiet", False)
    version = _resolve_empirica_version()
    plugin_dir = _installed_plugin_dir()
    installed = _read_plugin_version_stamp(plugin_dir)

    def _emit(result, rc=0):
        if output == "json":
            print(json.dumps(result))
        elif not quiet:
            if result.get("synced"):
                print(f"🔄 empirica plugin synced {result.get('from') or '(unstamped)'} → {result['to']}")
            elif result.get("ok"):
                print(f"✓ empirica plugin current ({version})")
        return rc

    # No install present — nothing to sync (not an error: e.g. non-CC env).
    if not plugin_dir.exists():
        return _emit({"ok": True, "synced": False, "reason": "not_installed", "version": version})

    if installed == version and version != "unknown" and not force:
        return _emit({"ok": True, "synced": False, "reason": "current", "version": version})

    source_dir = _get_plugin_source_dir()
    if source_dir is None:
        if output == "json":
            print(json.dumps({"ok": False, "synced": False, "reason": "source_not_found", "version": version}))
        elif not quiet:
            print("⚠ empirica plugin source not found — run `empirica setup --force`", file=sys.stderr)
        return 1

    _sync_plugin_files_in_place(source_dir, plugin_dir)
    _write_plugin_version_stamp(plugin_dir, version, ai_id=getattr(args, "ai_id", None))
    return _emit({"ok": True, "synced": True, "from": installed, "to": version})


def _install_claude_md(plugin_dir, claude_dir, output_format):
    """Install Empirica system prompt and CLAUDE.md include reference.

    The Empirica prompt is the lean core (`empirica-system-prompt.md`,
    skills-on-demand) written to its own file and @included from the user's
    CLAUDE.md — so CLAUDE.md stays a thin shell carrying only the user's own
    nuance, while the ecosystem body lives in the @included prompt. There is
    no monolithic full-prompt variant: a self-contained system prompt for a
    non-Claude harness is out of scope here (community territory).
    """
    if output_format != "json":
        print("\n📝 Installing Empirica system prompt...")

    claude_md_src = plugin_dir / "templates" / "empirica-system-prompt-lean.md"
    prompt_label = "lean core (skills on demand)"

    claude_md_dst = claude_dir / "CLAUDE.md"
    empirica_prompt_dst = claude_dir / "empirica-system-prompt.md"
    include_line = "@~/.claude/empirica-system-prompt.md"

    if claude_md_src.exists():
        # Always write Empirica prompt to separate file (safe to overwrite).
        # Render the {{ empirica_version }} placeholder
        # at write-time so the prompt always reflects the installed package
        # version (closes Philipp's #100 — hardcoded version drifts every release).
        _render_versioned_template(claude_md_src, empirica_prompt_dst)
        if output_format != "json":
            # Report the CONTENT digest and the source it came from, not just the
            # version. A peer reported `setup --force` installing a pre-change
            # prompt under a current version header — a version string is a claim
            # about provenance, never evidence of content, and with only a version
            # printed there is no way to tell a stale render from a fresh one.
            # Two seats can now compare digests directly.
            import hashlib

            digest = hashlib.sha256(empirica_prompt_dst.read_bytes()).hexdigest()[:12]
            print(f"   ✓ Empirica prompt ({prompt_label}) written to ~/.claude/empirica-system-prompt.md")
            print(
                f"     content {digest} · {len(empirica_prompt_dst.read_text().split())} words · from {claude_md_src}"
            )

        if claude_md_dst.exists():
            existing_content = claude_md_dst.read_text()
            if include_line not in existing_content:
                new_content = f"{include_line}\n\n{existing_content}"
                claude_md_dst.write_text(new_content)
                if output_format != "json":
                    print("   ✓ Added include reference to existing ~/.claude/CLAUDE.md")
            else:
                if output_format != "json":
                    print("   ✓ Include reference already present in ~/.claude/CLAUDE.md")
        else:
            claude_md_dst.write_text(f"{include_line}\n")
            if output_format != "json":
                print("   ✓ Created ~/.claude/CLAUDE.md with Empirica include")
    else:
        if output_format != "json":
            print("   ⚠️  CLAUDE.md template not found in plugin")


def _ignore_project_scope_files(repo_root: Path) -> None:
    """Keep the per-user files out of git: .empirica/ except project.yaml (provision-practice's rule) and the local settings."""
    from empirica.cli.command_handlers.provision_practice_commands import _ensure_gitignore, _gitignore_lines

    _ensure_gitignore(repo_root, dry_run=False)
    if ".claude/settings.local.json" not in _gitignore_lines(repo_root):
        gitignore = repo_root / ".gitignore"
        text = gitignore.read_text() if gitignore.exists() else ""
        gitignore.write_text(text + ("" if not text or text.endswith("\n") else "\n") + ".claude/settings.local.json\n")


def setup_project_scope(args, repo_root) -> int:
    """`--scope project`: Empirica in this repository only; nothing under ~/.claude changes.

    Hooks and the statusline go into <repo>/.claude/settings.local.json (Claude Code's per-user, uncommitted project settings)
    and run from the installed package's plugin directory, so there is no copy under ~/.claude/plugins, no enabledPlugins entry
    and no marketplace registration. The prompt is rendered to <repo>/.empirica/empirica-system-prompt.md and imported from the
    repo's CLAUDE.md (one line added; the rest of the file is left as it is). Returns an exit code.
    """
    output_format = getattr(args, "output", "human")
    if repo_root is None:
        msg = "--scope project installs into a git repository; run it inside one"
        print(json.dumps({"ok": False, "error": msg}) if output_format == "json" else f"❌ {msg}")
        return 1
    repo_root = Path(repo_root)
    plugin_dir = _get_plugin_source_dir()
    if plugin_dir is None:
        msg = "could not find the bundled plugin files in the installed empirica package"
        print(json.dumps({"ok": False, "error": msg}) if output_format == "json" else f"❌ {msg}")
        return 1
    claude_md_head = (repo_root / "CLAUDE.md").read_bytes()[:4096] if (repo_root / "CLAUDE.md").is_file() else b""
    if claude_md_head[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\x00" in claude_md_head:
        # Checked before anything is written. surrogateescape round-trips stray bytes, but a UTF-8 line in front of UTF-16
        # text makes the file unreadable (1.15.0 sweep, S7).
        msg = f"{repo_root / 'CLAUDE.md'} is UTF-16, not UTF-8: save it as UTF-8 and run setup again (nothing was written)"
        print(json.dumps({"ok": False, "error": msg}) if output_format == "json" else f"❌ {msg}")
        return 1
    user_settings = Path.home() / ".claude" / "settings.json"
    try:
        user_hooks = json.loads(user_settings.read_text()).get("hooks") or {}
    except (OSError, ValueError, AttributeError):
        user_hooks = {}
    if isinstance(user_hooks, dict) and any(
        runs_from(e) for es in user_hooks.values() if isinstance(es, list) for e in es
    ):
        msg = (
            "Empirica is already installed machine-wide (~/.claude/settings.json), so a project-scope install here would run "
            "every hook twice. Keep the machine-wide install, or remove it first: empirica setup --uninstall --apply"
        )
        print(json.dumps({"ok": False, "error": msg}) if output_format == "json" else f"❌ {msg}")
        return 1
    python_cmd = _hook_interpreter()
    quiet = "json"  # the shared helpers print their human progress lines unless told json

    settings_file = repo_root / ".claude" / "settings.local.json"
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    settings, stamp = _read_json_with_stamp(settings_file, {})
    # Clear Empirica's own entries (matched on the package-relative path) on --force, or when any of them runs from another
    # install location: those are replaced rather than kept beside, or instead of, the current ones. The project's own hooks
    # stay. An unchanged install is left byte-identical.
    current = (plugin_dir.as_posix(),)
    entries = [e for es in (settings.get("hooks") or {}).values() if isinstance(es, list) for e in es]
    if isinstance(settings.get("statusLine"), dict):
        entries.append(settings["statusLine"])
    moved = any(runs_from(e, (PROJECT_PLUGIN_MARKER,)) and not runs_from(e, current) for e in entries)
    if moved or getattr(args, "force", False):
        _force_clean_hooks(settings, quiet, markers=(PROJECT_PLUGIN_MARKER,))
    _configure_statusline(settings, plugin_dir, python_cmd, quiet)
    _configure_permissions(settings, quiet)
    _register_all_hooks(settings, plugin_dir, python_cmd, quiet)
    _repair_hook_interpreters(settings, plugin_dir, python_cmd, quiet)
    try:
        _write_json_file(settings_file, settings, expect_stamp=stamp)
    except ConcurrentlyModified as e:
        msg = (
            f"{settings_file} changed while setup was preparing its write; nothing was written. Run setup again. ({e})"
        )
        print(json.dumps({"ok": False, "error": msg}) if output_format == "json" else f"❌ {msg}")
        return 1

    prompt_dst = repo_root / ".empirica" / "empirica-system-prompt.md"
    prompt_dst.parent.mkdir(parents=True, exist_ok=True)
    _render_versioned_template(plugin_dir / "templates" / "empirica-system-prompt-lean.md", prompt_dst)
    include_line = "@.empirica/empirica-system-prompt.md"
    claude_md = repo_root / "CLAUDE.md"
    # Read and write without newline translation: read_text turned every CRLF into LF, so adding one line rewrote every
    # line ending of a Windows-style file. The new line uses the file's own ending.
    raw = claude_md.read_bytes() if claude_md.exists() else b""
    existing = raw.decode("utf-8", errors="surrogateescape")
    if include_line not in existing:
        if existing:
            nl = "\r\n" if "\r\n" in existing else "\n"
            claude_md.write_bytes(f"{include_line}{nl}{nl}{existing}".encode("utf-8", errors="surrogateescape"))
        else:
            # A new CLAUDE.md: keep AGENTS.md loaded explicitly, since whether Claude Code still reads it beside a CLAUDE.md
            # is not documented.
            agents = "\n@AGENTS.md" if (repo_root / "AGENTS.md").exists() else ""
            claude_md.write_text(f"{include_line}{agents}\n")
    _ignore_project_scope_files(repo_root)

    result = {
        "ok": True,
        "scope": "project",
        "settings": str(settings_file),
        "hooks_from": str(plugin_dir),
        "prompt": str(prompt_dst),
        "claude_md": str(claude_md),
        "claude_md_note": (
            "CLAUDE.md is usually committed, and the prompt it now imports (.empirica/empirica-system-prompt.md) is not "
            "committed: commit the import line only if everyone working here runs Empirica, or keep it out of your commits."
        ),
        "user_claude_dir_changed": False,
    }
    if output_format == "json":
        print(json.dumps(result, indent=2))
    else:
        print("✅ Empirica set up for this repository only (nothing under ~/.claude changed)")
        print(f"   hooks:  {settings_file}  (per user, not committed)")
        print(f"   prompt: {prompt_dst}, imported from {claude_md}")
        print(f"   note:   {result['claude_md_note']}")
    return 0


def register_local_plugin(
    name: str,
    version: str,
    folder,
    *,
    description: str = "",
    author: dict | None = None,
    category: str = "productivity",
    enable_on_first_install: bool = True,
    claude_dir=None,
    output_format: str = "json",
) -> dict:
    """Register a plugin in Claude Code's local directory marketplace: the one copy core's setup and Cortex's
    `skill-fetch --cortex` installer both call (agreed with cortex 2026-12-21).

    Writes the plugin's entry in ``plugins/local/.claude-plugin/marketplace.json`` (a sibling's entry is never
    touched; an existing entry only has its version moved), its row in ``installed_plugins.json``, the ``local``
    marketplace in ``known_marketplaces.json`` and, on first install only, ``enabledPlugins`` in ``settings.json``,
    so a person's disable sticks. Returns ``{plugin_key, version, enabled}``. Raises ValueError on a name that is not a
    plain slug (it names a folder and a settings key)."""
    import re as _re

    if not _re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", name or ""):
        raise ValueError(f"plugin name must be a plain slug, not {name!r}")
    claude_dir = Path(claude_dir) if claude_dir else Path.home() / ".claude"
    plugins_dir = claude_dir / "plugins" / "local"
    marketplace_dir = plugins_dir / ".claude-plugin"
    marketplace_dir.mkdir(parents=True, exist_ok=True)
    plugin_key = f"{name}@local"
    if output_format != "json":
        print("\n📋 Registering in marketplace...")

    marketplace_file = marketplace_dir / "marketplace.json"
    marketplace = _ensure_json_file(
        marketplace_file,
        {
            "$schema": "https://anthropic.com/claude-code/marketplace.schema.json",
            "name": "local",
            "description": "Local development plugins",
            "owner": {"name": "Local", "email": "dev@localhost"},
            "plugins": [],
        },
    )
    # First-write-wins on the ENTRY, but the version inside it has to keep up: the guard used to skip the whole block
    # once registered, so marketplace.json advertised 1.7.0 while the plugin was 1.14.0 (1.14 sweep).
    entry = next((p for p in marketplace.get("plugins", []) if p.get("name") == name), None)
    if entry is None:
        marketplace.setdefault("plugins", []).append(
            {
                "name": name,
                "description": description,
                "version": version,
                "author": author or {"name": name},
                "source": f"./{name}",
                "category": category,
            }
        )
        _write_json_file(marketplace_file, marketplace)
        if output_format != "json":
            print("   ✓ Added to marketplace.json")
    elif entry.get("version") != version:
        was = entry.get("version")
        entry["version"] = version
        _write_json_file(marketplace_file, marketplace)
        if output_format != "json":
            print(f"   ✓ marketplace.json version {was} → {version}")

    installed_plugins_file = claude_dir / "plugins" / "installed_plugins.json"
    installed_plugins, _ip_stamp = _read_json_with_stamp(installed_plugins_file, {"version": 2, "plugins": {}})
    install_date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    installed_plugins.setdefault("plugins", {})[plugin_key] = [
        {
            "scope": "user",
            "installPath": str(folder),
            "version": version,
            "installedAt": install_date,
            "lastUpdated": install_date,
            "isLocal": True,
        }
    ]
    _write_json_file_soft(installed_plugins_file, installed_plugins, _ip_stamp, "installed_plugins.json")
    if output_format != "json":
        print("   ✓ Added to installed_plugins.json")

    known_marketplaces_file = claude_dir / "plugins" / "known_marketplaces.json"
    known_marketplaces, _km_stamp = _read_json_with_stamp(known_marketplaces_file, {})
    if "local" not in known_marketplaces:
        known_marketplaces["local"] = {
            "source": {"source": "directory", "path": str(plugins_dir)},
            "installLocation": str(plugins_dir),
            "lastUpdated": install_date,
        }
        _write_json_file_soft(known_marketplaces_file, known_marketplaces, _km_stamp, "known_marketplaces.json")
        if output_format != "json":
            print("   ✓ Local marketplace registered")

    enabled = None
    if enable_on_first_install:
        settings_file = claude_dir / "settings.json"
        settings, _st_stamp = _read_json_with_stamp(settings_file, {})
        plugins_on = settings.setdefault("enabledPlugins", {})
        if plugin_key not in plugins_on:  # first install: on; afterwards the person's choice stands
            plugins_on[plugin_key] = True
            _write_json_file_soft(settings_file, settings, _st_stamp, "settings.json")
        enabled = bool(plugins_on.get(plugin_key))
    return {"plugin_key": plugin_key, "version": version, "enabled": enabled}


def _register_marketplace(marketplace_dir, plugins_dir, claude_dir, plugin_dir, plugin_key, output_format):
    """Register core's own plugin (setup-claude-code enables it in its settings step, so not here)."""
    del marketplace_dir, plugins_dir, plugin_key  # derived from claude_dir by register_local_plugin
    register_local_plugin(
        PLUGIN_NAME,
        PLUGIN_VERSION,
        plugin_dir,
        description="Noetic firewall + CASCADE workflow automation for Claude Code",
        author={"name": "Empirica Project", "url": "https://github.com/EmpiricaAI/empirica"},
        enable_on_first_install=False,
        claude_dir=claude_dir,
        output_format=output_format,
    )


def _check_semantic_layer():
    """Check Ollama and Qdrant status. Returns (ollama_ok, embedding_ok, qdrant_ok)."""
    ollama_ok = False
    embedding_ok = False
    try:
        result = subprocess.run(["ollama", "list"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0:
            ollama_ok = True
            if "qwen3-embedding:8b" in result.stdout:
                embedding_ok = True
                print("⚠ Ollama: qwen3-embedding:8b detected (4096d) — this may cause dimension mismatches")
                print("    Empirica expects 1024d. Pull the default tag instead:")
                print("    ollama pull qwen3-embedding")
            elif "qwen3-embedding" in result.stdout:
                embedding_ok = True
                print("✓ Ollama: installed, qwen3-embedding available (1024d)")
            elif "nomic-embed-text" in result.stdout:
                embedding_ok = True
                print("✓ Ollama: installed, nomic-embed-text available (768d)")
                # A dimension change is the one case where recreating IS needed —
                # a collection at 1024d cannot accept 768d vectors. But say what
                # the rebuild leaves behind: it recreates only the three
                # collections it can refill, and the rest keep the OLD dimensions
                # and will reject new writes until handled deliberately.
                print("    If Qdrant collections were created at 1024d, switch models and run:")
                print("    empirica rebuild --qdrant-only   # recreates docs/memory/eidetic at the new dims")
                print("    Goals, decisions, assumptions, episodic and calibration are PRESERVED,")
                print("    which means they keep the old dimensions and will reject new vectors.")
                print("    They have no re-embed path, so recreating them empty loses them for good.")
            else:
                print("⚠ Ollama: installed, but no embedding model pulled")
                print("    Fix: ollama pull qwen3-embedding")
        else:
            print("⚠ Ollama: installed but not running")
            print("    Fix: ollama serve")
    except FileNotFoundError:
        print("✗ Ollama: not installed")
        print("    Install: curl -fsSL https://ollama.com/install.sh | sh")
        print("    Then: ollama pull qwen3-embedding")
    except Exception:
        print("⚠ Ollama: could not check status")

    qdrant_ok = False
    from empirica.core.qdrant.connection import store_url

    qdrant_url = store_url()  # env, a server on 6333, or the local server's store (goal 6f1e9bb6)
    try:
        import urllib.request

        urllib.request.urlopen(f"{qdrant_url}/collections", timeout=2)
        qdrant_ok = True
        print(f"✓ Qdrant: running at {qdrant_url}")
    except Exception:
        print(f"✗ Qdrant: not running at {qdrant_url}")
        print("    Docker: docker run -d -p 6333:6333 -v ~/.qdrant:/qdrant/storage qdrant/qdrant")
        print("    Binary: https://github.com/qdrant/qdrant/releases")

    return ollama_ok, embedding_ok, qdrant_ok


def _print_human_summary(plugin_dir, settings_file, skip_claude_md, claude_dir):
    """Print the human-readable setup summary including semantic layer check."""
    print("\n" + "━" * 60)
    print(f"✅ {PLUGIN_NAME} v{PLUGIN_VERSION} configured successfully!")
    print("━" * 60)
    print()
    print(f"📍 Plugin:           {plugin_dir}")
    print("📝 Empirica prompt:  ~/.claude/empirica-system-prompt.md (refreshed)")
    print("📝 CLAUDE.md:        ~/.claude/CLAUDE.md (preserved; include line added if missing)")
    print("⚙️  Settings:         ~/.claude/settings.json")
    print()
    print("Empirica is now active in every Claude Code session on this machine.")
    print("For one repository only, run inside it instead: empirica setup --scope project")
    print()
    print("━" * 60)
    print("WHAT'S CONFIGURED:")
    print("━" * 60)
    print()
    print("🛡️  Sentinel Gate (Noetic Firewall)")
    print("    - Noetic tools (Read, Grep, etc.) always allowed")
    print("    - Praxic tools (Edit, Write, Bash) require CHECK")
    print()
    print("📋 CASCADE Workflow (Pre/Post Compact)")
    print("    - Auto-saves epistemic state before compact")
    print("    - Auto-loads context after compact")
    print()
    print("📊 StatusLine")
    print("    - Shows session ID, phase, know/uncertainty vectors")
    print()
    print("🎯 Skills")
    print("    - /empirica - Full command reference")
    print()

    # Semantic layer check
    print("━" * 60)
    print("SEMANTIC LAYER (for pattern injection & memory):")
    print("━" * 60)
    print()

    ollama_ok, embedding_ok, qdrant_ok = _check_semantic_layer()

    print()
    if ollama_ok and embedding_ok and qdrant_ok:
        print("✓ Semantic layer ready — PREFLIGHT will inject patterns,")
        print("  findings, dead-ends, and calibration from prior sessions")
    else:
        print("⚠ Without the semantic layer, Empirica works but:")
        print("  - No pattern/anti-pattern injection in PREFLIGHT")
        print("  - No cross-session memory (findings, dead-ends)")
        print("  - No project-search or project-embed")
        print("  - No eidetic/episodic memory across compactions")
    print()

    print("━" * 60)
    print("NEXT STEPS:")
    print("━" * 60)
    print()
    print("1. Restart Claude Code to load the plugin")
    print()
    print("2. Verify with: /plugin")
    print(f"   Should show: {PLUGIN_NAME}@local")
    if not (ollama_ok and embedding_ok and qdrant_ok):
        print()
        print("3. Set up semantic layer (recommended):")
        if not ollama_ok:
            print("   curl -fsSL https://ollama.com/install.sh | sh")
        if ollama_ok and not embedding_ok:
            print("   ollama pull qwen3-embedding")
        if not qdrant_ok:
            print("   docker run -d -p 6333:6333 -v ~/.qdrant:/qdrant/storage qdrant/qdrant")
    print()
    print("To disable sentinel gating temporarily:")
    print("  export EMPIRICA_SENTINEL_LOOPING=false")
    print()
    print("🧠 Happy epistemic coding!")


def _print_credentials_summary(state: dict) -> None:
    """One-block credentials section for the human summary.

    Shows status per credential type + actionable next-step lines when
    something is missing. Quiet when both are green.
    """
    print()
    print("━" * 60)
    print("🔑 CREDENTIALS")
    print("━" * 60)
    cortex_glyph = "✓" if state["cortex_ok"] else "⚠"
    ntfy_glyph = "✓" if state["ntfy_ok"] else "⚠"
    print(f"   {cortex_glyph} cortex  ({state['cortex_url'] or 'not set'})")
    print(f"   {ntfy_glyph} ntfy    ({state['ntfy_url'] or 'not set'})")
    if state["issues"]:
        print()
        print("   To fix:")
        for issue in state["issues"]:
            print(f"     • {issue}")
        print()
        print("   Edit ~/.empirica/credentials.yaml directly, OR re-run")
        print("   setup-claude-code in an interactive terminal for the wizard.")
        print("   Skip this prompt next time: --skip-credentials")


def _resolve_tenant_overrides(args) -> dict:
    """Pull --org-id / --tenant-slug / --mesh-id-prefix from args.

    Missing values stay None so the REST fetch can fill them in.
    """
    return {
        "org_id": getattr(args, "org_id", None),
        "tenant_slug": getattr(args, "tenant_slug", None),
        "mesh_id_prefix": getattr(args, "mesh_id_prefix", None),
    }


def _fetch_tenant_metadata(
    cortex_url: str,
    api_key: str,
    timeout: float = 10.0,
) -> dict | None:
    """GET `{cortex_url}/v1/users/me` and pull {org_id, tenant_slug, mesh_id_prefix}.

    Returns the three fields on 2xx, None on HTTP error / network failure /
    malformed JSON. Mirrors the Bearer-auth + urllib pattern used by
    projects_commands._post_project — kept inline to avoid an import cycle
    with the bulk-register handler.
    """
    url = f"{cortex_url.rstrip('/')}/v1/users/me"
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            body = json.loads(raw) if raw else {}
    except (urllib.error.HTTPError, urllib.error.URLError, OSError, TimeoutError, json.JSONDecodeError):
        return None
    return {
        "org_id": body.get("org_id"),
        "tenant_slug": body.get("tenant_slug"),
        "mesh_id_prefix": body.get("mesh_id_prefix"),
    }


def _persist_tenant_metadata(
    project_root: Path,
    *,
    org_id: str | None,
    tenant_slug: str | None,
    mesh_id_prefix: str | None,
) -> bool:
    """Merge tenant fields into `<project_root>/.empirica/project.yaml`, or, in a repo marked shared (`seats: per-clone`),
    this person's tenant_slug / mesh_id_prefix / canonical_seat into the untracked `project.local.yaml` (goal cdc2e27c).

    Returns True iff any field was newly written. Returns False if:
      - no fields supplied, or
      - no project.yaml under project_root (caller should warn separately), or
      - all supplied fields already match what's on disk.

    Existing top-level keys are preserved (atomic merge — mirrors
    save_cortex_config's safety contract).
    """
    if all(v is None for v in (org_id, tenant_slug, mesh_id_prefix)):
        return False
    project_yaml = project_root / ".empirica" / "project.yaml"
    if not project_yaml.exists():
        return False
    try:
        import yaml
    except ImportError:
        return False
    try:
        existing = yaml.safe_load(project_yaml.read_text(encoding="utf-8")) or {}
    except Exception:
        return False
    if not isinstance(existing, dict):
        return False
    from empirica.utils.yaml_cache import is_shared_repo

    if is_shared_repo(existing):
        # A shared practice repo (goal cdc2e27c): this person's keys and seat go to the untracked project.local.yaml only,
        # composed from this clone's own values. The tracked file keeps the shared identity, and its org_id is never
        # taken from one person's sign-in: a claim checks the sign-in against it, so inferring it from that same
        # sign-in would let a wrong team pass (goal c4714d29). Its owner sets it and commits it.
        return _write_local_person_keys(project_root, existing, tenant_slug, mesh_id_prefix)
    changed = False
    for key, value in (
        ("org_id", org_id),
        ("tenant_slug", tenant_slug),
        ("mesh_id_prefix", mesh_id_prefix),
    ):
        if value is not None and existing.get(key) != value:
            existing[key] = value
            changed = True
    # Derive the strict canonical 3-form seat (`org.tenant.project`) from the
    # effective mesh_id_prefix + the project's ai_id, and persist it so the
    # daemon/model can pass `seat` to cortex_session_init without re-composing.
    # Self-heals: recomputes even when the three fields above were unchanged
    # (e.g. a project.yaml that has mesh_id_prefix + ai_id but no seat yet).
    from empirica.config.project_config_loader import compose_canonical_seat

    seat = compose_canonical_seat(
        mesh_id_prefix=existing.get("mesh_id_prefix") or "",
        ai_id=existing.get("ai_id") or "",
    )
    if seat is not None and existing.get("canonical_seat") != seat:
        existing["canonical_seat"] = seat
        changed = True
    if not changed:
        return False
    project_yaml.write_text(
        yaml.safe_dump(existing, sort_keys=False, default_flow_style=False),
        encoding="utf-8",
    )
    return True


def _write_local_person_keys(
    project_root: Path, tracked: dict, tenant_slug: str | None, mesh_id_prefix: str | None
) -> bool:
    """Merge this person's tenant_slug / mesh_id_prefix into project.local.yaml and compose their seat from THEIR prefix
    only (never the tracked file's, which may be someone else's). Atomic; keeps the file out of git. True when written."""
    import yaml

    from empirica.config.project_config_loader import compose_canonical_seat
    from empirica.utils.yaml_cache import local_file

    # A worktree's per-person keys live in the main clone's file, beside its own_copy_id (goal c4714d29): a separate
    # worktree file would hide that record.
    local_yaml = local_file(project_root / ".empirica")
    try:
        local = (yaml.safe_load(local_yaml.read_text(encoding="utf-8")) or {}) if local_yaml.exists() else {}
    except Exception:
        local = {}
    if not isinstance(local, dict):
        local = {}
    before = dict(local)
    for key, value in (("tenant_slug", tenant_slug), ("mesh_id_prefix", mesh_id_prefix)):
        if value is not None:
            local[key] = value
    seat = compose_canonical_seat(mesh_id_prefix=local.get("mesh_id_prefix") or "", ai_id=tracked.get("ai_id") or "")
    if seat is not None:
        local["canonical_seat"] = seat
    if local == before:
        return False
    _ensure_local_ignored(project_root)
    tmp = local_yaml.with_name(f".{local_yaml.name}.{os.getpid()}.tmp")
    tmp.write_text(yaml.safe_dump(local, sort_keys=False, default_flow_style=False), encoding="utf-8")
    tmp.replace(local_yaml)
    return True


def _ensure_local_ignored(project_root: Path) -> None:
    """Keep project.local.yaml out of git: one person's seat must never be committed for the others to pull."""
    gitignore = project_root / ".gitignore"
    rule = ".empirica/project.local.yaml"
    try:
        text = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
        if rule not in text.splitlines():
            gitignore.write_text(
                text + ("" if not text or text.endswith("\n") else "\n") + rule + "\n", encoding="utf-8"
            )
    except OSError:
        pass


def _apply_shared_repo_flag(project_root: Path, output_format: str) -> None:
    """`setup-claude-code --shared-repo`: mark the practice shared, and say what to commit (or that nothing was found)."""
    quiet = output_format == "json"
    if not (project_root / ".empirica" / "project.yaml").exists():
        if not quiet:
            print(f"   ⚠️  --shared-repo: no .empirica/project.yaml under {project_root}; run it from the practice root")
    elif mark_shared_repo(project_root):
        if not quiet:
            print(
                "   🤝 this repo is now shared (seats: per-clone): commit .empirica/project.yaml and .gitignore; "
                "each person's seat stays in their clone's project.local.yaml (fetched below, or at the next session)"
            )
    elif not quiet:
        print("   🤝 --shared-repo: already shared (or project.yaml is not a mapping); nothing changed")


def mark_shared_repo(project_root: Path) -> bool:
    """Declare a practice repo shared (`seats: per-clone` in the tracked project.yaml) and remove the per-person keys from
    the tracked file, so nobody inherits whoever's they were. Nothing is moved into this clone's local file (they may not
    be this person's): each clone gets its own seat from Cortex, at this setup run or the next session start. False when
    already shared or there is no project.yaml."""
    import yaml

    from empirica.utils.yaml_cache import PERSON_KEYS, SHARED_MARKER, is_shared_repo

    project_yaml = project_root / ".empirica" / "project.yaml"
    try:
        tracked = yaml.safe_load(project_yaml.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return False
    if not isinstance(tracked, dict) or is_shared_repo(tracked):
        return False
    # No owners entry is written here: the tracked tenant_slug may be whoever ran setup last, not the copy's owner. Each
    # clone's project-register asks Cortex whose the tracked id is and records its own entry (goal c4714d29).
    for key in (*PERSON_KEYS, "tenant"):
        tracked.pop(key, None)
    tracked[SHARED_MARKER[0]] = SHARED_MARKER[1]
    _ensure_local_ignored(project_root)
    project_yaml.write_text(yaml.safe_dump(tracked, sort_keys=False, default_flow_style=False), encoding="utf-8")
    return True


def _resolve_and_persist_tenant_metadata(
    args,
    output_format: str,
    project_root: Path | None = None,
) -> dict | None:
    """Resolve {org_id, tenant_slug, mesh_id_prefix} and merge into project.yaml.

    Precedence per field: CLI flag > REST `/v1/users/me` > unset.
    REST is skipped entirely when all three flags are supplied.
    When REST is needed but cortex creds are missing, we no-op silently.

    Returns the resolved metadata dict (with None entries for unresolved
    fields), or None when nothing could be resolved at all.
    """
    if project_root is None:
        project_root = Path.cwd()
    if getattr(args, "shared_repo", False):
        _apply_shared_repo_flag(project_root, output_format)

    overrides = _resolve_tenant_overrides(args)
    metadata: dict[str, str | None]
    if all(overrides.values()):
        metadata = overrides
    else:
        try:
            # Shared contract, not a private api_key read — an OAuth-only seat
            # has no api_key to find and would fall through to the un-onboarded
            # branch below with no indication why.
            from empirica.core.auth import cortex_bearer

            cortex_cfg = cortex_bearer()
        except Exception:
            cortex_cfg = {}
        cortex_url = cortex_cfg.get("url")
        api_key = cortex_cfg.get("bearer")
        if not (cortex_url and api_key):
            if any(overrides.values()) and output_format != "json":
                # Flags partially supplied but no api_key to fill the rest.
                metadata = overrides
            else:
                return None
        else:
            rest = _fetch_tenant_metadata(cortex_url, api_key)
            if rest is None:
                if output_format != "json":
                    print(
                        "   ⚠️  Couldn't fetch tenant metadata from cortex "
                        "(use --org-id / --tenant-slug / --mesh-id-prefix to set manually)"
                    )
                if any(overrides.values()):
                    metadata = overrides
                else:
                    return None
            else:
                metadata = {key: overrides[key] or rest.get(key) for key in ("org_id", "tenant_slug", "mesh_id_prefix")}

    wrote = _persist_tenant_metadata(project_root, **metadata)
    if output_format != "json":
        if wrote:
            from empirica.utils.yaml_cache import is_shared_repo, load_yaml_cached

            shared = is_shared_repo(load_yaml_cached(project_root / ".empirica" / "project.yaml"))
            target = ".empirica/project.local.yaml (this clone's seat)" if shared else ".empirica/project.yaml"
            print(
                f"   ✓ tenant metadata persisted to {target} "
                f"(org_id={metadata['org_id']}, tenant_slug={metadata['tenant_slug']}, "
                f"mesh_id_prefix={metadata['mesh_id_prefix']})"
            )
        elif not (project_root / ".empirica" / "project.yaml").exists():
            print(
                f"   ℹ️  Tenant metadata resolved but no .empirica/project.yaml "
                f"in {project_root} — run 'empirica project-init' to persist"
            )
    return metadata


def _resolve_listener_ai_id(args) -> str | None:
    """Resolve the ai_id for listener service install — args > project.yaml > None."""
    if getattr(args, "ai_id", None):
        return args.ai_id
    pyaml = Path.cwd() / ".empirica" / "project.yaml"
    if not pyaml.exists():
        return None
    try:
        import yaml

        data = yaml.safe_load(pyaml.read_text(encoding="utf-8")) or {}
        if isinstance(data, dict):
            return data.get("ai_id")
    except Exception:
        return None
    return None


def _register_practitioner_with_cortex(output_format: str) -> None:
    """Tell Cortex this machine's harness (goal efb6e20e: the fleet showed it blank). Best effort, never fails setup."""
    try:
        from empirica.core.practitioner_registration import register

        reg = register()
    except Exception as e:
        if output_format != "json":
            print(f"   ⚠️  practitioner registration skipped: {type(e).__name__}")
        return
    if output_format == "json":
        return
    if reg["registered"]:
        print(f"   ✓ practitioner registered with Cortex (harness {reg['body']['harness']})")
    elif reg["reason"] != "not signed in to Cortex":
        print(f"   ⚠️  practitioner registration: {reg['reason']}")


def _install_listener_service(args, output_format: str, skip: bool = False) -> dict | None:
    """Auto-install the persistent listener service for this project's ai_id.

    Returns a dict summary for the JSON output, or None when skipped /
    backend unavailable. Never raises — failures degrade silently with a
    warn in human mode (listener-service install is a nice-to-have, not
    a blocker for the rest of setup-claude-code).
    """
    if skip:
        if output_format != "json":
            print("   ⏭  listener service: skipped (--skip-listener-service)")
        return {"skipped": True}

    ai_id = _resolve_listener_ai_id(args)
    if not ai_id:
        if output_format != "json":
            print("   ℹ️  listener service: no ai_id (run `empirica project-init` first)")
        return None

    # `--force` faithfully propagates whatever identity project.yaml declares,
    # so a stale ai_id becomes a freshly-minted, mis-tagged listener — silently,
    # and looking exactly like a successful upgrade. The practice then writes
    # presence under the stale name and is invisible to peers addressing the
    # canonical form. This is the one place that reads both values, so it is
    # the place to say so. Warn rather than refuse: a worktree or renamed clone
    # is a legitimate mismatch and ai_id is the authority there.
    mismatch = ai_id != Path.cwd().name
    if mismatch and output_format != "json":
        print(
            f"   ⚠️  listener service: ai_id '{ai_id}' does not match directory "
            f"'{Path.cwd().name}' — installing under '{ai_id}'.\n"
            f"      Peers address the ai_id, so if that value is stale this "
            f"listener will be unreachable. Check `empirica doctor`."
        )

    try:
        from empirica.core.loop_scheduler.persistent_listener import (
            ListenerServiceUnavailable,
            PersistentListenerService,
        )
    except ImportError as e:
        if output_format != "json":
            print(f"   ⚠️  listener service: import error: {e}")
        return None

    service = PersistentListenerService()
    if service.backend == "unavailable":
        if output_format != "json":
            from empirica.core.loop_scheduler.persistent_listener import service_unavailable_reason

            print(f"   ⏭  listener service: none can be installed here: {service_unavailable_reason()}")
        return {"backend": "unavailable"}

    try:
        unit_path = service.install(ai_id)
    except ListenerServiceUnavailable as e:
        if output_format != "json":
            print(f"   ⚠️  listener service: {e}")
        return {"backend": service.backend, "error": str(e)}
    except subprocess.CalledProcessError as e:
        if output_format != "json":
            print(f"   ⚠️  listener service install failed: {e}")
        return {"backend": service.backend, "error": f"install failed: {e}"}

    status = service.status(ai_id)
    if output_format != "json":
        print(f"   ✓ listener service installed ({service.backend}): {unit_path} — active: {status.active}")
    return {
        "backend": service.backend,
        "ai_id": ai_id,
        "dir_basename": Path.cwd().name,
        "ai_id_matches_dir": not mismatch,
        "unit_path": str(unit_path),
        "log_path": status.log_path,
        "active": status.active,
    }


def _check_credentials_state() -> dict:
    """Return current credentials state for the setup summary.

    Reads via CredentialsLoader so env-var overrides count as 'set'.
    Returns:
      {
        "cortex_ok": bool,          # url + api_key both present
        "ntfy_ok": bool,            # url + topic + (token OR user+pw) present
        "cortex_url": str | None,
        "ntfy_url": str | None,
        "issues": list[str],        # human-readable missing-piece messages
      }
    """
    try:
        from empirica.config.credentials_loader import get_credentials_loader

        loader = get_credentials_loader()
        loader.reload()  # bypass cache
        cortex = loader.get_cortex_config()
        ntfy = loader.get_ntfy_config()
    except Exception as e:
        return {
            "cortex_ok": False,
            "ntfy_ok": False,
            "cortex_url": None,
            "ntfy_url": None,
            "issues": [f"Could not read credentials: {e}"],
        }

    issues: list[str] = []
    # EITHER credential counts. Reporting `cortex_ok: False` to a seat that
    # authenticated with `empirica auth login` sends the operator to provision a
    # credential they already have — the same class as the prompt-stripping above,
    # one surface out.
    from empirica.core.auth.cortex_oauth import cortex_configured

    cortex_ok = cortex_configured(loader)
    if not cortex_ok:
        missing = []
        if not cortex.get("url"):
            missing.append("url")
        if not cortex.get("api_key"):
            missing.append("an `empirica auth login` session")
        issues.append(f"cortex: missing {', '.join(missing)}")

    ntfy_url_ok = bool(ntfy.get("url"))
    ntfy_auth_ok = bool(ntfy.get("token") or (ntfy.get("user") and ntfy.get("password")))
    # `topic` is no longer required in credentials.yaml — the listener
    # resolves the per-tenant canonical from cortex's channels endpoint
    # at startup. Per SER ser_dd1955ae07e04949a28bd5bc the wizard
    # never seeds it, so absence is the new normal.
    ntfy_ok = ntfy_url_ok and ntfy_auth_ok
    if not ntfy_ok:
        missing = []
        if not ntfy_url_ok:
            missing.append("url")
        if not ntfy_auth_ok:
            missing.append("token (or user+password)")
        issues.append(f"ntfy: missing {', '.join(missing)}")

    return {
        "cortex_ok": cortex_ok,
        "ntfy_ok": ntfy_ok,
        "cortex_url": cortex.get("url"),
        "ntfy_url": ntfy.get("url"),
        "issues": issues,
    }


def _run_credentials_wizard(state: dict, output_format: str) -> dict:
    """Interactive prompts to fill missing credentials.

    Returns updated state after the wizard runs. No-ops when:
      - output_format == 'json' (machine mode — don't block on stdin)
      - stdin isn't a TTY (piped / non-interactive shells)
      - both cortex and ntfy already OK

    User can hit Enter at any prompt to skip that field — partial fills
    are honored (the loader's env-var precedence means env-set values
    still win for fields the user skips).

    Writes via CredentialsLoader.save_cortex_config / save_ntfy_config —
    atomic merge, preserves other top-level keys.
    """
    import sys as _sys

    if state["cortex_ok"] and state["ntfy_ok"]:
        return state
    if output_format == "json":
        return state
    if not _sys.stdin.isatty():
        return state

    print()
    print("━" * 60)
    print("🔑 Credentials wizard — fill missing pieces")
    print("━" * 60)
    print("Press Enter at any prompt to skip that field.")
    print("Existing credentials.yaml values are preserved.")
    print()

    try:
        from empirica.config.credentials_loader import get_credentials_loader

        loader = get_credentials_loader()
    except Exception as e:
        print(f"⚠️  Could not load credentials helper: {e}")
        return state

    cortex_changed = False
    if not state["cortex_ok"]:
        print("→ Cortex (orchestration API)")
        default_url = state["cortex_url"] or "https://cortex.getempirica.com"
        url_in = input(f"   URL [{default_url}]: ").strip() or default_url
        # No api_key prompt: core carries only OAuth tokens (goal 739e47b2); `empirica auth login` signs this seat in.
        if url_in:
            try:
                loader.save_cortex_config(url=url_in)
                cortex_changed = True
                print("   ✓ cortex block written")
            except Exception as e:
                print(f"   ⚠️  Failed to write cortex block: {e}")
        print()

    ntfy_changed = False
    if not state["ntfy_ok"]:
        print("→ ntfy (push wake bridge — listener subscribes here)")
        default_url = state["ntfy_url"] or "https://ntfy.getempirica.com"
        url_in = input(f"   URL [{default_url}]: ").strip() or default_url
        # NOTE: we intentionally don't prompt for `topic`. The listener
        # resolves the per-tenant canonical topic from cortex's
        # /v1/users/me/notification-channels endpoint at startup
        # (see notification_channels.resolve_orchestration_events_topic).
        # Seeding a default here used to write the retired bare
        # `orchestration-events` topic into every new credentials.yaml,
        # which has no ACL grant → 403 storm on every poll. Closing
        # SER ser_dd1955ae07e04949a28bd5bc empirica-side: per-tenant
        # canonical channels + per-AI tag, never per-practice topics
        # seeded by the client.
        print("   Auth: token (preferred) OR user+password")
        token_in = input("   Access token (starts with tk_, leave blank to use basic auth): ").strip()
        user_in = pw_in = ""
        if not token_in:
            user_in = input("   Username: ").strip()
            pw_in = input("   Password: ").strip()
        if url_in or token_in or (user_in and pw_in):
            try:
                loader.save_ntfy_config(
                    url=url_in or None,
                    token=token_in or None,
                    user=user_in or None,
                    password=pw_in or None,
                )
                ntfy_changed = True
                print("   ✓ ntfy block written (topic will be resolved from cortex at listener startup)")
            except Exception as e:
                print(f"   ⚠️  Failed to write ntfy block: {e}")
        print()

    if cortex_changed or ntfy_changed:
        # Re-check after writes
        return _check_credentials_state()
    return state


def _migrate_legacy_project_identity(force, output_format):
    """Stage 6.8 (--force only): migrate a legacy slug-shaped ``project_id`` in
    the CWD project to a single canonical UUID (the 1.12 model — see
    ``empirica.core.identity_migration``).

    The cortex-installed-or-not policy lives in ``run_force_migration``: cortex
    present → resolve + route unresolvable cases to ``project-register`` (never
    fork); cortex absent (public-facing) → safe local mint. Non-fatal and a
    clean no-op when not --force, not in a project, or already a UUID.
    """
    if not force:
        return None
    try:
        from empirica.core.identity_migration import run_force_migration

        result = run_force_migration(os.getcwd())
        if output_format != "json":
            status = result.get("status")
            if status == "migrated":
                print(
                    f"   --force: migrated project_id '{result['slug']}' → "
                    f"{result['project_id'][:8]}… (source: {result['source']})"
                )
            elif status == "unresolved":
                print(f"   --force: legacy project_id needs a UUID — {result['message']}")
        return result
    except Exception as e:
        if output_format != "json":
            print(f"   --force: project identity migration skipped ({type(e).__name__}: {e})")
        return {"status": "error", "message": str(e)}


# Which harnesses this command can actually configure.
#
# The harness IDENTITY convention already existed at runtime — hooks read
# EMPIRICA_HARNESS, defaulting to "claude-code", and codex's launcher injects
# "codex". Setup had no such notion: it wrote Claude Code's surface whatever it
# was running under. session-init says it plainly — ~/.claude/plugins/local/
# empirica/ is "a path other harnesses never load" — so a codex user running
# `empirica setup` configured a surface their harness ignores and was told it
# succeeded. Silent wrong target with a success message.
#
# This registry is the extension point AND the honesty boundary: a harness with
# no writer is refused by name rather than quietly handed Claude Code's files.
# Adding codex means adding a writer here, not editing a conditional.
SUPPORTED_HARNESSES: dict[str, str] = {
    "claude-code": "Claude Code — plugin, CLAUDE.md, settings.json hooks",
}

# Harnesses we know exist and deliberately do not configure. Named separately so
# the refusal can explain WHY rather than say "never heard of it" — and the
# reason matters, because "self-provisioning" and "not built yet" call for
# opposite responses from whoever hits them.
#
# codex is the first case: confirmed by ecodex (who own it) that it is
# SELF-PROVISIONING, not a gap. It lives in ~/.codex-native, vendors the
# empirica plugin into its own binary (deployed to
# ~/.codex/plugins/cache/nubaeon/empirica/<ver>/), and loads hooks through its
# native plugin engine rather than from a settings.json. There is nothing
# hook-shaped for this command to write, so a codex writer here would be wrong
# to add rather than merely missing.
_CODEX_REASON = (
    "codex / ecodex is SELF-PROVISIONING — it vendors the empirica plugin into its own "
    "binary (~/.codex-native, ~/.codex/plugins/cache/nubaeon/empirica/<ver>/) and loads "
    "hooks via its native plugin engine, not settings.json, so there is no hook-shaped "
    "file for this command to write. By design, not a missing feature. "
    "Use ecodex's own pipeline (scripts/setup-codex.py + arg0 defaults), which handles "
    "the plugin deploy, hook wiring and EMPIRICA_SENTINEL_* env. The one thing codex "
    "needs from empirica is the SHARED, harness-agnostic ~/.empirica/credentials.yaml — "
    "write it directly, or let ecodex's bootstrap handle it."
)
KNOWN_UNSUPPORTED_HARNESSES: dict[str, str] = {
    "codex": _CODEX_REASON,
    "ecodex": _CODEX_REASON,
}


def resolve_harness(args) -> str:
    """Which harness `setup` should configure.

    Precedence: explicit --harness > EMPIRICA_HARNESS > "claude-code".

    The env var is deliberately the SAME signal the hooks already read, rather
    than a second setup-only mechanism — two sources of truth for "which harness
    am I" is how they drift apart.

    The legacy `setup-claude-code` alias pins claude-code regardless: the old
    name names the harness, so a script calling it keeps working even under
    EMPIRICA_HARNESS=codex.
    """
    explicit = getattr(args, "harness", None)
    if explicit:
        return str(explicit).strip().lower()
    # argparse stores the subcommand AS TYPED (verified), so the legacy alias is
    # distinguishable from `setup` without a synthetic flag.
    if getattr(args, "command", None) == "setup-claude-code":
        return "claude-code"
    return (os.environ.get("EMPIRICA_HARNESS") or "claude-code").strip().lower() or "claude-code"


def _refuse_unsupported_harness(harness: str, output_format: str):
    """Report an unconfigurable harness. Writes NOTHING — that is the point."""
    supported = sorted(SUPPORTED_HARNESSES)
    known = KNOWN_UNSUPPORTED_HARNESSES.get(harness)
    reason = known or f"unrecognized harness {harness!r}"
    if output_format == "json":
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"no setup writer for harness {harness!r}",
                    "detail": reason,
                    "harness": harness,
                    "supported": supported,
                    "wrote_nothing": True,
                    "hint": (
                        "Pass --harness claude-code to configure Claude Code's surface anyway, "
                        "or unset EMPIRICA_HARNESS."
                    ),
                },
                indent=2,
            )
        )
    else:
        print(f"❌ No setup writer for harness '{harness}'")
        print(f"   {reason}")
        print(f"   Supported: {', '.join(supported)}")
        print("\n   Nothing was written. Previously this would have installed Claude Code's")
        print("   plugin, hooks and CLAUDE.md into ~/.claude/ — a path your harness does not")
        print("   read — and reported success.")
        print("\n   If you DO want Claude Code's surface configured: empirica setup --harness claude-code")
    return 1


def _handle_project_scope(args) -> int:
    """`--scope project`: install into this repository, or with --uninstall plan (and --apply) removing that install."""
    from empirica.config.path_resolver import get_git_root

    if getattr(args, "uninstall", False):
        return _handle_project_uninstall(get_git_root(), bool(getattr(args, "apply", False)))
    return setup_project_scope(args, get_git_root())


def _handle_project_uninstall(repo_root, apply_it: bool) -> int:
    """`--uninstall --scope project`: the same plan-first contract as the user scope, for one repository."""
    from empirica.cli.command_handlers.claude_code_uninstall import apply_uninstall, plan_project_uninstall

    source = _get_plugin_source_dir()
    if repo_root is None or source is None:
        print(
            json.dumps(
                {"ok": False, "error": "--scope project uninstalls from a git repository with empirica installed"}
            )
        )
        return 1
    the_plan = plan_project_uninstall(repo_root, PROJECT_PLUGIN_MARKER)
    if not apply_it:
        the_plan["dry_run"] = True
        the_plan["next"] = "empirica setup-claude-code --scope project --uninstall --apply"
        print(json.dumps(the_plan, indent=2, default=str))
        return 0
    receipt = apply_uninstall(the_plan=the_plan)
    receipt["dry_run"] = False
    print(json.dumps(receipt, indent=2, default=str))
    return 2 if receipt["refused"] else 0


def _handle_uninstall(apply_it: bool) -> int:
    """`setup --uninstall` — plan by default, remove with --apply.

    Plan-first is not politeness. Six of the eleven locations are inside files
    Claude Code owns and writes continuously, and a delete has no merge to soften
    it: install could fold its entry into whatever it found, uninstall removes.
    An operator who cannot read what would go cannot disagree with it — and this
    is the one command where disagreeing matters most.
    """
    from empirica.cli.command_handlers.claude_code_uninstall import apply_uninstall, plan_uninstall

    the_plan = plan_uninstall()
    if not apply_it:
        the_plan["dry_run"] = True
        the_plan["next"] = "empirica setup --uninstall --apply"
        print(json.dumps(the_plan, indent=2, default=str))
        return 0

    receipt = apply_uninstall(the_plan=the_plan)
    receipt["dry_run"] = False
    print(json.dumps(receipt, indent=2, default=str))
    # Exit 2 on a refusal: something was left behind ON PURPOSE and the caller
    # should learn that without parsing the payload.
    return 2 if receipt["refused"] else 0


def _refuse_apply_without_uninstall(args, output_format: str) -> int | None:
    """`--apply` has one consumer: the --uninstall plan. Everywhere else in
    this binary the same spelling means "dry-run by default, --apply to
    write", so a caller passing it here expects a preview and instead got the
    install — silently, since nothing read the flag. Refuse rather than
    ignore: an advertised no-op is worse than a missing flag, because the
    missing one fails loudly and teaches. Returns the exit code to use, or
    None when the invocation is fine."""
    if not (getattr(args, "apply", False) and not getattr(args, "uninstall", False)):
        return None
    msg = (
        "setup-claude-code: --apply only means something with --uninstall. "
        "Install has no dry-run and always writes; nothing was done. "
        "Drop --apply to install, or add --uninstall to remove."
    )
    if output_format == "json":
        print(json.dumps({"ok": False, "error": "apply_without_uninstall", "message": msg}))
    else:
        print(msg, file=sys.stderr)
    return 2


def _setup_guards_and_dispatch(args, output_format):
    """The refusals every setup run gets, in both scopes, then the uninstall and project-scope paths. An exit code when the
    run is handled here, None to continue with the user-scope install. The guards come first: --scope project once returned
    before them, so a refused harness or a stray --apply still wrote settings (1.14.23 sweep)."""
    project_scope = getattr(args, "scope", "user") == "project"
    refused = _refuse_apply_without_uninstall(args, output_format)
    if refused is not None:
        return refused
    if getattr(args, "uninstall", False):
        return _handle_project_scope(args) if project_scope else _handle_uninstall(bool(getattr(args, "apply", False)))
    harness = resolve_harness(args)
    if harness not in SUPPORTED_HARNESSES:
        return _refuse_unsupported_harness(harness, output_format)
    return _handle_project_scope(args) if project_scope else None


def handle_setup_claude_code_command(args):
    """Handle the setup command (harness integration)."""
    try:
        output_format = getattr(args, "output", "human")
        handled = _setup_guards_and_dispatch(args, output_format)
        if handled is not None:
            return handled
        force = getattr(args, "force", False)
        skip_claude_md = getattr(args, "skip_claude_md", False)
        skip_credentials = getattr(args, "skip_credentials", False)

        # Find bundled plugins
        source_dir = _get_plugin_source_dir()
        if not source_dir:
            if output_format == "json":
                print(
                    json.dumps(
                        {
                            "ok": False,
                            "error": "Could not find bundled plugin files",
                            "hint": "Run from a valid Empirica installation or dev environment",
                        },
                        indent=2,
                    )
                )
            else:
                print("❌ Error: Could not find bundled plugin files")
                print("   Run from a valid Empirica installation or dev environment")
            return 1

        if output_format != "json":
            print("🧠 Setting up Claude Code integration...")
            print(f"   Source: {source_dir}\n")

        python_cmd = _hook_interpreter()
        if output_format != "json":
            print(f"   Using Python: {python_cmd}")

        # Stage 1: Create directories
        _home, claude_dir, plugins_dir, plugin_dir, marketplace_dir, _empirica_dir = _setup_directories(output_format)

        # Stage 2: Install plugin files
        install_report = _install_plugin_files(source_dir, plugin_dir, output_format)
        # drives drift-sync / session-init auto-heal
        _write_plugin_version_stamp(plugin_dir, ai_id=getattr(args, "ai_id", None))

        # Stage 3: Install CLAUDE.md
        if not skip_claude_md:
            _install_claude_md(plugin_dir, claude_dir, output_format)

        # Stage 4: Configure settings.json
        settings_file = claude_dir / "settings.json"
        settings = _ensure_json_file(settings_file, {})
        plugin_key = f"{PLUGIN_NAME}@local"
        _configure_settings(settings, settings_file, plugin_dir, python_cmd, force, output_format, plugin_key)

        # Stage 5: Marketplace registration
        _register_marketplace(marketplace_dir, plugins_dir, claude_dir, plugin_dir, plugin_key, output_format)

        # Stage 6.5: Credentials check + wizard. Fresh installs hit listener-
        # exit-code-2 the moment they toggle Events because no ntfy creds were
        # set (David, 2026-05-17). Run a state check; if interactive + missing,
        # prompt for the gap. Always reflect the result in the summary.
        creds_state = _check_credentials_state()
        if not skip_credentials:
            creds_state = _run_credentials_wizard(creds_state, output_format)

        # Stage 6.6: Tenant metadata resolution (cortex Phase 1 mesh — prop_jc5f4h5).
        # Fetch org_id/tenant_slug/mesh_id_prefix from /v1/users/me and merge
        # into .empirica/project.yaml so per-AI session bootstraps can compose
        # the three ai_id forms (short/tenant/mesh) without a cortex round-trip
        # every time. Flags --org-id / --tenant-slug / --mesh-id-prefix
        # override the REST fetch field-by-field.
        tenant_metadata = _resolve_and_persist_tenant_metadata(args, output_format)

        # Stage 6.7: Persistent listener service install (prop_flrtxxn32japbazq).
        # Auto-detected systemd-user (Linux) / launchd (macOS) install of
        # `empirica loop listen --instance <ai_id>` as a system-level service.
        # Without this, wake events queue in cortex+ntfy until a Claude
        # session opens — pull-when-session-starts. With it, the listener
        # stays alive and pushes wake events in real time.
        skip_listener_service = getattr(args, "skip_listener_service", False)
        listener_service_result = _install_listener_service(
            args,
            output_format,
            skip=skip_listener_service,
        )

        _register_practitioner_with_cortex(output_format)  # Stage 6.75 (goal efb6e20e)

        # Stage 6.8: Legacy project_id → UUID migration (--force only).
        # 1.12 kills slug-as-id; on the --force upgrade ritual, opportunistically
        # migrate the CWD project's identity to a single canonical UUID and
        # re-key its local history. Non-fatal.
        identity_migration_result = _migrate_legacy_project_identity(force, output_format)

        # Stage 6.9: Restart the serve daemon so a code update actually lands
        # (--force only — this is the post-release upgrade ritual). A long-running
        # editable serve daemon keeps serving its start-time code: editable installs
        # skip drift-self-exit by design (the 1849-restart flap fix), so nothing
        # bounces it automatically. This does — but ONLY where the service is
        # installed + active; it is a safe no-op for an unsupervised daemon, no
        # service, or a non-force run.
        serve_restarted = False
        if force:
            from empirica.core.loop_scheduler.persistent_serve import (
                restart_serve_service_if_running,
            )

            serve_restarted = restart_serve_service_if_running()

        # Stage 6.10: Take out the EPISTEMIC FOCUS block POSTFLIGHT used to write into each project's MEMORY.md (goal
        # ea3335ec). Claude Code owns that file now; every other line in it is kept. Idempotent: 0 after the first run.
        try:
            from empirica.core.memory_manager import strip_legacy_focus_blocks

            memory_blocks_removed: int | None = strip_legacy_focus_blocks(claude_dir / "projects")
        except Exception as e:
            logger.warning(f"setup: could not clean MEMORY.md files: {e}")
            memory_blocks_removed = None
        if output_format != "json" and memory_blocks_removed:
            print(f"   Removed the old EPISTEMIC FOCUS block from {memory_blocks_removed} MEMORY.md file(s)")

        # Stage 7: Output
        if output_format == "json":
            return {
                "ok": True,
                "plugin_dir": str(plugin_dir),
                "claude_md": str(claude_dir / "CLAUDE.md") if not skip_claude_md else None,
                "settings_file": str(settings_file),
                "credentials": {
                    "cortex_ok": creds_state["cortex_ok"],
                    "ntfy_ok": creds_state["ntfy_ok"],
                    "issues": creds_state["issues"],
                },
                # Always present, even when empty: `"backed_up": []` is a
                # statement that nothing was overwritten, which is a different
                # fact from the key being absent — and only one of the two is
                # checkable by the script reading this.
                "plugin_files": install_report,
                "tenant_metadata": tenant_metadata,
                "listener_service": listener_service_result,
                "serve_restarted": serve_restarted,
                "identity_migration": identity_migration_result,
                "memory_blocks_removed": memory_blocks_removed,  # None: the cleanup could not run
                "hooks_configured": [
                    "PreToolUse (Sentinel)",
                    "PreCompact",
                    "SessionStart",
                    "SessionEnd",
                    "SubagentStart",
                    "SubagentStop",
                    "UserPromptSubmit",
                ],
                "message": "Claude Code integration configured successfully",
            }
        else:
            _print_human_summary(plugin_dir, settings_file, skip_claude_md, claude_dir)
            _print_credentials_summary(creds_state)

        return None

    except Exception as e:
        if getattr(args, "output", "human") == "json":
            print(json.dumps({"ok": False, "error": str(e)}, indent=2))
        else:
            from ..cli_utils import handle_cli_error

            handle_cli_error(e, "Setup Claude Code", getattr(args, "verbose", False))
        return 1
