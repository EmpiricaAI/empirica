"""A listener that restarts while the network is down polled under its short name and read an empty inbox (prop_gyy346yd, 2026-12-31)."""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any

import pytest

from empirica.core.loop_scheduler import content_poll as cp

URL, NAME, ADDRESS = "https://c.test", "lab", "org.ann.lab"


def _roster(*names: str) -> dict:
    rows = [{"ai_id_short": n, "ai_id_mesh": f"org.ann.{n}"} for n in names]
    return {"self": {"tenant_slug": "ann"}, "org": {"tenants": [{"tenant_slug": "ann", "projects": rows}]}}


@pytest.fixture
def net(monkeypatch, tmp_path):
    """What the network answers; None is an outage. ``restart`` forgets what a process knew, and nothing on disk."""
    monkeypatch.setenv("HOME", str(tmp_path))
    state: dict[str, Any] = {"roster": _roster(NAME), "asked": []}

    def answer(request, timeout=None):
        state["asked"].append(request.full_url)
        if state["roster"] is None:
            raise urllib.error.URLError("no network")
        return io.BytesIO(json.dumps(state["roster"] if "/roster" in request.full_url else {"proposals": []}).encode())

    monkeypatch.setattr(cp, "open_url", answer)

    def restart():
        for known in (cp._CANONICAL_AI_ID_CACHE, cp._CANONICAL_FAILED_AT, cp._ROSTER_SILENT):
            known.clear()

    restart()
    state["restart"] = restart
    yield state
    restart()


@pytest.mark.parametrize("bearer", ["same", "renewed"])
def test_a_start_during_an_outage_uses_the_last_address(net, bearer):
    assert cp._resolve_canonical_ai_id(URL, "same", NAME) == ADDRESS
    net["roster"] = None
    net["restart"]()
    for fresh in (False, False, True):  # the second call is inside the failure window
        assert cp._resolve_canonical_ai_id(URL, bearer, NAME, fresh=fresh) == ADDRESS


def test_nothing_secret_is_kept(net, tmp_path):
    cp._resolve_canonical_ai_id(URL, "s3cret-bearer", NAME)
    files = list((tmp_path / ".empirica" / "addresses").iterdir())
    assert len(files) == 1 and "s3cret" not in files[0].read_text() + files[0].name


def test_never_learned_is_a_failed_fetch_and_not_an_empty_inbox(net, tmp_path):
    net["roster"] = None
    with pytest.raises(OSError):
        cp.fetch_cortex_inbox(URL, "k", NAME)
    with pytest.raises(cp.ContentPollUnreachable):
        cp.poll_and_diff(
            instance_id=NAME,
            loop_name="loop",
            cortex_url=URL,
            api_key="k",
            state_path=tmp_path / "s.json",
            raise_on_unreachable=True,
        )
    assert not any("/orchestration/" in u for u in net["asked"]) and not (tmp_path / "s.json").exists()


def test_the_roster_decides_when_it_answers(net):
    cp._resolve_canonical_ai_id(URL, "k", NAME)
    net["restart"]()
    net["roster"] = _roster("other")
    assert cp._resolve_canonical_ai_id(URL, "k", NAME) == NAME
    assert cp.fetch_cortex_inbox(URL, "k", NAME) == []  # an answer without this practice is an answer


@pytest.mark.parametrize("held", ["[]", "{", '{"address": "org.ann.other"}', '{"address": "lab"}', '{"address": 3}'])
def test_a_damaged_file_is_not_an_address(net, held):
    cp._resolve_canonical_ai_id(URL, "k", NAME)
    cp._address_file(URL, NAME).write_text(held)
    net["roster"] = None
    net["restart"]()
    assert cp._resolve_canonical_ai_id(URL, "k", NAME) == NAME
    net["roster"] = _roster(NAME)
    assert cp._resolve_canonical_ai_id(URL, "k", NAME, fresh=True) == ADDRESS  # and the next answer repairs it
    assert cp._remembered_address(URL, NAME) == ADDRESS
