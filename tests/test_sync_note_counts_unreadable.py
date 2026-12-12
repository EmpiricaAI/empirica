"""When git cannot list the note refs, sync says so instead of counting zero (silent-handler pass, goal 61da889f)."""

from __future__ import annotations

import subprocess

from empirica.cli.command_handlers import sync_commands as sc


def test_a_failed_listing_is_none_with_its_cause(monkeypatch):
    def run(argv, **kw):
        return subprocess.CompletedProcess(argv, 128, stdout="", stderr="fatal: not a git repository")

    monkeypatch.setattr(sc.subprocess, "run", run)
    errors: list[str] = []
    assert sc._count_local_notes(errors) is None and "not a git repository" in errors[0]


def test_a_working_listing_still_counts(monkeypatch):
    def run(argv, **kw):
        return subprocess.CompletedProcess(argv, 0, stdout="refs/notes/breadcrumbs\n", stderr="")

    monkeypatch.setattr(sc.subprocess, "run", run)
    counts = sc._count_local_notes()
    assert counts is not None and sum(counts.values()) >= 1
