"""Every reader that used to take project.yaml's top-level id gives a member's clone its OWN copy (goal c4714d29).

Before, a member's clone of a shared practice read the owner's id from the tracked file: sessions pinned to it,
`projects-unregister --purge` targeted it, doctor's scrub-secrets swept its collection. Each reader below is driven
from a member's clone (owners lists both, project.local.yaml says francisco) and must answer francisco's copy; from an
unregistered member's clone (owners lists only david) it must answer nothing, never david's id.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

from empirica.utils import yaml_cache

DAVID, FRANCISCO = "d0000000-0000-4000-8000-00000000000d", "f0000000-0000-4000-8000-00000000000f"
HOOKS = Path(__file__).resolve().parents[1] / "empirica" / "plugins" / "claude-code-integration" / "hooks"


def _clone(tmp_path: Path, owners: dict) -> Path:
    emp = tmp_path / ".empirica"
    emp.mkdir(parents=True)
    tracked = {"name": "empirica-consult", "ai_id": "empirica-consult", "seats": "per-clone", "project_id": DAVID}
    (emp / "project.yaml").write_text(yaml.safe_dump({**tracked, "owners": owners}))
    (emp / "project.local.yaml").write_text(yaml.safe_dump({"tenant_slug": "francisco"}))
    yaml_cache.clear_cache()
    return tmp_path


def _hook(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), HOOKS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _readers():
    from empirica.api import daemon_project
    from empirica.cli.command_handlers import doctor, project_bootstrap, projects_commands, session_create
    from empirica.core import identity_migration, mesh_connect

    return {
        "unregister target": lambda root: projects_commands._resolve_project_id_from_yaml(),
        "bulk register": lambda root: projects_commands._manifest_project_id(root),
        "doctor scrub/qdrant": lambda root: doctor._project_id_of(root),
        "session binding": lambda root: session_create._read_cwd_project_yaml()[0],
        "bootstrap via cwd": lambda root: project_bootstrap._resolve_project_via_cwd(),
        "mesh connect": lambda root: (mesh_connect.practice_of(str(root)) or {}).get("project_id"),
        "identity migration": lambda root: identity_migration._read_yaml_project_id(root),
        "daemon": lambda root: daemon_project._read_project_yaml(root).get("project_id"),
        "pre-compact hook": lambda root: _hook("pre-compact")._practice_project_id(root),
    }


READERS = list(_readers())


@pytest.mark.parametrize("reader", READERS)
def test_a_member_reads_their_own_copy(reader, tmp_path, monkeypatch):
    root = _clone(tmp_path, {"david": DAVID, "francisco": FRANCISCO})
    monkeypatch.chdir(root)
    assert _readers()[reader](root) == FRANCISCO


@pytest.mark.parametrize("reader", READERS)
def test_an_unregistered_member_never_reads_the_owners_id(reader, tmp_path, monkeypatch):
    root = _clone(tmp_path, {"david": DAVID})
    monkeypatch.chdir(root)
    assert _readers()[reader](root) != DAVID
