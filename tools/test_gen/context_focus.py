"""Context focus — pick the API subset relevant to a PRD or PR diff.

The AC extractor used to receive the full API inventory of the target
service (146 modules' worth in production). That bloats the prompt,
costs tokens, and adds noise the model has to filter. This module
narrows the inventory to the APIs the PRD/diff actually touches.

Two strategies, tried in order:

1. **Keyword heuristic** (cheap, deterministic) — extract distinctive
   tokens from the PRD (path fragments, key concepts from domain context,
   words referenced by handler names) and substring-match against API
   paths and handler names.
2. **LLM fallback** (optional) — when the heuristic returns ``< min_keep``
   APIs, ask the LLM to pick the relevant subset. Not used unless caller
   passes ``llm_callable``.

The function never returns more than ``max_keep`` APIs to bound the
prompt size.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable

log = logging.getLogger(__name__)


_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{2,}")


def derive_focus_apis(
    *,
    prd_text: str,
    all_apis: list[dict[str, Any]],
    domain_context: dict[str, Any] | None = None,
    max_keep: int = 12,
    min_keep_before_llm: int = 1,
    llm_callable: Callable[[str], list[str]] | None = None,
) -> list[str]:
    """Return a list of API path fragments to focus on.

    Args:
        prd_text: Raw PRD body text.
        all_apis: Full API inventory (``[{path, handler_method, ...}]``).
        domain_context: Optional dict; ``key_concepts`` is appended to the
            keyword pool when present.
        max_keep: Hard cap on returned items.
        min_keep_before_llm: If the heuristic returns fewer than this, try
            the LLM fallback.
        llm_callable: Optional callable that accepts a prompt and returns a
            list of API paths. When None, falls back to heuristic only.

    Returns:
        Distinct, ordered list of API path fragments. Empty list signals
        "no focus filter; use full inventory".
    """
    if not all_apis:
        return []

    keywords = _collect_keywords(prd_text, domain_context)
    if not keywords:
        log.debug("derive_focus_apis: no keywords extracted from PRD")
        return []

    matched = _match_apis(keywords, all_apis)
    log.debug(
        "derive_focus_apis: heuristic matched %d/%d APIs",
        len(matched), len(all_apis),
    )

    if len(matched) < min_keep_before_llm and llm_callable is not None:
        try:
            llm_paths = llm_callable(_build_llm_prompt(prd_text, all_apis))
            matched = [
                p for p in llm_paths
                if any(a["path"] == p or p in a["path"] for a in all_apis)
            ]
            log.debug("derive_focus_apis: LLM returned %d paths", len(matched))
        except Exception:
            log.warning("derive_focus_apis: LLM fallback failed", exc_info=True)

    # Dedupe while preserving order.
    seen: set[str] = set()
    out: list[str] = []
    for p in matched:
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
        if len(out) >= max_keep:
            break
    return out


# ───────────────────── internal ─────────────────────


def _collect_keywords(
    prd_text: str, domain_context: dict[str, Any] | None,
) -> list[str]:
    """Pull candidate match tokens from PRD + domain context."""
    if not prd_text:
        prd_text = ""
    raw_tokens = {t.lower() for t in _TOKEN_RE.findall(prd_text)}

    # Drop obvious filler.
    raw_tokens -= _STOPWORDS

    # Pull explicit API path fragments out of the PRD verbatim (these are
    # the highest-signal matches).
    explicit_paths = set(re.findall(r'/[a-zA-Z][a-zA-Z0-9/_\-{}]+', prd_text))

    # Domain key_concepts (e.g. ["fare", "tax", "campaign"]) help link
    # business terms to handler names that include those concepts.
    concepts = []
    if domain_context:
        concepts = [
            str(c).lower() for c in domain_context.get("key_concepts", []) or []
        ]

    # Order: explicit paths first, then concepts, then ad-hoc PRD tokens.
    return list(explicit_paths) + concepts + sorted(raw_tokens)


def _match_apis(
    keywords: list[str], all_apis: list[dict[str, Any]],
) -> list[str]:
    """Return API paths matched by any keyword (substring against path or
    handler_method). Preserves API ordering for stability.
    """
    out: list[str] = []
    seen: set[str] = set()
    lower_handlers = {
        a["path"]: (a.get("handler_method") or "").lower() for a in all_apis
    }
    lower_paths = {a["path"]: a["path"].lower() for a in all_apis}
    for api in all_apis:
        path = api["path"]
        if path in seen:
            continue
        path_l = lower_paths[path]
        handler_l = lower_handlers[path]
        for kw in keywords:
            kwl = kw.lower()
            if kwl and (kwl in path_l or kwl in handler_l):
                out.append(path)
                seen.add(path)
                break
    return out


def _build_llm_prompt(prd_text: str, all_apis: list[dict[str, Any]]) -> str:
    listing = "\n".join(
        f"- {a['method']} {a['path']} (handler={a.get('handler_method')})"
        for a in all_apis
    )
    return (
        "Given the PRD below, pick the API endpoints whose code is most likely "
        "to be exercised by tests for this PRD. Reply with ONLY a JSON list of "
        'API paths (e.g. ["/api/foo", "/api/bar"]). Pick 1-10 paths.\n\n'
        f"## PRD\n\"\"\"\n{prd_text}\n\"\"\"\n\n"
        f"## Candidate APIs\n{listing}\n"
    )


# Common English/CJK stopwords / framework tokens we don't want as needles.
_STOPWORDS = {
    "the", "and", "for", "with", "this", "that", "from", "into",
    "when", "then", "given", "should", "will", "should", "but", "are",
    "was", "were", "have", "has", "had", "not", "all", "any", "can",
    "use", "used", "user", "users",
    "prd", "doc", "page", "feature", "test", "tests",
    "true", "false", "null",
    "java", "spring", "boot",
}


__all__ = ["derive_focus_apis"]
