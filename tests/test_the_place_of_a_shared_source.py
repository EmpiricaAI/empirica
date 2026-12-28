"""The place strings core and Cortex share (goal e193e39b): the same for every clone and spelling, and none where it would be a guess."""

from __future__ import annotations

import subprocess

import pytest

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
    ["/srv/git/x.git", "../x", "file:///srv/x.git", "C:\\\\repos\\\\x", "C:/repos/x", "", "https://github.com"],
)
def test_a_folder_is_no_remote(remote):
    assert repository(remote) is None


@pytest.mark.parametrize(
    ("address", "place"),
    [
        ("https://me:secret@Example.org/a/", "web:example.org/a"),
        ("record:org-1/contact/c-42", "record:org-1/contact/c-42"),
        ("practice://owner/1/", "practice://owner/1"),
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
    here = clone("a", "https://github.com/O/r.git", "ssh://git@forge.example/o/r.git")
    there = clone("b", "git@github.com:o/r")
    ours, theirs = (places(None, root / "docs" / "guide.md") for root in (here, there))
    assert ours == ["repo:forge.example/o/r:docs/guide.md", "repo:github.com/o/r:docs/guide.md"]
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
        "https://e.example/p", clone("a", "https://h.example/o/r") / ".empirica" / "sources" / "web" / "1.txt"
    ) == ["web:e.example/p"]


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
            "https://c.invalid", "k", "s", "p", "t", "document", visibility, {}, url="https://e.example/p"
        )
        assert sent[0]["place"] == ["web:e.example/p"]
    else:
        assert (
            al._register_shared_source_if_applicable(
                None, "s", "p", "t", "document", visibility, {}, None, url="https://e.example/p"
            )
            is None
        )
        assert sent == []
