"""A stored Cortex token goes only to the host it was issued for (triage 36f3ddcc, 2026-12-10): with --cortex-url and
no --api-key, the hosted bearer was paired with whatever URL was given; the guard covered only the local edition."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from empirica.cli.command_handlers import practice_context_commands as pc
from empirica.cli.command_handlers import projects_commands as pj

HOSTED = {"url": "https://cortex.getempirica.com", "bearer": "SECRET", "edition": "hosted"}


@pytest.fixture(autouse=True)
def stored(monkeypatch):
    monkeypatch.setattr("empirica.core.mesh_endpoint.mesh_bearer", lambda: dict(HOSTED))


@pytest.mark.parametrize("resolve", [pj._resolve_cortex_config, pc._resolve_cortex_config])
def test_another_host_gets_no_stored_token(resolve):
    url, key = resolve(SimpleNamespace(cortex_url="https://evil.example.com", api_key=None))
    assert url == "https://evil.example.com" and key is None


@pytest.mark.parametrize("resolve", [pj._resolve_cortex_config, pc._resolve_cortex_config])
def test_the_same_host_keeps_it_and_an_explicit_key_goes_where_asked(resolve):
    assert resolve(SimpleNamespace(cortex_url="https://cortex.getempirica.com/", api_key=None))[1] == "SECRET"
    assert resolve(SimpleNamespace(cortex_url=None, api_key=None)) == ("https://cortex.getempirica.com", "SECRET")
    assert resolve(SimpleNamespace(cortex_url="https://other.example", api_key="MINE")) == (
        "https://other.example",
        "MINE",
    )


@pytest.mark.parametrize("resolve", [pj._resolve_cortex_config, pc._resolve_cortex_config])
def test_a_token_with_no_recorded_host_goes_to_no_override(resolve, monkeypatch):
    monkeypatch.setattr("empirica.core.mesh_endpoint.mesh_bearer", lambda: {"url": None, "bearer": "SECRET"})
    assert resolve(SimpleNamespace(cortex_url="https://evil.example.com", api_key=None))[1] is None


def test_same_origin_holds_its_near_misses():
    from empirica.core.mesh_endpoint import same_origin

    assert same_origin("https://cortex.getempirica.com/x", "https://CORTEX.getempirica.com:443")
    assert not same_origin("evil.com", "cortex.getempirica.com")  # no scheme: no host, never equal
    assert not same_origin("evil.com", "evil.com")
    assert not same_origin("https://h:abc", "https://h")  # a bad port is no origin, not a traceback
    assert not same_origin("https://cortex.getempirica.com", "http://cortex.getempirica.com")
