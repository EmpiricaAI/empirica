"""Setup registers this machine's harness with Cortex (goal efb6e20e); Cortex derives harness_class from its own map."""

from __future__ import annotations

import json

from empirica.core import practitioner_registration as pr


def test_the_harness_is_detected_and_only_the_harness_is_sent():
    assert pr.detect_harness({}) == "claude-code"
    assert pr.detect_harness({"CODEX_THREAD_ID": "019f"}) == "codex"
    assert pr.detect_harness({"EMPIRICA_HARNESS": "Gemini-CLI"}) == "gemini-cli"
    body = pr.registration_body({"SHELL": "/usr/bin/zsh"})
    assert body["shell"] == "zsh" and body["harness"] == "claude-code" and "harness_class" not in body


def test_register_posts_to_cortex_and_reports_every_outcome():
    sent = []

    def post(url, body, bearer):
        sent.append((url, json.loads(body), bearer))
        return 200

    ok = pr.register(resolve_bearer=lambda: {"url": "https://c.test/", "bearer": "t"}, http_post=post, environ={})
    assert ok["registered"] and sent[0][0] == "https://c.test/v1/users/me/registration" and sent[0][2] == "t"
    assert pr.register(resolve_bearer=lambda: {}, http_post=post, environ={})["reason"] == "not signed in to Cortex"
    bad = pr.register(resolve_bearer=lambda: {"url": "u", "bearer": "t"}, http_post=lambda *a: 400, environ={})
    assert bad == {"registered": False, "reason": "Cortex answered 400", "body": bad["body"]}
