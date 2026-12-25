"""A redirect does not take the Cortex sign-in to another server (goal ad84ab0b). urllib sent every header on, the sign-in included.

Real servers on this machine: ``home`` is where the sign-in belongs, ``other`` is another port, so another server."""

from __future__ import annotations

import subprocess
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from empirica.config.credential_redirects import keep_credentials_home, same_server

ROOT = Path(__file__).resolve().parents[1]
SECRET = {
    "Authorization": "Bearer made-up",
    "X-Cortex-Act-As": "u-1",
    "Cookie": "a=b",
    "X-Api-Key": "k",
    "Accept": "text/plain",
}


@pytest.fixture
def servers(monkeypatch):
    """(address of home, address of other, {path: headers received}). home/away/<code> redirects to other, home/near to itself."""
    monkeypatch.setenv("no_proxy", "*")
    got: dict[str, dict] = {}

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            got[self.path] = {k.lower(): v for k, v in self.headers.items()}
            target = {"/near": f"{home}/landed-near", "/away-and-back": f"{other}/back"}.get(self.path)
            if self.path.startswith("/away/"):
                target = f"{other}/landed-away"
            if self.path == "/back":
                target = f"{home}/landed-back"
            self.send_response(
                int(self.path.rsplit("/", 1)[1]) if self.path.startswith("/away/") else 302 if target else 200
            )
            if target:
                self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = _answer

        def log_message(self, *args):
            pass

    running = [ThreadingHTTPServer(("127.0.0.1", 0), Handler) for _ in range(2)]
    home, other = (f"http://127.0.0.1:{s.server_port}" for s in running)
    for server in running:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    yield home, other, got
    for server in running:
        server.shutdown()
        server.server_close()


def _ask(url, **kw):
    urllib.request.urlopen(urllib.request.Request(url, headers=SECRET, **kw), timeout=5).read()


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_no_credential_arrives_at_another_server(servers, code):
    home, _other, got = servers
    keep_credentials_home()
    _ask(f"{home}/away/{code}")
    assert got[f"/away/{code}"]["authorization"] == "Bearer made-up"
    landed = got["/landed-away"]
    assert (
        not {"authorization", "x-cortex-act-as", "cookie", "x-api-key"} & set(landed)
        and landed["accept"] == "text/plain"
    )


def test_a_redirect_on_the_same_server_still_signs_in(servers):
    home, _other, got = servers
    keep_credentials_home()
    _ask(f"{home}/near")
    assert got["/landed-near"]["authorization"] == "Bearer made-up" and got["/landed-near"]["x-cortex-act-as"] == "u-1"


def test_a_credential_dropped_on_the_way_does_not_come_back(servers):
    home, _other, got = servers
    keep_credentials_home()
    _ask(f"{home}/away-and-back")
    assert "authorization" not in got["/back"] and "authorization" not in got["/landed-back"]


def test_a_post_with_a_body_is_covered(servers):
    home, _other, got = servers
    keep_credentials_home()
    _ask(f"{home}/away/302", data=b"{}")
    assert "authorization" not in got["/landed-away"]


@pytest.mark.parametrize(
    "opener", ["urlopen(r, timeout=5)", "urlopen(r, timeout=5, context=ssl.create_default_context())"]
)
@pytest.mark.parametrize(
    "before", ["", "urllib.request.urlopen('data:,x').read()"], ids=["fresh", "opener already built"]
)
def test_reading_any_credential_is_enough_in_a_process_of_its_own(servers, tmp_path, opener, before):
    """What core does: nobody calls the protection, the loader does. Also when urllib's own opener was built earlier."""
    home, _other, got = servers
    code = f"""import ssl, urllib.request
{before}
from empirica.config.credentials_loader import get_credentials_loader
get_credentials_loader().get_cortex_config()
r = urllib.request.Request("{home}/away/302", headers={{"Authorization": "Bearer made-up"}})
urllib.request.{opener}.read()"""
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT), "no_proxy": "*"}
    done = subprocess.run(
        [sys.executable, "-c", code], env=env, cwd=tmp_path, capture_output=True, text=True, timeout=60
    )
    assert done.returncode == 0, done.stderr[-400:]
    assert got["/away/302"]["authorization"] == "Bearer made-up" and "authorization" not in got["/landed-away"]


def test_calling_it_again_changes_nothing():
    keep_credentials_home()
    first = urllib.request.HTTPRedirectHandler.redirect_request
    keep_credentials_home()
    assert urllib.request.HTTPRedirectHandler.redirect_request is first


@pytest.mark.parametrize(
    ("first", "second", "same"),
    [
        ("https://cortex.example/a", "https://CORTEX.example:443/b", True),
        ("http://cortex.example/a", "https://cortex.example/a", True),
        ("https://cortex.example/a", "http://cortex.example/a", False),
        ("https://cortex.example/a", "https://cortex.example:8443/a", False),
        ("https://cortex.example/a", "https://cortex.example.evil.test/a", False),
        ("https://cortex.example/a", "https://cortex.example@evil.test/a", False),
        ("https://cortex.example/a", "https://sub.cortex.example/a", False),
        ("https://cortex.example/a", "https://cortex.example:port/a", False),
        ("http://127.0.0.1:8000/a", "https://127.0.0.1:8001/a", False),
    ],
)
def test_what_counts_as_the_same_server(first, second, same):
    assert same_server(first, second) is same
