"""Test bootstrapping.

- Forces the three "mock" envs on for every test session so we never
  accidentally hit the real LLM, real GitHub, or real Lark.
- Adds the project root to sys.path so `from tools.test_gen import …`
  works when pytest is invoked with no rootdir tweaks.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

# Default to fully-offline mode for the entire test session. Individual
# tests can override these in-process if they need a different mode.
os.environ.setdefault("POC_FAKE_LLM", "1")
os.environ.setdefault("POC_FAKE_GITHUB", "1")
os.environ.setdefault("POC_USE_FIXTURE_PRD", "1")
