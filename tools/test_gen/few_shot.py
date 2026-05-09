"""Few-shot example selector.

Scans a target directory for representative `.feature` files and picks
3-5 to inject into the Step 2 prompt as concrete style guides.

Selection heuristic:
  1. Prefer files containing the canonical service tag (e.g. `@fprtckt`).
  2. Among those, sort by mtime descending (recently modified first).
  3. Pick a diverse subset by file-stem prefix so we don't show 5 copies
     of the same operation.

If the configured `few_shot_dir` is missing (the common case in this
sandbox repo, since the real fpr-fprtckt-aitests checkout doesn't
exist on disk), we fall back to the POC's own `service-test/` tree.
That tree always contains at least the two tests committed in the
2026-05-07 demo, so the prompt always has *something* concrete to cite.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

DEFAULT_FALLBACK_DIR = (
    Path(__file__).resolve().parents[2] / "service-test"
)
DEFAULT_REQUIRED_TAG = "@fprtckt"
DEFAULT_MAX_EXAMPLES = 4


def _expand_path(p: str) -> Path:
    return Path(os.path.expanduser(os.path.expandvars(p)))


def resolve_few_shot_dir(domain_context: dict[str, Any]) -> Path:
    """Pick the directory we'll scan for examples."""
    configured = domain_context.get("few_shot_dir")
    if configured:
        candidate = _expand_path(str(configured))
        if candidate.exists():
            return candidate
    return DEFAULT_FALLBACK_DIR


def select_examples(
    domain_context: dict[str, Any],
    *,
    max_examples: int = DEFAULT_MAX_EXAMPLES,
    required_tag: Optional[str] = None,
) -> list[dict[str, str]]:
    """Return up to `max_examples` few-shot files.

    Each item is `{path: str, content: str, mtime: float}` (relative path
    so the prompt is reproducible regardless of where the repo sits on disk).
    """
    base = resolve_few_shot_dir(domain_context)
    tag = required_tag or domain_context.get("karate_conventions", {}).get(
        "required_tag", DEFAULT_REQUIRED_TAG
    )

    if not base.exists():
        return []

    feature_files = list(base.rglob("*.feature"))
    if not feature_files:
        return []

    # Read once; we need to scan tag content anyway.
    candidates: list[tuple[Path, str, float]] = []
    for p in feature_files:
        try:
            text = p.read_text()
        except OSError:
            continue
        if tag and tag not in text:
            continue
        candidates.append((p, text, p.stat().st_mtime))

    if not candidates:
        # Tag filter was too strict (e.g. no @fprtckt anywhere). Fall back to
        # any feature file under base, sorted by mtime — better something
        # than nothing.
        for p in feature_files:
            try:
                text = p.read_text()
            except OSError:
                continue
            candidates.append((p, text, p.stat().st_mtime))

    candidates.sort(key=lambda t: t[2], reverse=True)

    # Diversity by file-stem prefix (e.g. routeNSign vs searchFormCondition).
    seen_stems: set[str] = set()
    chosen: list[tuple[Path, str, float]] = []
    for p, text, mtime in candidates:
        stem = p.stem.split("-")[0].split("_")[0]
        if stem in seen_stems:
            continue
        seen_stems.add(stem)
        chosen.append((p, text, mtime))
        if len(chosen) >= max_examples:
            break

    # Top up if diversity was overly aggressive.
    if len(chosen) < max_examples:
        for entry in candidates:
            if entry not in chosen:
                chosen.append(entry)
                if len(chosen) >= max_examples:
                    break

    return [
        {
            "path": str(p.relative_to(base.parent) if base.parent in p.parents else p),
            "content": text,
            "mtime": mtime,
        }
        for p, text, mtime in chosen
    ]


def render_examples_block(examples: list[dict[str, str]]) -> str:
    """Format the chosen files as a single prompt-ready block."""
    if not examples:
        return "(no in-repo examples available)"
    blocks: list[str] = []
    for ex in examples:
        blocks.append(
            f"### Example: {ex['path']}\n```gherkin\n{ex['content'].rstrip()}\n```"
        )
    return "\n\n".join(blocks)


__all__ = ["select_examples", "render_examples_block", "resolve_few_shot_dir"]
