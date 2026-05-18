"""Context bundle builder — assembles the enriched context the AC extractor
prompt expects.

Used by:
  - service._create_run (Lark Bot / PM driven entry)
  - pr_analyzer.analyze_pr (GitHub Webhook / Dev PR driven entry)

The bundle structure mirrors :func:`ac_extractor.extract_acs_with_code_context`
keyword args exactly so the caller can pass ``**bundle`` straight through.

Returned bundle shape:

    {
      "code_context":    <output of CodeAnalyzer.get_code_context(focus_apis=...)>,
      "call_chains":     {api_path: trace_endpoint(...)},
      "payload_samples": {api_path: [Sample.to_prompt_dict(), ...]},
      "focus_apis":      list[str],          # the focus needles actually used
    }
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from . import code_analyzer, context_focus
from .call_chain import CallChainTracer
from .payload_samples import PayloadSampleStore

log = logging.getLogger(__name__)


def build_context_bundle(
    *,
    domain_context: dict[str, Any],
    project_root: Path,
    prd_text: str = "",
    focus_apis: list[str] | None = None,
    max_apis: int = 12,
    payload_samples_per_api: int = 1,
) -> dict[str, Any]:
    """Assemble the bundle. Returns an empty-ish dict if no code paths configured.

    Args:
        domain_context: parsed ``domain-context.yaml`` contents.
        project_root: workspace root (so wiremock samples resolve correctly).
        prd_text: PRD body; used by the heuristic focus filter when
            ``focus_apis`` is None.
        focus_apis: explicit override (e.g. from PR diff analysis). When
            provided, skips the PRD heuristic entirely.
        max_apis: hard cap on focused APIs (token budget guard).
        payload_samples_per_api: how many real payload examples to inject
            per API (1 is usually enough — they're large).
    """
    empty = {
        "code_context": None, "call_chains": {},
        "payload_samples": {}, "focus_apis": [],
    }
    code_paths = (domain_context or {}).get("code_paths") or {}
    repo_root = code_paths.get("repo_root")
    if not repo_root:
        return empty

    try:
        analyzer = code_analyzer.CodeAnalyzer(
            repo_path=repo_root, domain_context=domain_context,
        )
    except Exception:
        log.warning("build_context_bundle: analyzer init failed", exc_info=True)
        return empty

    try:
        all_apis = analyzer.discover_apis()
    except Exception:
        log.warning("build_context_bundle: discover_apis failed", exc_info=True)
        return empty

    if focus_apis is None:
        focus_apis = context_focus.derive_focus_apis(
            prd_text=prd_text or "",
            all_apis=all_apis,
            domain_context=domain_context,
            max_keep=max_apis,
        )

    try:
        code_ctx = analyzer.get_code_context(focus_apis=focus_apis or None)
    except Exception:
        log.warning("build_context_bundle: get_code_context failed", exc_info=True)
        return {**empty, "focus_apis": list(focus_apis or [])}

    # Bound code_ctx.apis to max_apis — get_code_context may return more
    # than expected if focus_apis was None or too permissive.
    if code_ctx.get("apis") and len(code_ctx["apis"]) > max_apis:
        code_ctx["apis"] = code_ctx["apis"][:max_apis]

    call_chains: dict[str, Any] = {}
    try:
        tracer = CallChainTracer(repo_root, domain_context)
        for api in code_ctx.get("apis", []):
            try:
                chain = tracer.trace_endpoint(api["source_file"], api["handler_method"])
            except Exception:
                continue
            if any(chain.values()):
                call_chains[api["path"]] = chain
    except Exception:
        log.warning("build_context_bundle: tracer failed", exc_info=True)

    payload_samples: dict[str, list[dict[str, Any]]] = {}
    try:
        store = PayloadSampleStore.from_domain_context(
            domain_context, project_root=project_root,
        )
        if store is not None:
            for api in code_ctx.get("apis", []):
                samples = store.pick(
                    api["path"], api.get("method"),
                    max_samples=payload_samples_per_api,
                )
                if samples:
                    payload_samples[api["path"]] = [
                        s.to_prompt_dict() for s in samples
                    ]
    except Exception:
        log.warning("build_context_bundle: payload pick failed", exc_info=True)

    # Load NC pricing rules knowledge layer
    rules_context = ""
    try:
        from . import rules_knowledge
        knowledge = rules_knowledge.load_rules_knowledge(domain_context)
        if knowledge["rules_by_currency"]:
            rules_context = knowledge["system_prompt_supplement"]
            log.info(
                "context_bundle: loaded rules knowledge for %d currencies",
                len(knowledge["rules_by_currency"]),
            )
    except Exception:
        log.warning("context_bundle: rules_knowledge load failed", exc_info=True)

    log.info(
        "context_bundle: %d focus, %d apis, %d call_chains, %d payload_samples",
        len(focus_apis or []), len(code_ctx.get("apis", [])),
        len(call_chains), len(payload_samples),
    )

    return {
        "code_context": code_ctx,
        "call_chains": call_chains,
        "payload_samples": payload_samples,
        "focus_apis": list(focus_apis or []),
        "rules_knowledge": rules_context,
    }


__all__ = ["build_context_bundle"]
