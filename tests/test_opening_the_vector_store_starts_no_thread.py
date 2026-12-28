"""The version check of qdrant-client runs in a daemon thread; a command that ended meanwhile crashed after its work (2026-12-28)."""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("qdrant_client")


def test_a_client_starts_no_thread(monkeypatch):
    from empirica.core.qdrant import connection

    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.name))
    connection.open_client(url="http://127.0.0.1:9")
    assert started == []


def test_an_older_library_without_the_switch_is_called_without_it(monkeypatch):
    from empirica.core.qdrant import connection

    class Older:
        def __init__(self, url=None, **kwargs):
            self.said = {"url": url, **kwargs}

    monkeypatch.setattr(connection, "_get_qdrant_imports", lambda: (Older, None, None, None))
    client: Any = connection.open_client(url="u")
    assert client.said == {"url": "u"}


def test_every_connection_to_a_server_is_opened_there():
    root = Path(__file__).resolve().parents[1] / "empirica"
    direct = [
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if re.search(r"= ?QdrantClient\((?!path)|return QdrantClient\((?!path)", p.read_text())
    ]
    assert direct == ["core/qdrant/connection.py"]
