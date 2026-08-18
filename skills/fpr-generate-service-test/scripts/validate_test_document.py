#!/usr/bin/env python3
"""Validate the canonical Markdown Service Test Document."""

from pathlib import Path
from datetime import datetime
import importlib.util
import json
import math
import re
import sys
from typing import Any, Dict, List, Sequence, Tuple
from urllib.parse import urlparse


TEST_DOCUMENT_SCHEMA_VERSION = "2.0"
TEST_DOCUMENT_TEMPLATE_VERSION = "service-test-document-md-v2.0"
TEST_DOCUMENT_WORKFLOW_VERSION = "0.3.0"

REQUIRED_METADATA = {
    "schema_version",
    "template_version",
    "workflow_version",
    "run_key",
    "target_repository",
    "document_id",
    "document_revision",
    "current_stage",
    "last_workflow_stage",
    "last_result",
    "context_bundle_id",
    "context_bundle_url",
    "context_bundle_hash",
    "test_intent_ids",
    "test_document_url",
    "source_freshness",
    "updated_at",
}
DEPRECATED_METADATA = {"context_intent_ids"}

VALID_STAGES = {
    "CONTEXT_READY": 0,
    "PLANNED": 1,
    "GENERATED": 2,
    "EXECUTED": 3,
    "COMPLETED": 4,
    "FAILED": 4,
}

WORKFLOW_STAGE_RESULTS = {
    "COLLECT_CONTEXT": {"CONTEXT_READY", "FAILED"},
    "DESIGN_TEST": {"TEST_PLANNED", "FAILED"},
    "GENERATE_TEST": {"TEST_GENERATED", "FAILED"},
    "EXECUTE_TEST": {"TEST_EXECUTED", "FAILED"},
    "EVALUATE": {"COMPLETED", "NEEDS_REGENERATION", "FAILED"},
}
SUCCESS_DOCUMENT_STATE = {
    "CONTEXT_READY": "CONTEXT_READY",
    "TEST_PLANNED": "PLANNED",
    "TEST_GENERATED": "GENERATED",
    "TEST_EXECUTED": "EXECUTED",
    "COMPLETED": "COMPLETED",
}
FAILURE_DOCUMENT_STATE = {
    "DESIGN_TEST": "CONTEXT_READY",
    "GENERATE_TEST": "PLANNED",
    "EXECUTE_TEST": "FAILED",
    "EVALUATE": "FAILED",
}

PENDING_SECTIONS = {
    "Test Plan": ("PLANNED", "_Pending: DESIGN_TEST._"),
    "Generated Artifacts": ("GENERATED", "_Pending: GENERATE_TEST._"),
    "Execution Results": ("EXECUTED", "_Pending: EXECUTE_TEST in Internal PR CI._"),
    "Evaluation and Gate": ("COMPLETED", "_Pending: EVALUATE._"),
}

REQUIRED_HEADINGS = [
    "## Context Reference",
    "## Test Plan",
    "## Generated Artifacts",
    "## Execution Results",
    "## Evaluation and Gate",
    "## Stage History",
]

TABLE_HEADERS = {
    "Context Reference": [
        "ContextBundle ID",
        "Link",
        "SHA-256",
        "Freshness",
        "Frozen At",
    ],
    "Test Plan": [
        "Test Case",
        "Test Intent",
        "Case Type",
        "Scenario",
        "Profile ID",
        "Phase ID",
        "Preconditions",
        "Expected Result",
        "Primary Oracle",
        "Supporting Tool",
        "Priority",
        "Target",
    ],
    "Generated Artifacts": [
        "Test Case",
        "Test Intent",
        "Repository Artifact",
        "Test Mapping",
        "Test PR",
        "Commit",
    ],
    "Execution Results": [
        "Test Case",
        "Test Intent",
        "Phase ID",
        "Result",
        "Failure Classification",
        "CI Evidence",
        "Discovery Evidence",
        "Primary Oracle Evidence",
        "Supporting Evidence",
    ],
    "Evaluation and Gate": ["Metric", "Value", "Evidence"],
    "Stage History": [
        "Revision",
        "Stage",
        "Result",
        "Completed At",
        "Evidence Hash",
    ],
}

TEST_INTENT_DEFINITION_HEADER = [
    "Test Intent",
    "Requirement ID",
    "Fault Hypothesis",
    "Evidence",
]

BEHAVIOR_RISK_MATRIX_HEADER = [
    "Behavior ID",
    "Source",
    "Source ID",
    "Business Outcome",
    "Fault Hypothesis",
    "Input Partition",
    "Risk",
    "Disposition",
    "Mapping",
    "Evidence",
]

BEHAVIOR_SOURCES = {"REQUIREMENT", "CHANGED_BRANCH", "REQUIREMENT_AND_BRANCH"}
BEHAVIOR_RISKS = {"HIGH", "MEDIUM", "LOW"}
BEHAVIOR_DISPOSITIONS = {
    "PLANNED_CASE",
    "REUSED_EXISTING_COVERAGE",
    "OUT_OF_SCOPE",
}

INTENT_DISPOSITION_LEDGER_HEADER = [
    "Intent ID",
    "Requirement IDs",
    "Risk",
    "Scope",
    "Disposition",
    "Mapping",
    "Coverage Layer",
    "Equivalence",
    "Evidence",
    "Owner",
    "Unblock Condition",
]

INTENT_DISPOSITIONS = {
    "GENERATED_CASE",
    "BLOCKED_CASE",
    "MANUAL_EVIDENCE",
    "REUSED_SERVICE_TEST",
    "WITHHELD_LOW_CONFIDENCE",
    "OUT_OF_SCOPE",
}
INTENT_RISKS = {"P0", "P1", "P2"}
INTENT_SCOPES = {"IN_SCOPE", "OUT_OF_SCOPE"}
COVERAGE_LAYERS = {"SERVICE_TEST", "COMPONENT_TEST", "UNIT_TEST", "MANUAL", "NONE"}
EQUIVALENCE_LEVELS = {"FULL", "PARTIAL", "NONE"}
INTENT_OWNERS = {"TESTGEN", "DEV", "QA", "SERVICE_OWNER"}
RISK_PRIORITY = {"P2": 0, "P1": 1, "P0": 2}
BEHAVIOR_TO_INTENT_RISK = {"HIGH": "P0", "MEDIUM": "P1", "LOW": "P2"}

TEST_SUITE_ADEQUACY_HEADER = [
    "Intent ID",
    "Business Outcome",
    "Fault Hypothesis",
    "Service Case",
    "Oracle Strength",
    "Fault Injection",
    "Verdict",
]
ORACLE_STRENGTHS = {"SPECIFIC", "RELATIONAL", "WEAK"}
ADEQUACY_ROW_VERDICTS = {"EXECUTABLE", "NEEDS_INPUT"}

TEST_KNOWLEDGE_QUERY_HEADER = [
    "Query ID",
    "Family",
    "Required For",
    "Question",
    "Status",
    "Citation",
    "Telemetry ID",
]
KNOWLEDGE_DISPOSITION_HEADER = [
    "Knowledge ID",
    "Type",
    "Test Level",
    "Query ID",
    "Disposition",
    "Derived Intents",
    "Translation",
    "Reason",
]
KNOWLEDGE_INTENT_MATRIX_HEADER = [
    "Intent ID",
    "Risk",
    "Query IDs",
    "Lookup Status",
    "Adopted Knowledge",
    "Rejection Evidence",
]
REQUIRED_KNOWLEDGE_FAMILIES = {"QA_E2E_CASE", "BUSINESS_RULE", "TEST_PATTERN"}
KNOWLEDGE_FAMILIES = REQUIRED_KNOWLEDGE_FAMILIES | {"FAILURE_HISTORY"}
KNOWLEDGE_QUERY_STATUSES = {
    "HIT",
    "NO_RELEVANT_KNOWLEDGE_FOUND",
    "UNAVAILABLE",
    "IRRELEVANT",
}
KNOWLEDGE_DISPOSITIONS = {
    "ADOPTED",
    "ADAPTED",
    "REJECTED_DUPLICATE",
    "REJECTED_IRRELEVANT",
    "REJECTED_OUTDATED",
    "REJECTED_CONFLICT",
}
KNOWLEDGE_TRANSLATIONS = {"TRANSLATED", "E2E_RISK_EVIDENCE", "NOT_APPLICABLE"}
KNOWLEDGE_LOOKUP_STATUSES = {"COMPLETE", "NEEDS_INPUT"}
EXECUTABLE_FAULT_INJECTION = re.compile(
    r"^([A-Z][A-Z0-9_]+):([A-Za-z0-9_.:/-]+)$"
)
BLOCKED_FAULT_INJECTION = re.compile(r"^BLOCKED:GAP-[0-9]+$")
VAGUE_FAULT_INJECTION_TERMS = {
    "RANDOM",
    "ANY",
    "UNBOUNDED",
    "EVERYWHERE",
    "MUTATE_ANYTHING",
}

CONFIGURATION_PROFILE_HEADER = [
    "Profile ID",
    "Setup Mode",
    "Prerequisites",
    "Setup Verification",
    "Cleanup",
    "Resource Lock",
]

EXECUTION_PHASE_HEADER = [
    "Phase ID",
    "Profile ID",
    "Test Cases",
    "Required Action",
]

EXECUTION_STATE_HEADER = [
    "Phase ID",
    "Status",
    "Owner",
    "Resume Token",
    "Completed Cases",
    "Cleanup Status",
]

ATTEMPT_HISTORY_HEADER = [
    "Attempt",
    "Commit",
    "Change",
    "CI Evidence",
    "Result",
    "Classification",
]

TARGETED_PRE_CI_HEADER = [
    "Policy",
    "Adapter",
    "Status",
    "Candidate SHA",
    "Cases",
    "Missing Conditions",
    "Reason",
    "Evidence",
]

TARGETED_PRE_CI_POLICIES = {"BEST_EFFORT", "REQUIRED", "SKIP"}
TARGETED_PRE_CI_ADAPTERS = {"AUTO", "FL_STG", "LOCAL_PROXY", "SHARED_STG"}
TARGETED_PRE_CI_STATUSES = {"PASSED", "FAILED", "NOT_RUN", "SKIPPED"}
PRE_CI_SENTINELS = {
    "",
    "NONE",
    "N/A",
    "NA",
    "UNKNOWN",
    "NOT_AVAILABLE",
    "NOT AVAILABLE",
    "TBD",
    "TODO",
    "-",
}

REVIEW_FINDING_HEADER = [
    "Finding ID",
    "Target",
    "Severity",
    "Problem",
    "Evidence",
    "Suggested Fix",
    "Status",
]

QUALITY_FINDING_HEADER = [
    "Finding ID",
    "Category",
    "Affected Target",
    "Problem",
    "Evidence",
    "Suggested Improvement",
]

WORKFLOW_TIMING_HEADER = [
    "Stage",
    "Duration Seconds",
    "Status",
    "Evidence",
]

WORKFLOW_TIMING_STAGES = [
    "COLLECT_CONTEXT",
    "DESIGN_TEST",
    "GENERATE_TEST",
    "EXECUTE_TEST",
    "EVALUATE",
]

WORKFLOW_TIMING_STATUSES = {"COMPLETED", "TERMINAL", "REUSED", "NOT_STARTED"}

CASE_TYPES = {"happy_path", "negative", "boundary", "failure_path"}
PHASE_STATUSES = {"PLANNED", "READY", "WAITING_FOR_INPUT", "RUNNING", "COMPLETED", "FAILED"}
CLEANUP_STATUSES = {"PENDING", "COMPLETED", "FAILED", "NOT_REQUIRED"}

AUTOMATED_METRICS = {
    "requirement_coverage",
    "evidence_validity",
    "test_intent_readiness",
    "intent_to_test_coverage",
    "fault_detection_rate",
    "stability_rate",
    "effective_test_pr_rate",
    "generated_code_retention",
    "trigger_to_green_pr_lead_time_seconds",
}

FAILURE_CLASSIFICATIONS = {
    "NONE",
    "PRODUCT_DEFECT",
    "TEST_DEFECT",
    "ENVIRONMENT_FAILURE",
    "UNKNOWN",
}

REVIEW_SEVERITIES = {"BLOCKING", "NON_BLOCKING"}
REVIEW_STATUSES = {"OPEN", "RESOLVED"}
QUALITY_FINDING_CATEGORIES = {
    "MISSING_CONTEXT",
    "WEAK_INTENT",
    "WRONG_ORACLE",
    "GENERATION_DEFECT",
    "ENVIRONMENT_ISSUE",
}

PLACEHOLDERS = {"", "TBD", "TODO", "N/A", "NA", "-"}


def _frontmatter(text: str) -> Dict[str, str]:
    if not text.startswith("---\n"):
        return {}
    end = text.find("\n---\n", 4)
    if end < 0:
        return {}
    values: Dict[str, str] = {}
    for line in text[4:end].splitlines():
        if ":" not in line or line.startswith((" ", "\t")):
            continue
        key, value = line.split(":", 1)
        values[key.strip()] = value.strip().strip("\"'")
    return values


def _duplicate_frontmatter_keys(text: str) -> List[str]:
    """Return repeated top-level keys from a complete frontmatter block."""

    if not text.startswith("---\n"):
        return []
    end = text.find("\n---\n", 4)
    if end < 0:
        return []
    seen = set()
    duplicates = []
    for line in text[4:end].splitlines():
        if ":" not in line or line.startswith((" ", "\t")):
            continue
        key = line.split(":", 1)[0].strip()
        if key in seen and key not in duplicates:
            duplicates.append(key)
        seen.add(key)
    return duplicates


def _section(text: str, heading: str, next_heading: str = "") -> str:
    marker = f"## {heading}"
    start = text.find(marker)
    if start < 0:
        return ""
    end = text.find(next_heading, start + len(marker)) if next_heading else -1
    return text[start : end if end >= 0 else len(text)]


def _table_cells(line: str) -> List[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_separator(cells: Sequence[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


def _table(section: str, expected_header: Sequence[str]) -> Tuple[List[str], List[List[str]]]:
    lines = section.splitlines()
    header: List[str] = []
    header_index = -1
    best_match_count = 0
    for index, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            continue
        cells = _table_cells(line)
        match_count = sum(field in cells for field in expected_header)
        if match_count > best_match_count:
            header = cells
            header_index = index
            best_match_count = match_count
        if match_count == len(expected_header):
            break
    if header_index < 0:
        return header, []
    rows = []
    saw_table_line = False
    for line in lines[header_index + 1 :]:
        if not line.lstrip().startswith("|"):
            if saw_table_line:
                break
            continue
        saw_table_line = True
        cells = _table_cells(line)
        if _is_separator(cells):
            continue
        rows.append(cells)
    return header, rows


def _table_spans(text: str, expected_header: Sequence[str]) -> List[Tuple[int, int]]:
    """Return character spans for tables whose parsed header exactly matches."""

    lines = text.splitlines(True)
    offsets: List[int] = []
    offset = 0
    for line in lines:
        offsets.append(offset)
        offset += len(line)
    spans: List[Tuple[int, int]] = []
    for index, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            continue
        if _table_cells(line) != list(expected_header):
            continue
        end_index = index + 1
        while end_index < len(lines) and lines[end_index].lstrip().startswith("|"):
            end_index += 1
        end = offsets[end_index] if end_index < len(offsets) else len(text)
        spans.append((offsets[index], end))
    return spans


def _subsection(section: str, heading: str) -> str:
    marker = f"### {heading}"
    start = section.find(marker)
    if start < 0:
        return ""
    next_heading = section.find("\n### ", start + len(marker))
    return section[start : next_heading if next_heading >= 0 else len(section)]


def _column_values(
    header: Sequence[str], rows: Sequence[Sequence[str]], field: str
) -> List[str]:
    if field not in header:
        return []
    index = header.index(field)
    return [row[index].strip() for row in rows if len(row) > index]


def _non_placeholder(value: str) -> bool:
    stripped = value.strip()
    return stripped.upper() not in PLACEHOLDERS and not re.fullmatch(r"<[^>]+>", stripped)


def _concrete_knowledge_value(value: str) -> bool:
    return _non_placeholder(value) and value.strip().upper() != "NONE"


def _concrete_pre_ci_value(value: str, prefix: str = "") -> bool:
    stripped = value.strip()
    if prefix:
        match = re.fullmatch(rf"{re.escape(prefix)}:\s*(.*)", stripped)
        if not match:
            return False
        stripped = match.group(1).strip()
    return stripped.upper() not in PRE_CI_SENTINELS


def _durable_pre_ci_evidence(value: str) -> bool:
    return _is_http_link(value) or bool(re.fullmatch(r"sha256:[0-9a-f]{64}", value))


def _generation_reliability_errors(reliability: Any) -> List[str]:
    path = Path(__file__).with_name("validate_generation_reliability.py")
    spec = importlib.util.spec_from_file_location(
        "fpr_generation_reliability_for_test_document", path
    )
    if spec is None or spec.loader is None:
        return ["Generation Reliability validator could not be loaded"]
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    validation_errors, _ = module.validate_reliability(reliability)
    return [f"Reliability: {error}" for error in validation_errors]


def _is_http_link(value: str) -> bool:
    stripped = value.strip()
    markdown_link = re.fullmatch(r"\[[^\]]+\]\((https?://[^\s]+)\)", stripped)
    target = markdown_link.group(1) if markdown_link else stripped
    parsed = urlparse(target)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc) and not any(
        character.isspace() for character in target
    )


def _validate_link_fields(
    errors: List[str],
    section_name: str,
    header: Sequence[str],
    rows: Sequence[Sequence[str]],
    fields: Sequence[str],
) -> None:
    for number, row in enumerate(rows, start=1):
        for field in fields:
            if field not in header:
                continue
            index = header.index(field)
            if len(row) > index and not _is_http_link(row[index]):
                errors.append(
                    f"{section_name} row {number} {field} must be an http(s) link"
                )


def _validate_required_table(
    errors: List[str], section_name: str, section: str
) -> Tuple[List[str], List[List[str]]]:
    expected = TABLE_HEADERS[section_name]
    header, rows = _table(section, expected)
    if not header:
        errors.append(f"{section_name} must contain its required table")
        return header, rows
    for field in expected:
        if field not in header:
            errors.append(f"{section_name} table is missing field: {field}")
    for number, row in enumerate(rows, start=1):
        for field in expected:
            if field not in header:
                continue
            index = header.index(field)
            if len(row) <= index or not _non_placeholder(row[index]):
                errors.append(f"{section_name} row {number} has an empty or placeholder field: {field}")
    return header, rows


def _validate_review_gate(
    errors: List[str], section_name: str, section: str, heading: str
) -> None:
    review_section = _subsection(section, heading)
    header, _ = _table(review_section, REVIEW_FINDING_HEADER)
    heading_count = len(
        re.findall(rf"(?m)^### {re.escape(heading)}\s*$", section)
    )
    if heading_count != 1 or not review_section or header != REVIEW_FINDING_HEADER:
        errors.append(
            f"{section_name} requires exactly one {heading} table"
        )
        return


def _validate_targeted_pre_ci_verification(
    errors: List[str], section: str, plan_cases: Sequence[str]
) -> None:
    heading = "Targeted Pre-CI Verification"
    verification_section = _subsection(section, heading)
    header, rows = _table(verification_section, TARGETED_PRE_CI_HEADER)
    heading_count = len(re.findall(rf"(?m)^### {re.escape(heading)}\s*$", section))
    if heading_count != 1 or not verification_section or header != TARGETED_PRE_CI_HEADER:
        errors.append(
            "Generated Artifacts requires exactly one "
            "Targeted Pre-CI Verification table"
        )
        return
    if len(rows) != 1:
        errors.append("Targeted Pre-CI Verification requires exactly one row")
        return

    row = rows[0]
    if len(row) != len(TARGETED_PRE_CI_HEADER):
        errors.append(
            "Targeted Pre-CI Verification row must contain exactly "
            f"{len(TARGETED_PRE_CI_HEADER)} cells"
        )
        return
    values = dict(zip(TARGETED_PRE_CI_HEADER, (cell.strip() for cell in row)))
    for field, value in values.items():
        if not _non_placeholder(value):
            errors.append(
                "Targeted Pre-CI Verification has an empty or placeholder field: "
                f"{field}"
            )

    policy = values["Policy"]
    if policy not in TARGETED_PRE_CI_POLICIES:
        errors.append(f"Targeted Pre-CI Verification has invalid Policy: {policy}")
    adapter = values["Adapter"]
    if adapter not in TARGETED_PRE_CI_ADAPTERS:
        errors.append(f"Targeted Pre-CI Verification has invalid Adapter: {adapter}")
    status = values["Status"]
    if status not in TARGETED_PRE_CI_STATUSES:
        errors.append(f"Targeted Pre-CI Verification has invalid Status: {status}")

    candidate_sha = values["Candidate SHA"]
    if adapter == "SHARED_STG" and candidate_sha != "NOT_VERIFIED":
        errors.append(
            "Targeted Pre-CI Verification SHARED_STG Candidate SHA must be NOT_VERIFIED"
        )
    elif adapter != "SHARED_STG" and not re.fullmatch(r"[0-9a-f]{40}", candidate_sha):
        errors.append(
            "Targeted Pre-CI Verification Candidate SHA must be a full "
            "lowercase 40-hex commit"
        )

    cases = [case.strip() for case in values["Cases"].split(",") if case.strip()]
    if values["Cases"] != ", ".join(cases) or not cases:
        errors.append(
            "Targeted Pre-CI Verification Cases must use canonical syntax: "
            "TC-001, TC-002"
        )
    for case_id in cases:
        if not re.fullmatch(r"TC-[0-9]{3}", case_id):
            errors.append(
                f"Targeted Pre-CI Verification has invalid Test Case: {case_id}"
            )
        elif case_id not in plan_cases:
            errors.append(
                "Targeted Pre-CI Verification references unknown Test Case: "
                f"{case_id}"
            )

    missing_conditions = values["Missing Conditions"]
    if status in {"NOT_RUN", "SKIPPED"} and not _concrete_pre_ci_value(
        missing_conditions
    ):
        errors.append(
            f"Targeted Pre-CI Verification {status} requires concrete Missing Conditions"
        )
    reason = values["Reason"]
    if status == "NOT_RUN" and not _concrete_pre_ci_value(reason):
        errors.append(
            "Targeted Pre-CI Verification NOT_RUN requires concrete Reason"
        )
    if status == "SKIPPED" and not _concrete_pre_ci_value(reason, "SUPERVISOR"):
        errors.append(
            "Targeted Pre-CI Verification SKIPPED requires a Supervisor reason"
        )
    if policy == "SKIP" and status != "SKIPPED":
        errors.append("Targeted Pre-CI Verification SKIP policy requires SKIPPED status")
    evidence = values["Evidence"]
    if status == "PASSED" and _concrete_pre_ci_value(evidence) and not _durable_pre_ci_evidence(evidence):
        errors.append(
            "Targeted Pre-CI Verification PASSED Evidence must be durable https or sha256"
        )
    if status == "SKIPPED" and not _concrete_pre_ci_value(evidence, "SUPERVISOR"):
        errors.append(
            "Targeted Pre-CI Verification SKIPPED requires concrete Supervisor Evidence"
        )
    elif status != "SKIPPED" and not _concrete_pre_ci_value(evidence):
        errors.append(
            f"Targeted Pre-CI Verification {status} requires concrete Evidence"
        )

    if policy == "REQUIRED" and status in {"NOT_RUN", "SKIPPED"}:
        review_section = _subsection(section, "GENERATE_TEST Review Gate")
        review_header, review_rows = _table(review_section, REVIEW_FINDING_HEADER)
        has_blocking_pre_ci_finding = review_header == REVIEW_FINDING_HEADER and any(
            len(row) == len(REVIEW_FINDING_HEADER)
            and row[REVIEW_FINDING_HEADER.index("Target")]
            == "Targeted Pre-CI Verification"
            and row[REVIEW_FINDING_HEADER.index("Severity")] == "BLOCKING"
            and row[REVIEW_FINDING_HEADER.index("Status")] == "OPEN"
            for row in review_rows
        )
        if not has_blocking_pre_ci_finding:
            errors.append(
                f"Targeted Pre-CI Verification REQUIRED + {status} requires an "
                "OPEN BLOCKING Generate review finding"
            )


def _validate_pre_ci_reliability_consistency(
    errors: List[str], section: str, reliability: Any
) -> None:
    if not isinstance(reliability, dict):
        return

    verification_section = _subsection(section, "Targeted Pre-CI Verification")
    header, rows = _table(verification_section, TARGETED_PRE_CI_HEADER)
    if header != TARGETED_PRE_CI_HEADER or len(rows) != 1:
        return
    row = rows[0]
    if len(row) != len(TARGETED_PRE_CI_HEADER):
        return
    values = dict(zip(TARGETED_PRE_CI_HEADER, (cell.strip() for cell in row)))
    verification_level = reliability.get("verificationLevel")
    status = values["Status"]
    policy = values["Policy"]
    adapter = values["Adapter"]
    if verification_level == "TARGETED_RUNTIME_PASS" and status != "PASSED":
        errors.append(
            "Reliability TARGETED_RUNTIME_PASS requires Targeted Pre-CI Status PASSED"
        )
    if status in {"NOT_RUN", "SKIPPED"} and verification_level != "STATIC_ONLY":
        errors.append(
            f"{policy} + {status} requires Reliability verificationLevel STATIC_ONLY"
        )
    if adapter == "SHARED_STG" and verification_level == "TARGETED_RUNTIME_PASS":
        errors.append(
            "SHARED_STG cannot support Reliability verificationLevel TARGETED_RUNTIME_PASS"
        )
    target_commit = reliability.get("targetCommit")
    if (
        isinstance(target_commit, str)
        and re.fullmatch(r"[0-9a-f]{40}", target_commit)
        and adapter != "SHARED_STG"
        and values["Candidate SHA"] != target_commit
    ):
        errors.append(
            "Targeted Pre-CI Candidate SHA must match Reliability targetCommit"
        )


def _validate_behavior_and_risk_matrix(
    errors: List[str], section: str, plan_cases: Sequence[str]
) -> None:
    heading = "Behavior and Risk Matrix"
    matrix_section = _subsection(section, heading)
    header, rows = _table(matrix_section, BEHAVIOR_RISK_MATRIX_HEADER)
    heading_count = len(re.findall(rf"(?m)^### {re.escape(heading)}\s*$", section))
    if (
        heading_count != 1
        or not matrix_section
        or header != BEHAVIOR_RISK_MATRIX_HEADER
        or not rows
    ):
        errors.append("Test Plan requires exactly one Behavior and Risk Matrix table")
        return

    behavior_ids: List[str] = []
    mapped_cases: List[str] = []
    for row in rows:
        if len(row) != len(BEHAVIOR_RISK_MATRIX_HEADER):
            errors.append(
                "Behavior and Risk Matrix row must contain exactly "
                f"{len(BEHAVIOR_RISK_MATRIX_HEADER)} cells"
            )
            continue
        values = dict(
            zip(BEHAVIOR_RISK_MATRIX_HEADER, (cell.strip() for cell in row))
        )
        behavior_id = values["Behavior ID"]
        behavior_ids.append(behavior_id)
        if not re.fullmatch(r"BH-[0-9]{3}", behavior_id):
            errors.append(
                f"Invalid Behavior and Risk Matrix ID: {behavior_id or '<empty>'}"
            )
        for field, value in values.items():
            if not _non_placeholder(value):
                errors.append(
                    f"Behavior and Risk Matrix {behavior_id} has an empty or "
                    f"placeholder field: {field}"
                )

        source = values["Source"]
        if source not in BEHAVIOR_SOURCES:
            errors.append(
                f"Behavior and Risk Matrix {behavior_id} has invalid Source: {source}"
            )
        risk = values["Risk"]
        if risk not in BEHAVIOR_RISKS:
            errors.append(
                f"Behavior and Risk Matrix {behavior_id} has invalid Risk: {risk}"
            )
        disposition = values["Disposition"]
        if disposition not in BEHAVIOR_DISPOSITIONS:
            errors.append(
                f"Behavior and Risk Matrix {behavior_id} has invalid Disposition: "
                f"{disposition}"
            )
        elif disposition == "PLANNED_CASE":
            cases = [
                case.strip()
                for case in values["Mapping"].split(",")
                if case.strip()
            ]
            if values["Mapping"] != ", ".join(cases) or not cases:
                errors.append(
                    f"Behavior and Risk Matrix {behavior_id} Mapping must use "
                    "canonical syntax: TC-001, TC-002"
                )
            for case_id in cases:
                if case_id not in plan_cases:
                    errors.append(
                        f"Behavior and Risk Matrix {behavior_id} references unknown "
                        f"Test Case: {case_id}"
                    )
                else:
                    mapped_cases.append(case_id)
        if not _is_http_link(values["Evidence"]):
            errors.append(
                f"Behavior and Risk Matrix {behavior_id} Evidence must be an http(s) link"
            )

    for behavior_id in sorted(set(behavior_ids)):
        if behavior_ids.count(behavior_id) > 1:
            errors.append(f"Duplicate Behavior and Risk Matrix ID: {behavior_id}")
    for case_id in sorted(set(plan_cases) - set(mapped_cases)):
        errors.append(
            f"Behavior and Risk Matrix is missing planned Test Case: {case_id}"
        )


def _validate_review_finding_rows(
    errors: List[str], heading: str, rows: Sequence[Sequence[str]], id_prefix: str
) -> None:
    finding_ids = [row[0] for row in rows if row]
    for number, row in enumerate(rows, start=1):
        if len(row) != len(REVIEW_FINDING_HEADER):
            errors.append(
                f"{heading} row {number} must contain exactly "
                f"{len(REVIEW_FINDING_HEADER)} cells"
            )
            continue
        finding_id = row[REVIEW_FINDING_HEADER.index("Finding ID")]
        severity = row[REVIEW_FINDING_HEADER.index("Severity")]
        status = row[REVIEW_FINDING_HEADER.index("Status")]
        for index, field in enumerate(REVIEW_FINDING_HEADER):
            if not _non_placeholder(row[index]):
                errors.append(
                    f"Review Gate finding {finding_id or number} has an empty or placeholder field: {field}"
                )
        if not re.fullmatch(rf"{re.escape(id_prefix)}-\d+", finding_id):
            errors.append(f"Invalid Review Gate Finding ID: {finding_id or '<empty>'}")
        if finding_ids.count(finding_id) > 1:
            errors.append(f"Duplicate Review Gate Finding ID: {finding_id}")
        if severity not in REVIEW_SEVERITIES:
            errors.append(
                f"Review Gate finding {finding_id} has invalid Severity: {severity}"
            )
        if status not in REVIEW_STATUSES:
            errors.append(
                f"Review Gate finding {finding_id} has invalid Status: {status}"
            )
        if severity == "BLOCKING" and status != "RESOLVED":
            errors.append(
                f"{heading} has unresolved BLOCKING finding: {finding_id}"
            )


def _heading_subsection_at(text: str, start: int) -> str:
    heading_end = text.find("\n", start)
    search_start = heading_end + 1 if heading_end >= 0 else len(text)
    next_heading = re.search(r"(?m)^#{2,3} [^\r\n]+\s*$", text[search_start:])
    end = search_start + next_heading.start() if next_heading else len(text)
    return text[start:end]


def _validate_quality_findings(errors: List[str], section: str) -> None:
    findings_section = _subsection(section, "Quality Findings")
    header, rows = _table(findings_section, QUALITY_FINDING_HEADER)
    heading_count = len(re.findall(r"(?m)^### Quality Findings\s*$", section))
    if heading_count != 1 or not findings_section or header != QUALITY_FINDING_HEADER:
        errors.append(
            "Evaluation and Gate requires exactly one Quality Findings table"
        )
        return
    finding_ids = _column_values(header, rows, "Finding ID")
    for number, row in enumerate(rows, start=1):
        if len(row) != len(QUALITY_FINDING_HEADER):
            errors.append(
                f"Quality Findings row {number} must contain exactly "
                f"{len(QUALITY_FINDING_HEADER)} cells"
            )
            continue
        finding_id = row[header.index("Finding ID")]
        category = row[header.index("Category")]
        for field in QUALITY_FINDING_HEADER:
            if not _non_placeholder(row[header.index(field)]):
                errors.append(
                    f"Quality Finding {finding_id or number} has an empty or placeholder field: {field}"
                )
        if not re.fullmatch(r"QF-\d+", finding_id):
            errors.append(f"Invalid Quality Finding ID: {finding_id or '<empty>'}")
        if finding_ids.count(finding_id) > 1:
            errors.append(f"Duplicate Quality Finding ID: {finding_id}")
        if category not in QUALITY_FINDING_CATEGORIES:
            errors.append(
                f"Quality Finding {finding_id} has invalid Category: {category}"
            )


def _validate_workflow_timing(
    errors: List[str], text: str, evaluation_start: int, evaluation_end: int,
    last_workflow_stage: str,
) -> None:
    """Validate the terminal workflow timing summary and its owned location."""

    heading_positions = [
        match.start()
        for match in re.finditer(r"(?m)^### Workflow Timing\s*$", text)
    ]
    table_spans = _table_spans(text, WORKFLOW_TIMING_HEADER)

    def inside_evaluation(position: int) -> bool:
        return evaluation_start >= 0 and evaluation_start < position < evaluation_end

    structurally_valid = (
        len(heading_positions) == 1
        and len(table_spans) == 1
        and inside_evaluation(heading_positions[0])
        and inside_evaluation(table_spans[0][0])
    )
    if structurally_valid:
        subsection = _heading_subsection_at(text, heading_positions[0])
        subsection_end = heading_positions[0] + len(subsection)
        structurally_valid = (
            heading_positions[0] < table_spans[0][0] < subsection_end
        )
    if not structurally_valid:
        errors.append(
            "Evaluation and Gate requires exactly one Workflow Timing table"
        )

    if len(table_spans) != 1:
        return

    table_start, table_end = table_spans[0]
    header, rows = _table(text[table_start:table_end], WORKFLOW_TIMING_HEADER)
    if header != WORKFLOW_TIMING_HEADER:
        errors.append(
            "Workflow Timing table header must be exactly: "
            + " | ".join(WORKFLOW_TIMING_HEADER)
        )
        return

    if len(rows) != len(WORKFLOW_TIMING_STAGES):
        errors.append("Workflow Timing must contain exactly five stage rows")

    stages = _column_values(header, rows, "Stage")
    if stages != WORKFLOW_TIMING_STAGES:
        errors.append(
            "Workflow Timing stages must be the five ordered workflow stages"
        )

    terminal_seen = False
    terminal_stage_index = (
        WORKFLOW_TIMING_STAGES.index(last_workflow_stage)
        if last_workflow_stage in WORKFLOW_TIMING_STAGES
        else None
    )
    for number, row in enumerate(rows, start=1):
        if len(row) != len(WORKFLOW_TIMING_HEADER):
            errors.append(
                f"Workflow Timing row {number} must contain exactly "
                f"{len(WORKFLOW_TIMING_HEADER)} cells"
            )
            continue

        raw_duration = row[WORKFLOW_TIMING_HEADER.index("Duration Seconds")]
        try:
            duration = float(raw_duration)
        except ValueError:
            duration = -1.0
        if not math.isfinite(duration) or duration < 0:
            errors.append(
                f"Workflow Timing row {number} Duration Seconds must be a finite non-negative number"
            )
        status = row[WORKFLOW_TIMING_HEADER.index("Status")]
        if status not in WORKFLOW_TIMING_STATUSES:
            errors.append(f"Workflow Timing has invalid Status: {status}")
        elif status in {"REUSED", "NOT_STARTED"}:
            if duration != 0:
                errors.append(
                    f"Workflow Timing {stages[number - 1]} {status} requires duration 0"
                )
        if terminal_seen and status != "NOT_STARTED":
            errors.append(
                "Workflow Timing stages after TERMINAL must be NOT_STARTED"
            )
        if status == "TERMINAL":
            terminal_seen = True

        row_index = number - 1
        if terminal_stage_index is not None:
            stage_name = row[WORKFLOW_TIMING_HEADER.index("Stage")]
            if row_index < terminal_stage_index and status not in {"COMPLETED", "REUSED"}:
                errors.append(
                    f"Workflow Timing {stage_name} before terminal stage must be COMPLETED or REUSED"
                )
            if row_index == terminal_stage_index and status != "TERMINAL":
                errors.append(
                    f"Workflow Timing {stage_name} terminal stage must use TERMINAL status"
                )
            if row_index > terminal_stage_index and status != "NOT_STARTED":
                errors.append(
                    f"Workflow Timing {stage_name} after terminal stage must be NOT_STARTED"
                )

        evidence = row[WORKFLOW_TIMING_HEADER.index("Evidence")]
        if not _is_http_link(evidence):
            errors.append(
                f"Workflow Timing row {number} Evidence must be a complete HTTP(S) link"
            )


def _intent_ids(header: Sequence[str], rows: Sequence[Sequence[str]]) -> List[str]:
    if "Test Intent" not in header:
        return []
    index = header.index("Test Intent")
    return [row[index].strip() for row in rows if len(row) > index]


def _validate_timestamp(errors: List[str], field: str, value: str) -> None:
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        errors.append(f"{field} must be an ISO-8601 timestamp")


def _is_timestamp(value: str) -> bool:
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _canonical_ids(value: str, prefix: str) -> List[str]:
    pattern = rf"{re.escape(prefix)}-[0-9]{{3}}"
    if not re.fullmatch(rf"{pattern}(, {pattern})*", value):
        return []
    return value.split(", ")


def _is_bounded_executable_fault_injection(value: str) -> bool:
    match = EXECUTABLE_FAULT_INJECTION.fullmatch(value)
    if not match:
        return False
    operation, target = match.groups()
    if operation.upper() in VAGUE_FAULT_INJECTION_TERMS:
        return False
    if not re.search(r"[A-Za-z0-9]", target):
        return False
    target_upper = target.upper()
    return not any(
        re.search(
            rf"(?:^|[_.:/-]){re.escape(term)}(?:$|[_.:/-])", target_upper
        )
        for term in VAGUE_FAULT_INJECTION_TERMS
    )


def _intent_disposition_table(
    plan_section: str,
) -> Tuple[List[str], List[List[str]]]:
    ledger_section = _subsection(plan_section, "Intent Disposition Ledger")
    return _table(ledger_section, INTENT_DISPOSITION_LEDGER_HEADER)


def _ledger_values(rows: Sequence[Sequence[str]]) -> List[Dict[str, str]]:
    return [
        dict(zip(INTENT_DISPOSITION_LEDGER_HEADER, (cell.strip() for cell in row)))
        for row in rows
        if len(row) == len(INTENT_DISPOSITION_LEDGER_HEADER)
    ]


def _exact_subsection_table(
    errors: List[str],
    plan_section: str,
    heading: str,
    expected_header: Sequence[str],
    require_rows: bool = True,
) -> Tuple[List[str], List[List[str]]]:
    heading_count = len(
        re.findall(rf"(?m)^### {re.escape(heading)}\s*$", plan_section)
    )
    subsection = _subsection(plan_section, heading)
    header, rows = _table(subsection, expected_header)
    if (
        heading_count != 1
        or len(_table_spans(subsection, expected_header)) != 1
        or header != list(expected_header)
        or (require_rows and not rows)
    ):
        errors.append(
            f"Test Plan requires exactly one {heading} table with the canonical header"
        )
    return header, rows


def validate_test_knowledge(text: str) -> List[str]:
    """Validate bounded knowledge retrieval and its Service Test translation."""

    errors: List[str] = []
    plan_section = _section(text, "Test Plan", "## Generated Artifacts")
    if not plan_section:
        plan_section = text

    query_header, query_rows = _exact_subsection_table(
        errors,
        plan_section,
        "Test Knowledge Queries",
        TEST_KNOWLEDGE_QUERY_HEADER,
    )
    disposition_header, disposition_rows = _exact_subsection_table(
        errors,
        plan_section,
        "Knowledge Disposition Ledger",
        KNOWLEDGE_DISPOSITION_HEADER,
        require_rows=False,
    )
    matrix_header, matrix_rows = _exact_subsection_table(
        errors,
        plan_section,
        "Knowledge Intent Matrix",
        KNOWLEDGE_INTENT_MATRIX_HEADER,
    )
    if query_header != TEST_KNOWLEDGE_QUERY_HEADER:
        query_rows = []
    if disposition_header != KNOWLEDGE_DISPOSITION_HEADER:
        disposition_rows = []
    if matrix_header != KNOWLEDGE_INTENT_MATRIX_HEADER:
        matrix_rows = []

    queries: Dict[str, Dict[str, str]] = {}
    queries_by_intent: Dict[str, List[Dict[str, str]]] = {}
    for number, row in enumerate(query_rows, start=1):
        if len(row) != len(TEST_KNOWLEDGE_QUERY_HEADER):
            errors.append(
                f"Test Knowledge Queries row {number} must contain exactly "
                f"{len(TEST_KNOWLEDGE_QUERY_HEADER)} cells"
            )
            continue
        values = dict(zip(TEST_KNOWLEDGE_QUERY_HEADER, map(str.strip, row)))
        query_id = values["Query ID"]
        if not re.fullmatch(r"KQ-[0-9]{3}", query_id):
            errors.append(f"Invalid knowledge Query ID: {query_id or '<empty>'}")
        elif query_id in queries:
            errors.append(f"Duplicate knowledge Query ID: {query_id}")
        queries[query_id] = values
        family = values["Family"]
        status = values["Status"]
        if family not in KNOWLEDGE_FAMILIES:
            errors.append(f"Knowledge query {query_id} has invalid Family: {family}")
        if status not in KNOWLEDGE_QUERY_STATUSES:
            errors.append(f"Knowledge query {query_id} has invalid Status: {status}")
        intents = _canonical_ids(values["Required For"], "TI")
        if not intents:
            errors.append(
                f"Knowledge query {query_id} Required For must use canonical Intent IDs"
            )
        for intent_id in intents:
            queries_by_intent.setdefault(intent_id, []).append(values)
        if not _non_placeholder(values["Question"]):
            errors.append(f"Knowledge query {query_id} requires a focused question")
        if status == "HIT":
            if not _is_http_link(values["Citation"]):
                errors.append(f"HIT query {query_id} requires a concrete citation")
            if not _concrete_knowledge_value(values["Telemetry ID"]):
                errors.append(f"HIT query {query_id} requires a telemetry ID")
        elif not _concrete_knowledge_value(values["Telemetry ID"]):
            errors.append(f"Knowledge query {query_id} requires a telemetry ID")

    ledger_rows: Dict[str, Dict[str, str]] = {}
    dispositions_by_query: Dict[str, List[Dict[str, str]]] = {}
    for number, row in enumerate(disposition_rows, start=1):
        if len(row) != len(KNOWLEDGE_DISPOSITION_HEADER):
            errors.append(
                f"Knowledge Disposition Ledger row {number} must contain exactly "
                f"{len(KNOWLEDGE_DISPOSITION_HEADER)} cells"
            )
            continue
        values = dict(zip(KNOWLEDGE_DISPOSITION_HEADER, map(str.strip, row)))
        knowledge_id = values["Knowledge ID"]
        if not re.fullmatch(r"KN-[0-9]{3}", knowledge_id):
            errors.append(f"Invalid Knowledge ID: {knowledge_id or '<empty>'}")
        elif knowledge_id in ledger_rows:
            errors.append(f"Duplicate Knowledge ID: {knowledge_id}")
        ledger_rows[knowledge_id] = values
        query_id = values["Query ID"]
        dispositions_by_query.setdefault(query_id, []).append(values)
        if query_id not in queries:
            errors.append(f"Knowledge {knowledge_id} references unknown query: {query_id}")
        elif values["Type"] != queries[query_id]["Family"]:
            errors.append(
                f"Knowledge {knowledge_id} Type must match query {query_id} Family"
            )
        disposition = values["Disposition"]
        if disposition not in KNOWLEDGE_DISPOSITIONS:
            errors.append(
                f"Knowledge {knowledge_id} has invalid Disposition: {disposition}"
            )
        if values["Translation"] not in KNOWLEDGE_TRANSLATIONS:
            errors.append(
                f"Knowledge {knowledge_id} has invalid Translation: {values['Translation']}"
            )
        derived_intents = _canonical_ids(values["Derived Intents"], "TI")
        if disposition in {"ADOPTED", "ADAPTED"}:
            if not derived_intents:
                errors.append(
                    f"Retained knowledge {knowledge_id} must derive at least one Intent"
                )
        elif disposition.startswith("REJECTED_"):
            if derived_intents:
                errors.append(f"Rejected knowledge {knowledge_id} must not derive an Intent")
            if not _concrete_knowledge_value(values["Reason"]):
                errors.append(f"Rejected knowledge {knowledge_id} requires a concrete reason")
        if values["Type"] == "QA_E2E_CASE":
            if values["Test Level"] != "E2E":
                errors.append(
                    f"QA E2E knowledge {knowledge_id} must retain Test Level E2E"
                )

    for query_id, query in queries.items():
        if query["Status"] == "HIT" and not dispositions_by_query.get(query_id):
            errors.append(f"HIT query {query_id} has no knowledge disposition")

    matrix: Dict[str, Dict[str, str]] = {}
    for number, row in enumerate(matrix_rows, start=1):
        if len(row) != len(KNOWLEDGE_INTENT_MATRIX_HEADER):
            errors.append(
                f"Knowledge Intent Matrix row {number} must contain exactly "
                f"{len(KNOWLEDGE_INTENT_MATRIX_HEADER)} cells"
            )
            continue
        values = dict(zip(KNOWLEDGE_INTENT_MATRIX_HEADER, map(str.strip, row)))
        intent_id = values["Intent ID"]
        if not re.fullmatch(r"TI-[0-9]{3}", intent_id):
            errors.append(f"Invalid Knowledge Intent Matrix Intent ID: {intent_id}")
        elif intent_id in matrix:
            errors.append(f"Duplicate Knowledge Intent Matrix Intent: {intent_id}")
        matrix[intent_id] = values
        if values["Risk"] not in INTENT_RISKS:
            errors.append(f"Knowledge Intent Matrix {intent_id} has invalid Risk")
        if values["Lookup Status"] not in KNOWLEDGE_LOOKUP_STATUSES:
            errors.append(f"Knowledge Intent Matrix {intent_id} has invalid Lookup Status")
        for query_id in _canonical_ids(values["Query IDs"], "KQ"):
            if query_id not in queries:
                errors.append(
                    f"Knowledge Intent Matrix {intent_id} references unknown query: {query_id}"
                )
        for knowledge_id in _canonical_ids(values["Adopted Knowledge"], "KN"):
            if knowledge_id not in ledger_rows:
                errors.append(
                    f"Knowledge Intent Matrix {intent_id} references unknown knowledge: {knowledge_id}"
                )

    intent_header, intent_rows = _intent_disposition_table(plan_section)
    intent_ledger = {
        values["Intent ID"]: values
        for values in _ledger_values(intent_rows)
        if intent_header == INTENT_DISPOSITION_LEDGER_HEADER
    }
    adequacy_header, adequacy_rows = _table(
        _subsection(plan_section, "Test Suite Adequacy"), TEST_SUITE_ADEQUACY_HEADER
    )
    adequacy = {
        values["Intent ID"]: values
        for values in (
            dict(zip(TEST_SUITE_ADEQUACY_HEADER, map(str.strip, row)))
            for row in adequacy_rows
            if adequacy_header == TEST_SUITE_ADEQUACY_HEADER
            and len(row) == len(TEST_SUITE_ADEQUACY_HEADER)
        )
    }

    p0_intents = {
        intent_id
        for intent_id, values in intent_ledger.items()
        if values["Risk"] == "P0" and values["Scope"] == "IN_SCOPE"
    }
    for intent_id in sorted(p0_intents):
        intent_queries = queries_by_intent.get(intent_id, [])
        families = {query["Family"] for query in intent_queries}
        for family in sorted(REQUIRED_KNOWLEDGE_FAMILIES - families):
            errors.append(
                f"P0 Intent {intent_id} is missing required knowledge family: {family}"
            )
        for query in intent_queries:
            if (
                query["Family"] in REQUIRED_KNOWLEDGE_FAMILIES
                and query["Status"] == "UNAVAILABLE"
            ):
                errors.append(
                    f"P0 Intent {intent_id} has unavailable required knowledge query "
                    f"{query['Query ID']}"
                )
        if intent_id not in matrix:
            errors.append(f"P0 Intent {intent_id} has no Knowledge Intent Matrix row")

    for knowledge_id, values in ledger_rows.items():
        if values["Type"] != "QA_E2E_CASE" or values["Translation"] != "TRANSLATED":
            continue
        translated = False
        for intent_id in _canonical_ids(values["Derived Intents"], "TI"):
            intent = intent_ledger.get(intent_id, {})
            oracle = adequacy.get(intent_id, {}).get("Oracle Strength")
            if intent.get("Risk") in {"P0", "P1"} and oracle in {
                "SPECIFIC",
                "RELATIONAL",
            }:
                translated = True
        if not translated:
            errors.append(
                f"Translated QA E2E knowledge {knowledge_id} requires a P0/P1 Intent "
                "with SPECIFIC or RELATIONAL oracle"
            )
    return errors


def _behavior_intent_assignments(
    plan_section: str,
    ledger: Sequence[Dict[str, str]],
) -> Tuple[List[Dict[str, str]], Dict[str, List[str]]]:
    """Resolve each Behavior only through its canonical Mapping chain."""

    plan_header, plan_rows = _table(plan_section, TABLE_HEADERS["Test Plan"])
    case_to_intent: Dict[str, str] = {}
    if all(field in plan_header for field in ("Test Case", "Test Intent")):
        case_index = plan_header.index("Test Case")
        intent_index = plan_header.index("Test Intent")
        for row in plan_rows:
            if len(row) > max(case_index, intent_index):
                case_to_intent[row[case_index].strip()] = row[intent_index].strip()

    behavior_header, behavior_rows = _table(
        _subsection(plan_section, "Behavior and Risk Matrix"),
        BEHAVIOR_RISK_MATRIX_HEADER,
    )
    behaviors = [
        dict(zip(BEHAVIOR_RISK_MATRIX_HEADER, (cell.strip() for cell in row)))
        for row in behavior_rows
        if behavior_header == BEHAVIOR_RISK_MATRIX_HEADER
        and len(row) == len(BEHAVIOR_RISK_MATRIX_HEADER)
    ]
    ledger_mapping_to_intents: Dict[Tuple[str, str], List[str]] = {}
    for disposition in ledger:
        ledger_mapping_to_intents.setdefault(
            (disposition["Disposition"], disposition["Mapping"]), []
        ).append(disposition["Intent ID"])

    assignments: Dict[str, List[str]] = {}
    for behavior in behaviors:
        intent_ids: List[str] = []
        if behavior["Disposition"] == "PLANNED_CASE":
            case_ids = _canonical_ids(behavior["Mapping"], "TC")
            intent_ids = [
                case_to_intent[case_id]
                for case_id in case_ids
                if case_id in case_to_intent
            ]
        else:
            ledger_disposition = {
                "REUSED_EXISTING_COVERAGE": "REUSED_SERVICE_TEST",
                "OUT_OF_SCOPE": "OUT_OF_SCOPE",
            }.get(behavior["Disposition"], "")
            intent_ids = ledger_mapping_to_intents.get(
                (ledger_disposition, behavior["Mapping"]), []
            )
        assignments[behavior["Behavior ID"]] = sorted(set(intent_ids))
    return behaviors, assignments


def _validate_intent_disposition_ledger(
    errors: List[str],
    plan_section: str,
    declared_intents: Sequence[str],
    definition_requirements: Dict[str, str],
    plan_intents: Sequence[str],
    plan_cases: Sequence[str],
) -> List[Dict[str, str]]:
    heading = "Intent Disposition Ledger"
    heading_count = len(
        re.findall(rf"(?m)^### {re.escape(heading)}\s*$", plan_section)
    )
    header, rows = _intent_disposition_table(plan_section)
    if heading_count == 0:
        errors.append(
            "Test Document v1.2 regeneration upgrade required: missing Intent "
            "Disposition Ledger"
        )
        return []
    if heading_count != 1 or header != INTENT_DISPOSITION_LEDGER_HEADER or not rows:
        errors.append(
            "Test Plan requires exactly one Intent Disposition Ledger table with "
            "the canonical header"
        )
        return []

    ledger = _ledger_values(rows)
    intent_ids: List[str] = []
    planned_ledger_intents: List[str] = []
    mapped_plan_cases: List[str] = []
    ledger_by_intent: Dict[str, Dict[str, str]] = {}
    for number, row in enumerate(rows, start=1):
        if len(row) != len(INTENT_DISPOSITION_LEDGER_HEADER):
            errors.append(
                "Intent Disposition Ledger row "
                f"{number} must contain exactly {len(INTENT_DISPOSITION_LEDGER_HEADER)} cells"
            )
            continue
        values = dict(
            zip(INTENT_DISPOSITION_LEDGER_HEADER, (cell.strip() for cell in row))
        )
        intent_id = values["Intent ID"]
        intent_ids.append(intent_id)
        ledger_by_intent.setdefault(intent_id, values)
        for field, value in values.items():
            if not _non_placeholder(value):
                errors.append(
                    f"Intent Disposition Ledger {intent_id or number} has an empty "
                    f"or placeholder field: {field}"
                )

        if not re.fullmatch(r"TI-[0-9]{3}", intent_id):
            errors.append(
                f"Invalid Intent Disposition Ledger Intent ID: {intent_id or '<empty>'}"
            )
        requirement_ids = _canonical_ids(values["Requirement IDs"], "AC")
        if not requirement_ids:
            errors.append(
                f"Intent Disposition Ledger {intent_id} Requirement IDs must use "
                "canonical syntax: AC-001, AC-002"
            )
        elif len(requirement_ids) != len(set(requirement_ids)):
            errors.append(
                f"Intent Disposition Ledger {intent_id} Requirement IDs must be unique"
            )
        definition_requirement = definition_requirements.get(intent_id)
        if definition_requirement and definition_requirement not in requirement_ids:
            errors.append(
                f"Intent Disposition Ledger {intent_id} must include declared "
                f"Requirement ID {definition_requirement}"
            )

        risk = values["Risk"]
        scope = values["Scope"]
        disposition = values["Disposition"]
        coverage_layer = values["Coverage Layer"]
        equivalence = values["Equivalence"]
        mapping = values["Mapping"]
        unblock_condition = values["Unblock Condition"]
        if risk not in INTENT_RISKS:
            errors.append(f"Intent {intent_id} has invalid Risk: {risk}")
        if scope not in INTENT_SCOPES:
            errors.append(f"Intent {intent_id} has invalid Scope: {scope}")
        if disposition not in INTENT_DISPOSITIONS:
            errors.append(f"Intent {intent_id} has invalid Disposition: {disposition}")
        if coverage_layer not in COVERAGE_LAYERS:
            errors.append(
                f"Intent {intent_id} has invalid Coverage Layer: {coverage_layer}"
            )
        if equivalence not in EQUIVALENCE_LEVELS:
            errors.append(f"Intent {intent_id} has invalid Equivalence: {equivalence}")
        if values["Owner"] not in INTENT_OWNERS:
            errors.append(f"Intent {intent_id} has invalid Owner: {values['Owner']}")

        if disposition != "OUT_OF_SCOPE" and scope == "OUT_OF_SCOPE":
            errors.append(
                f"Intent {intent_id} may use OUT_OF_SCOPE Scope only with OUT_OF_SCOPE disposition"
            )
        if disposition == "OUT_OF_SCOPE" and scope != "OUT_OF_SCOPE":
            errors.append(f"OUT_OF_SCOPE Intent {intent_id} requires OUT_OF_SCOPE Scope")

        if disposition in {"GENERATED_CASE", "BLOCKED_CASE"}:
            planned_ledger_intents.append(intent_id)
            case_ids = _canonical_ids(mapping, "TC")
            if not case_ids:
                errors.append(
                    f"{disposition} Intent {intent_id} Mapping must use canonical "
                    "Test Case IDs"
                )
            else:
                mapped_plan_cases.extend(case_ids)
                for case_id in case_ids:
                    if case_id not in plan_cases:
                        errors.append(
                            f"Intent Disposition Ledger {intent_id} references unknown "
                            f"Test Case: {case_id}"
                        )

        if disposition == "GENERATED_CASE":
            if (coverage_layer, equivalence) != ("SERVICE_TEST", "FULL"):
                errors.append(
                    f"GENERATED_CASE Intent {intent_id} requires SERVICE_TEST + FULL"
                )
            if unblock_condition != "NONE":
                errors.append(
                    f"GENERATED_CASE Intent {intent_id} requires Unblock Condition NONE"
                )
        elif disposition == "BLOCKED_CASE":
            if (coverage_layer, equivalence) != ("NONE", "NONE"):
                errors.append(f"BLOCKED_CASE Intent {intent_id} requires NONE + NONE")
            if unblock_condition == "NONE":
                errors.append(
                    f"BLOCKED_CASE Intent {intent_id} requires a concrete Unblock Condition"
                )
        elif disposition == "MANUAL_EVIDENCE":
            if (coverage_layer, equivalence) != ("MANUAL", "FULL"):
                errors.append(
                    f"MANUAL_EVIDENCE Intent {intent_id} requires MANUAL + FULL"
                )
            if unblock_condition == "NONE":
                errors.append(
                    f"MANUAL_EVIDENCE Intent {intent_id} requires a concrete evidence condition"
                )
        elif disposition == "REUSED_SERVICE_TEST":
            if (coverage_layer, equivalence) != ("SERVICE_TEST", "FULL"):
                errors.append("REUSED_SERVICE_TEST requires SERVICE_TEST + FULL")
            if (
                mapping.startswith(("/", "http://", "https://"))
                or not re.search(r"\.feature(?:#|::).+", mapping, re.IGNORECASE)
            ):
                errors.append(
                    f"REUSED_SERVICE_TEST Intent {intent_id} requires a repository-relative "
                    "feature path and stable Scenario identity"
                )
            if not re.search(
                r"[0-9a-f]{40}", f"{mapping} {values['Evidence']}"
            ):
                errors.append(
                    f"REUSED_SERVICE_TEST Intent {intent_id} requires a pinned commit"
                )
            if unblock_condition != "NONE":
                errors.append(
                    f"REUSED_SERVICE_TEST Intent {intent_id} requires Unblock Condition NONE"
                )
        elif disposition == "WITHHELD_LOW_CONFIDENCE":
            if (coverage_layer, equivalence) != ("NONE", "NONE"):
                errors.append(
                    f"WITHHELD_LOW_CONFIDENCE Intent {intent_id} requires NONE + NONE"
                )
            if not re.fullmatch(r"GAP-[0-9]{3}", mapping):
                errors.append(
                    f"WITHHELD_LOW_CONFIDENCE Intent {intent_id} Mapping must be GAP-nnn"
                )
            if unblock_condition == "NONE":
                errors.append(
                    f"WITHHELD_LOW_CONFIDENCE Intent {intent_id} requires a concrete Unblock Condition"
                )
            if risk == "P0" and scope == "IN_SCOPE":
                errors.append(f"P0 in-scope Intent {intent_id} cannot be withheld")
        elif disposition == "OUT_OF_SCOPE":
            if (coverage_layer, equivalence) != ("NONE", "NONE"):
                errors.append(f"OUT_OF_SCOPE Intent {intent_id} requires NONE + NONE")
            if not re.fullmatch(r"GAP-[0-9]{3}", mapping):
                errors.append(f"OUT_OF_SCOPE Intent {intent_id} Mapping must be GAP-nnn")
            if unblock_condition != "NONE":
                errors.append(
                    f"OUT_OF_SCOPE Intent {intent_id} requires Unblock Condition NONE"
                )

    for intent_id in sorted(set(intent_ids)):
        if intent_ids.count(intent_id) > 1:
            errors.append(f"Duplicate Intent Disposition Ledger Intent: {intent_id}")
    for intent_id in sorted(set(declared_intents) - set(intent_ids)):
        errors.append(
            f"Intent Disposition Ledger is missing declared Intent: {intent_id}"
        )
    for intent_id in sorted(set(intent_ids) - set(declared_intents)):
        errors.append(
            f"Intent Disposition Ledger references undeclared Intent: {intent_id}"
        )

    expected_plan_intents = set(planned_ledger_intents)
    for intent_id in sorted(expected_plan_intents - set(plan_intents)):
        errors.append(f"Test Plan is missing planned Intent Disposition: {intent_id}")
    for intent_id in sorted(set(plan_intents) - expected_plan_intents):
        errors.append(
            f"Test Plan includes non-planned Intent Disposition: {intent_id}"
        )
    for case_id in sorted(set(plan_cases) - set(mapped_plan_cases)):
        errors.append(f"Intent Disposition Ledger is missing planned Test Case: {case_id}")
    for case_id in sorted(set(mapped_plan_cases)):
        if mapped_plan_cases.count(case_id) > 1:
            errors.append(
                f"Intent Disposition Ledger maps Test Case more than once: {case_id}"
            )

    behaviors, assignments = _behavior_intent_assignments(plan_section, ledger)
    assigned_risks: Dict[str, List[str]] = {}
    for behavior in behaviors:
        behavior_id = behavior["Behavior ID"]
        intent_assignments = assignments.get(behavior_id, [])
        if not intent_assignments:
            errors.append(
                f"Behavior and Risk Matrix {behavior_id} has no Intent assignment"
            )
        mapped_risk = BEHAVIOR_TO_INTENT_RISK.get(behavior["Risk"])
        if mapped_risk:
            for intent_id in intent_assignments:
                assigned_risks.setdefault(intent_id, []).append(mapped_risk)
    for intent_id, required_risks in assigned_risks.items():
        disposition_row = ledger_by_intent.get(intent_id)
        if not disposition_row or disposition_row.get("Risk") not in RISK_PRIORITY:
            continue
        required = max(required_risks, key=RISK_PRIORITY.__getitem__)
        actual = disposition_row["Risk"]
        if RISK_PRIORITY[actual] < RISK_PRIORITY[required]:
            errors.append(
                f"Intent {intent_id} Risk {actual} is lower than mapped "
                f"Behavior and Risk Matrix risk {required}"
            )
    return ledger


def validate_test_suite_adequacy(text: str) -> Tuple[List[str], str]:
    """Validate P0 outcome/fault coverage without using raw Case counts."""

    errors: List[str] = []
    plan_section = _section(text, "Test Plan", "## Generated Artifacts")
    ledger_header, ledger_rows = _intent_disposition_table(plan_section)
    if ledger_header != INTENT_DISPOSITION_LEDGER_HEADER or not ledger_rows:
        return (
            [
                "Test Document v1.2 regeneration upgrade required: missing Intent "
                "Disposition Ledger"
            ],
            "INSUFFICIENT",
        )
    ledger = {
        values["Intent ID"]: values
        for values in _ledger_values(ledger_rows)
        if re.fullmatch(r"TI-[0-9]{3}", values["Intent ID"])
    }
    behaviors, assignments = _behavior_intent_assignments(
        plan_section, list(ledger.values())
    )
    required_p0_pairs: Dict[str, set[Tuple[str, str]]] = {}
    for behavior in behaviors:
        for intent_id in assignments.get(behavior["Behavior ID"], []):
            disposition = ledger.get(intent_id)
            if (
                disposition
                and disposition["Risk"] == "P0"
                and disposition["Scope"] == "IN_SCOPE"
            ):
                required_p0_pairs.setdefault(intent_id, set()).add(
                    (behavior["Business Outcome"], behavior["Fault Hypothesis"])
                )

    heading = "Test Suite Adequacy"
    adequacy_section = _subsection(plan_section, heading)
    header, rows = _table(adequacy_section, TEST_SUITE_ADEQUACY_HEADER)
    heading_count = len(
        re.findall(rf"(?m)^### {re.escape(heading)}\s*$", plan_section)
    )
    if heading_count == 0:
        return (
            [
                "Test Document v1.2 regeneration upgrade required: missing Test "
                "Suite Adequacy"
            ],
            "INSUFFICIENT",
        )
    if heading_count != 1 or header != TEST_SUITE_ADEQUACY_HEADER or not rows:
        return (
            [
                "Test Plan requires exactly one Test Suite Adequacy table with the "
                "canonical header"
            ],
            "INSUFFICIENT",
        )

    rows_by_intent: Dict[str, List[Dict[str, str]]] = {}
    outcome_fault_keys: List[Tuple[str, str, str]] = []
    for number, row in enumerate(rows, start=1):
        if len(row) != len(TEST_SUITE_ADEQUACY_HEADER):
            errors.append(
                f"Test Suite Adequacy row {number} must contain exactly "
                f"{len(TEST_SUITE_ADEQUACY_HEADER)} cells"
            )
            continue
        values = dict(zip(TEST_SUITE_ADEQUACY_HEADER, (cell.strip() for cell in row)))
        intent_id = values["Intent ID"]
        for field, value in values.items():
            if not _non_placeholder(value):
                errors.append(
                    f"Test Suite Adequacy Intent {intent_id or number} has an empty "
                    f"or placeholder field: {field}"
                )
        if intent_id not in ledger:
            errors.append(
                f"Test Suite Adequacy references unknown Intent: {intent_id or '<empty>'}"
            )
        rows_by_intent.setdefault(intent_id, []).append(values)
        key = (intent_id, values["Business Outcome"], values["Fault Hypothesis"])
        outcome_fault_keys.append(key)
        if values["Oracle Strength"] not in ORACLE_STRENGTHS:
            errors.append(
                f"Test Suite Adequacy Intent {intent_id} has invalid Oracle Strength: "
                f"{values['Oracle Strength']}"
            )
        verdict = values["Verdict"]
        if verdict not in ADEQUACY_ROW_VERDICTS:
            errors.append(
                f"Test Suite Adequacy Intent {intent_id} has invalid Verdict: "
                f"{verdict}"
            )
        elif verdict == "EXECUTABLE" and not _is_bounded_executable_fault_injection(
            values["Fault Injection"]
        ):
            errors.append(
                f"Test Suite Adequacy Intent {intent_id} requires bounded Fault Injection"
            )
        elif verdict == "NEEDS_INPUT" and not BLOCKED_FAULT_INJECTION.fullmatch(
            values["Fault Injection"]
        ):
            errors.append(
                f"Test Suite Adequacy Intent {intent_id} NEEDS_INPUT requires "
                "Fault Injection BLOCKED:GAP-<digits>"
            )

        ledger_row = ledger.get(intent_id)
        if ledger_row and verdict in ADEQUACY_ROW_VERDICTS:
            disposition = ledger_row["Disposition"]
            if verdict == "EXECUTABLE" and disposition not in {
                "GENERATED_CASE",
                "REUSED_SERVICE_TEST",
            }:
                errors.append(
                    f"Intent {intent_id} EXECUTABLE row contradicts disposition "
                    f"{disposition}"
                )
            elif verdict == "NEEDS_INPUT" and disposition != "BLOCKED_CASE":
                errors.append(
                    f"Intent {intent_id} NEEDS_INPUT row requires BLOCKED_CASE disposition"
                )

            mapping = ledger_row["Mapping"]
            if disposition in {"GENERATED_CASE", "BLOCKED_CASE"}:
                service_case_matches = values["Service Case"] in _canonical_ids(
                    mapping, "TC"
                )
            else:
                service_case_matches = values["Service Case"] == mapping
            if not service_case_matches:
                prefix = "P0 " if ledger_row["Risk"] == "P0" else ""
                errors.append(
                    f"{prefix}Intent {intent_id} Service Case must exactly match "
                    "disposition Mapping"
                )

    for key in sorted(set(outcome_fault_keys)):
        if outcome_fault_keys.count(key) > 1:
            errors.append(
                "Duplicate Test Suite Adequacy outcome/fault row: " + " / ".join(key)
            )

    p0_intents = {
        intent_id
        for intent_id, values in ledger.items()
        if values["Risk"] == "P0" and values["Scope"] == "IN_SCOPE"
    }
    for intent_id in sorted(p0_intents):
        intent_rows = rows_by_intent.get(intent_id, [])
        if not intent_rows:
            errors.append(f"P0 Intent {intent_id} has no Test Suite Adequacy row")
        actual_pairs = {
            (row["Business Outcome"], row["Fault Hypothesis"])
            for row in intent_rows
        }
        required_pairs = required_p0_pairs.get(intent_id, set())
        for business_outcome, fault_hypothesis in sorted(
            required_pairs - actual_pairs
        ):
            errors.append(
                f"P0 adequacy is missing Behavior outcome/fault for {intent_id}: "
                f"{business_outcome} / {fault_hypothesis}"
            )
        for business_outcome, fault_hypothesis in sorted(
            actual_pairs - required_pairs
        ):
            errors.append(
                f"P0 adequacy has unassigned outcome/fault for {intent_id}: "
                f"{business_outcome} / {fault_hypothesis}"
            )
        for row in intent_rows:
            if row["Oracle Strength"] not in {"SPECIFIC", "RELATIONAL"}:
                errors.append(
                    f"P0 Intent {intent_id} requires SPECIFIC or RELATIONAL oracle"
                )

    return errors, "INSUFFICIENT" if errors else "SUFFICIENT"


validate_suite_adequacy = validate_test_suite_adequacy


def validate_text(text: str, reliability: Any = None) -> List[str]:
    errors: List[str] = []
    for key in _duplicate_frontmatter_keys(text):
        errors.append(f"Duplicate frontmatter key: {key}")
    metadata = _frontmatter(text)
    if not metadata:
        errors.append("Missing or malformed frontmatter")
    else:
        for field in sorted(REQUIRED_METADATA - metadata.keys()):
            errors.append(f"Missing frontmatter field: {field}")
        required_nonempty = REQUIRED_METADATA - {"test_intent_ids"}
        for field in sorted(required_nonempty & metadata.keys()):
            if not _non_placeholder(metadata[field]):
                errors.append(f"{field} must not be empty or placeholder")
        for field in sorted(DEPRECATED_METADATA & metadata.keys()):
            errors.append(
                "Deprecated frontmatter field: context_intent_ids; migrate or rebuild "
                "with service-test-document-md-v2.0 and declare test_intent_ids "
                "during DESIGN_TEST"
            )

    if metadata.get("schema_version") != TEST_DOCUMENT_SCHEMA_VERSION:
        errors.append(f"schema_version must be {TEST_DOCUMENT_SCHEMA_VERSION}")
    if metadata.get("template_version") != TEST_DOCUMENT_TEMPLATE_VERSION:
        errors.append(
            f"template_version must be {TEST_DOCUMENT_TEMPLATE_VERSION}"
        )
    if metadata.get("workflow_version") != TEST_DOCUMENT_WORKFLOW_VERSION:
        errors.append(f"workflow_version must be {TEST_DOCUMENT_WORKFLOW_VERSION}")

    stage = metadata.get("current_stage", "")
    if stage not in VALID_STAGES:
        errors.append(
            "current_stage must be one of: " + ", ".join(sorted(VALID_STAGES))
        )
        stage_rank = -1
    else:
        stage_rank = VALID_STAGES[stage]

    last_workflow_stage = metadata.get("last_workflow_stage", "")
    last_result = metadata.get("last_result", "")
    if last_workflow_stage not in WORKFLOW_STAGE_RESULTS:
        errors.append("last_workflow_stage must be a workflow stage")
    elif last_result not in WORKFLOW_STAGE_RESULTS[last_workflow_stage]:
        errors.append(
            f"last_result {last_result!r} is not compatible with workflow stage "
            f"{last_workflow_stage!r}"
        )
    if last_result in SUCCESS_DOCUMENT_STATE and stage in VALID_STAGES:
        expected_state = SUCCESS_DOCUMENT_STATE[last_result]
        if stage != expected_state:
            errors.append(
                f"current_stage must be {expected_state} after result {last_result}"
            )
    if (
        last_result == "FAILED"
        and last_workflow_stage in {"EXECUTE_TEST", "EVALUATE"}
        and stage != "FAILED"
    ):
        errors.append(f"{last_workflow_stage}/FAILED must set current_stage to FAILED")
    if (
        last_result == "FAILED"
        and last_workflow_stage not in {"EXECUTE_TEST", "EVALUATE"}
        and stage == "FAILED"
    ):
        errors.append("Only EXECUTE_TEST/FAILED or EVALUATE/FAILED may set current_stage to FAILED")
    if last_result == "FAILED" and last_workflow_stage in FAILURE_DOCUMENT_STATE:
        expected_state = FAILURE_DOCUMENT_STATE[last_workflow_stage]
        if stage != expected_state:
            errors.append(
                f"current_stage must remain {expected_state} after "
                f"{last_workflow_stage}/FAILED"
            )
    if last_result == "FAILED" and last_workflow_stage == "COLLECT_CONTEXT":
        errors.append("Pre-context COLLECT_CONTEXT/FAILED has no Test Document revision")
    if last_result == "NEEDS_REGENERATION" and (
        last_workflow_stage != "EVALUATE" or stage != "FAILED"
    ):
        errors.append(
            "EVALUATE/NEEDS_REGENERATION must set current_stage to FAILED"
        )

    revision = metadata.get("document_revision", "")
    if revision and (not revision.isdigit() or int(revision) < 1):
        errors.append("document_revision must be a positive integer")

    bundle_hash = metadata.get("context_bundle_hash", "")
    if bundle_hash and not re.fullmatch(r"sha256:[0-9a-f]{64}", bundle_hash):
        errors.append("context_bundle_hash must use sha256:<64 lowercase hex characters>")

    target_repository = metadata.get("target_repository", "")
    if target_repository and not re.fullmatch(r"[^/\s]+/[^/\s]+", target_repository):
        errors.append("target_repository must be owner/repository")

    freshness = metadata.get("source_freshness", "")
    if freshness and freshness not in {"CURRENT", "STALE", "MIXED"}:
        errors.append("source_freshness must be CURRENT, MIXED, or STALE")

    if metadata.get("updated_at"):
        _validate_timestamp(errors, "updated_at", metadata["updated_at"])
    for field in ("context_bundle_url", "test_document_url"):
        if metadata.get(field) and not _is_http_link(metadata[field]):
            errors.append(f"{field} must be an http(s) link")

    positions = []
    for heading in REQUIRED_HEADINGS:
        position = text.find(heading)
        positions.append(position)
        if position < 0:
            errors.append(f"Missing required heading: {heading}")
        elif len(re.findall(rf"(?m)^{re.escape(heading)}\s*$", text)) != 1:
            errors.append(f"Required heading must appear exactly once: {heading}")
    existing = [position for position in positions if position >= 0]
    if existing != sorted(existing):
        errors.append("Required headings are not in the expected order")
    actual_h2 = re.findall(r"(?m)^## [^\r\n]+$", text)
    unexpected_h2 = [heading for heading in actual_h2 if heading not in REQUIRED_HEADINGS]
    if unexpected_h2:
        errors.append(
            "Test Document must contain exactly the six owned H2 sections; unexpected: "
            + ", ".join(unexpected_h2)
        )

    sections = {
        name: _section(
            text,
            name,
            REQUIRED_HEADINGS[index + 1] if index + 1 < len(REQUIRED_HEADINGS) else "",
        )
        for index, name in enumerate(heading.removeprefix("## ") for heading in REQUIRED_HEADINGS)
    }

    owned_heading_positions = {
        heading: (match.start() if match else -1)
        for heading in REQUIRED_HEADINGS
        for match in [re.search(rf"(?m)^{re.escape(heading)}\s*$", text)]
    }
    review_gate_configs = (
        (
            "DESIGN_TEST Review Gate",
            "DR",
            VALID_STAGES["PLANNED"],
            owned_heading_positions["## Test Plan"],
            owned_heading_positions["## Generated Artifacts"],
            "Test Plan",
        ),
        (
            "GENERATE_TEST Review Gate",
            "GR",
            VALID_STAGES["GENERATED"],
            owned_heading_positions["## Generated Artifacts"],
            owned_heading_positions["## Execution Results"],
            "Generated Artifacts",
        ),
    )
    review_table_spans = _table_spans(text, REVIEW_FINDING_HEADER)
    associated_review_table_starts = set()
    expected_review_table_count = 0
    for heading, id_prefix, minimum_rank, owner_start, owner_end, owner_name in review_gate_configs:
        heading_positions = [
            match.start()
            for match in re.finditer(rf"(?m)^### {re.escape(heading)}\s*$", text)
        ]
        required = stage_rank >= minimum_rank
        expected_count = 1 if required else 0
        expected_review_table_count += expected_count
        if len(heading_positions) != expected_count or any(
            not (owner_start < position < owner_end) for position in heading_positions
        ):
            errors.append(
                f"{heading} must appear exactly once and only inside {owner_name}"
                if required
                else f"{heading} must not appear before its owning stage"
            )

        all_rows: List[List[str]] = []
        for position in heading_positions:
            subsection = _heading_subsection_at(text, position)
            subsection_end = position + len(subsection)
            for table_start, table_end in review_table_spans:
                if not (position < table_start < subsection_end):
                    continue
                associated_review_table_starts.add(table_start)
                header, rows = _table(
                    text[table_start:table_end], REVIEW_FINDING_HEADER
                )
                if header == REVIEW_FINDING_HEADER:
                    all_rows.extend(rows)
        _validate_review_finding_rows(errors, heading, all_rows, id_prefix)

    if (
        len(review_table_spans) != expected_review_table_count
        or any(
            start not in associated_review_table_starts
            for start, _ in review_table_spans
        )
    ):
        errors.append(
            "Review Gate tables must occur exactly once per required gate and only under owning headings"
        )

    quality_heading_positions = [
        match.start()
        for match in re.finditer(r"(?m)^### Quality Findings\s*$", text)
    ]
    quality_table_spans = _table_spans(text, QUALITY_FINDING_HEADER)
    evaluation_heading = re.search(r"(?m)^## Evaluation and Gate\s*$", text)
    history_heading = re.search(r"(?m)^## Stage History\s*$", text)
    evaluation_start = evaluation_heading.start() if evaluation_heading else -1
    evaluation_end = history_heading.start() if history_heading else -1

    def _inside_evaluation(position: int) -> bool:
        return evaluation_start >= 0 and evaluation_start < position < evaluation_end

    has_quality_content = bool(quality_heading_positions or quality_table_spans)
    if last_workflow_stage != "EVALUATE" and has_quality_content:
        errors.append(
            "Quality Findings are EVALUATE-owned and must not appear after "
            + (last_workflow_stage or "an unknown workflow stage")
        )
    if last_workflow_stage == "EVALUATE" and (
        len(quality_heading_positions) != 1
        or not all(_inside_evaluation(position) for position in quality_heading_positions)
        or len(quality_table_spans) != 1
        or not all(_inside_evaluation(start) for start, _ in quality_table_spans)
    ):
        errors.append(
            "Quality Findings must appear exactly once and only inside "
            "Evaluation and Gate for EVALUATE"
        )

    if stage_rank >= 0:
        for section_name, (owner_stage, marker) in PENDING_SECTIONS.items():
            if stage_rank >= VALID_STAGES[owner_stage]:
                continue
            section_body = sections[section_name].split("\n", 1)
            body = section_body[1].strip() if len(section_body) == 2 else ""
            if body != marker:
                errors.append(
                    f"{section_name} must contain only pending marker `{marker}` "
                    f"before {owner_stage}"
                )

    context_header, context_rows = _validate_required_table(
        errors, "Context Reference", sections["Context Reference"]
    )
    if not context_rows:
        errors.append("Context Reference requires exactly one ContextBundle row")
    elif len(context_rows) != 1:
        errors.append("Context Reference requires exactly one ContextBundle row")
    elif context_header:
        expected_values = {
            "ContextBundle ID": metadata.get("context_bundle_id", ""),
            "Link": metadata.get("context_bundle_url", ""),
            "SHA-256": metadata.get("context_bundle_hash", ""),
            "Freshness": metadata.get("source_freshness", ""),
        }
        for field, expected in expected_values.items():
            if field not in context_header:
                continue
            index = context_header.index(field)
            actual = context_rows[0][index] if len(context_rows[0]) > index else ""
            if expected and actual != expected:
                errors.append(f"Context Reference {field} must match frontmatter")
    _validate_link_fields(
        errors, "Context Reference", context_header, context_rows, ("Link",)
    )

    raw_test_intents = metadata.get("test_intent_ids", "")
    if raw_test_intents and not re.fullmatch(
        r"TI-\d{3}(, TI-\d{3})*", raw_test_intents
    ):
        errors.append(
            "test_intent_ids must use canonical syntax: TI-001, TI-002"
        )
    test_intents = raw_test_intents.split(", ") if raw_test_intents else []
    if stage_rank >= VALID_STAGES["PLANNED"] and not test_intents:
        errors.append("PLANNED and later stages require non-empty test_intent_ids")
    if len(test_intents) != len(set(test_intents)):
        errors.append("test_intent_ids must not contain duplicate IDs")

    plan_header: List[str] = []
    plan_rows: List[List[str]] = []
    plan_cases: List[str] = []
    plan_intents: List[str] = []
    plan_case_to_intent: Dict[str, str] = {}
    plan_case_to_phase: Dict[str, str] = {}
    definition_intents: List[str] = []
    definition_requirements: Dict[str, str] = {}
    if stage_rank >= VALID_STAGES["PLANNED"]:
        intent_section = _subsection(
            sections["Test Plan"], "Test Intent Definitions"
        )
        intent_header, intent_rows = _table(
            intent_section, TEST_INTENT_DEFINITION_HEADER
        )
        intent_heading_count = len(
            re.findall(
                r"(?m)^### Test Intent Definitions\s*$", sections["Test Plan"]
            )
        )
        if (
            intent_heading_count != 1
            or intent_header != TEST_INTENT_DEFINITION_HEADER
            or not intent_rows
        ):
            errors.append(
                "Test Plan requires exactly one Test Intent Definitions table"
            )
        else:
            definition_intents = _column_values(
                intent_header, intent_rows, "Test Intent"
            )
            for row in intent_rows:
                intent = (
                    row[intent_header.index("Test Intent")]
                    if len(row) > intent_header.index("Test Intent")
                    else "<unknown>"
                )
                for field in TEST_INTENT_DEFINITION_HEADER:
                    index = intent_header.index(field)
                    if len(row) <= index or not _non_placeholder(row[index]):
                        errors.append(
                            f"Test Intent Definitions row {intent} has an empty or "
                            f"placeholder field: {field}"
                        )
                if not re.fullmatch(r"TI-\d{3}", intent):
                    errors.append(f"Invalid Test Intent Definition ID: {intent}")
                requirement = (
                    row[intent_header.index("Requirement ID")]
                    if len(row) > intent_header.index("Requirement ID")
                    else ""
                )
                definition_requirements.setdefault(intent, requirement)
                if not re.fullmatch(r"AC-\d{3}", requirement):
                    errors.append(
                        f"Invalid Test Intent Requirement ID: {requirement or '<empty>'}"
                    )
            for intent in sorted(set(definition_intents)):
                if definition_intents.count(intent) > 1:
                    errors.append(f"Duplicate Test Intent Definition: {intent}")
            for intent in sorted(set(test_intents) - set(definition_intents)):
                errors.append(
                    f"Test Intent Definitions is missing Test Intent: {intent}"
                )
            for intent in sorted(set(definition_intents) - set(test_intents)):
                errors.append(
                    f"Test Intent Definitions declares unknown Test Intent: {intent}"
                )

        plan_header, plan_rows = _validate_required_table(
            errors, "Test Plan", sections["Test Plan"]
        )
        if not plan_rows:
            errors.append("PLANNED and later stages require at least one Test Plan row")
        plan_cases = _column_values(plan_header, plan_rows, "Test Case")
        plan_intents = _intent_ids(plan_header, plan_rows)
        case_types = _column_values(plan_header, plan_rows, "Case Type")
        plan_profiles = _column_values(plan_header, plan_rows, "Profile ID")
        plan_phases = _column_values(plan_header, plan_rows, "Phase ID")
        for case_id in plan_cases:
            if not re.fullmatch(r"TC-\d+", case_id):
                errors.append(f"Invalid Test Case ID: {case_id or '<empty>'}")
            if plan_cases.count(case_id) > 1:
                errors.append(f"Duplicate Test Case ID: {case_id}")
        for intent in plan_intents:
            if not re.fullmatch(r"TI-\d{3}", intent):
                errors.append(f"Invalid Test Intent ID in Test Plan: {intent or '<empty>'}")
        for case_type in case_types:
            if case_type not in CASE_TYPES:
                errors.append(f"Invalid Case Type: {case_type}")
        if all(field in plan_header for field in ("Test Case", "Test Intent", "Phase ID")):
            for row in plan_rows:
                if len(row) >= len(plan_header):
                    case_id = row[plan_header.index("Test Case")]
                    plan_case_to_intent[case_id] = row[plan_header.index("Test Intent")]
                    plan_case_to_phase[case_id] = row[plan_header.index("Phase ID")]

        _validate_behavior_and_risk_matrix(
            errors, sections["Test Plan"], plan_cases
        )
        disposition_ledger = _validate_intent_disposition_ledger(
            errors,
            sections["Test Plan"],
            definition_intents,
            definition_requirements,
            plan_intents,
            plan_cases,
        )
        errors.extend(validate_test_knowledge(text))
        if disposition_ledger:
            adequacy_errors, _ = validate_test_suite_adequacy(text)
            errors.extend(adequacy_errors)

        profile_section = _subsection(sections["Test Plan"], "Configuration Profiles")
        profile_header, profile_rows = _table(profile_section, CONFIGURATION_PROFILE_HEADER)
        if not profile_section or profile_header != CONFIGURATION_PROFILE_HEADER or not profile_rows:
            errors.append("Test Plan requires exactly one Configuration Profiles table")
            profile_ids: List[str] = []
        else:
            profile_ids = _column_values(profile_header, profile_rows, "Profile ID")
            for profile_id in profile_ids:
                if not re.fullmatch(r"PROFILE-\d+", profile_id):
                    errors.append(f"Invalid Profile ID: {profile_id}")
                if profile_ids.count(profile_id) > 1:
                    errors.append(f"Duplicate Profile ID: {profile_id}")
            for mode in _column_values(profile_header, profile_rows, "Setup Mode"):
                if mode not in {"AUTO", "MANUAL"}:
                    errors.append(f"Invalid Setup Mode: {mode}")
            for profile_id in sorted(set(plan_profiles) - set(profile_ids)):
                errors.append(f"Test Plan references unknown Profile ID: {profile_id}")

        phase_section = _subsection(sections["Test Plan"], "Execution Phases")
        phase_header, phase_rows = _table(phase_section, EXECUTION_PHASE_HEADER)
        if not phase_section or phase_header != EXECUTION_PHASE_HEADER or not phase_rows:
            errors.append("Test Plan requires exactly one Execution Phases table")
            phase_ids: List[str] = []
        else:
            phase_ids = _column_values(phase_header, phase_rows, "Phase ID")
            phase_cases: List[str] = []
            for phase_id in phase_ids:
                if not re.fullmatch(r"PHASE-\d+", phase_id):
                    errors.append(f"Invalid Phase ID: {phase_id}")
                if phase_ids.count(phase_id) > 1:
                    errors.append(f"Duplicate Phase ID: {phase_id}")
            phase_profiles = _column_values(phase_header, phase_rows, "Profile ID")
            for profile_id in sorted(set(phase_profiles) - set(profile_ids)):
                errors.append(f"Execution Phases references unknown Profile ID: {profile_id}")
            for value in _column_values(phase_header, phase_rows, "Test Cases"):
                phase_cases.extend(item.strip() for item in value.split(",") if item.strip())
            for case_id in sorted(set(plan_cases) - set(phase_cases)):
                errors.append(f"Execution Phases is missing Test Case: {case_id}")
            for case_id in sorted(set(phase_cases) - set(plan_cases)):
                errors.append(f"Execution Phases references unknown Test Case: {case_id}")
            for case_id in set(phase_cases):
                if phase_cases.count(case_id) > 1:
                    errors.append(f"Execution Phases maps Test Case more than once: {case_id}")
            for profile_id in sorted(set(plan_profiles) - set(phase_profiles)):
                errors.append(f"Execution Phases is missing Profile ID: {profile_id}")
            for phase_id in sorted(set(plan_phases) - set(phase_ids)):
                errors.append(f"Test Plan references unknown Phase ID: {phase_id}")

        _validate_review_gate(
            errors,
            "Test Plan",
            sections["Test Plan"],
            "DESIGN_TEST Review Gate",
        )

    artifact_header: List[str] = []
    artifact_rows: List[List[str]] = []
    if stage_rank >= VALID_STAGES["GENERATED"]:
        artifact_header, artifact_rows = _validate_required_table(
            errors, "Generated Artifacts", sections["Generated Artifacts"]
        )
        if not artifact_rows:
            errors.append("GENERATED and later stages require generated artifact rows")
        artifact_cases = _column_values(artifact_header, artifact_rows, "Test Case")
        artifact_intents = _intent_ids(artifact_header, artifact_rows)
        for case_id in set(artifact_cases):
            if artifact_cases.count(case_id) > 1:
                errors.append(f"Generated Artifacts has duplicate Test Case mapping: {case_id}")
        for case_id in sorted(set(plan_cases) - set(artifact_cases)):
            errors.append(f"Generated Artifacts is missing Test Case mapping: {case_id}")
        for case_id in sorted(set(artifact_cases) - set(plan_cases)):
            errors.append(f"Generated Artifacts references unknown Test Case: {case_id}")
        if all(field in artifact_header for field in ("Test Case", "Test Intent")):
            for row in artifact_rows:
                if len(row) >= len(artifact_header):
                    case_id = row[artifact_header.index("Test Case")]
                    intent = row[artifact_header.index("Test Intent")]
                    if case_id in plan_case_to_intent and plan_case_to_intent[case_id] != intent:
                        errors.append(f"Generated Artifacts Test Intent mismatch for {case_id}")
        _validate_link_fields(
            errors, "Generated Artifacts", artifact_header, artifact_rows,
            ("Repository Artifact", "Test PR", "Commit"),
        )
        _validate_targeted_pre_ci_verification(
            errors, sections["Generated Artifacts"], plan_cases
        )
        if reliability is None:
            errors.append(
                "GENERATED and later stages require Generation Reliability evidence"
            )
        else:
            errors.extend(_generation_reliability_errors(reliability))
            _validate_pre_ci_reliability_consistency(
                errors, sections["Generated Artifacts"], reliability
            )
        _validate_review_gate(
            errors,
            "Generated Artifacts",
            sections["Generated Artifacts"],
            "GENERATE_TEST Review Gate",
        )

    execution_header: List[str] = []
    execution_rows: List[List[str]] = []
    if stage_rank >= VALID_STAGES["EXECUTED"]:
        execution_header, execution_rows = _validate_required_table(
            errors, "Execution Results", sections["Execution Results"]
        )
        if not execution_rows:
            errors.append("EXECUTED and later stages require execution result rows")
        execution_cases = _column_values(execution_header, execution_rows, "Test Case")
        for case_id in set(execution_cases):
            if execution_cases.count(case_id) > 1:
                errors.append(f"Execution Results has duplicate Test Case mapping: {case_id}")
        for case_id in sorted(set(plan_cases) - set(execution_cases)):
            errors.append(f"Execution Results is missing Test Case mapping: {case_id}")
        for case_id in sorted(set(execution_cases) - set(plan_cases)):
            errors.append(f"Execution Results references unknown Test Case: {case_id}")
        _validate_link_fields(
            errors, "Execution Results", execution_header, execution_rows,
            ("CI Evidence", "Discovery Evidence", "Primary Oracle Evidence", "Supporting Evidence"),
        )
        required_execution_fields = {"Test Case", "Test Intent", "Phase ID", "Result", "Failure Classification"}
        if required_execution_fields.issubset(execution_header):
            for row in execution_rows:
                if len(row) < len(execution_header):
                    continue
                case_id = row[execution_header.index("Test Case")]
                intent = row[execution_header.index("Test Intent")]
                phase_id = row[execution_header.index("Phase ID")]
                result = row[execution_header.index("Result")]
                classification = row[execution_header.index("Failure Classification")]
                if case_id in plan_case_to_intent and plan_case_to_intent[case_id] != intent:
                    errors.append(f"Execution Results Test Intent mismatch for {case_id}")
                if case_id in plan_case_to_phase and plan_case_to_phase[case_id] != phase_id:
                    errors.append(f"Execution Results Phase ID mismatch for {case_id}")
                if result not in {"PASS", "FAIL"}:
                    errors.append(f"{case_id} has invalid execution Result: {result}")
                if classification not in FAILURE_CLASSIFICATIONS:
                    errors.append(f"{case_id} has invalid Failure Classification: {classification}")
                elif result == "FAIL" and classification == "NONE":
                    errors.append(f"{case_id} FAIL result requires a failure classification")
                elif result == "PASS" and classification != "NONE":
                    errors.append(f"{case_id} PASS result must use failure classification NONE")

        attempt_section = _subsection(sections["Execution Results"], "Attempt History")
        attempt_header, attempt_rows = _table(attempt_section, ATTEMPT_HISTORY_HEADER)
        if not attempt_section or attempt_header != ATTEMPT_HISTORY_HEADER or not attempt_rows:
            errors.append("EXECUTED and later stages require an Attempt History table")
        else:
            if len(attempt_rows) > 3:
                errors.append("Attempt History permits at most 3 formal CI attempts")
            attempts = _column_values(attempt_header, attempt_rows, "Attempt")
            if attempts != [str(index) for index in range(1, len(attempts) + 1)]:
                errors.append("Attempt History attempts must be consecutive from 1")
            _validate_link_fields(errors, "Attempt History", attempt_header, attempt_rows, ("Commit", "CI Evidence"))
            for index, row in enumerate(attempt_rows):
                if len(row) < len(attempt_header):
                    continue
                classification = row[attempt_header.index("Classification")]
                result = row[attempt_header.index("Result")]
                if classification not in FAILURE_CLASSIFICATIONS:
                    errors.append(f"Attempt {index + 1} has invalid Classification: {classification}")
                if result not in {"PASS", "FAIL"}:
                    errors.append(f"Attempt {index + 1} has invalid Result: {result}")
                if index == 0:
                    continue
                previous = attempt_rows[index - 1]
                previous_class = previous[attempt_header.index("Classification")]
                previous_commit = previous[attempt_header.index("Commit")]
                commit = row[attempt_header.index("Commit")]
                change = row[attempt_header.index("Change")]
                if previous_class == "TEST_DEFECT" and (change == "NONE" or commit == previous_commit):
                    errors.append("TEST_DEFECT repair must record a change and a new commit")
                if previous_class == "ENVIRONMENT_FAILURE" and (change != "NONE" or commit != previous_commit):
                    errors.append("ENVIRONMENT_FAILURE retry must use Change NONE and the same commit")

        state_section = _subsection(sections["Execution Results"], "Execution State")
        state_header, state_rows = _table(state_section, EXECUTION_STATE_HEADER)
        if not state_section or state_header != EXECUTION_STATE_HEADER or not state_rows:
            errors.append("EXECUTED and later stages require an Execution State table")
        else:
            state_phases = _column_values(state_header, state_rows, "Phase ID")
            if set(state_phases) != set(phase_ids):
                errors.append("Execution State Phase IDs must equal planned Execution Phase IDs")
            completed_cases: List[str] = []
            for value in _column_values(state_header, state_rows, "Completed Cases"):
                completed_cases.extend(item.strip() for item in value.split(",") if item.strip())
            if set(completed_cases) != set(plan_cases):
                errors.append("Execution State Completed Cases must equal planned Test Cases")
            statuses = _column_values(state_header, state_rows, "Status")
            cleanups = _column_values(state_header, state_rows, "Cleanup Status")
            if any(status not in PHASE_STATUSES for status in statuses):
                errors.append("Execution State contains an invalid phase status")
            if any(cleanup not in CLEANUP_STATUSES for cleanup in cleanups):
                errors.append("Execution State contains an invalid cleanup status")
            if any(status != "COMPLETED" for status in statuses):
                errors.append("TEST_EXECUTED requires every Execution Phase to be COMPLETED")
            if any(cleanup not in {"COMPLETED", "NOT_REQUIRED"} for cleanup in cleanups):
                errors.append("TEST_EXECUTED requires phase cleanup to be COMPLETED or NOT_REQUIRED")

    execution_results: List[str] = []
    if execution_header and "Result" in execution_header:
        result_index = execution_header.index("Result")
        execution_results = [
            row[result_index] for row in execution_rows if len(row) > result_index
        ]

    if stage_rank >= VALID_STAGES["COMPLETED"]:
        metric_header, metric_rows = _validate_required_table(
            errors, "Evaluation and Gate", sections["Evaluation and Gate"]
        )
        metrics = set()
        metric_names: List[str] = []
        if metric_header and "Metric" in metric_header:
            metric_index = metric_header.index("Metric")
            metric_names = [
                row[metric_index] for row in metric_rows if len(row) > metric_index
            ]
            metrics = set(metric_names)
        for metric in sorted(metrics):
            if metric_names.count(metric) > 1:
                errors.append(
                    f"Evaluation and Gate has duplicate automated metric: {metric}"
                )
            if metric not in AUTOMATED_METRICS:
                errors.append(
                    f"Evaluation and Gate has unknown automated metric: {metric}"
                )
        for metric in sorted(AUTOMATED_METRICS - metrics):
            errors.append(f"Evaluation and Gate is missing automated metric: {metric}")
        if metric_header and all(field in metric_header for field in ("Metric", "Value")):
            metric_index = metric_header.index("Metric")
            value_index = metric_header.index("Value")
            for row in metric_rows:
                if len(row) <= max(metric_index, value_index):
                    continue
                metric, raw_value = row[metric_index], row[value_index]
                if metric not in AUTOMATED_METRICS:
                    continue
                try:
                    value = float(raw_value)
                except ValueError:
                    value = -1.0
                if metric == "trigger_to_green_pr_lead_time_seconds":
                    if value < 0:
                        errors.append(
                            "Automated metric trigger_to_green_pr_lead_time_seconds "
                            "must be a non-negative number"
                        )
                elif not 0.0 <= value <= 1.0:
                    errors.append(
                        f"Automated metric {metric} must be a number between 0 and 1"
                    )
        _validate_link_fields(
            errors,
            "Evaluation and Gate",
            metric_header,
            metric_rows,
            ("Evidence",),
        )
        evaluation_section = sections["Evaluation and Gate"]
        _validate_workflow_timing(
            errors, text, evaluation_start, evaluation_end, last_workflow_stage
        )
        metric_spans = _table_spans(
            evaluation_section, TABLE_HEADERS["Evaluation and Gate"]
        )
        timing_heading = re.search(
            r"(?m)^### Workflow Timing\s*$", evaluation_section
        )
        timing_spans = _table_spans(
            evaluation_section, WORKFLOW_TIMING_HEADER
        )
        findings_match = re.search(
            r"(?m)^### Quality Findings\s*$", evaluation_section
        )
        if (
            metric_spans
            and timing_heading
            and timing_spans
            and (
                timing_heading.start() < metric_spans[0][1]
                or timing_spans[0][0] < timing_heading.end()
                or (
                    findings_match
                    and timing_spans[0][1] > findings_match.start()
                )
            )
        ):
            errors.append(
                "Workflow Timing must appear after automated metrics and before Quality Findings"
            )
        if last_workflow_stage == "EVALUATE":
            _validate_quality_findings(errors, evaluation_section)
            if (
                findings_match
                and metric_spans
                and findings_match.start() < metric_spans[0][1]
            ):
                errors.append(
                    "Quality Findings must appear after the automated metrics table"
                )
        gate = re.search(r"(?im)^- Gate:\s*(PASS|FAIL)\s*$", sections["Evaluation and Gate"])
        if not gate:
            errors.append("Evaluation and Gate must define - Gate: PASS or FAIL")
        else:
            gate_value = gate.group(1)
            if stage == "COMPLETED" and gate_value != "PASS":
                errors.append("COMPLETED requires Gate PASS")
            if stage == "FAILED" and gate_value != "FAIL":
                errors.append("FAILED requires Gate FAIL")
        if stage == "COMPLETED" and any(
            result != "PASS" for result in execution_results
        ):
            errors.append("COMPLETED requires every Execution Result to PASS")

    history_header, history_rows = _validate_required_table(
        errors, "Stage History", sections["Stage History"]
    )
    expected_history_header = TABLE_HEADERS["Stage History"]
    if history_header and history_header != expected_history_header:
        errors.append(
            "Stage History table header must be exactly: "
            + " | ".join(expected_history_header)
        )
    for number, row in enumerate(history_rows, start=1):
        if len(row) != len(expected_history_header):
            errors.append(
                f"Stage History row {number} must contain exactly "
                f"{len(expected_history_header)} cells"
            )
    if not history_rows:
        errors.append("Stage History requires at least one terminal stage row")
    if history_header:
        history_fields = {
            "Revision",
            "Stage",
            "Result",
            "Completed At",
            "Evidence Hash",
        }
        revision_values: List[int] = []
        completed_values: List[datetime] = []
        all_revisions_numeric = True
        if history_fields.issubset(history_header):
            revision_index = history_header.index("Revision")
            stage_index = history_header.index("Stage")
            result_index = history_header.index("Result")
            completed_index = history_header.index("Completed At")
            hash_index = history_header.index("Evidence Hash")
            valid_results = set().union(*WORKFLOW_STAGE_RESULTS.values())
            for number, row in enumerate(history_rows, start=1):
                if len(row) <= max(
                    revision_index,
                    stage_index,
                    result_index,
                    completed_index,
                    hash_index,
                ):
                    continue
                revision_value = row[revision_index]
                history_stage = row[stage_index]
                history_result = row[result_index]
                completed_at = row[completed_index]
                artifact_hash = row[hash_index]
                if not revision_value.isdigit() or int(revision_value) < 1:
                    errors.append(
                        f"Stage History row {number} Revision must be a positive integer"
                    )
                    all_revisions_numeric = False
                else:
                    revision_values.append(int(revision_value))
                if history_stage not in WORKFLOW_STAGE_RESULTS:
                    errors.append(
                        f"Stage History row {number} has invalid Stage: {history_stage}"
                    )
                if history_result not in valid_results:
                    errors.append(
                        f"Stage History row {number} has invalid Result: {history_result}"
                    )
                if (
                    history_stage in WORKFLOW_STAGE_RESULTS
                    and history_result in valid_results
                    and history_result not in WORKFLOW_STAGE_RESULTS[history_stage]
                ):
                    errors.append(
                        f"Stage History row {number} has invalid stage-result pair: "
                        f"{history_stage} / {history_result}"
                    )
                if not _is_timestamp(completed_at):
                    errors.append(
                        f"Stage History row {number} Completed At must be an ISO-8601 timestamp"
                    )
                else:
                    completed_values.append(
                        datetime.fromisoformat(completed_at.replace("Z", "+00:00"))
                    )
                if not re.fullmatch(r"[0-9a-f]{64}", artifact_hash):
                    errors.append(
                        f"Stage History row {number} Evidence Hash must be a raw "
                        "lowercase 64-hex SHA-256 hash"
                    )
            if len(revision_values) != len(set(revision_values)):
                errors.append("Stage History revisions must be unique")
            if all_revisions_numeric and revision_values != sorted(revision_values):
                errors.append(
                    "Stage History revisions must be in strictly increasing order"
                )
            elif all_revisions_numeric and any(
                current <= previous
                for previous, current in zip(revision_values, revision_values[1:])
            ):
                errors.append(
                    "Stage History revisions must be in strictly increasing order"
                )
            timestamps_decrease = False
            timestamps_incomparable = False
            for previous, current in zip(completed_values, completed_values[1:]):
                try:
                    if current < previous:
                        timestamps_decrease = True
                except TypeError:
                    timestamps_incomparable = True
            if timestamps_decrease:
                errors.append(
                    "Stage History Completed At timestamps must be non-decreasing"
                )
            if timestamps_incomparable:
                errors.append(
                    "Stage History Completed At timestamps must use consistent timezone awareness"
                )

        if history_rows and history_fields.issubset(history_header):
            latest = history_rows[-1]
            revision_index = history_header.index("Revision")
            stage_index = history_header.index("Stage")
            completed_index = history_header.index("Completed At")
            result_index = history_header.index("Result")
            hash_index = history_header.index("Evidence Hash")
            if len(latest) > revision_index and latest[revision_index] != revision:
                errors.append("Latest Stage History revision must match document_revision")
            if len(latest) > stage_index and latest[stage_index] != last_workflow_stage:
                errors.append("Latest Stage History stage must match last_workflow_stage")
            if len(latest) > result_index and latest[result_index] != last_result:
                errors.append("Latest Stage History result must match last_result")
            if (
                len(latest) > completed_index
                and metadata.get("updated_at")
                and latest[completed_index] != metadata["updated_at"]
            ):
                errors.append("Latest Stage History Completed At must match updated_at")
            if len(latest) > hash_index and not re.fullmatch(
                r"[0-9a-f]{64}", latest[hash_index]
            ):
                errors.append(
                    "Latest Stage History Evidence Hash must be a raw lowercase 64-hex SHA-256 hash"
                )

    raw_karate = re.search(r"```(?:karate|gherkin)\b", text, re.IGNORECASE) or re.search(
        r"(?im)^\s*(Feature|Scenario(?: Outline)?):", text
    )
    if raw_karate:
        errors.append(
            "Test Document must link generated tests; do not embed raw Karate or Gherkin"
        )
    fenced_blocks = re.findall(r"```([^\n]*)\n(.*?)```", text, re.DOTALL)
    stacktrace_pattern = (
        r"(?im)(?:^Traceback \(most recent call last\):|^Caused by:|"
        r"^(?:[\w.$]+(?:Exception|Error)|Error|Exception):|"
        r"^\s+at (?:[\w.$<>]+\([^\n]+:\d+\)|\S+ \([^\n]+:\d+(?::\d+)?\)))"
    )
    fenced_log = any(
        re.match(r"\s*logs?\b", language, re.IGNORECASE)
        or re.search(stacktrace_pattern, body)
        for language, body in fenced_blocks
    )
    if (
        fenced_log
        or re.search(stacktrace_pattern, text)
        or re.search(r"(?im)^#{1,6}\s+Raw (?:CI )?Logs?\s*$", text)
        or re.search(
            r"(?im)^\d{4}-\d{2}-\d{2}T\S+\s+(?:TRACE|DEBUG|INFO|WARN|ERROR|FATAL)\b",
            text,
        )
    ):
        errors.append("Test Document must link CI evidence; do not embed raw logs")

    return errors


validate_document = validate_text


def main(argv: Sequence[str]) -> int:
    if len(argv) not in {2, 3}:
        print(
            "Usage: validate_test_document.py <test-document.md> "
            "[generation-reliability.json]",
            file=sys.stderr,
        )
        return 2
    path = Path(argv[1])
    if not path.is_file():
        print(f"FAIL: file does not exist: {path}", file=sys.stderr)
        return 2
    reliability = None
    if len(argv) == 3:
        reliability_path = Path(argv[2])
        if not reliability_path.is_file():
            print(
                f"FAIL: reliability file does not exist: {reliability_path}",
                file=sys.stderr,
            )
            return 2
        try:
            reliability = json.loads(reliability_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            print(f"FAIL: invalid reliability JSON: {error}", file=sys.stderr)
            return 2
    errors = validate_text(path.read_text(encoding="utf-8"), reliability=reliability)
    if errors:
        print(f"FAIL: {path}")
        for error in errors:
            print(f"- {error}")
        return 1
    print(f"PASS: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
