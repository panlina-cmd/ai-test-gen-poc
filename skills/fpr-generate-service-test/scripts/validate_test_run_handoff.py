#!/usr/bin/env python3
"""Validate a frozen TestRunHandoff and optionally verify artifact bytes."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse


SHA256 = re.compile(r"^[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
GITHUB_PR = re.compile(r"^https://github\.com/[^/]+/[^/]+/pull/[1-9][0-9]*$")
REQUIRED = {
    "schema_version", "work_item", "context_bundle", "test_document", "test_pr",
    "repository", "head_commit", "test_manifest", "case_ids",
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_https_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    if any(character.isspace() for character in value) or "\\" in value:
        return False
    try:
        parsed = urlparse(value)
        host = parsed.hostname
        parsed.port
    except ValueError:
        return False
    return parsed.scheme == "https" and bool(host)


def _document_case_ids(text: str) -> set[str]:
    start = text.find("## Test Plan")
    end = text.find("## Generated Artifacts", start)
    section = text[start : end if end >= 0 else len(text)] if start >= 0 else ""
    lines = section.splitlines()
    for index, line in enumerate(lines):
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not cells or cells[0] != "Test Case" or "Test Intent" not in cells:
            continue
        cases: set[str] = set()
        for row in lines[index + 2 :]:
            if not row.lstrip().startswith("|"):
                break
            values = [cell.strip() for cell in row.strip().strip("|").split("|")]
            if values:
                cases.add(values[0])
        return cases
    return set()


def _manifest_case_ids(data: object) -> set[str]:
    if not isinstance(data, dict) or not isinstance(data.get("testCases"), list):
        return set()
    return {
        case.get("id")
        for case in data["testCases"]
        if isinstance(case, dict) and isinstance(case.get("id"), str)
    }


def validate_artifact_case_binding(
    data: object, document_text: str, manifest_data: object
) -> list[str]:
    if not isinstance(data, dict) or not isinstance(data.get("case_ids"), list):
        return []
    handoff_cases = set(data["case_ids"])
    errors: list[str] = []
    if handoff_cases != _document_case_ids(document_text):
        errors.append("case_ids must exactly match Test Document Test Plan cases")
    if handoff_cases != _manifest_case_ids(manifest_data):
        errors.append("case_ids must exactly match test manifest cases")
    return errors


def validate(data: object) -> list[str]:
    if not isinstance(data, dict):
        return ["handoff root must be an object"]
    errors: list[str] = []
    if set(data) != REQUIRED:
        errors.append(f"handoff fields must be exactly {sorted(REQUIRED)}")
    if data.get("schema_version") != "1.0":
        errors.append("schema_version must be 1.0")
    if not is_https_url(data.get("work_item")):
        errors.append("work_item must be an HTTPS URL")
    for name, required in (
        ("context_bundle", {"uri", "sha256"}),
        ("test_document", {"uri", "revision", "sha256"}),
        ("test_manifest", {"path", "sha256"}),
    ):
        value = data.get(name)
        if not isinstance(value, dict) or set(value) != required:
            errors.append(f"{name} fields must be exactly {sorted(required)}")
            continue
        if not SHA256.fullmatch(str(value.get("sha256", ""))):
            errors.append(f"{name}.sha256 must be 64 lowercase hex characters")
    context = data.get("context_bundle")
    if isinstance(context, dict) and not is_https_url(context.get("uri")):
        errors.append("context_bundle.uri must be an HTTPS URL")
    document = data.get("test_document")
    if isinstance(document, dict):
        if not is_https_url(document.get("uri")):
            errors.append("test_document.uri must be an HTTPS URL")
        revision = document.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            errors.append("test_document.revision must be a positive integer")
    if not GITHUB_PR.fullmatch(str(data.get("test_pr", ""))):
        errors.append("test_pr must be a GitHub pull request URL")
    if not REPOSITORY.fullmatch(str(data.get("repository", ""))):
        errors.append("repository must be owner/repository")
    manifest = data.get("test_manifest")
    if isinstance(manifest, dict) and (
        not isinstance(manifest.get("path"), str)
        or not manifest.get("path", "").strip()
    ):
        errors.append("test_manifest.path must be non-empty")
    if not COMMIT.fullmatch(str(data.get("head_commit", ""))):
        errors.append("head_commit must be a full lowercase 40-character SHA")
    case_ids = data.get("case_ids")
    if not isinstance(case_ids, list) or not case_ids or len(case_ids) != len(set(case_ids)):
        errors.append("case_ids must be a non-empty unique array")
    elif not all(isinstance(case_id, str) and case_id.strip() for case_id in case_ids):
        errors.append("case_ids entries must be non-empty strings")
    elif not all(re.fullmatch(r"TC-\d{3}", case_id) for case_id in case_ids):
        errors.append("case_ids entries must use canonical TC-nnn IDs")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("handoff", type=Path)
    parser.add_argument("--context-bundle", required=True, type=Path)
    parser.add_argument("--test-document", required=True, type=Path)
    parser.add_argument("--test-manifest", required=True, type=Path)
    args = parser.parse_args()
    try:
        data = json.loads(args.handoff.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    errors = validate(data)
    for artifact, key in (
        (args.context_bundle, "context_bundle"),
        (args.test_document, "test_document"),
        (args.test_manifest, "test_manifest"),
    ):
        if artifact is not None and digest(artifact) != data.get(key, {}).get("sha256"):
            errors.append(f"{key} SHA-256 does not match artifact bytes")
    if args.test_document is not None and args.test_manifest is not None:
        try:
            document_text = args.test_document.read_text(encoding="utf-8")
            manifest_data = json.loads(args.test_manifest.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            errors.append(f"cannot read artifact case sets: {exc}")
        else:
            errors.extend(
                validate_artifact_case_binding(data, document_text, manifest_data)
            )
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("Test run handoff is valid")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
