"""Lark Bot front-end for the AI Test Gen pipeline.

Wires a Lark IM bot in front of the FastAPI service: PMs and devs
@-mention ``@testgen`` in any chat thread and the bot drives the
pipeline by calling the in-process helpers in :mod:`service` directly.

Pipeline:

    /lark/events   → handle_event_sync   (≤3s, returns ack body)
                     ↓
                     handle_event_async  (does the heavy lifting:
                                          parse → dispatch helper →
                                          format reply → IM client send)

We ``import`` :mod:`service` lazily inside the dispatch path so that a
broken bot configuration can't kill app startup.

Public surface (per design spec):

    parse_command(text, bot_open_id) -> Command
    dispatch(command, thread_id, sender_open_id) -> Reply
    handle_event(event_payload, signature_headers) -> dict

…plus the split-mode pair ``handle_event_sync`` / ``handle_event_async``
that the FastAPI route uses so the HTTP ack lands inside Lark's 3s SLO.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from . import lark_im

log = logging.getLogger(__name__)

# ─────────────────────────── command vocabulary ───────────────────────────

COMMAND_NAMES = (
    "genspec",
    "agent",
    "refine",
    "status",
    "help",
    "reset",
)

# Anything we don't recognise (or messages that aren't @-mentions of us)
UNKNOWN = "unknown"


@dataclass
class Command:
    name: str               # one of COMMAND_NAMES or "unknown"
    args: list[str]         # tokens after the command word
    raw_text: str           # original text, with mention markers stripped


@dataclass
class Reply:
    text: str               # markdown body (fallback for text-only sends)
    run_id: Optional[str] = None
    is_error: bool = False
    card: Optional[dict[str, Any]] = None  # pre-built card JSON (takes priority)
    sync_ack: dict[str, Any] = field(default_factory=lambda: {"code": 0})

    def to_lark_card(self) -> dict[str, Any]:
        """Convert the reply to a Lark Interactive Card (msg_type=interactive).

        If self.card is already set (pre-built), return it directly.
        Otherwise, build a generic card from self.text markdown.
        """
        if self.card:
            return self.card

        header_color = "red" if self.is_error else "blue"
        title = "❌ Error" if self.is_error else "🤖 AI Test Gen"

        # Split on paragraph boundaries to stay under Lark's ~4096 char limit
        MAX_CHUNK = 3500
        elements: list[dict[str, Any]] = []
        if len(self.text) <= MAX_CHUNK:
            elements.append({"tag": "markdown", "content": self.text})
        else:
            lines = self.text.split("\n")
            chunk: list[str] = []
            chunk_len = 0
            for line in lines:
                if chunk_len + len(line) + 1 > MAX_CHUNK and chunk:
                    elements.append({"tag": "markdown", "content": "\n".join(chunk)})
                    elements.append({"tag": "hr"})
                    chunk = []
                    chunk_len = 0
                chunk.append(line)
                chunk_len += len(line) + 1
            if chunk:
                elements.append({"tag": "markdown", "content": "\n".join(chunk)})

        return {
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": header_color,
            },
            "elements": elements,
        }


# ─────────────────────────── module-level config ──────────────────────────

# These are populated by ``configure(...)`` (or by service.create_app on
# startup). Tests typically call configure() in a fixture.
_state: dict[str, Any] = {
    "store": None,
    "domain_context": None,
    "im_client": None,
    "bot_open_id": None,
    "verification_token": None,
    "encrypt_key": None,
}


def configure(
    *,
    store: Any = None,
    domain_context: Optional[dict[str, Any]] = None,
    im_client: Optional[lark_im.LarkIMClient] = None,
    bot_open_id: Optional[str] = None,
    verification_token: Optional[str] = None,
    encrypt_key: Optional[str] = None,
) -> None:
    """Set process-wide defaults used by ``handle_event``.

    Tests may pass overrides directly to the lower-level functions; this
    is just the convenience knob.
    """
    if store is not None:
        _state["store"] = store
    if domain_context is not None:
        _state["domain_context"] = domain_context
    if im_client is not None:
        _state["im_client"] = im_client
    if bot_open_id is not None:
        _state["bot_open_id"] = bot_open_id
    if verification_token is not None:
        _state["verification_token"] = verification_token
    if encrypt_key is not None:
        _state["encrypt_key"] = encrypt_key


def _bot_open_id() -> str:
    return _state["bot_open_id"] or os.environ.get("LARK_BOT_OPEN_ID", "")


def _verification_token() -> str:
    return _state["verification_token"] or os.environ.get("LARK_VERIFICATION_TOKEN", "")


def _encrypt_key() -> str:
    return _state["encrypt_key"] or os.environ.get("LARK_ENCRYPT_KEY", "")


def _im_client() -> lark_im.LarkIMClient:
    if _state["im_client"] is None:
        _state["im_client"] = lark_im.get_client()
    return _state["im_client"]


def reset_for_tests() -> None:
    """Drop all module state so each test gets a clean slate."""
    for k in list(_state.keys()):
        _state[k] = None


# ─────────────────────────── parsing ──────────────────────────────────────

# Lark renders "@bot_name" in user-facing text as a token like `@_user_1`.
# The mentions[] array carries the open_id behind each numbered slot.
_MENTION_TOKEN_RE = re.compile(r"@_user_\d+\s*")


def _parse_extract_args(raw: str) -> tuple[Optional[str], Optional[int], Optional[str]]:
    """Parse ``extract`` command tail into ``(url, pr_number, repo)``.

    Accepted forms (all positional ordering tolerant):
      ``<url>``
      ``<url> --pr 123``                       -> repo=None
      ``<url> --pr owner/repo#123``            -> repo="owner/repo"
      ``--pr 123 <url>``                       -> also OK
    """
    if not raw:
        return None, None, None
    tokens = raw.split()
    url: Optional[str] = None
    pr_number: Optional[int] = None
    repo: Optional[str] = None
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--pr" and i + 1 < len(tokens):
            spec = tokens[i + 1]
            if "#" in spec:
                repo, _, num = spec.partition("#")
                try:
                    pr_number = int(num)
                except ValueError:
                    pass
            else:
                try:
                    pr_number = int(spec)
                except ValueError:
                    pass
            i += 2
            continue
        # First non-flag token is the URL.
        if url is None and ("http://" in tok or "https://" in tok or "larksuite" in tok or "/wiki/" in tok or "/docx/" in tok):
            url = tok
        i += 1
    return url, pr_number, repo


def _extract_text(message: dict[str, Any]) -> str:
    """Pull the plain text out of an im.message.receive_v1 payload."""
    content_str = message.get("content") or "{}"
    try:
        content = json.loads(content_str)
    except json.JSONDecodeError:
        return ""
    if isinstance(content, dict):
        # message_type: text → {"text": "..."}
        if isinstance(content.get("text"), str):
            return content["text"]
        # message_type: post (rich text) → {"content": [[...]]}
        if "content" in content:
            return _flatten_post_content(content["content"])
    return ""


def _flatten_post_content(blocks: Any) -> str:
    """Best-effort flattener for Lark "post" rich-text payloads."""
    out: list[str] = []
    if isinstance(blocks, list):
        for line in blocks:
            if isinstance(line, list):
                for el in line:
                    if isinstance(el, dict):
                        if el.get("tag") == "text" and isinstance(el.get("text"), str):
                            out.append(el["text"])
                        elif el.get("tag") == "at":
                            # Lark passes the user_id; we drop it (handled via mentions[]).
                            pass
                out.append("\n")
    return "".join(out).strip()


def _strip_bot_mention(text: str, mentions: list[dict[str, Any]], bot_open_id: str) -> str:
    """Remove the @_user_N tokens that point at the bot, plus any others.

    Phase 1 keeps it simple: we drop *all* @_user_N tokens. The bot only
    cares about its own command body, and the user typically doesn't mix
    @-mentions of teammates into a bot command.
    """
    del mentions, bot_open_id  # reserved for future per-mention dispatch
    return _MENTION_TOKEN_RE.sub("", text).strip()


def parse_command(text: str, bot_open_id: str) -> Command:
    """Parse a stripped or raw message body into a Command.

    Accepts text with or without leading ``@_user_N`` markers; strips
    them before splitting into command + args.
    """
    del bot_open_id  # accepted for spec parity; not needed in Phase 1
    raw = text or ""
    cleaned = _MENTION_TOKEN_RE.sub("", raw).strip()
    if not cleaned:
        return Command(name=UNKNOWN, args=[], raw_text=raw)

    parts = cleaned.split(maxsplit=1)
    head = parts[0].lower().lstrip("@/").rstrip(":")
    rest = parts[1] if len(parts) > 1 else ""

    # Allow the user to prefix with a literal "testgen" word: "@testgen extract …"
    # may arrive as "testgen extract …" once we strip the @_user_N marker.
    if head in ("testgen", "test_gen", "test-gen"):
        if not rest:
            return Command(name="help", args=[], raw_text=raw)
        parts = rest.split(maxsplit=1)
        head = parts[0].lower()
        rest = parts[1] if len(parts) > 1 else ""

    if head not in COMMAND_NAMES:
        return Command(name=UNKNOWN, args=[cleaned], raw_text=raw)

    args = [rest.strip()] if rest.strip() else []
    return Command(name=head, args=args, raw_text=cleaned)


# ─────────────────────────── reply formatting ─────────────────────────────


def _footer(run_id: Optional[str]) -> str:
    if not run_id:
        return ""
    return f"\n\n_run: `{run_id}`_"


def _build_card(title: str, color: str, elements: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a Lark Interactive Card structure."""
    return {
        "header": {
            "title": {"tag": "plain_text", "content": title},
            "template": color,
        },
        "elements": elements,
    }


def _plain_text_fallback_extract(result: dict[str, Any]) -> str:
    """Plain text fallback for extract reply (used by mock/test outbox)."""
    acs = result.get("extracted_acs", []) or []
    lines = [f"Extract complete — {len(acs)} ACs"]
    for a in acs:
        lines.append(f"  {a.get('id','?')}: Given {a.get('given','')} When {a.get('when','')} Then {a.get('then','')}")
    return "\n".join(lines)


def format_extract_reply(result: dict[str, Any]) -> Reply:
    """Format extract reply as a structured Lark Card with proper layout."""
    acs = result.get("extracted_acs", []) or []
    low = [a for a in acs if a.get("needs_clarification")]

    elements: list[dict[str, Any]] = []

    # Summary section
    summary_lines = [f"**Extract complete — {len(acs)} ACs**"]
    if result.get("summary"):
        summary_lines.append(f"_{result['summary']}_")
    elements.append({"tag": "markdown", "content": "\n".join(summary_lines)})
    elements.append({"tag": "hr"})

    # Each AC as a structured block
    for a in acs:
        conf = a.get("confidence")
        conf_s = f"{conf:.0%}" if isinstance(conf, (int, float)) else "?"
        t_type = a.get("test_type", "?")
        source = a.get("source", "prd")
        source_icon = "📋" if source == "prd" else "🔍"
        icon = "🟢" if isinstance(conf, (int, float)) and conf >= 0.8 else "🟡"
        ac_id = a.get("id", "?")

        given = (a.get("given") or "").replace("\n", " ")
        when = (a.get("when") or "").replace("\n", " ")
        then = (a.get("then") or "").replace("\n", " ")

        ac_block = (
            f"{icon}{source_icon} **{ac_id}** · {t_type} · conf={conf_s}\n"
            f"**Given** {given}\n"
            f"**When** {when}\n"
            f"**Then** {then}"
        )
        elements.append({"tag": "markdown", "content": ac_block})
        elements.append({"tag": "hr"})

    # Low confidence warnings
    if low:
        warn_lines = ["⚠️ **Low-confidence ACs need clarification:**"]
        for a in low:
            q = a.get("clarification_question") or "(no question)"
            warn_lines.append(f"• **{a.get('id','?')}**: {q}")
        elements.append({"tag": "markdown", "content": "\n".join(warn_lines)})
        elements.append({"tag": "hr"})

    # Actions
    elements.append({"tag": "markdown", "content": (
        "`@testgen confirm` — proceed to generate tests\n"
        "`@testgen clarify <instruction>` — add/modify/remove ACs\n"
        "`@testgen retry` — re-extract after editing PRD\n\n"
        "⚠️ _请在本条消息下 **回复(Reply)** 发送后续命令_"
    )})

    run_id = result.get("run_id")
    if run_id:
        elements.append({"tag": "markdown", "content": f"_run: `{run_id}`_"})

    return Reply(
        text=_plain_text_fallback_extract(result),
        run_id=run_id,
        card=_build_card("🧾 Extract Complete", "blue", elements),
    )


def format_analyze_reply(result: dict[str, Any]) -> str:
    """Format the Code Analyzer gap report as a readable chat reply."""
    report = result.get("report", {})
    total = report.get("total_apis", 0)
    tested = report.get("tested_apis", 0)
    untested = report.get("untested_apis", 0)
    coverage = report.get("overall_coverage", "?")
    gaps = report.get("gaps", [])

    lines = [
        f"📊 **Code Analysis — {coverage} API Coverage**",
        "",
        f"Total APIs: **{total}**  •  Tested: **{tested}**  •  Gaps: **{untested}**",
    ]

    if gaps:
        lines.append("")
        lines.append("**🔴 Untested APIs (high priority):**")
        for g in gaps[:15]:
            lines.append(f"- `{g['method']} {g['path']}` — {g.get('handler_method', '?')}")
            lines.append(f"  _source: {g.get('source_file', '?')}_")
        if len(gaps) > 15:
            lines.append(f"_(…+{len(gaps) - 15} more)_")

    tested_list = report.get("tested", [])
    if tested_list:
        lines.append("")
        lines.append("**🟢 Tested APIs:**")
        for t in tested_list[:10]:
            lines.append(f"- `{t['method']} {t['path']}` — {t['scenario_count']} scenarios")
        if len(tested_list) > 10:
            lines.append(f"_(…+{len(tested_list) - 10} more)_")

    lines.append("")
    lines.append(
        "Use `@testgen extract <Lark URL>` to generate tests for uncovered APIs."
    )
    return "\n".join(lines)


def format_edit_reply(result: dict[str, Any]) -> str:
    ac_id = result.get("ac_id", "?")
    action = result.get("action", "updated")
    lines = [f"✏️ **{ac_id} {action}**"]
    if result.get("old_gist"):
        lines.append(f"  Was: _{result['old_gist']}_")
    if result.get("new_gist"):
        lines.append(f"  Now: _{result['new_gist']}_")
    lines.append("")
    acs = result.get("acs", [])
    lines.append(f"**Current ACs ({len(acs)}):**")
    for a in acs:
        icon = "✏️" if a.get("id") == ac_id else "·"
        given = (a.get("given") or "").replace("\n", " ")
        when = (a.get("when") or "").replace("\n", " ")
        then = (a.get("then") or "").replace("\n", " ")
        lines.append(f"{icon} **{a.get('id','?')}**")
        lines.append(f"    **Given** {given}")
        lines.append(f"    **When** {when}")
        lines.append(f"    **Then** {then}")
    lines.append("")
    lines.append(
        "Reply `@testgen confirm` to proceed, "
        "or `@testgen edit AC<N> <description>` to modify another."
    )
    lines.append("")
    lines.append("⚠️ _请在本条消息下 **回复(Reply)** 发送后续命令，不要在群里单独发新消息。_")
    return "\n".join(lines) + _footer(result.get("run_id"))


def format_clarify_reply(result: dict) -> str:
    lines = [f"✏️ **理解：{result.get('understanding', '?')}**", ""]

    changes = result.get("changes", [])
    if changes:
        lines.append("**变更：**")
        for c in changes:
            icon = {"added": "🆕", "modified": "✏️", "deleted": "🗑️"}.get(c.get("action"), "·")
            lines.append(f"{icon} **{c.get('ac_id', '?')}**: {c.get('detail', '')}")
        lines.append("")

    acs = result.get("acs", [])
    lines.append(f"**当前 ACs ({len(acs)})：**")
    for a in acs:
        change = next((c for c in changes if c.get("ac_id") == a.get("id")), None)
        icon = {"added": "🆕", "modified": "✏️"}.get(change.get("action") if change else None, "·")
        given = (a.get("given") or "").replace("\n", " ")
        when = (a.get("when") or "").replace("\n", " ")
        then = (a.get("then") or "").replace("\n", " ")
        lines.append(f"{icon} **{a.get('id', '?')}**")
        lines.append(f"    **Given** {given}")
        lines.append(f"    **When** {when}")
        lines.append(f"    **Then** {then}")

    for c in changes:
        if c.get("action") == "deleted":
            lines.append(f"🗑️ ~~**{c.get('ac_id', '?')}**~~: {c.get('detail', '')}")

    lines.append("")
    lines.append(
        "Reply `@testgen confirm` to proceed, "
        "`@testgen clarify <instruction>` to make more changes."
    )
    lines.append("")
    lines.append("⚠️ _请在本条消息下 **回复(Reply)** 发送后续命令。_")
    return "\n".join(lines) + _footer(result.get("run_id"))


def format_confirm_reply(result: dict[str, Any]) -> str:
    fr = result.get("filter_report") or {}
    summ = fr.get("summary") or {}
    skipped = result.get("skipped_acs") or []
    lines = [
        "✅ **Tests generated**",
        "",
        f"PR: {result.get('pr_url','(unknown)')}",
        f"Branch: `{result.get('branch','?')}`",
        f"Files: {result.get('files_count','?')}  •  "
        f"Scenarios in → out: {summ.get('input_count','?')} → {summ.get('output_count','?')}  •  "
        f"Pass rate: {summ.get('pass_rate','?')}",
    ]
    if result.get("gherkin_doc_url"):
        lines.append(f"📄 AC Doc: {result['gherkin_doc_url']}")
    if fr.get("syntax", {}).get("dropped"):
        lines.append("")
        lines.append("**Filter — dropped (syntax):**")
        for d in fr["syntax"]["dropped"]:
            lines.append(f"- `{d.get('file')}` — {d.get('reason')}")
    if fr.get("logic", {}).get("dropped"):
        lines.append("")
        lines.append("**Filter — dropped (logic):**")
        for d in fr["logic"]["dropped"]:
            lines.append(f"- `{d.get('file')}` — {d.get('reason')}")
    if skipped:
        lines.append("")
        lines.append("**Skipped ACs (not converted to tests):**")
        for s in skipped:
            lines.append(f"- `{s.get('ac_id','?')}` — {s.get('reason','')}")
    lines.append("")
    lines.append(
        "Reply `@testgen refine <feedback>` to iterate, "
        "`@testgen finalize` when ready, or `@testgen reset` to abandon."
    )
    lines.append("")
    lines.append("⚠️ _请在本条消息下 **回复(Reply)** 发送后续命令。_")
    return "\n".join(lines) + _footer(result.get("run_id"))


def format_refine_reply(result: dict[str, Any]) -> str:
    if result.get("needs_clarification"):
        lines = [
            "❓ **Refine needs clarification**",
            "",
            f"> {result.get('question','(no question)')}",
            "",
            "Reply with another `@testgen refine <answer>` providing the missing info.",
        ]
        return "\n".join(lines) + _footer(result.get("run_id"))

    fr = result.get("filter_report") or {}
    summ = fr.get("summary") or {}
    n = result.get("refine_count", "?")
    lines = [
        f"✅ **Refine #{n} applied**",
        "",
        f"_{result.get('summary','(no summary)')}_  ({result.get('intent','?')})",
        f"Commit: `{(result.get('commit_sha') or '')[:10]}`",
    ]
    diff = result.get("diff_url")
    if diff:
        lines.append(f"Diff: {diff}")
    lines.append(
        f"Filter delta: {summ.get('input_count','?')} → {summ.get('output_count','?')}  •  "
        f"Pass rate: {summ.get('pass_rate','?')}"
    )
    ops = result.get("operations") or []
    if ops:
        lines.append("")
        lines.append("**Operations:**")
        for op in ops[:5]:
            lines.append(f"- `{op.get('type','?')}` `{op.get('path','?')}`")
        if len(ops) > 5:
            lines.append(f"_(…+{len(ops)-5} more)_")
    lines.append("")
    lines.append(
        "Reply `@testgen refine <more>` to keep iterating, or "
        "`@testgen finalize` when the PR looks good."
    )
    lines.append("")
    lines.append("⚠️ _请在本条消息下 **回复(Reply)** 发送后续命令。_")
    return "\n".join(lines) + _footer(result.get("run_id"))


def format_finalize_reply(result: dict[str, Any]) -> str:
    lines = [
        "🔒 **PR ready for review**",
        "",
        f"PR: {result.get('pr_url','(unknown)')}",
        f"Refines applied: {result.get('refine_count','?')}",
        f"Status: `{result.get('status','?')}`",
        "",
        "The thread is now released — `@testgen extract <Lark URL>` "
        "starts a new run here.",
    ]
    return "\n".join(lines) + _footer(result.get("run_id"))


def format_status_reply(result: dict[str, Any]) -> str:
    lines = [
        f"📋 **Run status: `{result.get('status','?')}`**",
        "",
        f"PRD: {result.get('lark_doc_url','?')}",
        f"Title: _{result.get('prd_title','(none)')}_",
        f"AC version: {result.get('acs_version','?')}  •  "
        f"AC count: {len(result.get('acs') or [])}",
        f"Refines applied: {result.get('refine_count','0')}",
    ]
    if result.get("github_pr_url"):
        lines.append(f"PR: {result['github_pr_url']}")
    if result.get("updated_at"):
        lines.append(f"Last activity: {result['updated_at']}")
    return "\n".join(lines) + _footer(result.get("run_id"))


HELP_TEXT = (
    "🤖 **AI Test Gen — commands**\n"
    "\n"
    "**── Generate Tests (Gemini, local) ──**\n"
    "- `@testgen genspec --prd <Lark URL>` — generate tests from PRD\n"
    "- `@testgen genspec --prd <URL> --design <URL>` — PRD + tech design\n"
    "- `@testgen genspec --prd <URL> --design <URL> --pr <URL>` — all sources\n"
    "- `@testgen genspec <free text>` — generate from description\n"
    "\n"
    "**── Generate Tests (Copilot Agent, GitHub async) ──**\n"
    "- `@testgen agent --prd <Lark URL>` — PRD → GitHub issue → Copilot generates tests\n"
    "- `@testgen agent --prd <URL> --endpoint /path` — specify target endpoint\n"
    "- `@testgen agent <free text>` — free text description\n"
    "\n"
    "**── Iterate ──**\n"
    "- `@testgen refine <feedback>` — regenerate with feedback, update PR\n"
    "- `@testgen status` — show current run state\n"
    "- `@testgen reset` — abandon current run\n"
    "\n"
    "**Engines:**\n"
    "• `genspec` — Gemini (LangGraph 6-agent, ~2-3 min, creates PR directly)\n"
    "• `agent` — Copilot coding agent (async, ~5-15 min, via GitHub issue)\n"
    "• `genspec --engine copilot` — Copilot CLI (local, slow, ~10-15 min)\n"
)


def format_help_reply() -> str:
    return HELP_TEXT


def format_reset_reply(result: dict[str, Any]) -> str:
    return (
        "♻️ **Run cancelled.** Start a new one with `@testgen extract <Lark URL>`."
        + _footer(result.get("run_id"))
    )


def format_unknown_reply(raw_text: str) -> str:
    snippet = (raw_text or "").strip()
    snippet = (snippet[:60] + "…") if len(snippet) > 60 else snippet
    if snippet:
        return (
            f"❓ Sorry, I didn't understand `{snippet}`. "
            "Try `@testgen help` for the list of commands."
        )
    return "❓ Sorry, I didn't understand. Try `@testgen help` for the list of commands."


def format_error_reply(code: str, message: str, run_id: Optional[str] = None) -> str:
    """Friendly translation of an APIError back into a chat reply."""
    pretty = {
        "REFINE_CAP": "❌ Refine cap reached for this run. Use `@testgen reset` to start over.",
        "QUALITY_REGRESSION": "❌ That refine would lower test quality below our floor; aborted.",
        "INVALID_STATE": f"❌ Can't do that right now — {message}",
        "NO_ACS": "❌ No ACs available yet. Run `@testgen extract <url>` first.",
        "ACTIVE_RUN_EXISTS": (
            f"⚠ {message}  \n"
            "Reply `@testgen reset` to abandon it, then re-run `@testgen extract <url>`."
        ),
        "LARK_FETCH_FAILED": f"❌ Couldn't load that Lark doc — {message}",
        "EXTRACT_FAILED": f"❌ AC extraction failed — {message}",
        "GENERATE_FAILED": f"❌ Test generation failed — {message}",
        "GITHUB_FAILED": f"❌ GitHub call failed — {message}",
        "REFINE_FAILED": f"❌ Refine failed — {message}",
        "NOT_FOUND": "❌ I don't know that run. Use `@testgen extract <url>` to start one.",
    }
    body = pretty.get(code, f"❌ Error ({code}): {message}")
    return body + _footer(run_id)


# ─────────────────────────── natural language classifier ──────────────────


def _classify_natural_language(
    text: str,
    thread_id: str,
    chat_id: str,
    store: Any,
) -> dict[str, Any]:
    """Use LLM to classify natural language intent and extract entities.

    Returns:
        {
            "intent": "generate" | "refine" | "status" | "help" | "clarify",
            "entities": {
                "prd_url": str | None,
                "design_url": str | None,
                "pr_refs": [{"repo": str, "number": int}],
                "feedback": str | None,
                "description": str | None,
                "engine": str,
            },
            "question": str | None,  # if intent=clarify
        }
    """
    from .agents.llm_client import call_agent_llm

    # Check thread context for ongoing conversations
    from .agents.bot_integration import _active_runs
    has_active_run = bool(
        _active_runs.get(thread_id) or _active_runs.get(chat_id)
    )

    system = """You are the intent classifier for a test generation bot (fprtckt service).
Given a developer's message (often in Chinese), extract structured intent.

## Intent Types:
- "generate": User wants to create new test cases (mentions PRD, PR, feature, 生成, 测试)
- "refine": User wants to improve/modify existing tests (mentions 补充, 缺少, 加上, 改一下, 不完整)
- "status": User asks about progress (进度, 跑完了吗, status)
- "help": User asks how to use the bot (怎么用, help, 帮助)
- "clarify": Critical info is missing and you need to ask (no PRD/PR/description at all)

## Entity Extraction:
- URLs containing "lark" or "larksuite" or "wiki" → prd_url (if doc/PRD) or design_url (if tech design)
- GitHub PR URLs (github.com/.../pull/N) or "#1234" or "PR 1234" → pr_refs
- Repo names like "fpr-tool", "fpr-fprtckt", "fpr-inventory", "tool repo" → repo in pr_ref
- Feedback phrases (缺少X, 加上Y, 补充Z, missing, add) → feedback text
- Feature descriptions → description

## Rules:
- If user mentions "refine" keywords AND there's an active run → intent=refine
- If user provides at least ONE of (url, pr_ref, description) → intent=generate
- If message is too vague (single word, greeting only) → intent=clarify
- Default engine is "gemini" unless user says "copilot"
- For pr_refs, use "traveloka/fpr-fprtckt" as default repo unless another is specified
- "tool repo" or "fpr-tool" → "traveloka/fpr-tool"

Output strict JSON only. No markdown."""

    user = f"""Active run in thread: {has_active_run}
Message: {text}

Extract intent and entities as JSON."""

    try:
        response = call_agent_llm(system, user)
        result = json.loads(response)
        # Ensure required fields
        result.setdefault("intent", "help")
        result.setdefault("entities", {})
        result["entities"].setdefault("pr_refs", [])
        result["entities"].setdefault("engine", "gemini")
        return result
    except (json.JSONDecodeError, Exception) as exc:
        log.warning("NL classification failed: %s, falling back to help", exc)
        # Fallback: try simple heuristic
        return _heuristic_classify(text, has_active_run)


def _heuristic_classify(text: str, has_active_run: bool) -> dict[str, Any]:
    """Simple regex-based fallback when LLM classification fails."""
    import re as _re

    entities: dict[str, Any] = {"pr_refs": [], "engine": "gemini"}
    lower = text.lower()

    # Extract URLs
    urls = _re.findall(r'https?://[^\s<>"]+', text)
    for url in urls:
        if "lark" in url or "larksuite" in url:
            if "design" in lower or "tech" in lower:
                entities["design_url"] = url
            else:
                entities["prd_url"] = url
        elif "github.com" in url and "/pull/" in url:
            match = _re.search(r'github\.com/([^/]+/[^/]+)/pull/(\d+)', url)
            if match:
                entities["pr_refs"].append({"repo": match.group(1), "number": int(match.group(2))})

    # Extract PR numbers
    pr_matches = _re.findall(r'#(\d+)', text)
    for pr_num in pr_matches:
        if not any(p["number"] == int(pr_num) for p in entities["pr_refs"]):
            entities["pr_refs"].append({"repo": "traveloka/fpr-fprtckt", "number": int(pr_num)})

    # Determine intent
    refine_keywords = ["缺少", "补充", "加上", "不完整", "missing", "add more", "refine", "改"]
    if has_active_run and any(kw in lower for kw in refine_keywords):
        entities["feedback"] = text
        return {"intent": "refine", "entities": entities}

    if urls or entities["pr_refs"] or len(text) > 20:
        entities["description"] = text
        return {"intent": "generate", "entities": entities}

    return {"intent": "clarify", "entities": entities, "question": "请提供更多信息，比如 PRD 链接、PR 号码或功能描述。"}


# ─────────────────────────── dispatch ─────────────────────────────────────


def dispatch(
    command: Command,
    thread_id: str,
    sender_open_id: str,
    *,
    chat_id: str = "",
    message_id: str = "",
    store: Any = None,
    domain_context: Optional[dict[str, Any]] = None,
) -> Reply:
    """Map a parsed command to a service helper call and produce a Reply.

    Lazy-imports :mod:`service` so a failed bot setup can't break the
    REST endpoints' import path.
    """
    from . import service  # noqa: PLC0415 — intentional lazy import

    store = store or _state["store"]
    domain_context = domain_context if domain_context is not None else _state["domain_context"]
    if store is None or domain_context is None:
        return Reply(
            text=("⚠ Bot not configured (no store / domain_context). "
                  "Check service startup logs."),
            is_error=True,
        )

    run = None  # bound to the active run (if any) once we look it up

    try:
        if command.name == "help":
            return Reply(text=format_help_reply())

        if command.name == "genspec":
            # genspec supports multiple input sources:
            #   @testgen genspec --prd <url/text> --design <url/text> --pr <url/text>
            #   @testgen genspec <free text or single URL>
            raw_arg = " ".join(command.args) if command.args else ""
            if not raw_arg:
                return Reply(
                    text=(
                        "Usage:\n"
                        "• `@testgen genspec --prd <PRD URL>`\n"
                        "• `@testgen genspec --prd <URL> --design <URL>`\n"
                        "• `@testgen genspec --prd <URL> --design <URL> --pr <URL>`\n"
                        "• `@testgen genspec <free text description>`\n\n"
                        "Runs the 6-agent LangGraph pipeline → auto-creates PR with Karate tests."
                    ),
                    is_error=True,
                )
            
            # Parse multiple --flags from raw_arg
            # Note: --pr can appear multiple times for cross-repo support
            sources = {}  # key → value (single) or key → list (for --pr)
            pr_list = []  # collect all --pr values
            engine = "gemini"  # default engine
            flags = re.split(r'--(prd|pr|design|tech|context|engine)\s+', raw_arg)
            
            if len(flags) >= 3:
                i = 1
                while i < len(flags) - 1:
                    key = flags[i]
                    value = flags[i + 1].strip()
                    if key == "engine":
                        engine = value.split()[0].lower()  # take first word only
                        # Remaining text after engine value goes back to sources
                        remainder = value[len(engine):].strip()
                        if remainder:
                            sources.setdefault("text", "")
                            sources["text"] += " " + remainder
                    elif key == "pr":
                        pr_list.append(value)
                    else:
                        normalized_key = "design" if key == "tech" else key
                        sources[normalized_key] = value
                    i += 2
                if flags[0].strip():
                    sources["text"] = flags[0].strip()
            else:
                sources["text"] = raw_arg.strip()
            
            if pr_list:
                sources["pr"] = pr_list
            
            # Determine trigger type
            if "pr" in sources:
                trigger_type = "pr"
            elif "prd" in sources:
                trigger_type = "genspec"
            else:
                trigger_type = "genspec"
            
            # Build combined input text
            input_parts = []
            if "prd" in sources:
                input_parts.append(f"[PRD]\n{sources['prd']}")
            if "design" in sources:
                input_parts.append(f"[Tech Design]\n{sources['design']}")
            if "pr" in sources:
                pr_values = sources["pr"] if isinstance(sources["pr"], list) else [sources["pr"]]
                for pr_val in pr_values:
                    input_parts.append(f"[PR]\n{pr_val}")
            if "context" in sources:
                input_parts.append(f"[Additional Context]\n{sources['context']}")
            if "text" in sources:
                input_parts.append(sources["text"])
            
            input_text = "\n\n---\n\n".join(input_parts)

            # Run pipeline async with progress updates + auto PR creation
            from .agents.bot_integration import run_agent_pipeline_async
            im_client = _im_client()

            run_agent_pipeline_async(
                input_text=input_text,
                trigger_type=trigger_type,
                chat_id=chat_id,
                message_id=message_id,
                im_client=im_client,
                thread_id=thread_id,
                engine=engine,
            )
            
            engine_label = "🧑‍💻 Copilot CLI" if engine == "copilot" else ("🤖 Copilot Agent" if engine == "copilot-agent" else "🤖 Gemini")
            source_labels = []
            for k, v in sources.items():
                if isinstance(v, list):
                    for item in v:
                        source_labels.append(f"`--{k}`: {item[:60]}...")
                else:
                    source_labels.append(f"`--{k}`: {v[:60]}...")
            return Reply(
                text=(
                    f"{engine_label} **Pipeline Launched** → will auto-create PR\n\n"
                    f"Engine: `{engine}`\n"
                    f"Mode: `{trigger_type}`\n"
                    f"Sources ({len(sources)}):\n"
                    + "\n".join(f"  • {lbl}" for lbl in source_labels) + "\n\n"
                    "Progress updates will follow in this thread."
                )
            )

        if command.name == "agent":
            # Dedicated command for Copilot coding agent (creates GitHub issue)
            raw_arg = " ".join(command.args) if command.args else ""
            if not raw_arg:
                return Reply(
                    text=(
                        "Usage:\n"
                        "• `@testgen agent --prd <Lark URL>` — PRD only\n"
                        "• `@testgen agent --prd <URL> --endpoint /calculate/connecting/agentfare`\n"
                        "• `@testgen agent <free text description>`\n\n"
                        "Creates a GitHub issue → Copilot coding agent generates tests → auto-PR.\n"
                        "Async, typically takes 5-15 min."
                    ),
                    is_error=True,
                )

            # Parse flags: --prd, --endpoint, --design, --context
            sources = {}
            endpoint_override = None
            flags = re.split(r'--(prd|pr|design|tech|context|endpoint)\s+', raw_arg)

            if len(flags) >= 3:
                i = 1
                while i < len(flags) - 1:
                    key = flags[i]
                    value = flags[i + 1].strip()
                    if key == "endpoint":
                        endpoint_override = value.split()[0]
                        remainder = value[len(endpoint_override):].strip()
                        if remainder:
                            sources.setdefault("text", "")
                            sources["text"] += " " + remainder
                    else:
                        normalized_key = "design" if key == "tech" else key
                        sources[normalized_key] = value
                    i += 2
                if flags[0].strip():
                    sources["text"] = flags[0].strip()
            else:
                sources["text"] = raw_arg.strip()

            # Determine trigger type
            trigger_type = "pr" if "pr" in sources else "genspec"

            # Build combined input text
            input_parts = []
            if "prd" in sources:
                input_parts.append(f"[PRD]\n{sources['prd']}")
            if "design" in sources:
                input_parts.append(f"[Tech Design]\n{sources['design']}")
            if "pr" in sources:
                input_parts.append(f"[PR]\n{sources['pr']}")
            if "context" in sources:
                input_parts.append(f"[Additional Context]\n{sources['context']}")
            if "text" in sources:
                input_parts.append(sources["text"])

            input_text = "\n\n---\n\n".join(input_parts)

            # Inject endpoint override hint into input text
            if endpoint_override:
                input_text = f"[Target Endpoint Override: {endpoint_override}]\n\n" + input_text

            # Run copilot-agent pipeline (creates GitHub issue)
            from .agents.bot_integration import run_agent_pipeline_async
            im_client = _im_client()

            run_agent_pipeline_async(
                input_text=input_text,
                trigger_type=trigger_type,
                chat_id=chat_id,
                message_id=message_id,
                im_client=im_client,
                thread_id=thread_id,
                engine="copilot-agent",
            )

            source_labels = [f"`--{k}`: {v[:60]}..." for k, v in sources.items()]
            ep_info = f"Endpoint: `{endpoint_override}`\n" if endpoint_override else ""
            return Reply(
                text=(
                    "🤖 **Copilot Agent — Issue Creation Started**\n\n"
                    f"{ep_info}"
                    f"Sources ({len(sources)}):\n"
                    + "\n".join(f"  • {lbl}" for lbl in source_labels) + "\n\n"
                    "Will create a GitHub issue → Copilot agent picks it up → generates tests → PR.\n"
                    "Progress updates will follow."
                )
            )

        if command.name == "refine":
            feedback = command.args[0] if command.args else ""
            if not feedback:
                return Reply(
                    text="❌ Usage: `@testgen refine <feedback>`\n"
                         "Example: `@testgen refine 不要测试金额精确值，用范围断言`",
                    is_error=True,
                )
            
            # Check for active genspec run in this thread
            from .agents.bot_integration import get_active_run, refine_and_update_pr
            active_run = get_active_run(thread_id) if thread_id else None
            if not active_run and chat_id:
                active_run = get_active_run(chat_id)
            
            if not active_run:
                return Reply(
                    text="❌ No active genspec run in this thread.\n"
                         "Use `@testgen genspec` first.",
                    is_error=True,
                )
            
            im_client = _im_client()
            refine_and_update_pr(
                thread_id=thread_id or chat_id,
                feedback=feedback,
                chat_id=chat_id,
                message_id=message_id,
                im_client=im_client,
            )
            return Reply(text="🔄 **Refining...** will update the PR when done.")

        if command.name == "status":
            from .agents.bot_integration import get_active_run
            active_run = get_active_run(thread_id) if thread_id else None
            if not active_run and chat_id:
                active_run = get_active_run(chat_id)
            if active_run:
                return Reply(
                    text=(
                        f"📋 **Current Run**\n"
                        f"- PR: {active_run.get('pr_url', 'N/A')}\n"
                        f"- Branch: `{active_run.get('branch_name', 'N/A')}`\n"
                        f"- Files: {len(active_run.get('files', []))}\n"
                        f"- Use `/refine <feedback>` to iterate"
                    )
                )
            else:
                return Reply(text="No active run in this thread. Use `genspec` to start.")

        if command.name == "reset":
            from .agents.bot_integration import _active_runs
            removed = False
            for key in [thread_id, chat_id]:
                if key and key in _active_runs:
                    del _active_runs[key]
                    removed = True
            if removed:
                return Reply(text="♻️ **Run reset.** Start a new one with `@testgen genspec`.")
            return Reply(text="No active run to reset.")

        # Route to NL if the message is clearly conversational (not a failed command attempt)
        _first_word = command.raw_text.split()[0] if command.raw_text.split() else ""
        _is_conversational = (
            len(command.raw_text.split()) >= 5
            and not _first_word.startswith("/")
            and "-" not in _first_word
            and len(_first_word) > 4
        )
        if command.name == "natural" or (command.name == UNKNOWN and _is_conversational):
            # Natural language input → use LLM to classify intent and extract entities
            nl_result = _classify_natural_language(
                text=command.raw_text,
                thread_id=thread_id,
                chat_id=chat_id,
                store=store,
            )

            intent = nl_result.get("intent", "help")
            entities = nl_result.get("entities", {})

            if intent == "generate":
                # Reconstruct as genspec and execute pipeline
                input_parts = []
                if entities.get("prd_url"):
                    input_parts.append(f"[PRD]\n{entities['prd_url']}")
                if entities.get("design_url"):
                    input_parts.append(f"[Tech Design]\n{entities['design_url']}")
                pr_refs = entities.get("pr_refs", [])
                if pr_refs:
                    for pr_ref in pr_refs:
                        repo = pr_ref.get("repo", "")
                        num = pr_ref.get("number", "")
                        input_parts.append(f"[PR]\n{repo}#{num}" if repo else f"[PR]\n#{num}")
                if entities.get("description"):
                    input_parts.append(entities["description"])
                # Fallback: use the raw text if no structured entities found
                if not input_parts:
                    input_parts.append(command.raw_text)

                input_text = "\n\n---\n\n".join(input_parts)
                trigger_type = "pr" if pr_refs else "genspec"
                engine = entities.get("engine", "gemini")

                from .agents.bot_integration import run_agent_pipeline_async
                im_client = _im_client()

                run_agent_pipeline_async(
                    input_text=input_text,
                    trigger_type=trigger_type,
                    chat_id=chat_id,
                    message_id=message_id,
                    im_client=im_client,
                    thread_id=thread_id,
                    engine=engine,
                )

                engine_label = {"copilot": "🧑‍💻 Copilot CLI", "copilot-agent": "🤖 Copilot Agent"}.get(engine, "🤖 Gemini")
                pr_labels = ', '.join(f"{p.get('repo', '')}#{p['number']}" for p in pr_refs)
                return Reply(
                    text=(
                        f"{engine_label} **Pipeline Launched** (via natural language)\n\n"
                        f"🧠 Understood:\n"
                        + (f"  • PRD: {entities.get('prd_url', 'N/A')}\n" if entities.get('prd_url') else "")
                        + (f"  • Design: {entities.get('design_url', 'N/A')}\n" if entities.get('design_url') else "")
                        + (f"  • PRs: {pr_labels}\n" if pr_refs else "")
                        + "\nProgress updates will follow in this thread."
                    )
                )

            elif intent == "refine":
                feedback_text = entities.get("feedback", command.raw_text)
                # Check if there's an active run to refine
                from .agents.bot_integration import _active_runs, refine_and_update_pr
                run_state = _active_runs.get(thread_id) or _active_runs.get(chat_id)
                if not run_state:
                    return Reply(
                        text="📝 收到反馈，但当前 thread 没有活跃的 genspec run。\n"
                             "请先用 `genspec` 生成测试，或在之前的 thread 中回复。",
                        is_error=True,
                    )
                im_client = _im_client()
                refine_and_update_pr(
                    feedback=feedback_text,
                    chat_id=chat_id,
                    message_id=message_id,
                    im_client=im_client,
                    thread_id=thread_id,
                )
                return Reply(text=f"📝 **Refining** with feedback: {feedback_text[:100]}...")

            elif intent == "clarify":
                question = nl_result.get("question", "请提供更多信息，比如 PRD 链接或 PR 号码。")
                return Reply(text=f"🤔 {question}")

            elif intent == "status":
                # Redirect to status handler
                status_cmd = Command(name="status", args=[], raw_text="status")
                return dispatch(status_cmd, thread_id, sender_open_id,
                               chat_id=chat_id, message_id=message_id,
                               store=store, domain_context=domain_context)

            else:
                return Reply(text=format_help_reply())

        # Unknown command
        if command.name == UNKNOWN:
            return Reply(text=format_unknown_reply(command.raw_text), is_error=True)

    except Exception as exc:
        log.exception("Dispatch error: %s", exc)
        return Reply(
            text=f"❌ Error: {str(exc)[:300]}",
            is_error=True,
        )


# ─────────────────────────── verification + decryption ────────────────────


class LarkVerificationError(RuntimeError):
    """Raised when an event fails URL verification or HMAC check."""


def _verify_signature(
    raw_body: bytes, headers: dict[str, str], encrypt_key: str
) -> None:
    """Lark HMAC: SHA256(timestamp + nonce + encrypt_key + body)."""
    sig = headers.get("x-lark-signature")
    if not sig:
        # Most installs leave this off; only enforce when Lark sent one.
        return
    timestamp = headers.get("x-lark-request-timestamp", "")
    nonce = headers.get("x-lark-request-nonce", "")
    payload = (timestamp + nonce + (encrypt_key or "")).encode("utf-8") + raw_body
    expected = hashlib.sha256(payload).hexdigest()
    if expected != sig:
        raise LarkVerificationError(
            f"signature mismatch (expected {expected[:8]}…, got {sig[:8]}…)"
        )


def _decrypt_event(encrypted_b64: str, encrypt_key: str) -> dict[str, Any]:
    """Lark uses AES-256-CBC with key = SHA256(encrypt_key), IV = first 16 bytes."""
    if not encrypt_key:
        raise LarkVerificationError(
            "encrypted event received but LARK_ENCRYPT_KEY is unset"
        )
    raw = base64.b64decode(encrypted_b64)
    if len(raw) < 32:
        raise LarkVerificationError("encrypted blob too short")
    iv, ct = raw[:16], raw[16:]
    if len(ct) % 16 != 0:
        raise LarkVerificationError("encrypted blob length not 16-byte aligned")
    key = hashlib.sha256(encrypt_key.encode("utf-8")).digest()

    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    decryptor = cipher.decryptor()
    plain = decryptor.update(ct) + decryptor.finalize()
    pad = plain[-1]
    if pad < 1 or pad > 16:
        raise LarkVerificationError("invalid PKCS7 padding")
    plain = plain[:-pad]
    try:
        return json.loads(plain.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise LarkVerificationError(f"decrypted blob isn't JSON: {exc}") from exc


def _envelope_to_payload(
    envelope: dict[str, Any], headers: dict[str, str], encrypt_key: str
) -> dict[str, Any]:
    """Resolve the inner payload, decrypting if necessary."""
    if "encrypt" in envelope and isinstance(envelope["encrypt"], str):
        return _decrypt_event(envelope["encrypt"], encrypt_key)
    if headers.get("lark-encrypt-type") == "1":
        # No "encrypt" field but header insists encryption is on — bail.
        raise LarkVerificationError("Lark-Encrypt-Type=1 but no 'encrypt' field in body")
    return envelope


# ─────────────────────────── event handling ───────────────────────────────


def _challenge_response(envelope: dict[str, Any], expected_token: str) -> dict[str, Any]:
    """Validate the verification token and echo the challenge."""
    token = envelope.get("token")
    if expected_token and token != expected_token:
        raise LarkVerificationError(
            f"verification token mismatch (got {token!r})"
        )
    return {"challenge": envelope.get("challenge", "")}


def _is_verification(envelope: dict[str, Any]) -> bool:
    if envelope.get("type") == "url_verification":
        return True
    # v2 schema with "header.event_type == 'url_verification'": rare
    header = envelope.get("header") or {}
    if header.get("event_type") == "url_verification":
        return True
    return False


def handle_event_sync(
    *, raw_body: bytes, headers: dict[str, str],
    verification_token: Optional[str] = None,
    encrypt_key: Optional[str] = None,
) -> tuple[dict[str, Any], Optional[dict[str, Any]]]:
    """Compute the synchronous reply and (if applicable) the work payload.

    Returns:
        (sync_reply, async_payload)

    For URL verification, ``async_payload`` is None.
    For real events, ``sync_reply`` is the {"code": 0} ack and
    ``async_payload`` carries the decrypted/verified event for the
    background dispatch loop.
    """
    expected_token = verification_token or _verification_token()
    key = encrypt_key or _encrypt_key()

    try:
        envelope = json.loads(raw_body or b"{}")
    except json.JSONDecodeError as exc:
        raise LarkVerificationError(f"non-JSON body: {exc}") from exc

    _verify_signature(raw_body, headers, key)

    payload = _envelope_to_payload(envelope, headers, key)

    if _is_verification(payload) or _is_verification(envelope):
        # Either the envelope OR the decrypted body can carry the challenge.
        target = payload if _is_verification(payload) else envelope
        return _challenge_response(target, expected_token), None

    return {"code": 0}, payload


def handle_event_async(
    payload: dict[str, Any],
    *,
    store: Any = None,
    domain_context: Optional[dict[str, Any]] = None,
    im_client: Optional[lark_im.LarkIMClient] = None,
) -> Optional[Reply]:
    """Process a real event: parse → dispatch → post the reply.

    Returns the Reply we sent (handy for tests). Returns None if we
    intentionally swallowed the event (e.g. wrong event type).
    """
    store = store or _state["store"]
    domain_context = domain_context if domain_context is not None else _state["domain_context"]
    client = im_client or _im_client()

    header = payload.get("header") or {}
    event_type = header.get("event_type")
    if event_type and event_type != "im.message.receive_v1":
        log.info("ignoring event_type=%s", event_type)
        return None

    event = payload.get("event") or payload  # tolerate flat-shape too
    message = event.get("message") or {}
    sender = event.get("sender") or {}
    sender_id = sender.get("sender_id", {}) or {}
    sender_open_id = sender_id.get("open_id", "") or sender_id.get("user_id", "")

    chat_id = message.get("chat_id", "")
    message_id = message.get("message_id", "")
    # Thread resolution for run tracking:
    # - Thread reply in regular group: root_id points to the original message
    # - Topic group: thread_id is set by Lark
    # - New top-level message: use message_id (becomes root_id for future replies)
    # This allows multiple concurrent runs in the same group chat.
    root_id = message.get("root_id") or ""
    thread_id = root_id or message.get("thread_id") or message_id or chat_id
    chat_type = message.get("chat_type", "")
    mentions = message.get("mentions") or []

    # Group chats: only react to actual @-mentions of this bot. p2p chats:
    # treat every message as a command (no mention required).
    bot_id = _bot_open_id()
    log.info(
        "handle_event_async: chat_type=%s bot_id=%r mentions=%s message_keys=%s",
        chat_type, bot_id, mentions, list(message.keys()),
    )
    if chat_type in ("group", "topic"):
        targeted_at_bot = any(
            (m.get("id") or {}).get("open_id") == bot_id for m in mentions
        ) if bot_id else bool(mentions)
        if not targeted_at_bot:
            log.info("ignoring group message that doesn't @-mention us (bot_id=%s mentions=%s)", bot_id, mentions)
            return None

    text = _extract_text(message)
    cleaned = _strip_bot_mention(text, mentions, bot_id)
    command = parse_command(cleaned, bot_id)

    reply = dispatch(
        command, thread_id=thread_id, sender_open_id=sender_open_id,
        chat_id=chat_id, message_id=message_id or "",
        store=store, domain_context=domain_context,
    )

    # Post the reply.
    #
    # Strategy: try threaded reply first (nicer UX — Lark renders it as
    # a sub-reply to the user's command). If Lark returns 230002
    # ("Bot/User can NOT be out of the chat") fall back to a fresh
    # top-level send to the same chat_id. The /reply endpoint is
    # stricter about membership state than the plain send endpoint;
    # newly-added bots routinely hit 230002 on /reply for a few seconds
    # to a few minutes even though the plain send works fine.
    log.info(
        "posting reply chat_type=%s chat_id=%s message_id=%s text_preview=%r",
        chat_type, chat_id, message_id, reply.text[:60],
    )

    def _post_reply() -> None:
        card = reply.to_lark_card()
        if message_id:
            try:
                client.send_card(
                    chat_id, card,
                    receive_id_type="chat_id",
                    reply_to_message_id=message_id,
                )
                log.info("reply via /messages/{id}/reply succeeded (card)")
                return
            except lark_im.LarkIMError as inner:
                if "230002" not in str(inner):
                    raise
                log.info(
                    "reply endpoint rejected with 230002; "
                    "falling back to fresh chat_id send (chat_id=%s)",
                    chat_id,
                )
        client.send_card(chat_id, card, receive_id_type="chat_id")
        log.info("reply via /messages?receive_id_type=chat_id succeeded (card)")

    try:
        _post_reply()
    except lark_im.LarkIMError as exc:
        log.warning(
            "failed to send reply (chat_id=%s message_id=%s): %s",
            chat_id, message_id, exc,
        )

    return reply


def handle_event(
    event_payload: dict[str, Any],
    signature_headers: dict[str, str],
    *,
    store: Any = None,
    domain_context: Optional[dict[str, Any]] = None,
    im_client: Optional[lark_im.LarkIMClient] = None,
    verification_token: Optional[str] = None,
    encrypt_key: Optional[str] = None,
) -> dict[str, Any]:
    """Synchronous one-shot handler — used by tests and by integrations
    that don't need the sub-3s ack split.

    The signature mirrors the spec; the optional kwargs are escape
    hatches so tests can inject doubles without configuring module state.
    """
    headers = {k.lower(): v for k, v in signature_headers.items()}
    raw_body = json.dumps(event_payload, ensure_ascii=False).encode("utf-8")

    sync_reply, async_payload = handle_event_sync(
        raw_body=raw_body, headers=headers,
        verification_token=verification_token, encrypt_key=encrypt_key,
    )
    if async_payload is not None:
        handle_event_async(
            async_payload,
            store=store, domain_context=domain_context, im_client=im_client,
        )
    return sync_reply


__all__ = [
    "Command", "Reply",
    "COMMAND_NAMES", "UNKNOWN", "HELP_TEXT",
    "configure", "reset_for_tests",
    "parse_command", "dispatch",
    "handle_event", "handle_event_sync", "handle_event_async",
    "format_extract_reply", "format_edit_reply", "format_clarify_reply", "format_confirm_reply", "format_refine_reply",
    "format_finalize_reply", "format_status_reply",
    "format_help_reply", "format_reset_reply", "format_unknown_reply",
    "format_error_reply",
    "LarkVerificationError",
]
