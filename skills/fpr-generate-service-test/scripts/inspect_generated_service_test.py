#!/usr/bin/env python3
"""Repository-neutral static checks for generated Karate service tests."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re


READ = re.compile(r"read\(\s*['\"]([^'\"]+)['\"]\s*\)")
RAW_ARRAY_REFERENCE = re.compile(r"=\s*\[\s*[A-Za-z_$][A-Za-z0-9_$]*\s*\]\s*$")


def inspect_feature(
    text: str,
    feature_path: Path,
    classpath_root: Path,
    required_header_path_patterns: tuple[str, ...] = (),
) -> list[str]:
    findings: set[str] = set()
    header_sensitive_paths = tuple(
        re.compile(pattern) for pattern in required_header_path_patterns
    )
    called_helper_since_headers = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if RAW_ARRAY_REFERENCE.search(line):
            findings.add("INVALID_KARATE_ARRAY")

        references = READ.findall(line)
        for reference in references:
            if reference.startswith("classpath:"):
                target = classpath_root / reference.removeprefix("classpath:")
            else:
                target = feature_path.parent / reference
            if not target.is_file():
                findings.add("UNRESOLVED_CLASSPATH")

        if "configure headers" in line:
            called_helper_since_headers = False
        elif line.startswith("* call read("):
            called_helper_since_headers = True
        elif (
            called_helper_since_headers
            and any(pattern.search(line) for pattern in header_sensitive_paths)
        ):
            findings.add("REQUIRED_HEADER_LOST")

    return sorted(findings)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect generated Karate service-test artifacts."
    )
    parser.add_argument("feature", type=Path)
    parser.add_argument("classpath_root", type=Path)
    parser.add_argument(
        "--required-header-path-regex",
        action="append",
        default=[],
        help="Repeatable endpoint/path regex that requires headers after called helpers.",
    )
    args = parser.parse_args()
    findings = inspect_feature(
        args.feature.read_text(encoding="utf-8"),
        args.feature,
        args.classpath_root,
        tuple(args.required_header_path_regex),
    )
    print(json.dumps({"findingCodes": findings}, indent=2))
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
