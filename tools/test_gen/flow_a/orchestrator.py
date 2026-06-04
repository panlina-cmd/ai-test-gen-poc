"""Flow A Orchestrator — End-to-end AI test generation within a PR.

Uses the existing LangGraph 6-agent pipeline (planner → context → generator
→ reviewer → executor → quality_gate) with self-review loops for high-quality
spec generation. Enriches input with:
  - PRD content fetched from Lark wiki URL in PR body
  - Wiremock seed traffic (real recorded request/response pairs)
  - Architecture knowledge (knowledge/ module)
  - PR diff (summarized per-module for large PRs)
  - Domain invariants from domain-context.yaml

Three entry points:
  generate_spec(pr_number) → run pipeline, commit YAML spec, post PR comment
  approve_spec(pr_number)  → read spec from PR, convert to .feature, commit
  refine_spec(pr_number, feedback) → re-run pipeline with feedback, re-commit
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Optional

import yaml

from .. import github_client, lark_im, lark_docs, pr_analyzer
from .spec_to_karate import convert_spec_to_karate

log = logging.getLogger(__name__)

SPEC_COMMENT_MARKER = "<!-- ai-test-gen:spec-review -->"
SPEC_FILE_DIR = "service-test/src/test/java/fprtckt/ai-generated"


def generate_spec(
    *,
    pr_number: int = 0,
    pr_refs: Optional[list[dict[str, Any]]] = None,
    domain_context: dict[str, Any],
    project_root: Optional[Path] = None,
    lark_chat_id: Optional[str] = None,
) -> dict[str, Any]:
    """Analyze PR(s) and generate a YAML test spec via the multi-agent pipeline.

    Supports single PR (legacy) or multiple PRs across repos.

    Args:
        pr_number: Legacy single PR number (used if pr_refs not provided)
        pr_refs: List of {"repo": str, "number": int} for multi-PR support
        domain_context: Domain configuration from domain-context.yaml
        project_root: Project root path
        lark_chat_id: Optional Lark chat for notifications

    Returns: {"spec_path": str, "pr_comment_id": int, "spec": dict, "pipeline_state": dict}
    """
    gh = github_client.get_client()
    project_root = project_root or Path(__file__).resolve().parents[3]

    # Normalize pr_refs (backward compat with single pr_number)
    if not pr_refs:
        default_repo = os.environ.get("POC_GITHUB_REPO", "traveloka/fpr-fprtckt")
        pr_refs = [{"repo": default_repo, "number": pr_number}]
    primary_pr = pr_refs[0]
    pr_number = primary_pr["number"]

    # 1. Get primary PR info (for branch, body, title)
    pr_info = gh.get_pr(pr_number=pr_number)
    branch = pr_info.get("branch", "")
    pr_body = pr_info.get("body", "") or ""
    pr_title = pr_info.get("title", "")

    # 2. Fetch diffs from ALL PRs (cross-repo support)
    diff_parts = []
    for ref in pr_refs:
        ref_repo = ref["repo"]
        ref_num = ref["number"]
        try:
            if ref_repo == gh.repo_name:
                pr_diff = gh.get_pr_diff(pr_number=ref_num)
                ref_pr_info = pr_info if ref_num == pr_number else gh.get_pr(pr_number=ref_num)
            else:
                pr_diff = _fetch_cross_repo_diff(ref_repo, ref_num)
                ref_pr_info = {"files": []}
            module_summary = _summarize_diff_by_module(pr_diff, ref_pr_info.get("files", []))
            diff_parts.append(f"### {ref_repo} PR #{ref_num}\n{module_summary}")
        except Exception as exc:
            log.warning("Failed to fetch diff for %s#%d: %s", ref_repo, ref_num, exc)
            diff_parts.append(f"### {ref_repo} PR #{ref_num}\n(failed to fetch: {exc})")

    diff_summary = "\n\n".join(diff_parts)

    # 3. Fetch PRD from Lark wiki URL in PR body
    prd_content = _fetch_prd_content(pr_body)

    # 4. Load relevant wiremock seed traffic
    primary_diff = gh.get_pr_diff(pr_number=pr_number) if pr_refs else ""
    seeds_text = _load_seed_traffic(primary_diff, domain_context, project_root)

    # 4b. Load existing test patterns for reference
    existing_patterns = _load_existing_test_patterns(diff_summary, project_root)

    # 5. Build rich input for the pipeline
    pipeline_input = _build_pipeline_input(
        pr_number=pr_number,
        pr_title=pr_title,
        pr_body=pr_body,
        prd_content=prd_content,
        diff_summary=diff_summary,
        seeds_text=seeds_text,
        domain_context=domain_context,
        existing_patterns=existing_patterns,
    )

    # 6. Run LangGraph pipeline (with real-time Lark progress if configured)
    notify_chat_id = lark_chat_id or domain_context.get("lark_notification", {}).get("chat_id", "")
    pipeline_state = _run_langgraph_pipeline(
        input_text=pipeline_input,
        trigger_type="pr",
        lark_chat_id=notify_chat_id,
    )

    # 7. Parse YAML spec from pipeline output
    spec_yaml = pipeline_state.get("spec_yaml", "")
    spec = _parse_spec_yaml(spec_yaml)

    # 8. Commit spec to PR branch
    spec_path = f"{SPEC_FILE_DIR}/pr-{pr_number}/spec.yaml"
    gh.push_files_to_branch(
        pr_number=pr_number,
        files=[{"path": spec_path, "content": spec_yaml}],
        message=f"[AI Test Gen] Add test spec for PR #{pr_number}",
    )

    # 9. Post PR comment with pipeline metrics
    comment_body = _format_spec_comment(
        spec, pr_number, spec_path, pipeline_state=pipeline_state,
    )
    comment_result = gh.add_pr_comment(pr_number=pr_number, body=comment_body)

    # 10. Lark notification (optional — auto-detect from domain_context if not passed)
    notify_chat_id = lark_chat_id or domain_context.get("lark_notification", {}).get("chat_id", "")
    if notify_chat_id:
        # Get PR author for @mention
        pr_author = pr_info.get("user", {}).get("login", "") if isinstance(pr_info.get("user"), dict) else ""
        _send_lark_notification(
            chat_id=notify_chat_id,
            pr_number=pr_number,
            pr_url=pr_info.get("pr_url", ""),
            spec=spec,
            pipeline_state=pipeline_state,
            pr_author=pr_author,
            domain_context=domain_context,
        )

    return {
        "spec_path": spec_path,
        "pr_comment_id": comment_result.get("comment_id"),
        "spec": spec,
        "branch": branch,
        "pipeline_state": pipeline_state,
    }


def approve_spec(
    *,
    pr_number: int,
    domain_context: dict[str, Any],
) -> dict[str, Any]:
    """Read the committed spec and generate Karate .feature files.

    1. Fetch spec.yaml from PR branch
    2. Convert to .feature + data files
    3. Commit generated test files to PR branch
    4. Update PR comment with status

    Returns: {"feature_path": str, "data_files": list, "files_committed": int}
    """
    gh = github_client.get_client()

    # 1. Read spec from the PR branch
    spec_path = f"{SPEC_FILE_DIR}/pr-{pr_number}/spec.yaml"
    pr_info = gh.get_pr(pr_number=pr_number)
    branch = pr_info.get("branch", "")

    spec_content = gh.get_file_content(branch=branch, path=spec_path)
    spec = yaml.safe_load(spec_content)

    # 2. Convert to Karate
    result = convert_spec_to_karate(spec, pr_number=pr_number)
    feature_file = result["feature_file"]
    data_files = result["data_files"]

    # 3. Commit all files
    all_files = [feature_file] + data_files
    gh.push_files_to_branch(
        pr_number=pr_number,
        files=[{"path": f["path"], "content": f["content"]} for f in all_files],
        message=f"[AI Test Gen] Generate Karate tests from approved spec (PR #{pr_number})",
    )

    # 4. Post update comment
    update_body = (
        f"{SPEC_COMMENT_MARKER}\n"
        f"### ✅ Tests Generated\n\n"
        f"Karate test files committed to this PR:\n"
        f"- `{feature_file['path']}`\n"
        f"- {len(data_files)} data file(s)\n\n"
        f"CI will automatically run these tests. Check the **AI Integration Test** card below for results."
    )
    gh.add_pr_comment(pr_number=pr_number, body=update_body)

    return {
        "feature_path": feature_file["path"],
        "data_files": [f["path"] for f in data_files],
        "files_committed": len(all_files),
        "head_sha": pr_info.get("head_sha", ""),
    }


def run_tests(
    *,
    pr_number: int,
    domain_context: dict[str, Any],
    mode: str = "existing-ci",
) -> dict[str, Any]:
    """Trigger AI-generated test execution and report results.

    Modes:
      - "local": Run Karate locally via gradle (for local demo)
      - "existing-ci": Tests auto-run via push trigger in fpr-fprtckt's ai-test-run.yml
                       or existing ci_test.yaml (synchronize event)

    After local tests complete, creates a GitHub Check Run card with results.

    Returns: {"conclusion": str, "total": int, "passed": int, "failed": int, "check_id": int}
    """
    from .check_reporter import report_test_results

    gh = github_client.get_client()
    pr_info = gh.get_pr(pr_number=pr_number)
    head_sha = pr_info.get("head_sha", "")

    if mode == "local":
        results = _run_tests_locally(pr_number, domain_context)
    elif mode == "existing-ci":
        # The ai-test-run.yml in fpr-fprtckt auto-triggers on push to ai-generated/**
        # It creates its own Check Run and PR comment — no action needed from us
        log.info("Tests will run via ai-test-run.yml (triggered by push to ai-generated/ path)")
        results = {
            "total": 0,
            "passed": 0,
            "failed": 0,
            "scenarios": [],
            "note": (
                "Tests triggered automatically by fpr-fprtckt's ai-test-run.yml workflow. "
                "The commit to service-test/src/test/java/fprtckt/ai-generated/ triggers the push event. "
                "Results will appear as 'AI Integration Test' Check Run on the PR."
            ),
        }
    else:
        raise ValueError(f"Unknown test mode: {mode}. Use 'local' or 'existing-ci'.")

    # Report results if we ran tests locally and have actual data
    if results.get("total", 0) > 0 and head_sha:
        report = report_test_results(
            head_sha=head_sha,
            pr_number=pr_number,
            results=results,
        )
        results["check_id"] = report.get("check_id")
        results["conclusion"] = report["conclusion"]

    return results


def _run_tests_locally(pr_number: int, domain_context: dict[str, Any]) -> dict[str, Any]:
    """Run Karate tests locally using gradle."""
    import subprocess
    from pathlib import Path
    from .karate_result_parser import parse_karate_junit_xml

    service_test_dir = Path(
        domain_context.get("code_paths", {}).get("repo_root", "")
    ) / "service-test"

    if not service_test_dir.exists():
        # Try to find it relative to this project
        candidate = Path(__file__).resolve().parents[4] / "fpr-fprtckt" / "service-test"
        if candidate.exists():
            service_test_dir = candidate
        else:
            return {"total": 0, "passed": 0, "failed": 0, "scenarios": [],
                    "error": f"service-test dir not found: {service_test_dir}"}

    log.info("Running Karate tests locally in %s", service_test_dir)

    try:
        result = subprocess.run(
            ["./gradlew", "test",
             "-Dkarate.env=stg",
             "-Dkarate.options=--tags @ai-generated",
             "--no-daemon"],
            cwd=service_test_dir,
            capture_output=True,
            text=True,
            timeout=300,
        )
        log.info("Gradle exit code: %d", result.returncode)
    except subprocess.TimeoutExpired:
        return {"total": 0, "passed": 0, "failed": 0, "scenarios": [],
                "error": "Karate test execution timed out (5 min)"}
    except FileNotFoundError:
        return {"total": 0, "passed": 0, "failed": 0, "scenarios": [],
                "error": "gradlew not found in service-test directory"}

    # Parse results from build output
    junit_dir = service_test_dir / "build" / "test-results" / "test"
    if junit_dir.exists():
        xml_files = list(junit_dir.glob("*.xml"))
        if xml_files:
            return parse_karate_junit_xml(xml_files[0])

    # Fallback: check karate-reports
    karate_json = service_test_dir / "build" / "karate-reports" / "karate-summary-json.txt"
    if karate_json.exists():
        from .karate_result_parser import parse_karate_json_summary
        return parse_karate_json_summary(karate_json)

    return {"total": 0, "passed": 0, "failed": 0, "scenarios": [],
            "error": f"No test results found. Gradle output: {result.stdout[-500:]}"}


def refine_spec(
    *,
    pr_number: int,
    feedback: str,
    domain_context: dict[str, Any],
    project_root: Optional[Path] = None,
) -> dict[str, Any]:
    """Regenerate spec incorporating developer feedback via the pipeline.

    1. Fetch current spec + PR context
    2. Re-run LangGraph pipeline with current spec + feedback as input
    3. Commit updated spec
    4. Post updated PR comment

    Returns: {"spec_path": str, "spec": dict, "pipeline_state": dict}
    """
    gh = github_client.get_client()
    project_root = project_root or Path(__file__).resolve().parents[3]

    spec_path = f"{SPEC_FILE_DIR}/pr-{pr_number}/spec.yaml"
    pr_info = gh.get_pr(pr_number=pr_number)
    branch = pr_info.get("branch", "")
    pr_body = pr_info.get("body", "") or ""

    # 1. Read current spec
    current_spec_content = gh.get_file_content(branch=branch, path=spec_path)

    # 2. Build refined input incorporating feedback + original context
    pr_diff = gh.get_pr_diff(pr_number=pr_number)
    diff_summary = _summarize_diff_by_module(pr_diff, pr_info.get("files", []))
    prd_content = _fetch_prd_content(pr_body)
    seeds_text = _load_seed_traffic(pr_diff, domain_context, project_root)

    refine_input = (
        f"## Refinement Request\n\n"
        f"The previous spec below needs to be improved based on developer feedback.\n\n"
        f"### Developer Feedback\n{feedback}\n\n"
        f"### Previous Spec\n```yaml\n{current_spec_content}\n```\n\n"
        f"### PR Context\n"
        f"PR #{pr_number}: {pr_info.get('title', '')}\n\n"
    )
    if prd_content:
        refine_input += f"### PRD\n{prd_content[:10000]}\n\n"
    if diff_summary:
        refine_input += f"### Code Changes\n{diff_summary}\n\n"
    if seeds_text:
        refine_input += f"### Seed Traffic\n{seeds_text}\n\n"

    # 3. Run LangGraph pipeline
    pipeline_state = _run_langgraph_pipeline(
        input_text=refine_input,
        trigger_type="pr",
    )

    new_yaml = pipeline_state.get("spec_yaml", "")
    new_spec = _parse_spec_yaml(new_yaml)

    # 4. Commit updated spec
    gh.push_files_to_branch(
        pr_number=pr_number,
        files=[{"path": spec_path, "content": new_yaml}],
        message=f"[AI Test Gen] Refine spec based on feedback (PR #{pr_number})",
    )

    # 5. Post comment
    comment_body = _format_spec_comment(
        new_spec, pr_number, spec_path, refined=True, pipeline_state=pipeline_state,
    )
    gh.add_pr_comment(pr_number=pr_number, body=comment_body)

    return {"spec_path": spec_path, "spec": new_spec, "pipeline_state": pipeline_state}


# ─────────────────────── pipeline runner ───────────────────────


def _run_langgraph_pipeline(
    *,
    input_text: str,
    trigger_type: str,
    lark_chat_id: str = "",
) -> dict[str, Any]:
    """Run the LangGraph 6-agent pipeline with real-time Lark progress updates.

    If lark_chat_id is provided, streams each node's completion to Lark.
    Falls back to direct spec_generator call if langgraph is not installed.
    """
    try:
        from ..agents.pipeline import build_pipeline, PipelineState
    except ImportError as exc:
        log.warning("LangGraph not available (%s), falling back to direct generation", exc)
        return _fallback_direct_generation(input_text)

    try:
        graph = build_pipeline()
        app = graph.compile()

        initial_state: PipelineState = {
            "trigger_type": trigger_type,
            "input_text": input_text,
            "review_round": 0,
            "quality_gate_round": 0,
            "progress": [],
        }

        # Set up Lark progress streaming if chat_id available
        im_client = None
        if lark_chat_id:
            try:
                im_client = lark_im.LarkIMClient()
                im_client.send_text(
                    lark_chat_id,
                    "🚀 **AI Test Gen Pipeline Started**\n"
                    f"Trigger: `{trigger_type}`\n"
                    f"Input: {input_text[:150]}...",
                    receive_id_type="chat_id",
                )
            except Exception as exc:
                log.warning("Lark initial notification failed: %s", exc)
                im_client = None

        # Stream execution — send progress for each node
        final_state: dict[str, Any] = dict(initial_state)
        for event in app.stream(initial_state):
            node_name = list(event.keys())[0]
            node_output = event[node_name]
            final_state.update(node_output)

            # Send latest progress message to Lark
            progress = node_output.get("progress", [])
            if progress and im_client and lark_chat_id:
                latest_msg = progress[-1]
                try:
                    im_client.send_text(
                        lark_chat_id,
                        latest_msg,
                        receive_id_type="chat_id",
                    )
                except Exception as exc:
                    log.debug("Lark progress send failed: %s", exc)

        log.info(
            "Pipeline complete: quality=%s coverage=%s confidence=%s review_rounds=%s",
            final_state.get("quality_verdict"),
            final_state.get("coverage_score"),
            final_state.get("confidence_score"),
            final_state.get("review_round"),
        )
        return final_state

    except Exception as exc:
        log.error("LangGraph pipeline failed: %s, falling back to direct generation", exc)
        return _fallback_direct_generation(input_text)


def _fallback_direct_generation(input_text: str) -> dict[str, Any]:
    """Fallback: use spec_generator directly if LangGraph is unavailable."""
    from .. import spec_generator

    spec_result = spec_generator.generate_feature_spec(
        prd_text=input_text[:8000],
        seeds=[],
        pr_diff="",
        domain_context={},
    )
    return {
        "spec_yaml": spec_result.get("yaml_str", ""),
        "quality_verdict": "FALLBACK",
        "coverage_score": 0,
        "confidence_score": 0,
        "review_round": 0,
        "progress": ["⚠️ Used fallback (direct generation) — LangGraph unavailable"],
    }


# ─────────────────────── context enrichment ───────────────────────


def _fetch_cross_repo_diff(repo: str, pr_number: int) -> str:
    """Fetch PR diff from a different repo using PyGithub or gh CLI."""
    import subprocess
    try:
        result = subprocess.run(
            ["gh", "pr", "diff", str(pr_number), "--repo", repo],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode == 0:
            return result.stdout
        log.warning("gh pr diff failed for %s#%d: %s", repo, pr_number, result.stderr[:200])
        return f"(diff unavailable: {result.stderr[:100]})"
    except Exception as exc:
        log.warning("Cross-repo diff fetch failed for %s#%d: %s", repo, pr_number, exc)
        return f"(diff unavailable: {exc})"


def _load_existing_test_patterns(diff_summary: str, project_root: Path) -> str:
    """Load existing .feature scenario names from the test directory as reference context.

    Examines the diff to identify affected endpoints, then loads scenario names
    from those endpoint directories.
    """
    import re as _re

    service_test_dir = project_root / "service-test" / "src" / "test" / "java" / "fprtckt"
    if not service_test_dir.exists():
        # Try code_paths.repo_root from domain context
        alt_root = Path(os.path.expanduser("~/IdeaProjects/fpr-fprtckt"))
        service_test_dir = alt_root / "service-test" / "src" / "test" / "java" / "fprtckt"
        if not service_test_dir.exists():
            return ""

    # Find feature files in fprtckt test dirs (excluding ai-generated)
    patterns = []
    feature_files = list(service_test_dir.glob("**/*.feature"))
    feature_files = [f for f in feature_files if "ai-generated" not in str(f)]

    # Extract scenario names from each file (max 2000 chars total)
    total_chars = 0
    MAX_CHARS = 2000

    for feat_file in sorted(feature_files)[:20]:  # limit to 20 files
        rel_path = feat_file.relative_to(service_test_dir)
        scenarios = []
        try:
            content = feat_file.read_text(errors="ignore")
            for line in content.split("\n"):
                line = line.strip()
                if line.startswith("Scenario:") or line.startswith("Scenario Outline:"):
                    name = line.split(":", 1)[1].strip()
                    scenarios.append(name)
        except Exception:
            continue

        if not scenarios:
            continue

        section = f"### {rel_path.parts[0]}/ ({len(scenarios)} scenarios)\n"
        section += "\n".join(f"- {s}" for s in scenarios[:15])
        if len(scenarios) > 15:
            section += f"\n- ... and {len(scenarios) - 15} more"
        section += "\n"

        if total_chars + len(section) > MAX_CHARS:
            break
        patterns.append(section)
        total_chars += len(section)

    return "\n".join(patterns) if patterns else ""


def _fetch_prd_content(pr_body: str) -> str:
    """Extract Lark wiki URL from PR body and fetch the PRD document content."""
    import re
    lark_url_re = re.compile(
        r"https?://[\w\-.]*larksuite\.com/(?:wiki|docx|doc)/[\w\-]+"
    )
    match = lark_url_re.search(pr_body)
    if not match:
        return ""

    url = match.group(0)
    try:
        doc = lark_docs.fetch_lark_doc(url)
        raw_text = doc.get("raw_text", "")
        title = doc.get("title", "")
        log.info("Fetched PRD '%s' from %s (%d chars)", title, url, len(raw_text))
        # Truncate very large PRDs but keep more than before
        if len(raw_text) > 15000:
            return f"[PRD: {title}]\n{raw_text[:15000]}\n\n...(truncated, {len(raw_text)} total chars)"
        return f"[PRD: {title}]\n{raw_text}"
    except Exception as exc:
        log.warning("Failed to fetch PRD from %s: %s", url, exc)
        return ""


def _load_seed_traffic(
    pr_diff: str, domain_context: dict[str, Any], project_root: Path,
) -> str:
    """Load wiremock seed recordings relevant to the endpoints affected by the PR.

    Scans the diff for endpoint keywords and loads matching wiremock mappings.
    """
    # Detect which endpoints are mentioned in the diff
    diff_lower = pr_diff[:50000].lower()
    endpoint_keywords = {
        "bundling": "calculate_bundling",
        "connecting": "calculate_connecting",
        "agentfare": "calculate_connecting_agentfare",
        "ticket-option": "calculate_ticket-option",
        "tobip": "calculate_ticket-option",
        "ncrules": "pricing_ncrules",
        "recalculate": "pricing_recalculate",
        "safeguard": "calculate_connecting",  # safeguard affects all pricing layers
        "loyalty": "calculate_connecting",
    }

    relevant_prefixes = set()
    for keyword, prefix in endpoint_keywords.items():
        if keyword in diff_lower:
            relevant_prefixes.add(prefix)

    # If nothing specific matched, load a sample of core endpoints
    if not relevant_prefixes:
        relevant_prefixes = {"calculate_connecting_agentfare", "calculate_bundling"}

    # Load wiremock mappings
    mappings_dir = project_root / "wiremock-poc" / "mappings"
    if not mappings_dir.exists():
        return ""

    seeds_parts = []
    loaded = 0
    max_seeds = 5  # Keep manageable for LLM context
    files_dir = project_root / "wiremock-poc" / "__files"

    for mapping_file in sorted(mappings_dir.glob("*.json")):
        if loaded >= max_seeds:
            break
        # Check if this mapping matches relevant prefixes
        fname = mapping_file.stem
        if not any(fname.startswith(prefix) for prefix in relevant_prefixes):
            continue

        try:
            data = json.loads(mapping_file.read_text())
            req = data.get("request", {})
            resp = data.get("response", {})

            url = req.get("url", "")
            method = req.get("method", "POST")

            # Extract request body from bodyPatterns
            body_str = ""
            body_patterns = req.get("bodyPatterns", [])
            if body_patterns:
                body_str = body_patterns[0].get("equalToJson", "")
            elif req.get("body"):
                body_str = req["body"]

            # Resolve response body: inline body OR bodyFileName reference
            resp_body = resp.get("body", "")
            resp_status = resp.get("status", 200)

            if not resp_body and resp.get("bodyFileName"):
                body_file = files_dir / resp["bodyFileName"]
                if body_file.exists():
                    try:
                        resp_body = body_file.read_text()
                    except OSError:
                        pass

            seed_text = f"### Seed: {fname}\n"
            seed_text += f"- Endpoint: {method} {url}\n"
            if body_str:
                body_preview = body_str[:2000] if len(body_str) > 2000 else body_str
                seed_text += f"- Request:\n```json\n{body_preview}\n```\n"
            if resp_body:
                # For responses, show key value paths to help assertions
                resp_preview = resp_body[:2000] if len(resp_body) > 2000 else resp_body
                seed_text += f"- Response ({resp_status}):\n```json\n{resp_preview}\n```\n"
                # Extract key numeric values for assertion reference
                value_hints = _extract_assertion_hints(resp_body)
                if value_hints:
                    seed_text += f"- **Key values for assertions (from real response):**\n{value_hints}\n"

            seeds_parts.append(seed_text)
            loaded += 1
        except (json.JSONDecodeError, OSError) as exc:
            log.debug("Skipping seed %s: %s", mapping_file.name, exc)
            continue

    # Also load from recordings/seeds/ if available (these have real response payloads)
    recordings_dir = project_root / "wiremock-poc" / "recordings" / "seeds"
    if recordings_dir.exists() and loaded < max_seeds:
        for rec_file in sorted(recordings_dir.glob("*.json")):
            if loaded >= max_seeds:
                break
            # Check relevance
            rec_name = rec_file.stem
            if not any(kw in rec_name for kw in relevant_prefixes):
                continue
            try:
                rec_data = json.loads(rec_file.read_text())
                seed_text = f"### Seed (recording): {rec_name}\n"
                seed_text += f"- Source: recorded API response\n"
                # These are typically response-only payloads
                rec_preview = json.dumps(rec_data, indent=2)[:2000]
                seed_text += f"- Response payload:\n```json\n{rec_preview}\n```\n"
                value_hints = _extract_assertion_hints(json.dumps(rec_data))
                if value_hints:
                    seed_text += f"- **Key values for assertions (from real recording):**\n{value_hints}\n"
                seeds_parts.append(seed_text)
                loaded += 1
            except (json.JSONDecodeError, OSError) as exc:
                log.debug("Skipping recording %s: %s", rec_file.name, exc)
                continue

    return "\n".join(seeds_parts) if seeds_parts else ""


def _extract_assertion_hints(resp_body: str) -> str:
    """Extract key assertion-worthy values from a response body.

    Returns a formatted string of JSONPath → value hints the Generator can use
    for writing accurate assertions (instead of hallucinating values).
    """
    try:
        data = json.loads(resp_body) if isinstance(resp_body, str) else resp_body
    except (json.JSONDecodeError, TypeError):
        return ""

    hints: list[str] = []
    _walk_for_hints(data, "$", hints, max_hints=15)
    return "\n".join(f"  - `{h}`" for h in hints) if hints else ""


def _walk_for_hints(
    obj: Any, path: str, hints: list[str], max_hints: int, depth: int = 0,
) -> None:
    """Recursively extract assertion-worthy values from nested data."""
    if len(hints) >= max_hints or depth > 6:
        return

    if isinstance(obj, dict):
        # Priority keys that typically matter for assertions
        priority_keys = {
            "amount", "currency", "status", "totalFare", "agentTotalFare",
            "airlinePublishedFare", "airlineBaseFare", "estimatedNtaFare",
            "priceDisplayAdult", "budgetId", "priceId", "errorCode", "message",
        }
        for key, val in obj.items():
            child_path = f"{path}.{key}"
            if key in priority_keys and isinstance(val, (int, float, str)):
                hints.append(f"{child_path} = {val}")
            elif isinstance(val, dict):
                # Check if this is a money object {currency, amount}
                if "amount" in val and "currency" in val:
                    hints.append(f"{child_path} = {{currency: {val['currency']}, amount: {val['amount']}}}")
                else:
                    _walk_for_hints(val, child_path, hints, max_hints, depth + 1)
            elif isinstance(val, list) and val and depth < 3:
                _walk_for_hints(val[0], f"{child_path}[0]", hints, max_hints, depth + 1)
    elif isinstance(obj, list) and obj and depth < 3:
        _walk_for_hints(obj[0], f"{path}[0]", hints, max_hints, depth + 1)


def _summarize_diff_by_module(pr_diff: str, files: list[dict]) -> str:
    """Summarize a large diff by grouping changes per module.

    For PRs touching many files, sending the full 146KB diff to the LLM is
    wasteful (truncated to 3KB). Instead, summarize what changed per module.
    """
    if not files and not pr_diff:
        return ""

    # Group files by module (first directory component)
    modules: dict[str, list[str]] = {}
    for f in (files or []):
        filename = f.get("filename", "")
        parts = filename.split("/")
        module = parts[0] if parts else "root"
        modules.setdefault(module, []).append(filename)

    # If diff is small enough, return it directly
    if len(pr_diff) < 8000:
        return pr_diff

    # For large diffs, build a module-level summary + key hunks
    lines = ["## Changed Modules Summary\n"]
    for module, module_files in sorted(modules.items()):
        lines.append(f"### {module} ({len(module_files)} files)")
        for f in module_files[:10]:
            lines.append(f"  - {f}")
        if len(module_files) > 10:
            lines.append(f"  - ... and {len(module_files) - 10} more files")
        lines.append("")

    # Include the first ~6000 chars of the diff for actual code context
    lines.append("## Key Code Changes (truncated)\n")
    lines.append(pr_diff[:6000])
    if len(pr_diff) > 6000:
        lines.append(f"\n... ({len(pr_diff)} total chars, truncated)")

    return "\n".join(lines)


def _build_pipeline_input(
    *,
    pr_number: int,
    pr_title: str,
    pr_body: str,
    prd_content: str,
    diff_summary: str,
    seeds_text: str,
    domain_context: dict[str, Any],
    existing_patterns: str = "",
) -> str:
    """Build the enriched input text for the LangGraph pipeline.

    This combines all context sources into a structured document that the
    planner and context agents can work with.
    """
    parts = []

    # PR metadata
    parts.append(f"# PR #{pr_number}: {pr_title}\n")
    if pr_body:
        parts.append(f"## PR Description\n{pr_body[:3000]}\n")

    # PRD content (the most important context)
    if prd_content:
        parts.append(f"## Product Requirements Document (PRD)\n{prd_content}\n")

    # Code changes
    if diff_summary:
        parts.append(f"## Code Changes\n{diff_summary}\n")

    # Existing test coverage (reference for the generator)
    if existing_patterns:
        parts.append(f"## Existing Test Coverage (reference — do NOT duplicate these)\n{existing_patterns}\n")

    # Seed traffic
    if seeds_text:
        parts.append(f"## Seed Traffic (recorded request/response pairs)\n{seeds_text}\n")

    # Domain invariants
    invariants = domain_context.get("invariants", [])
    if invariants:
        parts.append("## Domain Invariants\n")
        for inv in invariants:
            parts.append(f"- {inv}")
        parts.append("")

    # Test coverage checklist (critical for comprehensive coverage)
    checklist = domain_context.get("test_coverage_checklist", {})
    if checklist:
        parts.append("## Test Coverage Checklist (MUST consider all applicable dimensions)\n")
        parts.append("For each feature change, ensure tests cover these dimensions where applicable.")
        parts.append("For each dimension, either (a) include a test scenario, or (b) explicitly note 'N/A — [reason]'.\n")
        for category, items in checklist.items():
            parts.append(f"### {category.replace('_', ' ').title()}")
            for item in items:
                parts.append(f"- {item}")
            parts.append("")

    # Negative test dimensions
    neg_dims = domain_context.get("negative_test_dimensions", [])
    if neg_dims:
        parts.append("## Negative Test Dimensions\n")
        for dim in neg_dims:
            parts.append(f"- {dim}")
        parts.append("")

    # API paths
    api_paths = domain_context.get("api_base_paths", [])
    if api_paths:
        parts.append(f"## API Base Paths: {', '.join(api_paths)}\n")

    return "\n".join(parts)


def _parse_spec_yaml(spec_yaml: str) -> dict[str, Any]:
    """Safely parse YAML spec string into dict."""
    if not spec_yaml:
        return {"meta": {}, "scenarios": []}
    try:
        # Strip markdown fences if present
        cleaned = spec_yaml.strip()
        if cleaned.startswith("```"):
            lines = cleaned.split("\n")
            cleaned = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
        return yaml.safe_load(cleaned) or {"meta": {}, "scenarios": []}
    except yaml.YAMLError as exc:
        log.warning("Failed to parse spec YAML: %s", exc)
        return {"meta": {}, "scenarios": [], "_raw": spec_yaml}


def _classify_intent(intent_text: str) -> str:
    """Classify a scenario intent string into a standard category.

    When the LLM puts the full scenario description in 'intent' (instead of
    using a separate 'name' field), this extracts the category.
    """
    lower = intent_text.lower()
    if "fallback" in lower:
        return "edge_case"
    if "warning" in lower or "abnormal" in lower:
        return "verify_requirement"
    if "boundary" in lower or "zero" in lower or "empty" in lower or "null" in lower:
        return "boundary"
    if "error" in lower or "invalid" in lower or "fail" in lower or "reject" in lower:
        return "error_handling"
    if "regression" in lower:
        return "regression"
    if "disabled" in lower or "normal" in lower or "happy" in lower:
        return "happy_path"
    return "feature"


# ─────────────────────── PR comment formatting ───────────────────────


def _format_spec_comment(
    spec: dict[str, Any],
    pr_number: int,
    spec_path: str,
    *,
    refined: bool = False,
    pipeline_state: Optional[dict[str, Any]] = None,
) -> str:
    """Format the PR comment showing generated spec summary + pipeline metrics."""
    scenarios = spec.get("scenarios", [])
    meta = spec.get("meta", {})
    req = meta.get("business_requirement", {})

    title = "🔄 Refined Test Spec" if refined else "🤖 AI Test Spec Generated"

    lines = [
        SPEC_COMMENT_MARKER,
        f"### {title}",
        "",
    ]

    # Pipeline metrics (if available)
    if pipeline_state:
        quality = pipeline_state.get("quality_verdict", "N/A")
        coverage = pipeline_state.get("coverage_score", 0)
        confidence = pipeline_state.get("confidence_score", 0)
        review_round = pipeline_state.get("review_round", 0)
        review_score = pipeline_state.get("review_score", 0)

        quality_emoji = {"GO": "✅", "GO_WITH_WARNINGS": "⚠️", "NO_GO": "❌"}.get(quality, "❓")

        lines.extend([
            "| Metric | Value |",
            "|--------|-------|",
            f"| Quality Gate | {quality_emoji} **{quality}** |",
            f"| Coverage | {coverage}% |",
            f"| Confidence | {confidence}% |",
            f"| Review Rounds | {review_round} (score: {review_score}) |",
            f"| Scenarios | {len(scenarios)} |",
            "",
        ])

    if req.get("requirement"):
        lines.append(f"**Requirement:** {req['requirement']}")
        lines.append("")

    lines.append(f"**Scenarios ({len(scenarios)}):**")
    lines.append("")
    lines.append("| # | Priority | Scenario | Intent |")
    lines.append("|---|----------|----------|--------|")
    for i, s in enumerate(scenarios, 1):
        intent = s.get("intent", "")
        # LLM sometimes puts the scenario name in 'intent' field instead of 'name'
        name = s.get("name") or s.get("description") or ""
        if not name:
            # intent contains the full description, extract a short name
            name = intent
            intent = _classify_intent(intent)
        priority = s.get("priority", "-")
        intent_emoji = {
            "verify_requirement": "✅",
            "happy_path": "✅",
            "regression": "🔁",
            "regression_guard": "🔁",
            "boundary": "🔲",
            "edge_case": "🔲",
            "error_handling": "❌",
            "feature": "✅",
            "negative": "❌",
        }.get(intent, "🧪")
        lines.append(f"| {i} | {priority} | {intent_emoji} {name} | `{intent}` |")

    # Pipeline progress summary
    if pipeline_state and pipeline_state.get("progress"):
        lines.extend(["", "<details><summary>🔍 Pipeline Execution Details</summary>", ""])
        lines.append("| Stage | Status | Details |")
        lines.append("|-------|--------|---------|")
        for msg in pipeline_state["progress"]:
            # Parse progress message: first line is title, rest are details
            msg_lines = msg.strip().split("\n")
            title_line = msg_lines[0].strip() if msg_lines else ""
            detail_parts = []
            for dl in msg_lines[1:]:
                dl = dl.strip().lstrip("•").strip()
                if dl:
                    detail_parts.append(dl)
            details = " · ".join(detail_parts[:4])
            if len(detail_parts) > 4:
                details += " …"
            lines.append(f"| {title_line} | | {details} |")
        lines.extend(["", "</details>"])

    lines.extend([
        "",
        f"📄 **Spec file:** `{spec_path}`",
        "",
        "---",
        "**Actions:**",
        "- `/approve-spec` — Generate Karate tests from this spec",
        "- `/refine-spec <feedback>` — Ask AI to regenerate with your feedback",
        "- Edit `spec.yaml` directly and then `/approve-spec`",
    ])

    return "\n".join(lines)


def _send_lark_notification(
    *,
    chat_id: str,
    pr_number: int,
    pr_url: str,
    spec: dict[str, Any],
    pipeline_state: Optional[dict[str, Any]] = None,
    pr_author: Optional[str] = None,
    domain_context: Optional[dict[str, Any]] = None,
) -> None:
    """Send Lark progress notification to the bot group, @mentioning the PR dev.

    Sends a rich message with:
    - Pipeline metrics (quality gate, coverage, confidence)
    - Scenario list
    - Action buttons (approve/refine)
    - @mention of the PR author (if mapped in domain_context.lark_notification.user_map)
    """
    scenarios = spec.get("scenarios", [])
    quality = (pipeline_state or {}).get("quality_verdict", "N/A")
    coverage = (pipeline_state or {}).get("coverage_score", 0)
    confidence = (pipeline_state or {}).get("confidence_score", 0)
    review_round = (pipeline_state or {}).get("review_round", 0)

    # Build @mention prefix if we can map the GitHub user to Lark
    mention_text = ""
    if pr_author and domain_context:
        lark_config = domain_context.get("lark_notification", {})
        user_map = lark_config.get("user_map", {})
        lark_open_id = user_map.get(pr_author, "")
        if lark_open_id:
            mention_text = f"<at user_id=\"{lark_open_id}\">@{pr_author}</at> "

    try:
        client = lark_im.LarkIMClient()

        # Main notification message with table
        quality_emoji = {"GO": "✅", "GO_WITH_WARNINGS": "⚠️", "NO_GO": "❌"}.get(quality, "❓")
        text = (
            f"{mention_text}"
            f"🤖 **AI Test Spec Generated** — PR #{pr_number}\n\n"
            f"| Metric | Value |\n"
            f"|--------|-------|\n"
            f"| Quality Gate | {quality_emoji} {quality} |\n"
            f"| Coverage | {coverage}% |\n"
            f"| Confidence | {confidence}% |\n"
            f"| Scenarios | {len(scenarios)} |\n"
            f"| Review Rounds | {review_round} |\n\n"
        )

        # Scenarios table
        if scenarios:
            text += "| # | Priority | Scenario |\n"
            text += "|---|----------|----------|\n"
            for i, s in enumerate(scenarios[:12], 1):
                name = s.get("name") or s.get("intent", "unnamed")
                priority = s.get("priority", "-")
                text += f"| {i} | {priority} | {name} |\n"
            if len(scenarios) > 12:
                text += f"| | | ... +{len(scenarios) - 12} more |\n"

        text += (
            f"\n🔗 Review & approve: {pr_url}\n"
            f"💬 `/approve-spec` · `/refine-spec <feedback>`"
        )

        client.send_text(chat_id, text, receive_id_type="chat_id")

    except Exception as exc:
        log.warning("Lark notification failed: %s", exc)
