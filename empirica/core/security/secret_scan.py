"""Warn when a commit or a push adds something shaped like a live credential (goal a30b1ca6; security's M5, David 2026-12-22).

Run by core's git hooks: ``pre-commit`` on what is staged, ``pre-push`` on the commits being pushed (each commit, so a key added
and removed again before the push is still seen: it is in the history that goes up). Only ADDED lines are read, and only
formats with a specific prefix are looked for, so ordinary code stays quiet. A finding names the detector, the file and the
line, never the value.

Warns and lets the commit through. ``EMPIRICA_SECRET_SCAN=block`` refuses instead, ``EMPIRICA_SECRET_SCAN=0`` skips the scan. A line
that has to hold such a text says why: ``secret-scan: ignore <reason>``.

Standard library only and run as a file, so a hook pays for no package import:
``python3 -I empirica/core/security/secret_scan.py --staged`` or ``--push`` (git's pre-push lines on stdin).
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
_L, _R = r"(?<![A-Za-z0-9_-])", r"(?![A-Za-z0-9_-])"

#: name -> pattern. The group ``v`` is the random part, which is checked for placeholders.
DETECTORS: dict[str, re.Pattern[str]] = {
    "private key": re.compile(r"-----BEGIN (?:(?:RSA|EC|DSA|OPENSSH|ENCRYPTED|PGP) )?PRIVATE KEY(?: BLOCK)?-----"),
    "npm token": re.compile(_L + r"npm_(?P<v>[A-Za-z0-9]{36})" + _R),
    "GitHub token": re.compile(_L + r"(?:gh[pousr]_(?P<v>[A-Za-z0-9]{36,})|github_pat_(?P<w>[A-Za-z0-9_]{60,}))" + _R),
    "AWS access key id": re.compile(_L + r"(?:AKIA|ASIA)(?P<v>[A-Z2-7]{16})" + _R),
    "Slack token": re.compile(_L + r"(?:xox[abeprs]|xapp)-(?P<v>[A-Za-z0-9-]{24,})"),
    "Anthropic key": re.compile(_L + r"sk-ant-(?P<v>[A-Za-z0-9_-]{32,})"),
    "OpenAI key": re.compile(
        _L + r"sk-(?:(?:proj|svcacct|admin)-(?P<v>[A-Za-z0-9_-]{40,})|(?P<w>[A-Za-z0-9]{48})" + _R + ")"
    ),
    "Stripe live key": re.compile(_L + r"[rs]k_live_(?P<v>[A-Za-z0-9]{24,})" + _R),
    "Google API key": re.compile(_L + r"AIza(?P<v>[A-Za-z0-9_-]{35})" + _R),
    "Resend key": re.compile(
        _L + r"re_(?P<v>(?=[A-Za-z0-9_]*[0-9])(?=[A-Za-z0-9_]*[A-Z])(?=[A-Za-z0-9_]*[a-z])[A-Za-z0-9_]{24,})" + _R
    ),
    "Tailscale key": re.compile(_L + r"tskey-[a-z]+-(?P<v>[A-Za-z0-9-]{20,})"),
    # Empirica's own formats; the same shapes as security/trufflehog-detectors.yaml, which a test keeps in step.
    "Cortex key": re.compile(_L + r"ctx_empirica_[a-z]{2,8}_(?P<v>[a-f0-9]{24,64})" + _R),
    "ntfy token": re.compile(_L + r"tk_(?P<v>[A-Za-z0-9]{24,})" + _R),
}
_PRACTICE_DATABASE = re.compile(r"(?:^|/)\.empirica/sessions/[^/]*\.db(?:[-.][^/]*)?$")
_IGNORE = re.compile(r"secret-scan:\s*ignore\s+\w")
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_REFUSED = 10
_ZERO = re.compile(r"^0+$")
#: One shape of diff whatever the person's git config says (prefixes, colours, external tools).
_DIFF = ["--unified=0", "--no-color", "--no-ext-diff", "--no-textconv", "-M", "--diff-filter=ACMR"]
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
    """The detectors one line trips, by name."""
    if _IGNORE.search(text):
        return []
    return [name for name, rx in DETECTORS.items() if any(not _placeholder(m) for m in rx.finditer(text))]


def added_lines(diff: Iterable[str]) -> Iterator[tuple[str, str, int, str]]:
    """(commit, path, line number, text) for each added line of a ``--unified=0`` diff or ``git log -p``. The hunk headers'
    counts say which lines are content, so an added line that itself looks like a header is read as text."""
    commit = path = ""
    added = number = 0
    for raw in diff:
        line = raw.rstrip("\n")
        if added and line.startswith("+"):
            yield commit, path, number, line[1:]
            added, number = added - 1, number + 1
        elif hunk := _HUNK.match(line):
            number = int(hunk[1])
            added = int(hunk[2]) if hunk[2] is not None else 1
        elif line.startswith("commit "):
            commit = line.split()[1][:9]
        elif line.startswith("+++ b/"):
            path = line[6:].rstrip("\t")


def scan_diff(diff: Iterable[str]) -> list[Finding]:
    return [Finding(name, path, n, commit) for commit, path, n, text in added_lines(diff) for name in scan_line(text)]


def scan_names(names: Iterable[str], commit: str = "") -> list[Finding]:
    return [Finding("practice database", n, 0, commit) for n in names if _PRACTICE_DATABASE.search(n)]


def _git(*args: str) -> list[str]:
    run = subprocess.run(["git", "-c", "core.quotePath=false", *args], capture_output=True, check=True)
    return run.stdout.decode("utf-8", "replace").split(
        "\n"
    )  # not splitlines(): a form feed inside a line is not a line end


def scan_staged() -> list[Finding]:
    return scan_diff(_git("diff", "--cached", *_DIFF)) + scan_names(
        _git("diff", "--cached", "--name-only", "-M", "--diff-filter=ACMR")
    )


def scan_push(refs: Iterable[str]) -> list[Finding]:
    """The commits a push adds to branches: git's ``<local ref> <local sha> <remote ref> <remote sha>`` lines."""
    found: list[Finding] = []
    for ref in refs:
        parts = ref.split()
        if len(parts) != 4 or not parts[2].startswith("refs/heads/") or _ZERO.match(parts[1]):
            continue
        # a new branch: what no remote has yet
        commits = [parts[1], "--not", "--remotes"] if _ZERO.match(parts[3]) else [f"{parts[3]}..{parts[1]}"]
        found += scan_diff(_git("log", "-p", "--format=commit %H", *_DIFF, *commits))
        commit = ""
        for line in _git("log", "--name-only", "-M", "--diff-filter=ACMR", "--format=commit %H", *commits):
            if line.startswith("commit "):
                commit = line.split()[1][:9]
            else:
                found += scan_names([line], commit)
    return list(dict.fromkeys(found))


def main(argv: list[str]) -> int:
    mode = os.environ.get("EMPIRICA_SECRET_SCAN", "warn").strip().lower()
    if mode in ("0", "off"):
        return 0
    if argv not in (["--staged"], ["--push"]):
        print("usage: secret_scan.py --staged | --push", file=sys.stderr)
        return 3
    try:
        found = scan_staged() if argv == ["--staged"] else scan_push(sys.stdin.read().splitlines())
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"⚠ secret scan did not run: {e}", file=sys.stderr)
        return 3
    if not found:
        return 0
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
    return _REFUSED if blocking else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
