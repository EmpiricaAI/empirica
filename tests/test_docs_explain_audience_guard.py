"""A key absent from the payload must not pass the guard and then be indexed.

Reported by a peer practice as `docs-explain error: 'audience'` — a bare key name
where an answer should have been.

    if result.get("audience") != "all":
        print(f"👤 Audience: {result['audience']}")

The guard is safe (`.get`); the use is not (`[]`). An ABSENT audience returns
None, `None != "all"` is True, control ENTERS the branch, and it then KeyErrors
on the very key whose absence let it in.

**The missing key passes the guard because it is missing.** That inversion is
what makes it survive review: the guard looks defensive, and the failure only
appears for payloads that omit the field entirely — which is exactly what
generate_semantic_index.py writes (keys: concepts, description, doc_type, tags —
no audience).
"""

from __future__ import annotations

import pytest

from empirica.cli.command_handlers.docs_commands import _print_explain_human_output


@pytest.mark.parametrize(
    ("payload", "expect_line"),
    [
        ({"ok": True, "query": "q", "search_mode": "keyword"}, False),  # absent — the bug
        ({"ok": True, "query": "q", "search_mode": "keyword", "audience": "all"}, False),
        ({"ok": True, "query": "q", "search_mode": "keyword", "audience": "developer"}, True),
        ({"ok": True, "query": "q", "search_mode": "keyword", "audience": "user"}, True),
        # The AI-first default. Now emitted on EVERY index entry, so rendering
        # it would put a content-free line under every answer.
        ({"ok": True, "query": "q", "search_mode": "keyword", "audience": "ai"}, False),
        ({"ok": True, "query": "q", "search_mode": "keyword", "audience": None}, False),
        ({"ok": True, "query": "q", "search_mode": "keyword", "audience": ""}, False),
    ],
)
def test_audience_rendering_never_raises_on_a_missing_key(payload, expect_line, capsys):
    """POSITIVE CONTROL is the first case: an absent audience used to raise."""
    _print_explain_human_output(payload)

    out = capsys.readouterr().out
    assert ("👤 Audience:" in out) is expect_line


def test_the_index_emits_an_audience_so_the_guard_is_not_vacuous():
    """A guard on a key nothing ever writes is decoration.

    The peer who reported the KeyError made the sharper point: fixing the
    render leaves `audience` absent from every entry the scanner produces, so
    the branch simply never runs. The field has to exist at the source.
    """
    from empirica.core.docs.semantic_scan import classify_audience

    assert classify_audience("docs/human/end-users/GUIDE.md") == "user"
    assert classify_audience("docs/human/developers/API.md") == "developer"
    assert classify_audience("docs/architecture/TRIGGER_MODEL.md") == "ai"
    assert classify_audience("docs\\human\\end-users\\GUIDE.md") == "user", "windows separators"


def test_the_cli_classifier_does_not_carry_its_own_copy_of_the_rule(monkeypatch):
    """Two hand-maintained copies of a classifier drift. One definition.

    The agent must answer whatever the canonical rule answers: the same verdict on
    real paths, and the rule's verdict even when the rule changes under it."""
    from empirica.cli.command_handlers.docs_commands import EpistemicDocsAgent
    from empirica.core.docs import semantic_scan

    agent = object.__new__(EpistemicDocsAgent)  # the classifier reads no instance state
    paths = (
        "docs/human/end-users/QUICKSTART.md",
        "docs/human/developers/CLI.md",
        "docs/architecture/DISPATCH_BUS.md",
        "README.md",
    )
    assert [agent._classify_audience(p) for p in paths] == [semantic_scan.classify_audience(p) for p in paths]

    monkeypatch.setattr(semantic_scan, "classify_audience", lambda _p: "rule-changed-here")
    assert agent._classify_audience("docs/human/end-users/QUICKSTART.md") == "rule-changed-here", "must delegate"
