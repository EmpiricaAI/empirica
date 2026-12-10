"""The CRM's rename to Empirica records aliases the connector key (David 2026-12-10). The prefix a model sees changes with
the key, so the read tools must stay noetic under both, and the writes stay gated under both."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_HOOK = Path(__file__).resolve().parents[1] / "empirica/plugins/claude-code-integration/hooks/sentinel-gate.py"


def _gate():
    spec = importlib.util.spec_from_file_location("sentinel_gate_crm", _HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_reads_are_noetic_under_both_keys_and_writes_are_not():
    reads = _gate().NOETIC_MCP_CRM_READS
    for key in ("empirica-crm", "empirica-records"):
        assert f"mcp__{key}__crm_get" in reads and f"mcp__{key}__crm_consent_state" in reads
        assert f"mcp__{key}__crm_upsert_contact" not in reads
        assert f"mcp__{key}__crm_record_consent_event" not in reads
    assert "mcp__empirica-recordz__crm_get" not in reads
