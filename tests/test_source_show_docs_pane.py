"""source-show --to pane and the cockpit's docs pane (goal d7e52f5f; agreed with mesh-support 2026-12-21).

The docs pane marks itself with the tmux pane option @empirica_pane_role=docs. source-show must never take that pane for a
shell (it did, and ran glow in the viewer's fallback), and a markdown file shown to the pane goes to cockpit-doc."""

from __future__ import annotations

import pytest

from empirica.cli.command_handlers import source_show_commands as ss

ME = "%1"


def _tmux_world(monkeypatch, panes: dict[str, tuple[str, str | None]]):
    """panes: id -> (command, role). Answers list-panes and show-options like tmux would."""

    def fake(*argv):
        if argv[0] == "list-panes":
            return "\n".join(f"{pid} {cmd}" for pid, (cmd, _role) in panes.items())
        if argv[0] == "show-options" and "@empirica_pane_role" in argv:
            pane = argv[argv.index("-t") + 1]
            role = panes.get(pane, (None, None))[1]
            return (role or "") + "\n"
        return ""

    monkeypatch.setattr(ss, "_tmux", fake)
    monkeypatch.setenv("TMUX_PANE", ME)


def test_a_docs_role_pane_is_never_taken_as_a_shell(monkeypatch):
    """The viewer's fallback shell sat in the docs pane and shell_pane() took it (mesh-support measured it)."""
    _tmux_world(monkeypatch, {ME: ("claude", None), "%5": ("bash", "docs")})
    assert ss.shell_pane() is None


def test_an_ordinary_shell_pane_is_still_taken(monkeypatch):
    _tmux_world(monkeypatch, {ME: ("claude", None), "%4": ("bash", None), "%5": ("python3", "docs")})
    assert ss.shell_pane() == "%4"


def test_the_docs_pane_is_found_by_its_role_whatever_runs_in_it(monkeypatch):
    _tmux_world(monkeypatch, {ME: ("claude", None), "%4": ("bash", None), "%5": ("md-pane", "docs")})
    assert ss.docs_pane() == "%5"
    _tmux_world(monkeypatch, {ME: ("claude", None), "%4": ("bash", None)})
    assert ss.docs_pane() is None


@pytest.mark.parametrize("role", ["Docs", "docs-viewer", "doc", ""])
def test_only_the_exact_role_counts(monkeypatch, role):
    _tmux_world(monkeypatch, {ME: ("claude", None), "%5": ("bash", role)})
    assert ss.docs_pane() is None


def test_a_markdown_file_shown_to_the_pane_goes_to_cockpit_doc_when_a_docs_pane_exists(monkeypatch, tmp_path):
    doc = tmp_path / "plan.md"
    doc.write_text("# plan")
    ran = []
    monkeypatch.setattr(ss, "docs_pane", lambda: "%5")
    monkeypatch.setattr(ss, "_have", lambda c: c == "cockpit-doc")
    monkeypatch.setattr(ss, "_run_cockpit_doc", lambda path: ran.append(path) or True)
    out = ss._show_in_docs_pane("markdown", str(doc))
    assert out == {"ok": True, "to": "pane", "pane": "%5", "via": "cockpit-doc", "path": str(doc)} and ran == [str(doc)]


@pytest.mark.parametrize(
    "display, have, pane", [("markdown", False, "%5"), ("markdown", True, None), ("text", True, "%5")]
)
def test_otherwise_the_docs_pane_is_not_used(monkeypatch, tmp_path, display, have, pane):
    doc = tmp_path / "plan.md"
    doc.write_text("# plan")
    monkeypatch.setattr(ss, "docs_pane", lambda: pane)
    monkeypatch.setattr(ss, "_have", lambda c: have)
    monkeypatch.setattr(ss, "_run_cockpit_doc", lambda path: pytest.fail("cockpit-doc ran"))
    assert ss._show_in_docs_pane(display, str(doc)) is None


def test_markdown_picks_the_docs_pane_and_other_text_still_picks_a_shell(monkeypatch):
    """Through _typed_pane: with only a docs pane and no shell pane, markdown still has somewhere to go."""

    from empirica.core import source_view

    class _DB:
        conn = None

        def close(self):
            pass

    monkeypatch.setattr(ss, "_open_db", lambda: _DB())
    monkeypatch.setattr(ss, "_root_of", lambda db: None)
    monkeypatch.setattr(ss, "docs_pane", lambda: "%5")
    monkeypatch.setattr(ss, "shell_pane", lambda: None)
    monkeypatch.setattr(ss, "_have", lambda c: c == "cockpit-doc")
    for display, expected in (("markdown", "%5"), ("text", None)):
        monkeypatch.setattr(source_view, "load", lambda conn, item, root, d=display: {"display": d})
        pane, _view = ss._typed_pane({"id": "i"})
        assert pane == expected


# ── 1.20.2 sweep: a failed cockpit-doc must never become keystrokes in the docs pane ───────────────────────────────────


def test_a_pane_role_tmux_cannot_read_is_not_a_shell(monkeypatch):
    """Where `show-options -p` fails (tmux without it) the role reads as '' and the docs pane was taken as a shell again."""

    def fake(*argv):
        if argv[0] == "list-panes":
            return f"{ME} claude\n%5 bash"
        return None  # every show-options fails

    monkeypatch.setattr(ss, "_tmux", fake)
    monkeypatch.setenv("TMUX_PANE", ME)
    assert ss.shell_pane() is None


def _typed_world(monkeypatch, tmp_path, *, docs_ok, shell_id):
    sent = []
    doc = tmp_path / "plan.md"
    doc.write_text("# plan")
    monkeypatch.setattr(ss, "_typed_pane", lambda item: ("%5", {"display": "markdown", "path": str(doc)}))
    monkeypatch.setattr(ss, "docs_pane", lambda: "%5")
    monkeypatch.setattr(ss, "shell_pane", lambda: shell_id)
    monkeypatch.setattr(ss, "_have", lambda c: True)
    monkeypatch.setattr(ss, "_run_cockpit_doc", lambda path: docs_ok)
    monkeypatch.setattr(ss, "_browser_dir", lambda: tmp_path)
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    monkeypatch.setattr(ss, "_tmux", lambda *a: sent.append(a) or "")
    return sent


def test_when_cockpit_doc_fails_nothing_is_typed_into_the_docs_pane(monkeypatch, tmp_path):
    sent = _typed_world(monkeypatch, tmp_path, docs_ok=False, shell_id=None)
    assert ss._show_in_typed_pane({"id": "i1"}) is None
    assert not [a for a in sent if a and a[0] == "send-keys"], sent


def test_when_cockpit_doc_fails_a_real_shell_pane_is_used_instead(monkeypatch, tmp_path):
    sent = _typed_world(monkeypatch, tmp_path, docs_ok=False, shell_id="%4")
    ss._show_in_typed_pane({"id": "i1"})
    targets = {a[a.index("-t") + 1] for a in sent if a and a[0] == "send-keys" and "-t" in a}
    assert targets == {"%4"}


def test_when_cockpit_doc_succeeds_nothing_is_typed_anywhere(monkeypatch, tmp_path):
    sent = _typed_world(monkeypatch, tmp_path, docs_ok=True, shell_id="%4")
    out = ss._show_in_typed_pane({"id": "i1"})
    assert out["via"] == "cockpit-doc" and not [a for a in sent if a and a[0] == "send-keys"]
