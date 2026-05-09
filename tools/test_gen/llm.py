"""LLM client.

Two modes, switched by env var:

- POC_FAKE_LLM=1 (mock mode):
    Return a canned JSON response loaded from fixtures/mock-{step}.json.
    Used by tests and by `service.py` running in fully-offline mode.

- otherwise (real mode):
    Call Traveloka's GenAI gateway, parse the assistant message,
    and return the first balanced JSON object inside it.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

FIXTURES_DIR = Path(__file__).parent / "fixtures"
DEFAULT_GATEWAY = "https://genai.stg.tvlk-data.com/chat/completions"
DEFAULT_MODEL = "gemini-2.5-flash"

# Step-name → mock fixture filename
_MOCK_FIXTURES = {
    "extract": "mock-extract.json",
    "generate": "mock-generate.json",
    "refine": "mock-refine.json",
}


class LLMError(RuntimeError):
    """Raised when the LLM gateway call fails or returns unparseable JSON."""


def is_mock_mode() -> bool:
    return os.environ.get("POC_FAKE_LLM") == "1"


def load_mock(step: str) -> dict[str, Any]:
    """Load a canned response for `step` in {'extract','generate','refine'}."""
    if step not in _MOCK_FIXTURES:
        raise LLMError(f"unknown mock step: {step!r}")
    path = FIXTURES_DIR / _MOCK_FIXTURES[step]
    if not path.exists():
        raise LLMError(f"missing mock fixture: {path}")
    return json.loads(path.read_text())


def call_llm(prompt: str, *, step: str, system: str | None = None) -> dict[str, Any]:
    """Call the LLM (or return canned JSON in mock mode).

    Args:
        prompt: User-message body. Should ask the model to return strict JSON.
        step:   One of 'extract', 'generate', 'refine' — selects the mock
                fixture. Real-mode passes this through opaquely.
        system: Optional system prompt override.

    Returns:
        Parsed JSON dict.
    """
    if is_mock_mode():
        return load_mock(step)

    import httpx

    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        raise LLMError("LLM_API_KEY is not set (or set POC_FAKE_LLM=1 for mock mode)")
    base_url = os.environ.get("LLM_API_URL", DEFAULT_GATEWAY)
    model = os.environ.get("LLM_MODEL", DEFAULT_MODEL)

    sys_msg = system or (
        "You are a Senior QA Engineer producing acceptance tests for a Java + "
        "Karate codebase. Respond with strict JSON only (no markdown fences, "
        "no prose outside the JSON). The schema is defined in the user message."
    )

    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
    }

    try:
        r = httpx.post(
            base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=120.0,
        )
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # network / HTTP / decode errors
        raise LLMError(f"LLM gateway call failed: {exc}") from exc

    try:
        raw_text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"unexpected LLM response shape: {data!r}") from exc

    return _extract_json(raw_text)


def _extract_json(text: str) -> dict[str, Any]:
    """Pull the first balanced JSON object from an assistant message body.

    LLMs sometimes wrap JSON in ```json fences or add stray prose. We strip
    fences and grab text from the first '{' to its matching '}'.
    """
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    start = text.find("{")
    if start < 0:
        raise LLMError(f"LLM returned no JSON object: {text[:200]}")

    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start : i + 1])
                except json.JSONDecodeError as exc:
                    raise LLMError(f"LLM JSON failed to parse: {exc}") from exc
    raise LLMError("unbalanced JSON in LLM response")


if __name__ == "__main__":  # smoke probe
    if not is_mock_mode():
        sys.exit("Set POC_FAKE_LLM=1 to smoke-test without a real key")
    print(json.dumps(load_mock("extract"))[:120], "...")
