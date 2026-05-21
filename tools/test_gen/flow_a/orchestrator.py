"""Flow A Orchestrator — End-to-end AI test generation within a PR.

Three entry points:
  generate_spec(pr_number) → analyze PR, generate YAML spec, commit + comment
  approve_spec(pr_number)  → read spec from PR, convert to .feature, commit
  refine_spec(pr_number, feedback) → regenerate spec with feedback, re-commit
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Optional

import yaml

from .. import github_client, lark_im, pr_analyzer, spec_generator
from .spec_to_karate import convert_spec_to_karate

log = logging.getLogger(__name__)

SPEC_COMMENT_MARKER = "<!-- ai-test-gen:spec-review -->"
SPEC_FILE_DIR = "service-test/src/test/java/fprtckt/ai-generated"


def generate_spec(
    *,
    pr_number: int,
    domain_context: dict[str, Any],
    project_root: Optional[Path] = None,
    lark_chat_id: Optional[str] = None,
) -> dict[str, Any]:
    """Analyze a PR and generate a YAML test spec.

    1. Analyze PR diff + linked PRD
    2. Gather seeds from wiremock/domain context
    3. Call LLM to generate YAML spec
    4. Commit spec file to the PR branch
    5. Post PR comment with spec summary
    6. Send Lark notification (optional)

    Returns: {"spec_path": str, "pr_comment_id": int, "spec": dict}
    """
    gh = github_client.get_client()
    project_root = project_root or Path(__file__).resolve().parents[3]

    # 1. Analyze PR
    analysis = pr_analyzer.analyze_pr(
        pr_number=pr_number,
        domain_context=domain_context,
        project_root=project_root,
    )
    pr_info = analysis["pr"]
    branch = pr_info.get("branch", "")
    pr_diff = gh.get_pr_diff(pr_number=pr_number)

    # 2. Gather seeds
    seeds = _gather_seeds(analysis, domain_context)

    # 3. Generate spec
    prd_text = ""
    if analysis.get("acs"):
        prd_text = "\n".join(
            f"- {ac.get('title', ac.get('id', ''))}: {ac.get('description', '')}"
            for ac in analysis["acs"]
        )
    elif analysis.get("extraction") and analysis["extraction"].get("prd_raw_text"):
        prd_text = analysis["extraction"]["prd_raw_text"]

    spec_result = spec_generator.generate_feature_spec(
        prd_text=prd_text or f"PR #{pr_number}: {pr_info.get('title', '')}",
        seeds=seeds,
        pr_diff=pr_diff,
        domain_context=domain_context,
        prd_url=analysis.get("prd_url") or "",
    )

    spec = spec_result["spec"]
    yaml_str = spec_result["yaml_str"]

    # 4. Commit spec to PR branch
    spec_path = f"{SPEC_FILE_DIR}/pr-{pr_number}/spec.yaml"
    gh.push_files_to_branch(
        pr_number=pr_number,
        files=[{"path": spec_path, "content": yaml_str}],
        message=f"[AI Test Gen] Add test spec for PR #{pr_number}",
    )

    # 5. Post PR comment
    comment_body = _format_spec_comment(spec, pr_number, spec_path)
    comment_result = gh.add_pr_comment(pr_number=pr_number, body=comment_body)

    # 6. Lark notification (optional)
    if lark_chat_id:
        _send_lark_notification(
            chat_id=lark_chat_id,
            pr_number=pr_number,
            pr_url=pr_info.get("pr_url", ""),
            spec=spec,
        )

    return {
        "spec_path": spec_path,
        "pr_comment_id": comment_result.get("comment_id"),
        "spec": spec,
        "branch": branch,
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
    }


def refine_spec(
    *,
    pr_number: int,
    feedback: str,
    domain_context: dict[str, Any],
    project_root: Optional[Path] = None,
) -> dict[str, Any]:
    """Regenerate spec incorporating developer feedback.

    1. Fetch current spec from PR branch
    2. Re-call LLM with original context + feedback
    3. Commit updated spec
    4. Post updated PR comment

    Returns: {"spec_path": str, "spec": dict}
    """
    gh = github_client.get_client()
    project_root = project_root or Path(__file__).resolve().parents[3]

    spec_path = f"{SPEC_FILE_DIR}/pr-{pr_number}/spec.yaml"
    pr_info = gh.get_pr(pr_number=pr_number)
    branch = pr_info.get("branch", "")

    # 1. Read current spec
    current_spec_content = gh.get_file_content(branch=branch, path=spec_path)

    # 2. Re-analyze PR for context
    analysis = pr_analyzer.analyze_pr(
        pr_number=pr_number,
        domain_context=domain_context,
        project_root=project_root,
    )
    pr_diff = gh.get_pr_diff(pr_number=pr_number)
    seeds = _gather_seeds(analysis, domain_context)

    # Build refinement prompt
    prd_text = (
        f"Previous spec (needs refinement):\n```yaml\n{current_spec_content}\n```\n\n"
        f"Developer feedback:\n{feedback}\n\n"
        f"Please regenerate the YAML spec addressing the feedback above."
    )

    spec_result = spec_generator.generate_feature_spec(
        prd_text=prd_text,
        seeds=seeds,
        pr_diff=pr_diff,
        domain_context=domain_context,
    )
    new_spec = spec_result["spec"]
    new_yaml = spec_result["yaml_str"]

    # 3. Commit updated spec
    gh.push_files_to_branch(
        pr_number=pr_number,
        files=[{"path": spec_path, "content": new_yaml}],
        message=f"[AI Test Gen] Refine spec based on feedback (PR #{pr_number})",
    )

    # 4. Post comment
    comment_body = _format_spec_comment(new_spec, pr_number, spec_path, refined=True)
    gh.add_pr_comment(pr_number=pr_number, body=comment_body)

    return {"spec_path": spec_path, "spec": new_spec}


# ─────────────────────── helpers ───────────────────────


def _gather_seeds(analysis: dict[str, Any], domain_context: dict[str, Any]) -> list[dict]:
    """Collect seed samples from analysis + domain context."""
    samples = []

    for api_path, api_samples in (analysis.get("payload_samples") or {}).items():
        for sample in api_samples:
            samples.append({
                "url": api_path,
                "method": sample.get("method", "POST"),
                "request": json.dumps(sample.get("request_body")) if sample.get("request_body") else None,
                "response": json.dumps(sample.get("response_body")) if sample.get("response_body") else None,
                "response_status": sample.get("status_code", 200),
                "source": f"analysis:{api_path}",
            })

    if not samples:
        # Fallback: load from wiremock fixtures
        wiremock_dir = Path(__file__).resolve().parents[3] / "wiremock-poc"
        if wiremock_dir.exists():
            for f in sorted(wiremock_dir.glob("*.json"))[:5]:
                try:
                    data = json.loads(f.read_text())
                    if isinstance(data, dict) and "request" in data:
                        samples.append({
                            "url": data.get("request", {}).get("url", ""),
                            "method": data.get("request", {}).get("method", "POST"),
                            "request": json.dumps(data.get("request", {}).get("body")),
                            "response": json.dumps(data.get("response", {}).get("body")),
                            "response_status": data.get("response", {}).get("status", 200),
                            "source": f"wiremock://{f.stem}",
                        })
                except (json.JSONDecodeError, OSError):
                    continue

    return spec_generator.normalize_seeds(samples)


def _format_spec_comment(
    spec: dict[str, Any], pr_number: int, spec_path: str, *, refined: bool = False,
) -> str:
    """Format the PR comment showing generated spec summary."""
    scenarios = spec.get("scenarios", [])
    meta = spec.get("meta", {})
    req = meta.get("business_requirement", {})

    title = "🔄 Refined Test Spec" if refined else "🤖 AI Test Spec Generated"

    lines = [
        SPEC_COMMENT_MARKER,
        f"### {title}",
        "",
        f"**Requirement:** {req.get('requirement', 'N/A')}",
        "",
        f"**Scenarios ({len(scenarios)}):**",
    ]

    for s in scenarios:
        intent_emoji = {
            "verify_requirement": "✅",
            "regression": "🔁",
            "boundary": "🔲",
            "error_handling": "❌",
        }.get(s.get("intent", ""), "•")
        lines.append(f"- {intent_emoji} {s['name']} (`{s.get('intent', '')}`)")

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
    *, chat_id: str, pr_number: int, pr_url: str, spec: dict[str, Any],
) -> None:
    """Send a Lark card notification about generated spec."""
    scenarios = spec.get("scenarios", [])
    try:
        client = lark_im.LarkIMClient()
        text = (
            f"🤖 AI Test Spec Generated for PR #{pr_number}\n"
            f"Scenarios: {len(scenarios)}\n"
            f"Review & approve: {pr_url}\n"
            f"Commands: /approve-spec or /refine-spec <feedback>"
        )
        client.send_text(chat_id, text, receive_id_type="chat_id")
    except Exception as exc:
        log.warning("Lark notification failed: %s", exc)
