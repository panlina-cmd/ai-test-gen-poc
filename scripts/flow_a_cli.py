#!/usr/bin/env python3
"""Flow A CLI — run locally against a real GitHub PR.

Usage:
  python3 scripts/flow_a_cli.py generate --pr 123
  python3 scripts/flow_a_cli.py approve --pr 123
  python3 scripts/flow_a_cli.py refine --pr 123 --feedback "Add edge cases for negative amounts"

Requires:
  GITHUB_TOKEN=<pat with repo scope>
  LLM_API_KEY=<traveloka genai gateway key>

Mock mode:
  POC_FAKE_GITHUB=1 POC_FAKE_LLM=1 python3 scripts/flow_a_cli.py generate --pr 999
"""
import argparse
import logging
import os
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml
from tools.test_gen.flow_a.orchestrator import generate_spec, approve_spec, refine_spec, run_tests

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def load_domain_context() -> dict:
    ctx_path = Path(__file__).resolve().parents[1] / "domain-context.yaml"
    if ctx_path.exists():
        return yaml.safe_load(ctx_path.read_text()) or {}
    return {}


def cmd_generate(args):
    pr_refs = _parse_pr_refs(args.pr)
    result = generate_spec(
        pr_refs=pr_refs,
        domain_context=load_domain_context(),
        lark_chat_id=args.lark_chat_id,
    )
    print(f"\n✅ Spec generated and committed!")
    print(f"   Path: {result['spec_path']}")
    print(f"   Scenarios: {len(result['spec'].get('scenarios', []))}")
    print(f"   PR Comment ID: {result['pr_comment_id']}")


def _parse_pr_refs(pr_args: list[str]) -> list[dict]:
    """Parse PR arguments into structured refs.

    Accepts:
      - "1610" → {"repo": default, "number": 1610}
      - "traveloka/fpr-tool:4521" → {"repo": "traveloka/fpr-tool", "number": 4521}
    """
    default_repo = os.environ.get("POC_GITHUB_REPO", "traveloka/fpr-fprtckt")
    refs = []
    for pr_arg in pr_args:
        if ":" in pr_arg and not pr_arg.startswith("http"):
            repo, number = pr_arg.rsplit(":", 1)
            refs.append({"repo": repo, "number": int(number)})
        else:
            refs.append({"repo": default_repo, "number": int(pr_arg)})
    return refs


def cmd_approve(args):
    result = approve_spec(
        pr_number=args.pr,
        domain_context=load_domain_context(),
    )
    print(f"\n✅ Karate tests generated and committed!")
    print(f"   Feature: {result['feature_path']}")
    print(f"   Files committed: {result['files_committed']}")


def cmd_refine(args):
    result = refine_spec(
        pr_number=args.pr,
        feedback=args.feedback,
        domain_context=load_domain_context(),
    )
    print(f"\n✅ Spec refined and re-committed!")
    print(f"   Path: {result['spec_path']}")
    print(f"   Scenarios: {len(result['spec'].get('scenarios', []))}")


def cmd_run_tests(args):
    result = run_tests(
        pr_number=args.pr,
        domain_context=load_domain_context(),
        mode=args.mode,
    )
    total = result.get("total", 0)
    passed = result.get("passed", 0)
    failed = result.get("failed", 0)

    if total == 0:
        print(f"\n⚠️  No test results available.")
        if result.get("note"):
            print(f"   {result['note']}")
        if result.get("error"):
            print(f"   Error: {result['error']}")
    elif failed == 0:
        print(f"\n✅ All tests passed! ({passed}/{total})")
    else:
        print(f"\n❌ {failed} test(s) failed ({passed}/{total} passed)")
        for s in result.get("scenarios", []):
            if s["status"] == "failed":
                print(f"   ❌ {s['name']}: {s.get('error', 'unknown error')}")

    if result.get("check_id"):
        print(f"   Check Run ID: {result['check_id']}")


def main():
    parser = argparse.ArgumentParser(description="Flow A — AI Test Generation CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="Generate spec from PR(s)")
    gen.add_argument("--pr", action="append", required=True,
                     help="PR reference: NUMBER or REPO:NUMBER (can specify multiple)")
    gen.add_argument("--lark-chat-id", default=None, help="Lark chat ID for notification")

    app = sub.add_parser("approve", help="Approve spec and generate .feature")
    app.add_argument("--pr", type=int, required=True, help="PR number")

    ref = sub.add_parser("refine", help="Refine spec with feedback")
    ref.add_argument("--pr", type=int, required=True, help="PR number")
    ref.add_argument("--feedback", required=True, help="Refinement feedback")

    run = sub.add_parser("run-tests", help="Run AI-generated tests and report results")
    run.add_argument("--pr", type=int, required=True, help="PR number")
    run.add_argument(
        "--mode",
        choices=["local", "existing-ci"],
        default="existing-ci",
        help="How to run tests: local (gradle), existing-ci (rely on auto-triggered workflow)",
    )

    args = parser.parse_args()

    if not os.environ.get("POC_FAKE_GITHUB") and not os.environ.get("GITHUB_TOKEN"):
        print("❌ GITHUB_TOKEN not set. Set it or use POC_FAKE_GITHUB=1 for testing.")
        sys.exit(1)

    if not os.environ.get("POC_FAKE_LLM") and not os.environ.get("LLM_API_KEY"):
        print("❌ LLM_API_KEY not set. Set it or use POC_FAKE_LLM=1 for testing.")
        sys.exit(1)

    # In mock mode, seed a fake PR if it doesn't exist
    if os.environ.get("POC_FAKE_GITHUB") == "1":
        from tools.test_gen import github_client
        gh = github_client.get_client()
        try:
            gh.get_pr(pr_number=args.pr)
        except Exception:
            gh.seed_pr(
                pr_number=args.pr,
                title=f"[mock] Test PR #{args.pr}",
                body="Mock PR for local testing",
                branch=f"feat/mock-pr-{args.pr}",
                diff="diff --git a/src/Test.java b/src/Test.java\n+// mock change",
                changed_files=[{"filename": "src/Test.java", "status": "modified", "patch": "+// mock"}],
            )

    commands = {"generate": cmd_generate, "approve": cmd_approve, "refine": cmd_refine, "run-tests": cmd_run_tests}
    commands[args.command](args)


if __name__ == "__main__":
    main()
