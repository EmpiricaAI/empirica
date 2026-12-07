"""Sources outside the practice (goal 4672a18c, David 2026-12-07): follow the file only when this machine added the
source and the path has no hidden folder; a synced row shows its title and path only. A synced row pointing at
~/.ssh is never read.
"""

from __future__ import annotations

import sqlite3

import pytest

from empirica.core import source_view as sv


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "practice"
    root.mkdir()
    elsewhere = tmp_path / "other-repo"
    elsewhere.mkdir()
    (elsewhere / "plan.md").write_text("# Plan\n")
    secret = tmp_path / ".ssh"
    secret.mkdir()
    (secret / "id_ed25519").write_text("PRIVATE KEY")
    (elsewhere / "link.md").symlink_to(secret / "id_ed25519")
    c = sqlite3.connect(":memory:")
    c.execute(
        "CREATE TABLE epistemic_sources (id TEXT, title TEXT, source_url TEXT, source_type TEXT, description TEXT, "
        "mime_type TEXT, canonical_path TEXT, visibility TEXT, cortex_uuid TEXT, session_id TEXT)"
    )
    c.execute("CREATE TABLE sessions (session_id TEXT, ai_id TEXT)")
    c.execute("INSERT INTO sessions VALUES ('local-s', 'empirica')")
    c.execute("INSERT INTO sessions VALUES ('rebuilt-s', 'rebuilt')")

    def add(sid, url, session):
        c.execute(
            "INSERT INTO epistemic_sources VALUES (?, 'T', ?, 'document', NULL, 'text/markdown', NULL, 'local', NULL, ?)",
            (sid, url, session),
        )

    return c, root, elsewhere, secret, add


def test_a_source_added_here_outside_the_practice_is_shown(world):
    c, root, elsewhere, _secret, add = world
    add("s1", (elsewhere / "plan.md").as_uri(), "local-s")
    view = sv.load(c, {"kind": "source", "id": "s1"}, str(root))
    assert "# Plan" in (view.get("text") or "") and not view.get("missing")


@pytest.mark.parametrize("session", ["rebuilt-s", "unknown-session", None])
def test_a_synced_row_pointing_at_ssh_is_never_read(world, session):
    c, root, _elsewhere, secret, add = world
    add("s2", str(secret / "id_ed25519"), session)
    view = sv.load(c, {"kind": "source", "id": "s2"}, str(root))
    assert view["missing"] == "outside_practice" and "PRIVATE" not in str(view)


def test_even_a_local_row_never_reads_a_hidden_folder(world):
    c, root, _elsewhere, secret, add = world
    add("s3", str(secret / "id_ed25519"), "local-s")
    view = sv.load(c, {"kind": "source", "id": "s3"}, str(root))
    assert view["missing"] == "outside_practice" and "PRIVATE" not in str(view)


def test_a_symlink_into_a_hidden_folder_is_refused(world):
    c, root, elsewhere, _secret, add = world
    add("s4", str(elsewhere / "link.md"), "local-s")
    view = sv.load(c, {"kind": "source", "id": "s4"}, str(root))
    assert view["missing"] == "outside_practice" and "PRIVATE" not in str(view)


def test_a_cortex_proposal_link_says_what_it_is(world):
    c, root, _elsewhere, _secret, add = world
    add("s5", "cortex://prop_7ydo2w5iwzbexghlyeqhqlbi7a", "local-s")
    view = sv.load(c, {"kind": "source", "id": "s5"}, str(root))
    assert view["missing"] == "cortex_link" and "mailbox show prop_7ydo2w5iwzbexghlyeqhqlbi7a" in sv.render_terminal(
        view
    )


def test_a_folder_source_says_it_is_a_folder(world):
    c, root, elsewhere, _secret, add = world
    add("s6", elsewhere.as_uri(), "local-s")
    view = sv.load(c, {"kind": "source", "id": "s6"}, str(root))
    assert view["missing"] == "folder" and "folder" in sv.render_terminal(view)
