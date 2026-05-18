"""Tests for the new PR-driven REST routes and GitHub webhook handler."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tools.test_gen import github_client, github_webhook, service


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("POC_FAKE_GITHUB", "1")
    monkeypatch.setenv("POC_FAKE_LLM", "1")
    monkeypatch.setenv("POC_USE_FIXTURE_PRD", "1")
    monkeypatch.setenv("POC_FAKE_LARK_IM", "1")
    github_client.reset_for_tests()
    app = service.create_app(db_path=tmp_path / "state.db")
    with TestClient(app) as c:
        yield c
    github_client.reset_for_tests()


@pytest.fixture
def seeded_pr() -> int:
    gh = github_client.get_client()
    gh.seed_pr(
        pr_number=4242,
        title="WIP Refactor",
        body="No PRD link",
        branch="feat/wip",
        changed_files=[{
            "filename": "README.md", "status": "modified", "patch": ""
        }],
    )
    return 4242


# ─────────────────────── POST /v1/pr/analyze ───────────────────────


class TestAnalyzePrEndpoint:
    def test_returns_report_markdown_and_analysis(self, client, seeded_pr):
        r = client.post("/v1/pr/analyze", json={"pr_number": seeded_pr})
        assert r.status_code == 200
        data = r.json()
        assert data["pr_number"] == seeded_pr
        assert "analysis" in data
        assert "report_markdown" in data
        assert "<!-- ai-test-gen:pr-report -->" in data["report_markdown"]

    def test_post_comment_creates_sticky_comment(self, client, seeded_pr):
        r = client.post("/v1/pr/analyze", json={
            "pr_number": seeded_pr, "post_comment": True,
        })
        assert r.status_code == 200
        data = r.json()
        assert data["comment"] is not None
        assert data["comment"]["created"] is True
        # A re-run upserts (does not create a second comment).
        r2 = client.post("/v1/pr/analyze", json={
            "pr_number": seeded_pr, "post_comment": True,
        })
        assert r2.json()["comment"]["created"] is False

    def test_unknown_pr_records_error_in_analysis(self, client):
        r = client.post("/v1/pr/analyze", json={"pr_number": 999999})
        assert r.status_code == 200
        data = r.json()
        assert any("get_pr failed" in e for e in data["analysis"]["errors"])


# ─────────────────────── POST /github/webhook ───────────────────────


def _sign(secret: str, body: bytes) -> str:
    mac = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


class TestGithubWebhook:
    SECRET = "test-secret-123"

    def test_rejects_bad_signature(self, client, monkeypatch):
        monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", self.SECRET)
        body = json.dumps({"zen": "..."}).encode()
        r = client.post(
            "/github/webhook",
            content=body,
            headers={
                "X-GitHub-Event": "ping",
                "X-Hub-Signature-256": "sha256=deadbeef",
            },
        )
        assert r.status_code == 401

    def test_accepts_ping_but_ignores(self, client, monkeypatch):
        monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", self.SECRET)
        body = json.dumps({"zen": "ok"}).encode()
        r = client.post(
            "/github/webhook",
            content=body,
            headers={
                "X-GitHub-Event": "ping",
                "X-Hub-Signature-256": _sign(self.SECRET, body),
            },
        )
        assert r.status_code == 200
        assert r.json()["accepted"] is False

    def test_pull_request_opened_triggers_analyze(
        self, client, monkeypatch, seeded_pr,
    ):
        monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", self.SECRET)
        body = json.dumps({
            "action": "opened",
            "pull_request": {"number": seeded_pr},
            "repository": {"full_name": "traveloka/fpr-fprtckt"},
        }).encode()
        r = client.post(
            "/github/webhook",
            content=body,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": _sign(self.SECRET, body),
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert data["accepted"] is True
        assert data["pr_number"] == seeded_pr
        assert data["reason"] == "pull_request.opened"
        assert data["requested_action"] == "analyze"

    def test_issue_comment_with_at_testgen_generate(
        self, client, monkeypatch, seeded_pr,
    ):
        monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", self.SECRET)
        body = json.dumps({
            "action": "created",
            "issue": {"number": seeded_pr, "pull_request": {}},
            "comment": {"body": "please @testgen generate the tests"},
            "repository": {"full_name": "traveloka/fpr-fprtckt"},
        }).encode()
        r = client.post(
            "/github/webhook",
            content=body,
            headers={
                "X-GitHub-Event": "issue_comment",
                "X-Hub-Signature-256": _sign(self.SECRET, body),
            },
        )
        assert r.status_code == 200
        assert r.json()["requested_action"] == "generate"

    def test_skips_when_no_secret_configured(self, client, monkeypatch, seeded_pr):
        monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
        body = json.dumps({
            "action": "opened",
            "pull_request": {"number": seeded_pr},
        }).encode()
        r = client.post(
            "/github/webhook",
            content=body,
            headers={"X-GitHub-Event": "pull_request"},  # no signature
        )
        # Without a secret configured we accept everything (POC mode).
        assert r.status_code == 200
        assert r.json()["accepted"] is True


# ─────────────────────── unit tests for github_webhook helpers ───────────────────────


class TestVerifySignature:
    def test_valid_signature(self):
        body = b"hello"
        sig = _sign("k", body)
        assert github_webhook.verify_signature(secret="k", body=body, header=sig) is True

    def test_invalid_signature(self):
        assert github_webhook.verify_signature(
            secret="k", body=b"hi", header="sha256=00",
        ) is False

    def test_missing_secret_skips_verification(self):
        assert github_webhook.verify_signature(
            secret=None, body=b"x", header=None,
        ) is True

    def test_missing_header(self):
        assert github_webhook.verify_signature(
            secret="k", body=b"x", header=None,
        ) is False


class TestParseEvent:
    def test_ignored_action(self):
        out = github_webhook.parse_event(
            event_name="pull_request",
            payload={"action": "labeled", "pull_request": {"number": 1}},
        )
        assert out is None

    def test_issue_comment_no_pr_metadata_ignored(self):
        out = github_webhook.parse_event(
            event_name="issue_comment",
            payload={
                "action": "created",
                "issue": {"number": 1},  # no pull_request marker
                "comment": {"body": "@testgen analyze"},
            },
        )
        assert out is None
