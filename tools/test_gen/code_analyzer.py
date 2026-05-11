"""Code Analyzer — API Discovery.

Scans Java source files for Spring Boot endpoint annotations to discover
REST APIs. Combines class-level @RequestMapping with method-level mapping
annotations (@PostMapping, @GetMapping, etc.) to build full API paths.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any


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
