"""PR-driven entry orchestrator (05-14 Workflow 2).

Given a GitHub PR number, builds the same enriched-context bundle that
the Lark Bot flow uses — but seeded by the PR diff rather than the PRD.
Optionally fetches the linked PRD from the PR body and runs the AC
extractor in PR-aware mode, returning the data structure the PR Reporter
renders into a Markdown comment.

Public API:

    analysis = analyze_pr(repo=..., pr_number=..., domain_context=...)

Returns:

    {
      "pr":             {number, title, branch, head_sha, base_sha, pr_url, body},
      "changed_files":  [{filename, status, patch}],
      "affected_apis":  [{path, method, handler_method, source_file}],
      "call_chains":    {api_path: chain},
      "payload_samples":{api_path: [sample_dict]},
      "prd_url":        Optional[str],
      "prd_title":      Optional[str],
      "acs":            Optional[list],           # only when PRD fetched + extracted
      "extraction":     Optional[dict],           # raw extractor result (incl. warnings,
                                                  # prd_code_inconsistencies, affected_apis)
      "errors":         list[str],
    }
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import (
    ac_extractor,
    context_builder,
    github_client,
    lark_docs,
)
from .call_chain import CallChainTracer
from .code_analyzer import CodeAnalyzer

log = logging.getLogger(__name__)


# Diff header for a per-file hunk:  diff --git a/x/y.java b/x/y.java
_DIFF_FILE_HEADER_RE = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.MULTILINE)

# Lark URL in PR body — wiki or docx.
_LARK_URL_RE = re.compile(
    r"https?://[\w\-.]*larksuite\.com/(?:wiki|docx|doc)/[\w\-]+",
)


@dataclass
class _AffectedApi:
    path: str
    method: str
    handler_method: str
    source_file: str


# ─────────────────────── public ───────────────────────


def analyze_pr(
    *,
    repo: str | None = None,
    pr_number: int,
    domain_context: dict[str, Any],
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Run the full PR analysis pipeline. ``repo`` is informational only —
    the active :class:`github_client` already targets a specific repo.
    """
    del repo  # currently unused; kept for forward-compat API ergonomics
    errors: list[str] = []
    project_root = project_root or Path(__file__).resolve().parents[2]

    gh = github_client.get_client()
    try:
        pr_info = gh.get_pr(pr_number=pr_number)
    except github_client.GithubClientError as exc:
        return {
            "pr": {"number": pr_number},
            "changed_files": [], "affected_apis": [],
            "call_chains": {}, "payload_samples": {},
            "prd_url": None, "prd_title": None,
            "acs": None, "extraction": None,
            "errors": [f"get_pr failed: {exc}"],
        }

    changed_files = pr_info.get("files") or []
    try:
        diff = gh.get_pr_diff(pr_number=pr_number)
    except github_client.GithubClientError as exc:
        diff = ""
        errors.append(f"get_pr_diff failed: {exc}")

    # 1. Map changed files to known controllers/services.
    code_paths = (domain_context or {}).get("code_paths") or {}
    repo_root = code_paths.get("repo_root")
    affected_files = _collect_changed_paths(changed_files, diff)

    analyzer = None
    affected_apis: list[_AffectedApi] = []
    if repo_root:
        try:
            analyzer = CodeAnalyzer(
                repo_path=repo_root, domain_context=domain_context,
            )
            apis = analyzer.discover_apis()
            tracer = CallChainTracer(repo_root, domain_context)
            affected_apis = _map_files_to_apis(affected_files, apis, tracer)
        except Exception as exc:
            errors.append(f"code analysis failed: {exc}")

    # 2. Build the context bundle scoped to those APIs (or PRD as a backup).
    prd_url = _first_lark_url(pr_info.get("body") or "")
    prd_doc: dict[str, Any] | None = None
    if prd_url:
        try:
            prd_doc = lark_docs.fetch_lark_doc(prd_url)
        except Exception as exc:
            errors.append(f"PRD fetch failed: {exc}")
            prd_doc = None

    focus = [a.path for a in affected_apis]
    bundle = context_builder.build_context_bundle(
        domain_context=domain_context,
        project_root=project_root,
        prd_text=(prd_doc or {}).get("raw_text", "") if prd_doc else "",
        focus_apis=focus or None,
    )

    extraction = None
    acs = None
    if prd_doc and bundle.get("code_context"):
        try:
            extraction = ac_extractor.extract_acs_with_code_context(
                prd_doc,
                domain_context,
                bundle["code_context"],
                call_chains=bundle.get("call_chains"),
                payload_samples=bundle.get("payload_samples"),
                focus_apis=bundle.get("focus_apis"),
                pr_diff=_trim_diff(diff),
            )
            acs = extraction.get("extracted_acs")
        except ac_extractor.ExtractorError as exc:
            errors.append(f"AC extraction failed: {exc}")
        except Exception as exc:
            errors.append(f"AC extraction crashed: {exc}")

    return {
        "pr": {
            "number": pr_info.get("number"),
            "title": pr_info.get("title"),
            "branch": pr_info.get("branch"),
            "head_sha": pr_info.get("head_sha"),
            "base_sha": pr_info.get("base_sha"),
            "pr_url": pr_info.get("pr_url"),
            "body": pr_info.get("body", ""),
        },
        "changed_files": changed_files,
        "affected_apis": [a.__dict__ for a in affected_apis],
        "call_chains": bundle.get("call_chains") or {},
        "payload_samples": bundle.get("payload_samples") or {},
        "prd_url": prd_url,
        "prd_title": (prd_doc or {}).get("title") if prd_doc else None,
        "acs": acs,
        "extraction": extraction,
        "errors": errors,
    }


# ─────────────────────── helpers ───────────────────────


def _collect_changed_paths(
    changed_files: list[dict[str, Any]], diff: str,
) -> set[str]:
    """Union of files from PR-files API + parsed diff header lines."""
    paths: set[str] = set()
    for f in changed_files or []:
        name = f.get("filename")
        if name:
            paths.add(name)
    for m in _DIFF_FILE_HEADER_RE.finditer(diff or ""):
        paths.add(m.group(2))
    return paths


def _map_files_to_apis(
    changed_paths: set[str],
    apis: list[dict[str, Any]],
    tracer: CallChainTracer | None = None,
) -> list[_AffectedApi]:
    """Return APIs touched by the changed files.

    An API is "affected" when any of these match a changed path:
      1. The API's own ``source_file`` (direct hit on an annotated interface
         or self-contained controller).
      2. The controller class that ``implements`` that interface — looked
         up via :meth:`CallChainTracer.implementations_index`.

    Suffix matching is used so a PR-files-API entry like ``deep/X.java``
    matches a discovered ``X.java`` and vice versa.
    """
    if not apis or not changed_paths:
        return []

    impl_to_iface: dict[str, str] = {}
    iface_to_impl: dict[str, str] = {}
    if tracer is not None:
        try:
            for iface, impl_path in tracer.implementations_index().items():
                iface_to_impl[iface] = impl_path
                impl_to_iface[impl_path] = iface
        except Exception:
            log.debug("_map_files_to_apis: tracer.implementations_index failed",
                      exc_info=True)

    def _suffix_match(a: str, b: str) -> bool:
        return a == b or a.endswith(b) or b.endswith(a)

    matched: dict[tuple[str, str], _AffectedApi] = {}
    for api in apis:
        src = api.get("source_file") or ""
        if not src:
            continue
        # Candidate source paths to compare with the PR's changed paths.
        candidates = {src}

        # Resolve API interface → implementing Controller.
        iface_name = Path(src).stem  # works for PricingApi -> "PricingApi"
        impl = iface_to_impl.get(iface_name)
        if impl:
            candidates.add(impl)

        for ch in changed_paths:
            ch_norm = ch.lstrip("./")
            if any(_suffix_match(c, ch_norm) for c in candidates):
                key = (api["path"], api["method"])
                if key in matched:
                    continue
                matched[key] = _AffectedApi(
                    path=api["path"],
                    method=api["method"],
                    handler_method=api.get("handler_method", ""),
                    source_file=src,
                )
                break
    return list(matched.values())


def _first_lark_url(text: str) -> str | None:
    if not text:
        return None
    m = _LARK_URL_RE.search(text)
    return m.group(0) if m else None


def _trim_diff(diff: str, max_chars: int = 8000) -> str:
    """Cap PR diff length so the prompt doesn't balloon. We keep the
    leading hunks (which usually contain the most-relevant signal) and
    note the truncation explicitly."""
    if not diff or len(diff) <= max_chars:
        return diff or ""
    return diff[:max_chars] + f"\n... [diff truncated, total {len(diff)} chars]"


__all__ = ["analyze_pr"]
