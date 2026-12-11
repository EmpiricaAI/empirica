"""A 501 from a server without the capability is said by name at the callers of the five routes cortex made contract
rows (d0c3bdeb), not as a bare "HTTP 501" (goal 4103d1b1)."""

from __future__ import annotations

import io
import json
import urllib.error

import pytest

from empirica.cli.command_handlers import graph_commands, source_show_commands


def _raise_501(capability):
    def urlopen(req, timeout=None):
        body = io.BytesIO(json.dumps({"capability": capability}).encode())
        raise urllib.error.HTTPError(req.full_url, 501, "Not Implemented", {}, body)  # type: ignore[arg-type]

    return urlopen


@pytest.mark.parametrize(
    "call, capability",
    [
        (lambda: source_show_commands._post_json("http://x/v1/show", "k", {}), "show.send"),
        (lambda: source_show_commands._post_bytes("http://x/v1/show/upload", "k", b"x", {}), "show.send"),
        (lambda: graph_commands._patch_json("http://x/v1/sources/abc", "k", {}), "sources.shared"),
    ],
)
def test_the_helpers_name_the_missing_capability(monkeypatch, call, capability):
    monkeypatch.setattr("urllib.request.urlopen", _raise_501(capability))
    status, body = call()
    assert status == 501 and body["error"] == f"not available on this server: {capability}"


def test_a_non_501_error_body_is_left_alone(monkeypatch):
    def urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO(b'{"detail": "x"}'))  # type: ignore[arg-type]

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    status, body = source_show_commands._post_json("http://x/v1/show", "k", {})
    assert status == 404 and "error" not in body
