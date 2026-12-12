"""The Sentinel's discipline mode: small, project-local work outside a transaction, up to a budget the user sets (goal 543fd1c6).

mesh-support's design, accepted by David 2026-11-05: the Sentinel is a discipline and measurement layer, not a security boundary.
In ``discipline`` mode a write or an effectful command outside a transaction is allowed while it stays trivial: every change the
classifier can see is to the practice's own files (or its own Empirica state, or a local commit), a command it cannot classify
is counted rather than refused, and fewer than ``max_act_without_gate`` such acts have happened since the person's last prompt
(David, 2026-11-17). Each one is written to an out-of-loop ledger
that the next PREFLIGHT reads. Anything outward or irreversible (a push, a tag, a publish, an install, a recursive delete, a
remote command, a network send, an edit to a file that runs code or holds secrets, or outside the practice) always
needs a transaction.

``discipline`` is the built-in default since 1.15.0 (David's ruling, 2026-11-10). ``strict`` keeps the gate as it was before:
this module has no opinion and every change outside a transaction is refused.
``off`` allows every call and records it, like a paused Sentinel.

Settings, highest first: the environment (``EMPIRICA_SENTINEL_MODE``, ``EMPIRICA_MAX_ACT_WITHOUT_GATE``), the practice's
``.empirica/config.yaml``, the seat's ``~/.empirica/config.yaml`` (both under a top-level ``sentinel:`` block with ``mode`` and
``max_act_without_gate``), then the built-in values. Every resolved value carries where it came from.

The gate loads this file by path (never through the package, which costs an import on every call) and consults it only on
its out-of-transaction branch, so calls inside a transaction pay nothing. Stdlib only, except PyYAML, imported only when a
setting has to be read from a file.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import logging
import os
import re
import time
import unicodedata
from pathlib import Path

logger = logging.getLogger(__name__)

MODES = ("strict", "discipline", "off")
#: The built-in mode since 1.15.0 (David's ruling, 2026-11-10). A mode value that is set but not understood resolves to
#: strict, not to this: EMPIRICA_SENTINEL_MODE is also read by empirica-autonomy with its own values (controller, observer),
#: and a seat that exported `controller` meant blocking (1.15.0 sweep, S2).
DEFAULT_MODE = "discipline"
FAIL_CLOSED_MODE = "strict"
#: Six small acts per prompt before a PREFLIGHT is required (3 until goal e714a420: David, 2026-11-26, "too aggressive on
#: gating everything", so a simple untracked task can be done without a transaction). Work on an empirica goal or task
#: needs a transaction whatever the count (planning_in_transcript). Autonomous seats are meant to run at 0; that is set
#: per seat, not detected.
DEFAULT_BUDGET = 6
ENV_MODE = "EMPIRICA_SENTINEL_MODE"
ENV_BUDGET = "EMPIRICA_MAX_ACT_WITHOUT_GATE"
BUDGET_MAX = 1000

#: What discipline mode runs outside a transaction is an ALLOWLIST, and it fails closed. An earlier draft allowed anything whose
#: effects the decision record inferred as project-local; the 1.14.23 sweep found that inference let git config / clean / reset /
#: clone, sed -ri, curl -o, cp -t, symlinks and git -C through (finding fddc9b63). The inference stays a record, not a gate.
#: Directories inside a practice whose files configure tools, run code or govern this mode: never written out of loop. Compared
#: case-folded, since .Git is .git on a case-insensitive filesystem.
_PROTECTED_PARTS = {
    ".git", ".claude", ".codex", ".empirica", ".vscode", ".idea", ".husky", ".github", ".gitlab", ".claude-plugin", ".cursor",
    ".devcontainer", "site-packages", ".circleci", ".buildkite",
}  # fmt: skip
#: Files anywhere in the practice that run code or change what an agent is told when something else reads them.
_PROTECTED_NAMES = {
    ".pre-commit-config.yaml", ".envrc", ".gitattributes", ".gitmodules", ".gitignore", ".mcp.json", "claude.md",
    "claude.local.md", "agents.md", ".npmrc", ".pypirc", "makefile", "justfile", "taskfile.yml", "gemini.md", ".cursorrules",
    ".windsurfrules", ".clinerules", ".aider.conf.yml", "mise.toml", ".mise.toml", ".nvim.lua", ".exrc", "hooks.json",
    "sitecustomize.py", "usercustomize.py",
    # Files that run code when a tool reads them, or hold secrets (1.15.0 sweep, T1): pytest imports conftest.py, a build runs
    # pyproject.toml/setup.py backends, npm runs package.json scripts, compose and Dockerfiles run images, .env holds keys.
    "conftest.py", "pytest.ini", "pyproject.toml", "setup.py", "setup.cfg", "tox.ini", "noxfile.py", "package.json",
    "dockerfile", "containerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml", ".env",
    ".gitlab-ci.yml", ".travis.yml", "jenkinsfile", "azure-pipelines.yml", "bitbucket-pipelines.yml", ".drone.yml",
}  # fmt: skip


def _protected_family(name: str) -> bool:
    """Name families that run code or hold secrets (``name`` is case-folded): Dockerfile.dev, Containerfile.prod,
    docker-compose.override.yml, compose.prod.yaml, .env.local, prod.env, and *.pth (second sweep pass)."""
    if name.endswith((".pth", ".env")) or name.startswith((".env.", "dockerfile.", "containerfile.")):
        return True
    return name.startswith(("docker-compose.", "compose.")) and name.endswith((".yml", ".yaml"))


#: The running empirica package: its hooks load sentinel_discipline.py and decision_record.py from here on every call, so an
#: out-of-loop edit under it could switch the gate off from the next call (third sweep pass).
_PACKAGE_ROOT = os.path.realpath(Path(__file__).resolve().parents[1])
_FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch")  # apply_patch: codex's file-edit tool

#: Patch headers that remove a file: a delete, or the source side of a move. Always a transaction (ecodex, 2026-11-10).
_PATCH_REMOVES = ("*** Delete File:", "*** Move to:")
#: A patch applied in another environment: its paths say nothing about this practice (codex streaming_parser.rs).
_PATCH_ELSEWHERE = "*** Environment ID:"


# ── settings ────────────────────────────────────────────────────────────────────────────────────────────────────────────


def _sentinel_block(path: Path) -> dict:
    """The ``sentinel:`` mapping of a config file; {} when the file or the block is absent or unreadable."""
    if not path.is_file():
        return {}
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as e:
        # The practice's own sentinel settings fall back to the defaults: say so (goal 61da889f).
        import logging

        logging.getLogger(__name__).warning("sentinel settings in %s could not be read, defaults apply: %s", path, e)
        return {}
    block = data.get("sentinel") if isinstance(data, dict) else None
    return block if isinstance(block, dict) else {}


def _valid_mode(value) -> str | None:
    if value is False:
        return "off"  # YAML 1.1 reads a bare `off` as false; `write_setting` quotes it, a hand-written file may not
    if isinstance(value, bool):
        return None
    text = str(value).strip().lower() if value is not None else ""
    return text if text in MODES else None


def _valid_budget(value) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return n if 0 <= n <= BUDGET_MAX else None


def config_paths(project_root: str | Path | None) -> list[tuple[str, Path]]:
    """Where settings are read from, highest precedence first (after the environment)."""
    out = []
    if project_root:
        out.append(("practice", Path(project_root) / ".empirica" / "config.yaml"))
    out.append(("seat", Path.home() / ".empirica" / "config.yaml"))
    return out


def effective(project_root: str | Path | None) -> dict:
    """The mode and budget in force here, each with its source (env, practice, seat or built-in), and any value ignored."""
    result: dict = {"mode": None, "mode_source": None, "budget": None, "budget_source": None, "ignored": []}
    env_mode, env_budget = os.environ.get(ENV_MODE), os.environ.get(ENV_BUDGET)
    if env_mode is not None and not env_mode.strip():
        env_mode = None  # set but empty (CI templating): unset, not a mode
    if env_mode is not None:
        if _valid_mode(env_mode):
            result["mode"], result["mode_source"] = _valid_mode(env_mode), f"env {ENV_MODE}"
        else:
            # The environment outranks every config file, so a value set there and not understood (empirica-autonomy's
            # `controller`, meaning blocking) decides on its own: strict, whatever a config file says (second sweep pass).
            result["ignored"].append(f"{ENV_MODE}={env_mode!r} is not one of {', '.join(MODES)}")
            result["mode"], result["mode_source"] = FAIL_CLOSED_MODE, f"fail-closed (env {ENV_MODE}={env_mode!r})"
    if env_budget is not None:
        if _valid_budget(env_budget) is not None:
            result["budget"], result["budget_source"] = _valid_budget(env_budget), f"env {ENV_BUDGET}"
        else:
            result["ignored"].append(f"{ENV_BUDGET}={env_budget!r} is not a whole number from 0 to {BUDGET_MAX}")
    if result["mode"] is None or result["budget"] is None:
        for name, path in config_paths(project_root):
            block = _sentinel_block(path)
            if result["mode"] is None and "mode" in block:
                if _valid_mode(block["mode"]):
                    result["mode"], result["mode_source"] = _valid_mode(block["mode"]), f"{name} {path}"
                else:
                    result["ignored"].append(f"sentinel.mode {block['mode']!r} in {path}")
            if result["budget"] is None and "max_act_without_gate" in block:
                if _valid_budget(block["max_act_without_gate"]) is not None:
                    result["budget"] = _valid_budget(block["max_act_without_gate"])
                    result["budget_source"] = f"{name} {path}"
                else:
                    result["ignored"].append(
                        f"sentinel.max_act_without_gate {block['max_act_without_gate']!r} in {path}"
                    )
    if result["mode"] is None and any(i.startswith((f"{ENV_MODE}=", "sentinel.mode ")) for i in result["ignored"]):
        # Someone set a mode this module does not know: fail closed rather than fall through to the permissive default.
        result["mode"], result["mode_source"] = FAIL_CLOSED_MODE, "fail-closed (an unrecognised mode was set)"
    if result["mode"] is None:
        result["mode"], result["mode_source"] = DEFAULT_MODE, "built-in"
    if result["budget"] is None:
        result["budget"], result["budget_source"] = DEFAULT_BUDGET, "built-in"
    return result


_TOP_LEVEL_KEY = re.compile(r"^[A-Za-z_][\w-]*\s*:")


def write_setting(path: Path, *, mode: str | None = None, budget: int | None = None) -> dict:
    """Set ``sentinel.mode`` and/or ``sentinel.max_act_without_gate`` in a config file, leaving every other line as it was.

    Only the top-level ``sentinel:`` block is rewritten (comments elsewhere survive, which a YAML round trip would drop). Values
    already in the block that are not being set are kept. Returns the two settings as written.
    """
    if mode is not None and not _valid_mode(mode):
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    if budget is not None and _valid_budget(budget) is None:
        raise ValueError(f"max-act-without-gate must be a whole number from 0 to {BUDGET_MAX}")
    existing = _sentinel_block(path)
    block: dict = {}
    if _valid_mode(existing.get("mode")) is not None:  # a bare `off` reads back as False and is kept as off
        block["mode"] = _valid_mode(existing.get("mode"))
    if _valid_budget(existing.get("max_act_without_gate")) is not None:
        block["max_act_without_gate"] = _valid_budget(existing.get("max_act_without_gate"))
    extra = {k: v for k, v in existing.items() if k not in ("mode", "max_act_without_gate")}
    if mode is not None:
        block["mode"] = _valid_mode(mode)
    if budget is not None:
        block["max_act_without_gate"] = _valid_budget(budget)
    target = Path(os.path.realpath(path))  # write through a symlink, never replace it with a plain file
    lines = target.read_text(encoding="utf-8").splitlines() if target.is_file() else []
    start = next((i for i, line in enumerate(lines) if re.match(r"^sentinel\s*:", line)), None)
    if start is not None:
        # The block is the indented lines right after it; the first blank or unindented line ends it, so nothing after the
        # block (a comment, a quoted or dotted key) is ever deleted.
        end = start + 1
        while end < len(lines) and lines[end].strip() and lines[end][:1] in (" ", "\t"):
            end += 1
        del lines[start:end]
    else:
        if lines and lines[-1].strip():
            lines.append("")
        start = len(lines)
    rendered = ["sentinel:"]
    if "mode" in block:
        rendered.append(f'  mode: "{block["mode"]}"')  # quoted: a bare off would read back as false
    if "max_act_without_gate" in block:
        rendered.append(f"  max_act_without_gate: {block['max_act_without_gate']}")
    rendered += [f"  {k}: {json.dumps(v)}" for k, v in extra.items()]
    lines[start:start] = rendered
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if target.exists():
        os.chmod(tmp, target.stat().st_mode & 0o7777)
    tmp.replace(target)
    return {k: block[k] for k in ("mode", "max_act_without_gate") if k in block}


def mode_report(
    project_root: str | Path | None,
    *,
    pending: int | None,
    written: Path | None = None,
    written_keys: tuple[str, ...] = (),
) -> dict:
    """The answer `empirica sentinel mode` and the daemon's /api/v1/sentinel/mode both give: what is in force and why.

    ``pending`` is the out-of-loop acts recorded since the last PREFLIGHT for one terminal instance; None when the caller
    has no instance (the daemon), which says it was not counted rather than that there were none. ``not_in_force`` names
    each value just written that a higher-precedence source (an environment variable, or the practice over the seat)
    overrides, so a UI never shows a setting that is not in effect.
    """
    eff = effective(project_root)
    sources = {"mode": eff["mode_source"], "max_act_without_gate": eff["budget_source"]}
    not_in_force = [
        f"{key}: written but not in force, {sources[key]} overrides"
        for key in written_keys
        if written is not None and not str(sources[key] or "").endswith(str(written))
    ]
    return {
        "ok": True,
        "mode": eff["mode"],
        "mode_source": eff["mode_source"],
        "max_act_without_gate": eff["budget"],
        "max_act_without_gate_source": eff["budget_source"],
        "ignored": eff["ignored"],
        "out_of_loop_acts_pending": pending,
        "written": str(written) if written is not None else None,
        "not_in_force": not_in_force,
    }


# ── what an act is ──────────────────────────────────────────────────────────────────────────────────────────────────────


def _decision_record():
    spec = importlib.util.spec_from_file_location(
        "_empirica_decision_record_d", Path(__file__).with_name("decision_record.py")
    )
    if spec is None or spec.loader is None:
        raise ImportError("decision_record.py not found beside sentinel_discipline.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _file_paths(dr, tool_name: str, tool_input: dict, cwd: str | None) -> list[str]:
    """The files a file tool writes, absolute: a relative path is read against the call's working directory."""
    if tool_name == "MultiEdit":
        raw = [str(tool_input["file_path"])] if tool_input.get("file_path") else []
    elif tool_name == "NotebookEdit":
        raw = [str(tool_input["notebook_path"])] if tool_input.get("notebook_path") else []
    else:
        raw = dr._written_paths(tool_name, tool_input, cwd)
    base = cwd or os.getcwd()
    return [p if os.path.isabs(os.path.expanduser(p)) else os.path.join(base, p) for p in raw]


def _in_practice(path: str, cwd: str | None, project_root: str | None) -> bool:
    """True when ``path`` (resolved against ``cwd``, symlinks followed) is inside the practice, outside its protected
    directories, not a protected file, and not a hard link to another file (an edit through it changes that file too)."""
    if not project_root:
        return False
    raw = os.path.expanduser(path)
    full = raw if os.path.isabs(raw) else os.path.join(cwd or os.getcwd(), raw)
    if "$" in raw or any(unicodedata.category(ch) == "Cf" for ch in raw):
        return False  # an unexpanded variable, or an invisible format character some filesystems ignore
    real, root = os.path.realpath(full), os.path.realpath(project_root)
    home = os.path.realpath(os.path.expanduser("~"))
    if root == home or home.startswith(root.rstrip(os.sep) + os.sep) or root == os.sep:
        return False  # a practice at or above the home directory would reach the shell's and the agent's own files
    if real == root or not real.startswith(root + os.sep):
        return False
    if real == _PACKAGE_ROOT or real.startswith(_PACKAGE_ROOT + os.sep):
        return False
    raw_parts = Path(os.path.relpath(real, root)).parts
    if any(":" in part or part.rstrip(". ") != part for part in raw_parts):
        return False  # Windows aliases: CLAUDE.md. / "CLAUDE.md " / CLAUDE.md::$DATA name the protected file
    parts = [part.casefold() for part in raw_parts]
    if any(part in _PROTECTED_PARTS for part in parts) or parts[-1] in _PROTECTED_NAMES or _protected_family(parts[-1]):
        return False
    try:
        if os.stat(real).st_nlink > 1:
            return False
    except FileNotFoundError:
        pass  # a new file has no other names
    except OSError:
        return False
    return True


#: Shell effects a discipline budget covers: changes to the practice itself, its Empirica state, local version control.
_BUDGETED_SHELL = {"project_write", "empirica_state", "vcs_local"}
#: Effects that change nothing here: reads, and a read run on a remote host.
_READ_SHELL = {"none", "remote_read"}


def _judge_shell(command: str, cwd: str | None, project_root: str | None, empirica_is_read) -> dict:
    """A shell command by its inferred effects (goal e6ee7d01, David 2026-11-17). The Sentinel is discipline, not
    security (David, 2026-11-11): the classifier aims at few false gates, not at every way bash can hide a write, and
    sampled calls are still checked by effect observation after they run. Reads run uncounted; local changes count
    against the budget; anything outward or irreversible needs a transaction. A command the classifier cannot read
    (``unknown``: loginctl, xrandr, a vendor tool) is counted, not gated (David, 2026-11-17): the budget, not a list of
    known programs, is what keeps out-of-loop work small."""
    is_read = empirica_is_read or (lambda words: False)
    effects = _decision_record().infer_shell_effects(
        command, cwd=cwd, project_path=project_root, empirica_is_read=is_read
    )
    classes = set(effects["classes"])
    if classes <= _READ_SHELL:
        return {"trivial": True, "read": True, "classes": sorted(classes) or ["none"], "why": ""}
    outward = sorted(classes - _READ_SHELL - _BUDGETED_SHELL - {"unknown"})
    if outward:
        return {
            "trivial": False,
            "classes": sorted(classes),
            "why": f"this command's effect ({', '.join(outward)}) needs a transaction even in discipline mode",
        }
    # An unknown program is counted, but what the classifier CAN see is still checked: a protected or outside write, a git
    # verb, a directory change or sudo beside it gates as it would alone (second-pass review, goal 6063a146).
    unclear = _plain_local_change(
        command, cwd, project_root, unknown_ok="unknown" in classes, writes=bool(classes & _BUDGETED_SHELL)
    )
    if unclear:
        return {"trivial": False, "classes": sorted(classes), "why": unclear}
    return {"trivial": True, "classes": sorted(classes), "why": ""}


#: Shell features whose effect cannot be read from the text: expansion, substitution, comments, escapes, globs.
_SHELL_EXPANSION = re.compile(r"[$`{}#\\*?~]")
#: Programs whose writes a budgeted change may use: every path they write must be inside the practice.
_WRITE_PROGRAMS = {"touch", "mkdir", "cp", "mv", "ln", "tee", "rm", "rmdir", "sed", "truncate"}
#: Git verbs a budgeted change may use: staging and committing the practice's own work.
_GIT_BUDGETED = {"add", "commit", "mv", "status", "diff", "log", "show"}


def _plain_local_change(
    command: str, cwd: str | None, project_root: str | None, *, unknown_ok: bool = False, writes: bool = True
) -> str:
    """ "" when a budgeted shell change is plain enough to read: literal words only, no directory change, git limited to
    staging and committing, and every path it writes inside the practice and not protected (the check file edits get).
    Otherwise why it needs a transaction. Reads never come here.

    ``unknown_ok``: a program the classifier cannot read is a counted act rather than a refusal (David, 2026-11-17).
    ``writes``: the command also makes a change the classifier can see, so its text must be literal enough to check;
    without one, only a privilege raise is refused."""
    if writes and _SHELL_EXPANSION.search(command):
        return "it uses shell expansion, a glob or a comment, so what it changes cannot be read from it"
    dr = _decision_record()
    statements = dr._statements(command)
    if statements is None:
        return "it cannot be parsed" if writes else ""
    for words in statements:
        words = dr._without_keywords(words)  # `( touch a )`, `! touch a`, `if ...; then touch a; fi` (goal f2ab8424)
        while words and words[-1] == ")":
            words = words[:-1]
        if not words:
            continue
        problem = _statement_problem(dr, words, cwd, project_root, unknown_ok=unknown_ok, writes=writes)
        if problem:
            return problem
    return ""


def _split_redirects(dr, words: list[str]) -> tuple[list[str], list[str]]:
    """(the statement's words without redirects, the files it redirects into)."""
    kept: list[str] = []
    targets: list[str] = []
    i = 0
    while i < len(words):
        if words[i] in dr._REDIRECTS and i + 1 < len(words):
            fd_dup = words[i] == ">&" and (words[i + 1].isdigit() or words[i + 1] == "-")
            if words[i + 1] != "/dev/null" and not fd_dup:
                targets.append(words[i + 1])
            i += 2
            continue
        kept.append(words[i])
        i += 1
    return kept, targets


def _git_problem(args: list[str]) -> str:
    if args and args[0].startswith("-"):
        return f"git with a global option ({args[0]}) needs a transaction (only add, commit and mv run outside one)"
    verb = next((a for a in args if not a.startswith("-")), "")
    if verb not in _GIT_BUDGETED or any(a.startswith("-") for a in args[: args.index(verb)]):
        return f"git {verb or '(option)'} needs a transaction (only add, commit and mv run outside one)"
    if verb == "commit" and any(a in ("--amend", "--no-verify", "-n") for a in args):
        return "an amended or unverified commit needs a transaction"
    return ""


def _statement_problem(
    dr, words: list[str], cwd: str | None, project_root: str | None, *, unknown_ok: bool = False, writes: bool = True
) -> str:
    if any(w in ("sudo", "doas", "su", "pkexec") for w in words):
        return "it raises privileges, which needs a transaction"
    if not writes:
        return ""
    kept, targets = _split_redirects(dr, words)
    program, args = dr._program_and_args(kept)
    if program in ("cd", "pushd", "popd"):
        return "it changes directory, so its paths cannot be checked"
    # A wrapper is judged by what it runs, as the classifier judges it (goal c6a1fdca): `bash -c 'touch a'` is the touch.
    # Its own redirects are checked first: `bash -c 'ls' > ~/.bashrc` writes outside the practice whatever runs inside.
    if program in dr._SHELLS or program == "xargs":
        outside = next((t for t in targets if not _in_practice(t, cwd, project_root)), None)
        if outside:
            return f"{outside} is outside the practice or protected"
    if program in dr._SHELLS:
        i = next((n for n, a in enumerate(args) if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", a)), -1)
        if 0 <= i < len(args) - 1:
            return _plain_local_change(args[i + 1], cwd, project_root, unknown_ok=unknown_ok, writes=writes)
    if program == "xargs":
        j = 0
        while j < len(args) and args[j].startswith("-"):
            j += 2 if args[j] in dr._XARGS_VALUE_OPTIONS else 1
        if j < len(args):
            return _statement_problem(dr, args[j:], cwd, project_root, unknown_ok=True, writes=writes)
    if program == "git":
        return _git_problem(args)
    if program in _WRITE_PROGRAMS:
        positional = dr._positional(args)
        targets += positional[1:] if program == "sed" else positional
    elif program not in dr._READ_PROGRAMS:
        found, _ = dr._classify_statement(program, args, cwd, project_root, lambda _words: False)
        if not (found <= _READ_SHELL or (unknown_ok and found <= _READ_SHELL | {"unknown"})):
            return f"{program} is not a change discipline mode can read"  # `ssh h 'cat x' > f` reads, then writes f
    outside = next((t for t in targets if not _in_practice(t, cwd, project_root)), None)
    return f"{outside} is outside the practice or protected" if outside else ""


def judge(tool_name: str, tool_input, *, cwd: str | None, project_root: str | None, empirica_is_read=None) -> dict:
    """Whether this call may run as an out-of-loop act: {"trivial": bool, "classes": [...], "why": str, "read"?: True}.

    A file edit (Edit, Write, MultiEdit, NotebookEdit, or codex's apply_patch for every path it names, with no delete or
    move) whose real path is inside the practice, outside its protected directories and files, and not a hard link; or a
    shell command judged by `_judge_shell` (goal e6ee7d01, reversing 1.14.23's refuse-every-shell rule: the Sentinel is
    discipline, not security, David 2026-11-11). A read is trivial and marked ``read``: it is not counted."""
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == "apply_patch":
        lines = _decision_record().patch_lines(str(tool_input.get("command") or ""))
        if any(line.startswith(_PATCH_REMOVES) for line in lines):
            return {
                "trivial": False,
                "classes": ["delete"],
                "why": "a patch that deletes or moves a file needs a transaction",
            }
        if any(line.startswith(_PATCH_ELSEWHERE) for line in lines):
            return {
                "trivial": False,
                "classes": ["remote"],
                "why": "a patch applied in another environment needs a transaction",
            }
        command = str(tool_input.get("command") or "")
        named = _decision_record().patch_paths(command)
        dotted = [p for p in named if ".." in p.split("/")]
        if dotted:
            # Codex resolves `..` lexically; realpath follows symlinks first. Through an inward directory symlink the two
            # name different files, so a `..` is never budgeted (1.16.0 sweep, pass 2).
            return {
                "trivial": False,
                "classes": ["outside_write"],
                "why": f"{dotted[0]} climbs with '..'; a patch path that does needs a transaction",
            }
    if tool_name in _FILE_TOOLS:
        paths = _file_paths(_decision_record(), tool_name, tool_input, cwd)
        if not paths:
            return {"trivial": False, "classes": ["unknown"], "why": "the file it writes cannot be read from the call"}
        outside = [p for p in paths if not _in_practice(p, cwd, project_root)]
        if outside:
            return {
                "trivial": False,
                "classes": ["outside_write"],
                "why": f"{outside[0]} is outside the practice, protected, or a hard link",
            }
        return {"trivial": True, "classes": ["project_write"], "why": ""}
    if tool_name == "Bash":
        return _judge_shell(str(tool_input.get("command") or ""), cwd, project_root, empirica_is_read)
    return {"trivial": False, "classes": ["external_tool"], "why": f"{tool_name} is not a file edit"}


# ── plan-shaped work: no budget ────────────────────────────────────────────────────────────────────────────────────────
#
# Work that is being planned is not trivial, however small its first edit. Two signals, both since the person's latest prompt:
# the prompt asked for planned or multi-step work (context-shift-tracker classifies it on UserPromptSubmit and keeps the flag
# below), or the session entered plan mode or laid out tasks (two or more TaskCreate calls, or a TodoWrite of two or more items),
# read from the transcript's tail. Either one sends the act to a transaction.

_TRANSCRIPT_TAIL = 512 * 1024


def plan_flag_path(suffix: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", suffix or "")
    return Path.home() / ".empirica" / f"plan_shaped{safe}.json"


def prompt_mark_path(suffix: str, project_root: str | Path | None = None) -> Path:
    """Keyed like the ledger: per instance, or per practice when there is no instance id, so a prompt in one headless run
    does not start another practice's budget again (goal f2ab8424)."""
    return ledger_path(suffix, project_root).with_name(
        ledger_path(suffix, project_root).stem.replace("out_of_loop", "last_prompt", 1) + ".json"
    )


def _last_prompt_ts(suffix: str, project_root: str | Path | None = None) -> float:
    """When the person last sent a prompt to this instance; 0 when unknown (then every act since PREFLIGHT counts)."""
    try:
        return float(json.loads(prompt_mark_path(suffix, project_root).read_text(encoding="utf-8")).get("ts") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return 0.0


def mark_plan_shaped(suffix: str, prompt_is_plan_shaped: bool, project_root: str | Path | None = None) -> None:
    """Set or clear the prompt signal, and record the prompt's time, which starts the out-of-loop budget again (David,
    2026-11-17). context-shift-tracker calls this on every prompt the person sends (not on task notifications). Never
    raises."""
    try:
        mark = prompt_mark_path(suffix, project_root)
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(json.dumps({"ts": round(time.time(), 6)}), encoding="utf-8")
    except OSError:
        pass
    path = plan_flag_path(suffix)
    try:
        if prompt_is_plan_shaped:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"ts": round(time.time(), 3)}), encoding="utf-8")
        else:
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _is_person_prompt(record: dict) -> bool:
    """A user record that is the person's prompt, not a tool result Claude Code also files under `user`."""
    if record.get("type") != "user":
        return False
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return bool(content.strip())
    if isinstance(content, list):
        kinds = {c.get("type") for c in content if isinstance(c, dict)}
        return "tool_result" not in kinds and "text" in kinds
    return False


#: An empirica goal verb (or alias), as a word. Goal work belongs in a transaction with its knowledge logged (David,
#: 2026-11-26), so it never runs on the small-act budget.
#:
#: Design (1.17.20, after nine review passes): DETECT every occurrence and exempt only a few cases recognised positively
#: and narrowly. Each attempt to read shell well enough to exempt more (a word splitter, a quote and heredoc scanner, two
#: readings with and without comments) left a form where a misread hid a real goal; a false hit only asks for a PREFLIGHT.
#: Sentinel is discipline, not security: an author who wants to evade it can; this only has to not miss ordinary work.
_GOAL_VERB = re.compile(
    r"(?<![\w.-])empirica(?:\.[\w.]+)?[\"']?"  # `python -m empirica.cli ...` (13th pass), `"/path/empirica" gc` (14th)
    # global options may come first, in any spelling argparse takes (`--verbose`, `-vv`, `--verb`, `--config f`)
    r"(?:(?:\s|\\\n)+(?:--conf\w*(?:=\S+|(?:\s|\\\n)+(?:\"[^\"]*\"|'[^']*'|\S+))|-[\w-]+))*"  # --conf, quoted paths
    r"(?:\s|\\\n)+[\"']?(goals?-create|gc|goals-add-task)[\"']?(?![\w-])"  # a quoted verb is still the verb
)
#: Anything on the line that can run quoted text as commands: then no quoted mention is exempt.
_EXECUTES_TEXT = re.compile(
    r"(?<![\w-])(?:eval|sh|bash|zsh|dash|ksh|fish|ssh|xargs|parallel|watch|su|sudo|exec|source|"
    r"python\d*(?:\.\d+)?|node|deno|bun|perl|ruby|php|osascript|trap|awk|gawk|mawk|nawk|sed|env|flock|script|"
    r"make|tmux|screen|pwsh|powershell|cmd|nix-shell|nix|direnv)(?![\w-])"
    r"|(?:^|(?<=[\s;&|(]))\.(?=[ \t])"  # `. file` runs a file
    r"|(?<!\S)--exec(?:=|\s)"  # git rebase --exec, find --exec-style options
)
#: A file being written: a redirect, or a command that writes one (goal 0a608244: cp /dev/stdin, install, dd of=).
_WRITES_FILE = r">|(?<![\w-])(?:tee|cp|mv|install|dd|ln|sponge|rsync|truncate)(?![\w-])"
#: A quoted string that cannot run anything: single quotes, or double quotes holding no $, backtick or backslash.
_INERT_QUOTE = re.compile(r"'[^'\n]*'|\"[^\"\n$`\\]*\"")
_QUOTED_HEREDOC = re.compile(r"(?<![<\\])<<(?!<)-?[ \t]*(['\"])([^'\"\n]+)\1[^\n]*\n")  # not <<<, not \<<
_STATUS_PLANNED = re.compile(r"(?<!\S)--status(?:[ \t]+|=)(?:planned|'planned'|\"planned\")(?![\w-])")
_ANY_STATUS = re.compile(r"(?<!\S)--st[\w]*(?![\w-])")  # argparse takes any unambiguous abbreviation (--st on)
_STATEMENT_END = re.compile(r"[;&|\n)`]")


def _exempt_mention(command: str, start: int, end: int) -> bool:
    """Is the verb at ``start`` plainly text that nothing runs? Two forms only, and only when nothing on the command can
    run text (eval, a shell, ssh, xargs, an interpreter, source):

    - the body of a terminated heredoc whose delimiter is quoted (no substitution), opened on a line with no other quote;
    - an inert quote (single quotes, or double quotes with no $ ` or backslash) on one line, when EVERY quote in the rest
      of the command is such a pair and the command holds no $, backtick or backslash at all. Read left to right, one
      unpaired or substituting quote shifts every later pairing (1.17.20 tenth pass: `cd "$HOME" && empirica goals-create
      --objective "x"` read the verb as quoted), so any doubt withholds the exemption.
    """
    if _EXECUTES_TEXT.search(command):
        return False
    bodies = []
    for m in _QUOTED_HEREDOC.finditer(command):
        terminator = re.compile(rf"^[ \t]*{re.escape(m.group(2))}[ \t]*$", re.M).search(command, m.end())
        opener = command[command.rfind("\n", 0, m.start()) + 1 : m.end()]
        if terminator and opener.count("'") + opener.count('"') == 2:
            bodies.append((m.end(), terminator.start(), terminator.end()))
    blank = [(a, end) for a, _b, end in bodies]  # body and its terminator line
    outside = "".join(command[i] if not any(a <= i < e for a, e in blank) else " " for i in range(len(command)))
    if re.search(_WRITES_FILE, _INERT_QUOTE.sub(" _ ", outside)) and re.search(
        r"&&|\|\||;|\||\n[ \t]*\S", outside.strip()
    ):
        return False  # it writes a file AND does something else: the file may be run (`cat > seed <<'EOF' && ./seed`,
        # `echo '...' > seed && ./seed`: fourteenth pass), so no mention in it is exempt
    if any(c in outside for c in "$`\\") or re.search(r"(?:^|[\s;&|(])#", outside):
        return False  # substitution, an escape or a comment: the quoting cannot be trusted (eleventh pass: a heredoc
        # opener inside a comment, a multi-line message or after a continuation exempted a verb bash runs)
    if "'" in _INERT_QUOTE.sub("", outside) or '"' in _INERT_QUOTE.sub("", outside):
        return False  # a quote that is not an inert same-line pair: the pairing cannot be trusted
    if any(a <= start and end <= b for a, b, _end in bodies):  # the whole `empirica <verb>` in one body
        return True
    # the whole `empirica <verb>` inside ONE quote: `empirica 'gc'` or `"/bin/empirica" gc` quote only a part, and run
    return any(q.start() < start and end <= q.end() - 1 for q in _INERT_QUOTE.finditer(outside))


def _exempt_statement(command: str, verb_end: int, is_goal: bool) -> bool:
    """Is this goal-verb statement plainly not work started now: `--help` as its first argument, or (for a goal) one
    `--status planned` outside quotes, in a statement with no comment. The statement runs to the first ; & | newline ) or
    backtick, so it can only end too early (losing an exemption), never late; a line continuation is followed."""
    rest = command[verb_end:]
    if re.match(r"[ \t]+(?:--help|-h)(?![\w-])", rest):
        return True
    if not is_goal:
        return False
    statement = rest.replace("\\\n", " ")
    cut = _STATEMENT_END.search(statement)
    statement = statement[: cut.start()] if cut else statement
    bare = _INERT_QUOTE.sub(lambda q: q.group() if q.group()[1:-1] == "planned" else " _ ", statement)
    if "'" in bare.replace("'planned'", "") or '"' in bare.replace('"planned"', "") or "#" in bare:
        return False  # an unbalanced or unreadable quote, or a comment: no exemption
    if "$" in bare or "<(" in bare:
        return False  # a flag inside a substitution is not the verb's flag
    if _has_positional(bare):
        return False  # a config file or stdin (-): goals-create takes the status from it, not from --status
    return bool(_STATUS_PLANNED.search(bare)) and len(_ANY_STATUS.findall(bare)) == 1


#: goals-create's flags that take no value (from its parser, 2026-11-26).
_BOOLEAN_FLAGS = frozenset({"--force", "--use-beads", "--verbose", "--help", "-h"})


def _has_positional(statement: str) -> bool:
    """Does the statement pass goals-create a positional (a config path or `-`)? Every word must be a flag or the value
    right after a flag; a word that is neither is a positional. A boolean flag before a path reads as a value: rare."""
    words = statement.split()
    if "--" in words:
        return words.index("--") < len(words) - 1  # everything after -- is positional (goal 0a608244)
    expect_value = False
    for word in words:
        if word in _BOOLEAN_FLAGS or (
            word.startswith("--") and len(word) >= 4 and any(f.startswith(word) for f in _BOOLEAN_FLAGS)
        ):  # an abbreviation of a boolean flag (--forc, --use-bead) takes no value either
            expect_value = False  # takes no value: what follows is a positional (twelfth pass: --force g.json)
            continue
        if word.startswith("--") and "=" not in word:
            expect_value = True
            continue
        if word.startswith("--"):
            expect_value = False
            continue
        if word == "-" or not expect_value:
            return True
        expect_value = False
    return False


def _goal_work(command: object) -> str | None:
    """'an empirica goal' / 'an empirica task' when this Bash command may start goal work now, else None."""
    if not isinstance(command, str) or "empirica" not in command:
        return None
    for m in _GOAL_VERB.finditer(command):
        is_goal = m.group(1) in ("goals-create", "goal-create", "gc")
        if _exempt_mention(command, m.start(), m.end(1)) or _exempt_statement(command, m.end(), is_goal):
            continue
        return "an empirica goal" if is_goal else "an empirica task"
    return None


#: Wider reads, used only when the tail does not reach the person's latest prompt: a long turn (big tool outputs, many calls)
#: pushed a goal created early in it out of the 512 KB tail, and the small-act budget applied again (goal 8d201abb).
_TRANSCRIPT_WINDOWS = (_TRANSCRIPT_TAIL, 4 * 1024 * 1024, 32 * 1024 * 1024)


def _scan_since_prompt(lines: list[bytes]) -> tuple[bool, str | None]:
    """(the person's latest prompt was in these lines, what since it makes the turn plan-shaped or None)."""
    task_creates = 0
    for raw in reversed(lines):
        try:
            record = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        if _is_person_prompt(record):
            return True, (f"the session created {task_creates} tasks" if task_creates >= 2 else None)
        message = record.get("message") if record.get("type") == "assistant" else None
        content = message.get("content") if isinstance(message, dict) else None
        for item in content if isinstance(content, list) else []:
            if not isinstance(item, dict) or item.get("type") != "tool_use":
                continue
            name = item.get("name")
            if name == "EnterPlanMode":
                return False, "the session entered plan mode"
            if name == "TaskCreate":
                task_creates += 1
            raw_input = item.get("input")
            inp = raw_input if isinstance(raw_input, dict) else {}  # a malformed record is skipped, not a refusal
            if name == "Bash":
                started = _goal_work(inp.get("command"))
                if started:
                    return False, f"the session created {started}"
            todos = inp.get("todos") if name == "TodoWrite" else None
            if isinstance(todos, list) and len(todos) >= 2:
                return False, f"the session laid out {len(todos)} todos"
    return False, (f"the session created {task_creates} tasks" if task_creates >= 2 else None)


def planning_in_transcript(transcript_path: str | None) -> str | None:
    """What in the transcript since the person's latest prompt makes this plan-shaped, or None. Reads the last 512 KB, and
    further back only when that tail does not reach the prompt (so an ordinary turn costs what it did)."""
    if not transcript_path:
        return None
    try:
        with open(transcript_path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            found = None
            for window in _TRANSCRIPT_WINDOWS:
                fh.seek(max(0, size - window))
                saw_prompt, found = _scan_since_prompt(fh.read().split(b"\n"))
                if found or saw_prompt or window >= size:
                    return found
            return found  # a turn longer than the widest window: what it holds, read to its start
    except OSError:
        return None


def plan_shaped(suffix: str, transcript_path: str | None) -> str | None:
    if plan_flag_path(suffix).exists():
        return "the latest prompt asks for planned or multi-step work"
    return planning_in_transcript(transcript_path)


# ── the out-of-loop ledger ──────────────────────────────────────────────────────────────────────────────────────────────


def ledger_path(suffix: str, project_root: str | Path | None = None) -> Path:
    """One ledger per instance (the suffix the gate's counters use), so two panes do not spend one budget.

    With no instance id (headless runs, CI) every run had the same empty suffix, so all of them shared one budget across
    practices and one practice's PREFLIGHT took another's acts (1.15.0 sweep, S6); such runs are keyed by practice instead.
    """
    if not suffix and project_root:
        import zlib

        suffix = f"_p{zlib.crc32(os.path.realpath(str(project_root)).encode()):08x}"
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", suffix or "")
    return Path.home() / ".empirica" / f"out_of_loop{safe}.jsonl"


@contextlib.contextmanager
def _ledger_lock(suffix: str, project_root: str | Path | None = None):
    """Serialize the ledger's read-count-append (decide) and read-remove (take_ledger) across processes.

    Without it, parallel tool calls each read the same count and all pass the budget (12 of 12 allowed against 3 in the
    test), and an act appended between take_ledger's read and its unlink is lost. fcntl is POSIX-only; where it is missing,
    or the lock cannot be taken (an NFS home), the ledger runs unserialized as before, with a warning.
    """
    try:
        import fcntl
    except ImportError:
        yield
        return
    path = ledger_path(suffix, project_root).with_suffix(".lock")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "a")  # noqa: SIM115 - held for the with-block
    except OSError as e:
        logger.warning(f"out-of-loop ledger lock unavailable ({e}); running unserialized")
        yield
        return
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        except OSError as e:
            logger.warning(f"out-of-loop ledger lock unavailable ({e}); running unserialized")
        yield
    finally:
        fh.close()  # closing releases the lock


def ledger(suffix: str, project_root: str | Path | None = None) -> list[dict]:
    try:
        lines = ledger_path(suffix, project_root).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            out.append(entry)
    return out


def take_ledger(suffix: str, project_root: str | Path | None = None, *, count: int | None = None) -> list[dict]:
    """The ledger's acts, removed: what PREFLIGHT declares as already changed.

    ``count`` removes only the first ``count`` acts: PREFLIGHT reads the ledger, writes the acts into the transaction
    file, then takes them, and an act a parallel hook appended in between used to be deleted unrecorded (1.15.0 sweep,
    S3). It is kept for the next PREFLIGHT instead.
    """
    path = ledger_path(suffix, project_root)
    with _ledger_lock(suffix, project_root):
        entries = ledger(suffix, project_root)
        taken, kept = (entries, []) if count is None else (entries[:count], entries[count:])
        try:
            if kept:
                tmp = path.with_suffix(".jsonl.tmp")
                tmp.write_text("".join(json.dumps(e) + "\n" for e in kept), encoding="utf-8")
                tmp.replace(path)
            else:
                path.unlink()
        except OSError:
            pass
    return taken


def _entry(dr, tool_name: str, tool_input: dict, classes: list[str], cwd: str | None) -> dict:
    entry: dict = {"ts": round(time.time(), 6), "tool": tool_name, "classes": classes}
    if tool_name in _FILE_TOOLS:
        entry["paths"] = _file_paths(dr, tool_name, tool_input, cwd)
    else:
        entry["command_class"] = dr.command_class(tool_name, tool_input)
        entry["input_sha256"] = dr.input_hash(tool_input)  # the command itself can hold a secret
    return entry


def _describe(entries: list[dict]) -> str:
    return "; ".join(
        ", ".join(e.get("paths") or []) or str(e.get("command_class") or e.get("tool") or "?") for e in entries[-5:]
    )


def decide(
    tool_name: str,
    tool_input,
    *,
    cwd: str | None,
    project_root: str | None,
    suffix: str,
    empirica_is_read,
    transcript_path: str | None = None,
) -> tuple[str, str] | None:
    """The gate's answer for a praxic call outside a transaction, or None for no opinion (strict: refuse as before)."""
    settings = effective(project_root)
    mode, budget = settings["mode"], settings["budget"]
    if mode == "strict":
        return None
    if mode == "off":
        return ("allow", f"Sentinel mode off ({settings['mode_source']}): allowed outside a transaction, not counted.")
    verdict = judge(tool_name, tool_input, cwd=cwd, project_root=project_root, empirica_is_read=empirica_is_read)
    if verdict.get("read"):  # before the plan check: planned work still reads, remote reads included (1.17.20 sweep)
        return ("allow", "A read outside a transaction (discipline mode): it changes nothing, so it is not counted.")
    planning = plan_shaped(suffix, transcript_path)
    if planning:
        return ("deny", f"Outside a transaction, and this is planned work: {planning}. Open one with PREFLIGHT.")
    if not verdict["trivial"]:
        return (
            "deny",
            f"Outside a transaction, and not trivial: {verdict['why']}. Open one with PREFLIGHT (outside a transaction, "
            "discipline mode runs reads freely and counts small acts against a budget per prompt; outward or "
            "irreversible acts, and changes to protected files, need one).",
        )
    with _ledger_lock(suffix, project_root):
        done = ledger(suffix, project_root)
        since = _last_prompt_ts(suffix, project_root)
        this_prompt = [
            e for e in done if float(e.get("ts") or 0) >= since
        ]  # the budget is per prompt; the ledger is not
        if len(this_prompt) >= budget:
            return (
                "deny",
                f"No longer trivial: {len(this_prompt)} change(s) already made for this prompt outside a transaction "
                f"(budget {budget} per prompt, from {settings['budget_source']}). PREFLIGHT, declaring what was already "
                f"changed: {_describe(done)}.",
            )
        dr = _decision_record()
        entry = _entry(dr, tool_name, tool_input if isinstance(tool_input, dict) else {}, verdict["classes"], cwd)
        try:
            path = ledger_path(suffix, project_root)
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError:
            return (
                "deny",
                "Outside a transaction, and the out-of-loop ledger cannot be written, so this act would go unrecorded.",
            )
    return (
        "allow",
        f"Out of loop, act {len(this_prompt) + 1} of {budget} for this prompt (discipline mode): recorded, and declared at "
        "the next PREFLIGHT.",
    )
