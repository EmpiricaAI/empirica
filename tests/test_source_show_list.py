"""Several items in one show message (goal 83bf57c0; David 2026-12-10: one notification, a list, all or nothing; cortex
ab53bc05: POST /v1/show with items)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from empirica.cli.command_handlers import source_show_commands as ss

ITEMS = {
    "src-shared-1": {"kind": "source", "ref": "cx-1", "visibility": "shared", "id": "src-shared-1"},
    "art-shared-2": {"kind": "artifact", "ref": "art-shared-2", "visibility": "shared", "id": "art-shared-2"},
    "src-local-3": {"kind": "source", "ref": "src-local-3", "visibility": "local", "id": "src-local-3"},
}


@pytest.fixture
def world(monkeypatch):
    sent = []

    class _DB:
        conn = None

        def close(self):
            pass

    monkeypatch.setattr(ss, "_open_db", lambda: _DB())
    monkeypatch.setattr(ss, "resolve", lambda conn, ref: ITEMS.get(ref))
    monkeypatch.setattr(ss, "_cortex", lambda args: ("https://cortex.invalid", "tok"))
    monkeypatch.setattr(ss, "_ensure_body_on_cortex", lambda *a, **k: None)

    def post(url, bearer, payload, timeout=30.0):
        sent.append(payload)
        return 200, {"ok": True, "list_ref": "L1", "sent": True, "link_expires_at": "2026-12-11T21:00:00Z"}

    monkeypatch.setattr(ss, "_post_json", post)
    return sent


def _args(*refs, **kw):
    return SimpleNamespace(
        ref=list(refs),
        output="json",
        to=kw.get("to", "auto"),
        share_with=kw.get("share_with"),
        practice=None,
        watch=False,
        cited=kw.get("cited", False),
    )


def test_several_shared_items_go_as_one_list(world, capsys):
    assert ss.handle_source_show_command(_args("src-shared-1", "art-shared-2")) == 0
    assert world == [{"items": [{"kind": "source", "ref": "cx-1"}, {"kind": "artifact", "ref": "art-shared-2"}]}]
    assert json.loads(capsys.readouterr().out)["list_ref"] == "L1"


@pytest.mark.parametrize(
    "refs, error", [(("src-shared-1", "nope"), "not_found"), (("src-shared-1", "src-local-3"), "local")]
)
def test_one_bad_item_sends_nothing(world, capsys, refs, error):
    assert ss.handle_source_show_command(_args(*refs)) == 1
    assert world == [] and json.loads(capsys.readouterr().out)["error"] == error


def test_the_pane_takes_one_at_a_time_and_the_cap_holds(world, capsys):
    assert ss.handle_source_show_command(_args("src-shared-1", "art-shared-2", to="pane")) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "one_at_a_time"
    assert ss.handle_source_show_command(_args(*[f"ref-{i}" for i in range(21)])) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "too_many" and world == []


def test_share_with_carries_to(world):
    ss.handle_source_show_command(_args("src-shared-1", "art-shared-2", share_with="empirica.david.empirica-cortex"))
    assert world[0]["to"] == "empirica.david.empirica-cortex"


def test_cited_and_a_bad_seat_are_refused_before_anything_is_sent(world, capsys):
    assert ss.handle_source_show_command(_args("src-shared-1", "art-shared-2", cited=True)) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "cited_one_at_a_time"
    assert ss.handle_source_show_command(_args("src-shared-1", "art-shared-2", share_with="david")) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "bad_seat" and world == []


def test_duplicates_are_one_item(world):
    ss.handle_source_show_command(_args("src-shared-1", "art-shared-2", "src-shared-1"))
    assert len(world[0]["items"]) == 2


def test_second_pass_cases(world, monkeypatch, capsys):
    ITEMS["src-shared"] = ITEMS["src-shared-1"]  # a prefix resolving to the same item
    ss.handle_source_show_command(_args("src-shared-1", "src-shared", "art-shared-2"))
    assert len(world[-1]["items"]) == 2
    capsys.readouterr()
    assert ss.handle_source_show_command(_args("", "")) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "no_ref"
    monkeypatch.setattr(ss, "_post_json", lambda *a, **k: (403, {"error": "empirica.x.unknown: not available to you"}))
    ss.handle_source_show_command(_args("src-shared-1", "art-shared-2"))
    assert "hint" not in json.loads(capsys.readouterr().out)  # a seat refusal is not an item Cortex lacks


@pytest.fixture
def uploads(world, monkeypatch):
    """Cortex's quiet upload (46047bf5e): X-Show-Notify: 0 stores a local item and answers its ref with no push."""
    calls = []
    monkeypatch.setattr(ss, "_local_body", lambda item: (b"text", "text/markdown", item["id"]))

    def post_bytes(url, bearer, data, headers, timeout=30.0):
        calls.append(headers)
        return 200, {"ok": True, "kind": "source", "ref": f"local_{headers['X-Show-Local-Id']}", "notified": False}

    monkeypatch.setattr(ss, "_post_bytes", post_bytes)
    return calls


def test_a_local_item_rides_in_the_list_with_upload_once_and_only_the_list_notifies(world, uploads):
    args = _args("src-shared-1", "src-local-3")
    args.upload_once = True
    assert ss.handle_source_show_command(args) == 0
    assert [h["X-Show-Notify"] for h in uploads] == ["0"]
    assert world == [{"items": [{"kind": "source", "ref": "cx-1"}, {"kind": "source", "ref": "local_src-local-3"}]}]


def test_without_upload_once_a_local_item_still_sends_nothing(world, uploads, capsys):
    assert ss.handle_source_show_command(_args("src-shared-1", "src-local-3")) == 1
    assert uploads == [] and world == [] and json.loads(capsys.readouterr().out)["error"] == "local"


def test_a_local_item_is_never_uploaded_for_someone_else(world, uploads, capsys):
    args = _args("src-shared-1", "src-local-3", share_with="o.t.p")
    args.upload_once = True
    assert ss.handle_source_show_command(args) == 1
    assert uploads == [] and world == [] and json.loads(capsys.readouterr().out)["error"] == "local"


def test_a_failed_upload_sends_no_list(world, monkeypatch, capsys):
    monkeypatch.setattr(ss, "_local_body", lambda item: (b"text", "text/markdown", item["id"]))
    monkeypatch.setattr(ss, "_post_bytes", lambda *a, **k: (429, {"ok": False}))
    args = _args("src-shared-1", "src-local-3")
    args.upload_once = True
    assert ss.handle_source_show_command(args) == 1
    out = json.loads(capsys.readouterr().out)
    assert world == [] and out["error"] == "limit_reached" and out["refs"] == ["src-local-3"]
