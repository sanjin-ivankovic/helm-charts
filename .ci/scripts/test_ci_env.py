"""Tests for ci_env module.

ci_env is a pure-function module — each helper reads one or more env
vars and returns a string. Tests use monkeypatch.setenv / delenv to
simulate GitLab CI vs no-CI contexts.
"""

from __future__ import annotations

import pytest

import ci_env


# Names this module touches, in the order the functions try them.
_ALL_VARS = [
    "CI_COMMIT_BRANCH",
    "CI_COMMIT_REF_NAME",
    "CI_COMMIT_SHA",
    "CI_COMMIT_SHORT_SHA",
    "CI_COMMIT_BEFORE_SHA",
    "CI_MERGE_REQUEST_TARGET_BRANCH_NAME",
]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch):
    """Clear every CI_* var before each test so we start blank."""
    for name in _ALL_VARS:
        monkeypatch.delenv(name, raising=False)
    yield


class TestCommitBranch:
    def test_empty_when_unset(self):
        assert ci_env.commit_branch() == ""

    def test_returns_value_when_set(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("CI_COMMIT_BRANCH", "feat/foo")
        assert ci_env.commit_branch() == "feat/foo"


class TestCommitRefName:
    def test_unknown_when_unset(self):
        assert ci_env.commit_ref_name() == "unknown"

    def test_returns_gitlab_name(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("CI_COMMIT_REF_NAME", "main")
        assert ci_env.commit_ref_name() == "main"


class TestCommitSha:
    def test_empty_when_unset(self):
        assert ci_env.commit_sha() == ""

    def test_returns_value(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("CI_COMMIT_SHA", "deadbeef" * 5)
        assert ci_env.commit_sha() == "deadbeef" * 5


class TestCommitShortSha:
    def test_unknown_when_neither_var_set(self):
        assert ci_env.commit_short_sha() == "unknown"

    def test_uses_short_sha_when_set(self, monkeypatch: pytest.MonkeyPatch):
        # GitLab CI exposes CI_COMMIT_SHORT_SHA directly (8 chars).
        monkeypatch.setenv("CI_COMMIT_SHORT_SHA", "1234abcd")
        # Also set the long SHA — short should win regardless.
        monkeypatch.setenv("CI_COMMIT_SHA", "deadbeef" * 5)
        assert ci_env.commit_short_sha() == "1234abcd"

    def test_derives_from_full_sha_when_short_unset(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        # When only the full SHA is set, slice the first 8 chars.
        monkeypatch.setenv("CI_COMMIT_SHA", "1234abcdEXTRA")
        assert ci_env.commit_short_sha() == "1234abcd"

    def test_truncates_correctly_at_8_chars(
        self, monkeypatch: pytest.MonkeyPatch
    ):
        # Verify exact slicing — 8 chars, not 7 or 9.
        sha = "0123456789abcdef" * 2  # 32-char hex
        monkeypatch.setenv("CI_COMMIT_SHA", sha)
        result = ci_env.commit_short_sha()
        assert len(result) == 8
        assert result == "01234567"


class TestCommitBeforeSha:
    def test_empty_when_unset(self):
        assert ci_env.commit_before_sha() == ""

    def test_returns_gitlab_value(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("CI_COMMIT_BEFORE_SHA", "gitlab-sha")
        assert ci_env.commit_before_sha() == "gitlab-sha"


class TestMergeRequestTargetBranch:
    def test_defaults_to_main(self):
        assert ci_env.merge_request_target_branch() == "main"

    def test_returns_gitlab_value(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("CI_MERGE_REQUEST_TARGET_BRANCH_NAME", "develop")
        assert ci_env.merge_request_target_branch() == "develop"
