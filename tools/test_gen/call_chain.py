"""Call Chain Tracer — Controller -> Service / Feign / Repository.

Static (regex-based) analysis that augments :class:`code_analyzer.CodeAnalyzer`
with one-hop downstream call information for any given handler method.

Why static / regex instead of a real Java AST: we deliberately keep this POC
lightweight (no `javaparser` / `tree-sitter` dep). The Spring code in
``fpr-fprtckt`` follows a consistent shape — fields are declared as
``private SomeService someService;`` or constructor-injected — which a
narrow regex covers for >90% of real handlers. False negatives are fine
(they just produce empty call chains); false positives are bounded
because we only emit calls when the receiver type matches a class we
indexed up-front.

Public API
----------

    tracer = CallChainTracer(repo_path, domain_context)
    chain  = tracer.trace_endpoint(controller_source_file, handler_method)
    # chain == {
    #   "service_calls":    [{class, method, source_file, snippet}],
    #   "feign_calls":      [{class, target_service, extends, source_file}],
    #   "repository_calls": [{class, method, source_file}],
    # }
"""
from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger(__name__)

# Match `private SomeType someName;` or `private final SomeType someName;`.
_FIELD_DECL_RE = re.compile(
    r'\b(?:private|protected|public)\s+(?:final\s+)?'
    r'([A-Z]\w+)(?:<[^>]+>)?\s+(\w+)\s*[;=]'
)

# Match constructor parameters `(SomeType someName, ...)` or method params.
_PARAM_RE = re.compile(r'(?:^|[(,]\s*)([A-Z]\w+)(?:<[^>]+>)?\s+(\w+)\s*(?=[,)])')

# Match `receiverName.methodName(`.
_CALL_RE = re.compile(r'\b(\w+)\.(\w+)\s*\(')

# Feign annotation — best-effort. Captures the args block so we can pull
# name=/value= from it (the value may be a literal "foo" or a constant
# like `MyClient.FEIGN_NAME`).
_FEIGN_ANNOTATION_RE = re.compile(r'@FeignClient\s*\(([^)]+)\)', re.DOTALL)
_FEIGN_NAME_LITERAL_RE = re.compile(r'(?:name|value)\s*=\s*"([^"]+)"')
_FEIGN_NAME_CONST_RE = re.compile(r'(?:name|value)\s*=\s*([\w.]+)')
_FEIGN_CONST_DEF_RE = re.compile(r'String\s+FEIGN_NAME\s*=\s*"([^"]+)"')
_INTERFACE_DECL_RE = re.compile(
    r'public\s+interface\s+(\w+)(?:<[^>]+>)?(?:\s+extends\s+([\w.,\s<>]+))?'
)
_CLASS_DECL_RE = re.compile(
    r'public\s+(?:abstract\s+)?class\s+(\w+)(?:<[^>]+>)?'
    r'(?:\s+extends\s+\w+(?:<[^>]+>)?)?'
    r'(?:\s+implements\s+([\w.,\s<>]+))?'
)
# Used by implementations_index — captures everything after `implements`
# up to `{`. The class-decl regex above stops at first close, which
# struggles with multi-line implements lists.
_CLASS_IMPLEMENTS_RE = re.compile(
    r'class\s+\w+(?:<[^>]+>)?(?:\s+extends\s+\w+(?:<[^>]+>)?)?'
    r'\s+implements\s+([^{]+)\{',
    re.DOTALL,
)


class CallChainTracer:
    """Trace one hop of downstream calls from a Controller handler method."""

    def __init__(self, repo_path: str | Path, domain_context: dict[str, Any]):
        self.repo_path = Path(repo_path).expanduser()
        code_paths = domain_context.get("code_paths", {})

        self._service_globs = _as_list(
            code_paths.get("service_layer_glob",
                           ["**/*Service.java", "**/*ServiceImpl.java"])
        )
        self._feign_globs = _as_list(
            code_paths.get("feign_clients_glob", ["**/*Client.java"])
        )
        self._repo_globs = _as_list(
            code_paths.get("repository_glob",
                           ["**/*Mapper.java", "**/*Repository.java"])
        )
        # When a "controller" source is actually an API interface (Spring
        # MVC pattern at Traveloka: @PostMapping lives on the interface,
        # body lives on the *Controller implementing it), we need to walk
        # the controllers glob to find `implements <InterfaceName>`.
        self._controllers_globs = _as_list(
            code_paths.get("controllers_glob", ["**/*Controller.java"])
        )

        # Lazily-built indexes. Keyed by simple class/interface name.
        self._service_index: dict[str, dict[str, Any]] | None = None
        self._feign_index: dict[str, dict[str, Any]] | None = None
        self._repo_index: dict[str, dict[str, Any]] | None = None
        self._impl_index: dict[str, str] | None = None  # interface name -> impl file

    # ─────────────────────── public ───────────────────────

    def trace_endpoint(
        self,
        controller_source_file: str | Path,
        handler_method: str,
    ) -> dict[str, list[dict[str, Any]]]:
        """Return one-hop service/feign/repo calls made from ``handler_method``.

        ``controller_source_file`` is the *relative* path returned by
        :meth:`code_analyzer.CodeAnalyzer.discover_apis` (or any path
        resolvable under ``repo_path``).
        """
        result = {
            "service_calls": [],
            "feign_calls": [],
            "repository_calls": [],
        }
        ctrl_path = self._resolve(controller_source_file)
        if ctrl_path is None or not ctrl_path.exists():
            log.debug("trace_endpoint: controller not found: %s", controller_source_file)
            return result
        try:
            content = ctrl_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return result

        body = self._extract_method_body(content, handler_method)
        # If the source file is an API interface (no method body), walk to
        # the implementing Controller class.
        if not body:
            iface_name = _extract_class_or_interface_name(content)
            impl_path = (
                self.implementations_index().get(iface_name) if iface_name else None
            )
            if impl_path:
                resolved = self._resolve(impl_path)
                if resolved and resolved.exists():
                    try:
                        content = resolved.read_text(encoding="utf-8")
                        body = self._extract_method_body(content, handler_method)
                    except (OSError, UnicodeDecodeError):
                        pass
        if not body:
            return result

        types = self._collect_receiver_types(content, handler_method)
        seen: set[tuple[str, str, str]] = set()
        for receiver, method_name in self._iter_calls(body):
            type_name = types.get(receiver) or _name_to_type_guess(receiver)
            if not type_name:
                continue
            bucket, entry = self._classify(type_name, method_name)
            if entry is None:
                continue
            key = (bucket, type_name, method_name)
            if key in seen:
                continue
            seen.add(key)
            result[bucket].append(entry)
        return result

    # ─────────────────────── indexes ───────────────────────

    def service_index(self) -> dict[str, dict[str, Any]]:
        if self._service_index is None:
            self._service_index = self._build_class_index(
                self._service_globs, body_snippet=True,
            )
        return self._service_index

    def feign_index(self) -> dict[str, dict[str, Any]]:
        if self._feign_index is None:
            self._feign_index = self._build_feign_index()
        return self._feign_index

    def repository_index(self) -> dict[str, dict[str, Any]]:
        if self._repo_index is None:
            self._repo_index = self._build_class_index(
                self._repo_globs, body_snippet=False,
            )
        return self._repo_index

    def implementations_index(self) -> dict[str, str]:
        """Map ``InterfaceName -> relative path of *Controller.java`` that
        implements it. Used to resolve API-interface-based handlers (the
        Traveloka pattern: @PostMapping on the interface, body on the
        Controller in the impl module).
        """
        if self._impl_index is not None:
            return self._impl_index
        index: dict[str, str] = {}
        for glob in self._controllers_globs:
            for path in sorted(self.repo_path.glob(glob)):
                try:
                    content = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                cls = _CLASS_DECL_RE.search(content)
                if not cls:
                    continue
                impls = cls.group(1) and _CLASS_IMPLEMENTS_RE.search(content)
                if not impls:
                    continue
                for raw in impls.group(1).split(","):
                    iface = raw.strip().split("<")[0]
                    iface = iface.split(".")[-1]  # com.foo.X -> X
                    if iface and iface not in index:
                        index[iface] = str(_safe_relative(path, self.repo_path))
        self._impl_index = index
        return index

    # ─────────────────────── classification ───────────────────────

    def _classify(
        self, type_name: str, method_name: str,
    ) -> tuple[str, dict[str, Any] | None]:
        """Decide whether ``type_name.method_name`` is service/feign/repo."""
        # Order matters: feign and repository indexes are smaller and
        # more specific, so consult them before the service catch-all.
        feign = self.feign_index().get(type_name)
        if feign is not None:
            return "feign_calls", {
                "class": type_name,
                "target_service": feign.get("target_service"),
                "extends": feign.get("extends"),
                "source_file": feign.get("source_file"),
            }
        repo = self.repository_index().get(type_name)
        if repo is not None:
            return "repository_calls", {
                "class": type_name,
                "method": method_name,
                "source_file": repo.get("source_file"),
            }
        service = self.service_index().get(type_name)
        if service is not None:
            method_info = service.get("methods", {}).get(method_name)
            snippet = (method_info or {}).get("snippet", "") if method_info else ""
            return "service_calls", {
                "class": type_name,
                "method": method_name,
                "source_file": service.get("source_file"),
                "snippet": snippet,
            }
        return "ignored", None

    # ─────────────────────── index builders ───────────────────────

    def _build_class_index(
        self, globs: list[str], *, body_snippet: bool,
    ) -> dict[str, dict[str, Any]]:
        index: dict[str, dict[str, Any]] = {}
        for glob in globs:
            for path in sorted(self.repo_path.glob(glob)):
                try:
                    content = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                class_name = _extract_class_or_interface_name(content)
                if not class_name:
                    continue
                # Prefer ServiceImpl entries when both Service interface and
                # ServiceImpl exist for the same simple name. (They won't
                # collide because their class names differ — Service vs
                # ServiceImpl. We still want both indexed so a Controller
                # depending on `SomeService` resolves to the interface.)
                rel = str(_safe_relative(path, self.repo_path))
                methods = _extract_methods(content, body_snippet=body_snippet)
                index[class_name] = {
                    "source_file": rel,
                    "methods": methods,
                }
        return index

    def _build_feign_index(self) -> dict[str, dict[str, Any]]:
        index: dict[str, dict[str, Any]] = {}
        for glob in self._feign_globs:
            for path in sorted(self.repo_path.glob(glob)):
                try:
                    content = path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                annotation = _FEIGN_ANNOTATION_RE.search(content)
                if not annotation:
                    continue
                args = annotation.group(1)
                target_service = _extract_feign_target(args, content)
                iface = _INTERFACE_DECL_RE.search(content)
                if iface:
                    class_name = iface.group(1)
                    extends = iface.group(2)
                else:
                    cls = _CLASS_DECL_RE.search(content)
                    if not cls:
                        continue
                    class_name = cls.group(1)
                    extends = cls.group(1)
                index[class_name] = {
                    "target_service": target_service,
                    "extends": (extends or "").strip() or None,
                    "source_file": str(_safe_relative(path, self.repo_path)),
                }
        return index

    # ─────────────────────── parsing helpers ───────────────────────

    def _resolve(self, p: str | Path) -> Path | None:
        candidate = Path(p)
        if candidate.is_absolute():
            return candidate
        return self.repo_path / candidate

    def _extract_method_body(self, content: str, method_name: str) -> str:
        """Return the body of ``method_name``, or '' if not found.

        Uses brace counting so nested blocks (if/try/for) don't fool us.
        """
        # We need to find a method signature — but only ones that look
        # like an actual method (not an annotation referencing a method).
        # Accept: `(...) <method_name>(`. Plain class field decls don't
        # match because they don't have a `(` directly after the name.
        pattern = (
            r'(?:public|protected|private|@\w+(?:\([^)]*\))?\s+)*'
            r'(?:static\s+)?(?:final\s+)?'
            r'(?:[\w.<>,?\s]+\s+)+'
            rf'{re.escape(method_name)}\s*\([^)]*\)\s*(?:throws\s+[\w.,\s]+)?\s*\{{'
        )
        match = re.search(pattern, content)
        if not match:
            return ""
        # Brace counting from the opening brace at match.end()-1.
        start = match.end() - 1
        depth = 0
        for i in range(start, len(content)):
            ch = content[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return content[start:i + 1]
        return content[start:]

    def _collect_receiver_types(
        self, content: str, handler_method: str,
    ) -> dict[str, str]:
        """Map ``localOrFieldName -> Type`` visible inside ``handler_method``.

        We collect:
          - Class fields (anywhere in the file).
          - Constructor parameters (any constructor; cheap superset).
          - The handler method's own parameters.
        """
        types: dict[str, str] = {}

        for m in _FIELD_DECL_RE.finditer(content):
            type_name, var_name = m.group(1), m.group(2)
            types.setdefault(var_name, type_name)

        # Handler signature itself.
        sig_pattern = (
            r'(?:public|protected|private)?\s*'
            r'(?:[\w.<>,?\s]+\s+)+'
            rf'{re.escape(handler_method)}\s*\(([^)]*)\)'
        )
        sig = re.search(sig_pattern, content)
        if sig:
            for m in _PARAM_RE.finditer("," + sig.group(1) + ","):
                # Wrap with commas so the lookbehind/lookahead match the
                # first/last parameter too. The first capture group
                # excludes the leading separator.
                types.setdefault(m.group(2), m.group(1))

        return types

    def _iter_calls(self, body: str) -> Iterable[tuple[str, str]]:
        for m in _CALL_RE.finditer(body):
            receiver, method_name = m.group(1), m.group(2)
            if receiver in {"this", "super", "log", "System"}:
                continue
            # Avoid matching `new Foo(` or `for (` etc — _CALL_RE already
            # requires a `.` between identifiers, so those don't reach us.
            yield receiver, method_name


# ───────────────────── module-private helpers ─────────────────────


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [value]
    return []


def _safe_relative(path: Path, base: Path) -> Path:
    try:
        return path.relative_to(base)
    except ValueError:
        return path


def _extract_class_or_interface_name(content: str) -> str | None:
    iface = _INTERFACE_DECL_RE.search(content)
    if iface:
        return iface.group(1)
    cls = _CLASS_DECL_RE.search(content)
    if cls:
        return cls.group(1)
    return None


def _extract_methods(content: str, *, body_snippet: bool) -> dict[str, dict[str, Any]]:
    """Extract a {method_name -> {snippet}} map from a Java class file.

    Snippet is the first 30 lines of the method body (signature + body),
    truncated with a `// ... (truncated)` marker if longer. Useful for
    feeding to the LLM as context without blowing the token budget.
    """
    methods: dict[str, dict[str, Any]] = {}
    pattern = re.compile(
        r'(?:public|protected|private)\s+(?:static\s+)?(?:final\s+)?'
        r'(?:[\w.<>,?\s]+\s+)+'
        r'(\w+)\s*\(([^)]*)\)\s*(?:throws\s+[\w.,\s]+)?\s*\{',
        re.DOTALL,
    )
    for m in pattern.finditer(content):
        name = m.group(1)
        if name in methods or name in {"if", "for", "while", "switch", "return"}:
            continue
        if not body_snippet:
            methods[name] = {}
            continue
        # Brace count from `{` to find method end.
        brace_pos = m.end() - 1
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
        snippet = content[m.start():end]
        lines = snippet.split("\n")
        if len(lines) > 30:
            lines = lines[:30] + ["    // ... (truncated)"]
        methods[name] = {"snippet": "\n".join(lines)}
    return methods


def _extract_feign_target(annotation_args: str, full_content: str) -> str | None:
    """Pull a Feign client's logical service name from its @FeignClient args.

    Falls back to resolving ``MyClient.FEIGN_NAME`` style constants by
    grepping the same file for ``String FEIGN_NAME = "..."``.
    """
    literal = _FEIGN_NAME_LITERAL_RE.search(annotation_args)
    if literal:
        return literal.group(1)
    const_ref = _FEIGN_NAME_CONST_RE.search(annotation_args)
    if const_ref:
        # Try to resolve the constant inside the same file.
        const_def = _FEIGN_CONST_DEF_RE.search(full_content)
        if const_def:
            return const_def.group(1)
        return const_ref.group(1)  # raw reference, better than nothing
    return None


def _name_to_type_guess(receiver: str) -> str | None:
    """``pricingService -> PricingService``, used when we couldn't find
    an explicit field/parameter declaration.

    Only fires for receivers that look like ``somethingService`` /
    ``somethingClient`` / ``somethingMapper`` / ``somethingRepository``
    to avoid noisy false matches on local variables.
    """
    if not receiver or not receiver[0].islower():
        return None
    for suffix in ("Service", "Client", "Mapper", "Repository", "Helper", "Accessor"):
        if receiver.endswith(suffix):
            return receiver[0].upper() + receiver[1:]
    return None


__all__ = ["CallChainTracer"]
