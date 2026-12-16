"""`empirica history-import --from <old practice>`: copy your local history from an old practice into this one (goal f357ecf4).

The engine and its rules are empirica.core.history_import. This handler finds both practices' stores and identities from
their .empirica/project.yaml, previews by default, and says what is left to do afterwards (search indexing; git notes are
not copied).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import yaml


def _practice(path: Path) -> dict[str, Any]:
    """The practice at or above ``path``: its root, project_id, ai_id and live store."""
    from empirica.utils.yaml_cache import _practice_root

    found = _practice_root(path)  # never past a nested repo's root (goal c4714d29)
    for root in (found,) if found else ():
        project_yaml = root / ".empirica" / "project.yaml"
        if project_yaml.exists():
            from empirica.utils.yaml_cache import with_person_overlay

            data = yaml.safe_load(project_yaml.read_text(encoding="utf-8")) or {}
            if isinstance(data, dict):  # this clone's own copy in a shared repo (goal c4714d29)
                data = with_person_overlay(data, project_yaml.parent)
            pid = data.get("project_id")
            if not pid:
                raise ValueError(f"{project_yaml} has no project_id")
            return {
                "root": root,
                "project_id": str(pid),
                "ai_id": str(data.get("ai_id") or root.name),
                "store": root / ".empirica" / "sessions" / "sessions.db",
            }
    raise ValueError(f"no Empirica practice at or above {path} (no .empirica/project.yaml)")


def _print_human(result, source, target, apply) -> None:
    total = sum(result["tables"].values())
    verb = "Copied" if apply else "Would copy"
    print(f"{verb} {total} rows from {source['ai_id']} ({source['root']}) into {target['ai_id']} ({target['root']})")
    print(
        f"   artifacts of project {source['project_id']} (types: {result['types']}); "
        + (f"calibration of {source['ai_id']}'s own sessions" if result["calibration"] else "no calibration")
    )
    for name, n in sorted(result["tables"].items(), key=lambda kv: -kv[1]):
        if n:
            print(f"   {name}: {n}")
    if result.get("under_old_project_id"):
        n = sum(result["under_old_project_id"].values())
        print(
            f"   ⚠️  {n} rows in this practice still carry the old project_id {source['project_id']}: it was re-keyed over its"
            " old store, so they are kept and never get the new id. Start it on a fresh store (move"
            " .empirica/sessions/sessions.db aside, `project-init --force --project-id <new id>`), then import again. Work"
            " already written under the new id stays in the store you moved aside: ask before moving it if there is any."
        )
    if result["kept_in_target"]:
        print(f"   kept (already in this practice, not overwritten): {sum(result['kept_in_target'].values())} rows")
    if result["left_behind"]:
        print("   left behind (other projects, other practitioners, types not chosen, derived models):")
        for name, n in sorted(result["left_behind"].items(), key=lambda kv: -kv[1]):
            print(f"      {name}: {n}")
    if result["not_copied"]:
        print(f"   ⚠️  not copied, refused by this practice's schema (constraint or clash): {result['not_copied']}")
    if result["columns_not_in_target"]:
        print(
            f"   ⚠️  columns this practice's store lacks (their values are not copied): {result['columns_not_in_target']}"
        )
    if result["missing_in_target"]:
        print(f"   ⚠️  not copied, this practice has no such table: {result['missing_in_target']}")
    if result.get("backup"):
        print(f"   backup of this practice's store: {result['backup']}")
    for step in result["next"]:
        print(f"→ {step}")


def handle_history_import_command(args) -> int:
    from empirica.core.history_import import copy_history

    output = getattr(args, "output", "human")
    apply = bool(getattr(args, "apply", False))
    try:
        source = _practice(Path(args.from_path).expanduser().resolve())
        target = _practice(Path(getattr(args, "into", None) or Path.cwd()).expanduser().resolve())
        if source["root"] == target["root"]:
            raise ValueError("--from names this practice; run it from the practice you are copying INTO")
        result = copy_history(
            source["store"],
            target["store"],
            old_project_id=source["project_id"],
            new_project_id=target["project_id"],
            old_ai_id=source["ai_id"],
            new_ai_id=target["ai_id"],
            apply=apply,
            types=({t.strip() for t in args.types.split(",") if t.strip()} if getattr(args, "types", None) else None),
            include_calibration=not getattr(args, "no_calibration", False),
        )
    except (ValueError, FileNotFoundError, sqlite3.Error) as e:  # a locked store or a schema the copy cannot read
        if output == "json":
            print(json.dumps({"ok": False, "error": str(e)}))
        else:
            print(f"❌ {e}", file=sys.stderr)
        return 1

    result.update(
        {
            "ok": True,
            "from": {k: str(source[k]) for k in ("root", "project_id", "ai_id")},
            "into": {k: str(target[k]) for k in ("root", "project_id", "ai_id")},
            "next": (
                ["empirica project-embed  (index the copied artifacts for project-search)"]
                if apply
                else ["re-run with --apply to copy"]
            )
            + ["git notes were not copied: the old repo keeps them"]
            + (
                [
                    "rows here still carry the old project_id (re-keyed over the old store): move .empirica/sessions/"
                    "sessions.db aside, run project-init --force --project-id <new id>, then import again"
                ]
                if result.get("under_old_project_id")
                else []
            ),
        }
    )
    if output == "json":
        print(json.dumps(result, indent=2, default=str))
        return 0
    _print_human(result, source, target, apply)
    return 0
