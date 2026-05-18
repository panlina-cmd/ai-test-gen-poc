# Runtime Verification Layer — Design Spec

> **Date:** 2026-05-18
> **Scope:** Add Meta TestGen-LLM style runtime verification to ai-test-gen-poc
> **Approach:** Strategy D — Regression Guard + Property-based Assertions

---

## 1. Problem Statement

The current ai-test-gen-poc generates Karate tests from requirements (Lark Task → ACs → .feature files) and applies 3-layer **static** quality filtering (syntax, logic, dedup). However, it has no mechanism to:

1. Verify generated tests actually **run and pass** against the real service
2. Confirm tests produce **deterministic** results (not flaky)
3. Measure **coverage improvement** (JaCoCo delta)
4. Validate responses against **business invariants** (property assertions)

This means we cannot confirm whether generated tests are correct — the core concern this design addresses.

---

## 2. Architecture

### 2.1 Position in Pipeline

```
[Existing Pipeline]
  Step 1: AC Extraction (ac_extractor.py)
  Step 2: Test Generation (test_generator.py)
  Step 2.5: Static Quality Filter (quality_filter.py)

[New Layer]
  Step 3: Runtime Verification (runtime_verifier.py) ← NEW
    ├── 3a. Environment Bootstrap
    ├── 3b. Baseline Coverage Collection
    ├── 3c. Test Execution (per generated test)
    ├── 3d. Determinism Check (re-run)
    ├── 3e. Coverage Delta Calculation
    ├── 3f. Property/Invariant Validation
    └── 3g. Result Classification

[Existing]
  Step 4: PR Creation (github_client.py) — only includes verified tests
```

### 2.2 Component Diagram

```
┌──────────────────────────────────────────────────────────┐
│  RuntimeVerifier (orchestrator)                           │
│                                                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐   │
│  │EnvironmentMgr│  │ TestExecutor │  │CoverageDiff  │   │
│  │              │  │              │  │Analyzer      │   │
│  │- docker up   │  │- gradle test │  │- jacoco XML  │   │
│  │- healthcheck │  │- capture resp│  │- line/branch │   │
│  │- docker down │  │- retry logic │  │- diff calc   │   │
│  └──────────────┘  └──────────────┘  └──────────────┘   │
│                                                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐   │
│  │Determinism   │  │ Property     │  │ Result       │   │
│  │Checker       │  │ Validator    │  │ Classifier   │   │
│  │              │  │              │  │              │   │
│  │- run twice   │  │- invariants  │  │- pass/fail   │   │
│  │- diff resp   │  │- domain ctx  │  │- flaky       │   │
│  │- tolerance   │  │- LLM assist  │  │- bug suspect │   │
│  └──────────────┘  └──────────────┘  └──────────────┘   │
└──────────────────────────────────────────────────────────┘
```

---

## 3. Detailed Component Design

### 3.1 EnvironmentManager

**Responsibility:** Start/stop the Docker Compose test infrastructure.

```python
class EnvironmentManager:
    def __init__(self, compose_file: Path, service_port: int = 60021):
        ...

    async def start(self) -> None:
        """docker-compose up -d tested-service; wait for healthcheck."""

    async def stop(self) -> None:
        """docker-compose down."""

    async def is_healthy(self) -> bool:
        """curl http://localhost:{port}/healthcheck"""
```

**Config:** Reuses existing `playback-config.yml` from `service-test/service/fprtckt/test-infrastructure/`.

**Startup flow:**
1. `docker-compose -f playback-config.yml up -d tested-service`
2. Poll healthcheck endpoint until ready (max 5 min timeout)
3. On timeout → abort verification, report infra failure

### 3.2 TestExecutor

**Responsibility:** Run individual Karate test cases against the live service.

```python
class TestExecutor:
    def __init__(self, service_test_dir: Path, env: str = "stgLocal"):
        ...

    async def run_single_test(self, feature_path: str, scenario_name: str) -> ExecutionResult:
        """Run one scenario, return result + captured response."""

    async def run_baseline(self, existing_tests_tag: str = "@fprtckt") -> CoverageReport:
        """Run existing tests to establish baseline coverage."""
```

**Execution strategy:**
- Uses `gradlew test` with Karate options targeting specific feature file
- Environment set to `stgLocal` (Docker Compose local environment)
- Captures: exit code, stdout/stderr, response JSON, execution time

**ExecutionResult shape:**
```python
@dataclass
class ExecutionResult:
    passed: bool
    response_json: dict | None
    error_message: str | None
    execution_time_ms: int
    karate_report_path: Path | None
```

### 3.3 DeterminismChecker

**Responsibility:** Run each passing test twice, verify identical results.

```python
class DeterminismChecker:
    TOLERANCE_FIELDS = ["timestamp", "requestId", "traceId"]  # fields to ignore in diff

    async def check(self, test_path: str, scenario: str) -> DeterminismResult:
        """Run twice, compare responses ignoring tolerance fields."""
```

**Logic:**
1. Run test → capture `response_1`
2. Wait 1 second
3. Run test → capture `response_2`
4. Deep-diff `response_1` vs `response_2`, ignoring fields in `TOLERANCE_FIELDS`
5. If diff is non-empty → mark as flaky

**Tolerance configuration** (in `domain-context.yaml`):
```yaml
determinism:
  tolerance_fields:
    - "$.timestamp"
    - "$.requestId"
    - "$.traceId"
  max_allowed_diff_ratio: 0.0  # strict by default
```

### 3.4 CoverageDiffAnalyzer

**Responsibility:** Compare JaCoCo coverage before/after adding a test.

```python
class CoverageDiffAnalyzer:
    async def get_baseline_coverage(self) -> CoverageSnapshot:
        """Parse JaCoCo XML from baseline run."""

    async def get_coverage_with_test(self, test_path: str) -> CoverageSnapshot:
        """Parse JaCoCo XML from run including the new test."""

    def compute_delta(self, baseline: CoverageSnapshot, with_test: CoverageSnapshot) -> CoverageDelta:
        """Return line/branch coverage delta."""
```

**CoverageDelta shape:**
```python
@dataclass
class CoverageDelta:
    new_lines_covered: int
    new_branches_covered: int
    total_line_delta_pct: float
    total_branch_delta_pct: float
    newly_covered_classes: list[str]
```

**Filter rule:** A test must cover at least 1 new line OR 1 new branch to pass this filter. Zero delta = duplicate/redundant test → discard.

### 3.5 PropertyValidator

**Responsibility:** Check responses against domain invariants.

```python
class PropertyValidator:
    def __init__(self, domain_context: dict):
        self.invariants = domain_context.get("invariants", [])

    def validate(self, request_json: dict, response_json: dict) -> list[InvariantViolation]:
        """Check all invariants against the response."""
```

**Built-in invariant checks (from domain-context.yaml):**

| Invariant | Implementation |
|-----------|---------------|
| `totalFare = baseFare + tax + surcharge + serviceFee` | Sum fields, compare to totalFare (tolerance ±0.01) |
| `fare > 0 for all valid inputs` | Check all fare/price fields > 0 |
| `same input produces same output` | Handled by DeterminismChecker |
| `campaign discount only when ALL conditions match` | If discount > 0, verify conditions in request match rule |
| `route N matching is direction-sensitive` | If route reversed vs existing test, result should differ |

**Extensible:** Teams add custom invariants in `domain-context.yaml`:
```yaml
invariants:
  - rule: "jsonpath:$.response.totalFare > 0"
    description: "Fare must be positive"
  - rule: "jsonpath:$.response.currency == $.request.params[0].currency"
    description: "Response currency matches request"
```

**On violation:** Test is NOT discarded — it's classified as "potential bug" and included in PR with a `@bug-suspect` tag and explanation comment.

### 3.6 ResultClassifier

**Responsibility:** Final classification of each generated test.

```python
class ResultClassifier:
    def classify(self, exec_result, determinism, coverage_delta, violations) -> TestVerdict:
        ...
```

**Verdict types:**

| Verdict | Criteria | Action |
|---------|----------|--------|
| `VERIFIED` | Passed + deterministic + coverage↑ + no invariant violations | Include in PR as mergeable |
| `BUG_SUSPECT` | Passed + deterministic + invariant violation | Include in PR with `@bug-suspect` tag |
| `FLAKY` | Non-deterministic results | Discard, log for analysis |
| `NO_COVERAGE_GAIN` | Passed but no new coverage | Discard (redundant) |
| `EXECUTION_FAILURE` | Test didn't pass | Discard, log error |
| `INFRA_FAILURE` | Docker/service issue | Retry once, then skip |

---

## 4. Integration with Existing POC

### 4.1 New Files

```
tools/test_gen/
├── runtime_verifier.py          # Orchestrator (new)
├── environment_manager.py       # Docker lifecycle (new)
├── test_executor.py             # Gradle/Karate runner (new)
├── determinism_checker.py       # Run-twice comparison (new)
├── coverage_diff.py             # JaCoCo XML parser + diff (new)
├── property_validator.py        # Invariant checker (new)
├── result_classifier.py         # Verdict assignment (new)
└── models/
    └── verification.py          # Dataclasses for results (new)
```

### 4.2 Modified Files

| File | Change |
|------|--------|
| `service.py` | Add `POST /v1/runs/{id}/verify` endpoint |
| `state_store.py` | Add `verification_status`, `verdicts` fields to run state |
| `github_client.py` | Include verdict labels + invariant violation comments in PR |
| `domain-context.yaml` | Add `determinism` and structured `invariants` sections |
| `quality_filter.py` | Add `runtime` layer entry point (after existing 3 layers) |

### 4.3 API Changes

New endpoint:
```
POST /v1/runs/{id}/verify
  → Triggers runtime verification on generated tests
  → Returns: {verified: [...], bug_suspects: [...], discarded: [...]}
```

Updated flow:
```
/v1/runs → /v1/runs/{id}/confirm → /v1/runs/{id}/verify → /v1/runs/{id}/finalize
```

### 4.4 domain-context.yaml Additions

```yaml
# New sections to add:
runtime_verification:
  compose_file: "service-test/service/fprtckt/test-infrastructure/playback-config.yml"
  service_port: 60021
  healthcheck_path: "/healthcheck"
  startup_timeout_sec: 300
  test_timeout_sec: 60

determinism:
  runs: 2
  tolerance_fields:
    - "$.timestamp"
    - "$.requestId"
    - "$.traceId"
    - "$.debugInfo"

invariants_structured:
  - rule: "response.totalFare > 0"
    applies_to: ["pricing", "calculate"]
    severity: "error"
  - rule: "response.currency == request.params[0].currency"
    applies_to: ["all"]
    severity: "error"
  - rule: "len(response.markupDetails) >= 0"
    applies_to: ["ncrules"]
    severity: "warning"
```

---

## 5. Execution Strategy

### 5.1 Performance Considerations

| Concern | Mitigation |
|---------|-----------|
| Docker startup slow (~2-5 min) | Start once, run all tests, then stop |
| Running all tests for baseline coverage | Cache baseline JaCoCo between runs |
| Per-test coverage measurement expensive | Batch: run baseline → run with all new tests → diff |
| LLM cost for property validation | Use rule-based checks first, LLM only for ambiguous cases |

### 5.2 Optimized Run Order

```
1. docker-compose up (once)
2. Run existing tests → baseline JaCoCo XML (cache if recent)
3. For each generated test:
   a. Run test → pass/fail?
   b. If pass → run again → deterministic?
   c. If deterministic → check invariants
4. Run ALL passing+deterministic tests together → new JaCoCo XML
5. Diff coverage → identify which tests add value
6. Classify all tests
7. docker-compose down
```

This reduces Docker restarts and JaCoCo report generation to minimum.

---

## 6. Output Format

### 6.1 Verification Report (returned by /verify endpoint)

```json
{
  "run_id": "abc-123",
  "verification_status": "completed",
  "environment": {"startup_time_ms": 180000, "healthy": true},
  "results": {
    "verified": [
      {
        "test": "markupNCNewEdgeCase1",
        "verdict": "VERIFIED",
        "coverage_delta": {"new_lines": 12, "new_branches": 3},
        "execution_time_ms": 450
      }
    ],
    "bug_suspects": [
      {
        "test": "markupNCNegativeFareCase",
        "verdict": "BUG_SUSPECT",
        "violations": [{"invariant": "fare > 0", "actual": -500}],
        "execution_time_ms": 380
      }
    ],
    "discarded": [
      {"test": "markupNCDuplicateCase", "verdict": "NO_COVERAGE_GAIN"},
      {"test": "markupNCFlakyCase", "verdict": "FLAKY"}
    ]
  },
  "summary": {
    "total_generated": 8,
    "verified": 3,
    "bug_suspects": 1,
    "discarded": 4,
    "coverage_improvement_pct": 2.3
  }
}
```

### 6.2 PR Content Enhancement

For `VERIFIED` tests:
- Added to feature file Examples table
- `request.json` + `expect.json` (captured golden response) committed
- Tags: `@fprtckt @ai-generated @ai-verified`

For `BUG_SUSPECT` tests:
- Added in a separate section of the PR
- Tags: `@fprtckt @ai-generated @bug-suspect @ignoreAtPRTest`
- PR comment explains which invariant was violated

---

## 7. Configuration & Prerequisites

### 7.1 Required for Local Execution

- Docker + Docker Compose
- Service image built locally (`gradlew :fpc-fprtckt-springboot:dockerPublishLocal`)
- JaCoCo agent configured in tested-service Docker image
- Python 3.11+ with dependencies

### 7.2 New Python Dependencies

```
docker>=7.0
deepdiff>=6.0
lxml>=4.9        # JaCoCo XML parsing
jsonpath-ng>=1.5 # Invariant path evaluation
```

---

## 8. Risks & Mitigations

| Risk | Likelihood | Mitigation |
|------|-----------|-----------|
| Docker env doesn't match CI exactly | Medium | Use same `playback-config.yml` as CI buildspec |
| JaCoCo not enabled in Docker image | Low | Add JaCoCo agent to `install-and-run.sh` |
| Flaky tests due to timing | Medium | Tolerance fields + 2-run check |
| Invariant rules too strict (false positives) | Medium | Start with few invariants, expand over time |
| Long execution time (>30 min) | High | Parallel test execution + cached baseline |

---

## 9. Success Metrics (aligned with Meta's paper)

| Metric | Meta's Result | Our Target |
|--------|--------------|-----------|
| Generated tests that build | 75% | ≥70% (after static filter) |
| Tests that pass reliably | 57% | ≥50% |
| Tests that increase coverage | 25% | ≥20% |
| Engineer acceptance rate | 73% | ≥60% (first iteration) |

---

## 10. Future Extensions

1. **Mutation-guided generation**: Use coverage gaps to tell LLM what to target next
2. **Regression detection**: Run verified tests on PR diffs to catch regressions
3. **CI integration**: Add as CodeBuild step (post-PR, pre-merge gate)
4. **Multi-service**: Generalize EnvironmentManager for other services
