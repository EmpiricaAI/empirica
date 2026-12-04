"""Registering a shared source sends its address and description (goal 4e1595b2, audit 2026-12-04).

Without them a URL source never opened on the phone (Cortex's view had no address) and Cortex's same-address match
never fired. Cortex ignores fields it does not read, so sending them is safe before Cortex accepts them."""

from __future__ import annotations

import json
from unittest.mock import patch

from empirica.cli.command_handlers import artifact_log_commands as alc


def test_register_sends_the_url_and_description():
    seen = {}

    class Resp:
        status = 200

        def read(self):
            return b'{"source": {"id": "s1"}, "adopted_status": "new"}'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def urlopen(req, timeout=0):
        seen.update(json.loads(req.data))
        return Resp()

    with patch("urllib.request.urlopen", urlopen):
        out = alc._register_source_in_cortex(
            "https://c", "tok", "s1", "p1", "Post", "web", "shared", {}, url="https://example.com/a", description="why"
        )
    assert out["registered"] is True
    assert seen["url"] == "https://example.com/a" and seen["description"] == "why"
