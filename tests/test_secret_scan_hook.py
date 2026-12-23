"""The secret scan in core's git hooks (goal a30b1ca6): what it flags, what it leaves alone, that it reads only added lines, and
that it never prints the value. Every token here is put together at run time, so this file does not trip the scan."""

from __future__ import annotations

import os
import random
import re
import string
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

from empirica.core.security import secret_scan as ss

ROOT = Path(__file__).resolve().parents[1]
SCANNER = ROOT / "empirica" / "core" / "security" / "secret_scan.py"
ALNUM = string.ascii_letters + string.digits


def _rand(n: int, alphabet: str = ALNUM) -> str:
    """A fixed random-looking text holding a digit, an upper and a lower case letter where the alphabet has them."""
    rng = random.Random(n * 7919 + len(alphabet))  # noqa: S311 - test data, fixed on purpose
    seed = "".join(next((c for c in kind if c in alphabet), "") for kind in ("7", "Q", "k"))
    return (seed + "".join(rng.choice(alphabet) for _ in range(n)))[:n]


# detector -> (a token, the same token one character too short or otherwise just outside the format)
TOKENS = {
    "private key": ("-----BEGIN " + "OPENSSH PRIVATE KEY-----", "-----BEGIN " + "OPENSSH PUBLIC KEY-----"),
    "npm token": ("npm" + "_" + _rand(36), "npm" + "_" + _rand(35)),
    "GitHub token": ("gh" + "p_" + _rand(36), "gh" + "p_" + _rand(35)),
    "AWS access key id": (
        "AK" + "IA" + _rand(16, string.ascii_uppercase + "234567"),
        "AK" + "IA" + _rand(15, "QWERTY27"),
    ),
    "Slack token": ("xo" + "xb-" + _rand(24), "xo" + "xb-" + _rand(23)),
    "Anthropic key": ("sk-" + "ant-" + _rand(32), "sk-" + "ant-" + _rand(31)),
    "OpenAI key": ("sk-" + "proj-" + _rand(40), "sk-" + "proj-" + _rand(39)),
    "Stripe live key": ("sk" + "_live_" + _rand(24), "sk" + "_live_" + _rand(23)),
    "Google API key": ("AI" + "za" + _rand(35), "AI" + "za" + _rand(34)),
    "Resend key": ("re" + "_" + _rand(24), "re" + "_" + _rand(23)),
    "Tailscale key": ("ts" + "key-auth-" + _rand(20), "ts" + "key-auth-" + _rand(19)),
    "Cortex key": (
        "ctx_" + "empirica_adm_" + _rand(24, "0123456789abcdef"),
        "ctx_" + "empirica_adm_" + _rand(23, "0123456789abcdef"),
    ),
    "ntfy token": ("tk" + "_" + _rand(24), "tk" + "_" + _rand(23)),
}


def test_every_detector_has_a_case():
    assert set(TOKENS) == set(ss.DETECTORS)


@pytest.mark.parametrize("name", TOKENS)
def test_a_token_is_flagged_and_its_near_miss_is_not(name):
    token, near_miss = TOKENS[name]
    for line in (token, f'KEY = "{token}"', f"export KEY={token}", f"https://x.invalid/?k={token}&b=1"):
        assert ss.scan_line(line) == [name], line
    assert ss.scan_line(f'KEY = "{near_miss}"') == []


@pytest.mark.parametrize(
    "token",
    [
        "github" + "_pat_" + _rand(82),
        "gh" + "s_" + _rand(40),
        "sk-" + _rand(48),
        "rk" + "_live_" + _rand(30),
        "xo" + "xc-" + _rand(30),
        "ctx_" + "acme-co_usr_" + _rand(32, "0123456789abcdef"),
    ],
)
def test_the_other_spellings_of_a_format_are_flagged(token):
    assert ss.scan_line(f"k: {token}")


@pytest.mark.parametrize(
    "line",
    [
        "GitHub tokens start with gh" + "p_, npm ones with npm" + "_ and Stripe's with sk" + "_live_",
        "token = 'gh" + "p_" + "x" * 36 + "'",  # a placeholder
        "aws = 'AK" + "IA" + "IOSFODNN7EXAMPLE'",  # the one in Amazon's own documentation
        "re" + "_compile_the_pattern_once_for_every_line = 1",  # an ordinary name
        "stripe = 'sk" + "_test_" + _rand(24) + "'",  # a test key is not live
        "sha256 = " + _rand(64, "0123456789abcdef"),
        "mask-" + "proj-" + _rand(40),  # sk- inside a longer word
        "sk-" + "ant-your-api-key-goes-here-please-replace-this",
        "xo" + "xb-your-bot-token-goes-right-here",
        "ts" + "key-auth-replace-me-with-your-key",
        "tk" + "_ButtonFrameWithBorderAndPadding",
    ],
)
def test_prose_placeholders_and_ordinary_names_are_left_alone(line):
    assert ss.scan_line(line) == []


@pytest.mark.parametrize("before", ["\\n", "\\t", "\\u0027", "%3D", "'"])
def test_a_token_after_an_escape_is_still_seen(before):
    assert ss.scan_line(f"x{before}{TOKENS['GitHub token'][0]}") == ["GitHub token"]


def test_an_ignored_line_needs_a_reason():
    token = TOKENS["npm token"][0]
    assert ss.scan_line(f"k = '{token}'  # secret-scan: ignore revoked, kept as a fixture") == []
    assert ss.scan_line(f"k = '{token}'  # secret-scan: ignore") == ["npm token"]


def test_our_own_formats_match_what_trufflehog_is_given():
    """security/trufflehog-detectors.yaml covers the compliance report; a format added there has to be known here too."""
    for d in yaml.safe_load((ROOT / "security" / "trufflehog-detectors.yaml").read_text())["detectors"]:
        rx = re.compile(d["regex"]["key"])
        samples = [t for t, _ in TOKENS.values()] + [
            "CORTEX_API_KEY=" + TOKENS["Cortex key"][0],
            "CORTEX_API_KEY=" + TOKENS["Cortex key"][0].replace("empirica", "acme"),
        ]
        hits = [s for s in samples if rx.search(s)]
        assert hits, f"{d['name']}: no sample here has this format; add a detector and a case"
        assert all(ss.scan_line(s) for s in hits)


# ── against a real repository ───────────────────────────────────────────────────────────────────────────────────────


class Repo:
    def __init__(self, path: Path):
        self.path = path
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(path.parent), "GIT_CONFIG_NOSYSTEM": "1"}
        path.mkdir()
        self.git("init", "-q", "-b", "develop")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.commit("README.md", "x\n")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=self.path, env=self.env, check=True, capture_output=True, text=True
        ).stdout.strip()

    def stage(self, rel: str, content: str | bytes) -> None:
        f = self.path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(content.encode() if isinstance(content, str) else content)
        self.git("add", "-f", rel)

    def commit(self, rel: str, content: str) -> str:
        self.stage(rel, content)
        self.git("commit", "-qm", "c")
        return self.git("rev-parse", "HEAD")

    def scan(
        self, how: str = "--staged", stdin: str = "", remote: str | None = None, **env: str
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-I", str(SCANNER), how, *([remote] if remote is not None else [])],
            cwd=self.path,
            env={**self.env, **env},
            input=stdin,
            capture_output=True,
            text=True,
        )


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "r")


TOKEN = TOKENS["GitHub token"][0]
BLOCK = {"EMPIRICA_SECRET_SCAN": "block"}


def test_a_staged_token_is_named_with_its_place_and_never_shown(repo):
    repo.stage("a b/é.py", f"one\ntwo\nk = '{TOKEN}'\n")
    r = repo.scan()
    assert r.returncode == 0  # warns, does not refuse
    assert "GitHub token at a b/é.py:3" in r.stderr
    assert TOKEN not in r.stdout + r.stderr and TOKEN[4:14] not in r.stdout + r.stderr


def test_only_added_lines_are_read(repo):
    repo.commit("a.py", f"k = '{TOKEN}'\nx = 1\ny = 1\n")
    repo.stage("a.py", f"k = '{TOKEN}'\nx = 1\ny = 2\n")  # the token is old and untouched
    assert repo.scan().stderr == ""
    repo.stage("a.py", "x = 1\ny = 1\n")  # and here it is removed
    assert repo.scan().stderr == ""


def test_a_renamed_file_is_not_new_text(repo):
    repo.commit("old.py", f"k = '{TOKEN}'\nx = 1\n")
    repo.git("mv", "old.py", "new.py")
    assert repo.scan().stderr == ""


def test_the_working_tree_is_not_what_is_scanned(repo):
    repo.stage("a.py", "x = 1\n")
    (repo.path / "a.py").write_text(f"k = '{TOKEN}'\n")
    assert repo.scan().stderr == ""


def test_an_added_line_that_looks_like_a_diff_header_does_not_lose_the_place(repo):
    repo.stage("notes.md", f"++ b/other.py\n@@ -1 +1 @@\n-- gone\n{TOKEN}\n")
    assert "GitHub token at notes.md:4" in repo.scan().stderr


def test_the_diff_is_read_the_same_under_a_persons_git_config(repo):
    for key, value in (
        ("diff.noprefix", "true"),
        ("color.ui", "always"),
        ("diff.mnemonicPrefix", "true"),
        ("diff.external", "false"),
    ):
        repo.git("config", key, value)
    repo.stage("a.py", f"k = '{TOKEN}'\n")
    assert "GitHub token at a.py:1" in repo.scan().stderr


def test_a_practice_database_is_flagged_by_its_path(repo):
    repo.stage(".empirica/sessions/sessions.db", b"SQLite format 3\x00\x01")
    assert "practice database at .empirica/sessions/sessions.db" in repo.scan().stderr
    repo.git("reset", "-q", "--hard")
    repo.stage("docs/sessions.db.md", "about the file\n")
    assert repo.scan().stderr == ""


def test_the_switch_blocks_or_skips(repo):
    repo.stage("a.py", f"k = '{TOKEN}'\n")
    assert repo.scan(**BLOCK).returncode == 10
    skipped = repo.scan(**{"EMPIRICA_SECRET_SCAN": "0"})
    assert (skipped.returncode, skipped.stderr) == (0, "")


def test_a_scan_that_cannot_run_says_so(tmp_path):
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "GIT_CEILING_DIRECTORIES": str(tmp_path.parent)}
    r = subprocess.run(
        [sys.executable, "-I", str(SCANNER), "--staged"], cwd=tmp_path, env=env, capture_output=True, text=True
    )
    assert r.returncode == 3 and "did not run" in r.stderr


def test_a_push_reports_a_token_that_a_later_commit_removed(repo):
    base = repo.git("rev-parse", "HEAD")
    leaked = repo.commit("a.py", f"k = '{TOKEN}'\n")
    tip = repo.commit("a.py", "k = None\n")
    r = repo.scan("--push", f"refs/heads/develop {tip} refs/heads/develop {base}\n")
    assert f"GitHub token at a.py:1 (commit {leaked[:9]})" in r.stderr
    assert repo.scan("--push", f"refs/heads/develop {tip} refs/heads/develop {leaked}\n").stderr == ""  # already pushed


def test_a_new_branch_is_scanned_from_what_the_remote_has(repo):
    repo.commit("old.py", f"k = '{TOKEN}'\n")
    repo.git("update-ref", "refs/remotes/origin/develop", "HEAD")
    tip = repo.commit("new.py", f"s = '{TOKENS['npm token'][0]}'\n")
    err = repo.scan("--push", f"refs/heads/f {tip} refs/heads/f {'0' * 40}\n").stderr
    assert "npm token at new.py:1" in err and "old.py" not in err


def test_deleted_branches_tags_and_notes_are_not_scanned(repo):
    tip = repo.commit("a.py", f"k = '{TOKEN}'\n")
    zero = "0" * 40
    refs = f"(delete) {zero} refs/heads/x {tip}\nrefs/tags/v1 {tip} refs/tags/v1 {zero}\nrefs/notes/n {tip} refs/notes/n {zero}\n"
    assert repo.scan("--push", refs).stderr == ""


def test_a_line_only_the_merge_commit_adds_is_seen_and_the_merged_ones_are_not_repeated(repo):
    repo.commit("a.py", "x = 0\n")
    base = repo.git("rev-parse", "HEAD")
    repo.git("checkout", "-qb", "side")
    repo.commit("a.py", "x = 1\n")
    repo.git("checkout", "-q", "develop")
    repo.commit("a.py", "x = 2\n")
    subprocess.run(
        ["git", "merge", "-q", "side"], cwd=repo.path, env=repo.env, capture_output=True, check=False
    )  # conflicts
    repo.stage("a.py", f"x = 3\nk = '{TOKEN}'\n")
    repo.git("commit", "-qm", "merge")
    tip = repo.git("rev-parse", "HEAD")
    err = repo.scan("--push", f"refs/heads/develop {tip} refs/heads/develop {base}\n").stderr
    assert f"GitHub token at a.py:2 (commit {tip[:9]})" in err and err.count("GitHub token at") == 1


def test_a_binary_file_added_in_a_merge_is_read_on_push(repo):
    base = repo.git("rev-parse", "HEAD")
    repo.git("checkout", "-qb", "side")
    repo.commit("s.py", "x = 1\n")
    repo.git("checkout", "-q", "develop")
    repo.commit("d.py", "x = 1\n")
    repo.git("merge", "-q", "--no-commit", "side")
    repo.stage(".env", f"K={TOKEN}\n".encode("utf-16"))
    repo.git("commit", "-qm", "merge")
    tip = repo.git("rev-parse", "HEAD")
    if ss._merge_diff() == "--cc":
        pytest.skip("git older than 2.35 does not show it")
    r = repo.scan("--push", f"refs/heads/develop {tip} refs/heads/develop {base}\n", **BLOCK)
    assert r.returncode == 10 and f"GitHub token at .env:1 (commit {tip[:9]})" in r.stderr


def test_an_older_git_still_reads_what_a_merge_adds(repo, monkeypatch):
    """--cc instead of --remerge-diff: the combined diff has one marker column per parent."""
    diff = f"commit {'a' * 40}\n\ndiff --cc a.py\n--- a/a.py\n+++ b/a.py\n@@@ -1,1 -1,1 +1,2 @@@\n- x = 1\n -x = 2\n++x = 3\n++k = '{TOKEN}'\n"
    assert ss.scan_diff(diff.splitlines(keepends=True)) == [ss.Finding("GitHub token", "a.py", 2, "a" * 9)]


def test_a_big_binary_does_not_hold_up_a_commit(repo):
    repo.stage("big.bin", random.Random(1).randbytes(8_000_000))  # noqa: S311 - test data
    began = time.monotonic()
    repo.scan()
    assert time.monotonic() - began < 6  # it took 1.2 s for each megabyte before the first look


def test_every_token_has_the_hint_the_first_look_goes_by():
    for name, (token, _near) in TOKENS.items():
        assert ss._HINT.search(token), name


def test_a_symlink_that_became_a_file_is_read(repo):
    (repo.path / "link").symlink_to("README.md")
    repo.git("add", "link")
    repo.git("commit", "-qm", "link")
    (repo.path / "link").unlink()
    repo.stage("link", f"{TOKEN}\n")
    assert "GitHub token at link:1" in repo.scan().stderr


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-be"])
def test_files_git_calls_binary_are_read(repo, encoding):
    repo.stage(".env", f"A=1\nK={TOKEN}\n".encode(encoding))
    repo.stage("data.bin", b"\x00\x01\n" + TOKEN.encode() + b"\n")
    repo.stage(".gitattributes", "*.lock -diff\n")
    repo.stage("x.lock", f"{TOKEN}\n")
    err = repo.scan().stderr
    assert "at .env:2" in err and "at data.bin:2" in err and "at x.lock:1" in err


@pytest.mark.parametrize("name", ['b"q.py', "tab\there.py", "back\\slash.py"])
def test_a_name_git_quotes_is_reported_as_it_is(repo, name):
    repo.stage("a.py", "x = 1\n")
    repo.stage(name, f"x = 1\n{TOKEN}\n")
    assert f"GitHub token at {name}:2" in repo.scan().stderr


def test_the_place_is_right_when_the_config_adds_context(repo):
    repo.commit("a.py", "".join(f"l{i}\n" for i in range(12)))
    repo.git("config", "diff.interHunkContext", "9")
    repo.stage(
        "a.py", "new\n" + "".join(f"l{i}\n" for i in range(6)) + f"{TOKEN}\n" + "".join(f"l{i}\n" for i in range(6, 12))
    )
    assert "GitHub token at a.py:8" in repo.scan().stderr
    assert "GitHub token at a.py:8" in repo.scan(GIT_DIFF_OPTS="-u3").stderr


def test_the_first_commit_is_read_whatever_the_config_says(tmp_path):
    repo = Repo(tmp_path / "fresh")
    repo.git("checkout", "-q", "--orphan", "new")
    tip = repo.commit("a.py", f"{TOKEN}\n")
    repo.git("config", "log.showRoot", "false")
    assert "GitHub token at a.py:1" in repo.scan("--push", f"refs/heads/new {tip} refs/heads/new {'0' * 40}\n").stderr


def test_a_commit_on_a_private_remote_is_new_to_a_public_one(repo):
    for name in ("private", "public"):
        repo.git("remote", "add", name, f"https://{name}.invalid/r.git")
    repo.git("update-ref", "refs/remotes/public/develop", "HEAD")
    tip = repo.commit("a.py", f"{TOKEN}\n")
    repo.git("update-ref", "refs/remotes/private/develop", tip)
    refs = f"refs/heads/f {tip} refs/heads/f {'0' * 40}\n"
    assert "GitHub token at a.py:1" in repo.scan("--push", refs, remote="public").stderr
    assert repo.scan("--push", refs, remote="private").stderr == ""
    assert (
        "GitHub token at a.py:1" in repo.scan("--push", refs, remote="https://public.invalid/r.git").stderr
    )  # by its URL
    assert repo.scan("--push", refs, remote="https://private.invalid/r.git").stderr == ""
    assert (
        "GitHub token at a.py:1" in repo.scan("--push", refs, remote="../somewhere.git").stderr
    )  # nothing known to be there


def test_a_remote_tip_never_fetched_does_not_hide_anything(repo):
    repo.git("update-ref", "refs/remotes/origin/develop", "HEAD")
    tip = repo.commit("a.py", f"{TOKEN}\n")
    r = repo.scan("--push", f"refs/heads/develop {tip} refs/heads/develop {'ab' * 20}\n", **BLOCK)
    assert r.returncode == 10 and "GitHub token at a.py:1" in r.stderr


def test_a_ref_that_cannot_be_read_is_named_and_the_others_still_count(repo):
    base = repo.git("rev-parse", "HEAD")
    tip = repo.commit("a.py", f"{TOKEN}\n")
    refs = f"refs/heads/gone {'cd' * 20} refs/heads/gone {base}\nrefs/heads/develop {tip} refs/heads/develop {base}\n"
    r = repo.scan("--push", refs)
    assert r.returncode == 3 and "could not read: refs/heads/gone" in r.stderr and "GitHub token at a.py:1" in r.stderr
    assert repo.scan("--push", refs, **BLOCK).returncode == 10


# ── the hooks run it ────────────────────────────────────────────────────────────────────────────────────────────────


def _hooked(
    repo: Repo, hook: str, stdin: str = "", scanner_text: str | None = None, **env: str
) -> subprocess.CompletedProcess:
    scanner = repo.path / "empirica" / "core" / "security" / "secret_scan.py"
    scanner.parent.mkdir(parents=True, exist_ok=True)
    scanner.write_text(scanner_text or SCANNER.read_text())
    run_env = {
        **repo.env,
        "PATH": f"{Path(sys.executable).parent}{os.pathsep}/usr/bin:/bin",
        "EMPIRICA_PRECOMMIT_PYRIGHT": "0",
        "EMPIRICA_PREPUSH_SUITE": "0",
        **env,
    }
    return subprocess.run(
        ["sh", str(ROOT / "scripts" / "git-hooks" / hook), "origin", "url"],
        cwd=repo.path,
        env=run_env,
        input=stdin,
        capture_output=True,
        text=True,
    )


def test_pre_commit_warns_and_lets_the_commit_through_and_refuses_in_block_mode(repo):
    repo.stage("notes.md", f"{TOKEN}\n")
    warned = _hooked(repo, "pre-commit")
    assert warned.returncode == 0 and "GitHub token at notes.md:1" in warned.stderr
    refused = _hooked(repo, "pre-commit", **BLOCK)
    assert refused.returncode == 1 and "secret-scan" in refused.stderr


def test_pre_push_warns_and_refuses_in_block_mode(repo):
    base = repo.git("rev-parse", "HEAD")
    (repo.path / "Makefile").write_text("format-check lint:\n\t@true\n")
    tip = repo.commit("notes.md", f"{TOKEN}\n")
    refs = f"refs/heads/develop {tip} refs/heads/develop {base}\n"
    warned = _hooked(repo, "pre-push", refs)
    assert warned.returncode == 0, warned.stderr
    assert "GitHub token at notes.md:1" in warned.stderr
    refused = _hooked(repo, "pre-push", refs, **BLOCK)
    assert refused.returncode == 1 and "push aborted" in refused.stderr


def test_a_scanner_that_crashes_is_reported_and_stops_nothing(repo):
    """Python exits 1 on a crash; that must not read as a refusal, or one defect here would stop every commit."""
    base = repo.git("rev-parse", "HEAD")
    (repo.path / "Makefile").write_text("format-check lint:\n\t@true\n")
    tip = repo.commit("notes.md", "text\n")
    refs = f"refs/heads/develop {tip} refs/heads/develop {base}\n"
    for hook, stdin in (("pre-commit", ""), ("pre-push", refs)):
        r = _hooked(repo, hook, stdin, scanner_text="raise RuntimeError('broken')\n", **BLOCK)
        assert r.returncode == 0, r.stderr
        assert "secret scan did not finish" in r.stderr


def test_a_checkout_without_the_scanner_says_so(repo):
    """The installed hooks are copies, so an older branch can be checked out under them."""
    base = repo.git("rev-parse", "HEAD")
    (repo.path / "Makefile").write_text("format-check lint:\n\t@true\n")
    refs = f"refs/heads/develop {repo.commit('n.md', 'x')} refs/heads/develop {base}\n"
    env = {**repo.env, "EMPIRICA_PRECOMMIT_PYRIGHT": "0", "EMPIRICA_PREPUSH_SUITE": "0"}
    for hook, stdin in (("pre-commit", ""), ("pre-push", refs)):
        path = str(ROOT / "scripts" / "git-hooks" / hook)
        r = subprocess.run(
            ["sh", path, "origin", "url"], cwd=repo.path, env=env, input=stdin, capture_output=True, text=True
        )
        assert r.returncode == 0 and "has no secret scan" in r.stderr
