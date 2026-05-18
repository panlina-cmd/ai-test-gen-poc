"""Render :func:`pr_analyzer.analyze_pr` output as a Markdown PR comment.

The rendered comment carries a sticky marker line so successive runs on
the same PR update the existing comment instead of appending. The marker
is also returned by :data:`COMMENT_MARKER` so callers can pass it to
``github_client.upsert_pr_comment``.
"""
from __future__ import annotations

from typing import Any

COMMENT_MARKER = "<!-- ai-test-gen:pr-report -->"


def format_pr_report(analysis: dict[str, Any]) -> str:
    """Return the full Markdown body for the PR comment.

    The output is structured in 5 sections, any of which collapses to a
    single line when there is nothing to report — that keeps the comment
    compact for trivial PRs while still showing the bot ran.
    """
    pr = analysis.get("pr") or {}
    head = pr.get("head_sha") or ""
    head_short = head[:7] if head else "?"

    parts: list[str] = [
        COMMENT_MARKER,
        f"### AI PR Analysis — `{pr.get('title', '(no title)')}`",
        _meta_line(pr),
        "",
        _section_changed_apis(analysis),
        _section_call_chain(analysis),
        _section_prd_consistency(analysis),
        _section_suggested_acs(analysis),
        _section_coverage_gaps(analysis),
        _section_errors(analysis),
        _footer(head_short),
    ]
    return "\n".join(p for p in parts if p is not None).rstrip() + "\n"


# ─────────────────────── sections ───────────────────────


def _meta_line(pr: dict[str, Any]) -> str:
    bits = []
    if pr.get("pr_url"):
        bits.append(f"[#{pr.get('number')}]({pr['pr_url']})")
    elif pr.get("number"):
        bits.append(f"#{pr['number']}")
    if pr.get("branch"):
        bits.append(f"branch `{pr['branch']}`")
    if pr.get("head_sha"):
        bits.append(f"head `{pr['head_sha'][:7]}`")
    return " · ".join(bits) if bits else ""


def _section_changed_apis(analysis: dict[str, Any]) -> str:
    apis = analysis.get("affected_apis") or []
    if not apis:
        return "**Changed APIs:** _none detected_"
    lines = ["**Changed APIs**"]
    for a in apis:
        lines.append(
            f"- `{a['method']} {a['path']}` — handler `{a.get('handler_method', '?')}` "
            f"(`{a.get('source_file', '?')}`)"
        )
    return "\n".join(lines)


def _section_call_chain(analysis: dict[str, Any]) -> str:
    apis = analysis.get("affected_apis") or []
    chains = analysis.get("call_chains") or {}
    if not apis or not chains:
        return ""
    lines = ["", "**Call chain (one hop downstream)**", "```"]
    for a in apis:
        chain = chains.get(a["path"])
        if not chain:
            continue
        lines.append(f"{a['method']} {a['path']}")
        lines.append(f"  -> {_short_class(a.get('source_file', ''))}.{a.get('handler_method', '?')}()")
        for svc in chain.get("service_calls", [])[:5]:
            lines.append(f"    -> {svc['class']}.{svc['method']}()")
        for fe in chain.get("feign_calls", [])[:5]:
            target = fe.get("target_service") or "?"
            lines.append(f"    => [Feign] {fe['class']} -> {target}")
        for rp in chain.get("repository_calls", [])[:5]:
            lines.append(f"    => [DB] {rp['class']}.{rp['method']}()")
        lines.append("")
    lines.append("```")
    return "\n".join(lines)


def _section_prd_consistency(analysis: dict[str, Any]) -> str:
    extraction = analysis.get("extraction") or {}
    prd_url = analysis.get("prd_url")
    prd_title = analysis.get("prd_title")
    if not prd_url:
        return "\n**PRD ⇄ Code Consistency:** _no PRD URL found in PR body_"

    inconsistencies = extraction.get("prd_code_inconsistencies") or []
    head = f"\n**PRD ⇄ Code Consistency** ([{prd_title or 'PRD'}]({prd_url}))"
    if not inconsistencies:
        return f"{head}\n- ✅ no inconsistencies detected"
    lines = [head]
    for inc in inconsistencies:
        sev = inc.get("severity", "?")
        icon = {"high": "🔴", "medium": "🟡", "low": "🟢"}.get(str(sev).lower(), "⚠️")
        lines.append(
            f"- {icon} `{inc.get('ac_id', '?')}` — PRD says: "
            f"{inc.get('prd_says', '')}; code does: {inc.get('code_does', '')}"
        )
    return "\n".join(lines)


def _section_suggested_acs(analysis: dict[str, Any]) -> str:
    acs = analysis.get("acs") or []
    if not acs:
        return ""
    lines = [
        "",
        "**Suggested ACs** "
        "(run `@testgen generate` on this PR to create tests)",
    ]
    for ac in acs[:8]:
        prefix = "🧪" if ac.get("source") == "code_analysis" else "📋"
        lines.append(
            f"- {prefix} `{ac['id']}` — **Given** {ac.get('given', '')} "
            f"**When** {ac.get('when', '')} **Then** {ac.get('then', '')} "
            f"_(confidence={ac.get('confidence', '?')}, type={ac.get('test_type', '?')})_"
        )
    if len(acs) > 8:
        lines.append(f"- ... and {len(acs) - 8} more")
    return "\n".join(lines)


def _section_coverage_gaps(analysis: dict[str, Any]) -> str:
    extraction = analysis.get("extraction") or {}
    code_context = (extraction or {}).get("code_context")  # rarely embedded
    # Fall back to deriving gaps from affected_apis vs absence of coverage
    # in the inline code_context (when present).
    affected = analysis.get("affected_apis") or []
    if not affected:
        return ""
    # We don't have coverage info on the affected-API objects; reach into
    # extraction.code_context if it was injected by the caller; otherwise
    # skip the section to avoid claiming gaps we can't prove.
    if not code_context:
        return ""
    covered = {c["api_path"] for c in code_context.get("coverage", [])}
    gaps = [a for a in affected if a["path"] not in covered]
    if not gaps:
        return "\n**Coverage:** ✅ all changed APIs have existing tests"
    lines = ["", "**Coverage Gaps** (changed APIs with no existing tests)"]
    for g in gaps:
        lines.append(f"- `{g['method']} {g['path']}`")
    return "\n".join(lines)


def _section_errors(analysis: dict[str, Any]) -> str:
    errors = analysis.get("errors") or []
    if not errors:
        return ""
    lines = ["", "<details><summary>⚠️ analysis warnings</summary>", ""]
    for e in errors:
        lines.append(f"- {e}")
    lines.append("</details>")
    return "\n".join(lines)


def _footer(head_short: str) -> str:
    return (
        f"\n---\n_Generated by ai-test-gen at PR head `{head_short}`. "
        "Reply `@testgen analyze` to re-run, `@testgen generate` to create tests._"
    )


# ─────────────────────── helpers ───────────────────────


def _short_class(source_file: str) -> str:
    if not source_file:
        return "?"
    name = source_file.rsplit("/", 1)[-1]
    return name.removesuffix(".java")


__all__ = ["format_pr_report", "COMMENT_MARKER"]
