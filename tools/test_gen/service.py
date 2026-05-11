"""FastAPI service — the 6 endpoints under /v1/runs/* implementing the
focused-design spec, plus the Lark Bot callback at /lark/events.

Run locally:
    uvicorn tools.test_gen.service:app --reload --port 8088

The route handlers are intentionally thin wrappers around module-level
``_create_run`` / ``_confirm_run`` / … helpers. The Lark Bot dispatcher
imports those helpers and calls them in-process — no HTTP roundtrip —
so a single FastAPI process drives both the REST API and the chat bot.

Lark Bot commands map 1:1 onto helpers:

    @testgen extract <url>   → _create_run
    @testgen retry           → _retry_run
    @testgen confirm         → _confirm_run
    @testgen refine <text>   → _refine_run
    @testgen finalize        → _finalize_run
    @testgen status          → _get_run
    @testgen reset           → _cancel_run
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path
from typing import Any, Optional

import yaml
from fastapi import FastAPI, HTTPException, Request

# Make module-level loggers (lark_bot, lark_im, etc.) visible at INFO.
# uvicorn only configures its own loggers; without this, our diagnostic
# log.info(...) lines are swallowed by the root logger's WARNING default.
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import (
    ac_extractor,
    code_analyzer,
    github_client,
    lark_docs,
    quality_filter,
    refine_engine,
    test_generator,
)
from .state_store import RunState, StateStore

log = logging.getLogger(__name__)

# ────────────────────────────── config ───────────────────────────────────

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOMAIN_CONTEXT_PATH = PROJECT_ROOT / "domain-context.yaml"


def load_domain_context() -> dict[str, Any]:
    if not DOMAIN_CONTEXT_PATH.exists():
        return {}
    return yaml.safe_load(DOMAIN_CONTEXT_PATH.read_text()) or {}


# ─────────────────────────── state machine ────────────────────────────────

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "extracted": {"confirmed", "retrying", "cancelled"},
    "retrying":  {"extracted", "cancelled"},
    "confirmed": {"refining", "finalized", "cancelled"},
    "refining":  {"refined", "cancelled"},
    "refined":   {"refining", "finalized", "cancelled"},
    "finalized": set(),
    "cancelled": set(),
}


def assert_can_transition(state: RunState, target: str) -> None:
    allowed = ALLOWED_TRANSITIONS.get(state.status, set())
    if target not in allowed:
        raise APIError(
            "INVALID_STATE",
            f"cannot transition from {state.status!r} to {target!r}",
            status_code=409,
        )


# ─────────────────────────── error handling ───────────────────────────────


class APIError(Exception):
    """Domain-level API error — gets mapped to {error_code,message} JSON."""

    def __init__(self, code: str, message: str, *, status_code: int = 400, extra: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}


def _err_response(exc: APIError) -> JSONResponse:
    body = {"error_code": exc.code, "message": exc.message}
    if exc.extra:
        body.update(exc.extra)
    return JSONResponse(status_code=exc.status_code, content=body)


# ─────────────────────────── request models ───────────────────────────────


class CreateRunBody(BaseModel):
    lark_doc_url: str
    thread_id: Optional[str] = None
    requester: Optional[str] = None
    requirement_id: Optional[str] = Field(
        default=None,
        description=(
            "Optional override for the test directory slug. "
            "If absent, derived from PRD title (slugified)."
        ),
    )


class RefineBody(BaseModel):
    feedback_text: str
    scope: Optional[str] = None


# ─────────────────────────── helpers ───────────────────────────────


def _slugify(s: str) -> str:
    s = s.lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s or "req"


def _derive_requirement_id(state: RunState) -> str:
    """Stable per-run slug for path templating + branch naming."""
    if state.prd_title:
        slug = _slugify(state.prd_title)
        slug = re.sub(r"^(prd-|requirement-)", "", slug)
        return slug
    return state.run_id.replace("run_", "req-")


def _ensure_status(state: RunState, allowed: set[str]) -> None:
    if state.status not in allowed:
        raise APIError(
            "INVALID_STATE",
            f"action requires status in {sorted(allowed)}, current is {state.status!r}",
            status_code=409,
        )


def _load_or_404(store: StateStore, run_id: str) -> RunState:
    state = store.get(run_id)
    if state is None:
        raise HTTPException(
            status_code=404,
            detail={"error_code": "NOT_FOUND", "message": f"run {run_id!r} not found"},
        )
    return state


def _format_pr_body(state: RunState, generated: dict[str, Any], filter_report: dict[str, Any]) -> str:
    """A minimal PR body — extended PR body comes from copilot-instructions.md."""
    acs_lines = "\n".join(
        f"- [{ac['id']}] GIVEN {ac['given']} | WHEN {ac['when']} | THEN {ac['then']}"
        for ac in state.latest_acs
    )
    skipped_lines = "\n".join(
        f"- {s['ac_id']}: {s['reason']}" for s in generated.get("skipped_acs", [])
    ) or "_(none)_"
    return (
        f"## Source\n"
        f"- Lark Doc: {state.lark_doc_url}\n"
        f"- Run: `{state.run_id}`\n\n"
        f"## ACs (extracted by AI, confirmed by reviewer)\n{acs_lines}\n\n"
        f"## Skipped ACs\n{skipped_lines}\n\n"
        f"## Filter report (Generate-and-Filter)\n"
        f"- input scenarios: {filter_report['summary']['input_count']}\n"
        f"- output scenarios: {filter_report['summary']['output_count']}\n"
        f"- pass rate: {filter_report['summary']['pass_rate']}\n"
    )


# ─────────────────────────── pipeline helpers ─────────────────────────────
#
# Each ``_xxx_run`` helper is the actual business logic for one endpoint.
# Both the FastAPI route handlers below AND the Lark Bot dispatcher in
# ``lark_bot.py`` call into these — keep them framework-agnostic.


def _create_run(
    store: StateStore,
    domain_context: dict[str, Any],
    *,
    lark_doc_url: str,
    thread_id: Optional[str] = None,
    requester: Optional[str] = None,
    requirement_id: Optional[str] = None,
) -> dict[str, Any]:
    # One active run per Lark thread. The bot relies on this to map a
    # bare ``@testgen confirm`` back to the run started in the same chat.
    if thread_id:
        existing = store.find_active_run_by_thread(thread_id)
        if existing is not None:
            raise APIError(
                "ACTIVE_RUN_EXISTS",
                (
                    f"Active run {existing.run_id} in this thread "
                    f"(status={existing.status!r}). "
                    "Reset it first if you want to start over."
                ),
                status_code=409,
                extra={"existing_run_id": existing.run_id, "existing_status": existing.status},
            )

    try:
        doc = lark_docs.fetch_lark_doc(lark_doc_url)
    except lark_docs.LarkDocsError as exc:
        raise APIError("LARK_FETCH_FAILED", str(exc), status_code=400) from exc

    state = store.create(
        status="extracted",
        lark_doc_url=lark_doc_url,
        lark_doc_token=doc.get("token"),
        prd_title=doc.get("title"),
        prd_text=doc.get("raw_text"),
        thread_id=thread_id,
        requester=requester,
    )

    # Try enhanced extraction with code context if code_paths is configured
    code_context = None
    code_paths = domain_context.get("code_paths", {})
    if code_paths.get("repo_root"):
        try:
            analyzer = code_analyzer.CodeAnalyzer(
                repo_path=code_paths["repo_root"],
                domain_context=domain_context,
            )
            code_context = analyzer.get_code_context()
            log.info(
                "_create_run: code analysis found %d APIs, %d gaps",
                len(code_context.get("apis", [])),
                len(code_context.get("gaps", [])),
            )
        except Exception:
            log.warning("_create_run: code analysis failed, falling back to basic extraction", exc_info=True)

    try:
        if code_context:
            extraction = ac_extractor.extract_acs_with_code_context(doc, domain_context, code_context)
        else:
            extraction = ac_extractor.extract_acs(doc, domain_context)
    except ac_extractor.ExtractorError as exc:
        state.status = "cancelled"
        store.upsert(state)
        raise APIError("EXTRACT_FAILED", str(exc), status_code=502) from exc

    store.append_acs_version(
        state,
        acs=extraction["extracted_acs"],
        summary=extraction.get("summary", ""),
        warnings=extraction.get("warnings", []),
    )
    if requirement_id:
        state.prd_title = requirement_id
    store.upsert(state)

    return {
        "run_id": state.run_id,
        "status": state.status,
        "extracted_acs": state.latest_acs,
        "summary": extraction.get("summary", ""),
        "warnings": extraction.get("warnings", []),
        "acs_version": state.acs_version,
    }


def _retry_run(store: StateStore, domain_context: dict[str, Any], run_id: str) -> dict[str, Any]:
    state = _load_or_404(store, run_id)
    _ensure_status(state, {"extracted"})
    assert_can_transition(state, "retrying")

    state.status = "retrying"
    store.upsert(state)

    doc = {
        "title": state.prd_title,
        "raw_text": state.prd_text,
        "url": state.lark_doc_url,
        "owner": None,
    }
    try:
        extraction = ac_extractor.extract_acs(doc, domain_context)
    except ac_extractor.ExtractorError as exc:
        state.status = "extracted"
        store.upsert(state)
        raise APIError("EXTRACT_FAILED", str(exc), status_code=502) from exc

    store.append_acs_version(
        state,
        acs=extraction["extracted_acs"],
        summary=extraction.get("summary", ""),
        warnings=extraction.get("warnings", []),
    )
    state.status = "extracted"
    store.upsert(state)

    return {
        "run_id": state.run_id,
        "status": state.status,
        "extracted_acs": state.latest_acs,
        "summary": extraction.get("summary", ""),
        "warnings": extraction.get("warnings", []),
        "acs_version": state.acs_version,
    }


def _edit_ac(
    store: StateStore, run_id: str, *, ac_id: str, description: str,
) -> dict[str, Any]:
    """Edit a single AC's description before confirming.

    Only allowed in 'extracted' state. Creates a new acs_version with the
    modified AC, preserving the edit history.
    """
    state = _load_or_404(store, run_id)
    _ensure_status(state, {"extracted"})

    current_acs = [dict(a) for a in state.latest_acs]  # shallow copy each AC
    target = None
    for ac in current_acs:
        if ac.get("id", "").upper() == ac_id.upper():
            target = ac
            break
    if target is None:
        raise APIError(
            "AC_NOT_FOUND",
            f"No AC with id '{ac_id}'. Available: {[a.get('id') for a in current_acs]}",
            status_code=404,
        )

    old_gist = (target.get("then") or target.get("when") or "")[:120]
    # Update the AC description — use 'then' as the primary field
    target["then"] = description
    target["edited_by"] = "pm"

    store.append_acs_version(
        state,
        acs=current_acs,
        summary=f"PM edited {ac_id}",
        warnings=[],
    )
    store.upsert(state)

    new_gist = description[:120]
    return {
        "run_id": state.run_id,
        "ac_id": ac_id.upper(),
        "action": "updated",
        "old_gist": old_gist,
        "new_gist": new_gist,
        "acs": current_acs,
        "acs_version": state.acs_version,
    }


def _confirm_run(
    store: StateStore, domain_context: dict[str, Any], run_id: str
) -> dict[str, Any]:
    state = _load_or_404(store, run_id)
    _ensure_status(state, {"extracted"})
    assert_can_transition(state, "confirmed")

    if not state.latest_acs:
        raise APIError("NO_ACS", "no extracted ACs to confirm", status_code=409)

    requirement_id = _derive_requirement_id(state)

    try:
        generated = test_generator.generate_tests(
            confirmed_acs=state.latest_acs,
            domain_context=domain_context,
            requirement_id=requirement_id,
            prd_title=state.prd_title or "(untitled)",
        )
    except test_generator.GeneratorError as exc:
        raise APIError("GENERATE_FAILED", str(exc), status_code=502) from exc

    files = generated["files"]
    ac_to_scenario_map = generated.get("ac_to_scenario_map", {})

    kept_files, filter_report = quality_filter.run_filters(
        files,
        ac_to_scenario_map=ac_to_scenario_map,
        confirmed_acs=state.latest_acs,
    )

    gh = github_client.get_client()
    branch = f"ai-tests/req-{requirement_id}"
    title = f"[AI Tests] {requirement_id}"
    body = _format_pr_body(state, generated, filter_report)
    try:
        pr = gh.create_draft_pr(
            branch=branch, title=title, body=body, files=kept_files,
        )
    except github_client.GithubClientError as exc:
        raise APIError("GITHUB_FAILED", str(exc), status_code=502) from exc

    state.status = "confirmed"
    state.acs_confirmed = True
    state.current_files = kept_files
    state.filter_report = filter_report
    state.skipped_acs = generated.get("skipped_acs", [])
    state.ac_to_scenario_map = ac_to_scenario_map
    state.github_pr_url = pr["pr_url"]
    state.github_branch = branch
    state.github_pr_number = pr.get("pr_number")
    store.upsert(state)

    return {
        "run_id": state.run_id,
        "status": state.status,
        "pr_url": pr["pr_url"],
        "branch": branch,
        "files_count": len(kept_files),
        "filter_report": filter_report,
        "skipped_acs": state.skipped_acs,
        "ac_to_scenario_map": ac_to_scenario_map,
        "commit_sha": pr.get("commit_sha"),
    }


def _refine_run(
    store: StateStore,
    domain_context: dict[str, Any],
    run_id: str,
    *,
    feedback_text: str,
    scope: Optional[str] = None,
) -> dict[str, Any]:
    del domain_context  # refine engine pulls everything it needs from state
    state = _load_or_404(store, run_id)
    _ensure_status(state, {"confirmed", "refined"})
    assert_can_transition(state, "refining")

    state.status = "refining"
    store.upsert(state)

    try:
        result = refine_engine.refine(state, feedback=feedback_text, scope=scope)
    except refine_engine.RefineCapExceeded as exc:
        state.status = "confirmed" if state.refine_count == 0 else "refined"
        store.upsert(state)
        raise APIError("REFINE_CAP", str(exc), status_code=429) from exc
    except refine_engine.RefineQualityRegression as exc:
        state.status = "confirmed" if state.refine_count == 0 else "refined"
        store.upsert(state)
        raise APIError("QUALITY_REGRESSION", str(exc), status_code=422) from exc
    except refine_engine.RefineNeedsClarification as exc:
        state.status = "confirmed" if state.refine_count == 0 else "refined"
        store.upsert(state)
        return {
            "run_id": state.run_id,
            "status": state.status,
            "needs_clarification": True,
            "question": exc.question,
        }
    except refine_engine.RefineError as exc:
        state.status = "confirmed" if state.refine_count == 0 else "refined"
        store.upsert(state)
        raise APIError("REFINE_FAILED", str(exc), status_code=502) from exc

    gh = github_client.get_client()
    try:
        push = gh.push_files_to_branch(
            pr_number=state.github_pr_number,
            files=result["files"],
            message=f"refine #{state.refine_count + 1}: {result['summary']}",
        )
    except github_client.GithubClientError as exc:
        state.status = "confirmed" if state.refine_count == 0 else "refined"
        store.upsert(state)
        raise APIError("GITHUB_FAILED", str(exc), status_code=502) from exc

    state.refine_count += 1
    state.refine_history.append({
        "feedback": feedback_text,
        "scope": scope,
        "intent": result["intent"],
        "operations": result["operations"],
        "summary": result["summary"],
        "commit": push["commit_sha"],
    })
    state.current_files = result["files"]
    state.filter_report = result["filter_report"]
    state.status = "refined"
    store.upsert(state)

    return {
        "run_id": state.run_id,
        "status": state.status,
        "commit_sha": push["commit_sha"],
        "diff_url": push.get("diff_url"),
        "intent": result["intent"],
        "operations": result["operations"],
        "summary": result["summary"],
        "filter_report": result["filter_report"],
        "refine_count": state.refine_count,
    }


def _finalize_run(
    store: StateStore, domain_context: dict[str, Any], run_id: str
) -> dict[str, Any]:
    del domain_context
    state = _load_or_404(store, run_id)
    _ensure_status(state, {"confirmed", "refined"})
    assert_can_transition(state, "finalized")

    gh = github_client.get_client()
    try:
        res = gh.convert_to_ready(pr_number=state.github_pr_number)
    except github_client.GithubClientError as exc:
        raise APIError("GITHUB_FAILED", str(exc), status_code=502) from exc

    state.status = "finalized"
    store.upsert(state)
    # Releasing the thread lets the same chat start a new run via @testgen extract.
    if state.thread_id:
        store.release_thread(state.thread_id)
    return {
        "run_id": state.run_id,
        "status": state.status,
        "pr_url": res["pr_url"],
        "is_draft": res.get("is_draft", False),
        "refine_count": state.refine_count,
    }


def _get_run(store: StateStore, run_id: str) -> dict[str, Any]:
    state = _load_or_404(store, run_id)
    return state.to_public()


def _cancel_run(store: StateStore, run_id: str) -> dict[str, Any]:
    """Used by the bot's `reset` command. No corresponding REST endpoint
    in Phase 1 — the bot is the only caller."""
    state = _load_or_404(store, run_id)
    if state.status in {"finalized", "cancelled"}:
        # Still release the thread so a fresh extract can land here.
        if state.thread_id:
            store.release_thread(state.thread_id)
        return {"run_id": state.run_id, "status": state.status, "already_terminal": True}

    state.status = "cancelled"
    store.upsert(state)
    if state.thread_id:
        store.release_thread(state.thread_id)
    return {"run_id": state.run_id, "status": state.status, "already_terminal": False}


def _analyze_code(domain_context: dict[str, Any]) -> dict[str, Any]:
    """Run the Code Analyzer to scan APIs and generate a gap report."""
    code_paths = domain_context.get("code_paths", {})
    repo_root = code_paths.get("repo_root", "")
    if not repo_root:
        raise APIError("NO_CODE_PATHS", "code_paths.repo_root not configured in domain-context.yaml")

    analyzer = code_analyzer.CodeAnalyzer(
        repo_path=repo_root,
        domain_context=domain_context,
    )
    report = analyzer.generate_gap_report()
    return {"report": report}


# ─────────────────────────── app + DI ───────────────────────────────


def create_app(*, db_path: Optional[Path] = None) -> FastAPI:
    """Factory. Tests inject their own db_path so they don't share state.db."""

    domain_context = load_domain_context()
    store = StateStore(db_path)

    app = FastAPI(
        title="AI Test Gen POC",
        version="0.3.0",
        description=(
            "FastAPI service implementing the AI Testing focused-design spec: "
            "Lark PRD → ACs → Karate tests → Draft PR → refine → finalize. "
            "Now with a Lark Bot front-end at /lark/events."
        ),
    )
    app.state.store = store
    app.state.domain_context = domain_context

    @app.exception_handler(APIError)
    async def _on_api_error(_request: Request, exc: APIError) -> JSONResponse:
        return _err_response(exc)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {
            "status": "ok",
            "mock_llm": str(int(os.environ.get("POC_FAKE_LLM") == "1")),
            "mock_github": str(int(os.environ.get("POC_FAKE_GITHUB") == "1")),
            "fixture_prd": str(int(os.environ.get("POC_USE_FIXTURE_PRD") == "1")),
            "fake_lark_im": str(int(os.environ.get("POC_FAKE_LARK_IM") == "1")),
        }

    # ─────────── REST routes (thin wrappers around the helpers) ───────────

    @app.post("/v1/runs", status_code=201)
    def create_run(body: CreateRunBody) -> dict[str, Any]:
        return _create_run(
            store, domain_context,
            lark_doc_url=body.lark_doc_url,
            thread_id=body.thread_id,
            requester=body.requester,
            requirement_id=body.requirement_id,
        )

    @app.post("/v1/runs/{run_id}/retry")
    def retry_extract(run_id: str) -> dict[str, Any]:
        return _retry_run(store, domain_context, run_id)

    @app.post("/v1/runs/{run_id}/confirm")
    def confirm_and_generate(run_id: str) -> dict[str, Any]:
        return _confirm_run(store, domain_context, run_id)

    @app.post("/v1/runs/{run_id}/refine")
    def refine_run(run_id: str, body: RefineBody) -> dict[str, Any]:
        return _refine_run(
            store, domain_context, run_id,
            feedback_text=body.feedback_text, scope=body.scope,
        )

    @app.post("/v1/runs/{run_id}/finalize")
    def finalize(run_id: str) -> dict[str, Any]:
        return _finalize_run(store, domain_context, run_id)

    @app.get("/v1/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        return _get_run(store, run_id)

    @app.get("/v1/analyze")
    def analyze_code() -> dict[str, Any]:
        return _analyze_code(domain_context)

    # ─────────── Lark Bot callback ───────────

    @app.post("/lark/events")
    async def lark_events(request: Request) -> JSONResponse:
        # Imported lazily so a misconfigured bot doesn't crash app startup.
        from . import lark_bot
        import logging as _logging
        _log = _logging.getLogger(__name__)

        raw_body = await request.body()
        _log.info("lark_events: received %d bytes", len(raw_body))
        try:
            sync_reply, async_payload = lark_bot.handle_event_sync(
                raw_body=raw_body,
                headers={k.lower(): v for k, v in request.headers.items()},
            )
        except lark_bot.LarkVerificationError as exc:
            _log.warning("lark_events: verification failed: %s", exc)
            # Bad token / bad signature / bad encryption — Lark wants 401.
            return JSONResponse(
                status_code=401,
                content={"error_code": "VERIFICATION_FAILED", "message": str(exc)},
            )

        _log.info("lark_events: sync_reply=%s async_payload=%s",
                   sync_reply, "present" if async_payload else "None")

        if async_payload is not None:
            # Real event: long-running work happens after we ACK so the
            # callback returns inside Lark's 3s SLO. The reply lands in
            # the chat once handle_event_async finishes.
            #
            # ``handle_event_async`` is a *sync* function (the pipeline
            # underneath is synchronous httpx + sklearn). Bouncing it
            # through ``asyncio.to_thread`` avoids freezing the event
            # loop while the LLM call is in flight.
            async def _run_in_background(payload: dict[str, Any]) -> None:
                _log.info("lark_events: background task started")
                try:
                    await asyncio.to_thread(
                        lark_bot.handle_event_async,
                        payload,
                        store=store,
                        domain_context=domain_context,
                    )
                    _log.info("lark_events: background task completed")
                except Exception:  # pragma: no cover - defensive
                    _logging.getLogger(__name__).exception(
                        "lark bot async dispatch crashed"
                    )

            try:
                asyncio.create_task(_run_in_background(async_payload))
            except RuntimeError:
                # No running loop (rare; only inside non-async tests).
                lark_bot.handle_event_async(
                    async_payload,
                    store=store,
                    domain_context=domain_context,
                )

        # Lark expects 200 with the verification challenge or {} ack.
        return JSONResponse(status_code=200, content=sync_reply)

    return app


# Module-level singleton for `uvicorn tools.test_gen.service:app`.
app = create_app()


__all__ = [
    "app", "create_app", "APIError",
    "_create_run", "_retry_run", "_confirm_run",
    "_refine_run", "_finalize_run", "_get_run", "_cancel_run",
]
