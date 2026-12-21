"""A transient ImportError must not disable Qdrant for the process's life (cortex, prop_vxjwtfzxebcv5coelntrkgqoi4).

Two request threads importing qdrant_client at once can make one of them see "cannot import name X from partially
initialized module". `_check_qdrant_available` cached that as "not available", and every later caller in a long-running
process (Cortex, a listener) saw Qdrant off until a restart. Only the not-installed case may be cached.
"""

from __future__ import annotations

import builtins

import pytest

from empirica.core.qdrant import connection


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch):
    monkeypatch.setattr(connection, "_qdrant_available", None)
    monkeypatch.setattr(connection, "_qdrant_warned", False)
    monkeypatch.delenv("EMPIRICA_ENABLE_EMBEDDINGS", raising=False)


def _failing_import(monkeypatch, exc: BaseException, times: int):
    real = builtins.__import__
    left = {"n": times}

    def fake(name, *args, **kwargs):
        if name == "qdrant_client" and left["n"] > 0:
            left["n"] -= 1
            raise exc
        return real(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake)


def test_a_partial_import_is_retried_on_the_next_call(monkeypatch):
    pytest.importorskip("qdrant_client")
    err = ImportError("cannot import name 'AsyncApiClient' from partially initialized module 'qdrant_client.http'")
    _failing_import(monkeypatch, err, times=1)
    assert connection._check_qdrant_available() is False
    assert connection._qdrant_available is None  # not cached
    assert connection._check_qdrant_available() is True


def test_not_installed_is_cached(monkeypatch):
    err = ModuleNotFoundError("No module named 'qdrant_client'", name="qdrant_client")
    _failing_import(monkeypatch, err, times=5)
    assert connection._check_qdrant_available() is False
    assert connection._qdrant_available is False


def test_a_missing_dependency_of_qdrant_is_not_cached_as_not_installed(monkeypatch):
    # near miss: a ModuleNotFoundError for something qdrant_client imports is not "qdrant_client is not installed"
    err = ModuleNotFoundError("No module named 'grpc'", name="grpc")
    _failing_import(monkeypatch, err, times=1)
    assert connection._check_qdrant_available() is False
    assert connection._qdrant_available is None


def test_disabled_by_env_is_cached(monkeypatch):
    monkeypatch.setenv("EMPIRICA_ENABLE_EMBEDDINGS", "false")
    assert connection._check_qdrant_available() is False
    assert connection._qdrant_available is False
