"""Onboarding step 6 (Cortex prop_zkusssqai, goal cd6a742d): provisioning adopts the server's id when registration diverges.

Cortex's register response says diverged=true when it kept a different id than the one posted. A practice this provisioning
run just created has a brand-new store that no live session depends on, so its register runs with --reconcile and the store
takes the server's id. A practice that was already registered is not re-keyed automatically: live data needs a person's
--reconcile.
"""

from __future__ import annotations

import types

from empirica.cli.command_handlers import provision_practice_commands as pp


def _step(monkeypatch, tmp_path, already):
    calls = []
    monkeypatch.setattr(pp, "_already_registered", lambda proj_dir: already)
    step = pp._register_step(
        types.SimpleNamespace(no_cortex=False),
        tmp_path,
        False,
        run=lambda cmd, cwd, dry: calls.append(cmd) or (True, "{}"),
    )
    return calls[0], step


def test_a_newly_provisioned_practice_registers_with_reconcile(monkeypatch, tmp_path):
    cmd, step = _step(monkeypatch, tmp_path, already=False)
    assert "--reconcile" in cmd and step["changed"] is True


def test_an_already_registered_practice_is_not_rekeyed_automatically(monkeypatch, tmp_path):
    cmd, step = _step(monkeypatch, tmp_path, already=True)
    assert "--reconcile" not in cmd and step.get("already_registered") is True


def test_no_cortex_still_skips_cortex(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(pp, "_already_registered", lambda proj_dir: False)
    pp._register_step(
        types.SimpleNamespace(no_cortex=True),
        tmp_path,
        False,
        run=lambda cmd, cwd, dry: calls.append(cmd) or (True, ""),
    )
    assert "--no-cortex" in calls[0] and "--reconcile" not in calls[0]
