"""Payload sample picker — read wiremock mappings as real request/response examples.

This is the *context-only* downgrade of the wiremock-poc work: we never
replay these mappings, we just feed a small number of (request, response)
pairs to the AC extractor LLM so it sees the actual shape and naming
conventions of a real call.

WireMock mapping shape (relevant fields)
----------------------------------------
- ``request.url`` or ``request.urlPath`` or ``request.urlPattern`` — the
  endpoint that was hit.
- ``request.method`` — HTTP method.
- ``request.bodyPatterns[0].equalToJson`` — request body as a JSON string.
- ``response.body`` — response body (string) OR
  ``response.bodyFileName`` — sibling file under ``recordings/__files/``.

For the V1 picker we keep it dumb: read every mapping eagerly into a list
of indexed entries, then ``pick(api_path, method, n)`` returns matches by
substring on ``api_path`` and exact-or-empty match on ``method``.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Sample:
    """One real-traffic example pulled from a WireMock mapping."""

    source: str          # relative path of the mapping file
    method: str          # GET / POST / ...
    url: str             # request.url / urlPath / urlPattern
    request_body: Any | None
    response_status: int | None
    response_body: Any | None

    def to_prompt_dict(self, *, max_chars: int = 1200) -> dict[str, Any]:
        """Compact, prompt-friendly representation.

        Truncates request/response bodies to ``max_chars`` so a single
        large mapping (some response bodies in fpr-fprtckt exceed 50 KB)
        doesn't blow the token budget.
        """
        return {
            "source": self.source,
            "method": self.method,
            "url": self.url,
            "request": _truncate(self.request_body, max_chars),
            "response_status": self.response_status,
            "response": _truncate(self.response_body, max_chars),
        }


@dataclass
class PayloadSampleStore:
    """Loads WireMock mappings + recordings as a flat list of :class:`Sample`."""

    mappings_dir: Path
    recordings_dir: Path | None = None
    _samples: list[Sample] = field(default_factory=list, init=False, repr=False)
    _loaded: bool = field(default=False, init=False, repr=False)

    @classmethod
    def from_domain_context(
        cls,
        domain_context: dict[str, Any],
        *,
        project_root: Path,
    ) -> "PayloadSampleStore | None":
        cfg = (domain_context or {}).get("payload_samples") or {}
        mappings = cfg.get("mappings_dir")
        if not mappings:
            return None
        mappings_path = (project_root / mappings).expanduser()
        recordings = cfg.get("recordings_dir")
        recordings_path = (
            (project_root / recordings).expanduser() if recordings else None
        )
        if not mappings_path.exists():
            return None
        return cls(mappings_dir=mappings_path, recordings_dir=recordings_path)

    # ─────────────────────── public ───────────────────────

    def pick(
        self, api_path: str, method: str | None = None, *, max_samples: int = 2,
    ) -> list[Sample]:
        """Return up to ``max_samples`` samples whose URL matches ``api_path``.

        Match rules:
          - ``api_path`` is treated as a substring (so "/api/pricing/calc"
            matches "/api/pricing/calculate"). Trailing slashes ignored.
          - When ``method`` is given, only that HTTP method is returned.
        """
        self._ensure_loaded()
        if not self._samples:
            return []
        needle = (api_path or "").rstrip("/").lower()
        meth = (method or "").upper()
        out: list[Sample] = []
        for s in self._samples:
            url_l = (s.url or "").rstrip("/").lower()
            if needle and needle not in url_l:
                continue
            if meth and s.method.upper() != meth:
                continue
            out.append(s)
            if len(out) >= max_samples:
                break
        return out

    def all_samples(self) -> list[Sample]:
        self._ensure_loaded()
        return list(self._samples)

    # ─────────────────────── load ───────────────────────

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        for path in sorted(self.mappings_dir.glob("*.json")):
            sample = self._parse_mapping(path)
            if sample is not None:
                self._samples.append(sample)

    def _parse_mapping(self, path: Path) -> Sample | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            log.debug("payload_samples: skip bad json %s", path)
            return None
        req = data.get("request") or {}
        resp = data.get("response") or {}
        url = req.get("url") or req.get("urlPath") or req.get("urlPattern") or ""
        method = (req.get("method") or "").upper() or "ANY"

        request_body = _decode_request_body(req)
        response_body = _decode_response_body(resp, self.recordings_dir)

        return Sample(
            source=str(path.name),
            method=method,
            url=url,
            request_body=request_body,
            response_status=resp.get("status"),
            response_body=response_body,
        )


# ───────────────────── helpers ─────────────────────


def _decode_request_body(req: dict[str, Any]) -> Any | None:
    patterns = req.get("bodyPatterns") or []
    for p in patterns:
        for key in ("equalToJson", "matchesJsonPath", "contains", "equalTo"):
            val = p.get(key)
            if val is None:
                continue
            if key == "equalToJson":
                return _maybe_json(val)
            return val
    return None


def _decode_response_body(
    resp: dict[str, Any], recordings_dir: Path | None,
) -> Any | None:
    if "body" in resp and resp["body"] is not None:
        return _maybe_json(resp["body"])
    body_file = resp.get("bodyFileName")
    if body_file and recordings_dir is not None:
        # WireMock convention is recordings/__files/<bodyFileName>.
        candidates = [
            recordings_dir / "__files" / body_file,
            recordings_dir / body_file,
        ]
        for p in candidates:
            if p.exists():
                try:
                    return _maybe_json(p.read_text(encoding="utf-8"))
                except OSError:
                    return None
    return None


def _maybe_json(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (ValueError, json.JSONDecodeError):
        return value


def _truncate(value: Any, max_chars: int) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        rendered = json.dumps(value, ensure_ascii=False)
    else:
        rendered = str(value)
    if len(rendered) <= max_chars:
        return value if isinstance(value, (dict, list)) else rendered
    return rendered[:max_chars] + "... [truncated]"


__all__ = ["Sample", "PayloadSampleStore"]
