"""The place strings core and Cortex share (goal e193e39b): the same for every clone and spelling, and none where it would be a guess."""

from __future__ import annotations

import subprocess

import pytest

from empirica.core.sources import outgoing
from empirica.core.sources.place import of_address, places, repository


@pytest.mark.parametrize(
    "remote",
    [
        "https://github.com/EmpiricaAI/empirica.git", "https://me:secret@github.com/EmpiricaAI/empirica", "git@github.com:EmpiricaAI/empirica.git",
        "ssh://git@github.com:22/EmpiricaAI/empirica.git", "https://github.com/empiricaai/empirica/", "github.com:EmpiricaAI/empirica",
    ],
)  # fmt: skip
def test_every_spelling_of_a_remote_is_one_repository(remote):
    assert repository(remote) == "github.com/empiricaai/empirica"


@pytest.mark.parametrize(
    "remote",
    [
        "/srv/git/x.git", "../x", "file:///srv/x.git", "C:/repos/x", "", "https://github.com", "https://github.com/x",
        # what an independent review saw leave the machine
        "gcrypt::rsync://me:s3cret@backup.example.org/lab", "nas:/home/david/repos/lab.git", "nas.example.org:/home/david/lab.git",
        "ssh://nas.example.org/home/david/repos/lab.git", "me@nas.example.org:home/david/lab.git", "me@nas.example.org:~/lab.git",
        "http://localhost:3000/david/notes.git", "http://192.168.1.4/david/notes", "git@forge.local:o/r.git", "https://h.example.org/o/r?token=1",
        "ssh://me@nas.example.org/volume2/david/clients.git", "me@nas.example.org:david/clients.git", "ssh://git@forge.example.org:2222/o/r",
        "git@github.com-acme:o/r.git", "http://nas.fritz.box/o/r", "https://h.localdomain/o/r",
        "ext::sh -c x", "https://h.example.org/../o/r",
    ],
)  # fmt: skip
def test_a_remote_that_is_not_plainly_public_names_nothing(remote):
    assert repository(remote) is None


def test_two_servers_on_one_host_are_two():
    assert repository("https://h.example.org:3000/o/r") != repository("https://h.example.org/o/r")


@pytest.mark.parametrize(
    ("address", "place"),
    [
        ("https://Example.org/a/", "web:example.org/a"), ("https://me:secret@example.org/a", None),
        ("https://example.org/a?token=s3cret", None), ("https://example.org/a#access_token=t0k", None), ("http://localhost/a", None),
        ("record:org-1/contact/c-42", "record:org-1/contact/c-42"),
        ("practice://owner/1", None), ("postgres://me:pw@db.example.org/x", None), ("record:org/../x", None),
        ("docs/guide.md", None), ("/home/me/guide.md", None), ("file:///home/me/guide.md", None), ("C:/me/guide.md", None), ("", None), (None, None),
    ],
)  # fmt: skip
def test_an_address_names_its_place(address, place):
    assert of_address(address) == place


@pytest.fixture
def clone(tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = t\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))

    def make(name: str, *remotes: str):
        root = tmp_path / name
        (root / "docs").mkdir(parents=True)
        (root / "docs" / "guide.md").write_text(name)
        run = lambda *a: subprocess.run(["git", *a], cwd=root, check=True, capture_output=True)  # noqa: E731
        run("init", "-q")
        run("add", ".")
        run("commit", "-q", "-m", name)
        for n, remote in enumerate(remotes):
            run("remote", "add", f"r{n}", remote)
        return root

    return make


def test_two_clones_name_a_file_alike_and_a_mirror_adds_a_name(clone):
    here = clone("a", "https://github.com/O/r.git", "ssh://git@forge.example.org/o/r.git")
    there = clone("b", "git@github.com:o/r")
    ours, theirs = (places(None, root / "docs" / "guide.md") for root in (here, there))
    assert ours == ["repo:forge.example.org/o/r:docs/guide.md", "repo:github.com/o/r:docs/guide.md"]
    assert set(theirs) < set(ours)


def test_what_has_no_place_gets_none(clone, tmp_path):
    root = clone("a", "https://github.com/o/r")
    (root / "draft.md").write_text("x")
    (tmp_path / "loose.md").write_text("x")
    for path in (
        root / "draft.md",
        tmp_path / "loose.md",
        clone("b") / "docs" / "guide.md",
        clone("c", "/srv/r.git") / "docs" / "guide.md",
    ):
        assert places("https://beside.example/x", path) == []


def test_a_page_with_a_snapshot_is_its_address(clone):
    assert places(
        "https://e.example.org/p", clone("a", "https://h.example.org/o/r") / ".empirica" / "sources" / "web" / "1.txt"
    ) == ["web:e.example.org/p"]


@pytest.mark.parametrize("visibility", ["local", "shared"])
def test_only_a_shared_source_tells_cortex_its_place(monkeypatch, visibility):
    import json
    import urllib.request

    from empirica.cli.command_handlers import artifact_log_commands as al

    sent = []

    class Answer:
        status, headers = 200, None

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def read(self):
            return b'{"ok": true, "uuid": "x"}'

    def answer(request, *_a, **_k):
        sent.append(json.loads(request.data))
        return Answer()

    monkeypatch.setattr(urllib.request, "urlopen", answer)
    monkeypatch.setattr(
        "empirica.cli.command_handlers.projects_commands._resolve_cortex_config", lambda _a: ("https://c.invalid", "k")
    )
    if visibility == "shared":
        al._register_source_in_cortex(
            "https://c.invalid", "k", "s", "p", "t", "document", visibility, {}, url="https://e.example.org/p"
        )
        assert sent[0]["place"] == ["web:e.example.org/p"]
    else:
        assert (
            al._register_shared_source_if_applicable(
                None, "s", "p", "t", "document", visibility, {}, None, url="https://e.example.org/p"
            )
            is None
        )
        assert sent == []


def test_a_name_with_brackets_is_that_file(clone):
    root = clone("a", "https://github.com/o/r")
    for name in ("Notes [v2].md", "Notes 2.md"):
        (root / name).write_text(name)
    subprocess.run(["git", "add", "Notes 2.md"], cwd=root, check=True)
    assert places(None, root / "Notes [v2].md") == []
    subprocess.run(["git", "add", "--", ":(literal)Notes [v2].md"], cwd=root, check=True)
    assert places(None, root / "Notes [v2].md") == ["repo:github.com/o/r:Notes [v2].md"]


# --- the gate everything to Cortex's register passes (an independent review saw each of these leave the machine)


@pytest.mark.parametrize(
    ("said", "sent"),
    [
        ("https://me:pw@wiki.example.org/x?token=s3cret", "https://wiki.example.org/x"), ("me:pw@db2.example.org", "db2.example.org"),
        ("Pricing (https://a.example.org/p?jwt=abc) of June", "Pricing (https://a.example.org/p) of June"),
        ("postgres://me:pw@db.example.org/x", "postgres://db.example.org/x"),
        ("me:pw@db", "db"), ("me:pw@localhost:5432", "localhost:5432"), ("example.org/a?token=s3cret", "example.org/a"),
        ("C:\\Users\\david\\clients\\acme.md", "acme.md"), ("/home/me/clients/acme.md", "acme.md"), ("https://me@corp.example:pw@h.example/x", "https://h.example/x"),
        ("What? A plan #2", "What? A plan #2"), ("C# and F#", "C# and F#"),
        ("Meeting 10:30 with ann@example.org", "Meeting 10:30 with ann@example.org"), ("https://a.example.org/p?id=2", "https://a.example.org/p?id=2"),
    ],
)  # fmt: skip
def test_a_title_holds_no_sign_in_and_no_token(said, sent):
    assert outgoing.text(said) == sent


@pytest.mark.parametrize(
    ("said", "sent"),
    [
        ("https://me:pw@e.example.org/p?q=a@b", "https://e.example.org/p?q=a@b"), ("https://e.example.org/@me", "https://e.example.org/@me"),
        ("https://me@corp.example:pw@h.example/x", "https://h.example/x"), ("https://e.org/a?credentials=X", None),
        ("https://e.example.org/p?a=1&pwd=x", None), ("https://e.example.org/p#access_token=t", None), ("http://10.0.0.5/wiki", "http://10.0.0.5/wiki"),
    ],
)  # fmt: skip
def test_an_address_holds_no_sign_in_and_with_a_token_it_stays(said, sent):
    assert outgoing.address(said) == sent


@pytest.mark.parametrize(
    "value",
    [
        "/home/me/x.md",
        "~/x.md",
        "C:\\\\Users\\\\me\\\\x.md",
        "C:/Users/me/x.md",
        "../x.md",
        "postgres:/me:pw@db.example/x",
        "jdbc:postgresql:/me:pw@db/x",
        "me:pw@db.example/x",
        "file:/home/me/x.md",
        "",
    ],
)
def test_only_a_path_in_the_practice_travels(value):
    assert outgoing.path(value) is None


def test_a_path_in_the_practice_travels():
    for value in ("docs/guide.md", "RFC:12.md", "a b/[v2].md", "docs/@scope/x.md"):
        assert outgoing.path(value) == value
    assert outgoing.registration({"title": "", "canonical_path": "/x", "size_bytes": 1}) == {
        "title": "",
        "size_bytes": 1,
    }


def test_the_upload_and_the_sync_pass_the_gate_too(tmp_path, monkeypatch):
    import urllib.request
    from urllib.parse import unquote

    from empirica.cli.command_handlers import _workflow_postflight as wp
    from empirica.cli.command_handlers import artifact_log_commands as al
    from empirica.data.session_database import SessionDatabase

    leak = "https://me:pw@wiki.example.org/x?token=s3cret"
    seen = []

    def refuse(request, *_a, **_k):
        seen.append(unquote(str(request.header_items())))
        raise OSError("not sent")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    al._upsert_media_to_cortex(
        "https://c.invalid", "k", "s", b"x", mime="text/plain", title=leak, project_id="p", visibility="shared"
    )
    assert "wiki.example.org/x" in seen[0] and "pw" not in seen[0] and "s3cret" not in seen[0]
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    db.conn.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, description, source_url, discovered_at, visibility) "
        "VALUES ('s', 'p', 'document', ?, ?, ?, 1, 'shared')", (leak, f"see {leak}", leak),
    )  # fmt: skip
    (node,) = wp._cortex_graph_source_nodes(db, ["s"], set())
    assert "pw" not in str(node) and "s3cret" not in str(node) and "source_url" not in node["data"]
    db.close()


def test_a_path_is_sent_only_for_a_file_that_is_there(tmp_path, monkeypatch):
    from empirica.cli.command_handlers import artifact_log_commands as al

    (tmp_path / "x.md").write_text("x")
    assert al._is_file_here(str(tmp_path / "x.md"))
    for value in ("Server=db;User=me;Password=pw", "example.org/a?token=s3cret", str(tmp_path / "gone.md"), None):
        assert not al._is_file_here(value)


@pytest.mark.parametrize(
    ("said", "sent"),
    [
        ("https://david:ghp_TOK@github.com/a/notes", "https://github.com/a/notes"), ("https://ghp_TOK@github.com/a/notes.git", "https://github.com/a/notes.git"),
        ("https://h.example/a/b.git?private_token=TOK", "https://h.example/a/b.git"), ("https://git@corp.example:TOK@h.example/a/b", "https://h.example/a/b"),
        ("ssh://git@github.com/a/notes", "ssh://git@github.com/a/notes"), ("git@github.com:a/notes.git", "git@github.com:a/notes.git"), (None, None),
    ],
)  # fmt: skip
def test_a_remote_leaves_without_its_token(said, sent):
    assert outgoing.remote(said) == sent


def test_every_registration_of_a_practice_leaves_the_token_here(clone, tmp_path):
    from empirica.api.daemon_project import _read_git_remote
    from empirica.cli.command_handlers import projects_commands as pc
    from empirica.core import mesh_connect
    from empirica.data.session_database import SessionDatabase

    leak = "https://david:ghp_TOK@github.com/a/notes.git"
    root = clone("a")
    subprocess.run(["git", "remote", "add", "origin", leak], cwd=root, check=True)
    read = [
        _read_git_remote(root),
        pc._git_remote_for_path(root),
        pc._read_git_remote_raw(root),
        pc._normalize_remote_url(leak),
    ]
    assert all(said and "github.com/a/notes" in said and "TOK" not in said for said in read), read
    bodies = [
        pc._register_payload({"name": "n", "repo_url": leak}, False),
        pc._single_register_payload("p", "n", leak, False, None),
    ]
    assert "TOK" not in str(bodies) and all("github.com/a/notes" in b["repo_url"] for b in bodies)
    db = SessionDatabase(db_path=str(tmp_path / "s.db"))
    db.conn.execute(
        "INSERT INTO epistemic_sources (id, project_id, source_type, title, source_url, discovered_at, visibility) "
        "VALUES ('s', 'p', 'document', ?, ?, 1, 'shared')", ("https://me:pw@w.example.org/x", "https://me:pw@w.example.org/x"),
    )  # fmt: skip
    (node,) = mesh_connect._source_nodes(db.conn, "p")
    assert "pw" not in str(node) and node["data"]["source_url"] == "https://w.example.org/x"
    db.close()
