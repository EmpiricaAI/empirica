"""
Empirica Doctor - install + mesh-participation health check.

Sibling to `diagnose` (which is Claude Code-centric). `doctor` checks the
state of an Empirica install regardless of frontend — install presence,
project state, cortex connectivity, ntfy mesh, listener arming, MCP
config. Designed to be the single command an operator runs on a peer
machine to audit its install + mesh participation surface (closes
prop_vnsvs6th6bc5lhprbhylvdxwmi from cortex AI, 2026-05-18).

Output modes:
  --output json     (default) — machine-readable
  --output human    colored text with fix hints

Exit codes:
  0 — all checks passed (or only WARN)
  1 — one or more FAIL checks
  2 — one or more WARN checks (no FAIL) — only when `--strict-warn`
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

PASS = "PASS"  # noqa: S105
FAIL = "FAIL"
WARN = "WARN"
SKIP = "SKIP"


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""
    hint: str = ""
    data: dict[str, Any] = field(default_factory=dict)


# ─── Helpers ────────────────────────────────────────────────────────────


def _service_unavailable_reason() -> str:
    from empirica.core.loop_scheduler.persistent_listener import service_unavailable_reason

    return service_unavailable_reason()


def _which(cmd: str, path: str | None = None) -> str | None:
    """`shutil.which`, optionally against an explicit PATH rather than ours.

    The `path` argument matters for MCP entries that pin their own `env.PATH`:
    resolving such a command against doctor's PATH answers a different question
    than the one being asked.
    """
    return shutil.which(cmd, path=path) if path else shutil.which(cmd)


def _run(args: list[str], timeout: float = 5.0, cwd: str | None = None) -> tuple[int, str, str]:
    """Run a command and capture it.

    ``cwd`` matters for interpreter probes: python puts the working directory
    first on ``sys.path`` for ``-c``, so an ``import empirica`` run from a
    checkout root resolves the CHECKOUT rather than the environment being
    measured. Pass ``cwd="/"`` for anything asking "what does THIS env have".
    """
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False, cwd=cwd)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as e:
        return -1, "", str(e)


def _http_get(url: str, headers: dict | None = None, timeout: float = 5.0) -> tuple[int, str]:
    """GET helper using stdlib urllib. Returns (status_code, body) or (-1, error_str)."""
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:
            body = ""
        return e.code, body
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return -1, str(e)


# ─── Install presence ──────────────────────────────────────────────────


def check_engagement_registry_drift() -> Check:
    """Engagement dual-write drift — both orphan classes (prop_rif7asmh).

    An engagement needs an entity_registry row (what surfaces render) AND an
    engagements sidecar row (where dates/warmth/stage live). Nothing used to
    link the writes, and each entry point dropped a different half: one fleet
    box measured 82 registry-only (visible, dateless) + 12 sidecar-only
    (invisible). The write paths are fixed to be atomic; this check makes any
    REMAINING or future drift loudly visible instead of silently rendering
    wrong. WARN, not FAIL — pre-fix orphans are repairable, not fatal.
    """
    try:
        from empirica.data.repositories.workspace_db import WorkspaceDBRepository

        with WorkspaceDBRepository.open() as repo:
            # Shape FIRST. On a legacy-shaped table the drift query below throws
            # an opaque OperationalError, which reports a symptom and hides the
            # cause; and drift numbers are meaningless on a table nothing can
            # write to anyway.
            blockers = repo.engagement_schema_blockers()
            if blockers:
                cols = ", ".join(f"{b['column']} ({b['type']})" for b in blockers)
                return Check(
                    "Engagement registry drift",
                    FAIL,
                    f"engagements table is legacy-shaped — every insert is rejected: {cols}",
                    "This box's workspace.db was seeded from the retired CRM tables rather than "
                    "created fresh, so `engagements` carries NOT NULL columns no current code "
                    "path supplies. The additive self-heal cannot fix it (sqlite ALTER cannot "
                    "drop a NOT NULL, and rebuilding the table would rewrite real engagement "
                    "history — that needs explicit, backed-up, opt-in repair, not a silent "
                    "migration on open). Until then engagement creation fails on this box only. "
                    "Note the negative: `~/.empirica/crm/crm.db` existing does NOT mean you are "
                    "affected — clean boxes have it too. This check is the detector.",
                    data={"blocking_columns": blockers},
                )
            drift = repo.engagement_registry_drift()
    except Exception as e:
        return Check(
            "Engagement registry drift",
            WARN,
            "",
            f"could not read workspace db: {type(e).__name__}: {e}",
        )
    reg_only, side_only = drift["registry_only"], drift["sidecar_only"]
    if not reg_only and not side_only:
        return Check("Engagement registry drift", PASS, "registry and sidecar in sync")
    parts = []
    if reg_only:
        parts.append(f"{len(reg_only)} registry-only (render everywhere, no date fields)")
    if side_only:
        parts.append(f"{len(side_only)} sidecar-only (invisible on every surface)")
    return Check(
        "Engagement registry drift",
        WARN,
        "; ".join(parts),
        "registry-only need a sidecar row (create_engagement now writes both); "
        "sidecar-only need registration (re-run creation, or upsert_entity for each id)",
        data={"registry_only": reg_only[:20], "sidecar_only": side_only[:20]},
    )


def check_orphaned_presence() -> Check:
    """Live practitioners whose practice has no running listener.

    Since the heartbeat emitter became practice-scoped, each listener forwards
    only its OWN practice's presence records. A practice with live sessions and no
    running listener therefore goes dark on the mesh — previously any listener
    would have carried it. Zero-impact when every live practice has a listener,
    which is the normal state; this exists because "normal" here is circumstance,
    not construction.

    Also catches label drift between the two vocabularies: a record written as
    `workspace` while its listener runs as `empirica-workspace` is orphaned just as
    effectively as a missing listener.
    """
    try:
        from empirica.core.practitioner_presence import list_presence

        live = list_presence(include_stale=False)
    except Exception as e:
        return Check("Presence coverage", WARN, "", f"could not read presence store: {type(e).__name__}: {e}")

    if not live:
        return Check("Presence coverage", PASS, "no live agents")

    rc, out, _ = _run(["systemctl", "--user", "list-units", "--type=service", "--no-pager"], timeout=6.0)
    # The WSLg fallback runs listeners as system units (1.20), and the system scope lists without root: read both.
    rc_sys, out_sys, _ = _run(["systemctl", "list-units", "--type=service", "--no-pager"], timeout=6.0)
    if rc == 0 and rc_sys == 0:
        out = f"{out}\n{out_sys}"
    elif rc != 0 and rc_sys == 0 and "empirica-listener-" in out_sys:
        # Only the fallback's units are readable: count them. A system scope with no listener in it says nothing about
        # user units we could not read, so that case stays SKIP rather than reporting every practice as uncovered.
        out, rc = out_sys, 0
    if rc != 0:
        # The comparison was not made, so it did not pass. SKIP is the honest
        # verdict for a box without user systemd (macOS, containers): folding
        # "not checked" into the pass count is how an exemption reports clean
        # forever, and this one would do so on exactly the boxes where a
        # listener is most likely to be missing.
        return Check(
            "Presence coverage",
            SKIP,
            f"{len(live)} live agent(s) — listener units not enumerable here (systemctl --user rc={rc}), coverage NOT checked",
            data={"live": len(live)},
        )
    listeners = {
        ln.split("empirica-listener-", 1)[1].split(".service", 1)[0]
        for ln in out.splitlines()
        if "empirica-listener-" in ln and ".service" in ln
    }
    orphans: dict[str, int] = {}
    for rec in live:
        practice = (rec.get("practice_ai_id") or "").strip() or "<unlabelled>"
        if practice not in listeners:
            orphans[practice] = orphans.get(practice, 0) + 1
    if not orphans:
        return Check("Presence coverage", PASS, f"{len(live)} live agent(s), all covered")
    detail = ", ".join(f"{k}={v}" for k, v in sorted(orphans.items()))
    return Check(
        "Presence coverage",
        WARN,
        f"{sum(orphans.values())} of {len(live)} live record(s) have no listener: {detail}",
        "start the practice's listener, or reconcile the practice_ai_id label with its listener name",
        data={"orphans": orphans, "listeners": sorted(listeners)},
    )


def check_notify_dispatcher() -> Check:
    """Did a notification backend fail recently, or keep falling back?

    The cockpit has bannered this since the dispatcher shipped — and only the
    cockpit. The judgement lived in the view module, so nothing that runs
    without a screen could ask it, and a notify backend dying at 03:00 was
    visible to whoever next opened the TUI. Same window, same readers as the
    banner (`empirica.core.notify.audit`), reported where health is reported.

    SKIP when there is no audit yet (nothing emitted, nothing to judge); WARN
    when the audit exists but cannot be read — an unreadable log must not read
    as "no failures".
    """
    name = "Notify dispatcher"
    try:
        from empirica.core.notify.audit import (
            AUDIT_PATH,
            FAILURE_WINDOW_SECONDS,
            emit_count,
            failure_within_window,
            fell_back_count,
            last_failure,
        )
    except Exception as e:
        return Check(name, WARN, "", f"notify audit module unavailable: {type(e).__name__}: {e}")

    try:
        from empirica.core.notify.config import load_config

        load_error = load_config().load_error
    except Exception as e:
        load_error = f"notify config could not be loaded: {type(e).__name__}: {e}"
    if load_error:  # every emission goes to stdout, which never fails, so the checks below would all read clean
        return Check(name, WARN, load_error, "fix ~/.empirica/notify.yaml (YAML syntax), then empirica notify test")
    if not AUDIT_PATH.exists():
        return Check(name, SKIP, f"no dispatcher audit at {AUDIT_PATH} — nothing emitted yet, nothing to judge")
    try:
        with open(AUDIT_PATH, encoding="utf-8"):
            pass
    except OSError as e:
        return Check(name, WARN, f"audit exists but cannot be read: {e}", "fix permissions on the audit file")

    from datetime import datetime, timezone

    now = datetime.now(tz=timezone.utc)
    recent_failure = failure_within_window(last_failure(), now, FAILURE_WINDOW_SECONDS)
    fell_back = fell_back_count(window_hours=24.0)
    emitted = emit_count(window_hours=24.0)
    data = {
        "emit_count_24h": emitted,
        "fell_back_count_24h": fell_back,
        "recent_failure": recent_failure,
        "window_seconds": FAILURE_WINDOW_SECONDS,
    }
    if recent_failure:
        backend = recent_failure.get("resolved_backend") or "?"
        err = str(recent_failure.get("detail") or "")[:120]
        return Check(
            name,
            WARN,
            f"backend {backend} failed {recent_failure.get('age_seconds')}s ago: {err}",
            "empirica notify test <backend>; check the backend's credentials/network",
            data=data,
        )
    if fell_back:
        return Check(
            name,
            WARN,
            f"{fell_back} of {emitted} emission(s) in 24h fell back to another backend — the default is not delivering",
            "empirica notify test <default backend>",
            data=data,
        )
    return Check(
        name, PASS, f"{emitted} emission(s) in 24h, no failures in the last {FAILURE_WINDOW_SECONDS // 60}m", data=data
    )


def check_python() -> Check:
    from empirica.core.python_floor import MIN_PYTHON, MIN_PYTHON_TEXT

    v = sys.version_info
    if v[:3] >= MIN_PYTHON:
        return Check("Python version", PASS, f"{v.major}.{v.minor}.{v.micro}")
    return Check(
        "Python version", FAIL, f"{v.major}.{v.minor}.{v.micro}", f"Empirica requires Python {MIN_PYTHON_TEXT}+"
    )


def check_empirica_cli() -> Check:
    path = _which("empirica")
    if not path:
        return Check("empirica CLI on PATH", FAIL, "", "pip install --user empirica  (then restart shell)")
    rc, out, _ = _run(["empirica", "--version"])
    version = out if rc == 0 else "unknown"
    return Check("empirica CLI on PATH", PASS, f"{path} ({version})", data={"path": path, "version": version})


def _cli_package_dir() -> Path | None:
    """Where the `empirica` on PATH actually loads its package from, or None.

    Asks the CLI, deliberately, and NOT this process's own ``empirica.__file__``.
    An interpreter invoked from inside a checkout puts the cwd on ``sys.path``, so
    ``import empirica`` resolves to the checkout while the console script — whose
    ``sys.path[0]`` is its own script dir — loads the installed copy. Two people hit
    exactly that trap on the same day, one of them me, an hour after reading the
    other's warning about it.
    """
    rc, out, _ = _run(["empirica", "--version"], timeout=15.0)
    if rc != 0:
        return None
    for line in out.splitlines():
        if line.startswith("Install:"):
            return Path(line.split(":", 1)[1].strip())
    return None


def _is_checkout(d: Path) -> bool:
    """Is `d` an empirica source checkout?

    By CONTENT — a ``pyproject.toml`` naming this project beside an ``empirica/``
    package — not by directory name, which any clone, backup or docs folder shadows.
    """
    pyproject = d / "pyproject.toml"
    try:
        if not (d / "empirica" / "__init__.py").is_file() or not pyproject.is_file():
            return False
    except OSError:  # another account's directory (/home/empirica on a shared server): not a checkout, not a crash
        return False
    try:
        head = pyproject.read_text()[:2000]
    except OSError:
        return False
    return 'name = "empirica"' in head or "name = 'empirica'" in head


def _find_checkout(start: Path | None = None) -> Path | None:
    """An empirica checkout on this box, or None. **Not cwd-only.**

    The first version walked up from cwd and nothing else, which made the answer a
    property of where you were standing rather than of the install — so a developer
    running `doctor` from any other repo was told PASS while the skew was live. Every
    practitioner not sitting in core's tree, which is most of the fleet, got the
    reassuring answer.

    So: cwd's ancestors first (cheapest, and the most likely intent), then the
    daemon's project registry, which is a cwd-independent list of real paths on this
    machine. Registry entries can be stale; a path that no longer looks like a
    checkout is simply skipped.
    """
    here = (start or Path.cwd()).resolve()
    for d in (here, *here.parents):
        if _is_checkout(d):
            return d

    registry = Path.home() / ".empirica" / "registry.yaml"
    if not registry.is_file():
        return None
    try:
        import yaml

        entries = (yaml.safe_load(registry.read_text()) or {}).get("projects") or []
    except Exception:
        return None
    for entry in entries:
        path = (entry or {}).get("path")
        if path and _is_checkout(Path(path)):
            return Path(path)
    return None


def check_cli_matches_checkout(cwd: Path | None = None) -> Check:
    """Is the `empirica` you would run the code you are standing in?

    **The version cannot answer this**, which is the whole point. A pipx copy and a
    working tree both report the same number while the code differs by any number of
    unreleased commits, so `--version` matching is not evidence and never was. This
    practice has recorded the same defect three times; twice the remediation was
    "reinstall", which is a fix for an instance and not for a class.

    The cost is not a stale binary — it is a **misattributed test result**. A peer ran
    a shipped fix against a copy predating it, got pre-fix behaviour, and was one
    message from reporting the fix broken. Absent this check that report is
    indistinguishable from a real regression, and the fix is what gets re-opened.

    WARN, never FAIL: running a released copy while sitting in a checkout is a normal
    thing to do on purpose. What is not normal is not knowing.

    And it never returns PASS for a comparison it did not make. Folding *not checked*
    into *passed* is how an exemption reports clean forever — SKIP is the honest verdict
    and doctor already uses it elsewhere in the same output.
    """
    pkg = _cli_package_dir()
    checkout = _find_checkout(cwd)

    if pkg is None:
        detail = f"could not resolve what `empirica` loads{f' (checkout at {checkout})' if checkout else ''}"
        return Check("CLI matches checkout", WARN, detail)

    if checkout is None:
        # No checkout anywhere on this box — a released copy is CORRECT here, but the
        # comparison was not performed, so say that rather than claiming agreement.
        return Check(
            "CLI matches checkout",
            SKIP,
            f"`empirica` loads {pkg} — no empirica checkout found on this box, nothing to compare against",
            data={"cli_package_dir": str(pkg), "checkout": None},
        )

    data = {"checkout": str(checkout), "cli_package_dir": str(pkg)}
    if pkg.resolve() == checkout.resolve():
        return Check("CLI matches checkout", PASS, f"editable — `empirica` runs {checkout}", data=data)

    # Report BOTH versions, because the reassuring half of the old message —
    # "same version number either way" — is not reliably true, and its failure
    # mode points the wrong way. Measured 2026-09-09 across two seats: the
    # installed copy read 1.13.41 while the checkout's metadata read 1.13.40, so
    # the STALE code carried the HIGHER number. Anyone reconciling the two by
    # version string concludes the installed copy is ahead, which is backwards,
    # and a release bump alone reproduces it on every developer box at once.
    installed_v, checkout_v = _cli_version(), _checkout_version(checkout)
    data.update({"cli_version": installed_v, "checkout_version": checkout_v})
    if installed_v and checkout_v and installed_v != checkout_v:
        version_note = (
            f" — versions DIFFER (installed {installed_v}, checkout {checkout_v}); "
            "do not reconcile these by version string, the installed copy can read HIGHER while being older"
        )
    else:
        version_note = " — same version number either way"

    return Check(
        "CLI matches checkout",
        WARN,
        f"`empirica` loads {pkg}, NOT the checkout at {checkout}{version_note}",
        f"pipx install --force --editable {checkout}   (or run `python -m empirica.cli.cli_core` "
        "to exercise the tree). Until then a test of uncommitted or unreleased work is testing the "
        "installed copy, and a passing or failing result says nothing about your code.",
        data=data,
    )


def _cli_version() -> str | None:
    """The version the `empirica` on PATH reports — the INSTALLED copy's."""
    rc, out, _ = _run(["empirica", "--version"], timeout=15.0)
    if rc != 0:
        return None
    first = out.strip().splitlines()[0] if out.strip() else ""
    parts = first.split()
    return parts[1] if len(parts) > 1 and parts[0] == "empirica" else None


def _checkout_version(checkout: Path) -> str | None:
    """The version declared by the CHECKOUT's own metadata.

    Read from the source rather than by importing: importing resolves through
    `sys.path` and would hand back whichever copy this interpreter happens to
    load, which is the confusion the whole check exists to settle.
    """
    init = checkout / "empirica" / "__init__.py"
    try:
        for line in init.read_text().splitlines():
            stripped = line.strip()
            if stripped.startswith("__version__"):
                return stripped.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        return None
    return None


def check_plugin_freshness() -> Check:
    """Is the DEPLOYED Claude Code plugin the same version as the package?

    The deployed plugin is a COPY. `pip install -U` refreshes the package and leaves
    the copy untouched, so a box runs old hooks while every version surface reports
    the new number. The supervisor backoff, the sentinel gate and the arming block all
    live in that copy — a release that fixes them fixes nothing until it is synced.

    **`doctor` is deliberately exempt from the CLI's plugin auto-heal** (it would
    re-enter), which means the one verb a practitioner runs to check install health is
    the one that neither heals this nor, until now, reported it. `diagnose` checks the
    plugin files EXIST — presence only, so a plugin several minor versions behind
    passes. Presence is not freshness.

    Also surfaces `.plugin_autosync_failed`. `cli_core` writes that breadcrumb
    specifically so *"doctor/diagnose (and a human) surface this"* — and nothing did.
    A failing self-heal is worse than an absent one: the debounce marker reads
    "checked" while the box keeps running stale hooks.

    Reports, never heals — a diagnostic that repairs what it measures cannot tell you
    what it found.
    """
    plugin_dir = Path.home() / ".claude" / "plugins" / "local" / "empirica"
    if not plugin_dir.exists():
        return Check("Deployed plugin fresh", SKIP, "no Claude Code plugin installed — nothing to compare")

    stamp_file = plugin_dir / ".plugin-version"
    stamp = stamp_file.read_text().strip() if stamp_file.is_file() else None
    try:
        import empirica

        pkg = empirica.__version__
    except Exception:
        pkg = None

    failed = Path.home() / ".empirica" / ".plugin_autosync_failed"
    writer = _plugin_writer(plugin_dir)
    data = {
        "plugin_dir": str(plugin_dir),
        "deployed": stamp,
        "package": pkg,
        "autosync_failed": failed.is_file(),
        "last_writer": writer,
    }
    # The copy is shared by every practice on the box, so a verdict says whose
    # deploy it is; "deployed 1.13.49" alone names no one to ask.
    # `ai_id_source` rides along when the practice was not named outright: an
    # ai_id inferred from where the package sits is a weaker fact than one the
    # operator set, and a line that cannot tell them apart invites both to be
    # read the same way. Records written before 1.14 have no source field.
    # A deploy is performed by an OPERATOR, and on a multi-practice box no
    # practice name is true (mesh-support, prop_zxpwbp7aibcgdbbzk7plmh3n4u). So
    # name the practice only when the record carries one, and otherwise name the
    # operator, rather than printing '?' where a practice is expected and letting
    # absence read as a fact about the writer.
    _w = writer or {}
    _who = _w.get("ai_id") or _w.get("deployed_by") or "?"
    _src = _w.get("ai_id_source")
    # Only `explicit` and `env` are assertions by whoever ran the deploy. `cwd` is
    # where the command happened to run, and on this box 13 of 41 project.yaml
    # paths are worktrees resolving to a parent practice (cortex measured it).
    # Excluding `cwd` made this branch unreachable, so a derived name and an
    # asserted one printed identically — the distinction the field exists for.
    _via = f" via {_src}" if _w.get("ai_id") and _src and _src not in ("env", "explicit") else ""
    by = f" (written by {_who}{_via} at {str(_w.get('written_at') or '?')[:16]})" if writer else ""

    if failed.is_file():
        return Check(
            "Deployed plugin fresh",
            WARN,
            f"auto-sync FAILED: {failed.read_text().strip()[:180]}",
            "empirica plugin-sync   — the self-heal errored, so the box is still on the old hooks "
            "while the debounce marker reads 'checked'",
            data=data,
        )

    if pkg is None:
        return Check(
            "Deployed plugin fresh", WARN, f"deployed {stamp or 'unstamped'}; package version unreadable", data=data
        )

    if stamp is None:
        return Check(
            "Deployed plugin fresh",
            WARN,
            f"deployed plugin carries NO version stamp (package {pkg}) — predates stamping, so it is old",
            "empirica plugin-sync",
            data=data,
        )

    if stamp != pkg:
        return Check(
            "Deployed plugin fresh",
            WARN,
            f"deployed {stamp}{by}, package {pkg} — hooks, sentinel gate and arming block are the OLD copy",
            "empirica plugin-sync   (or `empirica setup-claude-code --force`) — upgrading the package "
            "does not refresh the deployed copy",
            data=data,
        )

    return Check("Deployed plugin fresh", PASS, f"deployed {stamp} == package {pkg}{by}", data=data)


def _plugin_writer(plugin_dir: Path) -> dict | None:
    """The last-writer record setup-claude-code leaves in the shared plugin copy."""
    import json as _json

    f = plugin_dir / ".plugin-writer.json"
    if not f.is_file():
        return None
    try:
        data = _json.loads(f.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def check_claude_code_cli() -> Check:
    """`claude` CLI presence (optional — only needed for Claude Code users)."""
    path = _which("claude")
    if not path:
        return Check(
            "Claude Code CLI on PATH",
            WARN,
            "",
            "Install Claude Code from https://docs.claude.com/claude-code  (skip if using another frontend)",
            data={"path": None},
        )
    return Check("Claude Code CLI on PATH", PASS, path, data={"path": path})


def check_sentinel_mode(cwd: Path | None = None) -> Check:
    """The Sentinel mode and out-of-loop budget in force here, and where each came from (goal 543fd1c6). WARN only for a
    setting that was ignored as invalid, so a typo in a config file cannot silently leave the built-in in force."""
    from empirica.core import sentinel_discipline as sd

    here = Path(cwd or Path.cwd())
    code, out, _err = _run(["git", "-C", str(here), "rev-parse", "--show-toplevel"])
    root = (
        Path(out.strip()) if code == 0 and out.strip() else here
    )  # the git root, as `empirica sentinel mode` reads it
    practice = root if (root / ".empirica" / "project.yaml").exists() else None
    eff = sd.effective(practice)
    detail = f"{eff['mode']} ({eff['mode_source']}); max-act-without-gate {eff['budget']} ({eff['budget_source']})"
    data = {k: eff[k] for k in ("mode", "mode_source", "budget", "budget_source", "ignored")}
    if eff["ignored"]:
        return Check("Sentinel mode", WARN, detail, "ignored: " + "; ".join(eff["ignored"]), data=data)
    return Check("Sentinel mode", PASS, detail, data=data)


def check_visibility_notes(cwd: Path | None = None) -> Check:
    """A visibility rebuild that never finished (goal 38510fdd, third review): the rows it added have unknown tags and are
    left out of every visibility export until a rebuild finishes. WARN with the command that clears it."""
    from empirica.core.canonical.empirica_git.graph_note_export import visibility_health, visibility_notes_enabled

    here = Path(cwd or Path.cwd())
    code, out, _err = _run(["git", "-C", str(here), "rev-parse", "--show-toplevel"])
    root = Path(out.strip()) if code == 0 and out.strip() else here
    health = visibility_health(str(root))
    if not visibility_notes_enabled():  # an old marker matters only to an opted-in export (1.17.18 fourth pass)
        # Said anyway: the opt-in is read per process, and a hook may have it while this shell does not (fifth pass).
        leftover = (
            "; a rebuild marker is present, which matters to any process that has them on"
            if health["rebuild_pending"]
            else ""
        )
        return Check(
            "Visibility notes",
            SKIP,
            f"off in this shell (EMPIRICA_VISIBILITY_NOTES=0; unset it to turn them back on){leftover}",
            data=health,
        )
    if health["rebuild_pending"]:
        age = health["rebuild_marker_age_s"]
        when = f"{age / 3600:.1f} h ago" if age is not None else "at an unknown time"
        return Check(
            "Visibility notes",
            WARN,
            f"a rebuild started {when} and did not finish; the rows it added are left out of visibility exports until one does",
            _rebuild_command(root),
            data=health,
        )
    return _visibility_agreement_check(root, health)


def _rebuild_command(root: Path) -> str:
    """The rebuild that works here: sync-pull refuses without a remote."""
    return "empirica sync-pull --rebuild" if _run(["git", "-C", str(root), "remote"])[1].strip() else "empirica rebuild"


def _damaged_notes_hint(root: Path) -> str:
    """What brings a damaged note back. A plain fetch does not: git believes it already has the object."""
    remote = (_run(["git", "-C", str(root), "remote"])[1].split() or [""])[0]
    if not remote:
        return "git fsck names the damaged objects; with no remote there is no copy to fetch"
    return (
        "git fsck names the damaged objects. Move a corrupt file out of .git/objects, then "
        f"git fetch --refetch {remote} 'refs/notes/*:refs/notes/*' brings the objects back"
    )


def _visibility_agreement_check(root: Path, health: dict) -> Check:
    """Every tag in the store against its notes (goal 98f65db8). It passed on the marker alone before, whatever the tags said."""
    import sqlite3

    from empirica.core.canonical.empirica_git.graph_note_export import visibility_agreement

    writers = f"writers {', '.join(health['writers']) or 'none yet'}"
    store = root / ".empirica" / "sessions" / "sessions.db"
    if not store.exists():
        return Check("Visibility notes", PASS, f"{writers}; no store here to compare", data=health)
    try:
        conn = sqlite3.connect(f"file:{store}?mode=ro", uri=True, timeout=5)
        try:
            found = visibility_agreement(conn, str(root))
        finally:
            conn.close()
    except Exception as e:
        return Check(
            "Visibility notes", WARN, f"not compared with the store: {type(e).__name__}: {str(e)[:120]}", data=health
        )
    data = {
        **health,
        **{k: v for k, v in found.items() if k != "differ"},
        "differ": found["differ"][:20],
        "differing": len(found["differ"]),
    }
    if found["differ"]:
        withdrawn = sum(tier != "local" and note == "local" for _id, _table, tier, note in found["differ"])
        opens = [i for i, _table, tier, note in found["differ"] if tier == "local" and note != "local"]
        which = "; ".join(f"{i[:8]} is {tier}, its notes say {note}" for i, _table, tier, note in found["differ"][:3])
        said = f"{len(found['differ'])} artifact(s) do not have the tag their notes say"
        if withdrawn:
            said += f", {withdrawn} of them open here though withdrawn"
        hint = f"{_rebuild_command(root)} sets each to what its notes say"
        if opens:
            hint += (
                f". That would OPEN {len(opens)} that are private only here (the notes your other machines follow say they are "
                "open). To keep them private here, do not run it"
            )
        return Check("Visibility notes", WARN, f"{said}: {which}", hint, data=data)
    if found["unread"]:
        said = f"{found['unread']} note(s) could not be read; the rest agree ({found['agree']:,})"
        return Check(
            "Visibility notes",
            WARN,
            said,
            _damaged_notes_hint(root),
            data=data,
        )
    more = [f"{found['pending']} changed here and written at the next POSTFLIGHT"] if found["pending"] else []
    if found["opened"]:
        more[-1] += f" ({found['opened']} of them shared more openly than the notes say: check that you meant it)"
    if found["unnoted"]:
        more.append(f"{found['unnoted']} open here without a note yet")
    detail = "; ".join([f"{found['agree']:,} artifacts have the tag their notes say", *more, writers])
    return Check("Visibility notes", PASS, detail, data=data)


def check_git_present() -> Check:
    path = _which("git")
    if not path:
        return Check(
            "git on PATH",
            FAIL,
            "",
            "Install git (https://git-scm.com)  — Empirica writes artifacts to refs/notes/empirica_*",
            data={"path": None},
        )
    return Check("git on PATH", PASS, path, data={"path": path})


def check_noetic_tools() -> Check:
    """Tier-1 noetic CLI tools that sharpen agentic recon (recommended, not required).

    These are read-only/inert and are on the Sentinel's noetic allowlist, so when
    present they flow free for a practitioner doing investigation — yq for YAML,
    fd for fast gitignore-aware find, ast-grep for structural (by-syntax) code
    search, rg/jq as the search + JSON workhorses. Absence is a WARN, never a
    failure: empirica works without them.
    """
    # (binaries, human description). fd is `fdfind` on Debian/Ubuntu; ast-grep's
    # short alias `sg` is deliberately NOT probed (it collides with the setgroups
    # command), so only the full `ast-grep` name counts as present.
    # Mirrors the Sentinel's optional noetic allowlist (SAFE_BASH_PREFIXES) so
    # every tool that's allowlisted-ahead-of-install is surfaced here — closing
    # the "told it's available when it isn't" gap. rg/fd/yq/ast-grep are the
    # priority recon set; gron/bat/tokei/scc are the lower-tier extras.
    tools: dict[str, tuple[list[str], str]] = {
        "rg": (["rg"], "ripgrep — fast, gitignore-aware search"),
        "fd": (["fd", "fdfind"], "fast, gitignore-aware file find"),
        "jq": (["jq"], "JSON query"),
        "yq": (["yq"], "YAML query"),
        "ast-grep": (["ast-grep"], "structural / AST-aware code search"),
        "gron": (["gron"], "flatten JSON to greppable paths"),
        "bat": (["bat", "batcat"], "syntax-highlighted file view"),
        "tokei": (["tokei"], "fast LOC / code stats"),
        "scc": (["scc"], "code counter + complexity"),
    }
    present: dict[str, str | None] = {}
    for label, spec in tools.items():
        present[label] = next((p for n in spec[0] if (p := _which(n))), None)
    missing = [t for t, p in present.items() if not p]
    found = {t: p for t, p in present.items() if p}
    if not missing:
        return Check("Noetic tools (Tier 1)", PASS, "all present: " + ", ".join(tools), data={"present": found})
    return Check(
        "Noetic tools (Tier 1)",
        WARN,
        f"{len(found)}/{len(tools)} present; missing: {', '.join(missing)}",
        "Install for sharper agentic recon (rg/fd/jq/yq/ast-grep) — all read-only, "
        "Sentinel-noetic. e.g. `cargo install ripgrep fd-find ast-grep` or your package manager.",
        data={"present": found, "missing": missing},
    )


# ─── Project state ─────────────────────────────────────────────────────


def check_empirica_folder(cwd: Path | None = None) -> Check:
    cwd = cwd or Path.cwd()
    folder = cwd / ".empirica"
    if not folder.exists():
        return Check(
            ".empirica/ folder", WARN, f"not present at {cwd}", "Run `empirica project-init` in a project directory"
        )
    subdirs = [d.name for d in folder.iterdir() if d.is_dir()]
    return Check(
        ".empirica/ folder", PASS, f"{folder} ({len(subdirs)} subdirs)", data={"path": str(folder), "subdirs": subdirs}
    )


def check_project_yaml(cwd: Path | None = None) -> Check:
    """`.empirica/project.yaml` exists, parses, and carries `ai_id`."""
    cwd = cwd or Path.cwd()
    pyaml_path = cwd / ".empirica" / "project.yaml"
    if not pyaml_path.exists():
        return Check(
            "project.yaml present + has ai_id",
            WARN,
            f"not at {pyaml_path}",
            "Run `empirica project-init`",
            data={"path": str(pyaml_path)},
        )
    try:
        import yaml
    except ImportError:
        return Check("project.yaml present + has ai_id", WARN, "PyYAML not installed", "pip install pyyaml")
    try:
        data = yaml.safe_load(pyaml_path.read_text(encoding="utf-8")) or {}
    except Exception as e:
        return Check("project.yaml present + has ai_id", FAIL, f"unparseable: {e}", "Inspect/repair the file manually")
    if isinstance(data, dict):
        from empirica.utils.yaml_cache import with_person_overlay

        data = with_person_overlay(data, pyaml_path.parent)  # this clone's seat in a shared repo (project.local.yaml)
    if not isinstance(data, dict):
        return Check("project.yaml present + has ai_id", FAIL, "not a YAML object", "Inspect/repair the file manually")
    ai_id = data.get("ai_id")
    if not ai_id:
        return Check(
            "project.yaml present + has ai_id",
            WARN,
            f"{pyaml_path} (no ai_id)",
            "Re-run `empirica project-init --force` or edit project.yaml to add ai_id",
            data={"path": str(pyaml_path)},
        )
    check_data = {
        "path": str(pyaml_path),
        "ai_id": ai_id,
        "dir_basename": cwd.name,
        "org_id": data.get("org_id"),
        "tenant_slug": data.get("tenant_slug"),
        "mesh_id_prefix": data.get("mesh_id_prefix"),
    }
    # The convention is ai_id == directory basename. A mismatch is LATENT, not
    # live: nothing breaks until something reads ai_id and acts on it — and the
    # thing that does is `setup-claude-code --force`, which mints a listener
    # unit under whatever the file declares. It looks like a successful upgrade
    # and leaves the practice invisible to every peer addressing the canonical
    # form. Nine dormant projects on one box carried this mismatch when it was
    # first audited, each one armed to mint a broken listener on next setup.
    # WARN, not FAIL: a checkout under a non-canonical directory name (a git
    # worktree, a renamed clone) is legitimate, and there ai_id is the authority.
    if ai_id != cwd.name:
        return Check(
            "project.yaml present + has ai_id",
            WARN,
            f"ai_id={ai_id} but directory is {cwd.name}",
            "Peers address the canonical ai_id, and `setup-claude-code --force` "
            "will mint a listener under it. Reconcile project.yaml's ai_id with "
            "the directory name, or confirm the mismatch is deliberate.",
            data=check_data,
        )
    return Check(
        "project.yaml present + has ai_id",
        PASS,
        f"ai_id={ai_id}",
        data=check_data,
    )


def check_sessions_db(cwd: Path | None = None) -> Check:
    """`.empirica/sessions/sessions.db` is openable + has the sessions table."""
    cwd = cwd or Path.cwd()
    db_path = cwd / ".empirica" / "sessions" / "sessions.db"
    if not db_path.exists():
        return Check(
            "sessions DB accessible",
            WARN,
            f"not at {db_path}",
            "`empirica session-create --ai-id <id>` creates it on first run",
            data={"path": str(db_path)},
        )
    try:
        with sqlite3.connect(db_path) as conn:
            row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='sessions'").fetchone()
            session_count = 0
            if row:
                cnt = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()
                session_count = cnt[0] if cnt else 0
    except sqlite3.Error as e:
        return Check(
            "sessions DB accessible",
            FAIL,
            f"sqlite error: {e}",
            "DB may be corrupt — back up and recreate via `empirica session-create`",
            data={"path": str(db_path)},
        )
    if not row:
        return Check(
            "sessions DB accessible",
            WARN,
            "no `sessions` table",
            "Run any `empirica session-create` to bootstrap schema",
            data={"path": str(db_path)},
        )
    return Check(
        "sessions DB accessible",
        PASS,
        f"{db_path} ({session_count} sessions)",
        data={"path": str(db_path), "sessions": session_count},
    )


# Tools a main-thread agent must not silently lose: without them the session
# cannot edit files, watch the mesh, or load any deferred tool.
_MAIN_THREAD_TOOLS = ("Edit", "Write", "Monitor", "ToolSearch")


def _agent_frontmatter(path: Path) -> dict:
    import yaml

    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    try:
        fm = yaml.safe_load(text.split("---", 2)[1]) or {}
    except (yaml.YAMLError, IndexError):
        return {}
    return fm if isinstance(fm, dict) else {}


def _plugin_default_agent(root: Path) -> str | None:
    """The agent a plugin makes the MAIN thread: root settings.json wins over plugin.json."""
    for f, pick in (
        (root / "settings.json", lambda d: d.get("agent")),
        (root / ".claude-plugin" / "plugin.json", lambda d: (d.get("settings") or {}).get("agent")),
    ):
        try:
            agent = pick(json.loads(f.read_text(encoding="utf-8")))
        except (OSError, ValueError, AttributeError):
            continue
        if agent:
            return str(agent)
    return None


def _read_enabled_plugins(settings_file: Path) -> dict:
    try:
        doc = json.loads(settings_file.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}
    enabled = doc.get("enabledPlugins") if isinstance(doc, dict) else None
    return enabled if isinstance(enabled, dict) else {}


def _enabled_plugin_roots(
    claude_dir: Path, project_dir: Path | None = None
) -> tuple[list[tuple[str, Path]], list[str]]:
    """``(roots, missing)``: ``(key, root)`` for every plugin Claude Code will load, and the keys
    that are enabled but whose files are not on disk (counted, never read as clean).

    Installed plugins that ``enabledPlugins`` switches on, and synced ones unless switched off.
    ``enabledPlugins`` merges user, project and project-local settings, later ones winning, so a
    plugin enabled only for one project is seen when that project is ``project_dir``.
    """
    plugins_dir = claude_dir / "plugins"
    enabled = _read_enabled_plugins(claude_dir / "settings.json")
    if project_dir is not None:
        for name in ("settings.json", "settings.local.json"):
            enabled = {**enabled, **_read_enabled_plugins(project_dir / ".claude" / name)}
    try:
        installed = json.loads((plugins_dir / "installed_plugins.json").read_text(encoding="utf-8")).get("plugins", {})
    except (OSError, ValueError, AttributeError):
        installed = {}
    roots: list[tuple[str, Path]] = []
    missing: list[str] = []
    for key, entries in installed.items():
        first = (
            next((e for e in entries if isinstance(e, dict) and e.get("installPath")), None)
            if isinstance(entries, list)
            else None
        )
        if enabled.get(key) is True and first:
            root = Path(first["installPath"])
            if root.is_dir():
                roots.append((key, root))
            else:
                missing.append(key)
    for manifest in sorted((plugins_dir / "synced").glob("*/*/.claude-plugin/plugin.json")):
        root = manifest.parent.parent
        if enabled.get(f"{root.name}@synced") is not False:  # synced plugins load unless switched off
            roots.append((f"{root.name}@synced", root))
    return roots, missing


def _agent_tool_loss(root: Path, agent: str) -> dict | None:
    """What a plugin's main-thread agent removes, or None when it removes nothing."""
    cands = [root / "agents" / f"{agent}.md", *sorted((root / "agents").glob("**/*.md"))]
    fm = next((f for f in (_agent_frontmatter(c) for c in cands if c.is_file()) if f.get("name") == agent), {})
    if not fm:
        return {"agent": agent, "problem": "agent file not found or unreadable", "lost": []}
    tools = fm.get("tools")
    if isinstance(tools, str):
        tools = [t.strip() for t in tools.split(",") if t.strip()]
    denied = fm.get("disallowedTools")
    if isinstance(denied, str):
        denied = [t.strip() for t in denied.split(",") if t.strip()]
    lost = [
        t
        for t in _MAIN_THREAD_TOOLS
        if (isinstance(tools, list) and t not in tools) or (isinstance(denied, list) and t in denied)
    ]
    return {"agent": agent, "model": fm.get("model"), "lost": lost} if lost else None


def check_plugin_main_thread_agent(home: Path | None = None, project_dir: Path | None = None) -> Check:
    """An enabled plugin whose default agent takes tools away from the main session.

    A plugin's ``settings.json`` ``{"agent": ...}`` makes that agent the main-thread
    agent while the plugin is enabled, with the agent's own ``model`` and ``tools``
    allowlist. Plugins synced from a claude.ai account load by default, so one
    uploaded for Cowork took over every Claude Code session on restart: no Monitor,
    Edit, Write or ToolSearch, and Sonnet instead of Opus, with no warning
    (2026-09-29; a headless session listed 5 tools with it, 561 without).
    """
    name = "No plugin strips the main session's tools"
    claude_dir = (home or Path.home()) / ".claude"
    if not (claude_dir / "plugins").is_dir():
        return Check(name, SKIP, f"no plugins directory at {claude_dir / 'plugins'}")
    # A real run also reads the current project's settings; an injected home must not reach for the
    # machine's working directory.
    if project_dir is None and home is None:
        project_dir = Path.cwd()
    roots, missing = _enabled_plugin_roots(claude_dir, project_dir)
    bad: list[dict] = []
    with_agent = 0
    for key, root in roots:
        agent = _plugin_default_agent(root)
        if not agent:
            continue
        with_agent += 1
        loss = _agent_tool_loss(root, agent)
        if loss:
            bad.append({"plugin": key, **loss})
    walked = f"{len(roots)} enabled plugin(s) read, {with_agent} set a default agent"
    if missing:
        walked += f", {len(missing)} enabled but not on disk, so not read ({', '.join(missing[:3])})"
    if not bad:
        return Check(name, PASS, walked)
    detail = "; ".join(
        f"{b['plugin']} makes '{b['agent']}' the main-thread agent"
        + (f", removing {', '.join(b['lost'])}" if b["lost"] else f" ({b['problem']})")
        + (f", model {b['model']}" if b.get("model") else "")
        for b in bad[:4]
    )
    return Check(
        name,
        WARN,
        f"{walked}; {detail}",
        "Disable it for Claude Code: `claude plugin disable <name> --scope user` "
        "(new sessions only; a running one keeps what it loaded), or remove its settings.json agent.",
        {"plugins": bad},
    )


def check_tmux_session_identity() -> Check:
    """A tmux session whose environment hands a practitioner identity to every new pane.

    `new-session -e EMPIRICA_INSTANCE_ID=x` scopes x to the whole session, so a cockpit
    built before the launcher stripped it left `cockpit-a` carrying `empirica`: a claude
    started by hand in a spare shell there ran as `empirica` inside another practice's
    directory (2026-09-29). Identity belongs to a pane; no session should carry one.
    """
    import shutil

    from empirica.core.cockpit.launcher.tmux import _tmux, session_identity

    name = "No tmux session hands out an agent's identity"
    if shutil.which("tmux") is None:
        return Check(name, SKIP, "tmux not installed")
    listing = _tmux("list-sessions", "-F", "#{session_name}")
    if listing.returncode != 0:
        return Check(name, SKIP, "no tmux server running")
    sessions = [line for line in listing.stdout.splitlines() if line.strip()]
    bad = {sess: value for sess in sessions if (value := session_identity(sess)) is not None}
    walked = f"{len(sessions)} tmux session(s) read"
    if not bad:
        return Check(name, PASS, walked)
    return Check(
        name,
        WARN,
        f"{walked}; {len(bad)} carry EMPIRICA_INSTANCE_ID in the session environment: "
        + ", ".join(f"{k}={v}" for k, v in bad.items())
        + ". Any pane started there without its own id runs as that agent.",
        "Stop the inheritance (touches no process): `tmux set-environment -t <session> -r EMPIRICA_INSTANCE_ID`, "
        "or run `empirica cockpit refresh --profile <name>`, which does it. A claude already started by hand in "
        "such a session keeps the wrong id until it is restarted.",
        {"sessions": bad},
    )


# `claude` is also the executable behind helpers that are not sessions and carry no practice id.
_NON_SESSION_CLAUDE_FLAGS = frozenset({"--chrome-native-host"})


def _claude_processes() -> tuple[list[dict], int]:
    """``(processes, unreadable)`` for every running claude: pid, cwd, EMPIRICA_INSTANCE_ID (or None).

    A process whose environment or cwd cannot be read (another user's, or gone) is counted, not
    dropped: a PASS that skipped unreadable sessions would overstate what was checked.
    """
    import psutil

    found: list[dict] = []
    unreadable = 0
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        cmd = proc.info.get("cmdline") or []
        if proc.info.get("name") != "claude" and not (cmd and Path(cmd[0]).name == "claude"):
            continue
        if _NON_SESSION_CLAUDE_FLAGS.intersection(cmd):
            continue  # a helper the browser extension spawns, not a session
        try:
            found.append(
                {"pid": proc.info["pid"], "cwd": proc.cwd(), "instance_id": proc.environ().get("EMPIRICA_INSTANCE_ID")}
            )
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess, OSError):
            unreadable += 1
    return found, unreadable


def _project_ai_id(cwd: str) -> tuple[Path, str | None] | None:
    """``(project root, ai_id)`` of the nearest .empirica/project.yaml at or above ``cwd``.

    None means NO project file was found. ``(root, None)`` means one was found and yielded no ai_id
    (unreadable, malformed, or the key is absent): a different fact, which the caller must not
    report as "outside a project".
    """
    import yaml

    for d in (Path(cwd), *Path(cwd).parents):
        f = d / ".empirica" / "project.yaml"
        if f.is_file():
            try:
                doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            except (OSError, yaml.YAMLError):
                return d, None
            ai_id = doc.get("ai_id") if isinstance(doc, dict) else None
            return (d, str(ai_id)) if ai_id else (d, None)
    return None


def check_claude_instance_identity(processes: list[dict] | None = None, unreadable: int = 0) -> Check:
    """Each live claude runs as the practice whose directory it sits in.

    A claude's EMPIRICA_INSTANCE_ID picks its instance-keyed files: transaction file, project
    pointer, session, listener state. Two claudes with the same id share all of them, and a
    write from one lands in the other's store (2026-09-29: a claude in empirica-nle ran as
    `empirica`, took over core's transaction file and mapped core's instance to its own
    project). `check_tmux_session_identity` reads tmux session environments and read PASS
    while that was live, because the id sat in a long-lived shell's own environment and a
    restart inside that shell re-inherits it. This reads the processes themselves.
    """
    import re

    from empirica.utils.session_resolver import _is_uuid_format

    name = "Live claude sessions run as their own practice"
    if processes is None:
        try:
            processes, unreadable = _claude_processes()
        except ImportError:
            return Check(name, SKIP, "psutil not installed")
    if not processes and not unreadable:
        return Check(name, SKIP, "no claude process running")

    agree = unbound = skipped = 0
    bad: list[dict] = []
    for p in processes:
        iid = p.get("instance_id")
        if not iid:
            unbound += 1  # falls back to the pane id: a different, milder problem
            continue
        proj = _project_ai_id(p["cwd"])
        # A UUID id is deliberate (ecodex binds its thread id); a claude outside any project has
        # nothing to compare against.
        # UUID shape first: a UUID that starts with a-f is also slot-shaped.
        if proj is None or _is_uuid_format(iid) or not re.fullmatch(r"[a-z][a-z0-9_-]*", iid):
            skipped += 1
            continue
        root, ai_id = proj
        if ai_id is None:
            unreadable += 1  # the project file exists but gives no ai_id to compare against
            continue
        if iid in (ai_id, root.name):
            agree += 1
        else:
            bad.append({"pid": p["pid"], "instance_id": iid, "project": root.name, "ai_id": ai_id})

    walked = (
        f"{len(processes)} claude process(es) read: {agree} agree with their project, {unbound} unbound, "
        f"{skipped} skipped (uuid id or outside a project), {unreadable} unreadable"
    )
    if not bad:
        return Check(name, WARN if unreadable else PASS, walked, data={"agree": agree, "unbound": unbound})
    return Check(
        name,
        WARN,
        f"{walked}; {len(bad)} run under another practice's id: "
        + "; ".join(f"pid {b['pid']} is '{b['instance_id']}' in {b['project']} (ai_id {b['ai_id']})" for b in bad[:4]),
        "Each shares that id's transaction file and project pointer with the practice that owns it, so writes "
        "can land in the wrong store. Restart it from a shell that does not carry the id: `unset "
        "EMPIRICA_INSTANCE_ID`, then `EMPIRICA_INSTANCE_ID=<ai_id> claude --continue`. Restarting inside the same "
        "shell inherits the wrong id again.",
        {"mismatched": bad, "unbound": unbound},
    )


def _claude_session_file(pid: int, claude_dir: Path) -> dict | None:
    """Claude Code's own ``~/.claude/sessions/<pid>.json`` (sessionId, cwd), or None.

    The session id is NOT in a claude process's environment (only its tool subprocesses get
    CLAUDE_CODE_SESSION_ID), so this file is the way from a live pid to the session whose
    ``active_work`` record routes its hooks. The format is Claude Code's, not ours: an absent or
    unrecognised file is reported as not checked, never as agreement.
    """
    try:
        doc = json.loads((claude_dir / "sessions" / f"{pid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or not doc.get("sessionId"):
        return None
    return doc


def _session_id_for_process(proc: dict, claude_dir: Path) -> str | None:
    """The claude session id for a live process, or None when it cannot be established.

    A pid is reused, and a session file left by a dead claude would be read as the new process's. The
    file records its own cwd: when that is not the process's cwd, it is not this process's file.
    """
    doc = _claude_session_file(proc["pid"], claude_dir)
    if not doc or os.path.realpath(str(doc.get("cwd") or "")) != os.path.realpath(proc["cwd"]):
        return None
    return str(doc["sessionId"])


def _empirica_project_root(cwd: str) -> Path | None:
    """The nearest directory at or above ``cwd`` that is a project: it holds ``.empirica/project.yaml``.

    Not merely a ``.empirica`` directory: the home directory has one of its own (so every working
    directory under it was "in" the home), and a repo can carry nested ones (``tests/.empirica``).
    """
    home = Path.home().resolve()
    for d in (Path(cwd), *Path(cwd).parents):
        if d.resolve() == home:
            return None
        if (d / ".empirica" / "project.yaml").is_file():
            return d
    return None


def check_session_routing(processes: list[dict] | None = None, home: Path | None = None, unreadable: int = 0) -> Check:
    """Each live claude's hooks resolve it in the project it runs in.

    Hooks find a session's project through ``~/.empirica/active_work_<claude-session-id>.json``.
    A record that names another practice's project sends every hook for that session into the
    wrong tree, where they adjudicate against whatever transaction is there (empirica-nle,
    2026-09-29: its record named core's project, and its stop hook enforced core's transaction).
    Nothing reported it, and the session could not repair it from inside, because the gate the
    bad record causes refuses the repair. A deliberate `project-switch` into another project
    looks identical, so this says what it found and leaves the judgment to the practitioner.
    """
    name = "Live claude sessions are routed to the project they run in"
    home = home or Path.home()
    if processes is None:
        try:
            found, unreadable = _claude_processes()
        except ImportError:
            return Check(name, SKIP, "psutil not installed")
        processes = [{**p, "session_id": _session_id_for_process(p, home / ".claude")} for p in found]
    if not processes and not unreadable:
        return Check(name, SKIP, "no claude process running")

    agree = unmapped = unrouted = outside = 0
    bad: list[dict] = []
    for p in processes:
        sid = p.get("session_id")
        if not sid:
            unmapped += 1  # no session file for this pid: not checked, and counted as such
            continue
        record = home / ".empirica" / f"active_work_{sid}.json"
        try:
            routed = json.loads(record.read_text(encoding="utf-8")).get("project_path")
        except (OSError, ValueError, AttributeError):
            unrouted += 1  # no record: hooks fall back to other keys, a different and milder case
            continue
        root = _empirica_project_root(p["cwd"])
        if root is None or not routed or not isinstance(routed, str):
            outside += 1
            continue
        if os.path.realpath(routed) == os.path.realpath(root):
            agree += 1
        else:
            bad.append({"pid": p["pid"], "session_id": sid, "runs_in": str(root), "routed_to": str(routed)})

    walked = (
        f"{len(processes)} claude process(es) read: {agree} routed where they run, {unrouted} with no record, "
        f"{unmapped} with no session file, {outside} outside a project, {unreadable} unreadable"
    )
    if not bad:
        # PASS means something was compared and agreed. Nothing compared (Claude Code renaming its
        # session files would do it) is not a pass, and says so.
        if not agree:
            return Check(
                name, WARN, f"{walked}; no session could be compared, so nothing was checked", data={"agree": 0}
            )
        return Check(name, WARN if unreadable else PASS, walked, data={"agree": agree})
    first = bad[0]
    return Check(
        name,
        WARN,
        f"{walked}; {len(bad)} routed to another project: "
        + "; ".join(
            f"pid {b['pid']} runs in {Path(b['runs_in']).name} but its hooks resolve it in {Path(b['routed_to']).name}"
            for b in bad[:4]
        ),
        f"If that was not a deliberate project-switch, run from that session: `empirica project-switch "
        f"{Path(first['runs_in']).name} --claude-session-id {first['session_id']}` (the flag is what rewrites "
        f"the record; without it only the instance pointer changes). If the session cannot run it, relaunch it.",
        {"mismatched": bad},
    )


def _static_auth_servers(scope: str, servers: object) -> list[str]:
    """``scope:name`` for each HTTP/SSE MCP server in ``servers`` whose headers hold a literal Authorization value.

    A value that is only an environment reference (`${VAR}`) is not a stored secret and is not listed.
    The predicate is the switcher's own (`connector_switch.has_static_authorization`).
    """
    from empirica.core.auth.connector_switch import has_static_authorization

    if not isinstance(servers, dict):
        return []
    return [f"{scope}:{name}" for name, cfg in servers.items() if has_static_authorization(cfg)]


def check_static_connector_headers(home: Path | None = None) -> Check:
    """MCP connectors that carry a literal `Authorization` header in ``~/.claude.json``.

    That header is a stored credential. When it is the admin key, rotating the key signs the seat out
    of the connector (2026-09-29: the rotation that David approved would have cut every seat that holds
    it this way). `headersHelper` with `empirica auth token --headers` presents the seat's own OAuth
    token fresh on each connection, so nothing is stored. Names and scopes only: no value is ever read
    into the report.
    """
    name = "No MCP connector stores a static Authorization header"
    path = (home or Path.home()) / ".claude.json"
    if not path.is_file():
        return Check(name, SKIP, f"no {path}")
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return Check(name, WARN, f"{path} could not be read ({type(exc).__name__}), so its connectors were not checked")
    if not isinstance(config, dict):
        return Check(name, WARN, f"{path} is not a JSON object, so its connectors were not checked")
    found = _static_auth_servers("user", config.get("mcpServers"))
    projects = config.get("projects") if isinstance(config.get("projects"), dict) else {}
    for proj, pc in projects.items():
        if isinstance(pc, dict):
            found += _static_auth_servers(f"project {proj}", pc.get("mcpServers"))
    user_servers = config.get("mcpServers")
    n_user = len(user_servers) if isinstance(user_servers, dict) else 0
    walked = f"{n_user} user-scope connector(s) and {len(projects)} project entr(ies) read"
    if not found:
        return Check(name, PASS, walked)
    return Check(
        name,
        WARN,
        f"{walked}; {len(found)} carry a literal Authorization header: {', '.join(found[:6])}",
        'Once `empirica auth status` shows a valid OAuth token, replace the header with `"headersHelper": "empirica auth '
        'token --headers"` on that connector (a connector must be tried and reconnected on one seat first). Until then '
        "a key rotation signs this seat out of it.",
        {"connectors": found},
    )


STALE_OPEN_TRANSACTION_DAYS = 7


def check_stale_open_transactions(cwd: Path | None = None, now: float | None = None) -> Check:
    """Transaction files still OPEN long after anything could be using them.

    Hooks find a pane's transaction by the instance suffix in the file name, so a
    window left open by a pane that is gone waits for whichever pane reuses that
    suffix, and that pane then counts its calls against a months-old window
    (ecodex, 2026-09-28: tmux_48 open since 2026-07-25 beside five closed ones).
    Reported, never repaired: only the practitioner knows whether it was done.
    """
    import time as _time

    name = "No abandoned open transactions"
    cwd = cwd or Path.cwd()
    edir = cwd / ".empirica"
    if not edir.is_dir():
        return Check(name, SKIP, f"no .empirica directory at {edir}")
    now = _time.time() if now is None else now
    files = sorted(edir.glob("active_transaction*.json"))
    open_count = 0
    stale: list[dict] = []
    unknown_age: list[str] = []
    for f in files:
        try:
            tx = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(tx, dict) or tx.get("status") != "open":
            continue
        open_count += 1
        try:
            started = float(tx["preflight_timestamp"])
        except (KeyError, TypeError, ValueError):
            unknown_age.append(f.name)  # missing is not "epoch 0": that would read as 20000 days
            continue
        age_days = (now - started) / 86400
        if age_days > STALE_OPEN_TRANSACTION_DAYS:
            suffix = f.stem.removeprefix("active_transaction").removeprefix("_")
            stale.append(
                {
                    "file": f.name,
                    "instance": suffix or "(global)",
                    "transaction_id": str(tx.get("transaction_id") or "")[:8],
                    "age_days": round(age_days, 1),
                }
            )
    walked = f"{len(files)} transaction file(s) read, {open_count} open"
    if not stale and unknown_age:
        return Check(
            name,
            WARN,
            f"{walked}; {len(unknown_age)} open with no readable preflight_timestamp, so their age is unknown: "
            + ", ".join(unknown_age[:5]),
            "Inspect the file; a window with no start time cannot be aged, and a pane reusing that instance id "
            "would count against it.",
            {"unknown_age": unknown_age},
        )
    if not stale:
        return Check(name, PASS, f"{walked}, none older than {STALE_OPEN_TRANSACTION_DAYS} days")
    stale.sort(key=lambda r: -r["age_days"])
    first = stale[0]
    return Check(
        name,
        WARN,
        f"{walked}; {len(stale)} open for more than {STALE_OPEN_TRANSACTION_DAYS} days: "
        + ", ".join(f"{r['file']} ({r['transaction_id']}, {r['age_days']}d)" for r in stale[:5]),
        "A pane reusing that instance id would count its work against the old window. If the work is done, "
        f"take it over and close it: `empirica transaction-adopt --from {first['instance']} --project {cwd}`, "
        "then submit a POSTFLIGHT.",
        {"stale": stale, "unknown_age": unknown_age},
    )


def check_lesson_supersession_orphans(cwd: Path | None = None) -> Check:
    """Lessons whose YAML says they were superseded while the store still serves them.

    Before ``lesson-create --supersedes`` existed, a revision could only be marked
    by hand: a ``superseded_by:`` line in the old lesson's YAML. The store never
    reads that key, so the old version keeps being served beside its successor,
    and nothing shows it short of comparing the YAML to the list by hand (cortex,
    2026-09-25: v1.0 served beside v3.0). Read-only; the repair is one
    ``resolve-artifacts`` call per orphan.
    """
    name = "Superseded lessons retired in the store"
    cwd = cwd or Path.cwd()
    lessons_dir = cwd / ".empirica" / "lessons"
    db_path = cwd / ".empirica" / "sessions" / "sessions.db"
    if not lessons_dir.is_dir():
        return Check(name, SKIP, f"no lessons directory at {lessons_dir}")
    if not db_path.exists():
        return Check(name, SKIP, f"no sessions DB at {db_path}")
    try:
        import yaml
    except ImportError:
        return Check(name, SKIP, "PyYAML not installed")

    files = sorted(lessons_dir.glob("*.yaml"))
    declared: dict[str, str] = {}
    unreadable: list[str] = []
    for f in files:
        try:
            doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            unreadable.append(f.name)
            continue
        if isinstance(doc, dict) and doc.get("superseded_by"):
            declared[str(doc.get("id") or f.stem)] = str(doc["superseded_by"]).strip()

    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
            retired = {
                row[0]
                for row in conn.execute(
                    "SELECT target_id FROM knowledge_graph WHERE source_type = 'lesson' "
                    "AND target_type = 'lesson' AND relation_type = 'supersedes'"
                )
            }
    except sqlite3.Error as e:
        return Check(name, SKIP, f"cannot read supersedes edges: {e}")

    walked = f"{len(files)} lesson file(s) read"
    if unreadable:
        walked += f", {len(unreadable)} unreadable ({', '.join(unreadable[:3])})"
    orphans = {old: new for old, new in declared.items() if old not in retired}
    if not orphans:
        detail = (
            f"{walked}; {len(declared)} declare superseded_by, all retired in the store"
            if declared
            else f"{walked}; none declares superseded_by in its YAML"
        )
        return Check(name, WARN if unreadable else PASS, detail, data={"files": len(files), "declared": len(declared)})
    payload = json.dumps(
        {"resolutions": [{"type": "lesson", "id": old, "superseded_by": new} for old, new in orphans.items()]}
    )
    return Check(
        name,
        WARN,
        f"{walked}; {len(orphans)} say superseded_by in YAML but are still served: "
        + ", ".join(f"{old} → {new}" for old, new in list(orphans.items())[:5]),
        f"Retire them (run from this project): echo '{payload}' | empirica resolve-artifacts -",
        {"orphans": orphans, "files": len(files)},
    )


def check_unreleased_commits(cwd: Path | None = None) -> Check:
    """What is committed but not yet in any release — the queue, readable.

    The deploy-gap ask (goal 96e3874e, David verbatim relayed via mesh-support):
    six defects in one week shared one shape — producer-side success reported as
    consumer-side outcome — and the human relaying "everything works" to a
    client had no surface answering "what exists only on develop?". This check
    is the committed-not-released lane of that answer; the sibling skew checks
    (CLI-vs-checkout, plugin freshness) cover released-not-running.

    PASS with data, never WARN on a non-zero count: unreleased commits on
    develop is the NORMAL state of a working repo, and a check that warns on
    the normal state trains dismissal. The value is the NUMBER and the
    subjects, hoisted where a human reads them before a client call.
    """
    cwd = cwd or Path.cwd()
    name = "unreleased commits"
    rc, tag, _ = _run(["git", "-C", str(cwd), "describe", "--tags", "--abbrev=0"], timeout=10.0)
    if rc != 0 or not tag.strip():
        return Check(name, SKIP, "no release tag reachable — nothing to diff against", data={})
    tag = tag.strip()
    rc, log, _ = _run(["git", "-C", str(cwd), "log", "--oneline", f"{tag}..HEAD"], timeout=10.0)
    if rc != 0:
        return Check(name, WARN, f"git log {tag}..HEAD failed", "run from the repo root")
    subjects = [ln for ln in log.strip().splitlines() if ln.strip()]
    if not subjects:
        return Check(name, PASS, f"none — HEAD is {tag}", data={"last_tag": tag, "count": 0})
    return Check(
        name,
        PASS,
        f"{len(subjects)} commit(s) since {tag}: " + "; ".join(s.split(" ", 1)[1][:60] for s in subjects[:5]),
        data={"last_tag": tag, "count": len(subjects), "subjects": subjects[:20]},
    )


#: The deploy-gap subset: one readable answer to "what is committed but not
#: live on this box", assembled from the checks that each cover one lane.
#: `doctor --deploy-gaps` runs exactly these.
def check_hook_interpreter(settings_file: Path | None = None) -> Check:
    """Can the interpreter Claude Code runs the Sentinel under import empirica?

    Hooks run whatever interpreter settings.json names, which is not necessarily
    the CLI's. setup used to write a bare `python3`, and on a pipx or Homebrew
    install that interpreter has no empirica: the Sentinel then allowed every
    tool call and said nothing. This asks the actual interpreter, not a proxy
    for it, and reports the gate's own "I could not run" marker if one is open.
    """
    import json as _json
    import shlex

    settings_file = settings_file or Path.home() / ".claude" / "settings.json"
    name = "Hook interpreter imports empirica"
    try:
        settings = _json.loads(settings_file.read_text())
    except (OSError, ValueError):
        return Check(name, SKIP, f"no readable {settings_file}")
    command = next(
        (
            h.get("command", "")
            for entry in (settings.get("hooks") or {}).get("PreToolUse", [])
            for h in entry.get("hooks") or []
            if "sentinel-gate.py" in (h.get("command") or "")
        ),
        "",
    )
    if not command:
        return Check(name, SKIP, "no Sentinel hook registered")
    try:
        interpreter = shlex.split(command)[0]
    except ValueError:
        return Check(name, FAIL, f"cannot parse the hook command: {command}")
    try:
        r = subprocess.run(
            [interpreter, "-c", "import empirica.config.path_resolver"], capture_output=True, text=True, timeout=15
        )
        ok = r.returncode == 0
        why = (r.stderr.strip().splitlines() or [""])[-1]
    except (OSError, subprocess.TimeoutExpired) as exc:
        ok, why = False, type(exc).__name__
    marker = Path.home() / ".empirica" / "sentinel_unavailable.json"
    if not ok:
        return Check(
            name,
            FAIL,
            f"{interpreter} cannot import empirica ({why}); the Sentinel is allowing every tool call",
            "Run `empirica setup-claude-code` from your empirica install: hooks then use its interpreter",
            {"interpreter": interpreter},
        )
    if marker.exists():
        return Check(
            name,
            WARN,
            f"{interpreter} imports empirica now, but the Sentinel reported itself unable to run: {marker}",
            "It clears on the next gated call; if it persists, a hook runs under a different interpreter",
            {"interpreter": interpreter},
        )
    return Check(name, PASS, interpreter, data={"interpreter": interpreter})


def _newest_code_mtime(pkg_dir: Path) -> float | None:
    """Newest .py modification time in the installed package: when the code on
    disk last changed (install time for a release, last edit for an editable)."""
    try:
        return max((p.stat().st_mtime for p in pkg_dir.rglob("*.py")), default=None)
    except OSError:
        return None


def _empirica_processes() -> list[dict[str, Any]]:
    """Running processes whose command line runs empirica, as {pid, create_time, cmd}."""
    import psutil

    found = []
    for proc in psutil.process_iter(["pid", "create_time", "cmdline"]):
        try:
            cmdline = proc.info.get("cmdline") or []
        except (psutil.Error, OSError):
            continue
        cmd = " ".join(cmdline)
        runs_empirica = any(Path(arg).name == "empirica" or arg == "empirica.cli" for arg in cmdline)
        if runs_empirica:
            found.append({"pid": proc.info["pid"], "create_time": proc.info.get("create_time"), "cmd": cmd})
    return found


def check_long_running_processes(pkg_dir: Path | None = None, processes: list[dict] | None = None) -> Check:
    """Are any running empirica processes older than the code on disk?

    Every other deploy-gap check compares artifacts on disk, so a long-lived
    process — the TUI, the listener daemon, `serve` — escapes all of them.
    Measured 2026-09-21: `--deploy-gaps` reported every check PASS while
    `empirica tui` had been running for 47 days on August code (cortex's
    handover). The CLI is spawned per call and is exempt by construction.
    """
    import os as _os
    import time as _time

    name = "Long-running processes on current code"
    if pkg_dir is None:
        import empirica

        pkg_dir = Path(empirica.__file__).resolve().parent
    newest = _newest_code_mtime(pkg_dir)
    if newest is None:
        return Check(name, SKIP, f"could not read the package at {pkg_dir}")
    try:
        procs = _empirica_processes() if processes is None else processes
    except ImportError:
        return Check(name, SKIP, "psutil not installed")
    me = _os.getpid()
    stale = sorted(
        (p for p in procs if p.get("pid") != me and p.get("create_time") and p["create_time"] < newest),
        key=lambda p: p["create_time"],  # oldest first: the 47-day TUI, not the listener restarted an hour ago
    )
    if not stale:
        return Check(name, PASS, f"{len(procs)} empirica process(es), none older than the code on disk")
    now = _time.time()

    def _short(cmd: str) -> str:
        # From the empirica entry point on: the interpreter path says nothing.
        parts = cmd.split()
        i = next((k for k, a in enumerate(parts) if Path(a).name == "empirica"), 0)
        return " ".join([Path(parts[i]).name, *parts[i + 1 :]])[:70] if parts else cmd[:70]

    rows = [f"pid {p['pid']} up {(now - p['create_time']) / 86400:.1f}d: {_short(p['cmd'])}" for p in stale[:5]]
    if len(stale) > 5:
        rows.append(f"+{len(stale) - 5} more")
    editable = (pkg_dir.parent / "pyproject.toml").is_file()
    note = " (editable install: any edit since a process started counts)" if editable else ""
    return Check(
        name,
        WARN,
        f"{len(stale)} process(es) started before the code on disk last changed{note}: " + "; ".join(rows),
        "Restart them to run the installed code (TUI: quit and relaunch; daemons: `empirica listener off/on`)",
        {"stale": stale},
    )


def deploy_gap_checks(cwd: Path | None = None) -> list[Check]:
    cwd = cwd or Path.cwd()
    return [
        check_unreleased_commits(cwd),  # committed, not released
        check_cli_matches_checkout(cwd),  # released, not what this shell runs
        check_plugin_freshness(),  # released, not what the deployed plugin runs
        check_hook_interpreter(),  # the deployed hooks run an interpreter that lacks empirica
        check_long_running_processes(),  # released, not what a long-lived process is running
    ]


#: Folders where a program is built or thrown away: one deleted there was a trial, one deleted elsewhere was updated.
_PASSING_FOLDERS = {"tmp", "target", "build", "shm"}
_DELETED = " (deleted)"


def _left_behind_because(proc: dict[str, Any]) -> str | None:
    """Why a process that lost its parent is a leftover, or None when nothing proves it."""
    if proc["cwd"].endswith(_DELETED):
        return "its folder is gone"
    exe = proc["exe"]
    if exe.endswith(_DELETED) and _PASSING_FOLDERS & set(Path(exe.removesuffix(_DELETED)).parts):
        return "its program was built for a trial and is gone"
    return "a test run started it" if proc["from_test"] else None


def _orphaned_processes(older_than: float) -> list[dict[str, Any]]:
    """This person's processes whose parent is gone, started longer ago than ``older_than`` seconds, from /proc."""
    import os as _os
    import time as _time

    import psutil

    def link(pid: int, name: str) -> str:
        try:
            return _os.readlink(f"/proc/{pid}/{name}")
        except OSError:
            return ""

    def from_test(pid: int) -> bool:
        try:  # whether it is set; nothing else of the environment is kept
            return b"\0PYTEST_CURRENT_TEST=" in b"\0" + Path(f"/proc/{pid}/environ").read_bytes()
        except OSError:
            return False

    everything = {p.info["pid"]: p.info for p in psutil.process_iter(["pid", "ppid", "name"])}
    children: dict[int, list[int]] = {}
    for info in everything.values():
        children.setdefault(info["ppid"], []).append(info["pid"])

    def descendants(pid: int) -> int:
        return sum(1 + descendants(child) for child in children.get(pid, ()))

    me, now, found, adopters = _os.getuid(), _time.time(), [], {1}
    for pid, info in everything.items():  # the person's own systemd takes orphans in too
        if info["name"] == "systemd" and pid != 1:
            adopters.add(pid)
    for pid in (child for adopter in adopters for child in children.get(adopter, ())):
        try:
            proc = psutil.Process(pid)
            age, command = now - proc.create_time(), proc.cmdline()
            if proc.uids().real != me or age < older_than or not command:
                continue
        except (psutil.Error, OSError):
            continue  # it ended meanwhile, or is not ours to read
        found.append(
            {
                "pid": pid,
                "name": everything[pid]["name"],
                "age_days": age / 86400,
                "children": descendants(pid),
                "command": " ".join(command),
                "cwd": link(pid, "cwd"),
                "exe": link(pid, "exe"),
                "from_test": from_test(pid),
            }
        )
    return found


def check_leftover_processes(processes: list[dict] | None = None, older_than: float = 86400.0) -> Check:
    """Processes a test or a trial left running (ecodex found 75 of them, 3 to 5 days old, 2026-12-27; goal efbfc91f).

    Reports only, and only what is proven: the parent is gone, it is over a day old, and its folder is deleted, or its program was
    deleted in a build or temporary folder, or a test run started it. A program that was only updated is none.
    """
    from empirica.core.redaction import redact_for_storage

    name = "Leftover processes"
    if processes is None and not Path("/proc/self/exe").exists():
        return Check(name, SKIP, "not checked: this needs /proc, which only Linux has")
    try:
        orphans = _orphaned_processes(older_than) if processes is None else processes
    except ImportError:
        return Check(name, SKIP, "psutil not installed")
    left = [{**p, "why": why} for p in orphans if (why := _left_behind_because(p))]
    if not left:
        return Check(name, PASS, f"none among {len(orphans)} process(es) of yours that run without a parent")
    left.sort(key=lambda p: -p["age_days"])
    for p in left:
        p["command"] = redact_for_storage(p["command"])[:200]
    rows = [
        f"pid {p['pid']} {p['name']}, {p['age_days']:.0f}d, {p['children']} children, {p['why']}: {p['command'][:70]}"
        for p in left[:5]
    ]
    if len(left) > 5:
        rows.append(f"+{len(left) - 5} more (--output json)")
    return Check(
        name,
        WARN,
        f"{len(left)} process(es) nobody uses any more: " + "; ".join(rows),
        "Look at each one before you end it: ps -fp <pid>",
        {"left": [{k: p[k] for k in ("pid", "name", "age_days", "children", "command", "why")} for p in left]},
    )


def check_semantic_layer(status_fn=None) -> Check:
    """Can semantic search work here? Asks the Qdrant server and names the embedding provider.

    There was no such check: on a fresh machine with no Qdrant, search returned nothing and doctor said nothing about it
    (fresh-machine probe, 2026-11-11, goal db2cf3fa). Not installed or disabled is a SKIP (a choice); no server answering,
    or hashed vectors instead of a semantic model, is a WARN with what to do.
    """
    name = "Semantic search (Qdrant + embeddings)"
    try:
        if status_fn is None:
            from empirica.core.qdrant.connection import semantic_layer_status

            # This practice's store: a seat routing Qdrant per organisation was told about the default one (1.16.x).
            status = semantic_layer_status(_project_id_of(Path.cwd()))
        else:
            status = status_fn()
    except Exception as exc:
        return Check(name, WARN, f"could not check: {exc}")
    data = {k: status.get(k) for k in ("qdrant", "qdrant_url", "embeddings")}
    if status.get("semantic"):
        return Check(
            name,
            PASS,
            f"Qdrant {status.get('qdrant')} at {status.get('qdrant_url')}; {status.get('embeddings')}",
            data=data,
        )
    if status.get("qdrant") == "off":
        return Check(name, SKIP, status.get("reason") or "off", data=data)
    hint = (
        f"start Qdrant at {status.get('qdrant_url')} (or set EMPIRICA_QDRANT_URL), then `empirica project-embed`"
        if status.get("qdrant") != "reachable"
        else "install Ollama and `ollama pull qwen3-embedding`, then `empirica project-embed`"
    )
    return Check(name, WARN, status.get("reason") or "degraded", hint, data)


def check_project_embed_outcome(cwd: Path | None = None) -> Check:
    """Did the last `project-embed` work?

    The session-end hook runs it detached with its output discarded, so a
    failure there is seen by nobody. It failed on every run from 2026-09-06 to
    2026-09-21 and a release gate found it by accident. The command now records
    its own outcome; this reads it. No file means it has not run since that
    shipped, which is a WARN and not a PASS: absent is not healthy.
    """
    import json as _json
    import time as _time

    cwd = cwd or Path.cwd()
    name = "project-embed last run"
    status_path = cwd / ".empirica" / "project_embed_status.json"
    if not (cwd / ".empirica").is_dir():
        return Check(name, SKIP, "not a project root")
    if not status_path.exists():
        return Check(
            name, WARN, "no recorded run", "run `empirica project-embed` once", data={"path": str(status_path)}
        )
    try:
        status = _json.loads(status_path.read_text())
    except (OSError, ValueError) as exc:
        return Check(name, WARN, f"status unreadable: {exc}", data={"path": str(status_path)})
    age_days = (_time.time() - float(status.get("ts") or 0)) / 86400
    data = {"age_days": round(age_days, 1), **{k: status.get(k) for k in ("ok", "error", "counts")}}
    if not status.get("ok"):
        return Check(
            name,
            FAIL,
            f"last run failed {age_days:.1f}d ago: {status.get('error')}",
            "run `empirica project-embed --verbose`; semantic retrieval is stale until it passes",
            data=data,
        )
    # Relative, not absolute: an idle practice with a week-old run is healthy. What
    # cannot be right is findings logged days AFTER the last run, which means the
    # session-end launch stopped happening at all.
    lag_days = _days_newest_finding_is_ahead(cwd, float(status.get("ts") or 0))
    if lag_days is not None and lag_days > 3:
        data["finding_lag_days"] = round(lag_days, 1)
        return Check(
            name,
            WARN,
            f"findings logged {lag_days:.0f}d after the last run",
            "run `empirica project-embed`; the launch fires at SessionEnd, so a session that stays open for days defers it "
            "(artifacts are also embedded when they are written, so recent findings stay retrievable meanwhile)",
            data=data,
        )
    return Check(name, PASS, f"ok {age_days:.1f}d ago", data=data)


def _days_newest_finding_is_ahead(cwd: Path, last_run_ts: float) -> float | None:
    """How far the newest finding postdates the last embed run, in days. None if unknown."""
    db_path = cwd / ".empirica" / "sessions" / "sessions.db"
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT max(created_timestamp) FROM project_findings").fetchone()
        finally:
            conn.close()
        newest = float(row[0]) if row and row[0] is not None else None
    except (sqlite3.Error, TypeError, ValueError):
        return None
    return None if newest is None else (newest - last_run_ts) / 86400


#: How much of the end of precompact.log is read. The log is never rotated; the recent runs are all this needs.
PRECOMPACT_LOG_TAIL_BYTES = 256 * 1024

#: Consecutive bad runs before the check warns. One or two are reported in the detail and do not alarm.
PRECOMPACT_BAD_RUNS_TO_WARN = 3

_PRECOMPACT_FAILURE_OUTCOMES = frozenset({"error", "bootstrap_timeout", "nonzero_exit_suppressed", "bad_hook_input"})


def _precompact_runs(lines: list[str], cwd: Path) -> list[dict]:
    """The pre-compact runs for ``cwd``, oldest first, each {'state': ok|degraded|failed, 'ts': str, 'error': str}.

    A degraded run writes two lines (``bootstrap_failed`` and then ``snapshot_written`` with ``status: degraded``) and is ONE run.
    A hook older than 1.14.11 wrote ``bootstrap_failed`` and exited without a snapshot, which is one failed run. Intentional skips
    (no session, no project) and the cosmetic ``banner_failed`` are not runs.
    """
    import json as _json

    runs: list[dict] = []
    pending: dict | None = None
    for raw in lines:
        try:
            rec = _json.loads(raw)
        except ValueError:
            continue
        if not isinstance(rec, dict) or rec.get("cwd") != str(cwd):
            continue
        outcome = rec.get("outcome")
        ts = str(rec.get("ts") or "")
        message = str(rec.get("error") or rec.get("stderr") or "").strip() or "no message recorded"
        if outcome == "bootstrap_failed":
            if pending is not None:
                runs.append(pending)
            pending = {"state": "failed", "ts": ts, "error": message}
            continue
        if outcome == "snapshot_written":
            if rec.get("status") == "degraded" or pending is not None:
                runs.append(
                    {"state": "degraded", "ts": ts, "error": (pending or {}).get("error", "no message recorded")}
                )
            else:
                runs.append({"state": "ok", "ts": ts, "error": ""})
            pending = None
            continue
        if pending is not None:
            runs.append(pending)
            pending = None
        if outcome in _PRECOMPACT_FAILURE_OUTCOMES:
            runs.append({"state": "failed", "ts": ts, "error": message})
    if pending is not None:
        runs.append(pending)
    return runs


def check_precompact_health(cwd: Path | None = None, log_path: Path | None = None, now: float | None = None) -> Check:
    """Is this project's pre-compact capture working, or has it been degrading or failing run after run?

    Reads ``~/.empirica/precompact.log``. It warns only when the latest few runs are ALL bad; one or two are named in the detail so
    a transient failure is visible without being an alarm. It never fails: the hook lets compaction proceed whatever it finds.
    """
    import time as _time
    from datetime import datetime as _dt

    name = "pre-compact capture"
    cwd = cwd or Path.cwd()
    path = log_path or Path.home() / ".empirica" / "precompact.log"
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - PRECOMPACT_LOG_TAIL_BYTES))
            chunk = fh.read()
    except OSError:
        return Check(name, SKIP, "no pre-compact run recorded (precompact.log does not exist)")
    text = chunk.decode("utf-8", errors="replace")
    lines = text.splitlines()[1:] if size > PRECOMPACT_LOG_TAIL_BYTES else text.splitlines()
    runs = _precompact_runs(lines, cwd)
    if not runs:
        return Check(
            name,
            SKIP,
            "no pre-compact run recorded for this project (nothing has compacted yet, or the hook is not firing)",
        )
    latest = runs[-1]
    streak = 0
    for run in reversed(runs):
        if run["state"] == "ok":
            break
        streak += 1
    counts = {state: sum(1 for r in runs if r["state"] == state) for state in ("ok", "degraded", "failed")}
    try:
        age = (now if now is not None else _time.time()) - _dt.fromisoformat(latest["ts"]).timestamp()
        age_text = f"{int(age // 86400)}d ago" if age >= 86400 else f"{int(age // 3600)}h ago"
    except ValueError:
        age_text = "at an unknown time"
    data = {"runs": len(runs), **counts, "latest": latest, "bad_streak": streak}
    if streak >= PRECOMPACT_BAD_RUNS_TO_WARN:
        return Check(
            name,
            WARN,
            f"the last {streak} pre-compact runs in a row failed or were degraded; latest ({latest['state']}) {age_text}: {latest['error']}",
            "run `empirica project-bootstrap` in this project to see the error; see ~/.empirica/precompact.log",
            data=data,
        )
    summary = f"{len(runs)} recent runs: {counts['ok']} ok, {counts['degraded']} degraded, {counts['failed']} failed; latest {age_text}"
    if latest["state"] != "ok":
        summary += f"; latest run {latest['state']} ({streak} in a row): {latest['error']}"
    return Check(name, PASS, summary, data=data)


#: Days after which a corpus file's ``**Verified:**`` date is reported as old. Matches the documentation drift gate.
SECURITY_CORPUS_MAX_AGE_DAYS = 180


def _security_corpus_dir() -> Path:
    """The corpus as shipped: beside the services-auditor skill, which setup-claude-code deploys with it."""
    return (
        Path(__file__).resolve().parents[2]
        / "plugins"
        / "claude-code-integration"
        / "skills"
        / "services-auditor"
        / "corpus"
    )


def check_security_corpus(corpus_dir: Path | None = None, now: float | None = None) -> Check:
    """When was each security-corpus file last re-verified against its published source?

    Nothing refreshes the corpus; a person re-checks a file and bumps its ``**Verified:**`` date. This reads those dates so a
    corpus that has gone unattended is seen, and it never fails: a calendar flip must not redden a build on its own.
    """
    import re as _re
    import time as _time
    from datetime import datetime as _dt

    name = "security corpus"
    directory = corpus_dir or _security_corpus_dir()
    files = sorted(f for f in directory.glob("*.md") if f.name.lower() != "readme.md") if directory.is_dir() else []
    if not files:
        return Check(
            name, WARN, f"not found at {directory}", "reinstall empirica, then run `empirica setup-claude-code`"
        )
    today = now if now is not None else _time.time()
    ages: dict[str, int] = {}
    problems: list[str] = []
    for f in files:
        found = _re.search(
            r"^\*\*Verified:\*\*\s*(\d{4}-\d{2}-\d{2})", f.read_text(encoding="utf-8", errors="replace"), _re.M
        )
        if not found:
            problems.append(f"{f.name}: no Verified date")
            continue
        try:
            ages[f.name] = int((today - _dt.strptime(found.group(1), "%Y-%m-%d").timestamp()) // 86400)
        except ValueError:
            problems.append(f"{f.name}: unreadable Verified date {found.group(1)!r}")
    old = {n: a for n, a in ages.items() if a > SECURITY_CORPUS_MAX_AGE_DAYS}
    problems += [f"{n}: verified {a} days ago" for n, a in sorted(old.items())]
    data = {"files": len(files), "ages_days": ages}
    if problems:
        return Check(
            name,
            WARN,
            "; ".join(problems),
            "re-verify the file against its Canonical source, fix what differs, then update its Verified date",
            data=data,
        )
    oldest = max(ages, key=lambda n: ages[n])
    return Check(name, PASS, f"{len(files)} files, oldest verified {ages[oldest]} days ago ({oldest})", data=data)


def check_retrieval_telemetry(cwd: Path | None = None) -> Check:
    """Are retrieval counters actually being written?

    This check exists because its absence let a real defect run for a month.
    Migration 063 added `retrieval_count` to findings; it then acquired exactly
    one writer, on the narrowest query in the system, while the three highest-
    volume surfacing paths wrote nothing. The counter read `0` — which is also
    precisely what "never surfaced" reads as. **Broken and healthy rendered
    identically**, so nothing here noticed; a peer practice counting from the
    outside did.

    The signal is deliberately *relative*, not a raw count. "0 stamped rows" on
    a fresh practice is correct and must not warn. What cannot be right is a
    practice with a substantial artifact corpus and session history where
    nothing has EVER been stamped — that is the wiring failing silently again.
    """
    cwd = cwd or Path.cwd()
    db_path = cwd / ".empirica" / "sessions" / "sessions.db"
    name = "retrieval telemetry written"
    if not db_path.exists():
        return Check(name, WARN, "no sessions DB", "run from a project root", data={"path": str(db_path)})
    try:
        with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as conn:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(project_findings)")}
            if "retrieval_count" not in cols:
                return Check(
                    name,
                    WARN,
                    "project_findings has no retrieval_count",
                    "run any empirica command to apply pending migrations",
                )
            total = conn.execute("SELECT COUNT(*) FROM project_findings").fetchone()[0]
            stamped = conn.execute(
                "SELECT COUNT(*) FROM project_findings WHERE COALESCE(retrieval_count, 0) > 0"
            ).fetchone()[0]
            triggers = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'trg_%_retrieval_snapshot'"
                )
            ]
    except sqlite3.Error as e:
        return Check(name, WARN, f"sqlite error: {e}", "DB may be mid-write; re-run")

    data = {"findings": total, "stamped": stamped, "snapshot_triggers": len(triggers)}

    # Columns present but triggers absent = a PARTIALLY applied migration. The
    # ledger records 067 as done, so it will never re-run, and the missing half
    # is invisible: resolution silently writes no snapshot and every artifact
    # closes looking like it was never retrieved before it closed. Caught here
    # rather than never, because a once-applied migration whose definition later
    # changed leaves exactly this state and nothing else looks at it.
    if "retrieval_count_at_resolution" in cols and not triggers:
        return Check(
            name,
            WARN,
            "snapshot columns exist but the snapshot triggers do not",
            "migration 067 is recorded as applied but only half ran — "
            "DELETE FROM schema_migrations WHERE migration_id LIKE '067%' and re-run any empirica command",
            data=data,
        )
    if total < 50:
        # Too small to conclude anything. Say that, rather than passing — a
        # check that cannot fail on this input should not report as if it ran.
        return Check(name, PASS, f"{stamped}/{total} findings stamped (corpus too small to judge)", data=data)
    if stamped == 0:
        return Check(
            name,
            WARN,
            f"0 of {total} findings have ever been retrieved",
            "no surfacing path is stamping — PREFLIGHT/search/bootstrap should all write "
            "`retrieval_count`; check empirica.core.retrieval_telemetry is reachable",
            data=data,
        )
    return Check(name, PASS, f"{stamped}/{total} findings carry a retrieval stamp", data=data)


# ─── Cortex connectivity ───────────────────────────────────────────────


def _resolve_cortex_creds() -> tuple[str | None, str | None]:
    """Cortex URL + a bearer credential — OAuth token or api_key, either counts.

    Three checks read this one helper, so the api_key-only version cost more than
    a wrong line: an OAuth-authenticated seat got a false WARN ("missing:
    api_key"), and the auth and project-drift checks below SKIPPED on the
    strength of it. Doctor therefore under-reported on exactly the seats that
    most needed diagnosing, and said "no creds configured" to an operator holding
    a working session.

    Resolution rather than presence is right here: the callers make real requests
    (`GET /v1/users/me`), a refresh is acceptable on an on-demand diagnostic, and
    a token that cannot be refreshed SHOULD read as a credential problem — that
    is the thing doctor exists to surface.
    """
    url = api_key = None
    try:
        from empirica.core.auth.cortex_oauth import cortex_bearer

        resolved = cortex_bearer()
        url = resolved.get("url")
        api_key = resolved.get("bearer")  # an OAuth bearer: core carries no stored key (goal 739e47b2)
    except Exception:
        pass
    return (url.rstrip("/") if url else None, api_key)


def check_cortex_creds() -> Check:
    """A Cortex url and an OAuth sign-in (core carries no api_key since goal 739e47b2; a leftover one is named)."""
    url, bearer = _resolve_cortex_creds()
    try:
        from empirica.config.credentials_loader import get_credentials_loader

        leftover = get_credentials_loader().stored_cortex_api_key()
    except Exception:
        leftover = False
    note = (
        "; a Cortex api_key is still in credentials.yaml or CORTEX_API_KEY and is no longer used: remove it"
        if leftover
        else ""
    )
    missing = [name for name, value in (("url", url), ("sign-in", bearer)) if not value]
    if missing:
        return Check(
            "Cortex credentials configured",
            WARN,
            f"missing: {', '.join(missing)}{note}",
            "Run `empirica auth login`",
            data={"url": url, "signed_in": bool(bearer), "leftover_api_key": leftover},
        )
    if leftover:
        return Check(
            "Cortex credentials configured",
            WARN,
            f"url={url} (signed in){note}",
            "delete cortex.api_key from ~/.empirica/credentials.yaml and unset CORTEX_API_KEY",
            data={"url": url, "signed_in": True, "leftover_api_key": True},
        )
    return Check("Cortex credentials configured", PASS, f"url={url} (signed in)", data={"url": url, "signed_in": True})


def check_cortex_auth() -> Check:
    """GET /v1/users/me — validates auth + surfaces mesh Phase 1 fields."""
    url, api_key = _resolve_cortex_creds()
    if not (url and api_key):
        return Check(
            "Cortex auth + mesh fields", SKIP, "no creds configured", "See 'Cortex credentials configured' check above"
        )
    me_url = f"{url}/v1/users/me"
    status, body = _http_get(me_url, headers={"Authorization": f"Bearer {api_key}"})
    if status == -1:
        return Check(
            "Cortex auth + mesh fields",
            WARN,
            f"{me_url} unreachable: {body}",
            "Check network / VPN / CORTEX_REMOTE_URL",
        )
    if status == 401:
        return Check(
            "Cortex auth + mesh fields",
            FAIL,
            f"{me_url} → 401 Unauthorized",
            "Sign in again: `empirica auth login`",
        )
    if status >= 400:
        return Check(
            "Cortex auth + mesh fields",
            FAIL,
            f"{me_url} → {status}",
            "Check cortex server logs",
            data={"status": status},
        )
    try:
        payload = json.loads(body) if body else {}
    except json.JSONDecodeError:
        return Check("Cortex auth + mesh fields", WARN, f"{status} but malformed JSON", data={"status": status})
    mesh_fields = {k: payload.get(k) for k in ("org_id", "tenant_slug", "mesh_id_prefix")}
    missing = [k for k, v in mesh_fields.items() if not v]
    if missing:
        return Check(
            "Cortex auth + mesh fields",
            WARN,
            f"auth OK; mesh fields missing: {', '.join(missing)} (cortex behind Phase 1 SHA c89a907?)",
            "Update the cortex server install",
            data={"status": status, **mesh_fields},
        )
    return Check(
        "Cortex auth + mesh fields",
        PASS,
        f"auth OK; org={mesh_fields['org_id']} tenant={mesh_fields['tenant_slug']}",
        data={"status": status, **mesh_fields},
    )


# ─── ntfy mesh ─────────────────────────────────────────────────────────


def _resolve_ntfy_creds() -> dict[str, str | None]:
    """ntfy creds from env vars or credentials.yaml. Returns {url, topic, user, password, token}."""
    cfg = {
        "url": os.environ.get("ORCHESTRATION_NTFY_URL") or os.environ.get("NTFY_URL"),
        "topic": os.environ.get("ORCHESTRATION_NTFY_TOPIC"),
        "user": os.environ.get("ORCHESTRATION_NTFY_USER"),
        "password": os.environ.get("ORCHESTRATION_NTFY_PASS"),
        "token": os.environ.get("ORCHESTRATION_NTFY_TOKEN"),
    }
    if all(cfg.values()):
        return cfg
    try:
        from empirica.config.credentials_loader import get_credentials_loader

        file_cfg = get_credentials_loader().get_ntfy_config()
        for k in ("url", "topic", "user", "password", "token"):
            cfg[k] = cfg.get(k) or file_cfg.get(k)
    except Exception:
        pass
    return cfg


def check_ntfy_creds() -> Check:
    """ntfy URL + topic + (user+password OR token) configured."""
    cfg = _resolve_ntfy_creds()
    url, topic = cfg.get("url"), cfg.get("topic")
    has_basic = bool(cfg.get("user") and cfg.get("password"))
    has_token = bool(cfg.get("token"))
    missing = []
    if not url:
        missing.append("url")
    if not topic:
        missing.append("topic")
    if not (has_basic or has_token):
        missing.append("auth (token OR user+password)")
    if missing:
        return Check(
            "ntfy credentials configured",
            WARN,
            f"missing: {', '.join(missing)}",
            "Run `empirica auth login`, which fetches them from Cortex; for an ntfy of your own, write the `ntfy:` block in ~/.empirica/credentials.yaml (url, topic, token)",
        )
    return Check(
        "ntfy credentials configured",
        PASS,
        f"url={url} topic={topic} ({'token' if has_token else 'basic'})",
        data={"url": url, "topic": topic, "auth": "token" if has_token else "basic"},
    )


def check_ntfy_auth() -> Check:
    """GET /v1/account — validates ntfy auth works."""
    cfg = _resolve_ntfy_creds()
    url = cfg.get("url")
    if not url:
        return Check("ntfy reachable + auth", SKIP, "no ntfy url configured", "See 'ntfy credentials configured' above")
    account_url = f"{url.rstrip('/')}/v1/account"
    headers = {}
    if cfg.get("token"):
        headers["Authorization"] = f"Bearer {cfg['token']}"
    elif cfg.get("user") and cfg.get("password"):
        import base64

        creds = base64.b64encode(f"{cfg['user']}:{cfg['password']}".encode()).decode()
        headers["Authorization"] = f"Basic {creds}"
    else:
        return Check("ntfy reachable + auth", SKIP, "no auth configured")
    status, _ = _http_get(account_url, headers=headers)
    if status == -1:
        return Check("ntfy reachable + auth", WARN, f"{account_url} unreachable", "Check network / VPN / NTFY_URL")
    if status in (200, 201):
        return Check("ntfy reachable + auth", PASS, f"{account_url} → {status}", data={"status": status})
    if status in (401, 403):
        return Check(
            "ntfy reachable + auth",
            FAIL,
            f"{account_url} → {status} (bad creds)",
            "Verify token / user / password in credentials.yaml",
            data={"status": status},
        )
    return Check("ntfy reachable + auth", WARN, f"{account_url} → {status}", data={"status": status})


# ─── Listener / loops ──────────────────────────────────────────────────


def check_loops_registered() -> Check:
    """`empirica loop list` shows at least the canonical loops."""
    if not _which("empirica"):
        return Check("canonical loops registered", SKIP, "empirica CLI not on PATH")
    rc, out, _ = _run(["empirica", "loop", "list", "--output", "json"], timeout=10.0)
    if rc != 0:
        return Check("canonical loops registered", WARN, "`empirica loop list` failed", "Run manually for details")
    try:
        payload = json.loads(out) if out else {}
    except json.JSONDecodeError:
        return Check("canonical loops registered", WARN, "malformed loop-list output")
    loops = payload.get("loops", []) if isinstance(payload, dict) else (payload or [])
    if not loops:
        return Check(
            "canonical loops registered",
            WARN,
            "no loops registered",
            "Open cockpit (`empirica cockpit`) and toggle Events on, OR run `empirica loop install --canonical`",
            data={"loops": []},
        )
    names = [str(loop.get("name") or loop.get("loop_name") or "?") for loop in loops]
    return Check(
        "canonical loops registered", PASS, f"{len(loops)} loop(s): {', '.join(names[:5])}", data={"loops": names}
    )


def _listener_degraded_reason(ai_id: str, max_age_sec: float = 3600) -> str | None:
    """The reason in a recent ``degraded`` listener health marker, or None."""
    import json as _json
    from datetime import datetime, timezone

    path = Path.home() / ".empirica" / f"listener_health_{ai_id}.json"
    try:
        data = _json.loads(path.read_text(encoding="utf-8"))
        if data.get("status") != "degraded":
            return None
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(data["ts"])).total_seconds()
    except OSError:
        return None  # no marker: nothing recorded
    except (ValueError, KeyError, TypeError) as e:
        # A marker that cannot be read is not "healthy": warn, so the service check below is not read as the whole story.
        import logging

        logging.getLogger(__name__).warning("listener health marker %s could not be read: %s", path, e)
        return None
    reason = str(data.get("reason") or "")
    # Only the listener's refusals to subscribe: a stale liveness probe or an unreachable Cortex is written while it is
    # subscribed, and saying "refusing to subscribe" for those was wrong (1.17.18 sweep).
    if not reason.startswith(("canonical_tag_unresolved", "topic_unresolved", "no_ntfy_credentials")):
        return None
    return reason if age <= max_age_sec else None


def _follower_lines_after_one_append() -> int:
    """Lines core's wake-log follower yields when one line is appended to a 2,000-line file (it must be 1)."""
    import tempfile
    import threading

    from empirica.core.loop_scheduler.wake_tail import follow_from_end

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "log"
        path.write_text("".join(f"{i}\n" for i in range(2000)))
        done = threading.Event()
        got: list[str] = []

        def run():
            for line in follow_from_end(path, poll=0.05, stop=done.is_set):
                got.append(line)

        t = threading.Thread(target=run, daemon=True)
        t.start()
        threading.Event().wait(0.3)
        with path.open("a") as f:
            f.write("appended\n")
        threading.Event().wait(0.5)
        done.set()
        t.join(timeout=2)
    return len(got)


def check_wake_tail() -> Check:
    """The session Monitor's wake-log follower delivers one line per new event (prop_zipslstpsbhbxmtt7o6fh7l62i).

    The Monitor ran `tail -F -n 0`, which replays the whole file at the first appended line on uutils/rust-coreutils 0.2.2
    (Ubuntu 25.10). It now runs `empirica mesh tail`, which follows the file in Python; this runs that follower on a
    temporary file."""
    n = _follower_lines_after_one_append()
    if n != 1:
        return Check(
            "wake tail",
            WARN,
            f"core's wake-log follower gave {n} line(s) for 1 appended line",
            "the session Monitor may replay or miss wake events on this host; report it with `empirica doctor --output json`",
            data={"lines": n},
        )
    return Check("wake tail", PASS, "follows from the end: 1 line per appended line", data={"lines": n})


def check_listener_service(cwd: Path | None = None) -> Check:
    """Persistent listener service (systemd-user / launchd) status for project's ai_id.

    Added 2026-05-18 for prop_flrtxxn32japbazq — the system-level service
    that keeps `empirica loop listen` alive outside Claude sessions, so
    wake events arrive in real time.
    """
    cwd = cwd or Path.cwd()
    pyaml_path = cwd / ".empirica" / "project.yaml"
    if not pyaml_path.exists():
        return Check("listener service installed", SKIP, "no project.yaml in cwd")
    try:
        import yaml

        data = yaml.safe_load(pyaml_path.read_text(encoding="utf-8")) or {}
        ai_id = data.get("ai_id") if isinstance(data, dict) else None
    except Exception:
        return Check("listener service installed", SKIP, "project.yaml unparseable")
    if not ai_id:
        return Check("listener service installed", SKIP, "no ai_id in project.yaml")

    try:
        from empirica.core.loop_scheduler.persistent_listener import (
            PersistentListenerService,
        )
    except ImportError:
        return Check("listener service installed", SKIP, "persistent_listener module missing")

    degraded = _listener_degraded_reason(ai_id)
    if degraded:  # the cause, before the service state: a crash-looping unit reads as 'inactive' (goal 20e5ff77)
        from empirica.core.loop_scheduler.listener import is_signin_expired

        hint = (
            "run `empirica auth login`; the listener recovers on its next restart"
            if is_signin_expired(degraded)
            else "the listener's log has the full message (`empirica listener status`)"
        )
        return Check("listener service installed", WARN, f"listener refusing to subscribe: {degraded}", hint)

    service = PersistentListenerService()
    status = service.status(ai_id)
    if status.backend == "unavailable":
        return Check(
            "listener service installed",
            WARN,
            "no supported backend on this host (systemd-user / launchd)",
            _service_unavailable_reason(),
            data={"backend": "unavailable", "ai_id": ai_id},
        )
    if not status.installed:
        return Check(
            "listener service installed",
            WARN,
            f"no {status.backend} service for ai_id={ai_id}",
            f"`empirica loop listen-install --ai-id {ai_id}` (or re-run `empirica setup`)",
            data={"backend": status.backend, "installed": False, "ai_id": ai_id},
        )
    if not status.active:
        return Check(
            "listener service installed",
            WARN,
            f"{status.backend} service installed but inactive",
            f"Restart: `empirica loop listen-install --ai-id {ai_id}` (idempotent)",
            data={"backend": status.backend, "installed": True, "active": False, "ai_id": ai_id},
        )
    return Check(
        "listener service installed",
        PASS,
        f"{status.backend} service active for ai_id={ai_id}",
        data={
            "backend": status.backend,
            "installed": True,
            "active": True,
            "ai_id": ai_id,
            "unit_path": status.unit_path,
            "log_path": status.log_path,
        },
    )


# ─── MCP server config ─────────────────────────────────────────────────


def _find_mcp_config_paths() -> list[Path]:
    """Common locations for MCP client config that may register the cortex server.

    ``~/.claude.json`` is FIRST and is not optional: it is where Claude Code
    stores user-scope MCP servers (`claude mcp remove ... -s user` reports
    "File modified: ~/.claude.json"). It was absent from this list, so doctor
    inspected ``~/.claude/mcp.json``, found a clean entry, and reported PASS
    while the config Claude Code actually loaded carried an env.PATH on which
    the empirica CLI did not resolve — broken for weeks, and doctor was
    structurally incapable of seeing it.

    Reported by empirica.philipp.empirica-mesh-support and reproduced here: the
    two files had already diverged on this box as well.
    """
    home = Path.home()
    return [
        home / ".claude.json",  # Claude Code, user scope — the live store
        home / ".claude" / "mcp.json",  # Claude Code, legacy/project-adjacent
        home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json",  # macOS Desktop
        home / ".config" / "Claude" / "claude_desktop_config.json",  # Linux Desktop fallback
    ]


def _mcp_entry_command_resolves(entry: dict) -> tuple[bool, str | None]:
    """Can this MCP server entry actually launch its command?

    Returns ``(resolves, missing_detail)``. An entry that names a command the
    client cannot execute is a *nominally present, functionally dead* server —
    which is precisely what a name-only check cannot distinguish. When the
    entry pins ``env.PATH``, resolution must be tested against THAT PATH, not
    the PATH doctor happens to be running under.
    """
    command = entry.get("command")
    if not isinstance(command, str) or not command:
        return True, None  # nothing to verify (e.g. a url/sse-style entry)

    # An absolute path is checked directly; PATH does not enter into it.
    cmd_path = Path(command)
    if cmd_path.is_absolute():
        if cmd_path.exists():
            return True, None
        return False, f"command does not exist: {command}"

    env = entry.get("env")
    pinned_path = env.get("PATH") if isinstance(env, dict) else None
    if not pinned_path:
        return True, None  # inherits the client's PATH — not ours to judge

    if _which(command, path=pinned_path):
        return True, None
    return False, f"`{command}` does not resolve on the entry's own env.PATH"


def check_mcp_config() -> Check:
    """Surface MCP config entries and verify they can actually launch.

    This check used to test only whether an entry EXISTED BY NAME. A server
    whose `command` cannot be resolved is nominally present and functionally
    dead, and the name test passes it — so "MCP servers configured: PASS" was
    reported for weeks against a config that returned "empirica CLI not found"
    on every call. Presence is not function; test the thing you are claiming.
    """
    found_configs = []
    server_names: set[str] = set()
    broken: list[str] = []
    stale: list[str] = []
    # name -> {command} seen per file, so the SAME server defined differently in
    # two configs is surfaced. That divergence is what let the fault hide: one
    # file was clean, doctor read that one, and the one the client loaded was not.
    definitions: dict[str, set[str]] = {}

    for path in _find_mcp_config_paths():
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        servers = data.get("mcpServers") or {}
        if not isinstance(servers, dict):
            continue
        found_configs.append({"path": str(path), "servers": list(servers.keys())})
        server_names.update(servers.keys())

        for name, entry in servers.items():
            if not isinstance(entry, dict):
                continue
            definitions.setdefault(name, set()).add(str(entry.get("command") or ""))
            # The empirica MCP server was removed (the CLI is the one integration surface). A registration left from before keeps launching
            # a dead server, and setup no longer touches it, so this is the one place that can say so.
            if name == "empirica" or "empirica-mcp" in str(entry.get("command") or ""):
                stale.append(f"{path.name}:{name}")
            if name != "cortex":
                continue
            resolves, detail = _mcp_entry_command_resolves(entry)
            if not resolves:
                broken.append(f"{path.name}:{name} — {detail}")

    if not found_configs:
        return Check(
            "MCP servers configured",
            WARN,
            "no MCP config found",
            "Optional — only needed to register the cortex MCP server",
            data={"configs": []},
        )

    diverged = sorted(n for n, cmds in definitions.items() if len(cmds) > 1)
    has_cortex = "cortex" in server_names
    base_data = {
        "configs": found_configs,
        "has_cortex": has_cortex,
        "broken": broken,
        "diverged": diverged,
        "stale_empirica_mcp": stale,
    }

    if stale:
        return Check(
            "MCP servers configured",
            WARN,
            f"registration for the removed empirica MCP server: {', '.join(stale)}",
            "empirica-mcp was removed; its tools no longer exist and the registration only launches a dead server. "
            "Remove it: `claude mcp remove empirica` (or delete the `empirica` entry under mcpServers in ~/.claude.json).",
            data=base_data,
        )

    if broken:
        return Check(
            "MCP servers configured",
            WARN,
            "; ".join(broken),
            "The entry exists but its command cannot launch — re-run `empirica setup --force`, "
            "or fix the entry's env.PATH to include the directory holding the CLI.",
            data=base_data,
        )

    if diverged:
        return Check(
            "MCP servers configured",
            WARN,
            f"same server defined differently across configs: {', '.join(diverged)}",
            "Claude Code loads ~/.claude.json for user-scope servers. When two configs disagree, "
            "the one you inspect may not be the one that runs — reconcile them.",
            data=base_data,
        )

    detail_parts = [f"{c['path']}: {', '.join(c['servers'])}" for c in found_configs]
    return Check(
        "MCP servers configured",
        PASS,
        " | ".join(detail_parts),
        data=base_data,
    )


# ─── Sync state (pre-existing) ─────────────────────────────────────────


def check_git_remote(cwd: Path | None = None) -> Check:
    cwd = cwd or Path.cwd()
    if not (cwd / ".git").exists():
        return Check("git repo + remote", WARN, "not a git repo", "git init && git remote add origin <url>")
    rc, out, _ = _run(["git", "-C", str(cwd), "remote", "-v"])
    if rc != 0 or not out:
        return Check(
            "git repo + remote", WARN, "no remote configured", "git remote add origin <url>  — sync_push needs a remote"
        )
    remotes = [line.split()[0] for line in out.splitlines() if line]
    return Check("git repo + remote", PASS, f"{len(set(remotes))} configured", data={"remotes": list(set(remotes))})


def check_sync_state(cwd: Path | None = None) -> Check:
    """Are this project's epistemic NOTES replicated to the notes remote?

    This used to count `git status --porcelain` lines and say "N uncommitted changes", which reads as the working
    tree and was acted on that way (NLE), and its hint named Cortex although notes go to a git remote chosen with
    `sync-config notes_remote`. The question a doctor can answer is the one sync-status already answers: is a notes
    remote configured, is it a remote of this repo, and are the local note refs on it.
    """
    cwd = cwd or Path.cwd()
    if not (cwd / ".git").exists():
        return Check("sync state", SKIP, "not a git repo")
    try:
        from empirica.cli.command_handlers import sync_commands as sc
        from empirica.core.sync_remotes import NOTES

        remote = sc._resolve_remote(NOTES, sc._load_sync_config(), None)
        configured = bool(remote) and sc._check_remote(remote)
        replication = sc._replication_block(remote, configured, False)["replication"]
        configure_hint = sc._remote_refusal(NOTES)["hint"]
    except Exception as exc:
        return Check("sync state", WARN, f"could not read the notes sync state: {type(exc).__name__}: {exc}")
    if not remote:
        return Check(
            "sync state",
            WARN,
            "no notes remote configured: epistemic notes are not replicated anywhere",
            configure_hint,
            data={"remote": None},
        )
    if not configured:
        return Check(
            "sync state",
            WARN,
            f"'{remote}' is configured as the notes remote but is not a git remote here",
            configure_hint,
            data={"remote": remote, "remote_configured": False},
        )
    state = str(replication.get("state"))
    data = {"remote": remote, "remote_configured": True, "replication": replication}
    if state == "replicated":
        return Check("sync state", PASS, str(replication.get("reason")), data=data)
    if state in ("behind", "not_replicating"):
        return Check(
            "sync state", WARN, str(replication.get("reason")), "empirica sync-push (to the notes remote)", data=data
        )
    return Check(
        "sync state",
        WARN,
        str(replication.get("reason")),
        "check that the notes remote is reachable, then run `empirica sync-status`",
        data=data,
    )


def check_cortex_reachability() -> Check:
    """Reach cortex's capability document, GET /v1/health: ``{edition, contract, capabilities}``.

    It used to accept any HTTP answer from /v1/health, /cortex/health or the root as "reachable", which passed against a
    server that serves none of them (cortex measured /v1/health, /cortex/health and / all answering 404, D6 of
    prop_ezqtrzl7hvag5j25rrh6wwxdhq). A server that answers without the document is reported, not passed: it is an older
    cortex, or not a cortex. The auth check is separate.
    """
    url, _ = _resolve_cortex_creds()
    cortex_url = url or "https://cortex.getempirica.com"
    probe = f"{cortex_url.rstrip('/')}/v1/health"
    status, body = _http_get(probe)
    data: dict[str, Any] = {"url": cortex_url, "probe": probe, "status": status}
    if status < 0:
        return Check(
            "Cortex reachability",
            WARN,
            f"{cortex_url} unreachable: {body}",
            "Check network or CORTEX_REMOTE_URL env var",
            data={**data, "error": body},
        )
    try:
        doc = json.loads(body) if status == 200 else None
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or "capabilities" not in doc:
        return Check(
            "Cortex reachability",
            WARN,
            f"{probe} -> {status}, no capability document",
            "The server answers but does not publish {edition, contract, capabilities}: an older cortex, or not a cortex",
            data=data,
        )
    capabilities = doc.get("capabilities") or []
    data.update(edition=doc.get("edition"), contract=doc.get("contract"), capabilities=capabilities)
    return Check(
        "Cortex reachability",
        PASS,
        f"{doc.get('edition')} edition, contract {doc.get('contract')}, {len(capabilities)} capabilities",
        data=data,
    )


def check_tailscale() -> Check:
    """tailscale membership + peer count (needed for tailnet-routed Cortex / LLM backend)."""
    if not _which("tailscale"):
        return Check(
            "Tailscale mesh",
            SKIP,
            "tailscale CLI not installed",
            "Install if you depend on tailnet routing for Cortex / LLM backend",
        )
    rc, out, err = _run(["tailscale", "status", "--json"], timeout=5.0)
    if rc != 0:
        return Check(
            "Tailscale mesh",
            WARN,
            "`tailscale status` failed",
            "Run `tailscale up` to authenticate",
            data={"error": err or out},
        )
    try:
        payload = json.loads(out) if out else {}
    except json.JSONDecodeError:
        return Check("Tailscale mesh", WARN, "malformed tailscale status output")
    backend_state = payload.get("BackendState", "")
    self_node = payload.get("Self", {}) or {}
    peers = payload.get("Peer", {}) or {}
    if backend_state != "Running":
        return Check(
            "Tailscale mesh",
            WARN,
            f"backend state: {backend_state}",
            "Run `tailscale up`",
            data={"backend_state": backend_state},
        )
    own_ips = self_node.get("TailscaleIPs") or []
    own_ip = own_ips[0] if own_ips else ""
    return Check(
        "Tailscale mesh",
        PASS,
        f"connected ({own_ip}, {len(peers)} peer(s))",
        data={"ip": own_ip, "peers": len(peers), "magic_dns": payload.get("MagicDNSSuffix")},
    )


# ─── LLM backend (ollama) ──────────────────────────────────────────────


def check_ollama_backend() -> Check:
    """LLM backend reachable + at least one embedder loaded (TL;DR pipeline + Qdrant ingest)."""
    backend_url = os.environ.get("CORTEX_LLM_BACKEND_URL")
    if not backend_url:
        return Check(
            "LLM backend (ollama)",
            SKIP,
            "CORTEX_LLM_BACKEND_URL not set",
            "Set in env if you run the TL;DR-AI pipeline locally",
        )
    tags_url = f"{backend_url.rstrip('/')}/api/tags"
    status, body = _http_get(tags_url, timeout=3.0)
    if status == -1:
        return Check(
            "LLM backend (ollama)",
            WARN,
            f"{tags_url} unreachable: {body}",
            "Check ollama service / tailscale route",
            data={"url": backend_url, "error": body},
        )
    if status >= 400:
        return Check("LLM backend (ollama)", FAIL, f"{tags_url} → {status}", data={"status": status})
    try:
        payload = json.loads(body) if body else {}
        models = [m.get("name", "") for m in payload.get("models", [])]
    except (json.JSONDecodeError, AttributeError):
        return Check("LLM backend (ollama)", WARN, f"{tags_url} → {status} but malformed JSON")
    has_embed = any("embed" in m.lower() for m in models)
    has_chat = any("embed" not in m.lower() for m in models if m)
    if has_embed and has_chat:
        return Check(
            "LLM backend (ollama)",
            PASS,
            f"{len(models)} models loaded (embedder + chat present)",
            data={"url": backend_url, "models": models},
        )
    missing = []
    if not has_embed:
        missing.append("embedder")
    if not has_chat:
        missing.append("chat model")
    return Check(
        "LLM backend (ollama)",
        WARN,
        f"reachable but missing: {', '.join(missing)}",
        "ollama pull qwen3-embedding:0.6b  (or matching embedder for your stack)",
        data={"url": backend_url, "models": models, "missing": missing},
    )


# ─── Sibling projects (extension + outreach) ───────────────────────────


def _sibling_project_root(name: str) -> Path | None:
    """Locate a sibling empirica-* project relative to cwd's parent or ~/empirical-ai."""
    cwd = Path.cwd()
    candidates = [cwd.parent / name, Path.home() / "empirical-ai" / name]
    for c in candidates:
        if c.is_dir():
            return c
    return None


def check_extension() -> Check:
    """empirica-extension presence + build state (Chrome / Desktop AI-mesh extension)."""
    root = _sibling_project_root("empirica-extension")
    if not root:
        return Check(
            "Empirica extension build",
            SKIP,
            "empirica-extension not found locally",
            "Clone if you want the AI-mesh extension",
        )
    dist = root / "dist"
    manifest = dist / "manifest.json"
    if not manifest.exists():
        return Check(
            "Empirica extension build",
            WARN,
            "dist/manifest.json missing — not built",
            f"cd {root} && npm install && npm run build",
            data={"root": str(root), "built": False},
        )
    try:
        m = json.loads(manifest.read_text())
        version = m.get("version", "?")
    except (json.JSONDecodeError, OSError):
        version = "?"
    return Check(
        "Empirica extension build",
        PASS,
        f"built (v{version})",
        data={"root": str(root), "version": version, "built": True},
    )


def check_outreach() -> Check:
    """empirica-outreach project presence + dependencies installed.

    Accepts either Python (pyproject.toml) or Node (package.json) shape —
    the project has shipped in both over its history. Refinement from
    cortex AI (prop_vvn45fwkfzcyldo2nk2cqrrr6e) after my completion note
    on the original doctor patch flagged a Node-shape false-positive
    when the local clone is Python.
    """
    root = _sibling_project_root("empirica-outreach")
    if not root:
        return Check("Outreach project", SKIP, "empirica-outreach not found locally")
    has_python = (root / "pyproject.toml").exists()
    has_node = (root / "package.json").exists()
    if not (has_python or has_node):
        return Check(
            "Outreach project", WARN, "neither pyproject.toml nor package.json found", data={"root": str(root)}
        )
    shape = "python" if has_python else "node"
    if has_python:
        # Python deps probe: .venv dir OR any *.egg-info (covers both venv +
        # `pip install -e .` patterns).
        deps_installed = (root / ".venv").exists() or any(root.glob("*.egg-info"))
        hint_cmd = f"cd {root} && pip install -e ."
    else:
        deps_installed = (root / "node_modules").exists()
        hint_cmd = f"cd {root} && npm install"
    project_yaml = root / ".empirica" / "project.yaml"
    if not deps_installed:
        return Check(
            "Outreach project",
            WARN,
            f"{shape} project — deps not installed",
            hint_cmd,
            data={"root": str(root), "shape": shape, "deps_installed": False},
        )
    detail = f"{shape} deps installed" + (" + project.yaml" if project_yaml.exists() else "")
    return Check(
        "Outreach project",
        PASS,
        detail,
        data={"root": str(root), "shape": shape, "deps_installed": True, "has_project_yaml": project_yaml.exists()},
    )


# ─── Project drift (local project.yaml vs Cortex membership) ───────────


def check_project_drift(cwd: Path | None = None) -> Check:
    """Local project_id should appear in /v1/users/me/projects (Cortex tenant scope)."""
    cwd = cwd or Path.cwd()
    project_yaml = cwd / ".empirica" / "project.yaml"
    if not project_yaml.exists():
        return Check("Project drift (Cortex membership)", SKIP, "no .empirica/project.yaml here")
    try:
        import yaml

        yaml.safe_load(project_yaml.read_text())  # an unreadable file is a WARN, not a missing id
        from empirica.utils.yaml_cache import UNCLAIMED_HINT, seat_project_id, unclaimed_shared_seat

        local_pid = seat_project_id(cwd)  # this clone's own copy in a shared repo (goal c4714d29)
    except Exception as e:
        return Check("Project drift (Cortex membership)", WARN, f"project.yaml unreadable: {e}")
    if not local_pid and unclaimed_shared_seat(cwd):
        return Check("Project drift (Cortex membership)", WARN, UNCLAIMED_HINT)
    if not local_pid:
        return Check("Project drift (Cortex membership)", SKIP, "no project_id in project.yaml")
    url, api_key = _resolve_cortex_creds()
    if not (url and api_key):
        return Check("Project drift (Cortex membership)", SKIP, "no Cortex creds")
    me_url = f"{url}/v1/users/me/projects"
    status, body = _http_get(me_url, headers={"Authorization": f"Bearer {api_key}"})
    if status == -1:
        return Check("Project drift (Cortex membership)", WARN, f"{me_url} unreachable")
    if status >= 400:
        return Check("Project drift (Cortex membership)", WARN, f"{me_url} → {status}", data={"status": status})
    try:
        payload = json.loads(body) if body else {}
        projects = payload.get("projects", []) if isinstance(payload, dict) else (payload or [])
        # Cortex /v1/users/me/projects returns each project keyed by `id`,
        # not `project_id`. Accept both for compatibility with future shape changes.
        ids = {p.get("id") or p.get("project_id") for p in projects if isinstance(p, dict)}
        ids.discard(None)
    except (json.JSONDecodeError, AttributeError):
        return Check("Project drift (Cortex membership)", WARN, "malformed projects payload")
    if local_pid in ids:
        return Check(
            "Project drift (Cortex membership)",
            PASS,
            f"local project_id {local_pid[:8]}… present in Cortex user-scope ({len(ids)} total){_pin_label(projects, local_pid)}",
            data={"project_id": local_pid, "scope_size": len(ids)},
        )
    return Check(
        "Project drift (Cortex membership)",
        WARN,
        f"local project_id {local_pid[:8]}… NOT in user.project_ids ({len(ids)} known)",
        'POST /v1/users/me/projects body={"project_id": "..."} to auto-link',
        data={"local_project_id": local_pid, "remote_ids": list(ids)},
    )


def _pin_label(projects: list, project_id: str) -> str:
    """` — pinned` / ` — not in the active set` for one project, or nothing when cortex did not say.

    A pin is membership of the active set (picker, Projects view) and records no reason, so the complement is NOT "excluded":
    it covers both deliberately left out and never selected (extension, prop_zi6v7hqtivdo7ec6t23ktm2nse).
    """
    for p in projects:
        if isinstance(p, dict) and (p.get("id") or p.get("project_id")) == project_id and "pinned" in p:
            return " — pinned" if p["pinned"] else " — not in the active set"
    return ""


def _project_names(rows: list[dict], limit: int = 8) -> str:
    names = [str(r.get("display_name") or r.get("name") or r.get("slug") or r.get("id"))[:60] for r in rows]
    shown = ", ".join(names[:limit])
    return shown + (f" (+{len(names) - limit} more)" if len(names) > limit else "")


def check_pinned_projects() -> Check:
    """Which of the cortex projects pinned for this user does this box not carry?

    Asked by cortex for empirica-nle: a local AI should see registry gaps as carried vs not carried. Only a PINNED project
    missing here is a gap. An unpinned one is reported as "not in the active set" and never called excluded, because the pin
    records no reason, so absence cannot tell deliberately left out from never selected.
    """
    name = "Pinned projects (carried here)"
    url, api_key = _resolve_cortex_creds()
    if not (url and api_key):
        return Check(name, SKIP, "no Cortex creds")
    me_url = f"{url}/v1/users/me/projects"
    status, body = _http_get(me_url, headers={"Authorization": f"Bearer {api_key}"})
    if status == -1:
        return Check(name, WARN, f"{me_url} unreachable")
    if status >= 400:
        return Check(name, WARN, f"{me_url} → {status}", data={"status": status})
    try:
        payload = json.loads(body) if body else {}
        projects = payload.get("projects", []) if isinstance(payload, dict) else (payload or [])
        rows = [p for p in projects if isinstance(p, dict)]
    except (json.JSONDecodeError, AttributeError):
        return Check(name, WARN, "malformed projects payload")
    if not any("pinned" in p for p in rows):
        return Check(name, SKIP, "this Cortex does not report `pinned` on projects yet")

    live = [p for p in rows if not p.get("is_archived")]
    pinned = [p for p in live if p.get("pinned")]
    unpinned = [p for p in live if not p.get("pinned")]
    try:
        from empirica.data.repositories.workspace_db import WorkspaceDBRepository

        with WorkspaceDBRepository.open(ensure_schema=False) as repo:
            local_ids = {str(r["id"]) for r in repo.list_projects("active")}
    except Exception as e:
        return Check(name, WARN, f"could not read this box's project registry: {type(e).__name__}: {e}")

    missing = [p for p in pinned if (p.get("id") or p.get("project_id")) not in local_ids]
    data = {
        "pinned_count": len(pinned),
        "pinned_missing": [p.get("id") or p.get("project_id") for p in missing],
        "unpinned_count": len(unpinned),
    }
    tail = f"{len(unpinned)} more project(s) are not in the active set"
    if missing:
        return Check(
            name,
            WARN,
            f"{len(missing)} of {len(pinned)} pinned project(s) not registered on this box: {_project_names(missing)}; {tail}",
            "register each with `empirica project-init` in its checkout, or unpin it in the extension",
            data=data,
        )
    return Check(name, PASS, f"all {len(pinned)} pinned project(s) are registered here; {tail}", data=data)


# ─── Top-level orchestrator ────────────────────────────────────────────


def _handle_reconcile_notes(cwd: Path, apply_it: bool) -> int:
    """`doctor --reconcile-notes` — plan by default, repair with --apply.

    Dry-run first is not politeness: this rewrites history-adjacent refs, and an
    operator who cannot read what would move cannot disagree with it. The plan
    names every artifact id rather than counting them.
    """
    import json as _json

    from empirica.core.canonical.empirica_git.note_reconcile import apply as _apply
    from empirica.core.canonical.empirica_git.note_reconcile import plan as _plan
    from empirica.data.session_database import SessionDatabase

    db_path = cwd / ".empirica" / "sessions" / "sessions.db"
    if not db_path.exists():
        print(_json.dumps({"ok": False, "error": f"no sessions.db at {db_path}"}, indent=2))
        return 1

    db = SessionDatabase(db_path=str(db_path))
    the_plan = _plan(db, str(cwd))
    # Goal notes are a separate divergence: a note written once at creation never learned the goal's later state.
    from empirica.core.canonical.empirica_git.goal_note_state import apply_goal_notes, plan_goal_notes

    the_plan["goals"] = plan_goal_notes(db.conn, str(cwd))
    # Unknown, assumption, decision and source refs a rewrite at HEAD forked before note_target (1.16.x, goal a34eef6d).
    from empirica.core.canonical.empirica_git.note_lifecycle import apply_note_forks, plan_note_forks

    the_plan["note_forks"] = plan_note_forks(str(cwd))
    # Links, falsifiers and lessons, which only reach the notes through the export (goal 966808c0).
    from empirica.core.canonical.empirica_git.graph_note_export import export_graph_notes, plan_graph_notes

    the_plan["graph_notes"] = plan_graph_notes(db.conn, str(cwd))

    # The worktree collapse is REPORTED, never silent: N worktrees sharing one
    # notes history reconcile ONCE, and a run that quietly skips the other N-1
    # is indistinguishable from one that had a single path to begin with.
    the_plan["note"] = (
        "Reconciliation is keyed on the notes ROOT (git common dir), so worktrees sharing one "
        "notes history are processed exactly once."
    )

    if not apply_it:
        the_plan["dry_run"] = True
        the_plan["next"] = "empirica doctor --reconcile-notes --apply"
        print(_json.dumps(the_plan, indent=2, default=str))
        return 0

    receipt = _apply(db, str(cwd), the_plan)
    receipt["goals"] = apply_goal_notes(db.conn, str(cwd))
    receipt["note_forks"] = apply_note_forks(str(cwd), the_plan["note_forks"])
    receipt["graph_notes"] = export_graph_notes(db.conn, str(cwd), full=True)
    receipt["dry_run"] = False
    print(_json.dumps(receipt, indent=2, default=str))

    # Receipt as a decision, same discipline as delete-artifacts: a destructive
    # sweep whose only trace is stdout is a sweep nobody can audit later.
    try:
        db.log_decision(
            project_id=None,
            session_id=None,
            choice=f"Reconciled notes to sqlite: {receipt['archived']} archived, {receipt['stamped']} stamped",
            rationale=(
                "Historical divergence from gardening that reached sqlite only. Notes for deleted "
                "artifacts moved to refs/notes/empirica-archive/; resolutions stamped into notes "
                "that never received them."
            ),
            reversibility="committal",
        )
    except Exception as e:  # never fail the repair on the receipt
        print(_json.dumps({"receipt_log_warning": f"{type(e).__name__}: {e}"}, indent=2))
    return 0 if not receipt["failed"] and not receipt["goals"]["failed"] else 2


def check_credential_health() -> Check:
    """Is any cortex credential recorded dead (a terminal 401), and so being suppressed?

    `cortex_bearer` skips a key recorded as dead and says why to its caller, but the unattended loops that call it log that at debug, so
    from the outside a suppressed credential looked exactly like one that was never configured. This names it, by fingerprint only.
    """
    import time as _time

    from empirica.core.auth.credential_health import dead_marks

    name = "Credential health"
    try:
        marks = dead_marks()
    except Exception as exc:
        return Check(name, WARN, f"credential health unreadable: {type(exc).__name__}")
    if not marks:
        return Check(name, PASS, "no credential recorded dead")
    parts = []
    for m in marks:
        age = f"{(_time.time() - float(m['at'])) / 3600:.0f}h ago" if m.get("at") else "time unknown"
        parts.append(f"{str(m['fingerprint'])[:8]} {m.get('credential_status') or 'unusable'} ({age})")
    return Check(
        name,
        WARN,
        f"{len(marks)} credential(s) recorded dead and suppressed: " + "; ".join(parts),
        "empirica auth login   — requests with a dead credential are not sent until credentials.yaml changes",
        data={"marks": marks},
    )


def check_notes_sqlite_divergence(cwd: Path | None = None) -> Check:
    """Do the ACTIVE git notes agree with sqlite?

    Notes are the canonical log and `rebuild --qdrant` imports them back INTO
    sqlite, so a note that disagrees is a PENDING REVERT rather than a stale
    copy. Gardening reached sqlite only until 697bd613, so every practice
    carries a historical backlog.

    WARN rather than FAIL: the divergence is real and repairable, and nothing is
    lost while it sits. A FAIL here would make `doctor` red on every practice in
    the fleet on the day this shipped, which trains people to ignore it.
    """
    name = "notes/sqlite divergence"
    root = cwd or Path.cwd()
    try:
        # The SAME store every other verb writes to. Hardcoding the
        # project-local path meant that with EMPIRICA_SESSION_DB set — tests, CI,
        # Docker, any pinned store — this compared notes against a database that
        # does not hold the artifacts, reported LIVE artifacts as orphans, and
        # then offered `--reconcile-notes --apply`, which would archive their
        # notes. A check that proposes a destructive repair has to be looking at
        # the right store.
        from empirica.config.path_resolver import get_session_db_path
        from empirica.core.canonical.empirica_git.note_reconcile import plan
        from empirica.data.session_database import SessionDatabase

        try:
            db_path = Path(get_session_db_path())
        except Exception:
            db_path = root / ".empirica" / "sessions" / "sessions.db"
        if not db_path.exists():
            return Check(name, SKIP, "no sessions.db here")
        db = SessionDatabase(db_path=str(db_path))
        p = plan(db, str(root))
    except Exception as e:
        # UNKNOWN is not clean. A check that cannot run must not report pass.
        return Check(name, WARN, f"could not be measured: {type(e).__name__}: {e}")

    orphaned, unstamped = p["orphaned_total"], p["unstamped_total"]
    if orphaned == 0 and unstamped == 0:
        return Check(name, PASS, "active notes mirror sqlite", data=p)
    return Check(
        name,
        WARN,
        f"{orphaned} note(s) for artifacts sqlite no longer has, {unstamped} resolution(s) notes never received",
        hint="empirica doctor --reconcile-notes           (plan, nothing moves)\n"
        "       empirica doctor --reconcile-notes --apply  (repair)",
        data=p,
    )


def run_all_checks(cwd: Path | None = None) -> list[Check]:
    """Run every check in dependency order.

    Check ordering matters: install presence checks run first; downstream
    checks SKIP themselves when their dependency fails.
    """
    return [
        # Install presence
        check_python(),
        check_empirica_cli(),
        check_cli_matches_checkout(cwd),
        check_plugin_freshness(),
        check_hook_interpreter(),
        check_plugin_main_thread_agent(),
        check_tmux_session_identity(),
        check_claude_instance_identity(),
        check_session_routing(),
        check_static_connector_headers(),
        check_long_running_processes(),
        check_leftover_processes(),
        check_claude_code_cli(),
        check_git_present(),
        check_noetic_tools(),
        check_sentinel_mode(cwd),
        check_visibility_notes(cwd),
        # Project state
        check_empirica_folder(cwd),
        check_project_yaml(cwd),
        check_sessions_db(cwd),
        check_lesson_supersession_orphans(cwd),
        check_stale_open_transactions(cwd),
        check_unreleased_commits(cwd),
        check_retrieval_telemetry(cwd),
        check_semantic_layer(),
        check_project_embed_outcome(cwd),
        check_security_corpus(),
        check_precompact_health(cwd),
        check_notes_sqlite_divergence(cwd),
        check_git_remote(cwd),
        check_sync_state(cwd),
        check_engagement_registry_drift(),
        # Cortex connectivity
        check_cortex_creds(),
        check_cortex_reachability(),
        check_cortex_auth(),
        check_credential_health(),
        check_project_drift(cwd),
        check_pinned_projects(),
        # ntfy mesh
        check_ntfy_creds(),
        check_ntfy_auth(),
        # Tailscale + LLM backend (optional infrastructure)
        check_tailscale(),
        check_ollama_backend(),
        # Sibling projects (mesh-adjacent)
        check_extension(),
        check_outreach(),
        # Listener / loops + MCP config
        check_loops_registered(),
        check_notify_dispatcher(),
        check_orphaned_presence(),
        check_listener_service(cwd),
        check_wake_tail(),
        check_mcp_config(),
    ]


# ─── Output formatting ─────────────────────────────────────────────────


def _format_human(checks: list[Check]) -> str:
    icons = {
        PASS: "\033[32m✓\033[0m",
        FAIL: "\033[31m✗\033[0m",
        WARN: "\033[33m⚠\033[0m",
        SKIP: "\033[90m⊘\033[0m",
    }
    lines = ["", "\033[1mEmpirica Doctor\033[0m", "=" * 60]
    for c in checks:
        icon = icons.get(c.status, "?")
        lines.append(f"{icon} {c.name}: {c.detail}")
        if c.hint and c.status != PASS:
            lines.append(f"    \033[90m→ {c.hint}\033[0m")
    fails = sum(1 for c in checks if c.status == FAIL)
    warns = sum(1 for c in checks if c.status == WARN)
    skips = sum(1 for c in checks if c.status == SKIP)
    passed = len(checks) - fails - warns - skips
    summary = f"\n{len(checks)} checks: {passed} pass, {warns} warn, {fails} fail, {skips} skipped"
    lines.append(summary)
    return "\n".join(lines)


def _handle_scrub_secrets(cwd: Path, apply_it: bool, include_global: bool = False) -> int:
    """`doctor --scrub-secrets`: remove credentials already stored in this project's artifacts. Plan by default."""
    import sqlite3 as _sqlite3

    from empirica.core import secret_scrub as ss

    cwd = _project_root_above(cwd)
    report: dict[str, Any] = {"ok": True, "applied": apply_it, "project_root": str(cwd)}
    sqlite_report: dict[str, Any]
    db_path = cwd / ".empirica" / "sessions" / "sessions.db"
    if db_path.exists():
        conn = _sqlite3.connect(str(db_path))
        try:
            sqlite_report = ss.scrub_sqlite(conn, apply=apply_it)
        finally:
            conn.close()
    else:
        sqlite_report = {"rows": {}, "applied": apply_it, "error": "no sessions.db here"}
    notes_report: dict[str, Any] = (
        ss.scrub_notes(cwd, apply=apply_it) if (cwd / ".git").exists() else {"notes": 0, "error": "not a git repo"}
    )
    project_id = _project_id_of(cwd)
    qdrant_report: dict[str, Any]
    if project_id:
        from empirica.core.qdrant.connection import store_url

        base = store_url(project_id)  # the per-org store or the local server's, not only the env (goal 6f1e9bb6)
        from empirica.core.qdrant.connection import is_local_fallback

        qdrant_report = ss.scrub_qdrant(
            ss.QdrantHttp(base),
            project_id,
            include_global=include_global,
            apply=apply_it,
            empty_is_unknown=is_local_fallback(base, project_id),
        )
    else:
        qdrant_report = {"points": {}, "applied": apply_it, "error": "no project_id in .empirica/project.yaml"}
    report.update(sqlite=sqlite_report, notes=notes_report, qdrant=qdrant_report)
    total = (
        sum(sqlite_report.get("rows", {}).values())
        + notes_report.get("notes", 0)
        + sum(qdrant_report.get("points", {}).values())
    )
    report["total"] = total
    # A store that could not be read is not a clean store. `total: 0` with `ok: true` used to be printed for a missing
    # sessions.db, a directory that is not a git repo, a missing project_id and an unreachable Qdrant alike.
    report["incomplete"] = {
        name: section["error"]
        for name, section in (("sqlite", sqlite_report), ("notes", notes_report), ("qdrant", qdrant_report))
        if section.get("error")
    }
    report["ok"] = not report["incomplete"]
    if total and not apply_it:
        flag = " --include-global" if include_global else ""
        report["next"] = f"empirica doctor --scrub-secrets{flag} --apply"
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 2


def _project_root_above(cwd: Path) -> Path:
    """The nearest directory at or above ``cwd`` that holds a `.empirica` folder, else ``cwd`` itself.

    Run from a subdirectory, the scrub looked for `.empirica/sessions/sessions.db` under the subdirectory and found no project.
    """
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".empirica").is_dir():
            return candidate
    return cwd


def _project_id_of(cwd: Path) -> str | None:
    try:
        from empirica.utils.yaml_cache import seat_project_id

        return seat_project_id(cwd)  # this clone's own copy in a shared repo (goal c4714d29)
    except Exception:
        return None


def _refuse_flags(args: Any, message: str) -> int:
    """A flag combination that would be partly ignored is refused loudly, in the shape the `--apply` guard uses."""
    msg = f"doctor: {message}"
    if getattr(args, "output", "human") == "json":
        print(json.dumps({"ok": False, "error": "flag_combination_refused", "message": msg}))
    else:
        print(msg, file=sys.stderr)
    return 2


def _handle_reconcile_sessions(args: Any, apply_it: bool) -> int:
    """`doctor --reconcile-sessions`: close the registry's session rows that ended without being closed (goal 119e2972).
    The plan by default; --apply writes. Exit 1 when a practice database could not be read (its rows stay active)."""
    import sqlite3

    from empirica.data.global_sessions import apply_reconcile, plan_reconcile, workspace_db_path

    path = workspace_db_path()
    if not path.exists():
        print(
            json.dumps({"ok": True, "applied": False, "note": f"no workspace registry at {path}: nothing to reconcile"})
        )
        return 0
    conn = sqlite3.connect(str(path), timeout=10)
    try:
        the_plan = plan_reconcile(conn)
        closed = apply_reconcile(conn, the_plan) if apply_it else 0
    finally:
        conn.close()
    by_reason: dict[str, int] = {}
    for item in the_plan["close"]:
        by_reason[item["reason"]] = by_reason.get(item["reason"], 0) + 1
    out = {
        "ok": not the_plan["unknown_dbs"],
        "applied": apply_it,
        "counts": the_plan["counts"],
        "would_close" if not apply_it else "closed": closed if apply_it else len(the_plan["close"]),
        "by_reason": by_reason,
        "unknown_dbs": the_plan["unknown_dbs"],
    }
    if not apply_it and the_plan["close"]:
        out["next"] = "empirica doctor --reconcile-sessions --apply"
    print(json.dumps(out, indent=2))
    return 0 if out["ok"] else 1


def handle_doctor_command(args: Any) -> int:
    cwd = Path.cwd()
    # Same guard as setup-claude-code: `--apply` is read only on the
    # --reconcile-notes path. Passed alone it was accepted and ignored, and a
    # plain health report printed as if the repair had been asked for and run.
    if (
        getattr(args, "apply", False)
        and not getattr(args, "reconcile_notes", False)
        and not getattr(args, "reconcile_sessions", False)
        and not getattr(args, "scrub_secrets", False)
    ):
        msg = (
            "doctor: --apply only means something with --reconcile-notes, --reconcile-sessions or --scrub-secrets. "
            "The health report never writes; nothing was done. "
            "Drop --apply for the report, or add one of those flags to repair."
        )
        if getattr(args, "output", "human") == "json":
            print(json.dumps({"ok": False, "error": "apply_without_reconcile_notes", "message": msg}))
        else:
            print(msg, file=sys.stderr)
        return 2
    if getattr(args, "include_global", False) and not getattr(args, "scrub_secrets", False):
        return _refuse_flags(args, "--include-global only means something with --scrub-secrets; nothing was done.")
    if getattr(args, "reconcile_notes", False) and getattr(args, "scrub_secrets", False):
        return _refuse_flags(
            args,
            "--reconcile-notes and --scrub-secrets rewrite different things; run them one at a time. Nothing was done.",
        )
    repairs = [f for f in ("reconcile_notes", "reconcile_sessions", "scrub_secrets") if getattr(args, f, False)]
    if len(repairs) > 1:
        return _refuse_flags(
            args,
            f"{' and '.join('--' + f.replace('_', '-') for f in repairs)}: run one repair at a time. Nothing was done.",
        )
    if getattr(args, "reconcile_sessions", False):
        return _handle_reconcile_sessions(args, apply_it=bool(getattr(args, "apply", False)))
    if getattr(args, "reconcile_notes", False):
        return _handle_reconcile_notes(cwd, apply_it=bool(getattr(args, "apply", False)))
    if getattr(args, "scrub_secrets", False):
        return _handle_scrub_secrets(
            cwd,
            apply_it=bool(getattr(args, "apply", False)),
            include_global=bool(getattr(args, "include_global", False)),
        )
    # --deploy-gaps: the focused "what is committed but not live" view. Same
    # renderers, same exit-code semantics — a FILTER, not a different report,
    # so nothing here can drift from the full run.
    checks = deploy_gap_checks(cwd) if getattr(args, "deploy_gaps", False) else run_all_checks(cwd)
    fails = sum(1 for c in checks if c.status == FAIL)
    warns = sum(1 for c in checks if c.status == WARN)
    skips = sum(1 for c in checks if c.status == SKIP)
    passed = len(checks) - fails - warns - skips
    # Human on a terminal, json through a pipe. It used to be json always, so a
    # person typing `empirica doctor` got a JSON document; every machine caller
    # (AI sessions) reads it through a pipe and is unaffected.
    output_format = getattr(args, "output", None) or ("human" if sys.stdout.isatty() else "json")
    if output_format == "human":
        print(_format_human(checks))
    else:
        # Rightsized. This printed 312 lines for a run where 22 of 24 checks
        # PASSED — ~290 lines describing things that are fine, with the two that
        # need action buried mid-array and no way to find them without reading all
        # of it.
        #
        # Two changes, neither removing information:
        #
        #   `attention` — the non-passing checks, hoisted. A caller (human, AI, or
        #   a script) sees what to act on without scanning. Omitted entirely
        #   when everything passes, so its PRESENCE is the signal.
        #
        #   empty `hint` / `data` dropped per check. Emitted on every passing
        #   check, carrying nothing.
        #
        # `ok`, `summary`, `checks` and `cwd` keep their shape and meaning, so
        # existing consumers are unaffected.
        def _slim(c: Any, *, full: bool = False) -> dict:
            d = {k: v for k, v in asdict(c).items() if v not in ("", {}, None)}
            # `data` is diagnostic payload — only useful when something is wrong.
            # Measured: 20 of 24 PASSING checks carried it, one of them 37 lines on
            # its own, and it was the bulk of the 312. Kept in full for anything
            # needing action (and in `attention`, which repeats those entries).
            if not full and c.status == PASS:
                d.pop("data", None)
            return d

        payload: dict[str, Any] = {
            "ok": fails == 0,
            "summary": {"total": len(checks), "pass": passed, "warn": warns, "fail": fails, "skip": skips},
        }
        needs_action = [_slim(c, full=True) for c in checks if c.status != PASS]
        if needs_action:
            payload["attention"] = needs_action
        payload["checks"] = [_slim(c) for c in checks]
        payload["cwd"] = str(cwd)
        print(json.dumps(payload, indent=2))
    if fails:
        return 1
    if warns and getattr(args, "strict_warn", False):
        return 2
    return 0
