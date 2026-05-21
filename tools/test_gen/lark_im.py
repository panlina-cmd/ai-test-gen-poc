"""Lark IM API client.

Used by ``lark_bot`` to deliver replies back into the chat thread that
@-mentioned us. We deliberately keep this surface narrow:

    LarkIMClient.send_text(receive_id, text, *, receive_id_type, reply_to_message_id)
    LarkIMClient.send_card(receive_id, card_json, ...)

There are two backends:

- Real backend — talks to ``https://open.larksuite.com/open-apis``,
  acquires a tenant access token from ``LARK_APP_ID`` + ``LARK_APP_SECRET``,
  and POSTs to ``im/v1/messages?receive_id_type=...``. When
  ``reply_to_message_id`` is set, posts to ``im/v1/messages/{id}/reply``
  so the message lands as a thread reply rather than a fresh top-level
  post.

- Mock backend (``POC_FAKE_LARK_IM=1``) — appends each send as one JSON
  line to ``tests/_lark_outbox.jsonl`` and returns a stub
  ``{"message_id": "om_mock_<n>"}``. The test suite asserts on this file.

Tokens are cached for ~1.5h (well under Lark's 2h TTL) to avoid bursting
the auth endpoint on every reply.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTBOX_PATH = PROJECT_ROOT / "tests" / "_lark_outbox.jsonl"
LARK_BASE = os.environ.get("LARK_API_BASE", "https://open.larksuite.com/open-apis")

_TOKEN_TTL_SECONDS = 90 * 60  # tenant tokens live ~2h; refresh every 1.5h


class LarkIMError(RuntimeError):
    """Raised when the Lark IM API rejects a request."""


# ─────────────────────────── public client ────────────────────────────────


class LarkIMClient:
    """Thin facade over the two backends.

    The bot dispatcher always goes through this class; selection of
    real vs mock happens at construction time.
    """

    def __init__(
        self,
        app_id: Optional[str] = None,
        app_secret: Optional[str] = None,
        *,
        outbox_path: Optional[Path] = None,
    ):
        self.app_id = app_id or os.environ.get("LARK_APP_ID", "")
        self.app_secret = app_secret or os.environ.get("LARK_APP_SECRET", "")
        self.outbox_path = Path(outbox_path) if outbox_path else DEFAULT_OUTBOX_PATH
        self._mock = is_mock_mode()
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0
        self._lock = threading.Lock()
        self._mock_counter = 0

    # ── public API ───────────────────────────────────────────────────────

    def send_text(
        self,
        receive_id: str,
        text: str,
        *,
        receive_id_type: str = "chat_id",
        reply_to_message_id: Optional[str] = None,
        root_id: Optional[str] = None,
    ) -> dict[str, Any]:
        content = json.dumps({"text": text}, ensure_ascii=False)
        return self._send("text", receive_id, content,
                          receive_id_type=receive_id_type,
                          reply_to_message_id=reply_to_message_id,
                          root_id=root_id)

    def send_card(
        self,
        receive_id: str,
        card_json: dict[str, Any],
        *,
        receive_id_type: str = "chat_id",
        reply_to_message_id: Optional[str] = None,
    ) -> dict[str, Any]:
        content = json.dumps(card_json, ensure_ascii=False)
        return self._send("interactive", receive_id, content,
                          receive_id_type=receive_id_type,
                          reply_to_message_id=reply_to_message_id)

    # ── internals ────────────────────────────────────────────────────────

    def _send(
        self,
        msg_type: str,
        receive_id: str,
        content: str,
        *,
        receive_id_type: str,
        reply_to_message_id: Optional[str],
        root_id: Optional[str] = None,
    ) -> dict[str, Any]:
        if self._mock:
            return self._send_mock(msg_type, receive_id, content,
                                   receive_id_type=receive_id_type,
                                   reply_to_message_id=reply_to_message_id,
                                   root_id=root_id)
        return self._send_real(msg_type, receive_id, content,
                               receive_id_type=receive_id_type,
                               reply_to_message_id=reply_to_message_id,
                               root_id=root_id)

    def _send_mock(
        self,
        msg_type: str,
        receive_id: str,
        content: str,
        *,
        receive_id_type: str,
        reply_to_message_id: Optional[str],
        root_id: Optional[str] = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._mock_counter += 1
            counter = self._mock_counter
        record = {
            "ts": time.time(),
            "msg_type": msg_type,
            "receive_id": receive_id,
            "receive_id_type": receive_id_type,
            "reply_to_message_id": reply_to_message_id,
            "root_id": root_id,
            "content": content,
        }
        # Materialise the parsed text so test assertions don't have to
        # double-decode the JSON-in-JSON envelope.
        try:
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                if "text" in parsed:
                    record["text"] = parsed["text"]
                elif "elements" in parsed:
                    # Interactive card: concatenate markdown content from elements
                    parts = []
                    for el in parsed.get("elements", []):
                        if el.get("tag") == "markdown" and "content" in el:
                            parts.append(el["content"])
                    if parts:
                        record["text"] = "\n".join(parts)
        except (json.JSONDecodeError, TypeError):
            pass

        self.outbox_path.parent.mkdir(parents=True, exist_ok=True)
        with self.outbox_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return {"message_id": f"om_mock_{counter}", "mock": True}

    def _send_real(
        self,
        msg_type: str,
        receive_id: str,
        content: str,
        *,
        receive_id_type: str,
        reply_to_message_id: Optional[str],
        root_id: Optional[str] = None,
    ) -> dict[str, Any]:
        import httpx

        token = self._tenant_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        }
        payload = {
            "msg_type": msg_type,
            "content": content,
        }
        if root_id:
            # Send as a thread reply (appears inside thread, not in main chat)
            payload["receive_id"] = receive_id
            payload["root_id"] = root_id
            url = f"{LARK_BASE}/im/v1/messages?receive_id_type={receive_id_type}"
        elif reply_to_message_id:
            url = f"{LARK_BASE}/im/v1/messages/{reply_to_message_id}/reply"
        else:
            payload["receive_id"] = receive_id
            url = f"{LARK_BASE}/im/v1/messages?receive_id_type={receive_id_type}"

        try:
            r = httpx.post(url, headers=headers, json=payload, timeout=10.0)
        except httpx.HTTPError as exc:
            raise LarkIMError(f"transport error talking to Lark IM: {exc}") from exc

        if r.status_code != 200:
            raise LarkIMError(f"Lark IM HTTP {r.status_code}: {r.text}")
        data = r.json()
        if data.get("code") != 0:
            raise LarkIMError(f"Lark IM error: {data}")
        return data.get("data", {})

    def _tenant_token(self) -> str:
        with self._lock:
            now = time.time()
            if self._token and now < self._token_expires_at:
                return self._token
            token = self._fetch_tenant_token()
            self._token = token
            self._token_expires_at = now + _TOKEN_TTL_SECONDS
            return token

    def _fetch_tenant_token(self) -> str:
        import httpx

        if not (self.app_id and self.app_secret):
            raise LarkIMError(
                "LARK_APP_ID + LARK_APP_SECRET must be set (or POC_FAKE_LARK_IM=1)"
            )
        try:
            r = httpx.post(
                f"{LARK_BASE}/auth/v3/tenant_access_token/internal",
                json={"app_id": self.app_id, "app_secret": self.app_secret},
                timeout=10.0,
            )
        except httpx.HTTPError as exc:
            raise LarkIMError(f"transport error fetching token: {exc}") from exc
        if r.status_code != 200:
            raise LarkIMError(f"token endpoint HTTP {r.status_code}: {r.text}")
        data = r.json()
        if "tenant_access_token" not in data:
            raise LarkIMError(f"token endpoint: {data}")
        return data["tenant_access_token"]


# ─────────────────────────── module helpers ───────────────────────────────


def is_mock_mode() -> bool:
    return os.environ.get("POC_FAKE_LARK_IM") == "1"


_singleton: Optional[LarkIMClient] = None


def get_client() -> LarkIMClient:
    """Return the process-wide IM client.

    Tests typically call ``reset_for_tests()`` between cases to drop the
    cached singleton (and any cached token) and to restart the in-memory
    counter.
    """
    global _singleton
    if _singleton is None:
        _singleton = LarkIMClient()
    return _singleton


def reset_for_tests() -> None:
    global _singleton
    _singleton = None


__all__ = [
    "LarkIMClient", "LarkIMError",
    "get_client", "reset_for_tests", "is_mock_mode",
    "DEFAULT_OUTBOX_PATH",
]
