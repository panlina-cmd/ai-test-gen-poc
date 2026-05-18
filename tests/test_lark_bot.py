"""Lark Bot tests.

Cover the four moving parts:

1. Envelope handling — URL verification, HMAC signature, encryption.
2. Parser — mention stripping, the 8 command shapes.
3. Dispatch — each command routes to the correct service helper, with
   the right thread-mapping behaviour.
4. Reply formatting — golden-style assertions for the AC-list reply.

We run the whole pipeline in mock mode (no LLM, no GitHub, no Lark)
and assert against the JSONL outbox the mock IM client writes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tools.test_gen import (
    github_client,
    lark_bot,
    lark_im,
    service,
)

LARK_URL = "https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ"
BOT_OPEN_ID = "ou_bot_1234567890abcdef"
ENCRYPT_KEY = "test_encrypt_key_42"
VERIFICATION_TOKEN = "v_token_42"


# ────────────────────────────── fixtures ──────────────────────────────────


@pytest.fixture
def outbox_path(tmp_path: Path) -> Path:
    p = tmp_path / "_lark_outbox.jsonl"
    if p.exists():
        p.unlink()
    return p


@pytest.fixture
def im_client(outbox_path: Path) -> lark_im.LarkIMClient:
    os.environ["POC_FAKE_LARK_IM"] = "1"
    lark_im.reset_for_tests()
    return lark_im.LarkIMClient(outbox_path=outbox_path)


@pytest.fixture
def app_and_store(tmp_path: Path):
    """Create a fresh FastAPI app + isolated SQLite store per test."""
    os.environ["POC_FAKE_LLM"] = "1"
    os.environ["POC_FAKE_GITHUB"] = "1"
    os.environ["POC_USE_FIXTURE_PRD"] = "1"
    github_client.reset_for_tests()
    app = service.create_app(db_path=tmp_path / "state.db")
    return app, app.state.store, app.state.domain_context


@pytest.fixture
def configured_bot(app_and_store, im_client):
    """Bot module wired to the isolated store + mock IM client."""
    _, store, domain_context = app_and_store
    lark_bot.reset_for_tests()
    lark_bot.configure(
        store=store,
        domain_context=domain_context,
        im_client=im_client,
        bot_open_id=BOT_OPEN_ID,
        verification_token=VERIFICATION_TOKEN,
        encrypt_key=ENCRYPT_KEY,
    )
    yield store, im_client
    lark_bot.reset_for_tests()


# ────────────────────────────── helpers ───────────────────────────────────


def _read_outbox(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _make_message_event(
    *,
    text: str,
    chat_id: str = "oc_chat_pricing",
    thread_id: str = None,
    root_id: str = None,
    chat_type: str = "group",
    mentions: list[dict] | None = None,
    sender_open_id: str = "ou_user_pm",
    message_id: str = "om_msg_1",
) -> dict:
    if mentions is None and "@_user_" in text:
        mentions = [
            {"key": "@_user_1", "id": {"open_id": BOT_OPEN_ID}, "name": "testgen"}
        ]
    msg = {
        "message_id": message_id,
        "chat_id": chat_id,
        "chat_type": chat_type,
        "thread_id": thread_id,
        "message_type": "text",
        "content": json.dumps({"text": text}),
        "mentions": mentions or [],
    }
    if root_id:
        msg["root_id"] = root_id
    return {
        "schema": "2.0",
        "header": {"event_type": "im.message.receive_v1", "tenant_key": "t1"},
        "event": {
            "sender": {
                "sender_id": {"open_id": sender_open_id},
                "sender_type": "user",
            },
            "message": msg,
        },
    }


def _aes_cbc_encrypt(plaintext: bytes, key: str) -> str:
    """Mirror Lark's encryption: AES-256-CBC with key=SHA256(key), IV=16 random bytes."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    iv = b"0123456789abcdef"  # deterministic IV is fine for tests
    pad = 16 - (len(plaintext) % 16)
    padded = plaintext + bytes([pad] * pad)
    aes_key = hashlib.sha256(key.encode()).digest()
    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
    encryptor = cipher.encryptor()
    ct = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(iv + ct).decode("ascii")


# ────────────────────────────── 1. URL verification ───────────────────────


def test_url_verification_echoes_challenge_when_token_matches(app_and_store):
    app, *_ = app_and_store
    client = TestClient(app)
    lark_bot.reset_for_tests()
    lark_bot.configure(verification_token=VERIFICATION_TOKEN)

    body = {
        "type": "url_verification",
        "challenge": "abc123",
        "token": VERIFICATION_TOKEN,
    }
    r = client.post("/lark/events", json=body)
    assert r.status_code == 200
    assert r.json() == {"challenge": "abc123"}


def test_url_verification_returns_401_when_token_mismatched(app_and_store):
    app, *_ = app_and_store
    client = TestClient(app)
    lark_bot.reset_for_tests()
    lark_bot.configure(verification_token=VERIFICATION_TOKEN)

    body = {
        "type": "url_verification",
        "challenge": "abc123",
        "token": "wrong_token",
    }
    r = client.post("/lark/events", json=body)
    assert r.status_code == 401
    assert r.json()["error_code"] == "VERIFICATION_FAILED"


# ────────────────────────────── 2. plaintext extract event ────────────────


def test_plaintext_extract_event_drives_create_run_and_replies(configured_bot, outbox_path):
    store, _ = configured_bot
    payload = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}",
        chat_id="oc_chat_pricing",
        thread_id="omt_thread_extract",
    )

    sync_reply = lark_bot.handle_event(payload, signature_headers={})
    assert sync_reply == {"code": 0}

    # thread_id is set in the event, so run is keyed by thread_id
    run = store.find_active_run_by_thread("omt_thread_extract")
    assert run is not None
    assert run.status == "extracted"
    assert run.lark_doc_url == LARK_URL
    assert len(run.latest_acs) == 7

    # Outbox got the reply, formatted as the AC-list table.
    out = _read_outbox(outbox_path)
    assert len(out) == 1
    record = out[0]
    assert record["receive_id"] == "oc_chat_pricing"
    assert record["msg_type"] == "interactive"
    assert record["reply_to_message_id"] == "om_msg_1"
    text = record["text"]
    assert "Extract complete" in text
    assert "7 ACs" in text
    assert "AC1" in text and "AC7" in text
    assert run.run_id in text  # footer carries the run id


# ────────────────────────────── 3. encrypted event ────────────────────────


def test_encrypted_event_decrypts_and_routes(configured_bot, outbox_path):
    store, _ = configured_bot
    inner = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}",
        thread_id="omt_thread_encrypted",
    )
    blob = _aes_cbc_encrypt(json.dumps(inner).encode(), ENCRYPT_KEY)

    sync_reply = lark_bot.handle_event(
        {"encrypt": blob},
        signature_headers={"Lark-Encrypt-Type": "1"},
    )
    assert sync_reply == {"code": 0}

    # thread_id is set in the event, so it takes precedence over message_id
    run = store.find_active_run_by_thread("omt_thread_encrypted")
    assert run is not None and run.status == "extracted"
    assert _read_outbox(outbox_path), "expected one reply in outbox"


# ────────────────────────────── 4. HMAC signature ─────────────────────────


def test_hmac_signature_mismatch_rejected(app_and_store):
    app, *_ = app_and_store
    client = TestClient(app)
    lark_bot.reset_for_tests()
    lark_bot.configure(
        verification_token=VERIFICATION_TOKEN,
        encrypt_key=ENCRYPT_KEY,
    )

    body = json.dumps({"type": "url_verification", "challenge": "x", "token": VERIFICATION_TOKEN})
    headers = {
        "x-lark-request-timestamp": "1714600000",
        "x-lark-request-nonce": "abcdef",
        "x-lark-signature": "deadbeef" * 8,  # bad
    }
    r = client.post("/lark/events", content=body, headers=headers)
    assert r.status_code == 401
    assert r.json()["error_code"] == "VERIFICATION_FAILED"


def test_hmac_signature_match_passes(app_and_store):
    app, *_ = app_and_store
    client = TestClient(app)
    lark_bot.reset_for_tests()
    lark_bot.configure(
        verification_token=VERIFICATION_TOKEN,
        encrypt_key=ENCRYPT_KEY,
    )

    body = json.dumps({"type": "url_verification", "challenge": "x", "token": VERIFICATION_TOKEN})
    timestamp = "1714600000"
    nonce = "abcdef"
    sig_payload = (timestamp + nonce + ENCRYPT_KEY).encode() + body.encode()
    sig = hashlib.sha256(sig_payload).hexdigest()
    headers = {
        "x-lark-request-timestamp": timestamp,
        "x-lark-request-nonce": nonce,
        "x-lark-signature": sig,
    }
    r = client.post("/lark/events", content=body, headers=headers)
    assert r.status_code == 200
    assert r.json() == {"challenge": "x"}


# ────────────────────────────── 5. dispatch routing ──────────────────────-


def test_each_command_routes_to_correct_helper(configured_bot, monkeypatch):
    store, _ = configured_bot
    # Plant a confirmed run so confirm/refine/finalize/status/reset have something to act on.
    state = store.create(
        status="extracted", thread_id="omt_thread_route",
        lark_doc_url=LARK_URL, prd_title="Pricing Sandbox",
        prd_text="x",
    )
    store.append_acs_version(state, acs=[{
        "id": "AC1", "given": "g", "when": "w", "then": "t",
        "confidence": 0.9, "test_type": "service_test",
        "needs_clarification": False, "clarification_question": None,
    }], summary="", warnings=[])
    state.acs_confirmed = True
    state.github_pr_number = 8001
    state.github_pr_url = "https://github.com/x/x/pull/8001"
    state.github_branch = "ai-tests/req-x"
    store.upsert(state)

    calls: dict[str, dict] = {}

    def stub(name, return_status=None, **extra):
        def _fn(*args, **kwargs):
            calls[name] = {"args": args, "kwargs": kwargs}
            base = {"run_id": state.run_id, "status": return_status or state.status}
            base.update(extra)
            return base
        return _fn

    monkeypatch.setattr(service, "_create_run", stub(
        "create", return_status="extracted",
        extracted_acs=[], summary="", warnings=[], acs_version=1,
    ))
    monkeypatch.setattr(service, "_retry_run", stub(
        "retry", return_status="extracted",
        extracted_acs=[], summary="", warnings=[], acs_version=2,
    ))
    monkeypatch.setattr(service, "_clarify_acs", stub(
        "clarify", return_status="extracted",
        understanding="Add a boundary case",
        changes=[{"ac_id": "AC2", "action": "added", "detail": "Boundary case"}],
        acs=[
            {"id": "AC1", "then": "t", "when": "w"},
            {"id": "AC2", "then": "400 for zero amount", "when": "w"},
        ],
        acs_version=2, deleted_acs=[],
    ))
    monkeypatch.setattr(service, "_confirm_run", stub(
        "confirm", return_status="confirmed",
        pr_url="https://gh/x", branch="b", files_count=1,
        filter_report={"summary": {"input_count": 1, "output_count": 1, "pass_rate": 1.0}},
        skipped_acs=[], ac_to_scenario_map={}, commit_sha="sha",
    ))
    monkeypatch.setattr(service, "_refine_run", stub(
        "refine", return_status="refined",
        commit_sha="sha2", diff_url="https://gh/diff",
        intent="ADD", operations=[], summary="x",
        filter_report={"summary": {"input_count": 1, "output_count": 1, "pass_rate": 1.0}},
        refine_count=1,
    ))
    monkeypatch.setattr(service, "_finalize_run", stub(
        "finalize", return_status="finalized",
        pr_url="https://gh/x", is_draft=False, refine_count=1,
    ))
    monkeypatch.setattr(service, "_get_run", stub(
        "status", return_status="confirmed",
        lark_doc_url=LARK_URL, prd_title="x", acs_version=1, acs=[],
        refine_count=0, github_pr_url=None, updated_at="now",
    ))
    monkeypatch.setattr(service, "_cancel_run", stub(
        "cancel", return_status="cancelled", already_terminal=False,
    ))

    def fire(text):
        return lark_bot.dispatch(
            lark_bot.parse_command(text, BOT_OPEN_ID),
            thread_id="omt_thread_route", sender_open_id="ou_user",
        )

    fire(f"extract {LARK_URL}")
    fire("retry")
    fire("clarify add zero-amount boundary case")
    fire("confirm")
    fire("refine the prices look wrong")
    fire("finalize")
    fire("status")
    fire("reset")
    help_reply = fire("help")
    unknown_reply = fire("blarghable")

    assert set(calls.keys()) == {"create", "retry", "clarify", "confirm", "refine", "finalize", "status", "cancel"}
    assert calls["create"]["kwargs"]["lark_doc_url"] == LARK_URL
    assert calls["create"]["kwargs"]["thread_id"] == "omt_thread_route"
    assert calls["clarify"]["kwargs"]["pm_text"] == "add zero-amount boundary case"
    assert calls["refine"]["kwargs"]["feedback_text"] == "the prices look wrong"
    assert "AI Test Gen — commands" in help_reply.text
    assert "didn't understand" in unknown_reply.text


# ────────────────────────────── 6. confirm with no run ───────────────────


def test_confirm_without_prior_extract_returns_friendly_error(configured_bot, outbox_path):
    payload = _make_message_event(
        text="@_user_1 confirm",
        chat_id="oc_chat_empty",
        thread_id="omt_thread_empty",
    )
    lark_bot.handle_event(payload, signature_headers={})

    out = _read_outbox(outbox_path)
    assert len(out) == 1
    text = out[0]["text"]
    assert "No active run" in text
    assert "extract" in text


# ────────────────────────────── 7. extract over an active run ─────────────


def test_extract_when_active_run_exists_auto_resets(configured_bot, outbox_path):
    store, _ = configured_bot
    # First extract — succeeds.
    p1 = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_busy",
        message_id="om_msg_a",
    )
    lark_bot.handle_event(p1, signature_headers={})
    first_run = store.find_active_run_by_thread("omt_thread_busy")
    assert first_run is not None

    # Second extract in the same thread — should auto-reset and create new run.
    p2 = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_busy",
        message_id="om_msg_b",
    )
    lark_bot.handle_event(p2, signature_headers={})

    out = _read_outbox(outbox_path)
    assert len(out) == 2
    # Second reply should be a successful extract, not an error
    text = out[1]["text"]
    assert "Extract complete" in text
    # Old run should be cancelled, new run active
    new_run = store.find_active_run_by_thread("omt_thread_busy")
    assert new_run is not None
    assert new_run.run_id != first_run.run_id


# ────────────────────────────── 7b. clarify command ───────────────────────


def test_clarify_command_updates_acs_before_confirm(configured_bot, outbox_path):
    store, _ = configured_bot
    p1 = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_clarify",
        message_id="om_clarify_1",
    )
    lark_bot.handle_event(p1, signature_headers={})
    run = store.find_active_run_by_thread("omt_thread_clarify")
    assert run is not None
    original_version = run.acs_version

    p2 = _make_message_event(
        text="@_user_1 clarify 加一个边界场景：金额为0时应该返回400错误",
        thread_id="omt_thread_clarify",
        message_id="om_clarify_2",
    )
    lark_bot.handle_event(p2, signature_headers={})

    out = _read_outbox(outbox_path)
    assert len(out) == 2
    clarify_text = out[1]["text"]
    assert "理解" in clarify_text
    assert "AC2" in clarify_text
    assert "amount=0" in clarify_text or "400" in clarify_text

    run = store.find_active_run_by_thread("omt_thread_clarify")
    assert run.acs_version == original_version + 1
    assert [a["id"] for a in run.latest_acs] == ["AC1", "AC2"]
    assert run.latest_acs[1]["then"].startswith("The response returns 400")


def test_clarify_missing_args_returns_usage(configured_bot, outbox_path):
    p1 = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_clarify2",
        message_id="om_clarify2_1",
    )
    lark_bot.handle_event(p1, signature_headers={})

    p2 = _make_message_event(
        text="@_user_1 clarify",
        thread_id="omt_thread_clarify2",
        message_id="om_clarify2_2",
    )
    lark_bot.handle_event(p2, signature_headers={})

    out = _read_outbox(outbox_path)
    assert len(out) == 2
    assert "Usage" in out[1]["text"]


# ────────────────────────────── 7c. edit AC command ───────────────────────


def test_edit_ac_modifies_single_ac_before_confirm(configured_bot, outbox_path):
    store, _ = configured_bot
    # Extract first
    p1 = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_edit",
        message_id="om_edit_1",
    )
    lark_bot.handle_event(p1, signature_headers={})
    run = store.find_active_run_by_thread("omt_thread_edit")
    assert run is not None
    original_version = run.acs_version

    # PM edits AC1
    p2 = _make_message_event(
        text="@_user_1 edit AC1 The system should return 400 for invalid payload",
        thread_id="omt_thread_edit",
        message_id="om_edit_2",
    )
    lark_bot.handle_event(p2, signature_headers={})

    out = _read_outbox(outbox_path)
    assert len(out) == 2
    edit_text = out[1]["text"]
    assert "AC1" in edit_text
    assert "updated" in edit_text

    # Verify version bumped
    run = store.find_active_run_by_thread("omt_thread_edit")
    assert run.acs_version == original_version + 1
    # Verify the AC was modified
    ac1 = next(a for a in run.latest_acs if a["id"] == "AC1")
    assert "400 for invalid payload" in ac1["then"]
    assert ac1.get("edited_by") == "pm"


def test_edit_ac_missing_args_returns_usage(configured_bot, outbox_path):
    store, _ = configured_bot
    p1 = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_edit2",
        message_id="om_edit2_1",
    )
    lark_bot.handle_event(p1, signature_headers={})

    # Missing description
    p2 = _make_message_event(
        text="@_user_1 edit AC1",
        thread_id="omt_thread_edit2",
        message_id="om_edit2_2",
    )
    lark_bot.handle_event(p2, signature_headers={})

    out = _read_outbox(outbox_path)
    assert len(out) == 2
    assert "Usage" in out[1]["text"]


def test_edit_ac_not_found_returns_error(configured_bot, outbox_path):
    store, _ = configured_bot
    p1 = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_edit3",
        message_id="om_edit3_1",
    )
    lark_bot.handle_event(p1, signature_headers={})

    p2 = _make_message_event(
        text="@_user_1 edit AC99 This AC does not exist",
        thread_id="omt_thread_edit3",
        message_id="om_edit3_2",
    )
    lark_bot.handle_event(p2, signature_headers={})

    out = _read_outbox(outbox_path)
    assert len(out) == 2
    assert "AC99" in out[1]["text"] or "not found" in out[1]["text"].lower()


# ────────────────────────────── 8. refine after finalize ──────────────────


def test_refine_after_finalize_returns_state_machine_error(configured_bot, outbox_path):
    store, _ = configured_bot
    # extract → confirm → finalize, then try to refine.
    e = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_done",
        message_id="om_msg_e",
    )
    lark_bot.handle_event(e, signature_headers={})
    run = store.find_active_run_by_thread("omt_thread_done")
    assert run is not None

    c = _make_message_event(
        text="@_user_1 confirm", thread_id="omt_thread_done",
        message_id="om_msg_c",
    )
    lark_bot.handle_event(c, signature_headers={})
    f = _make_message_event(
        text="@_user_1 finalize", thread_id="omt_thread_done",
        message_id="om_msg_f",
    )
    lark_bot.handle_event(f, signature_headers={})
    # After finalize the thread is released — the bot won't find an active
    # run. So we drive refine via dispatch directly using the run_id we know.
    r = lark_bot.dispatch(
        lark_bot.parse_command("refine please add more", BOT_OPEN_ID),
        thread_id="omt_thread_done", sender_open_id="ou_user",
    )
    # The thread is released, so the bot tells us there's no active run.
    assert "No active run" in r.text or "Can't do that right now" in r.text

    # But if we dispatch on a still-finalized run via direct helper,
    # we get the state-machine error path. Verify the formatter handles it.
    from tools.test_gen.service import APIError
    formatted = lark_bot.format_error_reply(
        "INVALID_STATE",
        "cannot transition from 'finalized' to 'refining'",
        run_id=run.run_id,
    )
    assert "Can't do that right now" in formatted
    assert run.run_id in formatted

    # Sanity-check the underlying API still says no — preserves backward compat.
    with pytest.raises(APIError) as exc:
        service._refine_run(
            store, lark_bot._state["domain_context"], run.run_id,
            feedback_text="x",
        )
    assert exc.value.code == "INVALID_STATE"


# ────────────────────────────── 9. golden formatter ───────────────────────


def test_extract_reply_formatter_golden_for_pricing_sandbox(configured_bot):
    """Make sure the AC-list reply is stable across runs — regressions
    here mean reviewers/PMs see different chat output for the same PRD."""
    store, _ = configured_bot
    cmd = lark_bot.parse_command(f"extract {LARK_URL}", BOT_OPEN_ID)
    reply = lark_bot.dispatch(
        cmd, thread_id="omt_golden", sender_open_id="ou_user",
    )
    # Check the rendered card content (concatenated markdown elements)
    card = reply.to_lark_card()
    parts = []
    for el in card.get("elements", []):
        if el.get("tag") == "markdown" and "content" in el:
            parts.append(el["content"])
    text = "\n".join(parts)
    # Header
    assert "Extract complete — 7 ACs" in text
    # All seven IDs present
    for ac_id in ("AC1", "AC2", "AC3", "AC4", "AC5", "AC6", "AC7"):
        assert ac_id in text
    # Confidence numbers from the fixture (0.85, 0.70, 0.90, 0.95, 0.75, 0.55, 0.60)
    assert "85%" in text and "95%" in text and "55%" in text
    # Two low-confidence ACs (AC6, AC7) get called out
    assert "Low-confidence" in text
    assert "AC6" in text
    # Footer
    run = store.find_active_run_by_thread("omt_golden")
    assert run.run_id in text


# ────────────────────────────── 10. reset releases thread ─────────────────


def test_reset_releases_thread_and_allows_new_extract(configured_bot, outbox_path):
    store, _ = configured_bot
    p = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_reset",
        message_id="om_a",
    )
    lark_bot.handle_event(p, signature_headers={})
    first = store.find_active_run_by_thread("omt_thread_reset")
    assert first is not None

    p_reset = _make_message_event(
        text="@_user_1 reset", thread_id="omt_thread_reset",
        message_id="om_b",
    )
    lark_bot.handle_event(p_reset, signature_headers={})
    assert store.find_active_run_by_thread("omt_thread_reset") is None

    p2 = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}", thread_id="omt_thread_reset",
        message_id="om_c",
    )
    lark_bot.handle_event(p2, signature_headers={})
    second = store.find_active_run_by_thread("omt_thread_reset")
    assert second is not None
    assert second.run_id != first.run_id


# ────────────────────────────── 11. mention stripping ─────────────────────


def test_mention_token_is_stripped_before_command_parse():
    cmd = lark_bot.parse_command("@_user_1 confirm", BOT_OPEN_ID)
    assert cmd.name == "confirm"
    assert cmd.args == []

    cmd_args = lark_bot.parse_command(
        f"@_user_1 extract {LARK_URL}", BOT_OPEN_ID,
    )
    assert cmd_args.name == "extract"
    assert cmd_args.args == [LARK_URL]

    cmd_clarify = lark_bot.parse_command(
        "@_user_1 clarify 加一个边界场景：金额为0时应该返回400错误",
        BOT_OPEN_ID,
    )
    assert cmd_clarify.name == "clarify"
    assert cmd_clarify.args == ["加一个边界场景：金额为0时应该返回400错误"]

    cmd_refine = lark_bot.parse_command(
        "@_user_1 refine the prices for AC4 should also fail when no draft exists",
        BOT_OPEN_ID,
    )
    assert cmd_refine.name == "refine"
    assert cmd_refine.args == [
        "the prices for AC4 should also fail when no draft exists"
    ]


# ────────────────────────────── 12. outbox-based assertion ────────────────


def test_extract_event_writes_exactly_one_outbox_record(configured_bot, outbox_path):
    payload = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}",
        chat_id="oc_chat_outbox",
        thread_id="omt_thread_outbox",
        message_id="om_outbox_msg",
    )
    lark_bot.handle_event(payload, signature_headers={})

    records = _read_outbox(outbox_path)
    assert len(records) == 1, f"expected exactly one outbox record, got {len(records)}"
    rec = records[0]
    assert rec["receive_id"] == "oc_chat_outbox"
    assert rec["receive_id_type"] == "chat_id"
    assert rec["reply_to_message_id"] == "om_outbox_msg"
    assert rec["msg_type"] == "interactive"
    assert "Extract complete" in rec["text"]


# ─────────── 13. (bonus) end-to-end extract → confirm → refine → finalize ─


def test_full_chat_flow_drives_all_phases(configured_bot, outbox_path):
    store, _ = configured_bot
    flow = [
        ("@_user_1 extract " + LARK_URL, "Extract complete"),
        ("@_user_1 confirm", "Tests generated"),
        ("@_user_1 refine AC4 should also cover the missing-draft case",
         "Refine #1 applied"),
        ("@_user_1 finalize", "PR ready for review"),
    ]
    for i, (text, expected) in enumerate(flow):
        ev = _make_message_event(
            text=text, thread_id="omt_full_flow",
            message_id=f"om_flow_{i}",
        )
        lark_bot.handle_event(ev, signature_headers={})

    records = _read_outbox(outbox_path)
    assert len(records) == 4
    for rec, (_, expected) in zip(records, flow):
        assert expected in rec["text"], f"missing {expected!r} in {rec['text'][:80]!r}"


# ─────────── 13b. root_id thread resolution in regular groups ─────────────


def test_root_id_thread_resolution_in_regular_group(configured_bot, outbox_path):
    """In regular groups (not topic groups), thread_id is absent.
    Follow-up replies carry root_id pointing to the original message.
    The bot should resolve thread by root_id so all commands in the
    same thread share the same run."""
    store, _ = configured_bot
    # First message: extract (no root_id, no thread_id → keyed by message_id)
    p1 = _make_message_event(
        text=f"@_user_1 extract {LARK_URL}",
        chat_id="oc_regular_group",
        message_id="om_root_msg",
    )
    lark_bot.handle_event(p1, signature_headers={})
    run = store.find_active_run_by_thread("om_root_msg")
    assert run is not None
    assert run.status == "extracted"

    # Thread reply: confirm (root_id points to original → same thread key)
    p2 = _make_message_event(
        text="@_user_1 confirm",
        chat_id="oc_regular_group",
        message_id="om_reply_1",
        root_id="om_root_msg",
    )
    lark_bot.handle_event(p2, signature_headers={})

    records = _read_outbox(outbox_path)
    assert len(records) == 2
    assert "Extract complete" in records[0]["text"]
    assert "Tests generated" in records[1]["text"]


# ─────────── 14. (bonus) parse_command edge cases ─────────────────────────


def test_parse_command_handles_optional_testgen_prefix():
    # "testgen" word may survive mention stripping in some Lark layouts.
    cmd = lark_bot.parse_command("testgen confirm", BOT_OPEN_ID)
    assert cmd.name == "confirm"

    cmd2 = lark_bot.parse_command("@_user_1 testgen extract " + LARK_URL, BOT_OPEN_ID)
    assert cmd2.name == "extract"
    assert cmd2.args == [LARK_URL]


def test_parse_command_returns_unknown_for_garbage():
    cmd = lark_bot.parse_command("@_user_1 do the needful", BOT_OPEN_ID)
    assert cmd.name == "unknown"
    assert "do the needful" in cmd.raw_text


# ────────────────────────────── 15. extract --pr arg parsing ──────────────


class TestParseExtractArgs:
    def test_plain_url(self):
        url, pr, repo = lark_bot._parse_extract_args(LARK_URL)
        assert url == LARK_URL
        assert pr is None
        assert repo is None

    def test_url_with_pr_number(self):
        url, pr, repo = lark_bot._parse_extract_args(f"{LARK_URL} --pr 42")
        assert url == LARK_URL
        assert pr == 42
        assert repo is None

    def test_url_with_owner_repo_pr_spec(self):
        url, pr, repo = lark_bot._parse_extract_args(
            f"{LARK_URL} --pr traveloka/fpr-fprtckt#123",
        )
        assert pr == 123
        assert repo == "traveloka/fpr-fprtckt"

    def test_pr_flag_before_url(self):
        url, pr, repo = lark_bot._parse_extract_args(f"--pr 7 {LARK_URL}")
        assert url == LARK_URL
        assert pr == 7

    def test_invalid_pr_number_silently_dropped(self):
        url, pr, repo = lark_bot._parse_extract_args(f"{LARK_URL} --pr abc")
        assert url == LARK_URL
        assert pr is None

    def test_empty(self):
        assert lark_bot._parse_extract_args("") == (None, None, None)
