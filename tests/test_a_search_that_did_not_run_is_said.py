"""With the vector store down CHECK gave no warning about a logged dead end and no word that nobody had looked (2027-01-01)."""

from __future__ import annotations

import json
import re
import sys
from argparse import Namespace
from pathlib import Path

import pytest

from empirica.cli.command_handlers import _workflow_check, _workflow_preflight
from empirica.core.qdrant import pattern_retrieval as pr
from tests.practice_box import ROOT, VECTORS, _preflight, box  # noqa: F401  # pyright: ignore[reportUnusedImport]


class _Down:
    def collection_exists(self, _name):
        raise ConnectionError("refused")


class _Empty:
    def collection_exists(self, _name):
        return False


@pytest.fixture
def store(monkeypatch):
    def use(client, available=True, vector: list | None = [0.1]):  # noqa: B006
        monkeypatch.setattr("empirica.core.qdrant.vector_store._check_qdrant_available", lambda: available)
        monkeypatch.setattr("empirica.core.qdrant.vector_store._get_embedding_safe", lambda _t: vector)
        monkeypatch.setattr("empirica.core.qdrant.vector_store._get_qdrant_client", lambda *_a, **_k: client)

    return use


@pytest.mark.parametrize(
    ("client", "options", "why"),
    [
        (_Down(), {}, "did not answer"),
        (_Empty(), {"vector": None}, "no embedding model"),
        (None, {"available": False}, "not installed"),
    ],
)
def test_check_and_preflight_say_why(store, client, options, why):
    store(client, **options)
    result: dict = {}
    _workflow_check._check_enrich_patterns(
        result, "p", {"know": 0.8, "uncertainty": 0.2, "context": 0.8}, "regex for braces"
    )
    assert result["patterns"]["state"] == "unavailable" and why in result["patterns"]["reason"]
    if options.get("available", True):
        block = _workflow_preflight._patterns_block(pr.retrieve_task_patterns("p", "regex for braces"))
        assert block["state"] == "unavailable" and why in block["reason"]


def test_a_search_that_ran_and_found_nothing_is_no_alarm(store):
    store(_Down())
    pr.check_against_patterns("p", "x")
    store(_Empty())  # and what the last one could not do is not carried over
    result: dict = {}
    _workflow_check._check_enrich_patterns(
        result, "p", {"know": 0.8, "uncertainty": 0.2, "context": 0.8}, "regex for braces"
    )
    assert result == {}
    assert _workflow_preflight._patterns_block(pr.retrieve_task_patterns("p", "regex"))["state"] == "empty"


def test_through_the_command_line(box):  # noqa: F811
    _practice, run = box
    opened = _preflight(run)

    def cli(*argv: str, stdin: str = ""):
        return run(sys.executable, "-m", "empirica.cli.cli_core", *argv, stdin=stdin)

    sent = {
        "session_id": opened["session_id"],
        "vectors": {**VECTORS, "uncertainty": 0.2},
        "reasoning": "regex for braces",
    }
    said = cli("check-submit", "-", stdin=json.dumps(sent)).stdout
    assert json.loads(said[said.index("{") :])["patterns"]["state"] == "unavailable"
    checked = cli("pattern-check", "--session-id", opened["session_id"], "--approach", "regex for braces")
    assert checked.returncode == 1 and "Not checked" in checked.stdout and "confidence" not in checked.stdout
    missing = cli("assess-component", "nope.py")
    assert missing.returncode == 1 and "there is no nope.py" in missing.stderr
    assert cli("concept-build").returncode == 1


def test_no_advice_names_a_package_that_is_not_ours():
    """``pip install empirica-something``: a name nobody has registered can be taken by anybody."""
    published = {"empirica"}
    told = {}
    for path in [
        *(ROOT / "empirica").rglob("*.py"),
        *(ROOT / "empirica").rglob("*.md"),
        *(ROOT / "docs").rglob("*.md"),
        ROOT / "README.md",
    ]:
        for name in re.findall(
            r"pip(?:x)? install (?:--?[\w-]+ )*['\"]?(empirica[\w-]*)", Path(path).read_text(errors="ignore")
        ):
            if name not in published:
                told.setdefault(name, []).append(str(path.relative_to(ROOT)))
    assert told == {}


def test_pattern_check_as_json_says_unknown(store, monkeypatch, capsys):
    from empirica.cli.command_handlers.memory_commands import handle_pattern_check_command

    store(_Down())
    args = Namespace(
        session_id="s", project_id="p", approach="x", know=0.8, uncertainty=0.2, threshold=0.7, output="json"
    )
    monkeypatch.setattr(
        "empirica.data.session_database.SessionDatabase", lambda *_a, **_k: Namespace(close=lambda: None)
    )
    handle_pattern_check_command(args)
    said = json.loads(capsys.readouterr().out)
    assert said["risk_level"] == "unknown" and said["recommendation"] == "not checked"
