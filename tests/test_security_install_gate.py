"""Install gate of the security seat (goal 60433401): ask before installing a package the repo does not depend on.

The registry is faked; nothing here touches the network or this machine's practices."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from empirica.core.security import install_gate as ig


@pytest.mark.parametrize(
    "command, expected",
    [
        ("pip install requests", [("pypi", "requests")]),
        ("python3 -m pip install 'Flask_Login>=0.6' -U", [("pypi", "flask-login")]),
        ("uv pip install -r requirements.txt colorama", [("pypi", "colorama")]),
        ("uv add httpx[http2]", [("pypi", "httpx")]),
        ("poetry add pydantic", [("pypi", "pydantic")]),
        ("pipx install ruff", [("pypi", "ruff")]),
        ("npm install left-pad @types/node@20", [("npm", "left-pad"), ("npm", "@types/node")]),
        ("pnpm add -D vitest", [("npm", "vitest")]),
        ("yarn add react@18", [("npm", "react")]),
        ("cargo add serde --features derive", [("cargo", "serde")]),
        ("go get github.com/spf13/cobra@v1.8.0", [("go", "github.com/spf13/cobra")]),
        ("cd x && sudo pip install foo; echo done", [("pypi", "foo")]),
        # 1.20.0 sweep: prefixes with their own flags, global flags before the subcommand, wrappers, fetch-and-run
        ("sudo -H pip install foo", [("pypi", "foo")]),
        ("sudo -u root env FOO=1 pip install foo", [("pypi", "foo")]),
        ("env -i PATH=/usr/bin pip3 install foo", [("pypi", "foo")]),
        ("pip -q install foo", [("pypi", "foo")]),
        ("pip --disable-pip-version-check --cache-dir /tmp/c install foo", [("pypi", "foo")]),
        ("npm -g install foo", [("npm", "foo")]),
        ("npm --prefix ./x i foo", [("npm", "foo")]),
        ("cargo +nightly install foo", [("cargo", "foo")]),
        ("yarn global add foo", [("npm", "foo")]),
        ("bash -c 'pip install foo && echo ok'", [("pypi", "foo")]),
        ('sh -lc "npm i foo"', [("npm", "foo")]),
        ("npx cowsay hello", [("npm", "cowsay")]),
        ("npx -y -p some-cli some-cli --help", [("npm", "some-cli")]),
        ("bunx foo", [("npm", "foo")]),
        ("pnpm dlx foo bar", [("npm", "foo")]),
        ("uvx ruff check .", [("pypi", "ruff")]),
        ("uvx --from black black .", [("pypi", "black")]),
        ("pipx run black .", [("pypi", "black")]),
        ("uv tool run black", [("pypi", "black")]),
    ],
)
def test_installs_are_recognised_with_their_names(command, expected):
    assert [(i.ecosystem, i.name) for i in ig.parse_installs(command)] == expected


@pytest.mark.parametrize(
    "command",
    [
        "pip install -r requirements.txt",
        "pip install -e .",
        "pip install ./dist/pkg-1.0.whl",
        "pip install git+https://github.com/x/y",
        "npm install",
        "npm ci",
        "npm install ./local-pkg",
        "yarn add user/repo",
        "cargo add --path ../crate",
        "pip list",
        "grep 'pip install foo' README.md",
        "echo npm install x",
        "npx",
        "npm -g ls",
        "pip -q list",
        "bash -c 'echo pip install foo'",
        "env pip=1 ls",
        "sudo -u pip ls install",
        "npx ./local-script.js",
    ],
)
def test_what_is_not_a_registry_name_is_not_flagged(command):
    """Near misses: installs from files, paths, VCS and the lockfile itself, and the words inside another command."""
    assert ig.parse_installs(command) == []


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "requirements.txt").write_text("requests==2.31\n# comment\nFlask-Login>=0.6\n")
    (tmp_path / "pyproject.toml").write_text('[project]\nname="x"\ndependencies=["httpx>=0.27"]\n')
    (tmp_path / "package.json").write_text(
        json.dumps({"dependencies": {"react": "^18"}, "devDependencies": {"vitest": "1"}})
    )
    (tmp_path / "Cargo.toml").write_text('[dependencies]\nserde = "1"\n')
    return tmp_path


def test_names_the_repo_already_depends_on_pass(repo):
    no_network = lambda url: (_ for _ in ()).throw(AssertionError("asked the registry for a known name"))  # noqa: E731
    for command in (
        "pip install requests",
        "pip install flask_login",
        "uv add httpx",
        "npm i react vitest",
        "cargo add serde",
    ):
        assert ig.assess(command, repo, no_network) == [], command


def test_a_new_name_is_reported_with_what_the_registry_says(repo):
    def registry(url):
        if url.endswith("/reqeusts/json"):
            return 404, {}
        if "registry.npmjs.org" in url:
            return 200, {"time": {"created": "2026-12-10T00:00:00Z"}}
        if "api.npmjs.org" in url:
            return 200, {"downloads": 12}
        return 200, {}

    verdicts = ig.assess("pip install reqeusts && npm install leftpadd", repo, registry)
    assert [v.install.name for v in verdicts] == ["reqeusts", "leftpadd"]
    assert "does not exist on PyPI" in " ".join(verdicts[0].reasons)
    assert any("downloads last week" in r for r in verdicts[1].reasons)
    assert "not in this repo's lockfiles" in verdicts[0].reasons[0]


def test_a_registry_that_cannot_be_asked_leaves_the_lockfile_reason(repo):
    def down(url):
        raise OSError("offline")

    verdicts = ig.assess("pip install somethingnew", repo, down)
    assert verdicts and verdicts[0].reasons == ["it is not in this repo's lockfiles or manifests"]


def _event(root: Path, command: str) -> str:
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(root)})


def test_the_hook_asks_only_when_the_seat_is_on(repo):
    (repo / ".empirica").mkdir()
    offline = lambda url: (404, {})  # noqa: E731
    assert ig.hook_main(_event(repo, "pip install notinlock"), offline) is None  # seat off: silent
    (repo / ".empirica" / "security.yaml").write_text("seat: on\n")
    out = json.loads(ig.hook_main(_event(repo, "pip install notinlock"), offline))
    decision = out["hookSpecificOutput"]
    assert decision["permissionDecision"] == "ask" and "notinlock" in decision["permissionDecisionReason"]
    assert ig.hook_main(_event(repo, "pip install requests"), offline) is None  # known: silent
    assert ig.hook_main(json.dumps({"tool_name": "Read", "tool_input": {}}), offline) is None


def test_the_seat_turns_the_hook_on_and_off_without_touching_other_settings(tmp_path):
    from empirica.core.security import seat

    (tmp_path / ".empirica").mkdir()
    settings = tmp_path / ".claude" / "settings.local.json"
    settings.parent.mkdir()
    other = {"matcher": "Edit", "hooks": [{"type": "command", "command": "prettier"}]}
    settings.write_text(json.dumps({"permissions": {"allow": ["Read"]}, "hooks": {"PreToolUse": [other]}}))

    on = seat.set_seat(tmp_path, True, python="/venv/bin/python")
    assert on["seat"] == "on" and on["install_gate_hook"] is True
    seat.set_seat(tmp_path, True, python="/venv/bin/python")  # idempotent: one gate entry
    data = json.loads(settings.read_text())
    gates = [e for e in data["hooks"]["PreToolUse"] if "install_gate" in json.dumps(e)]
    assert len(gates) == 1 and other in data["hooks"]["PreToolUse"] and data["permissions"] == {"allow": ["Read"]}
    assert ig.seat_on(tmp_path)

    off = seat.set_seat(tmp_path, False)
    data = json.loads(settings.read_text())
    assert off["seat"] == "off" and off["install_gate_hook"] is False
    assert data["hooks"]["PreToolUse"] == [other] and not ig.seat_on(tmp_path)


def test_a_broken_settings_file_is_not_overwritten(tmp_path):
    from empirica.core.security import seat

    (tmp_path / ".empirica").mkdir()
    settings = tmp_path / ".claude" / "settings.local.json"
    settings.parent.mkdir()
    settings.write_text("{ not json")
    with pytest.raises(ValueError):
        seat.set_seat(tmp_path, True)
    assert settings.read_text() == "{ not json"


def test_turning_the_seat_on_warns_when_the_settings_file_would_be_committed(tmp_path, monkeypatch):
    from empirica.core.security import seat

    (tmp_path / ".empirica").mkdir()
    monkeypatch.setattr(seat, "_gitignored", lambda root, rel: False)
    assert "git-ignored" in seat.set_seat(tmp_path, True, python="/p").get("warning", "")
    monkeypatch.setattr(seat, "_gitignored", lambda root, rel: True)
    assert "warning" not in seat.set_seat(tmp_path, True, python="/p")


def test_registry_lookups_stop_at_the_budget_and_every_name_is_still_asked(tmp_path):
    """A slow registry must not make the hook outlast its timeout (killed before it asks, no trace)."""
    now = {"t": 0.0}

    def slow_get(url):
        now["t"] += 3.0  # each lookup takes its whole timeout
        return 200, {}

    verdicts = ig.assess("npm install aa bb cc dd", tmp_path, get=slow_get, clock=lambda: now["t"])
    assert [v.install.name for v in verdicts] == ["aa", "bb", "cc", "dd"]
    assert now["t"] <= ig.REGISTRY_BUDGET + 6.0  # the last lookup started inside the budget
    assert "out of time" in "; ".join(verdicts[-1].reasons)
