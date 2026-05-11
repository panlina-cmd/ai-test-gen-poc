# Code Analyzer + Enhanced PM Flow — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Code Analyzer capabilities so the bot can discover APIs, map test coverage, report gaps, and generate smarter ACs with code context — making the demo show an "intelligent" bot, not just a text extractor.

**Architecture:** New `code_analyzer.py` module performs static analysis of fprtckt Java source (regex-based annotation scanning) and Karate `.feature` file parsing to build an API→coverage map. Integrates with the existing Lark Bot via a new `@testgen analyze` command, and enhances AC extraction by injecting code context into the LLM prompt. No new external dependencies — pure Python + regex + existing LLM client.

**Tech Stack:** Python 3.11, regex-based Java static analysis, Jinja2 templates, existing LLM client (Gemini via GenAI gateway), FastAPI, Karate `.feature` parsing, pytest.

---

## File Structure

### New Files

| File | Responsibility |
|------|---------------|
| `tools/test_gen/code_analyzer.py` | Core module: API discovery (scan Java annotations), coverage mapping (parse `.feature` files), gap report generation, code context for AC extraction |
| `tools/test_gen/prompts/step1-ac-extractor-with-code.j2` | Enhanced AC extraction prompt that includes code context (API list, existing tests, coverage gaps) |
| `tests/test_code_analyzer.py` | Unit tests for all Code Analyzer functions |
| `tools/test_gen/fixtures/mock_java_repo/` | Minimal fake Java repo for testing (2 controllers, 2 features) |

### Modified Files

| File | Changes |
|------|---------|
| `domain-context.yaml` | Add `code_paths` section pointing to fprtckt repo |
| `tools/test_gen/lark_bot.py` | Add `"analyze"` to `COMMAND_NAMES`, add `format_analyze_reply()`, add analyze branch in `dispatch()`, update `HELP_TEXT` |
| `tools/test_gen/service.py` | Add `_analyze_code()` helper, add `/v1/analyze` REST endpoint |
| `tools/test_gen/ac_extractor.py` | Add `extract_acs_with_code_context()` that uses the enhanced prompt template |

---

## Task 1: Add `code_paths` to domain-context.yaml

**Files:**
- Modify: `domain-context.yaml`

- [ ] **Step 1: Add code_paths config**

Append to the end of `domain-context.yaml`:

```yaml

code_paths:
  repo_root: ~/IdeaProjects/fpr-fprtckt
  controllers_glob: "fpc-*/src/main/java/**/*Controller.java"
  api_interfaces_glob: "fpc-*/src/main/java/**/*Api.java"
  feature_tests_glob: "service-test/src/test/java/**/*.feature"
  # Annotations the analyzer scans for
  mapping_annotations:
    - "@RequestMapping"
    - "@PostMapping"
    - "@GetMapping"
    - "@PutMapping"
    - "@DeleteMapping"
    - "@PatchMapping"
```

- [ ] **Step 2: Verify YAML is valid**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -c "import yaml; print(yaml.safe_load(open('domain-context.yaml')))"`

Expected: prints the dict with `code_paths` key present, no errors.

- [ ] **Step 3: Commit**

```bash
cd ~/ideaprojects/ai-test-gen-poc
git add domain-context.yaml
git commit -m "feat: add code_paths config for Code Analyzer"
```

---

## Task 2: Create mock Java repo fixture for testing

**Files:**
- Create: `tools/test_gen/fixtures/mock_java_repo/fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller/PricingController.java`
- Create: `tools/test_gen/fixtures/mock_java_repo/fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/api/PricingApi.java`
- Create: `tools/test_gen/fixtures/mock_java_repo/service-test/src/test/java/fprtckt/pricingService/calculate/calculate.feature`
- Create: `tools/test_gen/fixtures/mock_java_repo/service-test/src/test/java/fprtckt/pricingService/calculate/reusable.feature`

- [ ] **Step 1: Create the mock Controller**

```java
// PricingController.java
package com.traveloka.fpc.mock.controller;

import org.springframework.web.bind.annotation.RestController;
import org.springframework.beans.factory.annotation.Autowired;

@RestController
public class PricingController implements PricingApi {

    @Autowired
    private PricingService pricingService;

    @Override
    public PricingResponse calculatePrice(PricingRequest request) {
        return pricingService.calculate(request);
    }

    @Override
    public CampaignResponse applyCampaign(CampaignRequest request) {
        return pricingService.applyCampaign(request);
    }
}
```

- [ ] **Step 2: Create the mock API interface with endpoint annotations**

```java
// PricingApi.java
package com.traveloka.fpc.mock.api;

import org.springframework.web.bind.annotation.*;

@RequestMapping("/api/pricing")
public interface PricingApi {

    @PostMapping("/calculate")
    PricingResponse calculatePrice(@RequestBody PricingRequest request);

    @PostMapping("/campaign/apply")
    CampaignResponse applyCampaign(@RequestBody CampaignRequest request);

    @GetMapping("/rules")
    RulesResponse getRules(@RequestParam String currency);

    @DeleteMapping("/cache/{key}")
    void clearCache(@PathVariable String key);
}
```

- [ ] **Step 3: Create a mock `.feature` file that tests one endpoint**

```gherkin
Feature: Pricing calculate service test

  Background:
    * url fprtckt.host

  @fprtckt
  Scenario: Calculate price for OW domestic flight
    Given path '/api/pricing/calculate'
    And request read('request_calculate.json')
    When method POST
    Then status 200
    And match response.totalFare > 0

  @fprtckt @negative
  Scenario: Calculate price with invalid currency
    Given path '/api/pricing/calculate'
    And request read('request_invalid_currency.json')
    When method POST
    Then status 400
```

- [ ] **Step 4: Create a mock reusable `.feature`**

```gherkin
Feature: Reusable scenarios for pricing

  Background:
    * url fprtckt.host

  @ignore @scenarioName=assertCalculateSuccess
  Scenario: Assert calculate returns 200
    Given path '/api/pricing/calculate'
    And request __arg.request_json
    When method POST
    Then status 200
```

- [ ] **Step 5: Create directories and write the files**

```bash
cd ~/ideaprojects/ai-test-gen-poc
mkdir -p tools/test_gen/fixtures/mock_java_repo/fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/controller
mkdir -p tools/test_gen/fixtures/mock_java_repo/fpc-mock-springboot/src/main/java/com/traveloka/fpc/mock/api
mkdir -p tools/test_gen/fixtures/mock_java_repo/service-test/src/test/java/fprtckt/pricingService/calculate
```

Write all four files above to their respective paths.

- [ ] **Step 6: Commit**

```bash
git add tools/test_gen/fixtures/mock_java_repo/
git commit -m "test: add mock Java repo fixture for Code Analyzer tests"
```

---

## Task 3: Implement `code_analyzer.py` — API Discovery

**Files:**
- Create: `tools/test_gen/code_analyzer.py`
- Test: `tests/test_code_analyzer.py`

- [ ] **Step 1: Write the failing test for API discovery**

```python
# tests/test_code_analyzer.py
"""Tests for the Code Analyzer module."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools.test_gen.code_analyzer import CodeAnalyzer

MOCK_REPO = Path(__file__).resolve().parents[1] / "tools" / "test_gen" / "fixtures" / "mock_java_repo"


class TestApiDiscovery:
    def test_discovers_endpoints_from_api_interface(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={
                "code_paths": {
                    "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                    "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                    "mapping_annotations": [
                        "@RequestMapping", "@PostMapping", "@GetMapping",
                        "@PutMapping", "@DeleteMapping", "@PatchMapping",
                    ],
                }
            },
        )
        apis = analyzer.discover_apis()
        paths = {a["path"] for a in apis}
        assert "/api/pricing/calculate" in paths
        assert "/api/pricing/campaign/apply" in paths
        assert "/api/pricing/rules" in paths
        assert "/api/pricing/cache/{key}" in paths

    def test_extracts_http_methods(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={
                "code_paths": {
                    "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                    "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                    "mapping_annotations": [
                        "@RequestMapping", "@PostMapping", "@GetMapping",
                        "@PutMapping", "@DeleteMapping", "@PatchMapping",
                    ],
                }
            },
        )
        apis = analyzer.discover_apis()
        by_path = {a["path"]: a for a in apis}
        assert by_path["/api/pricing/calculate"]["method"] == "POST"
        assert by_path["/api/pricing/rules"]["method"] == "GET"
        assert by_path["/api/pricing/cache/{key}"]["method"] == "DELETE"

    def test_empty_repo_returns_empty_list(self, tmp_path):
        analyzer = CodeAnalyzer(
            repo_path=str(tmp_path),
            domain_context={"code_paths": {
                "api_interfaces_glob": "**/*Api.java",
                "controllers_glob": "**/*Controller.java",
                "mapping_annotations": ["@PostMapping"],
            }},
        )
        assert analyzer.discover_apis() == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/test_code_analyzer.py::TestApiDiscovery -v`

Expected: FAIL with `ModuleNotFoundError: No module named 'tools.test_gen.code_analyzer'`

- [ ] **Step 3: Implement CodeAnalyzer with API discovery**

```python
# tools/test_gen/code_analyzer.py
"""Code Analyzer — static analysis of Java source + Karate .feature files.

Scans a Spring Boot codebase to discover API endpoints, maps existing test
coverage from Karate .feature files, and generates a gap report showing
which APIs lack test coverage.

No external dependencies beyond the stdlib — uses regex, not a Java AST parser.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# ─────────── annotation → HTTP method mapping ────────────────────────────

_ANNOTATION_TO_METHOD = {
    "PostMapping": "POST",
    "GetMapping": "GET",
    "PutMapping": "PUT",
    "DeleteMapping": "DELETE",
    "PatchMapping": "PATCH",
}

# Matches: @PostMapping("/calculate")  or  @PostMapping(value = "/calculate")
# or:      @RequestMapping(value = "/api/pricing", method = RequestMethod.POST)
_MAPPING_RE = re.compile(
    r'@(\w+Mapping)\s*\(\s*'
    r'(?:value\s*=\s*)?'
    r'"([^"]*)"'
    r'(?:.*?method\s*=\s*RequestMethod\.(\w+))?',
    re.DOTALL,
)

# Matches: @RequestMapping("/api/pricing") at class level
_CLASS_MAPPING_RE = re.compile(
    r'@RequestMapping\s*\(\s*(?:value\s*=\s*)?"([^"]*)"',
)

# Matches: @RequestBody, @RequestParam, @PathVariable
_PARAM_RE = re.compile(
    r'@(RequestBody|RequestParam|PathVariable)\s+\w+\s+(\w+)',
)


class CodeAnalyzer:
    """Analyzes a Spring Boot codebase for API endpoints and test coverage."""

    def __init__(self, repo_path: str, domain_context: dict[str, Any]):
        self.repo_path = Path(repo_path).expanduser().resolve()
        cp = domain_context.get("code_paths", {})
        self.api_interfaces_glob = cp.get("api_interfaces_glob", "**/*Api.java")
        self.controllers_glob = cp.get("controllers_glob", "**/*Controller.java")
        self.feature_tests_glob = cp.get("feature_tests_glob", "service-test/**/*.feature")
        self.mapping_annotations = cp.get("mapping_annotations", [
            "@RequestMapping", "@PostMapping", "@GetMapping",
            "@PutMapping", "@DeleteMapping", "@PatchMapping",
        ])

    # ─────────── API Discovery ────────────────────────────────────────────

    def discover_apis(self) -> list[dict[str, Any]]:
        """Scan Java source files for API endpoint annotations.

        Returns a list of dicts, each with:
            path, method, source_file, handler_method, base_path, params
        """
        apis: list[dict[str, Any]] = []

        # Scan API interfaces (where endpoint annotations typically live)
        for java_file in self._glob_files(self.api_interfaces_glob):
            apis.extend(self._extract_endpoints_from_java(java_file))

        # Also scan Controllers for direct annotations
        for java_file in self._glob_files(self.controllers_glob):
            apis.extend(self._extract_endpoints_from_java(java_file))

        # Deduplicate by (path, method)
        seen: set[tuple[str, str]] = set()
        unique: list[dict[str, Any]] = []
        for api in apis:
            key = (api["path"], api["method"])
            if key not in seen:
                seen.add(key)
                unique.append(api)

        log.info("discover_apis: found %d unique endpoints in %s", len(unique), self.repo_path)
        return unique

    def _extract_endpoints_from_java(self, java_file: Path) -> list[dict[str, Any]]:
        """Parse a single Java file for @XxxMapping annotations."""
        content = java_file.read_text(errors="replace")
        rel_path = str(java_file.relative_to(self.repo_path))

        # Find class-level @RequestMapping for base path
        base_path = ""
        base_match = _CLASS_MAPPING_RE.search(content)
        if base_match:
            base_path = base_match.group(1).rstrip("/")

        endpoints: list[dict[str, Any]] = []

        for match in _MAPPING_RE.finditer(content):
            annotation = match.group(1)  # e.g. "PostMapping"
            path_value = match.group(2)  # e.g. "/calculate"
            explicit_method = match.group(3)  # e.g. "POST" from RequestMethod.POST

            if annotation == "RequestMapping" and not explicit_method:
                # Class-level @RequestMapping — already captured as base_path
                continue

            # Determine HTTP method
            if explicit_method:
                http_method = explicit_method.upper()
            elif annotation in _ANNOTATION_TO_METHOD:
                http_method = _ANNOTATION_TO_METHOD[annotation]
            else:
                http_method = "UNKNOWN"

            full_path = base_path + "/" + path_value.lstrip("/") if path_value else base_path
            if not full_path.startswith("/"):
                full_path = "/" + full_path

            # Try to find the handler method name (line after annotation)
            after = content[match.end():]
            method_name_match = re.search(r'\)\s*\n\s*\w+\s+(\w+)\s*\(', after)
            handler = method_name_match.group(1) if method_name_match else "(unknown)"

            endpoints.append({
                "path": full_path,
                "method": http_method,
                "source_file": rel_path,
                "handler_method": handler,
                "base_path": base_path,
            })

        return endpoints

    def _glob_files(self, pattern: str) -> list[Path]:
        """Glob for files relative to repo_path, sorted for determinism."""
        return sorted(self.repo_path.glob(pattern))
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/test_code_analyzer.py::TestApiDiscovery -v`

Expected: 3 tests PASS

- [ ] **Step 5: Commit**

```bash
git add tools/test_gen/code_analyzer.py tests/test_code_analyzer.py
git commit -m "feat: Code Analyzer — API discovery via Java annotation scanning"
```

---

## Task 4: Implement Coverage Mapping (parse `.feature` files)

**Files:**
- Modify: `tools/test_gen/code_analyzer.py`
- Modify: `tests/test_code_analyzer.py`

- [ ] **Step 1: Write failing tests for coverage mapping**

Append to `tests/test_code_analyzer.py`:

```python
class TestCoverageMapping:
    def test_maps_feature_scenarios_to_api_paths(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )
        coverage = analyzer.map_coverage()
        tested_paths = {c["api_path"] for c in coverage}
        assert "/api/pricing/calculate" in tested_paths

    def test_extracts_scenario_names(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )
        coverage = analyzer.map_coverage()
        calc_entry = [c for c in coverage if c["api_path"] == "/api/pricing/calculate"]
        assert len(calc_entry) == 1
        scenario_names = [s["name"] for s in calc_entry[0]["scenarios"]]
        assert "Calculate price for OW domestic flight" in scenario_names
        assert "Calculate price with invalid currency" in scenario_names

    def test_ignores_reusable_scenarios(self):
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )
        coverage = analyzer.map_coverage()
        # reusable.feature has @ignore — its scenarios should not count
        all_scenario_names = []
        for c in coverage:
            all_scenario_names.extend(s["name"] for s in c["scenarios"])
        assert "Assert calculate returns 200" not in all_scenario_names
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/test_code_analyzer.py::TestCoverageMapping -v`

Expected: FAIL with `AttributeError: 'CodeAnalyzer' object has no attribute 'map_coverage'`

- [ ] **Step 3: Implement coverage mapping**

Add to `code_analyzer.py`:

```python
    # ─────────── Coverage Mapping ─────────────────────────────────────────

    def map_coverage(self) -> list[dict[str, Any]]:
        """Parse .feature files and map scenarios to API endpoints.

        Returns a list of dicts, each with:
            api_path, scenarios (list of {name, file, tags, method}),
            scenario_count
        """
        scenarios = self._parse_all_features()
        # Group scenarios by the API path they test
        by_path: dict[str, list[dict[str, Any]]] = {}
        for s in scenarios:
            path = s.get("api_path", "")
            if not path:
                continue
            by_path.setdefault(path, []).append(s)

        result = []
        for api_path, scens in sorted(by_path.items()):
            result.append({
                "api_path": api_path,
                "scenarios": scens,
                "scenario_count": len(scens),
            })

        log.info("map_coverage: %d API paths with tests from %s", len(result), self.repo_path)
        return result

    def _parse_all_features(self) -> list[dict[str, Any]]:
        """Parse all .feature files into scenario dicts."""
        scenarios: list[dict[str, Any]] = []
        for feature_file in self._glob_files(self.feature_tests_glob):
            scenarios.extend(self._parse_feature_file(feature_file))
        return scenarios

    def _parse_feature_file(self, feature_file: Path) -> list[dict[str, Any]]:
        """Extract scenarios from a Karate .feature file.

        Parses:
        - Scenario names and tags
        - `Given path '...'` lines to determine which API is being tested
        - `When method POST/GET/...` lines for HTTP method
        - Skips scenarios tagged with @ignore (reusable helpers)
        """
        content = feature_file.read_text(errors="replace")
        rel_path = str(feature_file.relative_to(self.repo_path))
        scenarios: list[dict[str, Any]] = []

        # Split into scenario blocks
        # Each block starts with optional tags + "Scenario:"
        scenario_blocks = re.split(r'\n(?=\s*(?:@\w+[ \t]*)*\s*Scenario:)', content)

        for block in scenario_blocks:
            name_match = re.search(r'Scenario:\s*(.+)', block)
            if not name_match:
                continue

            name = name_match.group(1).strip()

            # Extract tags (lines starting with @)
            tags: list[str] = re.findall(r'@(\w[\w-]*)', block[:block.find('Scenario:')] if 'Scenario:' in block else block)

            # Skip @ignore scenarios (reusable helpers)
            if "ignore" in tags:
                continue

            # Find the API path: Given path '/api/...'
            path_match = re.search(r"(?:Given\s+)?path\s+'([^']+)'", block)
            api_path = path_match.group(1) if path_match else ""

            # Find HTTP method: When method POST
            method_match = re.search(r'(?:When\s+)?method\s+(POST|GET|PUT|DELETE|PATCH)', block, re.IGNORECASE)
            http_method = method_match.group(1).upper() if method_match else ""

            scenarios.append({
                "name": name,
                "file": rel_path,
                "tags": tags,
                "api_path": api_path,
                "method": http_method,
            })

        return scenarios
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/test_code_analyzer.py::TestCoverageMapping -v`

Expected: 3 tests PASS

- [ ] **Step 5: Commit**

```bash
git add tools/test_gen/code_analyzer.py tests/test_code_analyzer.py
git commit -m "feat: Code Analyzer — coverage mapping from .feature files"
```

---

## Task 5: Implement Gap Report

**Files:**
- Modify: `tools/test_gen/code_analyzer.py`
- Modify: `tests/test_code_analyzer.py`

- [ ] **Step 1: Write failing tests for gap report**

Append to `tests/test_code_analyzer.py`:

```python
class TestGapReport:
    def _make_analyzer(self):
        return CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )

    def test_gap_report_structure(self):
        analyzer = self._make_analyzer()
        report = analyzer.generate_gap_report()
        assert "total_apis" in report
        assert "tested_apis" in report
        assert "untested_apis" in report
        assert "overall_coverage" in report
        assert "gaps" in report
        assert isinstance(report["gaps"], list)

    def test_identifies_untested_apis(self):
        analyzer = self._make_analyzer()
        report = analyzer.generate_gap_report()
        # /api/pricing/calculate has tests; /api/pricing/campaign/apply does not
        gap_paths = {g["path"] for g in report["gaps"]}
        assert "/api/pricing/campaign/apply" in gap_paths
        assert "/api/pricing/rules" in gap_paths
        assert "/api/pricing/cache/{key}" in gap_paths

    def test_tested_api_not_in_gaps(self):
        analyzer = self._make_analyzer()
        report = analyzer.generate_gap_report()
        gap_paths = {g["path"] for g in report["gaps"]}
        assert "/api/pricing/calculate" not in gap_paths

    def test_coverage_percentage(self):
        analyzer = self._make_analyzer()
        report = analyzer.generate_gap_report()
        # 1 out of 4 APIs tested = 25%
        assert report["total_apis"] == 4
        assert report["tested_apis"] == 1
        assert report["untested_apis"] == 3
        assert report["overall_coverage"] == "25%"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/test_code_analyzer.py::TestGapReport -v`

Expected: FAIL with `AttributeError: 'CodeAnalyzer' object has no attribute 'generate_gap_report'`

- [ ] **Step 3: Implement gap report**

Add to `code_analyzer.py`:

```python
    # ─────────── Gap Report ───────────────────────────────────────────────

    def generate_gap_report(self) -> dict[str, Any]:
        """Combine API discovery + coverage mapping into a gap report.

        Returns:
            total_apis: number of discovered API endpoints
            tested_apis: number of APIs with at least one test scenario
            untested_apis: number of APIs with zero test coverage
            overall_coverage: percentage string (e.g. "75%")
            gaps: list of untested or under-tested APIs with priority
            tested: list of tested APIs with scenario counts
        """
        apis = self.discover_apis()
        coverage = self.map_coverage()

        # Build a set of tested API paths (normalized)
        tested_paths: dict[str, dict[str, Any]] = {}
        for c in coverage:
            tested_paths[c["api_path"]] = c

        gaps: list[dict[str, Any]] = []
        tested: list[dict[str, Any]] = []

        for api in apis:
            path = api["path"]
            cov = tested_paths.get(path)
            if cov is None:
                gaps.append({
                    "path": path,
                    "method": api["method"],
                    "source_file": api["source_file"],
                    "handler_method": api["handler_method"],
                    "scenario_count": 0,
                    "coverage": "0%",
                    "priority": "high",
                })
            else:
                tested.append({
                    "path": path,
                    "method": api["method"],
                    "source_file": api["source_file"],
                    "scenario_count": cov["scenario_count"],
                    "scenarios": cov["scenarios"],
                })

        total = len(apis)
        n_tested = len(tested)
        n_untested = len(gaps)
        pct = f"{round(n_tested / total * 100)}%" if total > 0 else "0%"

        report = {
            "total_apis": total,
            "tested_apis": n_tested,
            "untested_apis": n_untested,
            "overall_coverage": pct,
            "gaps": sorted(gaps, key=lambda g: g["path"]),
            "tested": sorted(tested, key=lambda t: t["path"]),
        }

        log.info(
            "gap_report: %d/%d APIs tested (%s), %d gaps",
            n_tested, total, pct, n_untested,
        )
        return report
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/test_code_analyzer.py::TestGapReport -v`

Expected: 4 tests PASS

- [ ] **Step 5: Run full test suite to ensure no regressions**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/ -v`

Expected: all existing tests still pass + 10 new Code Analyzer tests pass

- [ ] **Step 6: Commit**

```bash
git add tools/test_gen/code_analyzer.py tests/test_code_analyzer.py
git commit -m "feat: Code Analyzer — gap report combining API discovery + coverage"
```

---

## Task 6: Add `@testgen analyze` to Lark Bot + service

**Files:**
- Modify: `tools/test_gen/lark_bot.py`
- Modify: `tools/test_gen/service.py`
- Modify: `tests/test_code_analyzer.py`

- [ ] **Step 1: Write failing test for the analyze bot command**

Append to `tests/test_code_analyzer.py`:

```python
class TestAnalyzeBotCommand:
    """Test that the 'analyze' command parses and dispatches correctly."""

    def test_parse_analyze_command(self):
        from tools.test_gen.lark_bot import parse_command
        cmd = parse_command("@_user_1 analyze", "ou_bot_123")
        assert cmd.name == "analyze"
        assert cmd.args == []

    def test_parse_testgen_analyze_command(self):
        from tools.test_gen.lark_bot import parse_command
        cmd = parse_command("@_user_1 testgen analyze", "ou_bot_123")
        assert cmd.name == "analyze"
        assert cmd.args == []
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/test_code_analyzer.py::TestAnalyzeBotCommand -v`

Expected: FAIL because `analyze` is not in `COMMAND_NAMES`, parsed as `unknown`

- [ ] **Step 3: Add `analyze` to `COMMAND_NAMES` in `lark_bot.py`**

In `tools/test_gen/lark_bot.py`, change:

```python
COMMAND_NAMES = (
    "extract",
    "retry",
    "edit",
    "confirm",
    "refine",
    "finalize",
    "status",
    "help",
    "reset",
)
```

to:

```python
COMMAND_NAMES = (
    "extract",
    "analyze",
    "retry",
    "edit",
    "confirm",
    "refine",
    "finalize",
    "status",
    "help",
    "reset",
)
```

- [ ] **Step 4: Add `format_analyze_reply()` to `lark_bot.py`**

Add after `format_extract_reply()` (around line 304):

```python
def format_analyze_reply(result: dict[str, Any]) -> str:
    """Format the Code Analyzer gap report as a readable chat reply."""
    report = result.get("report", {})
    total = report.get("total_apis", 0)
    tested = report.get("tested_apis", 0)
    untested = report.get("untested_apis", 0)
    coverage = report.get("overall_coverage", "?")
    gaps = report.get("gaps", [])

    lines = [
        f"📊 **Code Analysis — {coverage} API Coverage**",
        "",
        f"Total APIs: **{total}**  •  Tested: **{tested}**  •  Gaps: **{untested}**",
    ]

    if gaps:
        lines.append("")
        lines.append("**🔴 Untested APIs (high priority):**")
        for g in gaps[:15]:  # cap at 15 to avoid card overflow
            lines.append(f"- `{g['method']} {g['path']}` — {g.get('handler_method', '?')}")
            lines.append(f"  _source: {g.get('source_file', '?')}_")
        if len(gaps) > 15:
            lines.append(f"_(…+{len(gaps) - 15} more)_")

    tested_list = report.get("tested", [])
    if tested_list:
        lines.append("")
        lines.append("**🟢 Tested APIs:**")
        for t in tested_list[:10]:
            lines.append(f"- `{t['method']} {t['path']}` — {t['scenario_count']} scenarios")
        if len(tested_list) > 10:
            lines.append(f"_(…+{len(tested_list) - 10} more)_")

    lines.append("")
    lines.append(
        "Use `@testgen extract <Lark URL>` to generate tests for uncovered APIs."
    )
    return "\n".join(lines)
```

- [ ] **Step 5: Add `_analyze_code()` helper to `service.py`**

Add after the existing imports at the top of `service.py`:

```python
from . import code_analyzer
```

Add a new helper function (after `_cancel_run`):

```python
def _analyze_code(domain_context: dict[str, Any]) -> dict[str, Any]:
    """Run the Code Analyzer to scan APIs and generate a gap report."""
    code_paths = domain_context.get("code_paths", {})
    repo_root = code_paths.get("repo_root", "")
    if not repo_root:
        raise APIError("NO_CODE_PATHS", "code_paths.repo_root not configured in domain-context.yaml")

    analyzer = code_analyzer.CodeAnalyzer(
        repo_path=repo_root,
        domain_context=domain_context,
    )
    report = analyzer.generate_gap_report()
    return {"report": report}
```

- [ ] **Step 6: Add analyze branch in `dispatch()` in `lark_bot.py`**

In the `dispatch()` function, add this block right after the `if command.name == "help":` block (around line 536):

```python
        if command.name == "analyze":
            result = service._analyze_code(domain_context)
            return Reply(text=format_analyze_reply(result))
```

- [ ] **Step 7: Update `HELP_TEXT` in `lark_bot.py`**

Add the analyze command to `HELP_TEXT`. Change:

```python
HELP_TEXT = (
    "🤖 **AI Test Gen — commands**\n"
    "\n"
    "- `@testgen extract <Lark URL>` — start a new run; pull ACs from the PRD\n"
```

to:

```python
HELP_TEXT = (
    "🤖 **AI Test Gen — commands**\n"
    "\n"
    "- `@testgen analyze` — scan codebase for API coverage gaps\n"
    "- `@testgen extract <Lark URL>` — start a new run; pull ACs from the PRD\n"
```

- [ ] **Step 8: Run the bot command test**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/test_code_analyzer.py::TestAnalyzeBotCommand -v`

Expected: 2 tests PASS

- [ ] **Step 9: Run full test suite**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/ -v`

Expected: all tests pass

- [ ] **Step 10: Commit**

```bash
git add tools/test_gen/lark_bot.py tools/test_gen/service.py tests/test_code_analyzer.py
git commit -m "feat: @testgen analyze command — Lark Bot + service wiring"
```

---

## Task 7: Enhanced AC Extraction with Code Context

**Files:**
- Create: `tools/test_gen/prompts/step1-ac-extractor-with-code.j2`
- Modify: `tools/test_gen/ac_extractor.py`
- Modify: `tests/test_code_analyzer.py`

- [ ] **Step 1: Create the enhanced AC extraction prompt template**

Create `tools/test_gen/prompts/step1-ac-extractor-with-code.j2`:

```jinja2
You are a Senior QA Engineer. Read a Product Requirements Document (PRD) and
extract testable Acceptance Criteria (ACs) in Given/When/Then form.

You also have access to CODE CONTEXT from the actual codebase. Use this to:
1. Verify PRD claims against real API endpoints
2. Generate ADDITIONAL technical ACs for edge cases the PRD doesn't mention
3. Flag PRD-Code inconsistencies

## Source PRD
- Title: {{ prd_title }}
- Owner: {{ prd_owner }}
- URL:   {{ prd_url }}

## PRD body (verbatim)
"""
{{ prd_text }}
"""

## Domain context
- Service: {{ service }}
- Domain: {{ domain }}
- Key concepts: {{ key_concepts | join(', ') }}
- API base paths under test: {{ api_base_paths | join(', ') }}
- Business invariants:
{% for inv in invariants %}  - {{ inv }}
{% endfor %}

## CODE CONTEXT (from actual codebase analysis)
{% if code_context %}
### Discovered API Endpoints
{% for api in code_context.get('apis', []) %}
- `{{ api.method }} {{ api.path }}` — handler: {{ api.handler_method }} ({{ api.source_file }})
{% endfor %}

### Existing Test Coverage
{% for cov in code_context.get('coverage', []) %}
- `{{ cov.api_path }}` — {{ cov.scenario_count }} scenarios: {{ cov.scenarios | map(attribute='name') | list | join(', ') }}
{% endfor %}

### Coverage Gaps (untested APIs)
{% for gap in code_context.get('gaps', []) %}
- `{{ gap.method }} {{ gap.path }}` — {{ gap.handler_method }} (ZERO tests)
{% endfor %}
{% else %}
(no code context available)
{% endif %}

## Your task

Step 1 — Extract ACs from the PRD. THEN, using the CODE CONTEXT above:

1. For each PRD AC, check if the mentioned API actually exists in the codebase.
   If not, add a warning.
2. Generate ADDITIONAL technical ACs (id prefixed with "AC-T") for:
   - API endpoints mentioned in the PRD that have zero test coverage
   - Edge cases visible from the code but NOT mentioned in the PRD
   - Business invariants that should be tested
3. Mark each AC's source:
   - `"source": "prd"` for ACs derived from the PRD text
   - `"source": "code_analysis"` for ACs you generated from code context

Each AC MUST be:
- Atomic (one assertion per AC; SPLIT compound criteria into multiple ACs).
- Testable (observable input → observable output).
- Implementation-agnostic (says WHAT, not HOW).

For each AC, ALSO produce:
- `confidence` ∈ [0,1]: how clearly the PRD specifies the criterion.
  Use < 0.7 only when something concrete is missing.
  For code_analysis ACs, set confidence based on how clear the code logic is.
- `test_type`: choose by this rule of thumb —
    * UI / screen / click / display / panel / view / column → `e2e`
    * API / service / flag / rule / table / lookup / payload → `service_test`
- `reasoning`: 1-2 sentences justifying confidence + test_type.
  For code_analysis ACs, explain what code evidence triggered this AC.
- `needs_clarification`: true iff confidence < 0.7 OR a substantive
  detail is missing.
- `clarification_question`: REQUIRED when needs_clarification=true.
- `source`: "prd" or "code_analysis"

Also produce:
- `summary`: ≤1-line PRD summary.
- `warnings`: bullet list of issues spotted, ESPECIALLY PRD-Code inconsistencies.
- `prd_code_inconsistencies`: list of {ac_id, prd_says, code_does, severity} if any.

## Output format (STRICT JSON, no markdown fences, no prose)

```json
{
  "summary": "<1-line PRD summary>",
  "extracted_acs": [
    {
      "id": "AC1",
      "given": "...",
      "when": "...",
      "then": "...",
      "confidence": 0.85,
      "test_type": "service_test",
      "reasoning": "...",
      "needs_clarification": false,
      "clarification_question": null,
      "source": "prd"
    },
    {
      "id": "AC-T1",
      "given": "...",
      "when": "...",
      "then": "...",
      "confidence": 0.80,
      "test_type": "service_test",
      "reasoning": "Code analysis: /api/campaign/apply has zero tests, needs boundary check",
      "needs_clarification": false,
      "clarification_question": null,
      "source": "code_analysis"
    }
  ],
  "warnings": ["...", "..."],
  "prd_code_inconsistencies": []
}
```
```

- [ ] **Step 2: Add `extract_acs_with_code_context()` to `ac_extractor.py`**

Add at the end of `ac_extractor.py`:

```python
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
    # Normalize source field — default to 'prd' if not set
    for ac in result["extracted_acs"]:
        ac.setdefault("source", "prd")
    result.setdefault("prd_code_inconsistencies", [])
    return result
```

- [ ] **Step 3: Write failing test for enhanced extraction**

Append to `tests/test_code_analyzer.py`:

```python
class TestEnhancedExtraction:
    def test_render_prompt_with_code_includes_api_context(self):
        from tools.test_gen.ac_extractor import render_prompt_with_code

        doc = {"title": "Test PRD", "raw_text": "Implement pricing API", "url": "http://example.com"}
        domain_ctx = {
            "domain": "Flight pricing",
            "service": "fprtckt",
            "key_concepts": ["fare", "tax"],
            "invariants": ["fare > 0"],
            "api_base_paths": ["/api/pricing/"],
        }
        code_ctx = {
            "apis": [
                {"method": "POST", "path": "/api/pricing/calculate", "handler_method": "calculatePrice", "source_file": "PricingApi.java"},
            ],
            "coverage": [
                {"api_path": "/api/pricing/calculate", "scenario_count": 2, "scenarios": [{"name": "happy path"}]},
            ],
            "gaps": [
                {"method": "POST", "path": "/api/campaign/apply", "handler_method": "applyCampaign"},
            ],
        }

        prompt = render_prompt_with_code(doc, domain_ctx, code_ctx)
        assert "CODE CONTEXT" in prompt
        assert "/api/pricing/calculate" in prompt
        assert "/api/campaign/apply" in prompt
        assert "ZERO tests" in prompt
        assert "code_analysis" in prompt

    def test_code_context_in_gap_report_format(self):
        """Test that CodeAnalyzer can produce context for the extractor."""
        analyzer = CodeAnalyzer(
            repo_path=str(MOCK_REPO),
            domain_context={"code_paths": {
                "api_interfaces_glob": "fpc-*/src/main/java/**/*Api.java",
                "controllers_glob": "fpc-*/src/main/java/**/*Controller.java",
                "feature_tests_glob": "service-test/**/*.feature",
                "mapping_annotations": [
                    "@RequestMapping", "@PostMapping", "@GetMapping",
                    "@PutMapping", "@DeleteMapping", "@PatchMapping",
                ],
            }},
        )
        ctx = analyzer.get_code_context()
        assert "apis" in ctx
        assert "coverage" in ctx
        assert "gaps" in ctx
        assert len(ctx["apis"]) == 4
        assert len(ctx["gaps"]) == 3  # 3 untested APIs
```

- [ ] **Step 4: Add `get_code_context()` to `code_analyzer.py`**

Add to the `CodeAnalyzer` class:

```python
    def get_code_context(self) -> dict[str, Any]:
        """Produce a code context dict suitable for enhanced AC extraction.

        Combines API discovery, coverage mapping, and gap analysis into a
        single dict that can be passed to ac_extractor.extract_acs_with_code_context().
        """
        report = self.generate_gap_report()
        return {
            "apis": [{
                "method": a["method"],
                "path": a["path"],
                "handler_method": a["handler_method"],
                "source_file": a["source_file"],
            } for a in (report["tested"] + report["gaps"])],
            "coverage": [{
                "api_path": t["path"],
                "scenario_count": t["scenario_count"],
                "scenarios": t["scenarios"],
            } for t in report["tested"]],
            "gaps": [{
                "method": g["method"],
                "path": g["path"],
                "handler_method": g["handler_method"],
            } for g in report["gaps"]],
        }
```

- [ ] **Step 5: Run the tests**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/test_code_analyzer.py::TestEnhancedExtraction -v`

Expected: 2 tests PASS

- [ ] **Step 6: Commit**

```bash
git add tools/test_gen/prompts/step1-ac-extractor-with-code.j2 tools/test_gen/ac_extractor.py tools/test_gen/code_analyzer.py tests/test_code_analyzer.py
git commit -m "feat: enhanced AC extraction with code context from Code Analyzer"
```

---

## Task 8: Wire enhanced extract into the PM flow

**Files:**
- Modify: `tools/test_gen/service.py`
- Modify: `tools/test_gen/lark_bot.py`

This task connects the Code Analyzer to the existing `@testgen extract` flow so that when a PM sends a Lark URL, the bot automatically runs code analysis and injects the context into AC extraction.

- [ ] **Step 1: Modify `_create_run()` in `service.py` to use code context**

In `service.py`, change the `_create_run()` function. Replace the extraction call:

```python
    try:
        extraction = ac_extractor.extract_acs(doc, domain_context)
    except ac_extractor.ExtractorError as exc:
```

with:

```python
    # Try enhanced extraction with code context if code_paths is configured
    code_context = None
    code_paths = domain_context.get("code_paths", {})
    if code_paths.get("repo_root"):
        try:
            analyzer = code_analyzer.CodeAnalyzer(
                repo_path=code_paths["repo_root"],
                domain_context=domain_context,
            )
            code_context = analyzer.get_code_context()
            log.info(
                "_create_run: code analysis found %d APIs, %d gaps",
                len(code_context.get("apis", [])),
                len(code_context.get("gaps", [])),
            )
        except Exception:
            log.warning("_create_run: code analysis failed, falling back to basic extraction", exc_info=True)

    try:
        if code_context:
            extraction = ac_extractor.extract_acs_with_code_context(doc, domain_context, code_context)
        else:
            extraction = ac_extractor.extract_acs(doc, domain_context)
    except ac_extractor.ExtractorError as exc:
```

- [ ] **Step 2: Update `format_extract_reply()` in `lark_bot.py` to show AC source**

In `format_extract_reply()`, change the AC list rendering to show source:

Replace:

```python
        icon = "🟢" if isinstance(conf, (int, float)) and conf >= 0.8 else "🟡"
        lines.append(f"{icon} **{a.get('id','?')}** [{t_type}] conf={conf_s}")
```

with:

```python
        source = a.get("source", "prd")
        source_icon = "📋" if source == "prd" else "🔍"
        icon = "🟢" if isinstance(conf, (int, float)) and conf >= 0.8 else "🟡"
        lines.append(f"{icon}{source_icon} **{a.get('id','?')}** [{t_type}] conf={conf_s}")
```

- [ ] **Step 3: Run the full test suite**

Run: `cd ~/ideaprojects/ai-test-gen-poc && python -m pytest tests/ -v`

Expected: all tests pass (existing tests use `POC_FAKE_LLM=1` which doesn't go through the enhanced path, so no changes needed to mock data)

- [ ] **Step 4: Commit**

```bash
git add tools/test_gen/service.py tools/test_gen/lark_bot.py
git commit -m "feat: wire Code Analyzer into extract flow — enhanced ACs with code context"
```

---

## Task 9: Add REST endpoint for analyze

**Files:**
- Modify: `tools/test_gen/service.py`

- [ ] **Step 1: Add `/v1/analyze` endpoint**

In `service.py`, inside `create_app()`, add after the existing REST routes (around line 618):

```python
    @app.get("/v1/analyze")
    def analyze_code() -> dict[str, Any]:
        return _analyze_code(domain_context)
```

- [ ] **Step 2: Test the endpoint manually (optional)**

Run the server and hit the endpoint:
```bash
cd ~/ideaprojects/ai-test-gen-poc
set -a; source .env; set +a
.venv/bin/uvicorn tools.test_gen.service:app --reload --port 8088 &
sleep 3
curl -s http://localhost:8088/v1/analyze | python -m json.tool | head -30
```

- [ ] **Step 3: Commit**

```bash
git add tools/test_gen/service.py
git commit -m "feat: add /v1/analyze REST endpoint"
```

---

## Task 10: Enable real GitHub PR creation

**Files:**
- Modify: `.env`

- [ ] **Step 1: Set `POC_FAKE_GITHUB=0` in `.env`**

Edit the `.env` file:

```
POC_FAKE_GITHUB=0
```

Make sure `GITHUB_TOKEN` is set with a valid token that has repo permissions for `traveloka/fpr-fprtckt` (or the AI tests repo).

- [ ] **Step 2: Verify the GitHub token works**

```bash
cd ~/ideaprojects/ai-test-gen-poc
set -a; source .env; set +a
curl -s -H "Authorization: Bearer $GITHUB_TOKEN" \
  "https://api.github.com/repos/${POC_GITHUB_REPO:-traveloka/fpr-fprtckt}" \
  | python -c "import sys,json; d=json.load(sys.stdin); print(f'Repo: {d.get(\"full_name\")} — {d.get(\"permissions\",{})}')"
```

Expected: Shows repo name and permissions (push=true required).

- [ ] **Step 3: Do NOT commit `.env`** — it contains secrets.

---

## Task 11: Integration smoke test

**Files:**
- No new files — manual verification

- [ ] **Step 1: Start the service**

```bash
cd ~/ideaprojects/ai-test-gen-poc
set -a; source .env; set +a
.venv/bin/uvicorn tools.test_gen.service:app --reload --port 8088
```

- [ ] **Step 2: Test `analyze` via REST**

```bash
curl -s http://localhost:8088/v1/analyze | python -m json.tool
```

Expected: JSON gap report with `total_apis`, `tested_apis`, `gaps` etc.

- [ ] **Step 3: Test `analyze` via Lark Bot**

In the Lark group chat, send: `@AI Test Gen Bot analyze`

Expected: Bot replies with a Lark Card showing API coverage gaps.

- [ ] **Step 4: Test enhanced `extract` via Lark Bot**

Send: `@AI Test Gen Bot extract <Lark PRD URL>`

Expected: Bot replies with ACs that include both 📋 PRD ACs and 🔍 technical ACs.

- [ ] **Step 5: Full flow test**

Complete the full flow:
1. `@testgen analyze` — see gaps
2. `@testgen extract <URL>` — get enhanced ACs
3. `@testgen confirm` — generate tests + real PR
4. Check GitHub for the Draft PR
