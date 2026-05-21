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
    "extract",
    "analyze",
    "retry",
    "clarify",
    "edit",
    "confirm",
    "refine",
    "finalize",
    "status",
    "help",
    "reset",
    "genrules",
    "genspec",
    "regression",
    "replay",
    "agent",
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
    "**── PRD → Karate tests workflow ──**\n"
    "- `@testgen extract <Lark URL> [--pr <num>]` — start a new run; pull ACs from the PRD\n"
    "- `@testgen retry` — re-run AC extraction\n"
    "- `@testgen clarify <instruction>` — modify ACs using natural language\n"
    "- `@testgen confirm` — generate Karate tests, open Draft PR\n"
    "- `@testgen refine <feedback>` — apply reviewer feedback to the PR\n"
    "- `@testgen finalize` — convert Draft PR to Ready for review\n"
    "- `@testgen status` — show the current state\n"
    "- `@testgen reset` — abandon the current run\n"
    "\n"
    "**── YAML Spec generation (design doc §5/§8) ──**\n"
    "- `@testgen genspec <Lark PRD URL>` — generate feature test YAML spec "
    "(verify_requirement + regression + boundary scenarios)\n"
    "- `@testgen regression [endpoint]` — generate regression YAML spec "
    "(replay + snapshot assertions from recorded traffic)\n"
    "- `@testgen regression --full [--api <filter>]` — AI-powered full regression "
    "(analyzes real seeds, generates comprehensive test scenarios via LLM)\n"
    "- `@testgen regression --full --pr` — same as above + creates PR in fpr-fprtckt\n"
    "- `@testgen genrules <CURRENCY>` — generate NC pricing rules test cases\n"
    "\n"
    "**── Other ──**\n"
    "- `@testgen analyze` — scan codebase for API coverage gaps\n"
    "- `@testgen help` — this message\n"
    "\n"
    "Each thread holds at most one active run (extract→finalize workflow).\n"
    "genspec / regression / genrules are one-shot — no active run needed."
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

        if command.name == "analyze":
            result = service._analyze_code(domain_context)
            return Reply(text=format_analyze_reply(result))

        if command.name == "extract":
            raw_arg = command.args[0] if command.args else ""
            url, pr_number, repo = _parse_extract_args(raw_arg)
            if not url:
                return Reply(
                    text=(
                        "❌ Missing URL. Use `@testgen extract <Lark URL> "
                        "[--pr <number> | --pr <owner/repo#number>]`."
                    ),
                    is_error=True,
                )
            # Auto-reset existing run in this thread so user doesn't have to manually reset
            if thread_id:
                existing = store.find_active_run_by_thread(thread_id)
                if existing is not None:
                    log.info("auto-resetting run %s for new extract in thread %s", existing.run_id, thread_id)
                    service._cancel_run(store, existing.run_id)
            result = service._create_run(
                store, domain_context,
                lark_doc_url=url, thread_id=thread_id,
                requester=sender_open_id,
                pr_number=pr_number, repo=repo,
            )
            return format_extract_reply(result)

        if command.name == "genrules":
            raw_arg = command.args[0] if command.args else ""
            result = service._generate_rules_tests(
                store, domain_context, currency=raw_arg, thread_id=thread_id,
            )
            return Reply(text=result["reply_text"], run_id=result.get("run_id"))

        if command.name == "genspec":
            # genspec <Lark URL> [--pr <diff_text>]
            raw_arg = command.args[0] if command.args else ""
            if not raw_arg:
                return Reply(
                    text="Usage: `@testgen genspec <Lark PRD URL>`\n"
                         "Generates a YAML test spec from the PRD.",
                    is_error=True,
                )
            url, _, _ = _parse_extract_args(raw_arg)
            if not url:
                url = raw_arg.strip()
            result = service._generate_feature_spec(
                store, domain_context, lark_doc_url=url, thread_id=thread_id,
            )
            return Reply(text=result["reply_text"])

        if command.name == "regression":
            # regression [--api <filter>] [--full] [--pr]
            # --full: uses real seeds + LLM to generate comprehensive regression spec
            # --pr: also creates a PR in fpr-fprtckt with the generated spec
            # Without --full: uses the old rule-based spec generator
            raw_arg = command.args[0] if command.args else ""

            use_full = "--full" in raw_arg
            create_pr = "--pr" in raw_arg
            raw_arg_clean = raw_arg.replace("--full", "").replace("--pr", "").strip()

            # Parse --api flag
            api_filter = ""
            if "--api" in raw_arg_clean:
                parts = re.split(r'--api\s+', raw_arg_clean)
                if len(parts) > 1:
                    api_filter = parts[1].strip()
            else:
                api_filter = raw_arg_clean

            if use_full:
                from tools.test_gen.replay.full_regression import run_full_regression
                try:
                    report = run_full_regression(
                        api_filter=api_filter if api_filter else None,
                        create_pr=create_pr,
                    )
                    if len(report) > 3500:
                        summary = report[:3500] + "\n\n... (truncated, full report saved to /tmp/full-regression-spec.md)"
                    else:
                        summary = report
                    return Reply(text=summary)
                except Exception as e:
                    return Reply(text=f"❌ **Full Regression Failed**\n```\n{e}\n```")
            else:
                result = service._generate_regression_spec(
                    store, domain_context,
                    endpoint_filter=api_filter,
                    thread_id=thread_id,
                )
                return Reply(text=result["reply_text"])

        if command.name == "replay":
            # replay --pr <pr_url_or_context> [--api <endpoint_filter>]
            # Runs the seed replay regression pipeline
            raw_arg = command.args[0] if command.args else ""
            from tools.test_gen.replay.regression_pipeline import run_regression_pipeline

            # Parse flags: --pr and --api
            pr_context = ""
            api_filter = ""
            parts = re.split(r'--(pr|api)\s+', raw_arg)
            for i in range(1, len(parts) - 1, 2):
                flag, value = parts[i], parts[i + 1].strip()
                if flag == "pr":
                    pr_context = value
                elif flag == "api":
                    api_filter = value

            try:
                report = run_regression_pipeline(
                    pr_context=pr_context if pr_context else None,
                    api_filter=api_filter if api_filter else None,
                )
                # Truncate if too long for Lark message
                if len(report) > 3500:
                    summary = report[:3500] + "\n\n... (truncated, full report in CI)"
                else:
                    summary = report
                return Reply(text=summary)
            except Exception as e:
                return Reply(text=f"❌ **Replay Pipeline Failed**\n```\n{e}\n```")

        if command.name == "agent":
            # agent supports multiple input sources:
            #   @testgen agent --prd <url/text> --design <url/text> --pr <url/text>
            #   @testgen agent <free text>
            raw_arg = " ".join(command.args) if command.args else ""
            if not raw_arg:
                return Reply(
                    text=(
                        "Usage:\n"
                        "• `@testgen agent <free text description>`\n"
                        "• `@testgen agent --prd <PRD URL or text>`\n"
                        "• `@testgen agent --pr <PR URL or description>`\n"
                        "• `@testgen agent --design <Tech Design URL or text>`\n\n"
                        "可组合多个来源:\n"
                        "• `@testgen agent --prd <PRD> --design <Tech Design> --pr <PR>`\n\n"
                        "Runs the 6-agent LangGraph pipeline:\n"
                        "Planner → Context → Generator → Reviewer → Executor → Quality Gate"
                    ),
                    is_error=True,
                )
            
            # Parse multiple --flags from raw_arg
            sources = {}
            # Split on --(flag) boundaries — works even without space before --
            flags = re.split(r'--(prd|pr|design|tech|context)\s+', raw_arg)
            # flags = ['', 'prd', 'value1', 'design', 'value2', ...]
            # First element is anything before the first flag (usually empty)
            
            if len(flags) >= 3:
                # Skip the first element (pre-flag text, usually empty)
                i = 1
                while i < len(flags) - 1:
                    key = flags[i]
                    value = flags[i + 1].strip()
                    # Normalize --tech to --design
                    normalized_key = "design" if key == "tech" else key
                    sources[normalized_key] = value
                    i += 2
                # If there was text before the first flag, add as context
                if flags[0].strip():
                    sources["text"] = flags[0].strip()
            else:
                # No flags matched — treat entire input as free text
                sources["text"] = raw_arg.strip()
            
            # Determine trigger type (priority: pr > prd > design > text)
            if "pr" in sources:
                trigger_type = "pr"
            elif "prd" in sources:
                trigger_type = "genspec"
            else:
                trigger_type = "genspec"
            
            # Build combined input text with clear section markers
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

            # Run pipeline async with progress updates
            from .agents.bot_integration import run_agent_pipeline_async
            im_client = _im_client()

            run_agent_pipeline_async(
                input_text=input_text,
                trigger_type=trigger_type,
                chat_id=chat_id,
                message_id=message_id,
                im_client=im_client,
            )
            
            # Build launch summary
            source_labels = [f"`--{k}`: {v[:60]}..." for k, v in sources.items()]
            return Reply(
                text=(
                    "🤖 **Agent Pipeline Launched**\n\n"
                    f"Mode: `{trigger_type}`\n"
                    f"Sources ({len(sources)}):\n"
                    + "\n".join(f"  • {lbl}" for lbl in source_labels) + "\n\n"
                    "Progress updates will follow in this thread."
                )
            )

        # Every other command needs an active run for this thread.
        # In regular groups, thread replies may have root_id instead of
        # thread_id; both extract and confirm see thread_id=chat_id.
        # Also try chat_id as fallback for thread lookup.
        if thread_id:
            run = store.find_active_run_by_thread(thread_id)
        if run is None and chat_id and chat_id != thread_id:
            run = store.find_active_run_by_thread(chat_id)
        # Last resort: match by sender — handles the case where user sends
        # a follow-up as a new top-level message instead of replying in-thread.
        if run is None and sender_open_id:
            run = store.find_active_run_by_requester(sender_open_id, chat_id)
            if run:
                log.info(
                    "matched run %s via sender fallback (sender=%s, thread_id=%s)",
                    run.run_id, sender_open_id, thread_id,
                )
        if run is None and command.name != "unknown":
            log.info(
                "no active run found for thread_id=%s chat_id=%s sender=%s",
                thread_id, chat_id, sender_open_id,
            )
            return Reply(
                text=(
                    "❌ No active run in this thread. "
                    "Start one with `@testgen extract <Lark URL>`."
                ),
                is_error=True,
            )

        if command.name == "retry":
            result = service._retry_run(store, domain_context, run.run_id)
            return format_extract_reply(result)

        if command.name == "clarify":
            pm_text = command.args[0] if command.args else ""
            if not pm_text:
                return Reply(
                    text="❌ Usage: `@testgen clarify <instruction>`\n"
                         "Example: `@testgen clarify 加一个边界场景：金额为0时应返回400`",
                    is_error=True,
                )
            result = service._clarify_acs(store, domain_context, run.run_id, pm_text=pm_text)
            return Reply(text=format_clarify_reply(result), run_id=result.get("run_id"))

        if command.name == "edit":
            raw_arg = command.args[0] if command.args else ""
            # Parse "AC2 new description" → ac_id="AC2", description="new description"
            edit_parts = raw_arg.split(maxsplit=1)
            ac_id = edit_parts[0].upper() if edit_parts else ""
            description = edit_parts[1].strip() if len(edit_parts) > 1 else ""
            if not ac_id or not description:
                return Reply(
                    text="❌ Usage: `@testgen edit AC<N> <new description>`\n"
                         "Example: `@testgen edit AC2 The system should return 400 for invalid input`",
                    is_error=True,
                )
            result = service._edit_ac(store, run.run_id, ac_id=ac_id, description=description)
            return Reply(text=format_edit_reply(result), run_id=result.get("run_id"))

        if command.name == "confirm":
            result = service._confirm_run(store, domain_context, run.run_id)
            return Reply(text=format_confirm_reply(result), run_id=result.get("run_id"))

        if command.name == "refine":
            feedback = command.args[0] if command.args else ""
            if not feedback:
                return Reply(
                    text="❌ Missing feedback. Use `@testgen refine <what to change>`.",
                    is_error=True,
                )
            result = service._refine_run(
                store, domain_context, run.run_id,
                feedback_text=feedback,
            )
            return Reply(text=format_refine_reply(result), run_id=result.get("run_id"))

        if command.name == "finalize":
            result = service._finalize_run(store, domain_context, run.run_id)
            return Reply(text=format_finalize_reply(result), run_id=result.get("run_id"))

        if command.name == "status":
            result = service._get_run(store, run.run_id)
            return Reply(text=format_status_reply(result), run_id=result.get("run_id"))

        if command.name == "reset":
            result = service._cancel_run(store, run.run_id)
            return Reply(text=format_reset_reply(result), run_id=result.get("run_id"))

        # command.name == "unknown" or anything else
        return Reply(text=format_unknown_reply(command.raw_text), is_error=True)

    except service.APIError as exc:
        run_id = run.run_id if run is not None else None
        return Reply(
            text=format_error_reply(exc.code, exc.message, run_id=run_id),
            is_error=True,
            run_id=run_id,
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
