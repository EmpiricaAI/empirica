"""The cockpit's messages view (I): the person reads the practice's mail, and what it shows counts as read by the person,
apart from what the AI read (David, 2026-12-12, goal fb1b5b1f)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from empirica.core import mailbox_seen
from empirica.core.cockpit import bar

INBOX = [
    {"id": "prop_fyi", "type": "collab_brief", "created_at": "2026-12-12T08:00:00Z", "source_claude": "empirica.david.cortex",
     "title": "An FYI", "summary": "word " * 400},
    {"id": "prop_req", "type": "code_change_request", "created_at": "2026-12-11T08:00:00Z",
     "source_claude": "empirica.david.empirica-mesh-support", "title": "A request", "summary": "please do it"},
]  # fmt: skip


def _run(argv, **kw):
    body = {"proposals": [] if "--outbox" in argv else INBOX}
    return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(body), stderr="")


def test_the_two_readers_are_kept_apart(tmp_path):
    mailbox_seen.mark_seen("p", "prop_a", home=tmp_path)
    mailbox_seen.mark_seen("p", "prop_b", home=tmp_path, reader="human")
    assert mailbox_seen.seen_ids("p", home=tmp_path) == {"prop_a"}
    assert mailbox_seen.seen_ids("p", home=tmp_path, reader="human") == {"prop_b"}
    mailbox_seen.mark_seen("p", "prop_c", home=tmp_path, reader="nobody")
    assert mailbox_seen.seen_ids("p", home=tmp_path, reader="nobody") == set()


def test_the_text_marks_new_mail_and_cuts_long_summaries():
    text = bar.messages_text("empirica", INBOX, read={"prop_req"})
    assert "2 waiting, 1 new" in text
    assert "NEW collab_brief from cortex" in text and "    code_change_request from empirica-mesh-support" in text
    assert text.index("An FYI") < text.index("A request"), "newest first"
    assert "…" in text and text.count("word") < 400


def test_an_unreadable_mailbox_says_so():
    assert "could not be read" in bar.messages_text("empirica", None, set())
    assert "nothing waiting" in bar.messages_text("empirica", [], set())


def test_opening_the_view_marks_what_it_shows_as_read_by_the_person(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(bar.launcher_state, "COCKPIT_DIR", tmp_path / "cockpit")
    shown = {}
    monkeypatch.setattr(
        "empirica.core.cockpit.bar_pager.run", lambda path, title: shown.update(text=Path(path).read_text()) or 0
    )
    assert bar.mail_count("empirica", str(tmp_path), run=_run) == 2
    assert bar.messages_view("empirica", str(tmp_path), run=_run) == 0
    assert "A request" in shown["text"]
    assert mailbox_seen.seen_ids("empirica", reader="human") == {"prop_fyi", "prop_req"}
    assert mailbox_seen.seen_ids("empirica") == set(), "the AI's reads are untouched"
    assert bar.mail_count("empirica", str(tmp_path), run=_run) == 1, "the opened FYI leaves; the request stays"


def test_i_outside_a_practice_says_why(monkeypatch, tmp_path):
    said = []
    monkeypatch.setattr(
        bar, "_tmux", lambda *a: subprocess.CompletedProcess(a, 0, stdout=str(tmp_path) + "\n", stderr="")
    )
    monkeypatch.setattr(bar, "_say", lambda client, text, **kw: said.append(text))
    monkeypatch.setattr(bar, "_popup", lambda *a, **kw: said.append("popup"))
    bar._messages("%1", None)
    assert said and "not in a practice" in said[0]


def test_i_in_a_practice_opens_the_popup(monkeypatch, tmp_path):
    (tmp_path / ".empirica").mkdir()
    (tmp_path / ".empirica" / "project.yaml").write_text("ai_id: empirica\n")
    calls = []
    monkeypatch.setattr(
        bar, "_tmux", lambda *a: subprocess.CompletedProcess(a, 0, stdout=str(tmp_path) + "\n", stderr="")
    )
    monkeypatch.setattr(bar, "_popup", lambda client, command, **kw: calls.append(command))
    bar._messages("%1", None)
    assert calls and "messages-view --ai-id empirica" in calls[0]


def test_nothing_is_marked_read_when_the_viewer_did_not_show_it(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(bar.launcher_state, "COCKPIT_DIR", tmp_path / "cockpit")

    def crashed(path, title):
        raise RuntimeError("curses gone")

    monkeypatch.setattr("empirica.core.cockpit.bar_pager.run", crashed)
    assert bar.messages_view("empirica", str(tmp_path), run=_run) == 1
    assert mailbox_seen.seen_ids("empirica", reader="human") == set()


def test_an_ai_id_ending_in_human_does_not_share_the_persons_file(tmp_path):
    mailbox_seen.mark_seen("foo.human", "prop_ai", home=tmp_path)
    assert mailbox_seen.seen_ids("foo", home=tmp_path, reader="human") == set()
