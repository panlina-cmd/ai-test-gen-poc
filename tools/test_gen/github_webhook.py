"""GitHub webhook signature verification + event routing.

Used by the FastAPI ``POST /github/webhook`` endpoint to:

  1. Verify the ``X-Hub-Signature-256`` HMAC-SHA256 over the raw body
     using ``GITHUB_WEBHOOK_SECRET`` from env. When the env var isn't
     set we skip verification (intended for local POC use; production
     deployments MUST set it).
  2. Decide whether this delivery should trigger an analysis. We accept:
       - ``pull_request`` events with action ``opened`` / ``synchronize`` /
         ``reopened`` / ``ready_for_review``
       - ``issue_comment`` (created) on a PR whose body contains
         ``@testgen analyze`` or ``@testgen generate``

  3. Return ``(pr_number, repo, trigger)`` for the caller to dispatch.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)


class WebhookError(Exception):
    """Wraps verification / parsing errors so callers can map to HTTP 4xx."""


@dataclass
class Trigger:
    """A decision to run analysis on a specific PR."""

    pr_number: int
    repo: str | None
    reason: str            # "pull_request.opened" / "issue_comment.@testgen analyze" / ...
    requested_action: str  # "analyze" or "generate"


def verify_signature(*, secret: str | None, body: bytes, header: str | None) -> bool:
    """Return True when the X-Hub-Signature-256 header matches.

    Falsey ``secret`` => skip verification (returns True), to support
    local dev / fixtures.
    """
    if not secret:
        log.warning("verify_signature: GITHUB_WEBHOOK_SECRET not set; SKIPPING verification")
        return True
    if not header or not header.startswith("sha256="):
        return False
    expected = header[len("sha256="):].strip()
    mac = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, mac)


def parse_event(*, event_name: str, payload: dict[str, Any]) -> Trigger | None:
    """Convert a webhook delivery into a trigger, or None to ignore.

    Supported events:
      - pull_request : action in {opened, synchronize, reopened, ready_for_review}
      - issue_comment : action == created, body contains @testgen analyze/generate
    """
    if event_name == "ping":
        return None

    if event_name == "pull_request":
        action = payload.get("action")
        if action not in {"opened", "synchronize", "reopened", "ready_for_review"}:
            return None
        pr = payload.get("pull_request") or {}
        repo = (payload.get("repository") or {}).get("full_name")
        if not pr.get("number"):
            return None
        return Trigger(
            pr_number=int(pr["number"]),
            repo=repo,
            reason=f"pull_request.{action}",
            requested_action="analyze",
        )

    if event_name == "issue_comment":
        if payload.get("action") != "created":
            return None
        issue = payload.get("issue") or {}
        if "pull_request" not in issue:
            # We only care about PR comments; plain-issue comments noop.
            return None
        body = (payload.get("comment") or {}).get("body", "") or ""
        body_lc = body.lower()
        if "@testgen generate" in body_lc:
            action = "generate"
        elif "@testgen analyze" in body_lc:
            action = "analyze"
        else:
            return None
        repo = (payload.get("repository") or {}).get("full_name")
        if not issue.get("number"):
            return None
        return Trigger(
            pr_number=int(issue["number"]),
            repo=repo,
            reason=f"issue_comment.@testgen {action}",
            requested_action=action,
        )

    return None


def parse_body(raw: bytes) -> dict[str, Any]:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebhookError(f"bad webhook payload: {exc}") from exc


def get_secret() -> str | None:
    return os.environ.get("GITHUB_WEBHOOK_SECRET")


__all__ = [
    "verify_signature", "parse_event", "parse_body",
    "get_secret", "Trigger", "WebhookError",
]
