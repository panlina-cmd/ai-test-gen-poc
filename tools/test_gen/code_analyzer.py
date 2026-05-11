"""Code Analyzer — API Discovery.

Scans Java source files for Spring Boot endpoint annotations to discover
REST APIs. Combines class-level @RequestMapping with method-level mapping
annotations (@PostMapping, @GetMapping, etc.) to build full API paths.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


class CodeAnalyzer:
    """Analyzes Java codebase to discover APIs and test coverage gaps."""

    def __init__(self, repo_path: str, domain_context: dict[str, Any]):
        """Initialize analyzer with repository path and domain configuration.

        Args:
            repo_path: Path to the Java repository root
            domain_context: Configuration dict containing code_paths settings
        """
        self.repo_path = Path(repo_path)
        code_paths = domain_context.get("code_paths", {})
        
        # Extract glob patterns with defaults
        self.api_interfaces_glob = code_paths.get("api_interfaces_glob", "**/*Api.java")
        self.controllers_glob = code_paths.get("controllers_glob", "**/*Controller.java")
        self.feature_tests_glob = code_paths.get("feature_tests_glob", "service-test/**/*.feature")
        
        # Mapping annotations to look for
        self.mapping_annotations = code_paths.get("mapping_annotations", [
            "@RequestMapping", "@PostMapping", "@GetMapping",
            "@PutMapping", "@DeleteMapping", "@PatchMapping",
        ])

    def discover_apis(self) -> list[dict[str, Any]]:
        """Discover REST API endpoints by scanning Java files.

        Returns:
            List of API endpoint dicts with keys:
            - path: Full API path (e.g., "/api/pricing/calculate")
            - method: HTTP method (e.g., "POST", "GET")
            - source_file: Path to the Java file (relative to repo_path)
            - handler_method: Name of the handler method
            - base_path: Class-level base path from @RequestMapping
        """
        apis = []
        seen = set()  # Track (path, method) tuples for deduplication
        
        # Scan both API interfaces and controllers
        for glob_pattern in [self.api_interfaces_glob, self.controllers_glob]:
            for java_file in sorted(self.repo_path.glob(glob_pattern)):
                file_apis = self._extract_apis_from_file(java_file)
                for api in file_apis:
                    key = (api["path"], api["method"])
                    if key not in seen:
                        seen.add(key)
                        apis.append(api)
        
        return apis

    def _extract_apis_from_file(self, java_file: Path) -> list[dict[str, Any]]:
        """Extract API endpoints from a single Java file.

        Args:
            java_file: Path to Java source file

        Returns:
            List of API endpoint dicts
        """
        try:
            content = java_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return []
        
        apis = []
        
        # Find class-level @RequestMapping for base path
        base_path = self._extract_base_path(content)
        
        # Find method-level mapping annotations
        # Pattern: @{Mapping}("/path") followed by method signature
        for annotation in self.mapping_annotations:
            if annotation == "@RequestMapping":
                # Skip method-level @RequestMapping for now (could be ambiguous)
                continue
            
            # Extract HTTP method from annotation name
            # @PostMapping -> POST, @GetMapping -> GET, etc.
            http_method = annotation.replace("@", "").replace("Mapping", "").upper()
            
            # Find all occurrences of this annotation
            pattern = rf'{re.escape(annotation)}\s*\(\s*"([^"]+)"\s*\)'
            for match in re.finditer(pattern, content):
                sub_path = match.group(1)
                
                # Find the method name on the next non-empty line after the annotation
                rest_of_content = content[match.end():]
                method_name = self._extract_method_name(rest_of_content)
                
                if method_name:
                    # Combine base_path and sub_path
                    full_path = self._combine_paths(base_path, sub_path)
                    
                    apis.append({
                        "path": full_path,
                        "method": http_method,
                        "source_file": str(java_file.relative_to(self.repo_path)),
                        "handler_method": method_name,
                        "base_path": base_path,
                    })
        
        return apis

    def _extract_base_path(self, content: str) -> str:
        """Extract class-level @RequestMapping base path.

        Args:
            content: Java file content

        Returns:
            Base path string (e.g., "/api/pricing") or empty string if not found
        """
        # Look for @RequestMapping at class level (before any method definitions)
        # Pattern: @RequestMapping("/path")
        pattern = r'@RequestMapping\s*\(\s*"([^"]+)"\s*\)'
        match = re.search(pattern, content)
        if match:
            return match.group(1)
        return ""

    def _extract_method_name(self, text: str) -> str | None:
        """Extract method name from method signature.

        Args:
            text: Text starting after the annotation

        Returns:
            Method name or None if not found
        """
        # Look for method signature pattern: ReturnType methodName(
        # Example: "PricingResponse calculatePrice("
        pattern = r'\s*\w+(?:<[^>]+>)?\s+(\w+)\s*\('
        match = re.search(pattern, text)
        if match:
            return match.group(1)
        return None

    def _combine_paths(self, base: str, sub: str) -> str:
        """Combine base path and sub-path into full API path.

        Args:
            base: Base path from class-level @RequestMapping
            sub: Sub-path from method-level mapping annotation

        Returns:
            Combined path with proper slash handling
        """
        if not base:
            return sub
        if not sub:
            return base
        
        # Normalize slashes
        base = base.rstrip("/")
        sub = sub.lstrip("/") if not sub.startswith("/") else sub
        
        return f"{base}/{sub.lstrip('/')}"

    def map_coverage(self) -> list[dict[str, Any]]:
        """Map feature test scenarios to API paths.

        Returns:
            List of coverage dicts with keys:
            - api_path: The API path being tested (e.g., "/api/pricing/calculate")
            - scenarios: List of scenario dicts (name, file, tags, method)
            - scenario_count: Number of scenarios for this API path
        """
        # Get all scenarios from .feature files
        all_scenarios = self._parse_all_features()
        
        # Group scenarios by api_path
        coverage_map: dict[str, list[dict[str, Any]]] = {}
        for scenario in all_scenarios:
            api_path = scenario["api_path"]
            if api_path not in coverage_map:
                coverage_map[api_path] = []
            coverage_map[api_path].append(scenario)
        
        # Build result list
        coverage = []
        for api_path, scenarios in sorted(coverage_map.items()):
            coverage.append({
                "api_path": api_path,
                "scenarios": scenarios,
                "scenario_count": len(scenarios),
            })
        
        return coverage

    def _parse_all_features(self) -> list[dict[str, Any]]:
        """Parse all .feature files and extract test scenarios.

        Returns:
            Flat list of scenario dicts with keys:
            - name: Scenario name
            - file: Path to .feature file (relative to repo_path)
            - tags: List of tags (excluding @ignore)
            - api_path: API path being tested
            - method: HTTP method (POST, GET, etc.)
        """
        all_scenarios = []
        
        # Find all .feature files
        for feature_file in sorted(self.repo_path.glob(self.feature_tests_glob)):
            scenarios = self._parse_feature_file(feature_file)
            all_scenarios.extend(scenarios)
        
        return all_scenarios

    def _parse_feature_file(self, feature_file: Path) -> list[dict[str, Any]]:
        """Parse a single Karate .feature file.

        Args:
            feature_file: Path to .feature file

        Returns:
            List of scenario dicts
        """
        try:
            content = feature_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return []
        
        scenarios = []
        lines = content.split("\n")
        
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            
            # Look for Scenario: keyword
            if line.startswith("Scenario:"):
                # Extract scenario name
                scenario_name = line[len("Scenario:"):].strip()
                
                # Look back for tags (lines starting with @)
                tags = []
                j = i - 1
                while j >= 0 and lines[j].strip().startswith("@"):
                    tag_line = lines[j].strip()
                    # Split multiple tags on same line
                    for tag in tag_line.split():
                        if tag.startswith("@"):
                            tags.append(tag)
                    j -= 1
                
                # Skip scenarios with @ignore tag (reusable helpers)
                if "@ignore" in tags:
                    i += 1
                    continue
                
                # Extract API path and method from scenario body
                api_path = None
                method = None
                
                # Look ahead in the scenario block until next Scenario: or end of file
                k = i + 1
                while k < len(lines):
                    body_line = lines[k].strip()
                    
                    # Stop at next Scenario: or Feature:
                    if body_line.startswith("Scenario:") or body_line.startswith("Feature:"):
                        break
                    
                    # Extract path from "Given path '/api/...'" or "path '/api/...'"
                    if "path " in body_line and "'" in body_line:
                        # Match: path '/api/pricing/calculate' or Given path '/api/...'
                        path_match = re.search(r"path\s+'([^']+)'", body_line)
                        if path_match:
                            api_path = path_match.group(1)
                    
                    # Extract method from "When method POST" or "method POST"
                    if "method " in body_line:
                        # Match: method POST or When method POST
                        method_match = re.search(r"method\s+(\w+)", body_line)
                        if method_match:
                            method = method_match.group(1).upper()
                    
                    k += 1
                
                # Only add scenario if we found both path and method
                if api_path and method:
                    scenarios.append({
                        "name": scenario_name,
                        "file": str(feature_file.relative_to(self.repo_path)),
                        "tags": tags,
                        "api_path": api_path,
                        "method": method,
                    })
            
            i += 1
        
        return scenarios

    def generate_gap_report(self) -> dict[str, Any]:
        """Combine API discovery + coverage mapping into a gap report.

        Returns:
            total_apis: number of discovered API endpoints
            tested_apis: number of APIs with at least one test scenario
            untested_apis: number of APIs with zero test coverage
            overall_coverage: percentage string (e.g. "75%")
            gaps: list of untested APIs with priority info
            tested: list of tested APIs with scenario counts
        """
        apis = self.discover_apis()
        coverage = self.map_coverage()

        # Build lookup of tested API paths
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

    def get_code_context(self) -> dict[str, Any]:
        """Produce a code context dict suitable for enhanced AC extraction.

        Combines API discovery, coverage mapping, and gap analysis into a
        single dict that can be passed to ac_extractor.extract_acs_with_code_context().
        """
        report = self.generate_gap_report()
        
        # Build a list of all APIs with handler_method
        # For tested APIs, we need to look up handler_method from the gaps structure
        # since tested items don't have it
        all_apis = []
        
        # Add gaps (these have all the info we need)
        for g in report["gaps"]:
            all_apis.append({
                "method": g["method"],
                "path": g["path"],
                "handler_method": g["handler_method"],
                "source_file": g["source_file"],
            })
        
        # Add tested APIs (need to get handler_method by re-discovering)
        apis = self.discover_apis()
        api_lookup = {a["path"]: a for a in apis}
        
        for t in report["tested"]:
            api_info = api_lookup.get(t["path"])
            if api_info:
                all_apis.append({
                    "method": t["method"],
                    "path": t["path"],
                    "handler_method": api_info["handler_method"],
                    "source_file": t["source_file"],
                })
        
        return {
            "apis": all_apis,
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
