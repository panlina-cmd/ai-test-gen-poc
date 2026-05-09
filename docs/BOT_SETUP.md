# Lark Bot — Setup walkthrough

Phase 1 wires the AI Test Gen pipeline behind a single Lark bot. PMs and devs
@-mention `@AI Test Gen Bot` (rename as you like) in any chat thread, the bot
hands the work off to the FastAPI service in-process, and the reply lands back
in the same thread once the pipeline finishes.

This document covers everything you need to do once, on the Lark side, to make
that work end-to-end. Total time: ~10 minutes if you have admin rights for
your tenant; ~30 minutes if you need to chase IT for permission approval.

## 1. Create a Custom App

1. Open <https://open.larksuite.com/> (or `feishu.cn` if you're on the China
   tenant) and sign in with the workspace account that should own the bot.
2. **Workspace → Custom Apps → Create Custom App**.
3. Name: `AI Test Gen Bot` (anything works; this is what users see in chat).
4. Description: `Drives the AI test generation pipeline from Lark.`
5. Upload an icon if you have one. A 256×256 PNG is plenty.

## 2. Enable the Bot capability

Inside the new app:

1. **Add Features → Bot → Add**.
2. Set the bot's display name (`AI Test Gen Bot`) and description; this is
   what shows up in @-mention search.
3. Save. You can come back here later to update the avatar.

## 3. Permissions

Under **Permissions & Scopes**, add **all** of the following scopes in one go
to avoid repeated approval rounds:

### Messaging (IM)

| Scope | API it enables | Why we need it |
| --- | --- | --- |
| `im:message` | `POST /im/v1/messages` | Send chat messages back to the user |
| `im:message:send_as_bot` | (same) | Allow the bot to post replies on its own behalf |
| `im:message.group_at_msg` | Event `im.message.receive_v1` | Receive group-chat events where the bot is @-mentioned |
| `im:message.group_at_msg:readonly` | (same) | Read-only variant some tenants require |
| `im:chat` | `PATCH /im/v1/chats/{id}/members/me_join`, `/reply` | Bot joins chats & sends threaded replies |
| `im:chat:readonly` | `GET /im/v1/chats/{id}`, `/members/is_in_chat` | Query chat info / verify membership |
| `im:chat.members:read` | `GET /im/v1/chats/{id}/members` | List chat members (for diagnostics) |
| `im:resource` | — | Send cards / images in future phases |

### Docs & Wiki

| Scope | API it enables | Why we need it |
| --- | --- | --- |
| `docx:document:readonly` | `GET /docx/v1/documents/{token}/raw_content` | Read PRD document bodies |
| `wiki:wiki:readonly` | `GET /wiki/v2/spaces/get_node` | Resolve wiki URLs to document tokens |

### Optional (nice-to-have for future phases)

| Scope | Why |
| --- | --- |
| `im:message.p2p_msg` | Receive 1-on-1 DMs (for private bot conversations) |
| `im:message.p2p_msg:readonly` | Read-only variant for DMs |
| `contact:user.base:readonly` | Resolve user names for richer PR descriptions |

> **Tip:** Add the optional scopes now too — they cost nothing and save a
> future approval round.

Click **Create Version → Apply for release** at the top — most tenants
require workspace-admin approval before the scopes go live.

## 4. Event Subscriptions

1. **Event Subscriptions → Encryption Strategy** — record the **Verification
   Token** and (optionally) **Encrypt Key**. Both go into your `.env`.
2. **Add Event → `im.message.receive_v1`** (Receive Message). This is the
   only event we subscribe to; everything else (commands, state) lives in
   chat text.
3. **Request URL**: `https://<your-host>/lark/events`.
   - For local dev, `cloudflared tunnel run` or `ngrok http 8088` is the
     fastest path to a public HTTPS URL.
4. Lark will hit your URL with a one-time URL-verification challenge as soon
   as you save. Make sure the service is up first — otherwise Lark refuses to
   save the URL.

If you turn on **Encryption** in step 1, the bot decrypts events using
AES-256-CBC where the key is `SHA256(LARK_ENCRYPT_KEY)` and the IV is the
first 16 bytes of the ciphertext. That's what `_decrypt_event` in
`tools/test_gen/lark_bot.py` does.

## 5. Credentials

From **Credentials & Basic Info**, copy:

- **App ID** → `LARK_APP_ID`
- **App Secret** → `LARK_APP_SECRET`

…and from step 4:

- **Verification Token** → `LARK_VERIFICATION_TOKEN`
- **Encrypt Key** → `LARK_ENCRYPT_KEY` (only if you enabled encryption)

## 6. Bot's own `open_id`

The bot needs to know its own `open_id` so it can recognise when *it* was the
one @-mentioned (vs. a teammate getting tagged in the same message). Two ways
to get it:

**Easiest** — once the URL is saved and the bot is in any test chat, send a
message that @-mentions the bot. In the service logs you'll see the inbound
event payload; the `mentions[].id.open_id` is what you want. Copy it into
`LARK_BOT_OPEN_ID`.

**Curl-based** — fetch a tenant token, then call `users/v1/me` while the bot
is the actor:

```bash
TOKEN=$(curl -s -X POST \
  https://open.larksuite.com/open-apis/auth/v3/tenant_access_token/internal \
  -H 'Content-Type: application/json' \
  -d "{\"app_id\":\"$LARK_APP_ID\",\"app_secret\":\"$LARK_APP_SECRET\"}" \
  | jq -r .tenant_access_token)

curl -s https://open.larksuite.com/open-apis/im/v1/users/me \
  -H "Authorization: Bearer $TOKEN"
```

(The exact endpoint name shifts across Lark versions; check the latest IM v1
docs for "Get the bot's own info".)

## 7. Publish + add to chat

1. **Version Management → Create Version → Apply for release**. Pick the
   smallest valid range (`Trial Version` is fine for Phase 1) so you don't
   need workspace-wide approval.
2. Once approved, in any Lark IM chat, click "+ → Add Bot" and search for the
   display name from step 2.
3. (Optional) Create a dedicated chat like `#ai-test-gen` and invite the
   relevant PMs / devs.

## 8. Wire env vars + restart the service

If you don't have a `.env` yet, copy the template:

```bash
cp .env.example .env
```

Then fill in these keys (the rest can stay as-is for the URL verification step):

```bash
LARK_APP_ID=cli_xxx
LARK_APP_SECRET=xxx
LARK_BOT_OPEN_ID=ou_xxx
LARK_VERIFICATION_TOKEN=xxx
LARK_ENCRYPT_KEY=xxx           # only if you turned encryption on
POC_FAKE_LARK_IM=0             # 1 = no real network calls (dev/test)
```

Restart the service. **Use `set -a` / `set +a`** — plain `source .env`
sets shell vars but does NOT export them, so uvicorn's child process
won't see them:

```bash
set -a
source .env
set +a
.venv/bin/uvicorn tools.test_gen.service:app --host 0.0.0.0 --port 8088
```

> First-run tip: leave `LARK_VERIFICATION_TOKEN` empty for the very
> first URL verification handshake. The service will skip token
> validation and just echo Lark's challenge back. Once Lark accepts
> the URL, copy the token from the same page, paste it into `.env`,
> and restart so subsequent events are properly authenticated.

## 9. Smoke test

In the chat where you added the bot:

```
@AI Test Gen Bot help
```

You should get the help reply within a couple of seconds. If you see it,
you're done. If not, check the next section.

A full pipeline test:

```
@AI Test Gen Bot extract https://traveloka.sg.larksuite.com/wiki/<token>
@AI Test Gen Bot confirm
@AI Test Gen Bot refine AC4 should also cover the missing-draft case
@AI Test Gen Bot finalize
```

## 10. Troubleshooting checklist

| Symptom | Most likely cause |
| --- | --- |
| Lark refused to save the callback URL | Service is not up / not reachable from the internet / TLS cert is invalid. Make sure `curl https://<host>/healthz` returns `{"status":"ok"}`. |
| URL verification failed (401) | `LARK_VERIFICATION_TOKEN` env var is empty or doesn't match the value in Lark's UI. |
| Signature mismatch (401) on real events | `LARK_ENCRYPT_KEY` is wrong, or the request body got mutated by a proxy (some load balancers re-serialize JSON — bypass them). |
| Bot doesn't react to @-mentions in a group chat | Bot isn't actually in the chat (re-add via "+"), or the `im:message.group_at_msg` scope isn't released yet. |
| Bot reacts in p2p but ignores group `@-mention` | `LARK_BOT_OPEN_ID` is wrong; the dispatcher filters group messages that aren't tagged at the bot's own open_id. |
| "Active run … in this thread" loop | A previous run never reached `finalize` or `cancel`. Reply `@testgen reset` to release the slot. |
| Replies say "Bot not configured" | Service started without `LARK_APP_*` env vars and the IM client can't authenticate. Set them and restart. |
| Replies are slow (>10s) | The pipeline genuinely takes that long — extract+generate is bound by the LLM call. Phase 1 doesn't stream; expect a single reply per command. |

## 11. Mock-mode shortcut for local dev

You don't need real Lark credentials to develop the bot. The mock chain is:

```bash
POC_FAKE_LLM=1 \
POC_FAKE_GITHUB=1 \
POC_USE_FIXTURE_PRD=1 \
POC_FAKE_LARK_IM=1 \
LARK_VERIFICATION_TOKEN=test \
LARK_BOT_OPEN_ID=ou_test \
.venv/bin/uvicorn tools.test_gen.service:app --reload --port 8088
```

Then forge a callback yourself:

```bash
curl -X POST http://localhost:8088/lark/events \
  -H 'Content-Type: application/json' \
  -d '{
    "schema":"2.0",
    "header":{"event_type":"im.message.receive_v1"},
    "event":{
      "sender":{"sender_id":{"open_id":"ou_user"}, "sender_type":"user"},
      "message":{
        "message_id":"om_test_1",
        "chat_id":"oc_test",
        "chat_type":"group",
        "thread_id":"omt_dev",
        "message_type":"text",
        "content":"{\"text\":\"@_user_1 help\"}",
        "mentions":[{"key":"@_user_1","id":{"open_id":"ou_test"},"name":"testgen"}]
      }
    }
  }'
```

Watch `tests/_lark_outbox.jsonl` — every "reply" gets appended there as one
JSON line.
