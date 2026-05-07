#!/usr/bin/env python3
"""Quick smoke test for the LLM gateway.

Usage:
    LLM_API_KEY=sk-xxx python3 smoke_llm.py

Sends a tiny prompt and prints the parsed JSON.  Intentionally minimal —
exists to confirm credentials, model name, and JSON parsing all line up
before running a full Stage 1A generation.
"""
import os
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from poc import call_llm  # noqa: E402


PROMPT = """Return strict JSON in this exact shape:
{"ping": "pong", "model_self_reported": "<your model id>", "two_plus_two": 4}

Do not wrap the JSON in code fences. Do not include explanatory prose.
"""


def main() -> None:
    if not os.environ.get("LLM_API_KEY"):
        sys.exit("Set LLM_API_KEY in env (e.g. export LLM_API_KEY=sk-...)")
    print(f"[smoke] gateway: {os.environ.get('LLM_API_URL', '<default>')}")
    print(f"[smoke] model:   {os.environ.get('LLM_MODEL', 'gemini-2.5-flash')}")
    out = call_llm(PROMPT)
    print(f"[smoke] parsed:  {out}")
    assert out.get("ping") == "pong", "Smoke test failed: expected ping=pong"
    print("[smoke] OK — gateway, auth, and JSON parsing all working.")


if __name__ == "__main__":
    main()
