"""Step 1 — AC extractor.

Renders the `step1-ac-extractor.j2` template against a fetched Lark
doc and asks the LLM for structured ACs in Given/When/Then form. The
heavy lifting (chain-of-thought, confidence, test_type heuristic) is
done in the prompt; this module only wires it up and validates the
returned shape.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import jinja2

from . import llm

PROMPTS_DIR = Path(__file__).parent / "prompts"
TEMPLATE_NAME = "step1-ac-extractor.j2"


class ExtractorError(RuntimeError):
    """Raised on malformed LLM output (missing required keys, bad shape)."""


_REQUIRED_AC_KEYS = {
    "id",
    "given",
    "when",
    "then",
    "confidence",
    "test_type",
    "needs_clarification",
}
_VALID_TEST_TYPES = {"service_test", "e2e"}


def render_prompt(doc: dict[str, Any], domain_context: dict[str, Any]) -> str:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(PROMPTS_DIR)),
        autoescape=False,
        keep_trailing_newline=True,
    )
    tmpl = env.get_template(TEMPLATE_NAME)
    return tmpl.render(
        prd_title=doc.get("title", "(untitled)"),
        prd_owner=doc.get("owner") or "(unknown)",
        prd_text=doc.get("raw_text", ""),
        prd_url=doc.get("url", ""),
        domain=domain_context.get("domain", ""),
        service=domain_context.get("service", ""),
        key_concepts=domain_context.get("key_concepts", []),
        invariants=domain_context.get("invariants", []),
        api_base_paths=domain_context.get("api_base_paths", []),
    )


def extract_acs(doc: dict[str, Any], domain_context: dict[str, Any]) -> dict[str, Any]:
    """Run Step 1.

    Returns the LLM's parsed JSON, after validation/normalisation.
    Raises ExtractorError if the model returns an unusable shape.
    """
    prompt = render_prompt(doc, domain_context)
    response = llm.call_llm(prompt, step="extract")
    return _validate(response)


def _validate(response: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(response, dict):
        raise ExtractorError(f"expected JSON object, got {type(response).__name__}")
    if "extracted_acs" not in response or not isinstance(response["extracted_acs"], list):
        raise ExtractorError("response missing 'extracted_acs' list")

    response.setdefault("summary", "")
    response.setdefault("warnings", [])

    normalised: list[dict[str, Any]] = []
    for i, ac in enumerate(response["extracted_acs"]):
        if not isinstance(ac, dict):
            raise ExtractorError(f"AC[{i}] is not an object: {ac!r}")
        missing = _REQUIRED_AC_KEYS - ac.keys()
        if missing:
            raise ExtractorError(f"AC[{i}] missing keys: {sorted(missing)}")

        ac.setdefault("reasoning", "")
        ac.setdefault("clarification_question", None)

        if ac["test_type"] not in _VALID_TEST_TYPES:
            raise ExtractorError(
                f"AC[{i}] {ac.get('id')!r}: test_type must be one of "
                f"{sorted(_VALID_TEST_TYPES)}, got {ac['test_type']!r}"
            )
        try:
            conf = float(ac["confidence"])
        except (TypeError, ValueError) as exc:
            raise ExtractorError(
                f"AC[{i}] {ac.get('id')!r}: confidence must be numeric"
            ) from exc

        # Spec rule: confidence < 0.7 ⇒ needs_clarification AND a question.
        if conf < 0.7:
            ac["needs_clarification"] = True
            if not ac.get("clarification_question"):
                ac["clarification_question"] = (
                    "Confidence below 0.7: AC needs clarification, but the "
                    "model did not provide a specific question."
                )
        ac["confidence"] = conf
        normalised.append(ac)

    response["extracted_acs"] = normalised
    return response


TEMPLATE_WITH_CODE = "step1-ac-extractor-with-code.j2"


def render_prompt_with_code(
    doc: dict[str, Any],
    domain_context: dict[str, Any],
    code_context: dict[str, Any],
) -> str:
    """Render the enhanced AC extraction prompt with code context."""
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(PROMPTS_DIR)),
        autoescape=False,
        keep_trailing_newline=True,
    )
    tmpl = env.get_template(TEMPLATE_WITH_CODE)
    return tmpl.render(
        prd_title=doc.get("title", "(untitled)"),
        prd_owner=doc.get("owner") or "(unknown)",
        prd_text=doc.get("raw_text", ""),
        prd_url=doc.get("url", ""),
        domain=domain_context.get("domain", ""),
        service=domain_context.get("service", ""),
        key_concepts=domain_context.get("key_concepts", []),
        invariants=domain_context.get("invariants", []),
        api_base_paths=domain_context.get("api_base_paths", []),
        code_context=code_context,
    )


def extract_acs_with_code_context(
    doc: dict[str, Any],
    domain_context: dict[str, Any],
    code_context: dict[str, Any],
) -> dict[str, Any]:
    """Run Step 1 with code context enhancement.

    Like extract_acs(), but injects code analysis results (API list,
    coverage, gaps) into the prompt so the LLM can generate technical ACs.
    """
    prompt = render_prompt_with_code(doc, domain_context, code_context)
    response = llm.call_llm(prompt, step="extract")
    return _validate_with_source(response)


def _validate_with_source(response: dict[str, Any]) -> dict[str, Any]:
    """Validate response, allowing the extra 'source' field on ACs."""
    result = _validate(response)
    for ac in result["extracted_acs"]:
        ac.setdefault("source", "prd")
    result.setdefault("prd_code_inconsistencies", [])
    return result


__all__ = ["extract_acs", "render_prompt", "ExtractorError"]
