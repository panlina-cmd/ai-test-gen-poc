"""Code Analyzer — API Discovery.

Scans Java source files for Spring Boot endpoint annotations to discover
REST APIs. Combines class-level @RequestMapping with method-level mapping
annotations (@PostMapping, @GetMapping, etc.) to build full API paths.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)


def _focus_filter(focus_apis: list[str]) -> Callable[[str], bool]:
    """Build a predicate matching API paths against a focus list.

    Each focus entry matches via substring against the API path, so
    callers can pass either full paths (``/api/pricing/calculate``) or
    coarser fragments (``calculate``) and both work.
    """
    needles = [f for f in focus_apis if f]

    def keep(path: str) -> bool:
        return any(n in path for n in needles)

    return keep


class CodeAnalyzer:
    """Analyzes Java codebase to discover APIs and test coverage gaps."""

    def __init__(self, repo_path: str, domain_context: dict[str, Any]):
        """Initialize analyzer with repository path and domain configuration.

        Args:
            repo_path: Path to the Java repository root
            domain_context: Configuration dict containing code_paths settings
        """
        self.repo_path = Path(repo_path).expanduser()
        code_paths = domain_context.get("code_paths", {})
        
        # Extract glob patterns with defaults (support both string and list)
        api_globs = code_paths.get("api_interfaces_glob", "**/*Api.java")
        self.api_interfaces_globs = api_globs if isinstance(api_globs, list) else [api_globs]
        ctrl_globs = code_paths.get("controllers_glob", "**/*Controller.java")
        self.controllers_globs = ctrl_globs if isinstance(ctrl_globs, list) else [ctrl_globs]
        feat_globs = code_paths.get("feature_tests_glob", "service-test/**/*.feature")
        self.feature_tests_globs = feat_globs if isinstance(feat_globs, list) else [feat_globs]
        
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
        for glob_pattern in self.api_interfaces_globs + self.controllers_globs:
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
            # Support both: @PostMapping("/path") and @PostMapping(path = "/path", ...)
            # Use re.DOTALL to handle multi-line annotations
            pattern = rf'{re.escape(annotation)}\s*\(\s*(?:(?:value|path)\s*=\s*)?"([^"]+)"'
            for match in re.finditer(pattern, content, re.DOTALL):
                sub_path = match.group(1)
                
                # Find the method name on the next non-empty line after the annotation
                rest_of_content = content[match.end():]
                method_name = self._extract_method_name(rest_of_content)
                
                if method_name:
                    # Combine base_path and sub_path
                    full_path = self._combine_paths(base_path, sub_path)

                    # Extract method body snippet for code context
                    snippet = self._extract_method_body(content, method_name)
                    
                    apis.append({
                        "path": full_path,
                        "method": http_method,
                        "source_file": str(java_file.relative_to(self.repo_path)),
                        "handler_method": method_name,
                        "base_path": base_path,
                        "code_snippet": snippet,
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
        # Pattern: @RequestMapping("/path") or @RequestMapping(value="/path") or @RequestMapping(path="/path")
        pattern = r'@RequestMapping\s*\(\s*(?:(?:value|path)\s*=\s*)?"([^"]+)"'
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

    def _extract_method_body(self, content: str, method_name: str, max_lines: int = 40) -> str:
        """Extract the method body for a given method name.

        Returns up to max_lines of the method body (from signature to closing brace).
        This gives LLM context about what the handler actually does.
        """
        # Find the method signature
        pattern = rf'(?:public|protected|private)?\s+\w+(?:<[^>]+>)?\s+{re.escape(method_name)}\s*\('
        match = re.search(pattern, content)
        if not match:
            return ""

        # Find the opening brace of the method
        start = match.start()
        brace_pos = content.find("{", match.end())
        if brace_pos == -1:
            return ""

        # Track braces to find method end
        depth = 0
        end = brace_pos
        for i in range(brace_pos, len(content)):
            if content[i] == "{":
                depth += 1
            elif content[i] == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break

        snippet = content[start:end]
        # Truncate to max_lines
        lines = snippet.split("\n")
        if len(lines) > max_lines:
            lines = lines[:max_lines] + ["    // ... (truncated)"]
        return "\n".join(lines)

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
        for glob_pattern in self.feature_tests_globs:
            for feature_file in sorted(self.repo_path.glob(glob_pattern)):
                scenarios = self._parse_feature_file(feature_file)
                all_scenarios.extend(scenarios)
        
        return all_scenarios

    def _parse_feature_file(self, feature_file: Path) -> list[dict[str, Any]]:
        """Parse a single Karate .feature file.

        Uses two-pass approach:
        1. First pass: collect API paths from @ignore (reusable) scenarios
        2. Second pass: for non-@ignore scenarios, extract direct paths or resolve
           via call read('reusable.feature@scenarioName=...') references

        Args:
            feature_file: Path to .feature file

        Returns:
            List of scenario dicts (only non-@ignore scenarios)
        """
        try:
            content = feature_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return []

        lines = content.split("\n")

        # ── Pass 1: collect (path, method) from @ignore scenarios ──
        reusable_map: dict[str, tuple[str | None, str | None]] = {}
        self._collect_reusable_scenarios(lines, feature_file, reusable_map)

        # Also load reusable maps from sibling reusable*.feature files
        parent_dir = feature_file.parent
        for sibling in parent_dir.glob("reusable*.feature"):
            if sibling == feature_file:
                continue
            try:
                sib_lines = sibling.read_text(encoding="utf-8").split("\n")
                self._collect_reusable_scenarios(sib_lines, sibling, reusable_map)
            except (OSError, UnicodeDecodeError):
                pass

        # ── Pass 2: build scenario list for non-@ignore scenarios ──
        scenarios = []
        i = 0
        while i < len(lines):
            line = lines[i].strip()

            if line.startswith("Scenario:"):
                scenario_name = line[len("Scenario:"):].strip()

                tags = []
                j = i - 1
                while j >= 0 and lines[j].strip().startswith("@"):
                    for tag in lines[j].strip().split():
                        if tag.startswith("@"):
                            tags.append(tag)
                    j -= 1

                if "@ignore" in tags:
                    i += 1
                    continue

                api_path = None
                method = None
                called_reusable_key = None

                k = i + 1
                while k < len(lines):
                    body_line = lines[k].strip()

                    if body_line.startswith("Scenario:") or body_line.startswith("Feature:"):
                        break

                    # Direct path extraction
                    if not api_path and "path " in body_line and "'" in body_line:
                        path_match = re.search(r"path\s+'([^']+)'", body_line)
                        if path_match:
                            api_path = path_match.group(1)

                    # Inline URL: fprtckt.host + '/pricing/...'
                    if not api_path and "host" in body_line and "'" in body_line:
                        url_match = re.search(r"host\s*\+\s*'([^']+)'", body_line)
                        if url_match:
                            api_path = url_match.group(1)

                    # Direct method extraction
                    if not method and "method " in body_line:
                        method_match = re.search(r"method\s+(\w+)", body_line)
                        if method_match:
                            method = method_match.group(1).upper()

                    # Resolve via call read('file@scenarioName=xxx')
                    if not api_path and "call read(" in body_line:
                        ref_match = re.search(
                            r"call\s+read\(\s*'([^']+\.feature)(?:@scenarioName=([^']+))?'\s*\)",
                            body_line,
                        )
                        if ref_match:
                            ref_file = ref_match.group(1)
                            ref_scenario = ref_match.group(2)
                            # Build lookup key
                            if ref_file.startswith("../"):
                                ref_path = (parent_dir / ref_file).resolve()
                            else:
                                ref_path = (parent_dir / ref_file).resolve()
                            key = f"{ref_path}::{ref_scenario}" if ref_scenario else str(ref_path)
                            if key in reusable_map:
                                rpath, rmethod = reusable_map[key]
                                if rpath:
                                    api_path = api_path or rpath
                                if rmethod:
                                    method = method or rmethod

                    k += 1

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

    def _collect_reusable_scenarios(
        self,
        lines: list[str],
        feature_file: Path,
        reusable_map: dict[str, tuple[str | None, str | None]],
    ) -> None:
        """Collect API path/method from @ignore scenarios into reusable_map.

        Keys are "{resolved_file_path}::{scenario_name}" for named scenarios,
        or just "{resolved_file_path}" for unnamed.
        """
        resolved = str(feature_file.resolve())
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if line.startswith("Scenario:"):
                scenario_name = line[len("Scenario:"):].strip()
                tags = []
                j = i - 1
                while j >= 0 and lines[j].strip().startswith("@"):
                    for tag in lines[j].strip().split():
                        if tag.startswith("@"):
                            tags.append(tag)
                    j -= 1

                if "@ignore" not in tags:
                    i += 1
                    continue

                api_path = None
                method = None
                k = i + 1
                while k < len(lines):
                    body_line = lines[k].strip()
                    if body_line.startswith("Scenario:") or body_line.startswith("Feature:"):
                        break
                    if not api_path and "path " in body_line and "'" in body_line:
                        m = re.search(r"path\s+'([^']+)'", body_line)
                        if m:
                            api_path = m.group(1)
                    if not api_path and "host" in body_line and "'" in body_line:
                        m = re.search(r"host\s*\+\s*'([^']+)'", body_line)
                        if m:
                            api_path = m.group(1)
                    if not method and "method " in body_line:
                        m = re.search(r"method\s+(\w+)", body_line)
                        if m:
                            method = m.group(1).upper()
                    k += 1

                key = f"{resolved}::{scenario_name}"
                reusable_map[key] = (api_path, method)
                # Also store by @scenarioName tag for Karate call resolution
                for tag in tags:
                    if tag.startswith("@scenarioName="):
                        tag_name = tag[len("@scenarioName="):]
                        reusable_map[f"{resolved}::{tag_name}"] = (api_path, method)
                # Also store without scenario name for simple lookups
                if resolved not in reusable_map:
                    reusable_map[resolved] = (api_path, method)

            i += 1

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

    def get_code_context(
        self, focus_apis: list[str] | None = None,
    ) -> dict[str, Any]:
        """Produce a code context dict suitable for enhanced AC extraction.

        Combines API discovery, coverage mapping, and gap analysis into a
        single dict that can be passed to ac_extractor.extract_acs_with_code_context().
        Includes code snippets for each handler so LLM understands the business logic.

        Args:
            focus_apis: When provided, restrict the returned context to API
                paths in this list. Membership is checked by exact path match
                first, then by substring (so caller can pass e.g.
                ``["agent-fare-protector"]`` and pick up any matching paths).
                When None, return the full inventory (back-compat behavior).
        """
        report = self.generate_gap_report()

        # Discover APIs with code snippets
        apis = self.discover_apis()
        api_lookup = {a["path"]: a for a in apis}

        all_apis = []

        # Add gaps with code snippets
        for g in report["gaps"]:
            api_info = api_lookup.get(g["path"])
            snippet = api_info.get("code_snippet", "") if api_info else ""
            all_apis.append({
                "method": g["method"],
                "path": g["path"],
                "handler_method": g["handler_method"],
                "source_file": g["source_file"],
                "code_snippet": snippet,
            })

        # Add tested APIs with code snippets
        for t in report["tested"]:
            api_info = api_lookup.get(t["path"])
            if api_info:
                all_apis.append({
                    "method": t["method"],
                    "path": t["path"],
                    "handler_method": api_info["handler_method"],
                    "source_file": t["source_file"],
                    "code_snippet": api_info.get("code_snippet", ""),
                })

        coverage_block = [{
            "api_path": t["path"],
            "scenario_count": t["scenario_count"],
            "scenarios": t["scenarios"],
        } for t in report["tested"]]
        gaps_block = [{
            "method": g["method"],
            "path": g["path"],
            "handler_method": g["handler_method"],
        } for g in report["gaps"]]

        if focus_apis:
            keep = _focus_filter(focus_apis)
            all_apis = [a for a in all_apis if keep(a["path"])]
            coverage_block = [c for c in coverage_block if keep(c["api_path"])]
            gaps_block = [g for g in gaps_block if keep(g["path"])]

        return {
            "apis": all_apis,
            "coverage": coverage_block,
            "gaps": gaps_block,
        }
