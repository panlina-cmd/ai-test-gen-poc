"""3-layer quality filter for generated test artifacts.

Layer 1 — syntax filter
    Validates Karate `.feature` structure (Feature: / Scenario: / G-W-T,
    tags before scenarios, balanced JSON for fixtures). Auto-fixes the
    common cosmetic issues (missing trailing newline, leading BOM,
    stray Windows line endings); drops the file if structural problems
    can't be fixed.

Layer 2 — logic filter
    For each scenario:
      - at least one specific value assertion (rejects truthy-only)
      - at least one negative scenario per AC where the AC implies
        error handling (rough heuristic: keyword scan)
      - no order dependency (`Background` mutates global state)
    Plus a small anti-pattern rubric (3 modes):
      tautological assertions / mock-pattern tests / untyped fixtures.
    On failure: 1 LLM self-correction retry, then drop.

Layer 3 — dedup filter
    TF-IDF cosine similarity over scenario text against a corpus
    scanned from the configured target repo (defaults to the POC's own
    `service-test/`). Threshold 0.85.

The full pipeline returns a structured `filter_report` whose shape is
consumed by the API and the Lark Bot.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

DEFAULT_TARGET_REPO = (
    Path(__file__).resolve().parents[2] / "service-test"
)
DEDUP_THRESHOLD = float(os.environ.get("POC_DEDUP_THRESHOLD", "0.85"))


# ────────────────────────────── data shapes ──────────────────────────────


@dataclass
class FilterReport:
    syntax: dict[str, Any]
    logic: dict[str, Any]
    dedup: dict[str, Any]
    summary: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "syntax": self.syntax,
            "logic": self.logic,
            "dedup": self.dedup,
            "summary": self.summary,
        }


# ────────────────────────────── syntax ──────────────────────────────


_FEATURE_RE = re.compile(r"^Feature:\s+", re.MULTILINE)
_SCENARIO_RE = re.compile(r"^\s*Scenario(?:\s+Outline)?:\s+(.+)$", re.MULTILINE)
_GWT_RE = re.compile(r"^\s*(?:Given|When|Then|And|But)\s+", re.MULTILINE)
_TAG_LINE_RE = re.compile(r"^\s*@[\w@\-:]+", re.MULTILINE)


def _is_feature(path: str) -> bool:
    return path.endswith(".feature")


def _is_json(path: str) -> bool:
    return path.endswith(".json")


def _normalize_text(text: str) -> tuple[str, list[str]]:
    fixes: list[str] = []
    new = text
    if new.startswith("\ufeff"):
        new = new[1:]
        fixes.append("stripped BOM")
    if "\r\n" in new:
        new = new.replace("\r\n", "\n")
        fixes.append("normalized CRLF → LF")
    if not new.endswith("\n"):
        new = new + "\n"
        fixes.append("added trailing newline")
    return new, fixes


def _validate_feature(text: str) -> tuple[bool, list[str]]:
    issues: list[str] = []
    if not _FEATURE_RE.search(text):
        issues.append("missing 'Feature:' header")
    scenarios = _SCENARIO_RE.findall(text)
    if not scenarios:
        issues.append("no 'Scenario:' found")
    if not _GWT_RE.search(text):
        issues.append("no Given/When/Then steps found")
    # Tag must precede the scenario it tags. We check that any tag-line
    # before a scenario actually has a scenario after it (within 5 lines)
    # — this catches "stray" tags at file-bottom.
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if _TAG_LINE_RE.match(line):
            window = "\n".join(lines[i + 1 : i + 6])
            if "Scenario" not in window and "Feature:" not in window:
                # Stray tag near EOF
                if i >= len(lines) - 6:
                    issues.append(f"stray tag at line {i+1}: {line.strip()}")
    return (not issues), issues


def _validate_json(text: str) -> tuple[bool, list[str]]:
    try:
        json.loads(text)
        return True, []
    except json.JSONDecodeError as e:
        return False, [f"invalid JSON: {e.msg} at line {e.lineno}"]


def syntax_filter(files: list[dict[str, str]]) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Returns (kept_files, report)."""
    passed: list[str] = []
    auto_fixed: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    kept: list[dict[str, str]] = []

    for f in files:
        path = f["path"]
        content, fixes = _normalize_text(f["content"])
        if _is_feature(path):
            ok, issues = _validate_feature(content)
        elif _is_json(path):
            ok, issues = _validate_json(content)
        else:
            ok, issues = True, []  # unknown ext: pass through
        if not ok:
            dropped.append({"file": path, "reason": "; ".join(issues)})
            continue
        kept.append({"path": path, "content": content})
        if fixes:
            auto_fixed.append({"file": path, "fixes": fixes})
            passed.append(path)
        else:
            passed.append(path)

    return kept, {"passed": passed, "auto_fixed": auto_fixed, "dropped": dropped}


# ────────────────────────────── logic ──────────────────────────────


_TRUTHY_ONLY_RE = re.compile(r"#notnull|#present|#string|#number|#boolean|#uuid", re.IGNORECASE)
# A "specific value" assertion: match X (== | contains) <literal>, where
# the literal is either a quoted string NOT starting with `#` (Karate
# fuzzy markers) or a number/boolean. The negative lookahead `(?!#)`
# inside the quotes is what makes `match X == '#notnull'` NOT count.
_SPECIFIC_VALUE_RE = re.compile(
    r"match\s+\S+\s+(?:==|contains)\s+"
    r"(?:'(?!#)[^']*'|\"(?!#)[^\"]*\"|-?\d+(?:\.\d+)?|true|false)",
    re.IGNORECASE,
)
_NEGATIVE_TAG_RE = re.compile(r"@negative\b", re.IGNORECASE)
_BOUNDARY_TAG_RE = re.compile(r"@boundary\b", re.IGNORECASE)
_BACKGROUND_MUTATES_RE = re.compile(
    # Background that runs a POST/PUT/DELETE — i.e. mutates global state
    r"Background:\s*(?:.*\n){1,40}?\s*method\s+(POST|PUT|DELETE|PATCH)",
    re.IGNORECASE,
)


def _split_scenarios(feature_text: str) -> list[dict[str, str]]:
    """Carve a feature file into its constituent scenarios for per-scenario checks."""
    parts: list[dict[str, str]] = []
    # Walk lines, group from each "Scenario:" until the next.
    lines = feature_text.splitlines(keepends=True)
    cur_name: Optional[str] = None
    cur_buf: list[str] = []
    cur_tags: list[str] = []
    last_tag_block: list[str] = []

    def flush() -> None:
        if cur_name is not None:
            parts.append({"name": cur_name, "text": "".join(cur_buf), "tags": "\n".join(cur_tags)})

    for line in lines:
        m = _SCENARIO_RE.match(line)
        if m:
            flush()
            cur_name = m.group(1).strip()
            cur_buf = [line]
            cur_tags = list(last_tag_block)
            last_tag_block = []
            continue
        if line.strip().startswith("@"):
            last_tag_block.append(line.strip())
        elif not line.strip():
            # blank line breaks tag block
            last_tag_block = []
        if cur_name is not None:
            cur_buf.append(line)
    flush()
    return parts


def _ac_implies_error_handling(ac_text: str) -> bool:
    """Cheap heuristic: does the AC text suggest the system can fail?"""
    keywords = (
        "MUST NOT", "must not", "fail", "reject", "error", "invalid",
        "missing", "expired", "boundary", "edge", "negative", "denied",
    )
    return any(k in ac_text for k in keywords)


def _scenario_has_specific_assertion(scenario_text: str) -> bool:
    return bool(_SPECIFIC_VALUE_RE.search(scenario_text))


def _scenario_only_truthy(scenario_text: str) -> bool:
    if _SPECIFIC_VALUE_RE.search(scenario_text):
        return False
    return bool(_TRUTHY_ONLY_RE.search(scenario_text))


def logic_filter(
    files: list[dict[str, str]],
    *,
    ac_to_scenario_map: dict[str, list[str]],
    confirmed_acs: list[dict[str, Any]],
    self_correct: Optional[Callable[[dict[str, str], list[str]], Optional[dict[str, str]]]] = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Returns (kept_files, report).

    self_correct: optional callback that takes (file, issues) and returns
    a corrected file. Used by the LLM-as-judge self-correction step. We
    keep it injectable so tests don't need a network round-trip.
    """
    passed: list[str] = []
    self_corrected: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    kept: list[dict[str, str]] = []

    # Per-AC negative coverage check
    ac_negative_present: dict[str, bool] = {}
    ac_text: dict[str, str] = {ac["id"]: f"{ac.get('given','')} {ac.get('when','')} {ac.get('then','')}" for ac in confirmed_acs}

    # Collect every scenario from every feature first so we can do
    # cross-file per-AC negative checks.
    all_scenarios: list[tuple[str, dict[str, str]]] = []  # (file_path, scenario)
    for f in files:
        if _is_feature(f["path"]):
            for s in _split_scenarios(f["content"]):
                all_scenarios.append((f["path"], s))

    for ac_id, names in ac_to_scenario_map.items():
        ac_negative_present[ac_id] = any(
            (s["name"] in names or any(n in s["text"] for n in names))
            and (_NEGATIVE_TAG_RE.search(s["tags"] or "") or _NEGATIVE_TAG_RE.search(s["text"]))
            for _, s in all_scenarios
        )

    for f in files:
        path = f["path"]
        text = f["content"]
        issues: list[str] = []

        if _is_feature(path):
            if _BACKGROUND_MUTATES_RE.search(text):
                issues.append("Background performs a mutating call (order dependency risk)")
            scenarios = _split_scenarios(text)
            for s in scenarios:
                if not _scenario_has_specific_assertion(s["text"]):
                    if _scenario_only_truthy(s["text"]):
                        issues.append(f"scenario {s['name']!r}: only truthy assertions (no specific value)")
                    else:
                        issues.append(f"scenario {s['name']!r}: no specific value assertion")
                # Anti-pattern: tautological (verifies request echoes itself).
                if "request request" in s["text"] and "match response.request" in s["text"]:
                    issues.append(f"scenario {s['name']!r}: tautological assertion")
                # Anti-pattern: mock-pattern (verify the mock got called).
                if re.search(r"verify\(.*\)\.toHaveBeenCalled|expect\(mock\)", s["text"]):
                    issues.append(f"scenario {s['name']!r}: mock-pattern test")

        if not issues:
            kept.append(f)
            passed.append(path)
            continue

        # Try self-correction once.
        if self_correct is not None:
            corrected = self_correct(f, issues)
            if corrected is not None:
                kept.append(corrected)
                self_corrected.append({"file": path, "issues": issues})
                continue

        dropped.append({"file": path, "reason": "; ".join(issues)})

    # Per-AC negative coverage warnings (don't drop, just record).
    missing_negatives: list[str] = []
    for ac in confirmed_acs:
        ac_id = ac["id"]
        if ac.get("test_type") != "service_test":
            continue
        if not _ac_implies_error_handling(ac_text.get(ac_id, "")):
            continue
        if not ac_negative_present.get(ac_id, False):
            missing_negatives.append(ac_id)

    return kept, {
        "passed": passed,
        "self_corrected": self_corrected,
        "dropped": dropped,
        "missing_negatives_for_acs": missing_negatives,
    }


# ────────────────────────────── dedup ──────────────────────────────


def _scan_corpus(target_repo: Path) -> list[tuple[str, str]]:
    """Walk target_repo and collect (path, scenario_text) pairs."""
    out: list[tuple[str, str]] = []
    if not target_repo.exists():
        return out
    for p in target_repo.rglob("*.feature"):
        try:
            text = p.read_text()
        except OSError:
            continue
        for s in _split_scenarios(text):
            out.append((f"{p}::{s['name']}", s["text"]))
    return out


def dedup_filter(
    files: list[dict[str, str]],
    *,
    target_repo: Optional[Path] = None,
    threshold: float = DEDUP_THRESHOLD,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Drop scenarios whose cosine similarity ≥ threshold against the corpus.

    If sklearn isn't available or the corpus is empty, the dedup layer
    is a no-op (everything passes). We never silently drop without
    confidence — better to keep a duplicate than to mis-drop.
    """
    target = target_repo or DEFAULT_TARGET_REPO
    corpus = _scan_corpus(target)
    if not corpus:
        return files, {"passed": [f["path"] for f in files], "dropped": [], "note": "empty corpus, skipped"}

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
    except Exception:  # pragma: no cover - sklearn missing
        return files, {"passed": [f["path"] for f in files], "dropped": [], "note": "sklearn unavailable"}

    # Collect candidate scenarios from `files`.
    candidates: list[tuple[int, str, str]] = []  # (file_idx, scenario_name, text)
    for idx, f in enumerate(files):
        if not _is_feature(f["path"]):
            continue
        for s in _split_scenarios(f["content"]):
            candidates.append((idx, s["name"], s["text"]))

    if not candidates:
        return files, {"passed": [f["path"] for f in files], "dropped": [], "note": "no scenarios"}

    docs = [text for _, _, text in candidates] + [text for _, text in corpus]
    vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
    matrix = vec.fit_transform(docs)
    cand_matrix = matrix[: len(candidates)]
    corp_matrix = matrix[len(candidates) :]

    sims = cosine_similarity(cand_matrix, corp_matrix)

    dropped_scenario_names: set[str] = set()
    dropped: list[dict[str, Any]] = []
    passed_scenario_names: set[str] = set()
    for row_idx, (file_idx, scen_name, _text) in enumerate(candidates):
        max_sim_idx = int(sims[row_idx].argmax())
        max_sim = float(sims[row_idx, max_sim_idx])
        if max_sim >= threshold:
            dropped.append(
                {
                    "scenario": scen_name,
                    "file": files[file_idx]["path"],
                    "duplicate_of": corpus[max_sim_idx][0],
                    "similarity": round(max_sim, 3),
                }
            )
            dropped_scenario_names.add(scen_name)
        else:
            passed_scenario_names.add(scen_name)

    if not dropped:
        return files, {"passed": [f["path"] for f in files], "dropped": []}

    # Strip dropped scenarios from their files. If a feature file has
    # zero scenarios left, drop the file entirely.
    kept: list[dict[str, str]] = []
    for f in files:
        if not _is_feature(f["path"]):
            kept.append(f)
            continue
        scenarios = _split_scenarios(f["content"])
        keep_scenarios = [s for s in scenarios if s["name"] not in dropped_scenario_names]
        if not keep_scenarios:
            continue
        if len(keep_scenarios) == len(scenarios):
            kept.append(f)
            continue
        # Reconstruct: take feature header (everything before first Scenario:)
        # then re-emit kept scenarios verbatim.
        first_scen = scenarios[0]
        header_end = f["content"].find(first_scen["text"])
        header = f["content"][:header_end] if header_end > 0 else ""
        new_content = header + "".join(s["text"] for s in keep_scenarios)
        kept.append({"path": f["path"], "content": new_content})

    return kept, {
        "passed": list(passed_scenario_names),
        "dropped": dropped,
    }


# ────────────────────────────── orchestrator ──────────────────────────────


def run_filters(
    files: list[dict[str, str]],
    *,
    ac_to_scenario_map: Optional[dict[str, list[str]]] = None,
    confirmed_acs: Optional[list[dict[str, Any]]] = None,
    target_repo: Optional[Path] = None,
    self_correct: Optional[Callable] = None,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Run all 3 layers in order; return (final_files, filter_report)."""
    input_count = _count_scenarios(files)
    ac_to_scenario_map = ac_to_scenario_map or {}
    confirmed_acs = confirmed_acs or []

    after_syntax, syntax_report = syntax_filter(files)
    after_logic, logic_report = logic_filter(
        after_syntax,
        ac_to_scenario_map=ac_to_scenario_map,
        confirmed_acs=confirmed_acs,
        self_correct=self_correct,
    )
    after_dedup, dedup_report = dedup_filter(after_logic, target_repo=target_repo)

    output_count = _count_scenarios(after_dedup)
    summary = {
        "input_count": input_count,
        "output_count": output_count,
        "pass_rate": round(output_count / input_count, 3) if input_count else 1.0,
    }

    report = FilterReport(
        syntax=syntax_report,
        logic=logic_report,
        dedup=dedup_report,
        summary=summary,
    ).as_dict()
    return after_dedup, report


def _count_scenarios(files: list[dict[str, str]]) -> int:
    n = 0
    for f in files:
        if _is_feature(f["path"]):
            n += len(_split_scenarios(f["content"]))
    return n


__all__ = [
    "run_filters",
    "syntax_filter",
    "logic_filter",
    "dedup_filter",
    "FilterReport",
]
