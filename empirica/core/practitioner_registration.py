"""Register this practitioner's machine and harness with Cortex (goal efb6e20e, harness taxonomy v2 ratified by David).

Cortex's ``POST /v1/users/me/registration`` keeps one row per person: os, distro, shell, harness and harness_class. Core never
called it, so the fleet showed the harness blank. Core sends ``harness`` only for the class: Cortex derives ``harness_class``
from its own map (claude-code and codex are ``cli``), so there is one map, Cortex's. Best effort: a failure is reported,
never raised.
"""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path
from typing import Any


def detect_harness(environ=None) -> str:
    env = os.environ if environ is None else environ
    explicit = (env.get("EMPIRICA_HARNESS") or "").strip().lower()
    if explicit:
        return explicit
    if env.get("CODEX_THREAD_ID"):
        return "codex"
    return "claude-code"


def _distro() -> str:
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("ID="):
                return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    return "macos" if platform.mac_ver()[0] else ""


def registration_body(environ=None) -> dict[str, Any]:
    env = os.environ if environ is None else environ
    return {
        "os": platform.system().lower(),
        "distro": _distro(),
        "shell": Path(env.get("SHELL") or "").name,
        "harness": detect_harness(env),
    }


def register(*, resolve_bearer=None, http_post=None, environ=None) -> dict[str, Any]:
    """POST the registration with the default sign-in. Returns {registered, reason, body}; never raises."""
    body = registration_body(environ)
    try:
        if resolve_bearer is None:
            from empirica.core.auth.cortex_oauth import cortex_bearer

            creds = cortex_bearer() or {}
        else:
            creds = resolve_bearer() or {}
    except Exception as e:
        return {"registered": False, "reason": f"sign-in unreadable: {type(e).__name__}", "body": body}
    url, bearer = creds.get("url"), creds.get("bearer")
    if not (url and bearer):
        return {"registered": False, "reason": "not signed in to Cortex", "body": body}
    status = (http_post or _http_post)(f"{url.rstrip('/')}/v1/users/me/registration", json.dumps(body).encode(), bearer)
    if not 200 <= status < 300:
        return {"registered": False, "reason": f"Cortex answered {status}", "body": body}
    return {"registered": True, "reason": None, "body": body}


def _http_post(url: str, body: bytes, bearer: str, timeout: float = 10.0) -> int:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        url, data=body, method="POST", headers={"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return -1
