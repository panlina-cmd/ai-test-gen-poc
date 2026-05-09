"""Step 2 — Karate test generator.

Inputs:
    - the confirmed AC list (Step 1, after PM approves)
    - domain context (loaded from domain-context.yaml)
    - in-repo few-shot examples (chosen by `few_shot.select_examples`)
    - identifying metadata (requirement_id, prd_title) for tagging

Output (JSON shape):
    {
      "files": [{path, content}, ...],
      "ac_to_scenario_map": {AC3: [...], AC4: [...]},
      "skipped_acs": [{ac_id, reason}, ...],
      "model_metadata": {...}
    }

Only ACs whose `test_type == "service_test"` are converted; the rest
land in `skipped_acs` with a reason. ACs with `needs_clarification=True`
are also skipped (we never generate against ambiguous specs).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import jinja2

from . import few_shot, llm

PROMPTS_DIR = Path(__file__).parent / "prompts"
TEMPLATE_NAME = "step2-test-generator.j2"


class GeneratorError(RuntimeError):
    """Raised when Step 2 returns a malformed payload."""


def render_prompt(
    *,
    confirmed_acs: list[dict[str, Any]],
    skipped_acs: list[dict[str, Any]],
    domain_context: dict[str, Any],
    examples: list[dict[str, str]],
    requirement_id: str,
    prd_title: str,
) -> str:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(PROMPTS_DIR)),
        autoescape=False,
        keep_trailing_newline=True,
    )
    tmpl = env.get_template(TEMPLATE_NAME)
    return tmpl.render(
        confirmed_acs=confirmed_acs,
        skipped_acs=skipped_acs,
        prd_title=prd_title,
        requirement_id=requirement_id,
        service=domain_context.get("service", "fprtckt"),
        domain=domain_context.get("domain", ""),
        key_concepts=domain_context.get("key_concepts", []),
        invariants=domain_context.get("invariants", []),
        api_base_paths=domain_context.get("api_base_paths", []),
        karate_conventions=domain_context.get("karate_conventions", {}),
        required_tag=domain_context.get("karate_conventions", {}).get("required_tag", "@fprtckt"),
        ai_tags=domain_context.get("karate_conventions", {}).get(
            "ai_generated_extra_tags", ["@ai-generated", "@req-{requirement_id}"]
        ),
        examples_block=few_shot.render_examples_block(examples),
    )


def split_acs(extracted: list[dict[str, Any]]) -> tuple[list, list]:
    """Partition ACs into (testable, skipped-with-reason)."""
    testable: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for ac in extracted:
        if ac.get("needs_clarification"):
            skipped.append({
                "ac_id": ac["id"],
                "reason": "needs_clarification=true (blocked pending PM input)",
            })
            continue
        if ac.get("test_type") != "service_test":
            skipped.append({
                "ac_id": ac["id"],
                "reason": f"test_type={ac.get('test_type')!r}, out of fprtckt service-test scope",
            })
            continue
        testable.append(ac)
    return testable, skipped


def generate_tests(
    *,
    confirmed_acs: list[dict[str, Any]],
    domain_context: dict[str, Any],
    requirement_id: str,
    prd_title: str,
) -> dict[str, Any]:
    """Run Step 2 end to end.

    Args:
        confirmed_acs: Full AC list from Step 1 (we'll partition internally).
        domain_context: Loaded domain-context.yaml.
        requirement_id: e.g. "pricing-sandbox" — used in path + tag templating.
        prd_title: For prompt context only.
    """
    testable, skipped = split_acs(confirmed_acs)
    examples = few_shot.select_examples(domain_context)
    prompt = render_prompt(
        confirmed_acs=testable,
        skipped_acs=skipped,
        domain_context=domain_context,
        examples=examples,
        requirement_id=requirement_id,
        prd_title=prd_title,
    )
    response = llm.call_llm(prompt, step="generate")
    response = _validate(response)

    # The Step-2 LLM may have its own opinion about which ACs to skip
    # (e.g. it noticed an ambiguity we didn't catch). We MERGE its
    # skipped_acs with ours rather than replacing — never silently drop
    # signal we already had.
    pre_skipped_ids = {s["ac_id"] for s in skipped}
    for s in response.get("skipped_acs", []) or []:
        if s.get("ac_id") and s["ac_id"] not in pre_skipped_ids:
            skipped.append(s)
            pre_skipped_ids.add(s["ac_id"])
    response["skipped_acs"] = skipped
    return response


def _validate(response: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(response, dict):
        raise GeneratorError(f"expected JSON object, got {type(response).__name__}")
    if "files" not in response or not isinstance(response["files"], list):
        raise GeneratorError("response missing 'files' list")

    response.setdefault("ac_to_scenario_map", {})
    response.setdefault("skipped_acs", [])
    response.setdefault("model_metadata", {})

    for i, f in enumerate(response["files"]):
        if not isinstance(f, dict):
            raise GeneratorError(f"files[{i}] is not an object")
        if "path" not in f or "content" not in f:
            raise GeneratorError(f"files[{i}] missing 'path' or 'content'")
    return response


__all__ = ["generate_tests", "render_prompt", "split_acs", "GeneratorError"]
