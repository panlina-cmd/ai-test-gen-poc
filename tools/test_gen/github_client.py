"""GitHub client.

Real mode: thin wrapper over PyGithub. Reads GITHUB_TOKEN from env and
talks to api.github.com (or GITHUB_API_URL for GH-Enterprise).

Mock mode (POC_FAKE_GITHUB=1): returns plausible {pr_url, branch,
commit_sha} dictionaries without ever opening a network socket. The
mock state lives in-process so a single test can simulate the full
create → push → finalize lifecycle without a real repo.

The shape of every method is intentionally narrow — just what the
service.py + refine_engine.py call sites need. We deliberately do NOT
expose PyGithub objects to callers.
"""
from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional


class GithubClientError(RuntimeError):
    """Raised on GitHub API failures (4xx, 5xx, transport)."""


@dataclass
class FakePR:
    """In-memory PR record used by the mock client."""

    number: int
    branch: str
    title: str
    body: str
    files: list[dict[str, str]] = field(default_factory=list)
    is_draft: bool = True
    commits: list[dict[str, str]] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)


# ─────────────────────────── mock backend ────────────────────────────────


class _MockBackend:
    def __init__(self) -> None:
        self.repo_name = os.environ.get("POC_FAKE_REPO", "traveloka/fpr-fprtckt")
        self._counter = 8000
        self._prs: dict[int, FakePR] = {}

    def _next_pr_number(self) -> int:
        self._counter += 1
        return self._counter

    def _fake_sha(self, *parts: str) -> str:
        digest = hashlib.sha1("|".join(parts).encode()).hexdigest()
        return digest[:40]

    def create_draft_pr(
        self,
        *,
        branch: str,
        title: str,
        body: str,
        files: list[dict[str, str]],
        base: Optional[str] = None,
    ) -> dict[str, Any]:
        pr = FakePR(
            number=self._next_pr_number(),
            branch=branch,
            title=title,
            body=body,
            files=list(files),
            is_draft=True,
        )
        sha = self._fake_sha(branch, title, str(time.time()))
        pr.commits.append({
            "sha": sha,
            "message": f"[AI Tests] {title}",
            "files": [f["path"] for f in files],
        })
        self._prs[pr.number] = pr
        return {
            "pr_number": pr.number,
            "pr_url": f"https://github.com/{self.repo_name}/pull/{pr.number}",
            "branch": branch,
            "base": base,
            "commit_sha": sha,
            "files_count": len(files),
            "is_draft": True,
            "diff_url": f"https://github.com/{self.repo_name}/pull/{pr.number}.diff",
        }

    def push_files_to_branch(
        self, *, pr_number: int, files: list[dict[str, str]], message: str
    ) -> dict[str, Any]:
        pr = self._prs.get(pr_number)
        if pr is None:
            raise GithubClientError(f"unknown PR #{pr_number}")
        pr.files = list(files)
        sha = self._fake_sha(str(pr_number), message, str(time.time()))
        pr.commits.append({
            "sha": sha,
            "message": message,
            "files": [f["path"] for f in files],
        })
        return {
            "pr_number": pr_number,
            "commit_sha": sha,
            "files_count": len(files),
            "diff_url": f"https://github.com/{self.repo_name}/pull/{pr_number}/files",
        }

    def convert_to_ready(self, *, pr_number: int) -> dict[str, Any]:
        pr = self._prs.get(pr_number)
        if pr is None:
            raise GithubClientError(f"unknown PR #{pr_number}")
        pr.is_draft = False
        return {
            "pr_number": pr_number,
            "pr_url": f"https://github.com/{self.repo_name}/pull/{pr_number}",
            "is_draft": False,
        }

    def add_pr_comment(self, *, pr_number: int, body: str) -> dict[str, Any]:
        pr = self._prs.get(pr_number)
        if pr is None:
            raise GithubClientError(f"unknown PR #{pr_number}")
        pr.comments.append(body)
        return {"pr_number": pr_number, "comment_index": len(pr.comments) - 1}


# ─────────────────────────── real backend ────────────────────────────────


class _RealBackend:
    def __init__(self) -> None:
        token = os.environ.get("GITHUB_TOKEN")
        if not token:
            raise GithubClientError("GITHUB_TOKEN must be set (or POC_FAKE_GITHUB=1)")
        self.repo_name = os.environ.get(
            "POC_GITHUB_REPO", "traveloka/fpr-fprtckt"
        )
        api_url = os.environ.get("GITHUB_API_URL")
        try:
            from github import Github
        except ImportError as exc:
            raise GithubClientError("PyGithub not installed") from exc
        kwargs: dict[str, Any] = {}
        if api_url:
            kwargs["base_url"] = api_url
        self._gh = Github(token, **kwargs)
        try:
            self._repo = self._gh.get_repo(self.repo_name)
        except Exception as exc:
            raise GithubClientError(f"could not reach repo {self.repo_name}: {exc}") from exc

    def _commit_files(
        self, branch: str, files: list[dict[str, str]], message: str, base: Optional[str] = None
    ) -> str:
        """Create or update files on `branch`, returning the new HEAD SHA.

        Uses the 'create new commit from a list of blobs/tree' flow so
        we send one commit per call regardless of file count.
        """
        from github.GithubException import GithubException

        try:
            base_ref = self._repo.get_git_ref(f"heads/{branch}")
            parent_sha = base_ref.object.sha
        except GithubException:
            # branch doesn't exist; fork from `base` (default main)
            base = base or self._repo.default_branch
            parent_sha = self._repo.get_git_ref(f"heads/{base}").object.sha
            self._repo.create_git_ref(ref=f"refs/heads/{branch}", sha=parent_sha)
            base_ref = self._repo.get_git_ref(f"heads/{branch}")

        parent_commit = self._repo.get_git_commit(parent_sha)
        base_tree = parent_commit.tree

        from github.InputGitTreeElement import InputGitTreeElement

        tree_elements = [
            InputGitTreeElement(path=f["path"], mode="100644", type="blob", content=f["content"])
            for f in files
        ]
        new_tree = self._repo.create_git_tree(tree_elements, base_tree=base_tree)
        new_commit = self._repo.create_git_commit(
            message=message, tree=new_tree, parents=[parent_commit]
        )
        base_ref.edit(sha=new_commit.sha)
        return new_commit.sha

    def create_draft_pr(
        self,
        *,
        branch: str,
        title: str,
        body: str,
        files: list[dict[str, str]],
        base: Optional[str] = None,
    ) -> dict[str, Any]:
        effective_base = base or self._repo.default_branch
        commit_sha = self._commit_files(branch, files, f"[AI Tests] {title}", base=effective_base)
        try:
            pr = self._repo.create_pull(
                title=title, body=body, head=branch, base=effective_base, draft=True
            )
        except Exception as exc:
            raise GithubClientError(f"create_pull failed: {exc}") from exc
        return {
            "pr_number": pr.number,
            "pr_url": pr.html_url,
            "branch": branch,
            "base": effective_base,
            "commit_sha": commit_sha,
            "files_count": len(files),
            "is_draft": True,
            "diff_url": f"{pr.html_url}.diff",
        }

    def push_files_to_branch(
        self, *, pr_number: int, files: list[dict[str, str]], message: str
    ) -> dict[str, Any]:
        pr = self._repo.get_pull(pr_number)
        commit_sha = self._commit_files(pr.head.ref, files, message)
        return {
            "pr_number": pr_number,
            "commit_sha": commit_sha,
            "files_count": len(files),
            "diff_url": f"{pr.html_url}/files",
        }

    def convert_to_ready(self, *, pr_number: int) -> dict[str, Any]:
        pr = self._repo.get_pull(pr_number)
        try:
            pr.mark_ready_for_review()
        except Exception as exc:
            raise GithubClientError(f"mark_ready_for_review failed: {exc}") from exc
        return {"pr_number": pr_number, "pr_url": pr.html_url, "is_draft": False}

    def add_pr_comment(self, *, pr_number: int, body: str) -> dict[str, Any]:
        pr = self._repo.get_issue(pr_number)
        comment = pr.create_comment(body)
        return {"pr_number": pr_number, "comment_id": comment.id}


# ─────────────────────────── public facade ────────────────────────────────


_singleton: Optional[Any] = None


def is_mock_mode() -> bool:
    return os.environ.get("POC_FAKE_GITHUB") == "1"


def get_client() -> Any:
    global _singleton
    if _singleton is None:
        _singleton = _MockBackend() if is_mock_mode() else _RealBackend()
    return _singleton


def reset_for_tests() -> None:
    global _singleton
    _singleton = None


__all__ = ["get_client", "reset_for_tests", "is_mock_mode", "GithubClientError"]
