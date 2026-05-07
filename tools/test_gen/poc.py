#!/usr/bin/env python3
"""
AI Test Gen POC — Lark Task → Karate Tests → local branch + (optional) PR.

POC scope:
- Lark API: read task, patch task description with PR/branch link.
- LLM: prompt template `prompts/stage1a-lark-task.j2`.
- Repo write: stages files in repo, creates branch, commits, prints next steps.
- GitHub PR open: stubbed (requires GITHUB_TOKEN + repo); otherwise prints `gh` command.

Usage:
    python3 poc.py --task-guid <GUID> [--repo PATH] [--dry-run]

This scaffold is intentionally <300 lines. Production version should split
into modules and add: webhook signature verification, retries, observability,
LLM cost tracking, and Lark event-subscription mode.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml  # PyYAML

LARK_BASE = "https://open.larksuite.com/open-apis"


# ────────────────────────────── Lark client ──────────────────────────────

class LarkClient:
    """Minimal wrapper around Lark Open Platform Task v2 API.

    For the POC we expose `get_task`, `patch_task_description`. In the
    Cursor-based demo these are bypassed in favor of MCP calls.
    """

    def __init__(self, app_id: str, app_secret: str):
        self.app_id = app_id
        self.app_secret = app_secret
        self._token: str | None = None

    def _tenant_token(self) -> str:
        import httpx
        if self._token:
            return self._token
        r = httpx.post(
            f"{LARK_BASE}/auth/v3/tenant_access_token/internal",
            json={"app_id": self.app_id, "app_secret": self.app_secret},
            timeout=10.0,
        )
        r.raise_for_status()
        self._token = r.json()["tenant_access_token"]
        return self._token

    def get_task(self, task_guid: str) -> dict[str, Any]:
        import httpx
        r = httpx.get(
            f"{LARK_BASE}/task/v2/tasks/{task_guid}",
            headers={"Authorization": f"Bearer {self._tenant_token()}"},
            params={"user_id_type": "open_id"},
            timeout=10.0,
        )
        r.raise_for_status()
        return r.json()["data"]["task"]

    def patch_task_description(self, task_guid: str, new_description: str) -> None:
        import httpx
        r = httpx.patch(
            f"{LARK_BASE}/task/v2/tasks/{task_guid}",
            headers={"Authorization": f"Bearer {self._tenant_token()}"},
            params={"user_id_type": "open_id"},
            json={
                "task": {"description": new_description},
                "update_fields": ["description"],
            },
            timeout=10.0,
        )
        r.raise_for_status()


# ────────────────────────────── AC extraction ──────────────────────────────

AC_MARKER_RE = re.compile(r"\[AC(\d+)\]\s*(.+)", re.IGNORECASE)


@dataclass
class AcceptanceCriterion:
    id: str
    text: str


def parse_explicit_acs(description: str) -> list[AcceptanceCriterion]:
    """Pull `[ACn] ...` lines if present."""
    out = []
    for line in description.splitlines():
        m = AC_MARKER_RE.search(line)
        if m:
            out.append(AcceptanceCriterion(id=f"AC{m.group(1)}", text=m.group(2).strip()))
    return out


# ────────────────────────────── Prompt build ──────────────────────────────

def load_domain_context(repo: Path) -> dict[str, Any]:
    return yaml.safe_load((repo / "domain-context.yaml").read_text())


def build_prompt(template_path: Path, **vars: Any) -> str:
    """Light-weight templating; avoids Jinja2 dependency for the scaffold."""
    txt = template_path.read_text()
    for k, v in vars.items():
        if isinstance(v, list):
            v = ", ".join(map(str, v))
        txt = txt.replace("{{ " + k + " }}", str(v))
    return txt


# ────────────────────────────── LLM call ──────────────────────────────

def call_llm(prompt: str) -> dict[str, Any]:
    """Call the Traveloka GenAI gateway and parse the JSON response.

    Gateway: https://genai.stg.tvlk-data.com/chat/completions
    Auth: Bearer token via env LLM_API_KEY
    Model: env LLM_MODEL (default: gemini-2.5-flash)

    The prompt is expected to ask the LLM to return strict JSON
    (see prompts/stage1a-lark-task.j2 §"Output format"). This function
    extracts that JSON from the assistant message and returns it as a dict.
    """
    if os.environ.get("POC_FAKE_LLM") == "1":
        # Dev/CI mode — caller injects expected `files` separately.
        return {"_fake": True}

    import httpx

    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        sys.exit("Set LLM_API_KEY (or POC_FAKE_LLM=1)")
    base_url = os.environ.get("LLM_API_URL", "https://genai.stg.tvlk-data.com/chat/completions")
    model = os.environ.get("LLM_MODEL", "gemini-2.5-flash")

    body = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a Senior QA Engineer producing acceptance tests for a "
                    "Java + Karate codebase. You must respond with strict JSON only "
                    "(no prose outside the JSON, no markdown fences). The schema "
                    "is defined in the user message's 'Output format' section."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
    }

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

    raw_text = data["choices"][0]["message"]["content"]
    return _extract_json(raw_text)


def _extract_json(text: str) -> dict[str, Any]:
    """Pull the first balanced JSON object out of an LLM message body.

    LLMs sometimes wrap JSON in ```json fences or add stray prose. We strip
    fences and grab from the first '{' to the matching '}'.
    """
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    start = text.find("{")
    if start < 0:
        raise ValueError(f"LLM returned no JSON object: {text[:200]}")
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
                return json.loads(text[start : i + 1])
    raise ValueError("Unbalanced JSON in LLM response")


# ────────────────────────────── Repo write ──────────────────────────────

def write_files(repo: Path, files: list[dict[str, str]]) -> list[Path]:
    written = []
    for f in files:
        dst = repo / f["path"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(f["content"])
        written.append(dst)
    return written


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], check=check, capture_output=True, text=True)


def create_branch_and_commit(
    repo: Path,
    requirement_id: str,
    files: list[Path],
    pr_body: str,
) -> str:
    branch = f"ai-tests/req-{requirement_id.lower()}"
    git(repo, "checkout", "-B", branch)
    for f in files:
        git(repo, "add", str(f.relative_to(repo)))
    msg = f"[AI Tests] {requirement_id}: generated by stage1a-lark-task.v1\n\n{pr_body}"
    git(repo, "commit", "-m", msg)
    return branch


# ────────────────────────────── Main ──────────────────────────────

def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--task-guid", required=True)
    p.add_argument("--repo", default=str(Path(__file__).resolve().parents[2]))
    p.add_argument("--dry-run", action="store_true", help="Print actions; don't write or call APIs.")
    args = p.parse_args()

    repo = Path(args.repo)
    print(f"[poc] repo = {repo}")

    # 1. Fetch task
    lark = LarkClient(os.environ.get("LARK_APP_ID", ""), os.environ.get("LARK_APP_SECRET", ""))
    if args.dry_run or not (lark.app_id and lark.app_secret):
        print("[poc] DRY-RUN — using fixture task data")
        task = json.loads((Path(__file__).parent / "fixtures/task_t291051.json").read_text())
    else:
        task = lark.get_task(args.task_guid)

    summary = task["summary"]
    description = task["description"]
    requirement_id = re.search(r"(t\d+|FPRICE-\d+)", task.get("task_id", "") + summary).group(1)
    service = "fprtckt"  # POC: hardcoded; production reads from custom_field.

    # 2. AC parse → fall back to LLM if none
    acs = parse_explicit_acs(description)
    print(f"[poc] explicit ACs found: {len(acs)}")

    # 3. Build prompt + call LLM
    ctx = load_domain_context(repo)
    prompt = build_prompt(
        Path(__file__).parent / "prompts/stage1a-lark-task.j2",
        task_guid=args.task_guid,
        task_summary=summary,
        service=service,
        requirement_id=requirement_id,
        task_description=description,
        domain=ctx["domain"],
        test_framework=ctx["test_framework"],
        karate_dialect="Karate DSL",
        base_url_var=ctx["karate_conventions"]["base_url_var"],
        key_concepts=ctx["key_concepts"],
        required_tags=[ctx["karate_conventions"]["required_tag"]] + ctx["karate_conventions"]["ai_generated_extra_tags"],
        invariants=ctx["invariants"],
    )

    if args.dry_run:
        print("--- prompt preview (first 30 lines) ---")
        print("\n".join(prompt.splitlines()[:30]))
        print("--- end ---")
        return

    result = call_llm(prompt)

    # 4. Write files + commit
    files = write_files(repo, result["files"])
    branch = create_branch_and_commit(repo, requirement_id, files, result["pr_body"])
    print(f"[poc] branch ready: {branch}")
    print("[poc] next: gh pr create --draft --title '[AI Tests] {req}' --body-file <pr_body>")

    # 5. Patch Lark task description with results
    patched = description + f"\n\n## AI-Generated PR\n- branch: `{branch}`\n- files: {len(files)}"
    if not args.dry_run:
        lark.patch_task_description(args.task_guid, patched)
        print("[poc] task description patched")


if __name__ == "__main__":
    main()
