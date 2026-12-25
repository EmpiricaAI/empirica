"""Handler for ``empirica provision-practice <name>``.

Local-only, idempotent single-practitioner onboarding. The lightweight
sibling of mesh-support's spec.yaml-driven bulk ``provision-practices.py``
(function ``provision_one``) — same step sequence (mkdir, project-init,
patch project.yaml, project-register, optional forgejo backup wiring)
without the spec.yaml, bulk, or remote-SSH machinery. Shells out to
``empirica project-init``/``project-register`` rather than calling their
handlers in-process, since those handlers resolve state from ``os.getcwd()``
via module-level caches — a subprocess with ``cwd`` set is simpler and
safer than faking that global state.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None


def _narrate(line: str) -> None:
    """Dry-run narration goes to stderr: with `--output json`, stdout must be exactly the JSON (ecodex could not parse it)."""
    print(line, file=sys.stderr)


def _cortex_seat() -> bool:
    """Whether a real Cortex is configured here (presence, no network call)."""
    try:
        from empirica.core.auth.cortex_oauth import cortex_configured

        return bool(cortex_configured())
    except Exception:
        return False


def _mesh_edition() -> str | None:
    """ "cortex", "local" or None: where this machine's practices would send their mailbox (core/mesh_endpoint.py)."""
    try:
        from empirica.core.mesh_endpoint import mesh_bearer

        return mesh_bearer().get("edition")
    except Exception:
        return None


def _wait_for_local_server(seconds: float = 20.0) -> bool:
    """Whether the local server answers within ``seconds`` of the service starting."""
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if _mesh_edition() == "local":
            return True
        time.sleep(0.4)
    return False


_SH_TRICK = re.compile(r"""^'{3}exec' (?:"([^"]+)"|'([^']+)'|(\S+))""")  # pip: "path" or bare; uv: single quotes


def _launcher_python(exe: str) -> str | None:
    """The Python a console-script launcher runs, or None when it cannot be told.

    Three shapes: ``#!/path/python`` (and ``#!/usr/bin/env python3``); pip's and uv's ``#!/bin/sh`` trick for an interpreter
    path with a space or over 127 characters, whose second line is three single quotes, ``exec'`` and the path (double-quoted
    or bare from pip, single-quoted from uv);
    and anything else (a pyenv or asdf bash shim, a compiled launcher, ``env -S``), which is None. Running a non-Python
    program with ``-c "import fastapi, uvicorn"`` reported working installs as missing the extra (1.15.1 second pass, D1)."""
    try:
        with open(exe, "rb") as fh:
            head = fh.read(4096).decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    if not head or not head[0].startswith("#!"):
        return None
    parts = head[0][2:].split()
    if parts and os.path.basename(parts[0]) == "env":
        parts = parts[1:]
    if parts and os.path.basename(parts[0]).startswith("python"):
        return parts[0]
    if parts and os.path.basename(parts[0]) == "sh" and len(head) > 1:
        m = _SH_TRICK.match(head[1])
        path = next((g for g in m.groups() if g), None) if m else None
        if path and os.path.basename(path).startswith("python"):
            return path
    return None


def _api_extra_missing() -> str | None:
    """Why the binary the serve unit will run cannot start the server (no fastapi/uvicorn); None when it can, or when that
    cannot be told.

    The unit runs ``shutil.which("empirica")`` (persistent_serve.py), which may belong to another venv than this
    interpreter (pipx), so the check runs in that launcher's Python. An unrecognised launcher skips the check rather than
    block a working install. Without the extra the unit's `empirica serve` exits 1 and restarts until systemd gives up,
    while provisioning reported ok (1.15.1 sweep, P1)."""
    exe = shutil.which("empirica")
    interpreter = _launcher_python(exe) if exe else sys.executable
    if not interpreter:
        return None
    try:
        r = subprocess.run([interpreter, "-c", "import fastapi, uvicorn"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None  # could not ask: do not block on it
    if r.returncode == 0:
        return None
    lines = (r.stderr or "").strip().splitlines()
    return lines[-1] if lines else f"{interpreter} cannot import fastapi and uvicorn"


def _local_url() -> str:
    from empirica.core.mesh_endpoint import local_server_url

    return local_server_url()


def _serve_unit_installed() -> bool:
    """Whether this machine already has the serve unit (systemd-user .service or launchd .plist)."""
    try:
        from empirica.core.loop_scheduler.persistent_serve import PersistentServeService

        path = PersistentServeService().unit_path()
        return bool(path and path.exists())
    except Exception:
        return False


def _embedding_model_step(args, dry_run: bool, *, post=None, sleep=None, now=None) -> dict:
    """The ``embedding-model`` step: when the local server will embed for this machine (no Cortex, no Ollama model), have
    it load its model now, downloading it once (about 135 MB), so no hook ever waits on the download (goal db2cf3fa)."""
    step: dict = {"step": "embedding-model", "changed": False}
    if getattr(args, "no_local_server", False) or getattr(args, "no_cortex", False):
        return {**step, "note": "skipped (--no-local-server or --no-cortex)"}
    try:
        from empirica.core.qdrant.connection import local_server_service
        from empirica.core.qdrant.embeddings import _check_ollama_available, _load_config_file

        # Resolved as the embedding provider resolves them (env, then ~/.empirica/config.yaml): reading only the env missed an
        # Ollama or a provider set in the file, and downloaded a model this machine never uses (1.16.x, goal a34eef6d).
        conf = _load_config_file()
        provider = (os.environ.get("EMPIRICA_EMBEDDINGS_PROVIDER") or conf.get("provider") or "auto").strip().lower()
        if provider not in ("auto", "local"):
            return {
                **step,
                "note": f"embeddings use the configured provider ({provider}): the local model is not needed",
            }
        if _check_ollama_available(
            os.environ.get("EMPIRICA_OLLAMA_URL", conf.get("ollama_url", "http://localhost:11434"))
        ):
            return {**step, "note": "Ollama has an embedding model: the local model is not needed"}
        url = local_server_service("embeddings")
        from empirica.core.qdrant.connection import store_url

        if url and (store_url() != local_server_service("vectors") or os.environ.get("CORTEX_QDRANT_URLS_BY_ORG")):
            # Same rule as the provider's auto choice: the local model's vectors belong in the local store only.
            return {**step, "note": "vectors go to a configured Qdrant: the local model is not used there"}
    except Exception:
        url = None
    if not url:
        return {**step, "note": "no local embedding service: semantic search uses a configured provider, or is off"}
    if dry_run:
        return {**step, "changed": True, "note": "dry-run: would load the embedding model (about 135 MB, once)"}
    _narrate("Loading the embedding model (about 135 MB the first time; it stays on this machine)...")
    import time

    clock, nap = now or time.monotonic, sleep or time.sleep
    deadline = clock() + 600
    while True:
        try:
            status, _ = (post or _post_json)(f"{url}/api/embed", {"input": ["warm"]}, 600)
        except OSError as e:
            status = f"{type(e).__name__}: {e}"
        # 503 is the load lock: serve warms the model in the background on start, so on a fresh machine this request meets
        # the download already under way. Wait it out within the same budget rather than fail the run (1.16.1 sweep).
        if status != 503 or clock() >= deadline:
            break
        nap(3)
    if status == 200:
        return {**step, "changed": True, "note": "embedding model ready"}
    return {
        **step,
        "error": f"the local embedding model did not load ({status})",
        "hint": "check the network and `empirica serve-service status`; `empirica doctor` shows the semantic-search state",
    }


def _post_json(url: str, body: dict, timeout: float):
    import urllib.request

    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read()


def _local_server_step(args, proj_dir: Path, dry_run: bool) -> dict:
    """The ``local-server`` step: with no Cortex configured and no local server running, install and start the serve service,
    so practices on this machine can hand work to each other (David's ruling 2026-11-10: nothing to configure).

    Onboarding is where it happens, and it says so. ``--no-local-server`` and ``--no-cortex`` skip it; plain ``setup`` never
    installs a background service. Every way the server can end up not answering is an ``error`` with a hint, never a note
    under ``ok: true``: a practice that cannot hear its mail looks exactly like one with no mail (1.15.1 sweep)."""
    step: dict = {"step": "local-server", "changed": False}
    if getattr(args, "no_local_server", False) or getattr(args, "no_cortex", False):
        return {**step, "note": "skipped (--no-local-server or --no-cortex)"}
    edition = _mesh_edition()
    if edition == "cortex":
        return {**step, "note": "Cortex is configured: practices use it, no local server needed"}
    if edition == "local":
        return {**step, "note": "the local server is already running"}
    if _serve_unit_installed():
        # An older serve still running, a failed unit, or another process on the port. Reinstalling would rewrite the one
        # unit (and its one .bak) on every provision and still not restart an active unit.
        return {
            **step,
            "error": f"the serve service is installed but nothing answers as the local server at {_local_url()}",
            "hint": "check `empirica serve-service status` and its log. An older serve may still be running: "
            "`empirica serve-service uninstall`, then provision again. If another program uses the port, stop it, or "
            "uninstall and provision again with EMPIRICA_SERVE_PORT set (the port is fixed when the service is "
            "installed; on Linux the service stops whatever holds its port when it starts). If the log says uvicorn or "
            "fastapi is missing, install `empirica[api]`. `--no-local-server` skips this step",
        }
    missing = _api_extra_missing()
    if missing:
        return {
            **step,
            "error": f"the local server needs the [api] extra: {missing}",
            "hint": "install it (`pipx install --force 'empirica[api]'` or `pip install 'empirica[api]'`), then run this again",
        }
    # From HOME: serve binds its project from WorkingDirectory, and this is the machine's one serve unit (P2).
    ok, err = _run(["empirica", "serve-service", "install"], Path.home(), dry_run)
    if not ok:
        return {
            **step,
            "error": err,
            "hint": "start it by hand with `empirica serve` (or `empirica serve-service install`), then run this again",
        }
    if dry_run:
        return {**step, "changed": True, "note": "dry-run: would install and start the serve service"}
    if _wait_for_local_server():
        return {
            **step,
            "changed": True,
            "note": "installed and started the serve service: practices on this machine hand work to each other through it",
        }
    return {
        **step,
        "changed": True,
        "error": "installed the serve service, but the local server did not answer",
        "hint": "check `empirica serve-service status` and its log; if it says uvicorn or fastapi is missing, install "
        "`empirica[api]`",
    }


def _already_registered(proj_dir: Path) -> bool:
    """Whether the workspace registry already holds this practice (by its .empirica path). False when it cannot be asked."""
    import sqlite3

    from empirica.data.global_sessions import workspace_db_path

    db = workspace_db_path()
    if not db.exists():
        return False
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        try:
            traj = str((proj_dir / ".empirica").resolve())
            return (
                conn.execute("SELECT 1 FROM global_projects WHERE trajectory_path = ?", (traj,)).fetchone() is not None
            )
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def _register_step(args, proj_dir: Path, dry_run: bool, run=None) -> dict:
    """Register the practice. ``changed`` is true only when it was not registered before: it used to be the command's
    success, so every idempotent re-run read as a change (gardening, unknown 599327d0)."""
    register_cmd = ["empirica", "project-register", ".", "--output", "json"]
    before = _already_registered(proj_dir)
    if getattr(args, "no_cortex", False):
        register_cmd.append("--no-cortex")
    elif not before:
        # Onboarding step 6 (Cortex prop_zkusssqai): when Cortex keeps another id than the one posted (diverged), a store
        # this run just created adopts the server's id. Nothing depends on the new store's id yet; an already registered
        # practice is left to a person's --reconcile.
        register_cmd.append("--reconcile")
    ok, err = (run or _run)(register_cmd, proj_dir, dry_run)
    step = {"step": "project-register", "changed": ok and not before, "error": None if ok else err}
    if before:
        step["already_registered"] = True
    return step


def _run(cmd: list[str], cwd: Path, dry_run: bool, env: dict[str, str] | None = None) -> tuple[bool, str]:
    """Run a subprocess in ``cwd``, with ``env`` added to this process's. Returns (ok, stdout_or_error)."""
    display = " ".join(shlex.quote(c) for c in cmd)
    if dry_run:
        _narrate(f"  [dry-run] would run: {display}")
        return True, ""
    try:
        result = subprocess.run(
            cmd, cwd=cwd, env={**os.environ, **(env or {})}, capture_output=True, text=True, timeout=60
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, result.stderr.strip() or result.stdout.strip()
    return True, result.stdout


def _infer_tenant_org(cwd: Path) -> tuple[str | None, str | None]:
    """Best-effort: read tenant/org off the CURRENT directory's
    project.yaml, if it's an already-provisioned practice. Not a global
    config lookup — deliberately scoped to "provision a sibling of the
    practice I'm standing in", since tenant/org aren't modeled by
    ProjectConfig and have no other canonical source in core."""
    project_yaml = cwd / ".empirica" / "project.yaml"
    if not yaml or not project_yaml.exists():
        return None, None
    try:
        data = yaml.safe_load(project_yaml.read_text()) or {}
    except Exception:
        return None, None
    if isinstance(data, dict):
        from empirica.utils.yaml_cache import with_person_overlay

        data = with_person_overlay(data, project_yaml.parent)  # the provisioning person's tenant in a shared repo
    # `tenant_slug`/`org_id` FIRST — that is the canonical spelling, written by
    # `setup` and read by ~24 other modules. Reading only the bare `tenant`/`org`
    # keys meant the inference never fired on a real practice: this repo's own
    # project.yaml carries `tenant_slug: david` / `org_id: org-empirica`, and
    # running `provision-practice --dry-run` from inside it still failed with
    # "couldn't be inferred from the current directory's .empirica/project.yaml"
    # — the documented behaviour ("run this from inside an existing practice to
    # inherit its tenant/org") was false for every practice except one this
    # command had provisioned itself.
    #
    # The bare keys stay as a fallback so practices provisioned by the old code
    # path keep resolving.
    tenant = data.get("tenant_slug") or data.get("tenant")
    org = data.get("org_id") or data.get("org")
    return tenant, org


def _provides_step(args, project_yaml: Path, dry_run: bool) -> dict:
    """Write the template's default provides_domains into project.yaml when it declares none (goal b15f79b9).

    The template is the one whose (type, domain) is exactly this practice's; project-register sends the list to Cortex's
    roster, which routes client- and prospect-facing write-ups by it (David, 2026-11-25).
    """
    step: dict = {"step": "provides-domains", "changed": False}
    from empirica.core.practice_templates import template_provides

    try:
        data = yaml.safe_load(project_yaml.read_text()) or {} if yaml else {}
    except Exception as e:
        return {**step, "error": f"project.yaml unreadable: {e}"}
    # The practice's stored type wins over the flags: re-provisioning with other flags does not change it (1.17.18 sweep).
    stored = data if isinstance(data, dict) else {}
    default = template_provides(
        stored.get("type") or getattr(args, "type", None), stored.get("domain") or getattr(args, "domain", None)
    )
    if not default:
        return step
    if not isinstance(data, dict) or "provides_domains" in data:
        return {**step, "note": "already declared"}
    from empirica.utils.yaml_cache import is_shared_repo

    if is_shared_repo(data):  # the tracked file is the repo's, not this clone's to rewrite (as _patch_project_yaml)
        return {**step, "note": "shared practice repo: declare provides_domains in the repo itself"}
    if dry_run:
        return {**step, "changed": True, "note": f"dry-run, would declare {', '.join(default)}"}
    data["provides_domains"] = default
    project_yaml.write_text(yaml.safe_dump(data, sort_keys=False))
    return {**step, "changed": True, "note": f"declared {', '.join(default)}"}


def _patch_project_yaml(
    project_yaml: Path, ai_id: str, tenant: str | None, org: str | None, substrate: str, dry_run: bool
) -> bool:
    """Write ai_id/tenant/org/substrate into project.yaml. Returns True if
    a change was made (False = already matched, clean no-op).

    Raw yaml read/write rather than ProjectConfig — that dataclass
    doesn't model tenant/org/substrate and would silently drop them on
    a round-trip (confirmed: empirica/config/project_config_loader.py).
    """
    if not yaml:
        raise RuntimeError("pyyaml required")
    data = yaml.safe_load(project_yaml.read_text()) or {}
    # Write the CANONICAL key names. Writing bare `tenant`/`org` is what made
    # this command the sole outlier in the repo — it minted practices whose
    # tenant/org were invisible to the ~24 modules that read `tenant_slug`/
    # `org_id`, including its own sibling inference. Two spellings for one fact
    # is the two-sources-of-truth class; there is now one.
    desired = {"ai_id": ai_id, "substrate": substrate}
    # A local practice has no tenant to name; writing None would read as "present" to code that checks the key.
    if tenant:
        desired["tenant_slug"] = tenant
    if org:
        desired["org_id"] = org
    from empirica.utils.yaml_cache import is_shared_repo

    shared = is_shared_repo(data)
    # A shared practice repo keeps each person's seat in their clone's untracked project.local.yaml, never in the
    # tracked file everyone pulls (goal cdc2e27c): a cloned shared repo gets its tenant there (goal 6e349146), and its
    # tracked identity (ai_id, org, substrate) is the repo's, not this person's to rewrite (goal c6a1fdca).
    person_tenant = desired.pop("tenant_slug", None) if shared else None
    if shared:
        desired = {}
    if person_tenant:
        from empirica.utils.yaml_cache import local_file

        local_yaml = local_file(project_yaml.parent)  # a worktree writes the main clone's file (goal c4714d29)
        try:
            local = yaml.safe_load(local_yaml.read_text()) or {} if local_yaml.exists() else {}
        except Exception:
            local = {}
        if isinstance(local, dict) and local.get("tenant_slug") == person_tenant:
            person_tenant = None  # this clone's seat already says so
    if shared and not dry_run:
        from empirica.cli.command_handlers.setup_claude_code import _ensure_local_ignored

        _ensure_local_ignored(project_yaml.parent.parent)  # every time: a seat file made by hand may lack the rule
    if all(data.get(k) == v for k, v in desired.items()) and not person_tenant:
        return False
    if dry_run:
        _narrate(
            f"  [dry-run] would write this clone's seat (tenant {person_tenant}) to {project_yaml.parent / 'project.local.yaml'}"
            if shared
            else f"  [dry-run] would patch {project_yaml}: {desired}"
        )
        return True
    changed = False
    if not all(data.get(k) == v for k, v in desired.items()):
        data.update(desired)
        project_yaml.write_text(yaml.safe_dump(data, default_flow_style=False, sort_keys=False))
        changed = True
    if person_tenant:
        from empirica.cli.command_handlers.setup_claude_code import _ensure_local_ignored, _write_local_person_keys

        changed = _write_local_person_keys(project_yaml.parent.parent, data, person_tenant, None) or changed
        _ensure_local_ignored(project_yaml.parent.parent)
    return changed


_GITIGNORE_RULES = (".empirica/*", "!.empirica/project.yaml")
_GITIGNORE_BLOCK = (
    "# Empirica keeps local state under .empirica/ (sessions database, transaction files).\n"
    "# Only the practice's identity is tracked, so a clone is the same practice.\n" + "\n".join(_GITIGNORE_RULES) + "\n"
)


def _gitignore_lines(proj_dir: Path) -> list[str]:
    try:
        return [line.strip() for line in (proj_dir / ".gitignore").read_text().splitlines()]
    except OSError:
        return []


def _gitignore_note(proj_dir: Path) -> str | None:
    """A line for the step when the existing .gitignore hides the whole directory, project.yaml included."""
    if any(line in (".empirica", ".empirica/", "/.empirica", "/.empirica/") for line in _gitignore_lines(proj_dir)):
        return (
            ".gitignore ignores all of .empirica, so project.yaml is not tracked and a clone will not keep this "
            "practice's identity; left as it is. To track it: replace that line with `.empirica/*` and add "
            "`!.empirica/project.yaml`"
        )
    return None


def _ensure_gitignore(proj_dir: Path, dry_run: bool) -> bool:
    """Ignore .empirica except project.yaml. Returns True when the file was (or, in a dry run, would be) written.

    Without it every file under .empirica shows as untracked, the sessions database included, and the one file a
    clone needs to stay the same practice is not singled out. An existing .gitignore keeps its lines; one that
    already ignores the whole directory is the person's choice and is not rewritten (`_gitignore_note` says so).
    """
    lines = _gitignore_lines(proj_dir)
    if all(rule in lines for rule in _GITIGNORE_RULES) or _gitignore_note(proj_dir):
        return False
    path = proj_dir / ".gitignore"
    if dry_run:
        _narrate(f"  [dry-run] would write {path}: {', '.join(_GITIGNORE_RULES)}")
        return True
    existing = path.read_text() if path.exists() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    path.write_text(existing + ("\n" if existing else "") + _GITIGNORE_BLOCK)
    return True


def _remote_answers(remote: str, proj_dir: Path) -> str | None:
    """None when git can read ``remote`` (an empty repository counts), else what git said. Never prompts: ssh is only told so
    when nothing is configured for it, because the setting would replace a person's own (``core.sshCommand``, GIT_SSH)."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "SSH_ASKPASS_REQUIRE": "never"}
    own = subprocess.run(["git", "config", "core.sshCommand"], cwd=proj_dir, capture_output=True, text=True).stdout
    if not own.strip() and not env.get("GIT_SSH") and not env.get("GIT_SSH_COMMAND"):
        env["GIT_SSH_COMMAND"] = "ssh -o BatchMode=yes -o ConnectTimeout=10"
    try:
        asked = subprocess.run(
            ["git", "ls-remote", remote],
            cwd=proj_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
            start_new_session=True,  # no terminal to ask on
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        return str(exc)
    return None if asked.returncode == 0 else " ".join(asked.stderr.split()) or f"git exit code {asked.returncode}"


def _wire_forgejo(proj_dir: Path, name: str, owner: str, host: str, dry_run: bool) -> tuple[bool, str | None]:
    """Add a forgejo backup remote + wire empirica sync to it. Idempotent: skips ``remote add`` if the remote exists.

    The repository must be there first: a remote wired to nothing was reported as a backup (2026-12-25). It is not created
    from here, because ``forgejo-publish`` creates on the server Cortex names, which need not be the ``host`` a person
    gave; the error says how to create it."""
    from empirica.core.redaction import redact_secrets

    def shown(text: str) -> str:
        return re.sub(r"(https?://)[^/@\s]+@", r"\1***@", redact_secrets(text))

    remote_url = f"{host}/{owner}/{name}.git"
    check = subprocess.run(["git", "remote", "get-url", "forgejo"], cwd=proj_dir, capture_output=True, text=True)
    wired = check.returncode == 0
    said = None if dry_run else _remote_answers("forgejo" if wired else remote_url, proj_dir)
    if said:
        where = check.stdout.strip() if wired else remote_url
        return False, (
            f"no backup confirmed: git cannot read {shown(where)} from here ({shown(said)[:200]}). Nothing was wired. If the "
            "repository exists, that is about access from this machine, such as an unknown host key or a missing sign-in. If it does "
            "not, create it there and run this again; or, for one on the server your Cortex uses, run "
            f"`empirica forgejo-publish {shlex.quote(str(proj_dir))}`, which creates it and pushes, and leaves nothing to run "
            "here (with --rotate when it answers that the project is already published: Cortex then creates it again)"
        )
    if not wired:
        ok, err = _run(["git", "remote", "add", "forgejo", remote_url], proj_dir, dry_run)
        if not ok:
            return False, err
    # These three act on the folder they run in. Without saying so they acted on the practice of the calling session when it had an
    # open transaction: its settings were changed and its notes pushed, and the new practice was reported as backed up.
    here = {"EMPIRICA_CWD_RELIABLE": "true"}
    ok, err = _run(["empirica", "sync-config", "notes_remote", "forgejo"], proj_dir, dry_run, here)
    if not ok:
        return False, err
    ok, err = _run(["empirica", "sync-config", "enabled", "true"], proj_dir, dry_run, here)
    if not ok:
        return False, err
    ok, err = _run(["empirica", "sync-push", "--remote", "forgejo"], proj_dir, dry_run, here)
    return ok, None if ok else f"the remote is wired, but the first push of notes failed: {shown(str(err))[:400]}"


def _add_to_cockpit_profile(
    profile: str,
    name: str,
    proj_dir: Path,
    dry_run: bool,
    failed: bool,
    pane_launch: str | None = None,
    pane_resume: str | None = None,
) -> dict:
    """The ``cockpit-profile`` step. Skipped, and said so, when an earlier step failed:
    a profile listing a practice that never came up would launch an empty pane."""
    from empirica.core.cockpit.launcher.config import (
        ProfileError,
        add_practice_to_profile,
        last_profile_write,
        profile_path,
    )

    launch = f"empirica cockpit launch --profile {profile}"
    try:
        target = profile_path(profile)
    except ProfileError as exc:
        return {"step": "cockpit-profile", "changed": False, "error": str(exc)}
    if failed:
        return {
            "step": "cockpit-profile",
            "changed": False,
            "note": "skipped: an earlier step failed",
            "launch": launch,
        }
    if dry_run:
        return {"step": "cockpit-profile", "changed": True, "note": f"dry-run, would add to {target}", "launch": launch}
    try:
        target, changed = add_practice_to_profile(profile, name, str(proj_dir), launch=pane_launch, resume=pane_resume)
    except ProfileError as exc:
        return {"step": "cockpit-profile", "changed": False, "error": str(exc)}
    note = str(target) if changed else f"already in {target}"
    if changed and last_profile_write().startswith("rewritten"):  # comments and unmodelled keys were not kept
        note = f"{target} rewritten"
        if last_profile_write() == "rewritten, backed up":
            note += f"; your previous version is in {target.with_suffix('.yaml.bak')}"
    return {"step": "cockpit-profile", "changed": changed, "note": note, "launch": launch}


def _program(command: str | None) -> str:
    """The program a pane command runs: its first word, without a directory."""
    try:
        words = shlex.split(command or "claude")
    except ValueError:
        words = (command or "claude").split()
    return os.path.basename(words[0]) if words else "claude"


def _pane_flags_error(
    profile: str | None, launch: str | None, resume: str | None, second_pane: str | None
) -> str | None:
    """Why the pane flags cannot be used as given, or None. They describe cockpit panes, so they need a profile; and the
    second pane is a second harness, not the first one again."""
    if (launch is not None or resume is not None or second_pane is not None) and not profile:
        return (
            "--launch/--resume/--second-pane say what the cockpit panes run and need --cockpit-profile; "
            "without it they would be ignored."
        )
    if second_pane and _program(second_pane) == _program(launch):
        return (
            f"--second-pane {second_pane!r} runs the same program as the practice's own pane ({_program(launch)}); "
            "a second pane is for a second harness, such as ecodex beside claude"
        )
    return None


def _add_second_pane(profile: str, name: str, proj_dir: Path, command: str, dry_run: bool, failed: bool) -> dict:
    """The ``cockpit-second-pane`` step: ``command`` as a second pane of the practice's window, in the same directory, under
    its own name (``<name>-<program>``) so it keeps its own identity and its own conversation."""
    from empirica.core.cockpit.launcher.config import ProfileError, add_practice_to_profile

    pane_name = f"{name}-{_program(command)}"
    step: dict = {"step": "cockpit-second-pane", "pane": pane_name}
    if failed:
        return {**step, "changed": False, "note": "skipped: an earlier step failed"}
    if dry_run:
        return {**step, "changed": True, "note": f"dry-run, would add {pane_name!r} beside {name!r}"}
    try:
        target, changed = add_practice_to_profile(profile, pane_name, str(proj_dir), launch=command, beside=name)
    except ProfileError as exc:
        return {**step, "changed": False, "error": str(exc)}
    return {**step, "changed": changed, "note": str(target) if changed else f"already in {target}"}


def _cockpit_steps(
    profile: str,
    name: str,
    proj_dir: Path,
    dry_run: bool,
    steps: list[dict],
    launch: str | None,
    resume: str | None,
    second_pane: str | None,
) -> str | None:
    """Append the cockpit-profile step, and the second-pane step when asked for, to ``steps``. Returns the launch command."""
    from empirica.core.cockpit.launcher.config import profile_without_windows

    if second_pane and profile_without_windows(profile):
        # Refused before anything is written: the main entry would be added and then the second pane would fail.
        steps.append(
            {
                "step": "cockpit-profile",
                "changed": False,
                "error": f"profile {profile!r} lists projects without windows (no groups:), so --second-pane has no window to "
                "share; add a groups: section to it, or provision without --second-pane",
            }
        )
        return None
    step = _add_to_cockpit_profile(
        profile,
        name,
        proj_dir,
        dry_run,
        failed=any(s.get("error") for s in steps),
        pane_launch=launch,
        pane_resume=resume,
    )
    steps.append(step)
    if second_pane:
        steps.append(
            _add_second_pane(profile, name, proj_dir, second_pane, dry_run, failed=any(s.get("error") for s in steps))
        )
    return step.get("launch")


def _print_human(name: str, proj_dir: Path, steps: list[dict], dry_run: bool, launch_command, any_error: bool) -> None:
    verb = "dry-run" if dry_run else "provisioned"
    print(f"{'❌' if any_error else '✅'} {name} {verb} at {proj_dir}")
    for s in steps:
        marker = "✗" if s.get("error") else ("·" if not s["changed"] else "✓")
        note = f" ({s['note']})" if s.get("note") else ""
        line = f"  {marker} {s['step']}{note}"
        if s.get("error"):
            line += f"  ⚠ {s['error']}"
        print(line)
    if launch_command and not any_error and not dry_run:
        print(f"\nLaunch your practices: {launch_command}")


def _resolve_substrate(args) -> str:
    """The substrate to record: an explicit --substrate, else `local` for a --no-cortex provision, else `cortex`.

    The roster documents substrate as cortex | git | local. --no-cortex used to skip only the Cortex POST while the
    parser pre-filled `cortex`, so a standalone practice was written down as a Cortex one (ecodex-lab).
    """
    explicit = getattr(args, "substrate", None)
    if explicit:
        return explicit
    return "local" if getattr(args, "no_cortex", False) else "cortex"


def _init_step(args, proj_dir: Path, project_yaml: Path, dry_run: bool) -> tuple[dict, str | None]:
    """Run project-init for a new practice, with the type, description and domain when given. Returns (step, error)."""
    project_type = getattr(args, "type", None)
    description = getattr(args, "description", None)
    domain = getattr(args, "domain", None)
    if project_yaml.exists():
        note = "already initialized"
        if project_type or description or domain:
            # Said, not dropped: a value the person passed must not vanish without a word.
            note += (
                "; --type, --description and --domain apply only when the practice is created and were not applied. "
                "Set them with `empirica project-update --type` or `empirica project-update --domain` in that directory"
            )
        return {"step": "project-init", "changed": False, "note": note}, None
    init_cmd = ["empirica", "project-init", "--output", "json"]
    if project_type:
        init_cmd += ["--type", project_type]
    if description:
        init_cmd += ["--project-description", description]
    if domain:
        init_cmd += ["--domain", domain]
    ok, err = _run(init_cmd, proj_dir, dry_run)
    if not ok:
        return {}, f"project-init failed: {err}"
    return {"step": "project-init", "changed": True}, None


def _gitignore_step(proj_dir: Path, dry_run: bool) -> dict:
    step: dict = {"step": "gitignore", "changed": _ensure_gitignore(proj_dir, dry_run)}
    note = _gitignore_note(proj_dir)
    if note:
        step["note"] = note
    return step


def _initial_commit_step(proj_dir: Path, dry_run: bool) -> dict:
    """An empty first commit when the practice repo has none, so git notes (the canonical log) can be written from the
    first artifact. project-init runs ``git init`` and commits nothing: on a fresh machine every artifact logged before the
    person's own first commit went to SQLite only (git_stored:false), and a rebuild from notes would lose it (goal
    db2cf3fa). Empty, so none of the person's files are committed for them; no git identity is invented."""
    step: dict = {"step": "initial-commit", "changed": False}
    top = (
        subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], cwd=proj_dir, capture_output=True, text=True, check=False
        ).stdout.strip()
        if proj_dir.is_dir()
        else ""
    )
    # Only the practice's own repo: a folder inside another repo resolves to that one, which is not ours to commit to.
    # project-init makes the repo and reports its own failure; in a dry run it has not run.
    if not top or Path(top).resolve() != proj_dir.resolve():
        return {**step, "note": "not its own git repository yet: nothing to commit to"}
    has_head = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"], cwd=proj_dir, capture_output=True, text=True, check=False
    )
    if has_head.returncode == 0:
        return step
    if dry_run:
        _narrate(f"[dry-run] would make an empty first commit in {proj_dir}")
        return {**step, "changed": True, "note": "dry-run: would make an empty first commit"}
    r = subprocess.run(
        ["git", "commit", "--allow-empty", "-q", "-m", "Initial commit (empirica provision-practice)"],
        cwd=proj_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    if r.returncode != 0:
        return {
            **step,
            "error": (r.stderr or r.stdout or "git commit failed").strip().splitlines()[-1],
            "hint": "set git's identity (`git config --global user.name ...` and `git config --global user.email ...`), "
            "then run this again: until the practice has a commit, nothing it logs reaches its git notes",
        }
    return {**step, "changed": True, "note": "empty first commit, so git notes can be written"}


def handle_provision_practice_command(args) -> int:
    """``empirica provision-practice <name> [options]``, or ``--from-protocol FILE`` for each practice a protocol lists."""
    if getattr(args, "from_org_map", False):  # first, so its refusal of a second source fires (1.17.21 sweep)
        return _provision_from_org_map(args)
    if getattr(args, "from_protocol", None):
        return _provision_from_protocol(args)
    if not getattr(args, "name", None):
        output = getattr(args, "output", "human")
        msg = "name the practice (NAME) or give --from-protocol FILE"
        print(json.dumps({"ok": False, "error": msg}) if output == "json" else f"❌ {msg}", file=sys.stderr)
        return 1
    return _provision_one(args)


def _registered_practice_dir(name: str) -> Path | None:
    """The directory of a practice already registered under ``name`` in the workspace registry, when it still exists;
    without it, provisioning a practice that lives outside ~/empirica made a second directory (goal b45387bd)."""
    import sqlite3

    db = Path.home() / ".empirica" / "workspace" / "workspace.db"
    if not db.exists():
        return None
    try:
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
            try:
                rows = conn.execute("SELECT name, trajectory_path, status FROM global_projects").fetchall()
            except sqlite3.OperationalError:  # an older registry without the status column
                rows = [(n, t, None) for n, t in conn.execute("SELECT name, trajectory_path FROM global_projects")]
    except sqlite3.Error:
        return None
    dirs: set[Path] = set()
    for _display, trajectory, status in rows:
        if not trajectory or (status or "active") == "archived":
            continue
        path = Path(trajectory)
        root = path.parent if path.name == ".empirica" else path  # legacy rows store the project root itself
        # The directory name only: `name` holds a display name (`Empirica`), and provisioning under a display name would
        # rewrite the practice's ai_id to it (goal d6a5f502, second pass).
        if root.name != name or not (root / ".empirica").is_dir():
            continue
        dirs.add(Path(os.path.realpath(root)))
    return dirs.pop() if len(dirs) == 1 else None  # two live directories under one name: do not guess


def _existing_ai_id(project_yaml: Path, name: str) -> str:
    """A registered practice's own ai_id, which reusing it must not rewrite (goal d6a5f502); ``name`` when unreadable."""
    try:
        return (yaml.safe_load(project_yaml.read_text()) or {}).get("ai_id") or name
    except Exception:
        return name


def _provision_one(args) -> int:
    """One practice.

    Idempotent — re-running is a clean no-op past whatever step already
    landed: dir exists -> skip mkdir, project.yaml exists -> skip
    project-init, values already match -> skip yaml patch, forgejo
    remote exists -> skip remote add (sync-config/push still run, both
    safe to repeat).
    """
    output = getattr(args, "output", "human")
    dry_run = bool(getattr(args, "dry_run", False))
    name = args.name

    if yaml is None:
        msg = "pyyaml required (pip install pyyaml)"
        print(json.dumps({"ok": False, "error": msg}) if output == "json" else f"❌ {msg}", file=sys.stderr)
        return 1

    base_path = Path(getattr(args, "base_path", None) or "~/empirica").expanduser()
    proj_dir = base_path / name
    registered = None if getattr(args, "base_path", None) else _registered_practice_dir(name)
    if registered is not None and registered != proj_dir:
        _narrate(
            f"  {name} is already registered at {registered}; provisioning it there (give --base-path to override)"
        )
        proj_dir = registered

    cwd = Path.cwd()
    inferred_tenant, inferred_org = _infer_tenant_org(cwd)
    tenant = getattr(args, "tenant", None) or inferred_tenant
    org = getattr(args, "org", None) or inferred_org
    substrate = _resolve_substrate(args)
    # Only when nothing was said: an explicit --substrate is kept, and a half-given address (`--org acme` alone) gets the
    # usual "name both" message rather than `acme.<user>` beside a server that answers as `local.<user>` (1.15.1 sweep).
    if not tenant and not org and substrate != "local" and not getattr(args, "substrate", None) and not _cortex_seat():
        # A first machine with no Cortex has no tenant or org to inherit: it is the local edition, addressed
        # local.<user>.<practice> by the local server (1.15.1). A Cortex seat still has to name or inherit them, and a
        # --no-cortex practice (no mailbox at all) stays unaddressed, as before.
        from empirica.core.mesh_endpoint import LOCAL_ORG, local_user

        tenant, org, substrate = tenant or local_user(), org or LOCAL_ORG, "local"

    profile = getattr(args, "cockpit_profile", None)
    launch_flag = getattr(args, "launch", None)
    resume_flag = getattr(args, "resume", None)
    second_pane = getattr(args, "second_pane", None)
    pane_error = _pane_flags_error(profile, launch_flag, resume_flag, second_pane)
    if pane_error:
        print(
            json.dumps({"ok": False, "error": pane_error}) if output == "json" else f"❌ {pane_error}", file=sys.stderr
        )
        return 1

    # A local (--no-cortex) practice has no tenant or org to name: a first-time standalone user has neither (David, 2026-10-24).
    if (not tenant or not org) and substrate != "local":
        msg = (
            "--tenant/--org not given and couldn't be inferred from the current "
            "directory's .empirica/project.yaml — pass them explicitly, or run "
            "this from inside an existing practice to inherit its tenant/org."
        )
        print(json.dumps({"ok": False, "error": msg}) if output == "json" else f"❌ {msg}", file=sys.stderr)
        return 1

    # project-init refuses an unknown domain too, but only after the directory below exists: refuse it first.
    from empirica.config.domain_registry import domain_refusal, known_domain_names

    domain_error = domain_refusal(getattr(args, "domain", None), known_domain_names())
    if domain_error:
        print(json.dumps({"ok": False, "error": domain_error}) if output == "json" else f"❌ {domain_error}")
        return 1

    steps: list[dict] = []

    dir_existed = proj_dir.exists()
    if not dir_existed:
        if not dry_run:
            proj_dir.mkdir(parents=True)
        steps.append({"step": "mkdir", "changed": True})
    else:
        steps.append({"step": "mkdir", "changed": False, "note": "already exists"})

    project_yaml = proj_dir / ".empirica" / "project.yaml"
    init_step, init_error = _init_step(args, proj_dir, project_yaml, dry_run)
    if init_error:
        print(
            json.dumps({"ok": False, "error": init_error, "steps": steps}) if output == "json" else f"❌ {init_error}"
        )
        return 1
    steps.append(init_step)

    if dry_run and not project_yaml.exists():
        steps.append({"step": "patch-project-yaml", "changed": True, "note": "dry-run, file not yet created"})
    else:
        ai_id = _existing_ai_id(project_yaml, name) if registered == proj_dir else name
        changed = _patch_project_yaml(
            project_yaml, ai_id=ai_id, tenant=tenant, org=org, substrate=substrate, dry_run=dry_run
        )
        steps.append({"step": "patch-project-yaml", "changed": changed})
        steps.append(_provides_step(args, project_yaml, dry_run))

    steps.append(_gitignore_step(proj_dir, dry_run))
    steps.append(_initial_commit_step(proj_dir, dry_run))

    steps.append(_local_server_step(args, proj_dir, dry_run))  # before registering, so registration reaches it
    steps.append(_embedding_model_step(args, dry_run))

    steps.append(_register_step(args, proj_dir, dry_run))

    forgejo_owner = getattr(args, "forgejo_owner", None)
    if forgejo_owner:
        forgejo_host = getattr(args, "forgejo_host", None)
        if not forgejo_host:
            steps.append(
                {
                    "step": "forgejo-backup-wired",
                    "changed": False,
                    "error": "--forgejo-owner set but no host: pass --forgejo-host "
                    "ssh://git@HOST:PORT or set EMPIRICA_FORGEJO_HOST",
                }
            )
        else:
            ok, err = _wire_forgejo(proj_dir, name, forgejo_owner, forgejo_host, dry_run)
            steps.append({"step": "forgejo-backup-wired", "changed": ok, "error": err})

    launch_command = (
        _cockpit_steps(profile, name, proj_dir, dry_run, steps, launch_flag, resume_flag, second_pane)
        if profile
        else None
    )

    any_error = any(s.get("error") for s in steps)
    payload = {
        "ok": not any_error,
        "name": name,
        "proj_dir": str(proj_dir),
        "tenant": tenant,
        "org": org,
        "substrate": substrate,
        "dry_run": dry_run,
        "steps": steps,
    }
    if launch_command:
        payload["launch_command"] = launch_command

    if output == "json":
        print(json.dumps(payload, indent=2))
        return 0 if not any_error else 1

    _print_human(name, proj_dir, steps, dry_run, launch_command, any_error)
    return 0 if not any_error else 1


# ── --from-protocol: Phase 6 from a workflow protocol file (goal 6e349146) ──────────────────────────────────────────────


def _pane_commands(practice: dict) -> tuple[str | None, str | None, bool]:
    """(--launch, --second-pane, wants a pane) for a practice's harness and model. A model applies to the practice's own
    pane: with both harnesses that is claude's."""
    harness = practice.get("harness") or "claude-code"
    model = practice.get("model")
    with_model = (lambda program: f"{program} --model {shlex.quote(model)}") if model else (lambda program: None)
    if harness == "none":
        return None, None, False
    if harness == "ecodex":
        return (with_model("ecodex") or "ecodex"), None, True
    if harness == "both":
        return with_model("claude"), "ecodex", True
    return with_model("claude"), None, True


#: Protocol fields that say where and as whom practices are set up. A stored profile is written by a person, so these come
#: from this command's flags and the sign-in, never from the file (cortex, prop_npmgug5zcja6pgvpco5vaiqunm): a profile
#: requests practices, it grants nothing.
_INFRASTRUCTURE_FIELDS = ("mesh", "cockpit_profile")


def _practice_args(args, practice: dict):
    """The provision-practice arguments for one protocol practice: the practice's own fields, then this command's flags.
    Tenant, org, Forgejo and the cockpit profile are this command's alone."""
    import argparse

    # When the protocol's cockpit section builds the whole profile, no practice appends itself to it
    profile = None if getattr(args, "_section_owns_profile", False) else getattr(args, "cockpit_profile", None)
    launch, second, wants_pane = _pane_commands(practice)
    values = dict(vars(args))
    values.update(
        name=practice["name"],
        from_protocol=None,
        from_org_map=False,
        only=None,
        output="json",
        type=practice.get("type") or getattr(args, "type", None),
        description=practice.get("description") or getattr(args, "description", None),
        domain=practice.get("domain") or getattr(args, "domain", None),
        cockpit_profile=profile if wants_pane else None,
        launch=launch if (profile and wants_pane) else None,
        second_pane=second if (profile and wants_pane) else None,
    )
    return argparse.Namespace(**values)


def _clone_step(practice: dict, proj_dir: Path, dry_run: bool, run=subprocess.run) -> dict | None:
    """Clone a shared practice repo the protocol names, when its directory does not exist yet; None when nothing to do."""
    repository = practice.get("repository")
    if not repository:
        return None
    if proj_dir.exists():
        if not (proj_dir / ".git").exists():  # an unrelated folder must not become the practice (goal c6a1fdca)
            return {"step": "clone", "changed": False, "error": f"{proj_dir} exists and is not a git clone"}
        return {"step": "clone", "changed": False, "note": "directory already exists"}
    if dry_run:
        _narrate(f"  [dry-run] would clone {repository} into {proj_dir}")
        return {"step": "clone", "changed": True, "note": "dry-run"}
    proj_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = run(["git", "clone", "--", repository, str(proj_dir)], capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:  # no git, or a clone that hangs
        return {"step": "clone", "changed": False, "error": f"{type(e).__name__}: {e}"}
    if result.returncode != 0:
        return {"step": "clone", "changed": False, "error": (result.stderr or result.stdout).strip()[-400:]}
    return {"step": "clone", "changed": True}


def _provision_captured(provision, practice_args) -> dict:
    """One practice's provisioning as its JSON report, whatever it printed and wherever: a refusal printed to stderr and an
    exception both come back as that practice's error, and the run goes on to the next (goal c6a1fdca)."""
    import contextlib
    import io

    class _Tee(io.StringIO):
        """Keeps what is written to stderr AND shows it: the dry-run narration and warnings go there."""

        def __init__(self, shown):
            super().__init__()
            self._shown = shown

        def write(self, text: str) -> int:
            self._shown.write(text)
            return super().write(text)

    out, err = io.StringIO(), _Tee(sys.stderr)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = provision(practice_args)
    except (Exception, SystemExit) as e:  # one practice failing must not lose the others' reports
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    payload: dict = {}
    for text in (out.getvalue(), err.getvalue()):
        try:
            parsed = json.loads(text)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            payload = parsed
            break
    if not payload:
        last = (err.getvalue() or out.getvalue()).strip().splitlines()
        payload = {"ok": False, "error": last[-1] if last else "provision-practice failed without a message"}
    payload["ok"] = bool(payload.get("ok")) and code == 0
    return payload


def _section_practices(args, chosen: list[dict], results: list[dict] | None = None) -> list[dict]:
    """The practices a cockpit section may show: each with its directory (the rule provisioning itself uses) and harness. With
    ``results``, only those that provisioned."""
    base = Path(getattr(args, "base_path", None) or "~/empirica").expanduser()
    came_up = None if results is None else {r["name"] for r in results if r.get("ok")}
    out = []
    for practice in chosen:
        if came_up is not None and practice["name"] not in came_up:
            continue
        registered = None if getattr(args, "base_path", None) else _registered_practice_dir(practice["name"])
        out.append(
            {
                "name": practice["name"],
                "path": str(registered or base / practice["name"]),
                "harness": practice.get("harness"),
                "model": practice.get("model"),
            }
        )
    return out


def _plan_cockpit_section(args, protocol: dict, chosen: list[dict]) -> tuple[bool, str | None]:
    """(the section builds the profile, a note when it does not). Raises SectionError or ProfileError for a request this
    command will not honour, before anything is provisioned. The file REQUESTS a layout: where it is written is this command's
    --cockpit-profile, never the file's."""
    from empirica.core.cockpit.launcher import from_section
    from empirica.core.cockpit.launcher.config import profile_path

    section = protocol.get("cockpit")
    if not section:
        return False, None
    profile = getattr(args, "cockpit_profile", None)
    if not profile:
        return (
            False,
            "the protocol's cockpit section was not applied: give --cockpit-profile NAME to say where it is written",
        )
    target = profile_path(profile)
    config, notes = from_section.build_config(section, _section_practices(args, chosen))
    if config is None:
        return False, "; ".join(notes)
    if target.exists():
        return False, (
            f"{target} exists and is left as it is: the cockpit section was not applied "
            "(each practice is still added to it, one by one)"
        )
    return True, None


def _write_cockpit_section(args, protocol: dict, chosen: list[dict], results: list[dict]) -> dict:
    """The cockpit-section step: the profile from the section, for the practices that came up. Never replaces a file."""
    from empirica.core.cockpit.launcher import from_section
    from empirica.core.cockpit.launcher.config import ProfileError, profile_path, validate_file, write_new_profile

    profile = args.cockpit_profile
    launch = f"empirica cockpit launch --profile {profile}"
    try:
        target = profile_path(profile)
        config, notes = from_section.build_config(protocol["cockpit"], _section_practices(args, chosen, results))
    except (ProfileError, from_section.SectionError) as exc:
        return {"step": "cockpit-section", "changed": False, "error": str(exc)}
    if config is None:
        return {"step": "cockpit-section", "changed": False, "note": "; ".join(notes)}
    if getattr(args, "dry_run", False):
        return {
            "step": "cockpit-section",
            "changed": True,
            "note": f"dry-run, would write {target}",
            "target": str(target),
            "launch": launch,
            "notes": notes,
        }
    try:
        write_new_profile(profile, config)
    except ProfileError as exc:
        return {"step": "cockpit-section", "changed": False, "error": str(exc)}
    errors, _warnings = validate_file(target)
    if errors:  # a file this step just wrote and cockpit would refuse: remove it rather than leave it
        target.unlink(missing_ok=True)
        return {
            "step": "cockpit-section",
            "changed": False,
            "error": "the written profile did not validate: " + "; ".join(errors[:3]),
        }
    return {
        "step": "cockpit-section",
        "changed": True,
        "note": str(target),
        "target": str(target),
        "launch": launch,
        "notes": notes,
    }


def _provision_from_protocol(args, provision=None) -> int:
    """Provision each practice a validated protocol lists (or those --only names), and report each one."""
    from empirica.core import workflow_protocol

    output = getattr(args, "output", "human")
    provision = provision or _provision_one

    def fail(msg: str, **extra) -> int:
        if output == "json":
            print(json.dumps({"ok": False, "error": msg, **extra}))
        else:
            print("\n".join([f"❌ {msg}", *(f"   {line}" for line in extra.get("problems") or [])]))
        return 1

    if getattr(args, "name", None):
        return fail("give NAME or --from-protocol, not both")
    protocol, problems = workflow_protocol.load(args.from_protocol)
    if problems or protocol is None:
        return fail(
            f"{args.from_protocol} is not a valid workflow protocol; nothing was provisioned", problems=problems
        )
    practices = protocol.get("practices") or []
    only = getattr(args, "only", None) or []
    unknown = sorted(set(only) - {p["name"] for p in practices})
    if unknown:
        return fail(f"--only names practices the protocol does not list: {', '.join(unknown)}")
    chosen = [p for p in practices if not only or p["name"] in only]
    from empirica.core.cockpit.launcher import from_section
    from empirica.core.cockpit.launcher.config import ProfileError

    try:
        owns, section_note = _plan_cockpit_section(args, protocol, chosen)
    except (from_section.SectionError, ProfileError) as exc:
        return fail(f"the protocol's cockpit section was refused: {exc}; nothing was provisioned")
    args._section_owns_profile = owns
    if not chosen:  # a valid protocol with no practices: checked, nothing to do
        print(
            json.dumps({"ok": True, "practices": [], "note": "valid; it lists no practices"})
            if output == "json"
            else "✅ valid; it lists no practices to provision"
        )
        return 0

    return _provision_listed(
        args,
        chosen,
        provision,
        source={
            "protocol": str(args.from_protocol),
            "ignored_from_protocol": [f for f in _INFRASTRUCTURE_FIELDS if f in protocol],
        },
        finish=(lambda results: _write_cockpit_section(args, protocol, chosen, results))
        if owns
        else (
            lambda _results: (
                {"step": "cockpit-section", "changed": False, "note": section_note} if section_note else None
            )
        ),
    )


def _provision_listed(args, chosen: list[dict], provision, source: dict, finish=None) -> int:
    """Provision each practice in ``chosen`` (a protocol's or an org map's), cloning a named repository first, and report
    each one; one failing never stops the rest."""
    output = getattr(args, "output", "human")
    base_path = Path(getattr(args, "base_path", None) or "~/empirica").expanduser()
    dry_run = bool(getattr(args, "dry_run", False))
    results = []
    for practice in chosen:
        result: dict = {"name": practice["name"]}
        registered = None if getattr(args, "base_path", None) else _registered_practice_dir(practice["name"])
        clone = _clone_step(practice, registered or base_path / practice["name"], dry_run)
        if clone and clone.get("error"):
            result.update(ok=False, steps=[clone])
            results.append(result)
            continue
        payload = _provision_captured(provision, _practice_args(args, practice))
        if clone:
            payload["steps"] = [clone, *payload.get("steps", [])]
        if practice.get("skills"):  # read each one before installing; nothing is installed here
            payload["suggested_skills"] = practice["skills"]
        results.append({**result, **payload})

    extra = finish(results) if finish else None
    ok = all(r.get("ok") for r in results) and not (extra and extra.get("error"))
    if output == "json":
        print(
            json.dumps(
                {"ok": ok, "dry_run": dry_run, **source, "practices": results, **({"cockpit": extra} if extra else {})},
                indent=2,
            )
        )
    else:
        _print_protocol_results(results, dry_run)
        if extra:
            print(f"{'❌' if extra.get('error') else '🖥 '} cockpit: {extra.get('error') or extra.get('note')}")
            if extra.get("launch") and extra.get("changed"):
                print(f"   {extra['launch']}")
        for skipped in source.get("skipped") or []:
            print(f"⏭  {skipped['name']}: {skipped['reason']}")
    return 0 if ok else 1


ORG_MAP_SCHEMA = Path(__file__).resolve().parents[2] / "schemas" / "org_map.schema.json"


def _fetch_org_map(args, http=None) -> tuple[dict | None, str | None, str | None]:
    """(org map, this member's Cortex user id, error) from GET /v1/orgs/me/map under this machine's sign-in for the org.

    Cortex gives a member their own functions and the org's shared practices (an admin, the whole map); an org without a
    map answers schema_version null. The map is checked against the vendored schema before anything is provisioned."""
    from empirica.cli.command_handlers.projects_commands import _resolve_cortex_config

    if http is None:
        from empirica.core.mesh_connect import _http_json as http
    url, bearer = _resolve_cortex_config(args, org_id=getattr(args, "org", None))
    if not (url and bearer):
        return None, None, "no Cortex sign-in on this machine: `empirica auth login` first"
    url = url.rstrip("/")
    status, me = http("GET", f"{url}/v1/users/me", bearer)
    if status >= 300 or not isinstance(me, dict):
        return None, None, f"could not read your account on Cortex ({status})"
    status, body = http("GET", f"{url}/v1/orgs/me/map", bearer)
    if status >= 300 or not isinstance(body, dict):
        from empirica.core.cortex_capability import unavailable_message

        return None, None, unavailable_message(status, body) or f"Cortex answered {status} for your org map"
    if not body.get("schema_version"):
        return None, None, "your org has no map on Cortex yet; nothing to provision"
    problems = _org_map_problems(body)
    if problems:
        return (
            None,
            None,
            "the org map does not match the schema this empirica knows (0.2.0): " + "; ".join(problems[:3]),
        )
    return body, str(me.get("user_id") or me.get("id") or "") or None, None


def _org_map_problems(org_map: dict) -> list[str]:
    import jsonschema

    schema = json.loads(ORG_MAP_SCHEMA.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)
    return [
        f"{'/'.join(str(p) for p in e.absolute_path) or '(root)'}: {e.message}" for e in validator.iter_errors(org_map)
    ]


def _org_map_practices(org_map: dict, user_id: str | None) -> tuple[list[dict], list[dict]]:
    """(practices to provision, skipped with the reason) from an org map: each of the member's functions' practices, then
    the org's shared practices, once each by name. A template gives type, domain and skills; the harness comes from the
    practice, else its function, else the org. Predicted practices are not provisioned, nor a function whose seat for this
    member is cloud (it runs on Cortex, not here), nor a function the member is not in (an admin's map holds them all)."""
    from empirica.core.practice_templates import templates

    catalog = templates()
    org = org_map.get("org") or {}
    chosen: list[dict] = []
    skipped: list[dict] = []
    seen: set[str] = set()

    def add(practice: dict, harness: str | None, seat: str | None) -> None:
        name = practice.get("name")
        if not name or name in seen:
            return
        seen.add(name)
        if practice.get("status") == "predicted":
            skipped.append({"name": name, "reason": "still predicted: confirm it on Cortex first"})
            return
        if seat == "cloud":
            skipped.append({"name": name, "reason": "your seat for it is in the cloud, not on this machine"})
            return
        template = catalog.get(practice.get("template") or "") or {}
        chosen.append(
            {
                "name": name,
                "type": template.get("type"),
                "domain": template.get("domain"),
                "description": practice.get("description") or template.get("for"),
                "repository": practice.get("repository"),
                "harness": practice.get("harness") or harness or org.get("default_harness"),
                "model": practice.get("model"),
                "skills": list(template.get("skills") or []),
            }
        )

    not_mine: list[tuple[str, dict]] = []
    for function in org_map.get("functions") or []:
        mine = next((m for m in function.get("members") or [] if m.get("user_id") == user_id), None)
        if mine is None:  # an admin's map holds every function; only the member's own provision here (1.17.21 sweep)
            not_mine += [(function.get("name") or "?", practice) for practice in function.get("practices") or []]
            continue
        seat = mine.get("seat_mode") or function.get("seat_mode") or org.get("default_seat_mode")
        for practice in function.get("practices") or []:
            add(practice, function.get("harness"), seat)
    for practice in org_map.get("shared_practices") or []:
        add(practice, None, org.get("default_seat_mode"))
    for function_name, practice in not_mine:
        name = practice.get("name")
        if name and name not in seen:
            seen.add(name)
            skipped.append({"name": name, "reason": f"in the {function_name} function, which you are not a member of"})
    return chosen, skipped


def _provision_from_org_map(args, provision=None, fetch=None) -> int:
    """Provision the practices the member's org map gives them (cd6a742d), through the same loop as a protocol."""
    output = getattr(args, "output", "human")

    def fail(msg: str) -> int:
        print(json.dumps({"ok": False, "error": msg}) if output == "json" else f"❌ {msg}")
        return 1

    if getattr(args, "name", None) or getattr(args, "from_protocol", None):
        return fail("give one of NAME, --from-protocol or --from-org-map")
    org_map, user_id, error = (fetch or _fetch_org_map)(args)
    if error or org_map is None:
        return fail(error or "no org map")
    practices, skipped = _org_map_practices(org_map, user_id)
    only = getattr(args, "only", None) or []
    unknown = sorted(set(only) - {p["name"] for p in practices} - {s["name"] for s in skipped})
    if unknown:
        return fail(f"--only names practices your org map does not give you: {', '.join(unknown)}")
    chosen = [p for p in practices if not only or p["name"] in only]
    source = {"org_map": org_map.get("schema_version"), "skipped": skipped}
    if not chosen:
        if output == "json":
            print(json.dumps({"ok": True, **source, "practices": []}))
        else:
            print("✅ your org map gives you no practice to provision here")
            for s in skipped:
                print(f"   skipped {s['name']}: {s['reason']}")
        return 0
    return _provision_listed(args, chosen, provision or _provision_one, source)


def _print_protocol_results(results: list[dict], dry_run: bool) -> None:
    for r in results:
        mark = "✅" if r.get("ok") else "❌"
        note = r.get("error") or next((s.get("error") for s in r.get("steps", []) if s.get("error")), "")
        print(f"{mark} {r['name']}" + (f": {note}" if note else "") + (" (dry run)" if dry_run else ""))
        if r.get("suggested_skills"):
            print(f"   suggested skills (read before installing): {', '.join(r['suggested_skills'])}")
    launch = next((r["launch_command"] for r in results if r.get("launch_command")), None)
    if launch and not dry_run:
        print(f"\nLaunch the cockpit: {launch}")
