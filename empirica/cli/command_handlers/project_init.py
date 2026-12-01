#!/usr/bin/env python3
"""
Project Init Command - Initialize Empirica in a new git repository

Creates per-project configuration files:
- .empirica/config.yaml (database paths, settings)
- .empirica/project.yaml (project metadata, BEADS settings)
- docs/SEMANTIC_INDEX.yaml (optional, documentation index template)

Usage:
    cd my-new-project
    git init
    empirica project-init

Author: Rovo Dev
Date: 2025-12-19
"""

import json
import logging
import os
import sys
from pathlib import Path

from empirica.core.project_types import PROJECT_TYPES, calibration_domain

logger = logging.getLogger(__name__)


def _ensure_project_row(db, project_id, name, description, git_url, project_type, tags, output_format):
    """Materialize a sessions.db ``projects`` row under ``project_id`` if it's missing.

    Repair-safe: on a fresh/empty sessions.db (a moved project, or a ``--project-id``
    link), the row for a known id won't exist — so create it under that EXACT id
    instead of leaving sessions.db without a projects row while project.yaml /
    workspace.db claim one (the "shadow UUID"). Non-fatal on error.
    """
    try:
        if not project_id or db.get_project(project_id):
            return
        db.create_project(
            name=name,
            description=description,
            repos=[git_url] if git_url else None,
            project_type=project_type,
            project_tags=tags if tags else None,
            project_id=project_id,
        )
        if output_format != "json":
            print(f"   🧬 Materialized sessions.db row under {project_id[:8]}...")
    except Exception:
        # workspace.db's trajectory_path upsert still self-heals the id there.
        pass


def _resolve_or_create_project(
    db, args, project_name, project_description, project_config_path, git_url, project_type, tags, output_format
):
    """Resolve existing project or create new one. Returns project_id."""
    # Explicit --project-id flag: materialize the sessions.db row under it (repair),
    # so a fresh DB doesn't end up id-less while project.yaml claims this id.
    explicit_id = getattr(args, "project_id", None)
    if explicit_id:
        _ensure_project_row(
            db, explicit_id, project_name, project_description, git_url, project_type, tags, output_format
        )
        if output_format != "json":
            print(f"   🔗 Linking to existing project: {explicit_id[:8]}...")
        return explicit_id

    # Check project.yaml for existing ID (the git-intrinsic source of truth). Reuse it
    # EVEN IF its sessions.db row is missing — materialize the row under it rather than
    # minting a fresh id (the repair-pass remint bug).
    if project_config_path.exists():
        try:
            from empirica.utils.yaml_cache import seat_project_id

            existing_id = seat_project_id(project_config_path.parent.parent)  # own copy (goal c4714d29)
            if existing_id:
                _ensure_project_row(
                    db, existing_id, project_name, project_description, git_url, project_type, tags, output_format
                )
                if output_format != "json":
                    print(f"   ♻️  Reusing existing project_id: {existing_id[:8]}...")
                return existing_id
        except Exception:
            pass

    # Check by name
    existing = db.projects.get_project_by_name(project_name)
    if existing:
        if output_format != "json":
            print(f"   ♻️  Found existing project by name: {existing['id'][:8]}...")
        return existing["id"]

    # Create new
    return db.create_project(
        name=project_name,
        description=project_description,
        repos=[git_url] if git_url else None,
        project_type=project_type,
        project_tags=tags if tags else None,
    )


def _register_project_in_workspace(
    project_id, project_name, project_description, git_root, git_url, project_config, output_format
):
    """Register project in global workspace.db. Non-fatal on failure."""
    try:
        import json as _json_ws

        from .workspace_init import _register_in_workspace_db

        ws_metadata = _json_ws.dumps(
            {
                k: project_config.get(k, d)
                for k, d in [
                    ("domain", ""),
                    ("classification", "internal"),
                    ("evidence_profile", "auto"),
                    ("languages", []),
                    ("contacts", []),
                    ("engagements", []),
                    ("edges", []),
                ]
            }
        )
        registered = _register_in_workspace_db(
            project_id=project_id,
            name=project_name,
            trajectory_path=str(git_root / ".empirica"),
            description=project_description,
            git_remote_url=git_url,
            project_type=project_config.get("type"),
            metadata=ws_metadata,
        )
        if output_format != "json":
            print(
                "   📋 Registered in workspace"
                if registered
                else "   📋 Not registered in the workspace registry (temporary directory)"
            )
    except Exception as e:
        logger.warning(f"Failed to register in workspace.db: {e}")


def _domain_from_prompt(answer: str, domains: list[str]) -> str:
    """A typed domain when it is a listed name, else "" with a line saying it was left unset."""
    answer = answer.strip().lower()
    if not answer or answer in domains:
        return answer
    print(f"   '{answer}' is not a domain; left unset (text that describes the project goes in a tag).")
    return ""


def _refuse_unknown_domain_flag(args, git_root, output_format) -> bool:
    """`--domain` must name a domain file. Checked before anything is created. True when init must stop."""
    from empirica.config.domain_registry import DomainRegistry, domain_refusal

    error = domain_refusal(getattr(args, "domain", None), DomainRegistry(project_path=git_root).list_domains())
    if not error:
        return False
    if output_format == "json":
        print(json.dumps({"ok": False, "error": error}))
    else:
        print(f"❌ {error}")
    return True


def default_project_name(git_root) -> str:
    """The practice's name: ``name`` from a tracked ``.empirica/project.yaml``, else the folder (goal dc55912b).

    Per-person clones (/srv/practices/<practice>/<person>) named every store after the person; project.yaml carries the
    practice's own name, tracked in git, so a fresh clone's store takes it.
    """
    try:
        import yaml

        data = yaml.safe_load((Path(git_root) / ".empirica" / "project.yaml").read_text(encoding="utf-8")) or {}
        name = data.get("name") if isinstance(data, dict) else None
        if isinstance(name, str) and name.strip():
            return name.strip()
    except Exception:
        pass
    return Path(git_root).name


def _collect_project_config_interactive(git_root) -> dict:
    """Collect project configuration via interactive prompts."""
    print("📋 Project Configuration\n")
    default_name = default_project_name(git_root)
    project_name = input(f"Project name [{default_name}]: ").strip() or default_name
    project_description = input("Project description (optional): ").strip() or None

    type_choices = "|".join(PROJECT_TYPES)
    type_input = input(f"\nProject type [{type_choices}] (blank = decide later): ").strip().lower()
    project_type = type_input if type_input in PROJECT_TYPES else None
    if type_input and project_type is None:
        print(f"   '{type_input}' is not a project type; left unclassified (set it with project-update --type).")

    from empirica.config.domain_registry import DomainRegistry

    domains = DomainRegistry(project_path=git_root).list_domains()
    project_domain = _domain_from_prompt(
        input(f"Domain [{'|'.join(domains)}] (blank = the project type's default): "), domains
    )
    ep_input = input("Evidence profile [code/prose/hybrid/auto] (auto): ").strip().lower()
    evidence_profile = ep_input if ep_input in ("code", "prose", "hybrid", "auto") else "auto"

    enable_beads = input("\nEnable BEADS issue tracking by default? [y/N]: ").strip().lower() in ("y", "yes")
    create_semantic_index = input("Create SEMANTIC_INDEX.yaml template? [y/N]: ").strip().lower() in ("y", "yes")

    return {
        "project_name": project_name,
        "project_description": project_description,
        "enable_beads": enable_beads,
        "create_semantic_index": create_semantic_index,
        "project_type": project_type,
        "project_domain": project_domain,
        "evidence_profile": evidence_profile,
        "classification": "internal",
        "languages": [],
        "tags": [],
    }


def _collect_project_config_from_args(args, git_root) -> dict:
    """Collect project configuration from CLI args (non-interactive)."""
    return {
        "project_name": getattr(args, "project_name", None) or default_project_name(git_root),
        "project_description": getattr(args, "project_description", None),
        "enable_beads": getattr(args, "enable_beads", False),
        "create_semantic_index": getattr(args, "create_semantic_index", False),
        "project_type": getattr(args, "type", None),
        "project_domain": getattr(args, "domain", None) or "",
        "evidence_profile": getattr(args, "evidence_profile", None) or "auto",
        "classification": getattr(args, "classification", None) or "internal",
        "languages": getattr(args, "languages", None) or [],
        "tags": getattr(args, "tags", None) or [],
    }


def _report_git_init_failure(exc, output_format):
    """Surface an actionable error when 'git init' fails.

    Sandboxed harnesses (e.g. ecodex) sometimes pre-mount .git/ read-only,
    so `git init` cannot write HEAD/config. The recovery is either to make
    the mount writable, or skip git as the anchor by passing --project-id
    (caller already has a workspace identity from prior provisioning).
    """
    cwd = Path.cwd()
    git_dir = cwd / ".git"
    likely_readonly_mount = git_dir.exists() and not os.access(git_dir, os.W_OK)

    stderr_raw = getattr(exc, "stderr", None) or ""
    if isinstance(stderr_raw, bytes):
        stderr_raw = stderr_raw.decode("utf-8", errors="replace")
    stderr = stderr_raw.strip()

    recovery = [
        "Supply --project-id <existing-uuid> to skip git init and use cwd as the anchor",
        "Make .git/ writable (fix the sandbox mount)",
        "Run project-init from a directory where git can create .git/",
    ]

    if output_format == "json":
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "git init failed",
                    "stderr": stderr,
                    "likely_cause": "read-only .git/ mount (sandboxed harness)"
                    if likely_readonly_mount
                    else "git init failed",
                    "recovery": recovery,
                },
                indent=2,
            )
        )
    else:
        print("❌ Failed to initialize git repository")
        if stderr:
            print(f"   git error: {stderr}")
        if likely_readonly_mount:
            print("\n   .git/ exists but is not writable — likely a sandboxed harness with a read-only mount.")
        print("\n   Recovery options:")
        for i, hint in enumerate(recovery, 1):
            print(f"   {i}. {hint}")


def _ensure_git_root(interactive, output_format, args=None):
    """Ensure we're in a git repo, optionally initializing one. Returns git_root or None."""
    from empirica.config.path_resolver import get_git_root

    git_root = get_git_root()
    if git_root:
        return git_root

    # Alternative path: --project-id supplied → caller has a workspace identity
    # from prior provisioning. Skip the git init dance and use cwd as the anchor.
    # Lets sandboxed harnesses (read-only .git mounts, etc.) bootstrap without
    # depending on local git writability.
    explicit_project_id = getattr(args, "project_id", None) if args else None
    if explicit_project_id:
        cwd = Path.cwd()
        if output_format != "json":
            print(f"   ⊙ No git root detected, but --project-id supplied — using cwd as anchor: {cwd}")
        return cwd

    import subprocess

    explicit_non_interactive = not interactive
    try:
        if interactive:
            response = input("Not in a git repository. Initialize one? [Y/n]: ").strip().lower()
            if response in ("n", "no"):
                print("Aborted. Run 'git init' manually, then try again.")
                return None
            subprocess.run(["git", "init"], check=True)
        elif output_format == "json" or explicit_non_interactive:
            subprocess.run(["git", "init"], capture_output=True, check=True)
    except subprocess.CalledProcessError as exc:
        _report_git_init_failure(exc, output_format)
        return None

    git_root = get_git_root()
    if not git_root:
        if output_format == "json":
            print(json.dumps({"ok": False, "error": "Not in a git repository"}))
        else:
            print("Error: Not in a git repository. Run 'git init' first.")
    return git_root


def _repair_missing_store(git_root, output_format):
    """Recreate a missing store for an initialised project. None if not applicable.

    A plain re-run of project-init used to refuse on "already initialized" even
    when the thing actually missing was the database: a moved checkout, a deleted
    `.empirica/sessions/`, or a newly pinned EMPIRICA_SESSION_DB. The only way
    out was `--force`, which rewrites project.yaml. This path touches no config:
    it creates the store and the projects row under the id project.yaml already
    carries. With no usable id there is nothing to repair against, so the caller
    falls back to the refusal and its `--force` hint.
    """
    import yaml

    from empirica.data.session_database import SessionDatabase

    db_path = _resolve_init_db_path(git_root)
    project_yaml = Path(git_root) / ".empirica" / "project.yaml"
    if db_path.exists() or not project_yaml.is_file():
        return None
    try:
        from empirica.utils.yaml_cache import with_person_overlay

        cfg = yaml.safe_load(project_yaml.read_text()) or {}
        cfg = with_person_overlay(cfg, project_yaml.parent) if isinstance(cfg, dict) else cfg  # own copy (c4714d29)
    except Exception:
        return None
    project_id = cfg.get("project_id") if isinstance(cfg, dict) else None
    if not project_id:
        return None

    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = SessionDatabase(db_path=str(db_path))
    try:
        _ensure_project_row(
            db,
            str(project_id),
            cfg.get("name") or Path(git_root).name,
            cfg.get("description"),
            _get_git_remote_url(),
            cfg.get("type"),
            cfg.get("tags"),
            output_format,
        )
        # _ensure_project_row swallows its own failures, so read the row back:
        # a repair that reports success over an empty store is the defect again.
        repaired = bool(db.get_project(str(project_id)))
    finally:
        db.close()

    result = {
        "ok": repaired,
        "repaired": "store",
        "project_id": str(project_id),
        "db_path": str(db_path),
        "message": (
            "Store was missing; recreated it under the existing project_id. project.yaml was not touched."
            if repaired
            else "Store was missing and could not be repaired: the projects row did not persist."
        ),
    }
    if output_format == "json":
        print(json.dumps(result, indent=2))
    else:
        print(("🔧 " if repaired else "❌ ") + result["message"])
        print(f"   Store: {db_path}")
        print(f"   Project ID: {project_id}")
    return result


def _check_already_initialized(config_path, args, output_format):
    """Check if Empirica is already initialized. Returns True if should abort."""
    if not config_path.exists() or getattr(args, "force", False):
        return False
    if output_format == "json":
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "Empirica already initialized in this repo",
                    "hint": "Use --force to reinitialize",
                },
                indent=2,
            )
        )
    else:
        print("❌ Empirica already initialized in this repo")
        print(f"   Config found: {config_path}")
        print("\nTip: Use --force to reinitialize")
    return True


def _get_git_remote_url():
    """Get git remote URL for repos field. Returns URL string or None."""
    import subprocess

    try:
        result = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True, text=True, timeout=5)
        return result.stdout.strip() if result.returncode == 0 else None
    except Exception:
        return None


def _derive_ai_id(git_root) -> str:
    """Derive the canonical ai_id from the project's basename.

    Strict-canonical convention: AIs are addressed by the **exact**
    directory basename — prefix kept. `empirica-cortex` stays
    `empirica-cortex`, not `cortex`. Short aliases live only in
    human-conversational layers (skills + system prompt); code paths
    use the full basename so cortex routing + ntfy event filtering
    line up.

    At project-init time project.yaml doesn't exist yet, so InstanceResolver
    falls through to basename derivation — same result as the prior local
    implementation, but routed through the single canonical resolver. See
    docs/architecture/AI_ID_AS_ANCHOR.md.

    Examples:
        ~/empirical-ai/empirica           → 'empirica'
        ~/empirical-ai/empirica-cortex    → 'empirica-cortex'
        ~/empirical-ai/empirica-extension → 'empirica-extension'
        ~/code/myproject                  → 'myproject'

    Cortex orchestration uses this id for target_claudes / source_claude
    routing. Peer AIs and the cockpit address each instance via this id.
    """
    from empirica.utils.session_resolver import InstanceResolver

    # Defensive: never return empty (would happen if basename is literally
    # 'empirica-' and resolver returns None or empty).
    return InstanceResolver.ai_id(project_path=str(git_root)) or "claude-code"


def _seed_claude_md(git_root):
    """A CLAUDE.md seed for a practice that has none; an existing one is never touched. Never fails the init."""
    try:
        from empirica.core.practice_facts import seed_claude_md

        return seed_claude_md(git_root)
    except Exception:
        return None


def _explicit_init_values(args) -> dict:
    """The project.yaml values this run was given on its command line: they win over the file on a --force re-init."""
    values = {
        "type": getattr(args, "type", None),
        "domain": getattr(args, "domain", None),
        "description": getattr(args, "project_description", None),
        "tags": getattr(args, "tags", None),
        "languages": getattr(args, "languages", None),
    }
    return {key: value for key, value in values.items() if value}


def _merge_preserving_existing(template: dict, existing: dict, explicit: dict | None = None) -> dict:
    """Merge a freshly-built project.yaml ``template`` with an ``existing`` one so
    hand-set / provisioning-written keys survive a ``--force`` repair re-init.

    Existing values WIN; the template only fills in keys the existing config lacks.
    This is what stops ``project-init --force`` from silently clobbering curated
    identity fields (org_id, tenant_slug, canonical_seat, mesh_id_prefix, remotes,
    rich description). An empty ``existing`` (fresh init) returns the template as-is.
    """
    if not existing:
        return template
    # A value given on this run's command line is the person's intent now; dropping it while reporting success was the defect.
    return {**template, **existing, **(explicit or {})}


def _build_project_config(config_input, git_root, git_url):
    """Build the project.yaml config dict from collected inputs."""
    from datetime import datetime

    project_name = config_input["project_name"]
    languages = config_input["languages"]
    if not languages:
        languages = _auto_detect_languages(git_root)

    project_config = {
        "version": "2.0",
        "name": project_name,
        "description": config_input["project_description"] or f"{project_name} project",
        "project_id": None,
        "ai_id": _derive_ai_id(git_root),
        **({"type": config_input["project_type"]} if config_input["project_type"] else {}),
        "domain": config_input["project_domain"],
        "classification": config_input["classification"],
        "status": "active",
        "evidence_profile": config_input["evidence_profile"],
        "languages": languages,
        "tags": config_input["tags"],
        "created_at": datetime.now().strftime("%Y-%m-%d"),
        "created_by": os.environ.get("USER", "unknown"),
    }
    if git_url:
        project_config["repository"] = git_url
    project_config.update(
        {
            "contacts": [],
            "engagements": [],
            "edges": [],
            "beads": {"default_enabled": config_input["enable_beads"]},
            "subjects": {},
            "auto_detect": {"enabled": True, "method": "path_match"},
            "domain_config": {},
            "calibration_weights": _seed_calibration_weights(config_input["project_type"]),
        }
    )
    return project_config


def _create_semantic_index_template(git_root, project_name):
    """Create SEMANTIC_INDEX.yaml template. Returns path or None."""
    import yaml

    docs_dir = git_root / "docs"
    docs_dir.mkdir(exist_ok=True)
    semantic_index_path = docs_dir / "SEMANTIC_INDEX.yaml"

    template = {
        "version": "2.0",
        "project": project_name,
        "index": {
            "README.md": {
                "tags": ["readme", "getting-started"],
                "concepts": ["Project overview"],
                "questions": ["What is this project?"],
                "use_cases": ["new_user_onboarding"],
            }
        },
        "total_docs_indexed": 1,
        "last_updated": "2025-12-19",
        "coverage": {"core_concepts": 1, "quickstart": 0, "architecture": 0, "api": 0},
    }
    with open(semantic_index_path, "w") as f:
        yaml.dump(template, f, default_flow_style=False, sort_keys=False)
    return semantic_index_path


def _format_init_output(
    output_format,
    project_id,
    project_name,
    git_root,
    config_path,
    project_config_path,
    semantic_index_path,
    enable_beads,
    create_semantic_index,
    reused_existing,
    claude_md=None,
):
    """Format and print the project-init output."""
    if output_format == "json":
        result = {
            "ok": True,
            "project_id": project_id,
            "project_name": project_name,
            "git_root": str(git_root),
            "reused_existing": reused_existing,
            "files_created": {
                "config": str(config_path),
                "project_config": str(project_config_path),
                "semantic_index": str(semantic_index_path) if semantic_index_path else None,
                "claude_md": str(claude_md) if claude_md else None,
            },
            "beads_enabled": enable_beads,
            "message": "Empirica initialized successfully" + (" (reused existing project)" if reused_existing else ""),
        }
        print(json.dumps(result, indent=2))
    else:
        print("\n✅ Empirica initialized successfully!\n")
        print("📁 Files created:")
        print(f"   • {config_path.relative_to(git_root)}")
        print(f"   • {project_config_path.relative_to(git_root)}")
        if semantic_index_path:
            print(f"   • {semantic_index_path.relative_to(git_root)}")
        if claude_md:
            print(
                f"   • {claude_md.relative_to(git_root)}  (this practice's own instructions: fill each section with your AI)"
            )

        print(f"\n🆔 Project ID: {project_id}")
        print(f"📦 Project Name: {project_name}")
        if enable_beads:
            print("🔗 BEADS: Enabled by default")

        print("\n📋 Next steps:")
        if enable_beads:
            print("   1. Initialize BEADS issue tracking:")
            print("      bd init")
            print("   2. Create your first session:")
            print("      empirica session-create --ai-id myai")
            print("   3. Create goals (BEADS will auto-link):")
            print("      empirica goals-create --objective '...' --success-criteria '...'")
        else:
            print("   1. Create your first session:")
            print("      empirica session-create --ai-id myai")
            print("   2. Start working with epistemic tracking:")
            print("      empirica preflight-submit <assessment.json>")

        if create_semantic_index:
            print("\n📖 Semantic index template created!")
            print("   Edit docs/SEMANTIC_INDEX.yaml to add your documentation metadata")


def _resolve_init_db_path(git_root):
    """Where this project's row belongs: the pinned store if one is set, else local.

    Returns a Path. `EMPIRICA_SESSION_DB` is the documented override and the one
    tests, CI and Docker use; the project-local path is the default for a normal
    checkout.
    """
    import os
    from pathlib import Path

    env_db = (os.environ.get("EMPIRICA_SESSION_DB") or "").strip()
    if env_db:
        return Path(env_db)
    return Path(git_root) / ".empirica" / "sessions" / "sessions.db"


def handle_project_init_command(args):
    """CLI entry for project-init. Returns an exit code, not the result dict.

    run_project_init prints its own result. A dict returned here would be
    printed a SECOND time by the dispatcher, so `--output json` emitted two
    documents and broke every json.load consumer.
    """
    return 0 if run_project_init(args) else 1


def _shared_practice_init_refusal(args, git_root, project_config_path) -> str | None:
    """Why project-init must write nothing in a shared practice, or None (goal c4714d29). Only project-register, by
    asking Cortex, can say whose an id is: an id named on the command line is nobody's proof, and a clone whose copy is
    not recorded yet has none to keep."""
    from empirica.utils.yaml_cache import (
        is_shared_repo,
        load_yaml_cached,
        seat_project_id,
        shared_seat_unrecorded,
        unreadable_shared,
    )

    if unreadable_shared(project_config_path.parent):
        return "this shared practice's project.yaml does not parse (a merge left conflict markers?): fix it, then retry"
    explicit = getattr(args, "project_id", None)
    if explicit and is_shared_repo(load_yaml_cached(project_config_path)) and explicit != seat_project_id(git_root):
        return "in a shared practice your copy is settled by `empirica project-register`, not --project-id"
    if shared_seat_unrecorded(git_root):
        return "this is a shared practice and your copy is not recorded yet: run `empirica project-register`"
    return None


def _init_refusal(message: str, output_format: str) -> None:
    """Print why project-init wrote nothing, in the requested format."""
    print(json.dumps({"ok": False, "error": message}) if output_format == "json" else f"❌ {message}")


def run_project_init(args, emit_result=True):
    """Initialize Empirica in a repo. Returns the result dict, or None on failure.

    emit_result=False leaves the success output to the caller: session-create
    --auto-init prints one document of its own, and project-init's would make two.
    """
    try:
        import yaml

        from empirica.config.path_resolver import create_default_config, ensure_empirica_structure
        from empirica.data.session_database import SessionDatabase

        explicit_non_interactive = getattr(args, "non_interactive", False)
        has_tty = sys.stdin.isatty() if hasattr(sys.stdin, "isatty") else False
        output_format = getattr(args, "output", "default")
        interactive = not explicit_non_interactive and has_tty and output_format != "json"

        git_root = _ensure_git_root(interactive, output_format, args)
        if not git_root:
            return None

        config_path = git_root / ".empirica" / "config.yaml"
        if config_path.exists() and not getattr(args, "force", False):
            repaired = _repair_missing_store(git_root, output_format)
            if repaired is not None:
                return repaired if repaired["ok"] else None
        if _check_already_initialized(config_path, args, output_format):
            return None
        if _refuse_unknown_domain_flag(args, git_root, output_format):
            return None

        if output_format != "json":
            print("🚀 Initializing Empirica in this repository...")
            print(f"   Git root: {git_root}\n")

        ensure_empirica_structure()
        create_default_config()

        if interactive and output_format != "json":
            config_input = _collect_project_config_interactive(git_root)
        else:
            config_input = _collect_project_config_from_args(args, git_root)

        git_url = _get_git_remote_url()
        project_config_path = git_root / ".empirica" / "project.yaml"

        # Preserve hand-set / provisioning-written fields on --force re-init (a repair,
        # not a fresh init). _build_project_config produces a generic scaffold; blindly
        # writing it silently clobbers curated identity fields (org_id, tenant_slug,
        # canonical_seat, mesh_id_prefix, remotes, rich description). Merge so existing
        # values WIN and the template only fills genuinely-missing keys. Fresh inits have
        # no existing project.yaml, so this is a no-op there.
        refusal = _shared_practice_init_refusal(args, git_root, project_config_path)
        if refusal:
            _init_refusal(refusal, output_format)
            return None
        existing_config = {}
        if project_config_path.exists():
            try:
                with open(project_config_path) as f:
                    existing_config = yaml.safe_load(f) or {}
            except Exception:
                existing_config = {}

        project_config = _merge_preserving_existing(
            _build_project_config(config_input, git_root, git_url),
            existing_config,
            explicit=_explicit_init_values(args),
        )

        with open(project_config_path, "w") as f:
            yaml.dump(project_config, f, default_flow_style=False, sort_keys=False)

        # The project-local store is the right default — a store belongs to one
        # project — but EMPIRICA_SESSION_DB has to win when it is set, because
        # every other verb honours it and the project's own config.yaml
        # advertises it as an override. Without this, `project-init` wrote the
        # projects row into one database while session-create, finding-log and
        # goals-* read another: the project existed nowhere they could see it,
        # which is the root of several first-run failures.
        db_path = _resolve_init_db_path(git_root)
        db = SessionDatabase(db_path=str(db_path))
        reused_existing = False

        project_name = config_input["project_name"]
        project_description = config_input["project_description"]
        project_id = _resolve_or_create_project(
            db,
            args,
            project_name,
            project_description,
            project_config_path,
            git_url,
            config_input["project_type"],
            config_input["tags"],
            output_format,
        )

        from empirica.utils.yaml_cache import with_seat_project_id

        try:
            # This clone's id: its own `owners` entry in a shared repo, never the top-level id (goal c4714d29).
            project_config = with_seat_project_id(project_config, project_config_path.parent, project_id)
        except ValueError as e:
            db.close()
            _init_refusal(str(e), output_format)
            return None
        with open(project_config_path, "w") as f:
            yaml.dump(project_config, f, default_flow_style=False, sort_keys=False)
        db.close()
        from .project_update import _write_practice_facts

        _write_practice_facts(git_root)
        claude_md = _seed_claude_md(git_root)

        _register_project_in_workspace(
            project_id, project_name, project_description, git_root, git_url, project_config, output_format
        )

        semantic_index_path = None
        if config_input["create_semantic_index"]:
            semantic_index_path = _create_semantic_index_template(git_root, project_name)

        if emit_result:
            _format_init_output(
                output_format,
                project_id,
                project_name,
                git_root,
                config_path,
                project_config_path,
                semantic_index_path,
                config_input["enable_beads"],
                config_input["create_semantic_index"],
                reused_existing,
                claude_md=claude_md,
            )

        return {
            "ok": True,
            "project_id": project_id,
            "project_name": project_name,
            "git_root": str(git_root),
        }

    except Exception as e:
        from ..cli_utils import handle_cli_error

        handle_cli_error(e, "Project init", getattr(args, "verbose", False))
        return None


def _seed_calibration_weights(project_type: str) -> dict:
    """Generate default per-phase per-vector calibration weights for a project type.

    These are Tier 2 static defaults seeded at project-init. They provide
    sensible starting weights based on domain and phase until the dynamic
    EMA adaptation (empirica-extended) refines them from actual calibration gaps.

    Based on evidence from 478 grounded verifications showing:
    - Noetic phase: generally well-calibrated, execution vectors irrelevant
    - Praxic phase: systematically overestimates know/context/completion,
      underestimates uncertainty/impact
    """
    # The project type's calibration domain comes from the one module, shared with POSTFLIGHT.
    domain = calibration_domain(project_type)

    # Base noetic weights: investigation phase — execution vectors low
    noetic_base = {
        "know": 1.0,
        "context": 0.8,
        "signal": 0.9,
        "uncertainty": 1.0,
        "do": 0.3,
        "change": 0.2,
        "state": 0.3,
        "completion": 0.5,
        "impact": 0.3,
        "clarity": 0.7,
        "coherence": 0.6,
        "density": 0.4,
    }

    # Base praxic weights: from calibration gap evidence
    praxic_base = {
        "know": 1.0,
        "completion": 1.0,
        "context": 1.0,
        "impact": 0.9,
        "uncertainty": 0.8,
        "change": 0.8,
        "do": 0.7,
        "clarity": 0.7,
        "coherence": 0.7,
        "signal": 0.4,
        "density": 0.4,
        "state": 0.6,
    }

    # Domain-specific adjustments
    if domain == "software":
        praxic_base["change"] = 0.9  # code changes matter more
        praxic_base["state"] = 0.7  # environment awareness
    elif domain == "consulting":
        praxic_base["clarity"] = 0.9  # communication clarity critical
        noetic_base["context"] = 1.0  # client context essential
    elif domain == "research":
        noetic_base["signal"] = 1.0  # signal detection critical
        praxic_base["completion"] = 0.6  # open-ended work
    elif domain == "operations":
        praxic_base["state"] = 0.9  # system state awareness
        praxic_base["change"] = 0.9  # change tracking critical

    return {"noetic": noetic_base, "praxic": praxic_base}


def _auto_detect_languages(git_root: Path) -> list:
    """Auto-detect programming languages from build/config files."""
    detected = []
    indicators = {
        "python": ["pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile"],
        "typescript": ["tsconfig.json"],
        "javascript": ["package.json"],
        "go": ["go.mod"],
        "rust": ["Cargo.toml"],
        "java": ["pom.xml", "build.gradle", "build.gradle.kts"],
        "ruby": ["Gemfile"],
        "php": ["composer.json"],
        "c#": ["*.csproj", "*.sln"],
        "swift": ["Package.swift"],
        "r": ["DESCRIPTION", ".Rproj"],
    }
    for lang, files in indicators.items():
        for pattern in files:
            if "*" in pattern:
                if list(git_root.glob(pattern)):
                    detected.append(lang)
                    break
            elif (git_root / pattern).exists():
                detected.append(lang)
                break
    # Don't duplicate: if typescript detected, don't also add javascript from package.json
    if "typescript" in detected and "javascript" in detected:
        detected.remove("javascript")
    return detected
