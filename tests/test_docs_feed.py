"""The docs-pane feed (goal d7e52f5f; agreed with mesh-support 2026-12-21): when a practice writes a markdown file inside
a tmux cockpit, `cockpit-doc PATH --practice <id>` puts it in the docs pane. The hook only decides and starts one
detached child; it never waits on cockpit-doc."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from empirica.core import docs_feed as df


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / "docs").mkdir()
    return tmp_path


ENV = {"TMUX": "/tmp/tmux-1/default,1,0", "TMUX_PANE": "%3"}


def _md(home, name="notes.md"):
    p = home / "docs" / name
    p.write_text("# x")
    return str(p.resolve())


def test_a_written_markdown_file_under_home_is_fed(home):
    path = _md(home)
    assert df.should_feed("Write", {"file_path": path}, ENV, pointers=home / "ptr", have_cockpit_doc=True) == path


@pytest.mark.parametrize(
    "tool, name, env, have",
    [
        ("Write", "notes.txt", ENV, True),  # not markdown
        ("Write", "notes.md.bak", ENV, True),  # a longer suffix is not .md
        ("Read", "notes.md", ENV, True),  # not a write
        ("Write", "notes.md", {}, True),  # not in tmux
        ("Write", "notes.md", {"TMUX": "x"}, True),  # no pane to read the writer from
        ("Write", "notes.md", ENV, False),  # cockpit-doc not installed
    ],
)
def test_what_is_not_fed(home, tool, name, env, have):
    got = df.should_feed(tool, {"file_path": _md(home, name)}, env, pointers=home / "ptr", have_cockpit_doc=have)
    assert got is None


def test_a_file_outside_home_is_never_fed(home, tmp_path_factory):
    outside = tmp_path_factory.mktemp("elsewhere") / "x.md"  # glow, a snap, cannot read there
    outside.write_text("x")
    got = df.should_feed("Write", {"file_path": str(outside)}, ENV, pointers=home / "ptr", have_cockpit_doc=True)
    assert got is None


def test_an_edit_is_fed_only_when_the_file_is_already_pointed_at(home):
    path = _md(home)
    ptr = home / "ptr"
    ptr.mkdir()
    assert df.should_feed("Edit", {"file_path": path}, ENV, pointers=ptr, have_cockpit_doc=True) is None
    (ptr / "20261221T120000Z--p--notes.json").write_text(json.dumps({"path": path, "title": "t", "practice": "p"}))
    (ptr / "broken.json").write_text("{not json")
    assert df.should_feed("Edit", {"file_path": path}, ENV, pointers=ptr, have_cockpit_doc=True) == path


@pytest.mark.parametrize(
    "raw, clean", [("empirica-core", "empirica-core"), ("a b/c", "a-b-c"), ("x_y.z", "x_y.z"), ("", None)]
)
def test_the_practice_id_is_what_cockpit_doc_accepts(raw, clean):
    assert df.clean_practice(raw) == clean


def test_the_hook_starts_one_detached_child_and_never_waits(home, monkeypatch):
    started = []

    class P:
        def __init__(self, argv, **kw):
            started.append((argv, kw))

    monkeypatch.setattr(df.subprocess, "Popen", P)
    df.start_feed(_md(home))
    argv, kw = started[0]
    assert argv[1:3] == ["-I", df.__file__] and kw["start_new_session"] is True
    assert kw["stdout"] == df.subprocess.DEVNULL and kw["stderr"] == df.subprocess.DEVNULL


def test_a_failing_start_never_raises_into_the_hook(home, monkeypatch):
    def boom(*a, **k):
        raise OSError("no fork")

    monkeypatch.setattr(df.subprocess, "Popen", boom)
    df.start_feed(_md(home))  # must not raise


# ── 1.20.2 sweep ─────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_child_runs_from_the_file_not_through_the_package_or_the_cwd(home, monkeypatch):
    """`python -m empirica.core.docs_feed` imports the whole package and, from a folder holding an `empirica/` directory,
    can import that one instead. The child needs only the standard library: it is started by file path."""
    started = []
    monkeypatch.setattr(df.subprocess, "Popen", lambda argv, **kw: started.append(argv))
    df.start_feed(_md(home))
    assert started[0][1:3] == ["-I", df.__file__] and "-m" not in started[0]


def test_a_file_that_does_not_exist_is_not_fed(home):
    ghost = str(home / "docs" / "ghost.md")
    assert df.should_feed("Write", {"file_path": ghost}, ENV, pointers=home / "ptr", have_cockpit_doc=True) is None


def test_an_edit_matches_a_pointer_written_with_the_unresolved_path(home):
    """The pointer's path may be the symlinked spelling cockpit-doc was given; the resolved one must still find it."""
    real = home / "docs" / "real.md"
    real.write_text("# x")
    link = home / "docs" / "link.md"
    link.symlink_to(real)
    ptr = home / "ptr"
    ptr.mkdir()
    (ptr / "20261221T120000Z--p--link.json").write_text(json.dumps({"path": str(link), "title": "t", "practice": "p"}))
    assert df.should_feed("Edit", {"file_path": str(link)}, ENV, pointers=ptr, have_cockpit_doc=True) == str(
        real.resolve()
    )
