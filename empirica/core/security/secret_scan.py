"""Warn when a commit or a push adds something shaped like a live credential (goal a30b1ca6; security's M5, David 2026-12-22).

Run by core's git hooks: ``pre-commit`` on what is staged, ``pre-push`` on the commits being pushed (each commit, so a key added
and removed again before the push is still seen: it is in the history that goes up). Only ADDED lines are read, and only
formats with a specific prefix are looked for, so ordinary code stays quiet. A finding names the detector, the file and the
line, never the value.

Warns and lets the commit through. ``EMPIRICA_SECRET_SCAN=block`` refuses instead, ``EMPIRICA_SECRET_SCAN=0`` skips the scan. A line
that has to hold such a text says why: ``secret-scan: ignore <reason>``.

Standard library only and run as a file, so a hook pays for no package import:
``python3 -I empirica/core/security/secret_scan.py --staged`` or ``--push <remote>`` (git's pre-push lines on stdin).
Exit status: 0 clean or warned, 10 refused (block), anything else the scan did not run (a Python crash exits 1, so refusing has
a status of its own: a defect here must not stop every commit).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from typing import NamedTuple

#: What may not touch either end of a token: a longer word that happens to contain one is not one.
#: An escape before it (``\\n``, ``\\u0027``, ``%3D``) is not part of a word.
_L = r"(?:(?<![A-Za-z0-9_-])|(?<=\\[nrt])|(?<=\\u00[0-9A-Fa-f]{2})|(?<=%[0-9A-Fa-f]{2}))"
_R = r"(?![A-Za-z0-9_-])"

#: name -> pattern. The group ``v`` is the random part, which is checked for placeholders.
DETECTORS: dict[str, re.Pattern[str]] = {
    "private key": re.compile(r"-----BEGIN (?:(?:RSA|EC|DSA|OPENSSH|ENCRYPTED|PGP) )?PRIVATE KEY(?: BLOCK)?-----"),
    "npm token": re.compile(_L + r"npm_(?P<v>[A-Za-z0-9]{36})" + _R),
    "GitHub token": re.compile(_L + r"(?:gh[pousr]_(?P<v>[A-Za-z0-9]{36,})|github_pat_(?P<w>[A-Za-z0-9_]{60,}))" + _R),
    "AWS access key id": re.compile(_L + r"(?:AKIA|ASIA)(?P<v>[A-Z2-7]{16})" + _R),
    "Slack token": re.compile(_L + r"(?:xox[a-eprs]|xapp)-(?P<v>(?=[A-Za-z-]*[0-9])[A-Za-z0-9-]{24,})"),
    "Anthropic key": re.compile(_L + r"sk-ant-(?P<v>(?=[A-Za-z_-]*[0-9])[A-Za-z0-9_-]{32,})"),
    "OpenAI key": re.compile(
        _L + r"sk-(?:(?:proj|svcacct|admin)-(?P<v>[A-Za-z0-9_-]{40,})|(?P<w>[A-Za-z0-9]{48})" + _R + ")"
    ),
    "Stripe live key": re.compile(_L + r"[rs]k_live_(?P<v>[A-Za-z0-9]{24,})" + _R),
    "Google API key": re.compile(_L + r"AIza(?P<v>[A-Za-z0-9_-]{35})" + _R),
    "Resend key": re.compile(
        _L + r"re_(?P<v>(?=[A-Za-z0-9_]*[0-9])(?=[A-Za-z0-9_]*[A-Z])(?=[A-Za-z0-9_]*[a-z])[A-Za-z0-9_]{24,})" + _R
    ),
    "Tailscale key": re.compile(_L + r"tskey-[a-z]+-(?P<v>(?=[A-Za-z-]*[0-9])[A-Za-z0-9-]{20,})"),
    # Empirica's own formats; the same shapes as security/trufflehog-detectors.yaml, which a test keeps in step.
    "Cortex key": re.compile(_L + r"ctx_[a-z0-9-]{1,40}_[a-z]{2,8}_(?P<v>[a-f0-9]{24,64})" + _R),
    "ntfy token": re.compile(_L + r"tk_(?P<v>(?=[A-Za-z]*[0-9])[A-Za-z0-9]{24,})" + _R),
}
#: One of these is in every token above: most lines hold none, and one look is much cheaper than thirteen.
_HINT = re.compile(r"PRIVATE KEY|npm_|gh[pousr]_|github_pat_|AKIA|ASIA|xox|xapp-|sk-|k_live_|AIza|re_|tskey-|ctx_|tk_")
_PRACTICE_DATABASE = re.compile(r"(?:^|/)\.empirica/sessions/[^/]*\.db(?:[-.][^/]*)?$")
_IGNORE = re.compile(r"secret-scan:\s*ignore\s+\w")
#: A hunk header, of a merge too (``@@@ -1 -1 +1,2 @@@``): one marker column per parent, then the new side's start and length.
_HUNK = re.compile(r"^(@@+) (?:-\d+(?:,\d+)? )+\+(\d+)(?:,(\d+))? @@+")
_REFUSED, _NOT_RUN = 10, 3
_ZERO = re.compile(r"^0+$")
#: One shape of diff whatever the person's git config says (prefixes, colours, external tools). --text: a file with a NUL or marked
#: ``-diff`` is read too. T: a symlink that became a file.
_CHANGED = "--diff-filter=ACMRT"
_DIFF = ["--unified=0", "--text", "--no-color", "--no-ext-diff", "--no-textconv", "-M", _CHANGED]
_DIFF += ["--src-prefix=a/", "--dst-prefix=b/"]


class Finding(NamedTuple):
    detector: str
    path: str
    line: int  # 0 for a rule about the file itself
    commit: str  # short sha on a push, empty for what is staged

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{self.detector} at {where}" + (f" (commit {self.commit})" if self.commit else "")


def _placeholder(match: re.Match[str]) -> bool:
    """An example, not a key: a run of few different characters (xxxx, 1234 repeated), or a text that says so."""
    values = [v for k, v in match.groupdict().items() if v]
    return bool(values) and all(len(set(v)) < 6 or "example" in v.lower() for v in values)


def scan_line(text: str) -> list[str]:
    """The detectors one line trips, by name. A UTF-16 file reads as its letters with NULs between them."""
    if "\0" in text:
        text = text.replace("\0", "")
    if not _HINT.search(text):
        return []
    if _IGNORE.search(text):
        return []
    return [name for name, rx in DETECTORS.items() if any(not _placeholder(m) for m in rx.finditer(text))]


def _path(name: str) -> str:
    """A path as git prints it: in quotes with C escapes when it holds a quote, a backslash or a control character."""
    if not (name.startswith('"') and name.endswith('"') and len(name) > 1):
        return name
    known = {"t": "\t", "n": "\n", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v"}
    return re.sub(
        r"\\([0-7]{3}|.)", lambda m: chr(int(m[1], 8)) if len(m[1]) == 3 else known.get(m[1], m[1]), name[1:-1]
    )


def added_lines(diff: Iterable[str]) -> Iterator[tuple[str, str, int, str]]:
    """(commit, path, line number, text) for each line a diff or ``git log -p --cc`` adds; in a merge, each line no parent had. The
    hunk header says how many lines of the new file follow, so an added line that itself looks like a header is read as text."""
    commit = path = ""
    columns = left = number = 0
    for raw in diff:
        line = raw.rstrip("\n")
        marks = line[:columns]
        if left and "-" not in marks and marks.strip(" +") == "" and len(marks) == columns:
            if marks == "+" * columns:
                yield commit, path, number, line[columns:]
            left, number = left - 1, number + 1
        elif left and "-" in marks:
            continue
        elif hunk := _HUNK.match(line):
            columns, number = len(hunk[1]) - 1, int(hunk[2])
            left = int(hunk[3]) if hunk[3] is not None else 1
        elif line.startswith("commit "):
            commit = line.split()[1][:9]
        elif line.startswith("+++ "):
            path = _path(line[4:].rstrip("\t")).removeprefix("b/")


def scan_diff(diff: Iterable[str]) -> list[Finding]:
    return [Finding(name, path, n, commit) for commit, path, n, text in added_lines(diff) for name in scan_line(text)]


def scan_names(names: Iterable[str], commit: str = "") -> list[Finding]:
    return [Finding("practice database", n, 0, commit) for n in map(_path, names) if _PRACTICE_DATABASE.search(n)]


def _git(*args: str) -> Iterator[str]:
    """git's output line by line as it comes: a first push can be a whole history. Raises after the last line when git failed. Lines
    end at a newline only, not at a form feed or another character `splitlines` would take."""
    command = ["git", "-c", "core.quotePath=false", "-c", "log.showRoot=true", *args]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as run:
        assert run.stdout is not None  # noqa: S101 - PIPE was asked for
        for raw in run.stdout:
            yield raw.decode("utf-8", "replace")
    if run.returncode:
        raise subprocess.CalledProcessError(run.returncode, command[:2])


def _merge_diff() -> str:
    """How `git log` shows what a merge commit itself adds. --remerge-diff (git 2.35) reads as an ordinary diff, binary files
    included; --cc, the older way, leaves those out."""
    version = re.search(r"(\d+)\.(\d+)", "".join(_git("version")))
    return "--remerge-diff" if version and (int(version[1]), int(version[2])) >= (2, 35) else "--cc"


def scan_staged() -> list[Finding]:
    return scan_diff(_git("diff", "--cached", *_DIFF)) + scan_names(
        line.rstrip("\n") for line in _git("diff", "--cached", "--name-only", "-M", _CHANGED)
    )


def _new_commits(local: str, remote_sha: str, remote: str) -> list[str]:
    """What a push of ``local`` sends that ``remote`` does not have. A new branch, or a remote tip this clone never fetched (a force
    push), is compared with what we know of THAT remote: a commit on a private one is new to a public one."""
    if not _ZERO.match(remote_sha):
        known = subprocess.run(["git", "cat-file", "-e", f"{remote_sha}^{{commit}}"], capture_output=True, check=False)
        if known.returncode == 0:
            return [f"{remote_sha}..{local}"]
    if not remote:
        return [local, "--not", "--remotes"]
    known = dict(line.split()[:2] for line in _git("remote", "-v") if len(line.split()) > 1)
    name = remote if remote in known else next((n for n, url in known.items() if url == remote), "")
    return [local, "--not", f"--remotes={name}"] if name else [local]  # a bare URL: nothing is known to be there


def scan_push(refs: Iterable[str], remote: str = "") -> tuple[list[Finding], list[str]]:
    """(findings, refs that could not be read) for the commits a push adds to branches: git's ``<local ref> <local sha> <remote ref>
    <remote sha>`` lines. One ref that cannot be read does not hide what another holds."""
    found: list[Finding] = []
    unread: list[str] = []
    for ref in refs:
        parts = ref.split()
        if len(parts) != 4 or not parts[2].startswith("refs/heads/") or _ZERO.match(parts[1]):
            continue
        try:
            commits = _new_commits(parts[1], parts[3], remote)
            many = int("".join(_git("rev-list", "--count", *commits)))
            if many > 1000:
                print(f"secret scan: {many} commits are new to this remote, reading them all…", file=sys.stderr)
            found += scan_diff(_git("log", "-p", _merge_diff(), "--format=commit %H", *_DIFF, *commits))
            commit = ""
            for line in _git("log", "--cc", "--name-only", "-M", _CHANGED, "--format=commit %H", *commits):
                if line.startswith("commit "):
                    commit = line.split()[1][:9]
                else:
                    found += scan_names([line.rstrip("\n")], commit)
        except (OSError, subprocess.CalledProcessError) as e:
            unread.append(f"{parts[0]} ({type(e).__name__})")
    return list(dict.fromkeys(found)), unread


def main(argv: list[str]) -> int:
    mode = os.environ.get("EMPIRICA_SECRET_SCAN", "warn").strip().lower()
    if mode in ("0", "off"):
        return 0
    if argv != ["--staged"] and not (argv[:1] == ["--push"] and len(argv) <= 2):
        print("usage: secret_scan.py --staged | --push [remote]", file=sys.stderr)
        return _NOT_RUN
    unread: list[str] = []
    try:
        if argv == ["--staged"]:
            found = scan_staged()
        else:
            found, unread = scan_push(sys.stdin.read().splitlines(), *argv[1:])
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"⚠ secret scan did not run: {e}", file=sys.stderr)
        return _NOT_RUN
    if unread:
        print(f"⚠ secret scan could not read: {', '.join(unread)}", file=sys.stderr)
    if not found:
        return _NOT_RUN if unread else 0
    blocking = mode == "block"
    print(
        f"{'❌' if blocking else '⚠'} secret scan: {len(found)} possible credential(s); values are not shown",
        file=sys.stderr,
    )
    for finding in found:
        print(f"   {finding}", file=sys.stderr)
    print(
        "   A real one: take it out, and revoke it if it was ever pushed. Not one: add `secret-scan: ignore <reason>` to the line.",
        file=sys.stderr,
    )
    return _REFUSED if blocking else _NOT_RUN if unread else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
