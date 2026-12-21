"""Install gate of the security seat: ask before installing a package this repo does not already depend on.

Goal 60433401 (cortex prop_rf675ak36farzeisn7s2ph6mgy; David 2026-12-16: the security seat is a seat plus session hooks,
not the Sentinel). AI assistants suggest package names that do not exist, and the same wrong names recur across runs, so
attackers register them ("slopsquatting"). The gate does not judge a package: it notices that a name is not in this repo's
lockfiles or manifests, adds what the registry says about it (missing, how new, how little used), and asks the person.

It runs as a PreToolUse hook on Bash (``<python> -m empirica.core.security.install_gate``), registered in a practice's
``.claude/settings.json`` only while its seat is on (``empirica security-audit --seat on``), so practices without the seat
pay nothing. It asks, never blocks, and an error of its own never stops the command: it is written to
``~/.empirica/logs/security-gate.log`` so a gate that keeps failing can be seen.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

SEAT_FILE = Path(".empirica") / "security.yaml"
NEW_DAYS = 90  # first published fewer days ago than this: "new"
FEW_WEEKLY_DOWNLOADS = 1000  # fewer downloads last week than this: "barely used"
_TIMEOUT = 3.0

# Options that take a value, so the next token is not a package name.
_PIP_VALUE_OPTS = {
    "-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-i", "--index-url", "--extra-index-url", "-f",
    "--find-links", "-t", "--target", "--prefix", "--root", "--src", "--upgrade-strategy", "--python-version",
    "--platform", "--implementation", "--abi", "--no-binary", "--only-binary", "--cache-dir", "--log", "--python", "-p",
    "--group", "--optional", "--extra", "--index", "--source",
}  # fmt: skip
_NPM_VALUE_OPTS = {"--registry", "--prefix", "-w", "--workspace", "--filter", "--tag", "--cache"}
_CARGO_VALUE_OPTS = {"--path", "--git", "--branch", "--tag", "--rev", "--registry", "--features", "-F", "--package", "-p",
                     "--rename", "--target", "--manifest-path", "--version", "--vers"}  # fmt: skip


@dataclass
class Install:
    ecosystem: str  # pypi | npm | cargo | go
    name: str
    command: str


@dataclass
class Verdict:
    install: Install
    reasons: list[str] = field(default_factory=list)


# ── parsing ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def _pep503(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _is_path_or_url(token: str) -> bool:
    return (
        "://" in token
        or token.startswith((".", "/", "~", "git+", "file:", "link:", "workspace:"))
        or token.endswith((".whl", ".tar.gz", ".zip", ".tgz"))
        or ("/" in token and not token.startswith("@"))
    )


def _names_after(tokens: list[str], value_opts: set[str]) -> list[str]:
    out, skip = [], False
    for tok in tokens:
        if skip:
            skip = False
            continue
        if tok.startswith("-"):
            if tok in value_opts:
                skip = True
            continue
        out.append(tok)
    return out


def _py_name(token: str) -> str | None:
    if _is_path_or_url(token) or " @ " in token:
        return None
    m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", token)
    return _pep503(m.group(1)) if m else None


def _npm_name(token: str) -> str | None:
    if token.startswith(("file:", "git", "http", "link:", "workspace:", ".", "/", "~")) or token.endswith(".tgz"):
        return None
    if token.startswith("@"):  # @scope/name@version
        m = re.match(r"^(@[^/@\s]+/[^@\s]+)", token)
    else:
        if "/" in token:  # user/repo shorthand: a GitHub source, not a registry name
            return None
        m = re.match(r"^([^@\s]+)", token)
    return m.group(1).lower() if m else None


_PREFIXES = {"sudo", "doas", "env", "exec", "time", "nohup", "command", "nice", "xargs"}
#: Options of a prefix that take a value, so `sudo -u root pip install x` is not read as a command named root.
_PREFIX_VALUE_OPTS = {
    "-u",
    "-g",
    "-C",
    "-h",
    "-p",
    "-r",
    "-t",
    "-U",
    "-D",
    "-S",
    "--unset",
    "--chdir",
    "-n",
    "-I",
    "-L",
}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
_OPERATORS = {"&&", "||", ";", "|", "&", ";;", "(", ")"}


def _split_operators(command: str) -> list[list[str]]:
    """Shell words grouped by command, split at && || ; | & and newlines, with quotes kept: a quoted `bash -c` script
    is one word, not cut at its own operators (1.20.0 sweep). Falls back to a plain split on unbalanced quotes."""
    groups: list[list[str]] = []
    for line in command.split("\n"):
        try:
            lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            words = list(lexer)
        except ValueError:
            words = re.split(r"\s+", re.sub(r"(&&|\|\||;|\|)", r" \1 ", line).strip())
        current: list[str] = []
        for w in words:
            if w in _OPERATORS:
                if current:
                    groups.append(current)
                current = []
            elif w:
                current.append(w)
        if current:
            groups.append(current)
    return groups


def _strip_prefixes(tokens: list[str]) -> list[str]:
    """Drop `FOO=bar`, and sudo / env / exec... with their own options, until the real command."""
    while tokens:
        if "=" in tokens[0] and not tokens[0].startswith("-"):
            tokens = tokens[1:]
        elif Path(tokens[0]).name in _PREFIXES:
            tokens = tokens[1:]
            while tokens and tokens[0].startswith("-"):
                opt, tokens = tokens[0], tokens[1:]
                if opt in _PREFIX_VALUE_OPTS and tokens:
                    tokens = tokens[1:]
        else:
            break
    return tokens


def _segments(command: str, depth: int = 0) -> list[list[str]]:
    out = []
    for tokens in _split_operators(command):
        tokens = _strip_prefixes(tokens)
        if not tokens:
            continue
        if Path(tokens[0]).name in _SHELLS and depth < 3:  # bash -c 'pip install x': read the script
            for i, tok in enumerate(tokens[1:-1], start=1):
                if tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:]:
                    out.extend(_segments(tokens[i + 1], depth + 1))
                    break
            continue
        out.append(tokens)
    return out


#: pip's global options that take a value (they may come before `install`).
_PIP_GLOBAL_VALUE_OPTS = {
    "--cache-dir",
    "--log",
    "--proxy",
    "--retries",
    "--timeout",
    "--cert",
    "--client-cert",
    "--python",
    "--exists-action",
    "--trusted-host",
    "--use-feature",
    "--keyring-provider",
}


def _skip_globals(rest: list[str], value_opts: set[str]) -> list[str]:
    """Drop the options before the subcommand (`pip -q install`, `npm -g i`, `cargo +nightly install`)."""
    while rest and (rest[0].startswith("-") or rest[0].startswith("+")):
        opt, rest = rest[0], rest[1:]
        if opt in value_opts and rest:
            rest = rest[1:]
    return rest


def _pip_args(tokens: list[str]) -> list[str] | None:
    """The arguments after `install` when this segment is a pip install, else None."""
    head = Path(tokens[0]).name
    rest = tokens[1:]
    if re.fullmatch(r"python[0-9.]*", head) and rest[:2] == ["-m", "pip"]:
        rest = rest[2:]
    elif re.fullmatch(r"pip[0-9.]*", head):
        pass
    elif head == "uv" and rest[:1] == ["pip"]:
        rest = rest[1:]
    else:
        return None
    rest = _skip_globals(rest, _PIP_GLOBAL_VALUE_OPTS)
    return rest[1:] if rest[:1] == ["install"] else None


#: (tool, leading subcommand tokens) -> (ecosystem, value options, name parser), for managers shaped `tool sub... names`.
_SHAPES: list[tuple[str, tuple[str, ...], str, set[str], Callable[[str], str | None]]] = [
    ("uv", ("add",), "pypi", _PIP_VALUE_OPTS, lambda t: _py_name(t)),
    ("uv", ("tool", "install"), "pypi", _PIP_VALUE_OPTS, lambda t: _py_name(t)),
    ("poetry", ("add",), "pypi", _PIP_VALUE_OPTS, lambda t: _py_name(t)),
    ("pipenv", ("install",), "pypi", _PIP_VALUE_OPTS, lambda t: _py_name(t)),
    ("pipx", ("install",), "pypi", _PIP_VALUE_OPTS, lambda t: _py_name(t)),
    ("cargo", ("add",), "cargo", _CARGO_VALUE_OPTS, lambda t: _py_name(t)),
    ("cargo", ("install",), "cargo", _CARGO_VALUE_OPTS, lambda t: _py_name(t)),
    ("yarn", ("global", "add"), "npm", _NPM_VALUE_OPTS, lambda t: _npm_name(t)),
] + [
    (tool, (sub,), "npm", _NPM_VALUE_OPTS, lambda t: _npm_name(t))
    for tool in ("npm", "pnpm", "yarn", "bun")
    for sub in ("install", "i", "add")
]

#: Fetch-and-run: the package is downloaded and executed in one step, the shortest path for a hallucinated name. Only the
#: package is a name; what follows it is that program's arguments. (tool, sub) -> (ecosystem, the option naming the package)
_RUNNERS: list[tuple[str, tuple[str, ...], str, set[str]]] = [
    ("npx", (), "npm", {"-p", "--package"}),
    ("bunx", (), "npm", {"-p", "--package"}),
    ("pnpm", ("dlx",), "npm", {"--package"}),
    ("yarn", ("dlx",), "npm", {"-p", "--package"}),
    ("uvx", (), "pypi", {"--from"}),
    ("uv", ("tool", "run"), "pypi", {"--from"}),
    ("uv", ("x",), "pypi", {"--from"}),
    ("pipx", ("run",), "pypi", {"--spec"}),
]


def _runner_name(rest: list[str], package_opts: set[str]) -> str | None:
    """The package a fetch-and-run command executes: the value of its package option, else its first bare word."""
    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok in package_opts and i + 1 < len(rest):
            return rest[i + 1]
        if tok.startswith("-"):
            i += 2 if tok in _NPM_VALUE_OPTS | _PIP_VALUE_OPTS else 1
            continue
        return tok
    return None


def _segment_names(tokens: list[str]) -> list[tuple[str, str | None]]:
    head, rest = Path(tokens[0]).name, tokens[1:]
    pip_args = _pip_args(tokens)
    if pip_args is not None:
        return [("pypi", _py_name(t)) for t in _names_after(pip_args, _PIP_VALUE_OPTS)]
    if head == "go" and rest[:1] in (["get"], ["install"]):
        return [("go", t.split("@")[0]) for t in _names_after(rest[1:], set()) if "." in t.split("/")[0]]
    for tool, sub, eco, package_opts in _RUNNERS:
        if head == tool and tuple(rest[: len(sub)]) == sub:
            name = _runner_name(rest[len(sub) :], package_opts)
            if name is None:
                return []
            return [(eco, _npm_name(name) if eco == "npm" else _py_name(name))]
    for tool, sub, eco, opts, parse in _SHAPES:
        args = _skip_globals(rest, opts) if head == tool else rest
        if head == tool and tuple(args[: len(sub)]) == sub:
            return [(eco, parse(t)) for t in _names_after(args[len(sub) :], opts)]
    return []


def parse_installs(command: str) -> list[Install]:
    """Every package name the command would fetch from a registry, with its ecosystem."""
    found: list[Install] = []
    for tokens in _segments(command):
        for eco, name in _segment_names(tokens):
            if name:
                found.append(Install(eco, name, " ".join(tokens)))
    return found


# ── what this repo already depends on ────────────────────────────────────────────────────────────────────────────────


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _toml(path: Path) -> dict:
    try:
        import tomllib

        return tomllib.loads(_read(path)) if path.is_file() else {}
    except Exception:
        return {}


def _python_names(root: Path) -> set[str]:
    names: set[str] = set()
    for req in list(root.glob("requirements*.txt")) + list(root.glob("requirements/*.txt")):
        for line in _read(req).splitlines():
            line = line.strip()
            name = _py_name(line) if line and not line.startswith(("#", "-")) else None
            if name:
                names.add(name)
    py = _toml(root / "pyproject.toml")
    project = py.get("project", {})
    deps = list(project.get("dependencies", []))
    for group in project.get("optional-dependencies", {}).values():
        deps += list(group)
    for group in py.get("dependency-groups", {}).values():
        deps += [d for d in group if isinstance(d, str)]
    names.update(n for n in (_py_name(d) for d in deps) if n)
    names.update(_pep503(k) for k in py.get("tool", {}).get("poetry", {}).get("dependencies", {}))
    for lock in ("uv.lock", "poetry.lock", "pdm.lock"):
        names.update(
            _pep503(p["name"]) for p in _toml(root / lock).get("package", []) if isinstance(p, dict) and p.get("name")
        )
    try:
        pipfile = json.loads(_read(root / "Pipfile.lock") or "{}")
        for section in ("default", "develop"):
            names.update(_pep503(k) for k in pipfile.get(section, {}))
    except ValueError:
        pass
    return names


def _npm_known(root: Path) -> set[str]:
    names: set[str] = set()
    try:
        pkg = json.loads(_read(root / "package.json") or "{}")
        for section in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
            names.update(k.lower() for k in pkg.get(section, {}) or {})
        lock = json.loads(_read(root / "package-lock.json") or "{}")
        names.update(
            k.rsplit("node_modules/", 1)[1].lower() for k in (lock.get("packages") or {}) if "node_modules/" in k
        )
    except ValueError:
        pass
    for lock in ("yarn.lock", "pnpm-lock.yaml"):
        for m in re.finditer(r'(?m)^\s*"?/?(@?[a-z0-9][^@\s"/]*(?:/[^@\s"]+)?)@', _read(root / lock).lower()):
            names.add(m.group(1))
    return names


def _cargo_known(root: Path) -> set[str]:
    cargo = _toml(root / "Cargo.toml")
    names = {
        _pep503(k)
        for section in ("dependencies", "dev-dependencies", "build-dependencies")
        for k in cargo.get(section, {}) or {}
    }
    names.update(
        _pep503(p["name"])
        for p in _toml(root / "Cargo.lock").get("package", [])
        if isinstance(p, dict) and p.get("name")
    )
    return names


def _go_known(root: Path) -> set[str]:
    names = set()
    for line in _read(root / "go.mod").splitlines():
        m = re.match(r"^\s*(?:require\s+)?([a-z0-9.-]+\.[a-z]+/\S+)\s+v", line.strip())
        if m:
            names.add(m.group(1))
    return names


def known_names(root: Path) -> dict[str, set[str]]:
    """Names this repo already depends on, per ecosystem, from its lockfiles and manifests (root only)."""
    return {"pypi": _python_names(root), "npm": _npm_known(root), "cargo": _cargo_known(root), "go": _go_known(root)}


# ── what the registry says ───────────────────────────────────────────────────────────────────────────────────────────


def _get_json(url: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, headers={"User-Agent": "empirica-security-gate", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        return e.code, {}


def _age_days(stamp: str | None) -> int | None:
    if not stamp:
        return None
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return int((time.time() - when.timestamp()) // 86400)


def registry_facts(install: Install, get: Callable[[str], tuple[int, dict]] = _get_json) -> list[str]:
    """What the public registry says that makes the name worth a second look: missing, new, barely used. [] when nothing
    stands out or the registry could not be asked (then the lockfile reason stands alone)."""
    facts: list[str] = []
    try:
        if install.ecosystem == "pypi":
            status, data = get(f"https://pypi.org/pypi/{install.name}/json")
            if status == 404:
                return ["it does not exist on PyPI"]
            uploads = [f.get("upload_time_iso_8601") for files in (data.get("releases") or {}).values() for f in files]
            ages = [a for a in (_age_days(u) for u in uploads if u) if a is not None]
            if ages and max(ages) < NEW_DAYS:
                facts.append(f"its first release on PyPI was {max(ages)} days ago")
        elif install.ecosystem == "npm":
            status, data = get(f"https://registry.npmjs.org/{install.name.replace('/', '%2F')}")
            if status == 404:
                return ["it does not exist on npm"]
            age = _age_days((data.get("time") or {}).get("created"))
            if age is not None and age < NEW_DAYS:
                facts.append(f"it was first published on npm {age} days ago")
            status, dl = get(f"https://api.npmjs.org/downloads/point/last-week/{install.name}")
            if status == 200 and isinstance(dl.get("downloads"), int) and dl["downloads"] < FEW_WEEKLY_DOWNLOADS:
                facts.append(f"it had {dl['downloads']} downloads last week")
        elif install.ecosystem == "cargo":
            status, data = get(f"https://crates.io/api/v1/crates/{install.name}")
            if status == 404:
                return ["it does not exist on crates.io"]
            crate = data.get("crate") or {}
            age = _age_days(crate.get("created_at"))
            if age is not None and age < NEW_DAYS:
                facts.append(f"it was first published on crates.io {age} days ago")
            if isinstance(crate.get("recent_downloads"), int) and crate["recent_downloads"] < FEW_WEEKLY_DOWNLOADS:
                facts.append(f"it had {crate['recent_downloads']} downloads in the last 90 days")
    except Exception:
        return []
    return facts


# ── decision ─────────────────────────────────────────────────────────────────────────────────────────────────────────


#: Seconds of registry lookups per command. The hook has 15 s; a lookup may take its 3 s timeout and npm makes two, so
#: several names on a slow network could outlast the hook, which is then killed before it asks (1.20.0 sweep).
REGISTRY_BUDGET = 8.0


def assess(
    command: str,
    root: Path,
    get: Callable[[str], tuple[int, dict]] = _get_json,
    clock: Callable[[], float] = time.monotonic,
) -> list[Verdict]:
    """A verdict for each name the command installs that this repo does not already depend on."""
    installs = parse_installs(command)
    if not installs:
        return []
    known = known_names(root)
    out = []
    started = clock()
    for inst in installs:
        if inst.name in known.get(inst.ecosystem, set()):
            continue
        reasons = ["it is not in this repo's lockfiles or manifests"]
        if clock() - started < REGISTRY_BUDGET:
            reasons += registry_facts(inst, get)
        else:
            reasons.append("the registry was not asked (out of time)")
        out.append(Verdict(inst, reasons))
    return out


def ask_text(verdicts: list[Verdict]) -> str:
    lines = ["Security seat: confirm this install."]
    for v in verdicts:
        lines.append(f"- {v.install.ecosystem} package `{v.install.name}`: " + "; ".join(v.reasons) + ".")
    lines.append(
        "AI-suggested package names are sometimes wrong, and attackers register the wrong ones. Check the name is the "
        "package you meant before allowing."
    )
    return "\n".join(lines)


# ── the seat and the hook ────────────────────────────────────────────────────────────────────────────────────────────


def practice_root(cwd: Path) -> Path | None:
    for p in (cwd, *cwd.parents):
        if (p / ".empirica").is_dir():
            return p
    return None


def seat_on(root: Path | None) -> bool:
    if root is None or not (root / SEAT_FILE).is_file():
        return False
    try:
        import yaml

        state = yaml.safe_load(_read(root / SEAT_FILE)) or {}
    except Exception:
        return False
    value = state.get("seat") if isinstance(state, dict) else None
    return value is True or str(value).lower() in ("on", "true", "yes")


def _log_error(exc: BaseException) -> None:
    try:
        log = Path.home() / ".empirica" / "logs" / "security-gate.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now(timezone.utc).isoformat()} {type(exc).__name__}: {exc}\n")
    except OSError:
        pass


def hook_main(stdin_text: str, get: Callable[[str], tuple[int, dict]] = _get_json) -> str | None:
    """The hook's stdout for one PreToolUse event, or None to stay silent."""
    event = json.loads(stdin_text or "{}")
    if event.get("tool_name") != "Bash":
        return None
    command = (event.get("tool_input") or {}).get("command") or ""
    root = practice_root(Path(event.get("cwd") or Path.cwd()))
    if not seat_on(root) or root is None:
        return None
    verdicts = assess(command, root, get)
    if not verdicts:
        return None
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": ask_text(verdicts),
            }
        }
    )


if __name__ == "__main__":
    try:
        out = hook_main(sys.stdin.read())
        if out:
            print(out)
    except Exception as exc:  # never stop the command on the gate's own error; leave a trace someone can read
        _log_error(exc)
    sys.exit(0)
