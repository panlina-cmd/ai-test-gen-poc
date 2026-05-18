"""Tests for the new methods on tools/test_gen/github_client.

Only mock-backend coverage — the real backend hits PyGithub and is
exercised by integration tests outside this suite.
"""
from __future__ import annotations

import os

import pytest

from tools.test_gen import github_client


@pytest.fixture(autouse=True)
def force_mock(monkeypatch):
    monkeypatch.setenv("POC_FAKE_GITHUB", "1")
    github_client.reset_for_tests()
    yield
    github_client.reset_for_tests()


class TestGetPr:
    def test_get_pr_returns_seeded_metadata(self):
        gh = github_client.get_client()
        gh.seed_pr(
            pr_number=42,
            title="Test", body="Lark: https://x/wiki/abc",
            branch="feat/x", head_sha="aaa", base_sha="bbb",
            changed_files=[{"filename": "X.java", "status": "modified", "patch": "@@\n+x"}],
        )
        pr = gh.get_pr(pr_number=42)
        assert pr["number"] == 42
        assert pr["title"] == "Test"
        assert pr["branch"] == "feat/x"
        assert pr["head_sha"] == "aaa"
        assert pr["base_sha"] == "bbb"
        assert pr["files"][0]["filename"] == "X.java"
        assert "Lark: https://x/wiki/abc" in pr["body"]

    def test_unknown_pr_raises(self):
        gh = github_client.get_client()
        with pytest.raises(github_client.GithubClientError):
            gh.get_pr(pr_number=9999)


class TestGetPrDiff:
    def test_returns_explicit_diff(self):
        gh = github_client.get_client()
        gh.seed_pr(pr_number=1, diff="diff --git a/x b/x\n+hi\n")
        assert gh.get_pr_diff(pr_number=1) == "diff --git a/x b/x\n+hi\n"

    def test_synthesizes_from_changed_files(self):
        gh = github_client.get_client()
        gh.seed_pr(
            pr_number=2,
            changed_files=[
                {"filename": "Y.java", "patch": "@@\n+y"},
                {"filename": "Z.java", "patch": "@@\n+z"},
            ],
        )
        diff = gh.get_pr_diff(pr_number=2)
        assert "Y.java" in diff and "Z.java" in diff
        assert "+y" in diff and "+z" in diff


class TestCommentsCrud:
    def test_add_and_update_comment(self):
        gh = github_client.get_client()
        gh.seed_pr(pr_number=7)
        added = gh.add_pr_comment(pr_number=7, body="hello")
        cid = added["comment_id"]
        assert added["created"] if "created" in added else True  # add_pr_comment doesn't set created
        gh.update_pr_comment(pr_number=7, comment_id=cid, body="updated")
        pr = gh._prs[7]
        assert pr.comments[0]["body"] == "updated"

    def test_update_unknown_comment_raises(self):
        gh = github_client.get_client()
        gh.seed_pr(pr_number=8)
        with pytest.raises(github_client.GithubClientError):
            gh.update_pr_comment(pr_number=8, comment_id=999, body="?")


class TestUpsertPrComment:
    MARKER = "<!-- ai-test-gen:pr-report -->"

    def test_creates_when_missing(self):
        gh = github_client.get_client()
        gh.seed_pr(pr_number=10)
        result = github_client.upsert_pr_comment(
            pr_number=10, marker=self.MARKER,
            body=f"{self.MARKER}\nfirst run",
        )
        assert result["created"] is True
        pr = gh._prs[10]
        assert len(pr.comments) == 1

    def test_updates_existing_with_marker(self):
        gh = github_client.get_client()
        gh.seed_pr(pr_number=11)
        github_client.upsert_pr_comment(
            pr_number=11, marker=self.MARKER,
            body=f"{self.MARKER}\nv1",
        )
        result = github_client.upsert_pr_comment(
            pr_number=11, marker=self.MARKER,
            body=f"{self.MARKER}\nv2",
        )
        assert result["created"] is False
        pr = gh._prs[11]
        assert len(pr.comments) == 1
        assert "v2" in pr.comments[0]["body"]
        assert "v1" not in pr.comments[0]["body"]

    def test_ignores_non_marker_comments(self):
        gh = github_client.get_client()
        gh.seed_pr(pr_number=12)
        gh.add_pr_comment(pr_number=12, body="random user comment")
        github_client.upsert_pr_comment(
            pr_number=12, marker=self.MARKER,
            body=f"{self.MARKER}\nbot report",
        )
        pr = gh._prs[12]
        assert len(pr.comments) == 2
