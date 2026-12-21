"""Two Cortex source contracts of 21 Dec 2026 (David's rulings, via workspace and cortex):

- ai_generated: a source registered from `source-add --praxic` (output the AI produced) carries `ai_generated: true` on
  POST /v1/sources/register; a --noetic source (one that was read) never does (cortex 1c72a7101).
- visibility 'people': shared with named people of the same org. Sources only; it syncs like 'shared' (register, push
  the body), and core never widens it (cortex a516b40d3). Who is named stays in Cortex.
"""

from __future__ import annotations

import json
import urllib.request
from types import SimpleNamespace

import pytest

from empirica.cli.command_handlers.artifact_log_commands import (
    _register_shared_source_if_applicable,
    _register_source_in_cortex,
)
from empirica.data.artifact_fields import value_problems
from empirica.data.visibility import normalize_source_visibility, normalize_visibility, source_reaches_cortex

IDENTITY = {"content_hash": "sha256:abc", "size_bytes": 1, "canonical_path": None, "mime_type": "text/markdown"}


class _Resp:
    status = 200

    def read(self):
        return json.dumps({"source": {"id": "s"}, "adopted_status": "minted"}).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def sent(monkeypatch):
    bodies = []

    def fake(req, timeout=None):
        bodies.append(json.loads(req.data.decode()))
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    return bodies


def test_a_praxic_source_is_registered_as_ai_generated(sent):
    _register_source_in_cortex("https://c", "k", "s", "p", "Report", "document", "shared", IDENTITY, ai_generated=True)
    assert sent[-1]["ai_generated"] is True


def test_a_noetic_source_carries_no_mark(sent):
    _register_source_in_cortex("https://c", "k", "s", "p", "RFC", "document", "shared", IDENTITY)
    assert "ai_generated" not in sent[-1]


@pytest.mark.parametrize("direction, marked", [("praxic", True), ("noetic", False)])
def test_source_add_passes_its_direction(monkeypatch, direction, marked):
    import empirica.cli.command_handlers.projects_commands as pc

    seen = {}
    monkeypatch.setattr(pc, "_resolve_cortex_config", lambda args: ("https://c", "k"))
    monkeypatch.setattr(
        "empirica.cli.command_handlers.artifact_log_commands._register_source_in_cortex",
        lambda *a, **k: seen.update(k) or {"registered": False},
    )
    args = SimpleNamespace(praxic=direction == "praxic", noetic=direction == "noetic")
    _register_shared_source_if_applicable(args, "s", "p", "t", "document", "shared", IDENTITY, None)
    assert bool(seen.get("ai_generated")) is marked


def test_people_is_a_source_tier_only():
    assert normalize_source_visibility("people") == "people"
    assert normalize_source_visibility("People ") == "people"
    assert normalize_visibility("people") == "local"  # findings, goals and the rest never take it
    assert value_problems("source", {"visibility": "people"}) == {}
    assert "visibility" in value_problems("finding", {"visibility": "people"})


@pytest.mark.parametrize(
    "tier, reaches", [("people", True), ("shared", True), ("public", True), ("local", False), (None, False)]
)
def test_people_reaches_cortex_like_shared(tier, reaches):
    assert source_reaches_cortex(tier) is reaches


def test_a_people_source_registers_with_its_own_tier(monkeypatch):
    import empirica.cli.command_handlers.projects_commands as pc

    seen = {}
    monkeypatch.setattr(pc, "_resolve_cortex_config", lambda args: ("https://c", "k"))
    monkeypatch.setattr(
        "empirica.cli.command_handlers.artifact_log_commands._register_source_in_cortex",
        lambda *a, **k: seen.update(visibility=a[6]) or {"registered": False},
    )
    _register_shared_source_if_applicable(SimpleNamespace(), "s", "p", "t", "document", "people", IDENTITY, None)
    assert seen["visibility"] == "people"  # never widened to shared


def test_the_sentinel_judges_a_people_source_add_as_a_network_send():
    import importlib.util
    import sys
    from pathlib import Path

    hooks = Path(__file__).parent.parent / "empirica" / "plugins" / "claude-code-integration" / "hooks"
    sys.path.insert(0, str(hooks.parent / "lib"))
    spec = importlib.util.spec_from_file_location("sentinel_gate_people", hooks / "sentinel-gate.py")
    gate = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(gate)
    except SystemExit:
        pass
    assert gate._shares_beyond_this_machine(["empirica", "source-add", "--visibility", "people"])
    assert not gate._shares_beyond_this_machine(["empirica", "source-add", "--visibility", "local"])


def test_a_people_source_is_told_to_cortex_as_people(monkeypatch):
    import sqlite3

    from empirica.cli.command_handlers import graph_commands as gc

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER)")
    conn.execute("INSERT INTO epistemic_sources VALUES ('s', 'cu', 'people', 0)")
    sent = {}
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "k"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: sent.update(body) or (200, {}))
    told = gc._source_visibility_to_cortex(conn.cursor(), "s", "people")
    assert told["cortex"] == "updated" and sent == {"visibility": "people"}


def test_reconcile_registers_people_sources_and_marks_praxic_ones():
    from pathlib import Path

    text = (Path(__file__).parent.parent / "empirica/cli/command_handlers/sources_reconcile_commands.py").read_text()
    assert text.count("visibility IN ('shared', 'public', 'people')") == 2
    assert 'ai_generated=r.get("epistemic_layer") == "praxic"' in text


# ── readers that turned a stored 'people' into 'local' (1.20.1 sweep) ────────────────────────────────────────────


def test_source_show_resolves_a_people_source_as_people():
    import sqlite3

    from empirica.cli.command_handlers import source_show_commands as ss

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, visibility TEXT, cortex_uuid TEXT)")
    conn.execute("INSERT INTO epistemic_sources VALUES ('aaaaaaaa-1', 'people', 'cx-1')")
    for table in (
        "project_findings",
        "project_unknowns",
        "project_dead_ends",
        "mistakes_made",
        "assumptions",
        "decisions",
    ):
        conn.execute(f"CREATE TABLE {table} (id TEXT, visibility TEXT)")
    item = ss.resolve(conn, "aaaaaaaa-1")
    assert item and item["visibility"] == "people"


def test_archiving_a_source_keeps_a_people_sibling_people_on_cortex(monkeypatch):
    import sqlite3

    from empirica.cli.command_handlers import artifact_log_commands as alc
    from empirica.cli.command_handlers import graph_commands as gc

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, visibility TEXT, cortex_uuid TEXT, archived INTEGER)")
    conn.executemany("INSERT INTO epistemic_sources VALUES (?, ?, 'cu', 0)", [("a", "shared"), ("b", "people")])
    sent = {}
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "k"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: sent.update(body) or (200, {}))
    alc._archive_on_cortex(conn.cursor(), "a", "superseded", None)
    assert sent.get("visibility") == "people"


def test_visibility_notes_keep_a_people_source():
    import sqlite3

    from empirica.core.canonical.empirica_git import graph_note_export as gne

    assert "people" in gne._TIERS
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, visibility TEXT)")
    conn.execute("INSERT INTO epistemic_sources VALUES ('s1', 'people')")
    shards = gne._visibility_shards(conn)
    assert any(v.get("s1") == "people" for v in shards.values())


def test_a_mesh_content_source_keeps_people():
    from empirica.core.mesh_content_source import MeshContentSource

    row = {"id": "s", "visibility": "people", "title": "t", "source_type": "document", "source_url": None}
    src = MeshContentSource.from_row(row, "o.t.p")
    assert src.visibility == "people" and src.is_shareable()


# ── the text of a source goes up when it is shared (David 2026-12-21: from now on; the backlog stays manual) ──────


def test_sharing_a_source_at_add_pushes_its_text(monkeypatch):
    import empirica.cli.command_handlers.projects_commands as pc
    from empirica.cli.command_handlers import sources_reconcile_commands as sr

    pushed = []
    monkeypatch.setattr(pc, "_resolve_cortex_config", lambda args: ("https://c", "k"))
    monkeypatch.setattr(
        "empirica.cli.command_handlers.artifact_log_commands._register_source_in_cortex",
        lambda *a, **k: {"registered": True, "uuid": "cu-1"},
    )
    monkeypatch.setattr("empirica.data.session_database.SessionDatabase", lambda *a, **k: _StampDB())
    monkeypatch.setattr(
        sr, "push_body_now", lambda url, key, sid, cuuid: pushed.append((sid, cuuid)) or {"pushed": True}
    )
    out = _register_shared_source_if_applicable(
        SimpleNamespace(praxic=True), "s1", "p", "t", "document", "people", IDENTITY, None
    )
    assert pushed == [("s1", "cu-1")] and out["body_push"] == {"pushed": True}


def test_moving_a_registered_source_to_shared_pushes_its_text(monkeypatch):
    import sqlite3

    from empirica.cli.command_handlers import graph_commands as gc
    from empirica.cli.command_handlers import sources_reconcile_commands as sr

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER)")
    conn.execute("INSERT INTO epistemic_sources VALUES ('s', 'cu', 'shared', 0)")
    pushed = []
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "k"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: (200, {}))
    monkeypatch.setattr(sr, "push_body_now", lambda url, key, sid, cuuid: pushed.append(sid) or {"pushed": True})
    told = gc._source_visibility_to_cortex(conn.cursor(), "s", "shared")
    assert pushed == ["s"] and told["body_push"] == {"pushed": True}
    conn.execute("UPDATE epistemic_sources SET visibility = 'local'")
    pushed.clear()
    gc._source_visibility_to_cortex(conn.cursor(), "s", "local")
    assert pushed == []  # moving it to local never sends text


class _StampDB:
    class conn:
        @staticmethod
        def execute(*a, **k):
            return None

        @staticmethod
        def commit():
            return None

    def close(self):
        return None


def test_a_source_moved_to_local_pushes_no_text_even_with_a_shared_sibling(monkeypatch):
    """R5 review: the sibling test never asserted that no body went up; `if visibility in` (the sibling's tier) instead
    of `if own in` would push the withdrawn row's text."""
    import sqlite3

    from empirica.cli.command_handlers import graph_commands as gc
    from empirica.cli.command_handlers import sources_reconcile_commands as sr

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE epistemic_sources (id TEXT, cortex_uuid TEXT, visibility TEXT, archived INTEGER)")
    conn.executemany("INSERT INTO epistemic_sources VALUES (?, 'cu', ?, 0)", [("a", "local"), ("b", "shared")])
    pushed = []
    monkeypatch.setattr(gc, "_cortex_creds", lambda: ("https://c", "k"))
    monkeypatch.setattr(gc, "_patch_json", lambda url, key, body: (200, {}))
    monkeypatch.setattr(sr, "push_body_now", lambda *a, **k: pushed.append(a) or {"pushed": True})
    told = gc._source_visibility_to_cortex(conn.cursor(), "a", "local")
    assert pushed == [] and "body_push" not in told
