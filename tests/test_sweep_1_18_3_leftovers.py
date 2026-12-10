"""1.18.3: leftovers from the 1.18.2 sweep, each with its near miss."""

from __future__ import annotations

import re

import pytest

from empirica.core import practice_pointer as pp
from empirica.core import source_prompt as sp
from empirica.core import web_snapshot as wsn


def test_folder_names_count_below_the_repository_only(tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "gettempdir", lambda: "/nonexistent-temp")  # the test's own folder is not scratch
    repo = tmp_path / "code" / "hooks" / "practice"
    (repo / ".git").mkdir(parents=True)
    (repo / "campaigns").mkdir()
    assert sp.is_deliverable_document(str(repo / "campaigns" / "brief.md"))  # 'hooks' is above the repository
    (repo / "hooks").mkdir()
    assert not sp.is_deliverable_document(str(repo / "hooks" / "pre-commit.md"))  # inside it: tooling
    assert not sp.is_deliverable_document(str(repo / "tests" / "fixture.md"))


def test_schemes_are_case_insensitive():
    assert pp.parse("Practice://owner/abc12345") == ("owner", "abc12345")
    assert pp.parse("PRACTICE://owner/abc12345") == ("owner", "abc12345")
    assert pp.parse("practices://owner/abc") is None


@pytest.mark.parametrize("title,wall", [
    ("Sign in - Google Accounts", True), ("GitHub: Sign in", True), ("LinkedIn Login, Sign in | LinkedIn", True),
    ("Log in | Notion", True), ("Login.gov", False), ("Login Page Design Patterns", False),
    ("Sign in with Apple - Apple Developer", False), ("How to sign in to your account", False),
])  # fmt: skip
def test_sign_in_titles(title, wall):
    same = "https://x.example.com/page"
    assert wsn._signed_in_wall(same, same, title) is wall


SIGN_IN = [
    "Sign in - Google Accounts", "GitHub: Sign in", "Sign in to GitHub · GitHub", "Sign in to your account",
    "Sign in to your Microsoft account", "Log in to your PayPal account", "Sign in to iCloud - Apple", "Log in to npm",
    "Log in to X / X", "Login • Instagram", "Sign In - Bank of America", "Log In - The New York Times",
    "Sign In | Internal Revenue Service", "Sign in to the AWS Management Console", "Log in to my account | Vodafone UK",
    "Log in or sign up | Facebook", "Sign-in options | Microsoft", "» Sign in", "reddit.com: Log in",
    "Facebook – log in or sign up", "Log In ‹ My Blog — WordPress", "Sign in to continue to Gmail",
]  # fmt: skip
NOT_SIGN_IN = [
    "Sign in with Apple", "Login Page Design", "Login.gov", "Auto-Login | Windows docs", "Re-login: troubleshooting",
    "How to sign in to Gmail", "Logins and passwords: a history", "Signing in to Azure: a guide", "Sign up | X", "Logout",
    "Login Issues | Help Center",
]  # fmt: skip
# 1.18.2's rule. The matcher must catch every title it caught: two narrower rules each lost real sign-in pages (third pass).
_V1_18_2 = re.compile(r"^\W*(?:sign[ -]?in|log[ -]?in|single sign-on)\b(?!\s+with\b)", re.IGNORECASE)


def test_sign_in_titles_and_their_near_misses():
    from empirica.core.web_snapshot import _is_sign_in_title

    assert [t for t in SIGN_IN if not _is_sign_in_title(t)] == []
    assert [t for t in NOT_SIGN_IN if _is_sign_in_title(t)] == []


def test_never_misses_a_sign_in_title_1_18_2_caught():
    from empirica.core.web_snapshot import _is_sign_in_title

    caught_before = [t for t in SIGN_IN if _V1_18_2.search(t)]
    assert caught_before and all(_is_sign_in_title(t) for t in caught_before)


def test_a_git_fixture_inside_the_practice_is_not_its_root(tmp_path):
    from empirica.core.source_prompt import _parts_below_repo

    practice = tmp_path / "proj"
    (practice / ".empirica").mkdir(parents=True)
    (practice / ".empirica" / "project.yaml").write_text("name: proj\n")
    (practice / ".git").mkdir()
    fixture = practice / "tests" / "fixtures" / "sample"
    (fixture / ".git").mkdir(parents=True)
    assert _parts_below_repo(fixture / "README.md") == ("tests", "fixtures", "sample")
    sub = practice / "skills" / "vendored"
    sub.mkdir(parents=True)
    (sub / ".git").write_text("gitdir: ../../.git/modules/vendored\n")  # a submodule's .git file
    assert _parts_below_repo(sub / "README.md") == ("skills", "vendored")


def test_the_global_data_folder_in_home_is_not_a_practice_root(tmp_path):
    """~/.empirica exists on every seat; a repository under ~/code/hooks/ must still measure from its own root."""
    from empirica.core.source_prompt import _parts_below_repo

    home = tmp_path / "home"
    (home / ".empirica").mkdir(parents=True)  # the global data folder, no project.yaml
    repo = home / "code" / "hooks" / "repo"
    (repo / ".git").mkdir(parents=True)
    assert _parts_below_repo(repo / "docs" / "report.md") == ("docs",)
