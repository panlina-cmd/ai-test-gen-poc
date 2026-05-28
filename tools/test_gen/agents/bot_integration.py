"""Lark Bot integration for LangGraph pipeline.

Provides the `genspec` command that runs the multi-agent pipeline
with real-time progress updates sent back to Lark, then auto-creates
a PR in fpr-fprtckt with the generated Karate tests.

Supports two engines:
  - "gemini" (default): LangGraph multi-agent pipeline with Gemini API
  - "copilot": GitHub Copilot CLI with testgen-fprtckt skill

Usage in Lark chat:
    @testgen genspec --prd <lark_doc_url>
    @testgen genspec --prd <url> --design <url>
    @testgen genspec --prd <url> --design <url> --pr <url>
    @testgen genspec --engine copilot --pr <pr_url>
    @testgen genspec <free text description>
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

# Store active genspec runs keyed by thread_id for refine support
_active_runs: dict[str, dict] = {}


def run_agent_pipeline_async(
    input_text: str,
    trigger_type: str,
    *,
    chat_id: str,
    message_id: str,
    im_client: Any,
    thread_id: str = "",
    engine: str = "gemini",
) -> None:
    """Run test generation pipeline in a background thread with Lark progress updates.
    
    Args:
        engine: "gemini" (LangGraph pipeline) or "copilot" (Copilot CLI).
    
    After generating the YAML spec, automatically:
    1. Converts spec to Karate .feature + JSON data files
    2. Creates a new PR in fpr-fprtckt with the generated tests
    3. Stores run state for later `refine` commands
    """
    if engine == "copilot-agent":
        target = _run_copilot_agent_pipeline
    elif engine == "copilot":
        target = _run_copilot_cli_pipeline
    else:
        target = _run_pipeline_with_progress
    thread = threading.Thread(
        target=target,
        args=(input_text, trigger_type),
        kwargs={
            "chat_id": chat_id,
            "message_id": message_id,
            "im_client": im_client,
            "thread_id": thread_id,
        },
        daemon=True,
    )
    thread.start()


def _run_pipeline_with_progress(
    input_text: str,
    trigger_type: str,
    *,
    chat_id: str,
    message_id: str,
    im_client: Any,
    thread_id: str = "",
) -> None:
    """Internal: run pipeline, convert to Karate, create PR."""
    try:
        from .pipeline import build_pipeline, PipelineState
        
        # Pre-process input: fetch Lark doc URLs and replace with actual content
        resolved_input = _resolve_lark_urls(input_text)
        
        # Inject seed traffic for better assertion quality
        from ..flow_a.orchestrator import _load_seed_traffic
        project_root = Path(__file__).resolve().parents[3]
        seeds_text = _load_seed_traffic(resolved_input, {}, project_root)
        if seeds_text:
            resolved_input += f"\n\n## Seed Traffic (real recorded responses)\n{seeds_text}"
        
        graph = build_pipeline()
        app = graph.compile()
        
        initial_state: PipelineState = {
            "trigger_type": trigger_type,
            "input_text": resolved_input,
            "review_round": 0,
            "quality_gate_round": 0,
            "progress": [],
        }
        
        _send_progress(im_client, chat_id, message_id,
                       "🚀 **Pipeline Started**\n"
                       f"Trigger: `{trigger_type}`\n"
                       f"Input: {input_text[:200]}...")
        
        # Stream execution
        start_time = time.time()
        final_state = initial_state.copy()
        
        for event in app.stream(initial_state):
            node_name = list(event.keys())[0]
            node_output = event[node_name]
            final_state.update(node_output)
            
            progress = node_output.get("progress", [])
            if progress:
                latest = progress[-1] if progress else None
                if latest:
                    _send_progress(im_client, chat_id, message_id, latest)
        
        elapsed = time.time() - start_time
        
        spec_yaml = final_state.get("spec_yaml", "")
        review_round = final_state.get("review_round", 0)
        review_score = final_state.get("review_score", 0)
        
        if not spec_yaml:
            _send_progress(im_client, chat_id, message_id,
                           "❌ Pipeline produced no spec. Check logs.")
            return
        
        # Convert spec to Karate .feature + data files
        _send_progress(im_client, chat_id, message_id,
                       "🔄 Converting spec to Karate tests...")
        
        import yaml
        spec_dict = yaml.safe_load(spec_yaml) or {}
        
        from ..flow_a.spec_to_karate import convert_spec_to_karate
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        karate_result = convert_spec_to_karate(spec_dict, pr_number=0)
        
        feature_file = karate_result["feature_file"]
        data_files = karate_result["data_files"]
        
        # Rewrite paths: pr-0 → genspec-{timestamp}
        def _rewrite_path(path: str) -> str:
            return path.replace("/pr-0/", f"/genspec-{timestamp}/")
        
        feature_file["path"] = _rewrite_path(feature_file["path"])
        for df in data_files:
            df["path"] = _rewrite_path(df["path"])
        
        all_files = [feature_file] + data_files
        
        # Create PR in fpr-fprtckt
        _send_progress(im_client, chat_id, message_id,
                       f"📝 Creating PR with {len(all_files)} files...")
        
        pr_url = _create_test_pr(
            files=all_files,
            spec_yaml=spec_yaml,
            timestamp=timestamp,
            trigger_type=trigger_type,
            input_summary=input_text[:200],
        )
        
        # Store run state for refine
        run_state = {
            "spec_yaml": spec_yaml,
            "pr_url": pr_url,
            "branch_name": f"ai-test-gen/genspec-{timestamp}",
            "timestamp": timestamp,
            "input_text": input_text,
            "trigger_type": trigger_type,
            "files": all_files,
        }
        if thread_id:
            _active_runs[thread_id] = run_state
        
        # Send final summary
        summary = (
            f"## ✅ Tests Generated & PR Created ({elapsed:.0f}s)\n\n"
            f"| Metric | Value |\n"
            f"|--------|-------|\n"
            f"| Review Rounds | {review_round} (score: {review_score}) |\n"
            f"| Feature file | `{feature_file['path']}` |\n"
            f"| Data files | {len(data_files)} |\n"
            f"| PR | {pr_url} |\n\n"
            f"**Actions:**\n"
            f"- `/refine <feedback>` — regenerate with your feedback and update PR\n"
            f"- Review and merge the PR when ready"
        )
        _send_progress(im_client, chat_id, message_id, summary)
        
    except Exception as exc:
        log.exception("Pipeline failed: %s", exc)
        _send_progress(
            im_client, chat_id, message_id,
            f"❌ **Pipeline Failed**\n\n```\n{str(exc)[:500]}\n```",
        )


# ─────────────────────── Copilot Agent Engine (via GitHub Issue) ───────────────────────


def _run_copilot_agent_pipeline(
    input_text: str,
    trigger_type: str,
    *,
    chat_id: str,
    message_id: str,
    im_client: Any,
    thread_id: str = "",
) -> None:
    """Create a GitHub issue in the target repo to trigger Copilot coding agent.

    Steps:
    1. Resolve Lark URLs → raw document text
    2. Run planner + context agents (LLM) → structured test requirements
    3. Build rich issue body from structured output
    4. Create issue + assign Copilot
    """
    try:
        _send_progress(im_client, chat_id, message_id,
                       "🤖 **Copilot Agent Engine** — Analyzing PRD and preparing context...\n"
                       f"Target repo: `{REPO}`")

        # Step 1: Resolve Lark URLs to actual content
        resolved_input = _resolve_lark_urls(input_text)

        # Determine target endpoint from input
        from ..knowledge import ENDPOINTS, ENDPOINTS_WITH_SEEDS
        endpoint = "/calculate/connecting/agentfare"  # default

        # Check for explicit endpoint override
        import re as _re
        ep_override_match = _re.search(r'\[Target Endpoint Override:\s*(/[^\]]+)\]', resolved_input)
        if ep_override_match:
            endpoint = ep_override_match.group(1).strip()
            resolved_input = _re.sub(r'\[Target Endpoint Override:[^\]]+\]\s*', '', resolved_input)
        else:
            input_lower = resolved_input.lower()
            for ep in ENDPOINTS:
                if ep["path"].lower() in input_lower or ep["name"].lower() in input_lower:
                    endpoint = ep["path"]
                    break

        # Step 2: Run planner + context agents to extract structured requirements
        _send_progress(im_client, chat_id, message_id,
                       "🔍 Running planner + context analysis (LLM)...")

        from .pipeline import planner_agent, context_agent, PipelineState
        initial_state: PipelineState = {
            "trigger_type": trigger_type,
            "mode": "feature",
            "input_text": resolved_input,
            "progress": [],
        }

        # Run planner
        planner_result = planner_agent(initial_state)
        plan = planner_result.get("plan", {})
        # Update endpoint from planner if it found one
        planner_endpoints = plan.get("target_endpoints", [])
        if planner_endpoints:
            endpoint = planner_endpoints[0]

        # Run context agent
        context_state: PipelineState = {**initial_state, **planner_result}
        context_result = context_agent(context_state)
        context = context_result.get("context", {})

        _send_progress(im_client, chat_id, message_id,
                       f"📋 Analysis complete:\n"
                       f"  • Endpoint: `{endpoint}`\n"
                       f"  • Requirements: {len(context.get('testable_requirements', []))}\n"
                       f"  • Error scenarios: {len(context.get('error_scenarios', []))}\n"
                       f"  • Boundaries: {len(context.get('boundary_values', []))}\n"
                       "Creating GitHub issue...")

        # Step 3: Build structured issue body
        issue_body = _build_copilot_agent_issue_body_structured(
            plan=plan,
            context=context,
            trigger_type=trigger_type,
            endpoint=endpoint,
            raw_input_summary=resolved_input[:3000],
        )

        # Create issue via gh CLI
        import subprocess
        title = f"[AI TestGen] Generate tests for {endpoint} ({trigger_type})"

        result = subprocess.run(
            ["gh", "issue", "create",
             "--repo", REPO,
             "--title", title,
             "--label", "auto-testgen,agent:copilot",
             "--body", issue_body],
            capture_output=True, text=True, timeout=60,
        )

        if result.returncode != 0:
            _send_progress(im_client, chat_id, message_id,
                           f"❌ Failed to create issue:\n```\n{result.stderr[:300]}\n```")
            return

        issue_url = result.stdout.strip()

        # Assign Copilot agent directly (workflow GITHUB_TOKEN can't assign agents)
        import re as _re
        issue_num_match = _re.search(r'/issues/(\d+)$', issue_url)
        if issue_num_match:
            assign_result = subprocess.run(
                ["gh", "api", f"repos/{REPO}/issues/{issue_num_match.group(1)}/assignees",
                 "-X", "POST", "-f", "assignees[]=copilot-swe-agent[bot]"],
                capture_output=True, text=True, timeout=30,
            )
            if assign_result.returncode != 0:
                log.warning("Failed to assign Copilot: %s", assign_result.stderr[:200])

        _send_progress(im_client, chat_id, message_id,
                       f"✅ **Issue created** → Copilot agent will auto-pick it up\n\n"
                       f"🔗 {issue_url}\n\n"
                       f"Copilot will read the issue, generate tests using the `testgen-fprtckt` skill, "
                       f"and create a PR. This usually takes 5-15 minutes.")

        # Store run state
        if thread_id:
            _active_runs[thread_id] = {
                "spec_yaml": "",
                "pr_url": "",
                "issue_url": issue_url,
                "branch_name": "",
                "timestamp": datetime.now().strftime("%Y%m%d_%H%M%S"),
                "input_text": input_text,
                "trigger_type": trigger_type,
                "engine": "copilot-agent",
            }

    except Exception as exc:
        log.exception("Copilot agent pipeline failed")
        _send_progress(im_client, chat_id, message_id,
                       f"❌ Error: {exc}")


def _build_copilot_agent_issue_body(resolved_input: str, trigger_type: str, endpoint: str) -> str:
    """Build a rich issue body that gives Copilot agent all the context it needs."""
    body = f"""## 🤖 AI Test Generation Request

**Target Endpoint:** `{endpoint}`
**Trigger:** `{trigger_type}`

## PRD / Feature Description

{resolved_input[:12000]}

## Instructions

Use the `testgen-fprtckt` skill (`.github/skills/testgen-fprtckt/SKILL.md`) to generate a COMPLETE test package:

1. Read the PRD/description above and trace the code path for `{endpoint}`
2. Check the code in `fpc-ticket-calc-impl/` for the handler, service, and calculator classes
3. Identify pricing rules needed — look at existing rules in `service-test/service/fprtckt/test-infrastructure/data/localstack/s3/`
4. Check real request samples in `wiremock-poc/mappings/` for `{endpoint}`
5. Apply the **dimension matrix** methodology from the skill to discover test dimensions
6. Generate ALL required artifacts:
   - `test-flow.md` — call chain + preconditions
   - `rules/*.json` — pricing rules for the tests
   - `*.feature` — Karate feature file with Scenario Outline
   - `<testCase>/request.json` — request bodies
   - `<testCase>/expect.json` — expected responses
   - `summary.md` — quick reference table
7. Write files to `service-test/src/test/java/fprtckt/ai-generated/`

## Context Sources (READ THESE)

- Service architecture: `tools/test_gen/knowledge/fprtckt_architecture.md`
- Domain context: `domain-context.yaml`
- Existing test patterns: `service-test/src/test/java/fprtckt/`
- Request samples: `wiremock-poc/mappings/` and `wiremock-poc/recordings/`
- Reusable feature: `service-test/src/test/java/extensiveReusable.feature`
- Rule data format: `service-test/service/fprtckt/test-infrastructure/data/localstack/s3/`

## Quality Requirements

- Use **Scenario Outline + Examples table** (not individual Scenarios)
- Calculate expected values from rules (don't just assert `> 0`)
- Generate at least: 3 positive + 2 negative + 2 boundary cases
- Document execution order if scenarios are stateful
- Tag features with `@fprtckt @ai-generated`
"""
    return body


def _build_copilot_agent_issue_body_structured(
    *,
    plan: dict,
    context: dict,
    trigger_type: str,
    endpoint: str,
    raw_input_summary: str,
) -> str:
    """Build a structured issue body from planner+context analysis output.

    This produces a much cleaner issue body than dumping raw PRD text,
    because the LLM has already extracted testable requirements, boundaries,
    error scenarios, etc.
    """
    import json

    # Format testable requirements
    requirements = context.get("testable_requirements", [])
    req_section = ""
    if requirements:
        if isinstance(requirements[0], dict):
            req_lines = [f"- {r.get('description', r.get('requirement', str(r)))}" for r in requirements]
        else:
            req_lines = [f"- {r}" for r in requirements]
        req_section = "\n".join(req_lines[:20])
    else:
        req_section = "_No specific requirements extracted — use PRD summary below._"

    # Format boundary values
    boundaries = context.get("boundary_values", [])
    boundary_section = ""
    if boundaries:
        if isinstance(boundaries[0], dict):
            boundary_lines = [f"- {b.get('field', b.get('name', ''))}: {b.get('description', b.get('constraint', str(b)))}" for b in boundaries]
        else:
            boundary_lines = [f"- {b}" for b in boundaries]
        boundary_section = "\n".join(boundary_lines[:10])

    # Format error scenarios
    errors = context.get("error_scenarios", [])
    error_section = ""
    if errors:
        if isinstance(errors[0], dict):
            error_lines = [f"- {e.get('description', e.get('scenario', str(e)))}" for e in errors]
        else:
            error_lines = [f"- {e}" for e in errors]
        error_section = "\n".join(error_lines[:10])

    # Format call chains
    call_chains = context.get("call_chains", [])
    chain_section = ""
    if call_chains:
        if isinstance(call_chains[0], dict):
            chain_lines = [f"- {c.get('description', str(c))}" for c in call_chains]
        else:
            chain_lines = [f"- {c}" for c in call_chains]
        chain_section = "\n".join(chain_lines[:8])

    # Format conditional paths
    conditionals = context.get("conditional_paths", [])
    cond_section = ""
    if conditionals:
        if isinstance(conditionals[0], dict):
            cond_lines = [f"- {c.get('description', c.get('condition', str(c)))}" for c in conditionals]
        else:
            cond_lines = [f"- {c}" for c in conditionals]
        cond_section = "\n".join(cond_lines[:10])

    # Format feature controls
    feature_controls = context.get("feature_controls", [])
    fc_section = ""
    if feature_controls:
        if isinstance(feature_controls[0], dict):
            fc_lines = [f"- `{fc.get('name', fc.get('flag', ''))}`: {fc.get('description', fc.get('purpose', ''))}" for fc in feature_controls]
        else:
            fc_lines = [f"- {fc}" for fc in feature_controls]
        fc_section = "\n".join(fc_lines[:8])

    # Plan metadata
    strategy = plan.get("generation_strategy", "boundary_equivalence")
    priority_areas = plan.get("priority_areas", [])
    all_endpoints = plan.get("target_endpoints", [endpoint])

    body = f"""## 🤖 AI Test Generation Request

**Target Endpoint:** `{endpoint}`
**All Endpoints:** {', '.join(f'`{ep}`' for ep in all_endpoints)}
**Trigger:** `{trigger_type}`
**Strategy:** `{strategy}`
**Priority Areas:** {', '.join(priority_areas) if priority_areas else 'general'}

---

## Testable Requirements

{req_section}

"""

    if boundary_section:
        body += f"""## Boundary Values & Constraints

{boundary_section}

"""

    if error_section:
        body += f"""## Error Scenarios to Test

{error_section}

"""

    if cond_section:
        body += f"""## Conditional Logic Paths

{cond_section}

"""

    if chain_section:
        body += f"""## Service Call Chains

{chain_section}

"""

    if fc_section:
        body += f"""## Feature Controls

{fc_section}

"""

    body += f"""## PRD Summary (first 3000 chars)

<details>
<summary>Click to expand raw PRD content</summary>

{raw_input_summary}

</details>

---

## Instructions

Use the `testgen-fprtckt` skill (`.github/skills/testgen-fprtckt/SKILL.md`) to generate a COMPLETE test package:

1. Read the structured requirements above and trace the code path for `{endpoint}`
2. Check the code in `fpc-ticket-calc-impl/` for the handler, service, and calculator classes
3. Identify pricing rules needed — look at existing rules in `service-test/service/fprtckt/test-infrastructure/data/localstack/s3/`
4. Check real request samples in `wiremock-poc/mappings/` for `{endpoint}`
5. Apply the **dimension matrix** methodology from the skill to discover test dimensions
6. Generate ALL required artifacts:
   - `test-flow.md` — call chain + preconditions
   - `rules/*.json` — pricing rules for the tests
   - `*.feature` — Karate feature file with Scenario Outline
   - `<testCase>/request.json` — request bodies
   - `<testCase>/expect.json` — expected responses
   - `summary.md` — quick reference table
7. Write files to `service-test/src/test/java/fprtckt/ai-generated/`

## Context Sources (READ THESE)

- Service architecture: `tools/test_gen/knowledge/fprtckt_architecture.md`
- Domain context: `domain-context.yaml`
- Existing test patterns: `service-test/src/test/java/fprtckt/`
- Request samples: `wiremock-poc/mappings/` and `wiremock-poc/recordings/`
- Reusable feature: `service-test/src/test/java/extensiveReusable.feature`
- Rule data format: `service-test/service/fprtckt/test-infrastructure/data/localstack/s3/`

## Quality Requirements

- Use **Scenario Outline + Examples table** (not individual Scenarios)
- Calculate expected values from rules (don't just assert `> 0`)
- Generate at least: 3 positive + 2 negative + 2 boundary cases
- Document execution order if scenarios are stateful
- Tag features with `@fprtckt @ai-generated`
"""
    return body


# ─────────────────────── Copilot CLI Engine ───────────────────────


def _run_copilot_cli_pipeline(
    input_text: str,
    trigger_type: str,
    *,
    chat_id: str,
    message_id: str,
    im_client: Any,
    thread_id: str = "",
) -> None:
    """Run Copilot CLI with testgen-fprtckt skill to generate tests.

    The Copilot CLI runs non-interactively with --allow-all and produces
    output files which are then committed as a PR.
    """
    try:
        project_root = Path(__file__).resolve().parents[3]
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        work_dir = tempfile.mkdtemp(prefix="copilot-gen-")
        output_dir = Path(work_dir) / "output"
        output_dir.mkdir()

        _send_progress(im_client, chat_id, message_id,
                       "🧑‍💻 **Copilot CLI Engine** — Starting generation\n"
                       f"Trigger: `{trigger_type}`\n"
                       f"Input: {input_text[:200]}...")

        # Build the prompt
        prompt = _build_copilot_prompt(input_text, trigger_type, output_dir)

        # Write prompt to file (avoids shell escaping issues with long text)
        prompt_file = Path(work_dir) / "prompt.md"
        prompt_file.write_text(prompt, encoding="utf-8")

        session_file = Path(work_dir) / "session.md"
        fprtckt_dir = Path.home() / "IdeaProjects" / "fpr-fprtckt"

        # Build copilot command
        cmd_parts = [
            "copilot",
            "-p", prompt,
            "--allow-all",
            "-s",  # silent mode: output only agent response
            "--share", str(session_file),
        ]
        # Add fpr-fprtckt source for context (so copilot can read real code)
        if fprtckt_dir.exists():
            cmd_parts.extend(["--add-dir", str(fprtckt_dir)])

        _send_progress(im_client, chat_id, message_id,
                       "⏳ Running Copilot CLI (this may take 2-15 minutes)...\n"
                       "Will send output updates every 30s.")

        start_time = time.time()
        log_lines = []
        try:
            proc = subprocess.Popen(
                cmd_parts,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                cwd=str(project_root),
                env={**os.environ, "NO_COLOR": "1"},
            )
            # Stream output with periodic progress updates
            last_update_time = start_time
            UPDATE_INTERVAL = 30  # seconds between progress messages
            TIMEOUT = 900  # 15 min max

            while True:
                # Check timeout
                if time.time() - start_time > TIMEOUT:
                    proc.kill()
                    proc.wait()
                    output_so_far = "\n".join(log_lines[-30:])
                    _send_progress(im_client, chat_id, message_id,
                                   f"❌ Copilot CLI timed out (15 min limit).\n\n"
                                   f"**Last output:**\n```\n{output_so_far[-1000:]}\n```\n\n"
                                   "💡 Try `--engine gemini` (default) which is faster (2-3 min).")
                    return

                # Read a line (non-blocking via select or just readline with short timeout)
                line = proc.stdout.readline()
                if line:
                    line = line.rstrip()
                    log_lines.append(line)
                    log.debug("copilot-cli: %s", line)

                    # Send periodic updates
                    now = time.time()
                    if now - last_update_time >= UPDATE_INTERVAL:
                        elapsed = now - start_time
                        recent = "\n".join(log_lines[-5:])
                        _send_progress(im_client, chat_id, message_id,
                                       f"⏳ Still running ({elapsed:.0f}s)...\n```\n{recent[-500:]}\n```")
                        last_update_time = now
                elif proc.poll() is not None:
                    # Process ended
                    break
                else:
                    time.sleep(0.1)

            result_returncode = proc.returncode
            result_stdout = "\n".join(log_lines)
            result_stderr = ""

        except Exception as exc:
            _send_progress(im_client, chat_id, message_id,
                           f"❌ Copilot CLI error: {exc}")
            return

        elapsed = time.time() - start_time

        if result_returncode != 0:
            error_msg = result_stdout[-500:] if result_stdout else "(no output)"
            _send_progress(im_client, chat_id, message_id,
                           f"❌ Copilot CLI failed (exit {result_returncode}, {elapsed:.0f}s):\n```\n{error_msg}\n```")
            return

        _send_progress(im_client, chat_id, message_id,
                       f"✅ Copilot CLI completed in {elapsed:.0f}s — collecting output...")

        # Collect generated files from output dir
        generated_files = _collect_copilot_output(output_dir, timestamp)

        if not generated_files:
            # Fallback: check if copilot wrote to session file
            _send_progress(im_client, chat_id, message_id,
                           "⚠️ No files in output dir — checking session transcript...")
            generated_files = _extract_files_from_session(session_file, timestamp)

        if not generated_files:
            session_content = session_file.read_text() if session_file.exists() else "(no session)"
            _send_progress(im_client, chat_id, message_id,
                           f"❌ No test files generated.\n\n"
                           f"Session transcript ({len(session_content)} chars) saved for debugging.")
            return

        # Create PR
        _send_progress(im_client, chat_id, message_id,
                       f"📝 Creating PR with {len(generated_files)} files...")

        # Use the generated spec.yaml if copilot produced one; otherwise skip
        spec_yaml_content = ""
        for f in generated_files:
            if f["path"].endswith("spec.yaml"):
                spec_yaml_content = f["content"]
                break
        if not spec_yaml_content:
            # Check for test-flow.md as alternative summary
            for f in generated_files:
                if f["path"].endswith("test-flow.md"):
                    spec_yaml_content = f["content"]
                    break
        if not spec_yaml_content:
            spec_yaml_content = f"# Generated by Copilot CLI at {timestamp}\n# Engine: copilot-cli\n# Files: {len(generated_files)}\n"

        pr_url = _create_test_pr(
            files=generated_files,
            spec_yaml=spec_yaml_content,
            timestamp=timestamp,
            trigger_type=f"{trigger_type} (copilot-cli)",
            input_summary=input_text[:200],
        )

        # Store run state
        run_state = {
            "spec_yaml": spec_yaml_content,
            "pr_url": pr_url,
            "branch_name": f"ai-test-gen/genspec-{timestamp}",
            "timestamp": timestamp,
            "input_text": input_text,
            "trigger_type": trigger_type,
            "engine": "copilot",
            "files": generated_files,
            "session_file": str(session_file),
        }
        if thread_id:
            _active_runs[thread_id] = run_state

        feature_count = sum(1 for f in generated_files if f["path"].endswith(".feature"))
        data_count = sum(1 for f in generated_files if f["path"].endswith(".json"))

        summary = (
            f"## ✅ Tests Generated via Copilot CLI ({elapsed:.0f}s)\n\n"
            f"| Metric | Value |\n"
            f"|--------|-------|\n"
            f"| Engine | `copilot-cli` |\n"
            f"| .feature files | {feature_count} |\n"
            f"| Data files (.json) | {data_count} |\n"
            f"| PR | {pr_url} |\n\n"
            f"**Actions:**\n"
            f"- `/refine <feedback>` — regenerate with feedback\n"
            f"- Review and merge the PR when ready"
        )
        _send_progress(im_client, chat_id, message_id, summary)

    except subprocess.TimeoutExpired:
        _send_progress(im_client, chat_id, message_id,
                       "❌ Copilot CLI timed out (10 min limit).")
    except Exception as exc:
        log.exception("Copilot CLI pipeline failed: %s", exc)
        _send_progress(
            im_client, chat_id, message_id,
            f"❌ **Copilot CLI Failed**\n\n```\n{str(exc)[:500]}\n```",
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _build_copilot_prompt(input_text: str, trigger_type: str, output_dir: Path) -> str:
    """Build the prompt sent to Copilot CLI.
    
    The input_text may contain structured sections:
      [PRD] ... [Tech Design] ... [PR] ... [Additional Context] ...
    These are parsed and included as explicit instruction sections.
    """
    project_root = Path(__file__).resolve().parents[3]
    import re

    # Determine PR number from input if available
    pr_match = re.search(r'(?:PR|#)(\d+)', input_text)
    pr_number = pr_match.group(1) if pr_match else "0"
    pr_url_match = re.search(r'github\.com/[^/]+/[^/]+/pull/(\d+)', input_text)
    if pr_url_match:
        pr_number = pr_url_match.group(1)

    # Resolve Lark URLs in input
    resolved_input = _resolve_lark_urls(input_text)

    # Parse structured sections from input
    has_prd = "[PRD]" in resolved_input
    has_design = "[Tech Design]" in resolved_input
    has_pr = "[PR]" in resolved_input

    prompt = (
        "## Skill: testgen-fprtckt\n\n"
    )

    # Inject skill content directly (--plugin-dir doesn't work for raw skill files)
    skill_file = project_root / ".github" / "skills" / "testgen-fprtckt" / "SKILL.md"
    if skill_file.exists():
        skill_content = skill_file.read_text(encoding="utf-8")
        # Truncate to keep prompt reasonable (keep methodology + output format sections)
        prompt += f"<skill_instructions>\n{skill_content[:15000]}\n</skill_instructions>\n\n"
    
    prompt += (
        f"## Task\n\n"
        f"Generate a COMPLETE integration test package. Trigger type: {trigger_type}\n\n"
        f"**CRITICAL: Apply the Test Dimension Matrix methodology from the skill above.**\n"
        f"- Identify ALL calculation paths (AP vs BP if applicable)\n"
        f"- For each numeric parameter, test boundary values (min, min+1, max-1, max)\n"
        f"- Generate separate test groups per path × calc method × boundary\n"
        f"- Target 40-80 test cases (not 10-15)\n"
        f"- Include admin tool tests if the feature has config UI\n\n"
    )

    # Add analysis instructions based on what sources are provided
    if has_prd or has_design:
        prompt += "## Analysis Strategy\n\n"
        if has_prd:
            prompt += (
                "1. **Read the PRD** below — identify user-facing features, "
                "acceptance criteria, and edge cases to test\n"
            )
        if has_design:
            prompt += (
                f"{'2' if has_prd else '1'}. **Read the Tech Design** below — identify "
                "affected endpoints, request/response schemas, error codes, "
                "and integration points between services\n"
            )
        if has_pr:
            prompt += (
                f"{'3' if has_prd and has_design else '2' if has_prd or has_design else '1'}. "
                "**Read the PR diff** — identify actual code changes and map them to "
                "the design/PRD requirements\n"
            )
        prompt += (
            f"\nCombine all sources to produce comprehensive test coverage that validates "
            f"the feature works as specified in the PRD and designed in the tech doc.\n\n"
        )

    prompt += f"## Input Sources\n\n{resolved_input}\n\n"

    prompt += (
        f"## Output Requirements (COMPLETE TEST PACKAGE)\n\n"
        f"Write ALL generated files to: `{output_dir}`\n\n"
        f"You MUST produce ALL of these artifacts:\n"
        f"1. `{output_dir}/test-flow.md` — Call chain, preconditions, execution order\n"
        f"2. `{output_dir}/summary.md` — Test case summary table (testCase, ruleKey, precondition, expected, priority)\n"
        f"3. `{output_dir}/fprtckt.feature` — Karate feature using Scenario Outline + Examples table\n"
        f"4. `{output_dir}/rules/` — Rule JSON files needed for tests to pass\n"
        f"5. `{output_dir}/{{testCase}}/request.json` — Full request body per scenario\n"
        f"6. `{output_dir}/{{testCase}}/expect.json` — Full expected response (use Karate fuzzy markers for dynamic fields)\n\n"
        f"IMPORTANT:\n"
        f"- Use `Scenario Outline` + `Examples` table (NOT individual Scenarios)\n"
        f"- Use `extensiveReusable.feature` call pattern (see existing tests)\n"
        f"- Calculate EXACT expected values from rule formulas, not just `> 0`\n"
        f"- Include rule files that must be loaded into LocalStack S3\n"
        f"- Document Redis/cache preconditions if tests are stateful\n\n"
        f"## Context Sources (READ THESE)\n\n"
        f"- Service architecture: `tools/test_gen/knowledge/fprtckt_architecture.md`\n"
        f"- Domain context: `domain-context.yaml`\n"
        f"- Existing test patterns: `service-test/src/test/java/fprtckt/` in fpr-fprtckt\n"
        f"- Existing rules format: `service-test/service/fprtckt/test-infrastructure/data/localstack/s3/`\n"
        f"- Reusable helper: `service-test/src/test/java/extensiveReusable.feature`\n"
        f"- Real request samples: `wiremock-poc/mappings/` and `wiremock-poc/recordings/`\n\n"
    )

    if pr_number != "0":
        prompt += (
            f"\n## PR to analyze\n\n"
            f"Run: `gh pr diff {pr_number} --repo traveloka/fpr-fprtckt`\n"
            f"Also: `gh pr view {pr_number} --repo traveloka/fpr-fprtckt`\n"
            f"\nAfter reading the diff:\n"
            f"1. Trace the call chain: handler → service → calculator → cache/downstream\n"
            f"2. Identify which rules must exist (check rule loading code)\n"
            f"3. Identify Redis/cache dependencies (stateful tests need ordering)\n"
            f"4. Calculate expected values from the formulas in the code\n"
        )

    return prompt


def _collect_copilot_output(output_dir: Path, timestamp: str) -> list[dict]:
    """Collect generated files from copilot output directory."""
    import glob as glob_mod
    files = []

    for file_path in sorted(output_dir.rglob("*")):
        if file_path.is_file():
            rel_path = file_path.relative_to(output_dir)
            # Map to service-test path
            target_path = f"service-test/src/test/java/fprtckt/ai-generated/genspec-{timestamp}/{rel_path}"
            files.append({
                "path": target_path,
                "content": file_path.read_text(encoding="utf-8"),
            })

    return files


def _extract_files_from_session(session_file: Path, timestamp: str) -> list[dict]:
    """Extract code blocks from Copilot CLI session transcript as fallback."""
    if not session_file.exists():
        return []

    import re
    content = session_file.read_text(encoding="utf-8")
    files = []

    # Look for ```yaml or ```gherkin code blocks with file-like content
    pattern = re.compile(
        r'```(?:yaml|gherkin|karate|json)\s*\n(.*?)```',
        re.DOTALL,
    )
    for i, match in enumerate(pattern.finditer(content)):
        block = match.group(1).strip()
        if not block:
            continue

        # Determine file extension from content
        if block.startswith("Feature:") or "Scenario:" in block:
            ext = ".feature"
            name = f"test_{i}"
        elif block.startswith("{"):
            ext = ".json"
            name = f"data_{i}"
        else:
            ext = ".yaml"
            name = f"spec_{i}" if i == 0 else f"part_{i}"

        target = f"service-test/src/test/java/fprtckt/ai-generated/genspec-{timestamp}/{name}{ext}"
        files.append({"path": target, "content": block})

    return files


def refine_and_update_pr(
    thread_id: str,
    feedback: str,
    *,
    chat_id: str,
    message_id: str,
    im_client: Any,
) -> None:
    """Re-run pipeline with feedback and update the existing PR."""
    thread = threading.Thread(
        target=_refine_pipeline,
        args=(thread_id, feedback),
        kwargs={
            "chat_id": chat_id,
            "message_id": message_id,
            "im_client": im_client,
        },
        daemon=True,
    )
    thread.start()


def _refine_pipeline(
    thread_id: str,
    feedback: str,
    *,
    chat_id: str,
    message_id: str,
    im_client: Any,
) -> None:
    """Internal: re-run with feedback, update existing PR branch."""
    run_state = _active_runs.get(thread_id)
    if not run_state:
        _send_progress(im_client, chat_id, message_id,
                       "❌ No active genspec run in this thread. Use `genspec` first.")
        return
    
    try:
        from .pipeline import build_pipeline, PipelineState
        
        # Build refined input
        original_input = run_state["input_text"]
        prev_spec = run_state["spec_yaml"]
        resolved_input = _resolve_lark_urls(original_input)
        
        # Inject seed traffic
        from ..flow_a.orchestrator import _load_seed_traffic
        project_root = Path(__file__).resolve().parents[3]
        seeds_text = _load_seed_traffic(resolved_input, {}, project_root)
        
        refine_input = (
            f"## Refinement Request\n\n"
            f"The previous spec needs improvement based on feedback.\n\n"
            f"### Feedback\n{feedback}\n\n"
            f"### Previous Spec\n```yaml\n{prev_spec}\n```\n\n"
            f"### Original Input\n{resolved_input}\n"
        )
        if seeds_text:
            refine_input += f"\n\n## Seed Traffic\n{seeds_text}"
        
        _send_progress(im_client, chat_id, message_id,
                       f"🔄 **Refining** with feedback:\n> {feedback[:200]}")
        
        graph = build_pipeline()
        app = graph.compile()
        
        initial_state: PipelineState = {
            "trigger_type": run_state["trigger_type"],
            "input_text": refine_input,
            "review_round": 0,
            "quality_gate_round": 0,
            "progress": [],
        }
        
        start_time = time.time()
        final_state = initial_state.copy()
        
        for event in app.stream(initial_state):
            node_name = list(event.keys())[0]
            node_output = event[node_name]
            final_state.update(node_output)
            progress = node_output.get("progress", [])
            if progress and progress[-1]:
                _send_progress(im_client, chat_id, message_id, progress[-1])
        
        elapsed = time.time() - start_time
        spec_yaml = final_state.get("spec_yaml", "")
        
        if not spec_yaml:
            _send_progress(im_client, chat_id, message_id,
                           "❌ Refinement produced no spec.")
            return
        
        # Convert to Karate
        import yaml
        spec_dict = yaml.safe_load(spec_yaml) or {}
        from ..flow_a.spec_to_karate import convert_spec_to_karate
        
        timestamp = run_state["timestamp"]
        karate_result = convert_spec_to_karate(spec_dict, pr_number=0)
        feature_file = karate_result["feature_file"]
        data_files = karate_result["data_files"]
        
        def _rewrite_path(path: str) -> str:
            return path.replace("/pr-0/", f"/genspec-{timestamp}/")
        
        feature_file["path"] = _rewrite_path(feature_file["path"])
        for df in data_files:
            df["path"] = _rewrite_path(df["path"])
        
        all_files = [feature_file] + data_files
        
        # Update existing PR branch (force push new files)
        _send_progress(im_client, chat_id, message_id,
                       "📝 Updating PR with refined tests...")
        
        branch_name = run_state["branch_name"]
        _update_pr_branch(branch_name, all_files, spec_yaml, feedback)
        
        # Update run state
        run_state["spec_yaml"] = spec_yaml
        run_state["files"] = all_files
        _active_runs[thread_id] = run_state
        
        summary = (
            f"## ✅ PR Updated ({elapsed:.0f}s)\n\n"
            f"| Metric | Value |\n"
            f"|--------|-------|\n"
            f"| Feature file | `{feature_file['path']}` |\n"
            f"| Data files | {len(data_files)} |\n"
            f"| PR | {run_state['pr_url']} |\n\n"
            f"Continue with `/refine <feedback>` or merge when ready."
        )
        _send_progress(im_client, chat_id, message_id, summary)
        
    except Exception as exc:
        log.exception("Refine failed: %s", exc)
        _send_progress(im_client, chat_id, message_id,
                       f"❌ **Refine Failed**\n\n```\n{str(exc)[:500]}\n```")


def get_active_run(thread_id: str) -> Optional[dict]:
    """Get active run state for a thread (used by lark_bot dispatch)."""
    return _active_runs.get(thread_id)


# ─────────────────────── PR Creation ───────────────────────


REPO = "panlina-cmd/fpr-fprtckt"


def _create_test_pr(
    files: list[dict],
    spec_yaml: str,
    timestamp: str,
    trigger_type: str,
    input_summary: str,
) -> str:
    """Create a new PR in fpr-fprtckt with generated Karate test files.
    
    Uses `gh` CLI to clone, commit, push, and create PR.
    Returns the PR URL.
    """
    branch_name = f"ai-test-gen/genspec-{timestamp}"
    
    def run(cmd, cwd=None):
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, cwd=cwd, timeout=180,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Command failed: {cmd}\nstderr: {result.stderr[:500]}")
        return result.stdout.strip()
    
    work_dir = tempfile.mkdtemp(prefix="genspec-pr-")
    
    try:
        # Clone (no shallow — shallow clone causes PR creation failures on GitHub)
        run(f"gh repo clone {REPO} {work_dir}/repo")
        repo_dir = f"{work_dir}/repo"
        
        # Create branch from main
        run(f"git checkout -b {branch_name}", cwd=repo_dir)
        
        # Write all files
        for f in files:
            file_path = Path(repo_dir) / f["path"]
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(f["content"], encoding="utf-8")
        
        # Also write the spec.yaml for reference
        spec_path = Path(repo_dir) / f"service-test/src/test/java/fprtckt/ai-generated/genspec-{timestamp}/spec.yaml"
        spec_path.parent.mkdir(parents=True, exist_ok=True)
        spec_path.write_text(spec_yaml, encoding="utf-8")
        
        # Commit — use a file for the message to avoid shell escaping issues
        run("git add .", cwd=repo_dir)
        commit_msg = (
            f"feat(test): AI-generated service tests\n\n"
            f"Generated by @testgen genspec ({trigger_type})\n"
            f"Input: {input_summary[:200]}\n\n"
            f"Co-authored-by: AI Test Gen Bot <bot@traveloka.com>"
        )
        commit_msg_file = Path(work_dir) / "commit_msg.txt"
        commit_msg_file.write_text(commit_msg, encoding="utf-8")
        run(f'git commit -F {commit_msg_file}', cwd=repo_dir)
        
        # Push (set upstream)
        run(f"git push -u origin {branch_name}", cwd=repo_dir)
        
        # Create PR — use --body-file to avoid shell escaping issues and timeouts
        file_list = "\n".join(f"- `{f['path']}`" for f in files)
        pr_body = (
            f"## 🤖 AI-Generated Service Tests\n\n"
            f"**Trigger:** `{trigger_type}`\n"
            f"**Input:** {input_summary[:300]}\n\n"
            f"**Files:**\n{file_list}\n\n"
            f"---\n"
            f"_Auto-generated by `@testgen genspec`. Use `/refine` in Lark to iterate._"
        )
        
        body_file = Path(work_dir) / "pr_body.md"
        body_file.write_text(pr_body, encoding="utf-8")
        
        pr_url = run(
            f'gh pr create --repo {REPO} --base master --head {branch_name} '
            f'--title "feat(test): AI-generated tests ({timestamp})" '
            f'--body-file {body_file} --draft',
            cwd=repo_dir,
        )
        
        return pr_url
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _update_pr_branch(branch_name: str, files: list[dict], spec_yaml: str, feedback: str) -> None:
    """Force-push updated files to an existing PR branch."""
    def run(cmd, cwd=None):
        result = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, cwd=cwd, timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Command failed: {cmd}\nstderr: {result.stderr[:500]}")
        return result.stdout.strip()
    
    work_dir = tempfile.mkdtemp(prefix="genspec-refine-")
    
    try:
        run(f"gh repo clone {REPO} {work_dir}/repo -- --branch {branch_name}")
        repo_dir = f"{work_dir}/repo"
        
        # Remove old ai-generated files and write new ones
        import glob as glob_mod
        for old_file in glob_mod.glob(f"{repo_dir}/service-test/src/test/java/fprtckt/ai-generated/**/*", recursive=True):
            if Path(old_file).is_file():
                Path(old_file).unlink()
        
        for f in files:
            file_path = Path(repo_dir) / f["path"]
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(f["content"], encoding="utf-8")
        
        # Write updated spec
        timestamp = branch_name.split("genspec-")[-1]
        spec_path = Path(repo_dir) / f"service-test/src/test/java/fprtckt/ai-generated/genspec-{timestamp}/spec.yaml"
        spec_path.parent.mkdir(parents=True, exist_ok=True)
        spec_path.write_text(spec_yaml, encoding="utf-8")
        
        run("git add -A", cwd=repo_dir)
        run(f'git commit -m "refine: {feedback[:80]}"', cwd=repo_dir)
        run(f"git push origin {branch_name}", cwd=repo_dir)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _resolve_lark_urls(input_text: str) -> str:
    """Find Lark doc URLs in input text and replace/append with fetched content.
    
    If a URL is found, fetches the document and injects the raw_text content
    so the LLM agents can work with actual document content instead of just a URL.
    """
    import re
    
    lark_url_pattern = re.compile(
        r'https?://[a-z]+\.(?:sg\.)?larksuite\.com/(?:wiki|docx|docs)/([A-Za-z0-9_-]+)'
    )
    
    urls_found = lark_url_pattern.findall(input_text)
    if not urls_found:
        return input_text
    
    try:
        from .. import lark_docs
    except ImportError:
        log.warning("Cannot import lark_docs — URLs will not be resolved")
        return input_text
    
    resolved_parts = []
    for url_match in lark_url_pattern.finditer(input_text):
        url = url_match.group(0)
        try:
            doc = lark_docs.fetch_lark_doc(url)
            title = doc.get("title", "Untitled")
            raw_text = doc.get("raw_text", "")
            if raw_text:
                # Replace URL with actual content (truncate very large docs)
                max_chars = 15000  # ~15K chars per doc to fit in context
                content = raw_text[:max_chars]
                if len(raw_text) > max_chars:
                    content += f"\n\n... (truncated, {len(raw_text)} total chars)"
                resolved_parts.append((url, f"[Document: {title}]\n{content}"))
                log.info("Resolved Lark URL %s → '%s' (%d chars)", url, title, len(raw_text))
        except Exception as exc:
            log.warning("Failed to fetch Lark doc %s: %s", url, exc)
    
    # Replace URLs with fetched content
    result = input_text
    for url, content in resolved_parts:
        result = result.replace(url, content)
    
    return result


def _send_progress(im_client: Any, chat_id: str, reply_to: str, text: str, **kwargs) -> Optional[str]:
    """Send a progress update to Lark, always replying to the same parent message (thread).
    
    All messages reply_to the user's original message_id, which keeps them
    in the same Lark thread.
    
    Returns the message_id of the sent message.
    """
    try:
        result = im_client.send_text(
            chat_id,
            text,
            receive_id_type="chat_id",
            reply_to_message_id=reply_to,
        )
        return result.get("message_id") if isinstance(result, dict) else None
    except Exception as exc:
        log.warning("Failed to send progress: %s", exc)
        return None


def _send_spec_chunks(im_client: Any, chat_id: str, reply_to: str, spec_yaml: str) -> None:
    """Send YAML spec in chunks to avoid Lark message size limits."""
    MAX_CHUNK = 3000
    
    if len(spec_yaml) <= MAX_CHUNK:
        _send_progress(
            im_client, chat_id, reply_to,
            f"## 📄 Generated Spec\n\n```yaml\n{spec_yaml}\n```",
        )
        return
    
    # Split by scenario boundaries
    lines = spec_yaml.split("\n")
    chunks: list[str] = []
    current_chunk: list[str] = []
    current_len = 0
    
    for line in lines:
        if (line.strip().startswith("- intent:") or line.strip().startswith("- name:")) and current_len > MAX_CHUNK:
            chunks.append("\n".join(current_chunk))
            current_chunk = []
            current_len = 0
        current_chunk.append(line)
        current_len += len(line) + 1
    
    if current_chunk:
        chunks.append("\n".join(current_chunk))
    
    for i, chunk in enumerate(chunks):
        header = f"## 📄 Spec ({i+1}/{len(chunks)})\n\n" if len(chunks) > 1 else "## 📄 Generated Spec\n\n"
        _send_progress(
            im_client, chat_id, reply_to,
            f"{header}```yaml\n{chunk}\n```",
        )
        time.sleep(0.5)  # Rate limit protection
