"""Refine engine — implements POST /v1/runs/{id}/refine.

Flow:
    1. Render `refine.j2` with PRD + confirmed ACs + current files
       + refine_history + new feedback.
    2. Call LLM; expect {intent, operations, summary} JSON.
    3. If intent == 'CLARIFY', short-circuit and ask the PM.
    4. Otherwise apply the operations (ADD / PATCH / DELETE) to the
       current file list.
    5. Re-run the 3-layer quality filter on the result. If pass_rate
       drops below 0.5 we abort and raise — refine should never make
       the PR worse.
    6. Push a new commit on the existing branch and update state.

Operations vocabulary:
    {type: ADD,    path, content,                          # new file
     search_marker?: '<insert-after-last-scenario>'|'literal-text'}
    {type: PATCH,  path, search, replace}
    {type: DELETE, path}

The `<insert-after-last-scenario>` marker means: append the new content
after the last `Scenario:` block in the existing file, preserving the
file's existing trailing newline. This keeps refine deterministic when
the LLM doesn't quote a literal anchor string.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

import jinja2

from . import llm, quality_filter
from .state_store import RunState

PROMPTS_DIR = Path(__file__).parent / "prompts"
TEMPLATE_NAME = "refine.j2"
DEFAULT_REFINE_CAP = int(__import__("os").environ.get("POC_REFINE_CAP", "10"))
QUALITY_FLOOR = 0.5


class RefineError(RuntimeError):
    """Domain errors. Subclasses encode the specific failure mode."""


class RefineCapExceeded(RefineError):
    pass


class RefineQualityRegression(RefineError):
    pass


class RefineNeedsClarification(RefineError):
    """Soft error — the LLM asked for clarification, not really a failure."""

    def __init__(self, question: str):
        super().__init__(question)
        self.question = question


# ───────────────────────────── prompt + LLM call ─────────────────────────


def render_prompt(state: RunState, *, feedback: str, scope: Optional[str] = None) -> str:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(PROMPTS_DIR)),
        autoescape=False,
        keep_trailing_newline=True,
    )
    tmpl = env.get_template(TEMPLATE_NAME)
    return tmpl.render(
        prd_title=state.prd_title or "(unknown)",
        prd_text=state.prd_text or "",
        confirmed_acs=state.latest_acs,
        skipped_acs=state.skipped_acs,
        current_files=state.current_files,
        refine_history=state.refine_history,
        feedback=feedback,
        scope=scope or "",
    )


# ───────────────────────────── operation application ────────────────────

_LITERAL_INSERT_LAST = "<insert-after-last-scenario>"
_SCENARIO_HEADER_RE = re.compile(r"^\s*Scenario(?:\s+Outline)?:", re.MULTILINE)


def apply_operations(
    files: list[dict[str, str]],
    operations: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Pure function: produce the new file list given operations.

    Order matters; operations are applied in the order the LLM emits them.
    """
    by_path: dict[str, dict[str, str]] = {f["path"]: dict(f) for f in files}

    for op in operations:
        op_type = (op.get("type") or "").upper()
        path = op.get("path")
        if not path:
            raise RefineError(f"operation missing 'path': {op!r}")

        if op_type == "ADD":
            content = op.get("content", "")
            marker = op.get("search_marker")
            if path not in by_path:
                # creating a brand-new file
                by_path[path] = {"path": path, "content": content}
                continue
            existing = by_path[path]["content"]
            if not marker or marker == _LITERAL_INSERT_LAST:
                appended = _append_after_last_scenario(existing, content)
                by_path[path]["content"] = appended
            else:
                if marker not in existing:
                    raise RefineError(
                        f"ADD marker {marker!r} not found in {path}"
                    )
                idx = existing.index(marker) + len(marker)
                by_path[path]["content"] = existing[:idx] + content + existing[idx:]

        elif op_type == "PATCH":
            search = op.get("search", "")
            replace = op.get("replace", "")
            if path not in by_path:
                raise RefineError(f"PATCH on unknown file: {path}")
            existing = by_path[path]["content"]
            if search not in existing:
                raise RefineError(
                    f"PATCH search text not found in {path}: {search[:80]!r}"
                )
            by_path[path]["content"] = existing.replace(search, replace, 1)

        elif op_type == "DELETE":
            by_path.pop(path, None)

        else:
            raise RefineError(f"unknown operation type: {op_type!r}")

    return list(by_path.values())


def _append_after_last_scenario(existing: str, new_chunk: str) -> str:
    """Splice `new_chunk` after the last `Scenario:` block in `existing`.

    If the file has no scenarios yet, just append at EOF.
    """
    if not _SCENARIO_HEADER_RE.search(existing):
        if not existing.endswith("\n"):
            existing = existing + "\n"
        return existing + new_chunk

    # Find the very end of the file content (after the last scenario's
    # last non-empty line). Simplest reliable approach: append at EOF
    # with at most one blank line.
    if not existing.endswith("\n"):
        existing = existing + "\n"
    if not new_chunk.startswith("\n"):
        new_chunk = "\n" + new_chunk
    return existing + new_chunk


# ───────────────────────────── orchestration ─────────────────────────────


def refine(
    state: RunState,
    *,
    feedback: str,
    scope: Optional[str] = None,
    refine_cap: int = DEFAULT_REFINE_CAP,
    target_repo: Optional[Path] = None,
) -> dict[str, Any]:
    """Drive a refine round end-to-end. Mutates `state` in place.

    Caller is responsible for:
        - persisting `state` to the StateStore after this returns
        - calling github_client.push_files_to_branch with the resulting
          files (we don't want this module to know about github)

    Returns:
        dict ready to ship as the /refine response body.
    """
    if state.refine_count >= refine_cap:
        raise RefineCapExceeded(
            f"refine cap {refine_cap} reached for run {state.run_id}"
        )

    prompt = render_prompt(state, feedback=feedback, scope=scope)
    response = llm.call_llm(prompt, step="refine")

    intent = (response.get("intent") or "").upper()
    if intent == "CLARIFY":
        raise RefineNeedsClarification(
            response.get("question") or response.get("summary") or "needs clarification"
        )

    operations = response.get("operations") or []
    if not operations:
        raise RefineError("refine response had no operations")

    new_files = apply_operations(state.current_files, operations)

    filtered_files, filter_report = quality_filter.run_filters(
        new_files,
        ac_to_scenario_map=state.ac_to_scenario_map,
        confirmed_acs=state.latest_acs,
        target_repo=target_repo,
    )
    if filter_report["summary"]["pass_rate"] < QUALITY_FLOOR:
        raise RefineQualityRegression(
            f"pass_rate {filter_report['summary']['pass_rate']} < floor {QUALITY_FLOOR}; aborting refine"
        )

    return {
        "intent": intent,
        "operations": operations,
        "summary": response.get("summary", ""),
        "files": filtered_files,
        "filter_report": filter_report,
    }


__all__ = [
    "refine",
    "apply_operations",
    "render_prompt",
    "RefineError",
    "RefineCapExceeded",
    "RefineQualityRegression",
    "RefineNeedsClarification",
]
