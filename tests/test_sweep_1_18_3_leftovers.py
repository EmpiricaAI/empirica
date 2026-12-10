"""1.18.3: leftovers from the 1.18.2 sweep, each with its near miss."""

from __future__ import annotations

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
    "Log in to Discord", "Login to your account", "Log in or sign up | Facebook", "Sign-in options | Microsoft", "» Sign in",
    "Login", "Single sign-on", "Sign In | Notion", "Login – WordPress.com", "Log In ‹ My Blog — WordPress",
    "Sign in to continue to Gmail", "Sign in or create an account", "LOG IN TO DISCORD",
]  # fmt: skip
NOT_SIGN_IN = [
    "Sign in with Apple", "Login Page Design", "Login.gov", "Auto-Login | Windows docs", "Re-login: troubleshooting",
    "How to sign in to Gmail", "Logins and passwords: a history", "Login to Office 365 fails | Microsoft Learn",
    "Sign in to Outlook not working - Microsoft Community", "Log in to your router: step by step",
    "Login to WordPress: 5 ways (guide) - Kinsta", "Sign up | X", "Logout", "Signing in to Azure: a guide",
    "Login | Settings | Help center article",
]  # fmt: skip


def test_sign_in_titles_and_their_near_misses():
    from empirica.core.web_snapshot import _is_sign_in_title

    assert [t for t in SIGN_IN if not _is_sign_in_title(t)] == []
    assert [t for t in NOT_SIGN_IN if _is_sign_in_title(t)] == []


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
