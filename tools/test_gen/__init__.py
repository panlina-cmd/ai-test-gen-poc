"""AI Test Gen POC — service package.

This package implements the focused-design spec at
docs/superpowers/specs/2026-05-08-fprtckt-ai-testing-focused-design.md:
turn a Lark Doc/Wiki PRD into reviewable Karate tests on a Draft PR,
with a refine loop driven by reviewer feedback.

Public entry points:
- service.app          — FastAPI ASGI app (the 6 /v1/runs/* endpoints)
- poc.main             — legacy single-shot CLI (Lark Task → branch + commit)
"""
