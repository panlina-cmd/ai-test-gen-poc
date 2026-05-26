---
name: testgen-fprtckt
description: Generates COMPLETE integration test packages for the fprtckt Flight Pricing service — including rule setup, call chain analysis, preconditions, Karate feature files, request/expect JSONs, and test infrastructure data. Use when asked to generate tests for a fprtckt PR, create test specs, or produce Karate feature files for flight pricing endpoints.
metadata:
  author: pan.lina
  version: "2.0.0"
  domain: flight-pricing
  triggers: testgen, test generation, generate test, create test spec, fprtckt test, karate test, integration test, service test
  role: specialist
  scope: test-generation
  output-format: yaml+feature+rules+expect
  related-skills: test-master, java-architect, api-designer
---

# fprtckt Test Generation Skill (v2)

Generates **production-ready** integration test packages for the fprtckt (Flight Pricing) service — not just feature files, but the FULL test infrastructure: rules, expected responses, call chain docs, and preconditions.

## When to Use

- Generate integration tests from a PR diff
- Create test specs for new/modified pricing endpoints
- Produce Karate `.feature` files with proper JSON-RPC request bodies
- Review and refine existing AI-generated test specs

## Core Workflow

1. **Analyze PR** — Read the PR diff to understand what changed
2. **Trace Call Chain** — Map the code path: Handler → Service → Component → Cache/DB/Downstream
3. **Identify Rules** — Determine which pricing rules must exist for the test scenarios to work
4. **Collect Context** — Read controllers, services, existing tests, request samples
5. **Generate Full Test Package** — Produce ALL artifacts (see Output section)
6. **Self-Review** — Validate completeness: every scenario has rule + request + expect + precondition
7. **Output** — Write files to correct directory structure

## Domain Knowledge

### fprtckt Service Overview

- **Type:** Java/Spring Boot backend API service for flight pricing
- **Protocol:** JSON-RPC 2.0 (most endpoints) + REST (some)
- **Key Endpoints:**
  - `POST /calculate/connecting/agentfare` — Calculate agent fares (main pricing endpoint)
  - `POST /calculate/connecting` — Calculate connecting fares
  - `POST /calculate/bundling` — Calculate bundling pricing
  - `POST /calculate/ticket-option-basic-inventory` — Ticket option pricing
  - `POST /pricing/ncrules` — NC rules pricing (REST)
  - `POST /pricing/recalculate` — Recalculate pricing (REST)

### Pricing Rules System

Rules are JSON files loaded from S3 (LocalStack in tests). A rule is keyed by:
```
{profileGroup}.{profileType}.{productType}.{profileName}.{currency}
```
Example key pattern: `TRAVELOKA.{profileType}.{productType}.DEFAULT.{currency}`

Rule structure (generic — adapt fields to the specific feature):
```json
{
  "id": "<rule-key>",
  "profileGroup": "TRAVELOKA",
  "profileType": "<from code>",
  "productType": "<from code>",
  "profileName": "DEFAULT",
  "currency": "<test currency>",
  "enabled": true,
  "rules": [
    {
      "title": "<descriptive name matching the test scenario>",
      "enabled": true,
      "conditions": {
        "routeCriteria": [["<origin>", "<destination>"]],
        "dateCriteria": [[]],
        "otherCriteria": [],
        "userProfilingCriteria": [],
        "experimentCriteria": []
      },
      "adjustment": {
        "defaultTreatment": {
          "tieredRules": [
            {
              "minPriceRange": {"code": "<currency>", "value": 0.0},
              "maxPriceRange": {"code": "<currency>", "value": 999999999.0},
              "adjustmentPctFromBaseCalculation": "<from design doc or code>",
              "adjustmentOffset": {"code": "<currency>", "value": 0.0},
              "maxMarkup": {"code": "<currency>", "value": "<from design doc>"}
            }
          ]
        }
      }
    }
  ]
}
```

**IMPORTANT:** The `conditions` and `adjustment` fields vary by feature. Always check the actual code/PR for the real field names. Some features use different adjustment types (e.g., `spreadType`, `discountType`, `markupType`). Discover the actual structure from code — never copy from examples blindly.

Rules are stored at:
```
service-test/service/fprtckt/test-infrastructure/data/localstack/s3/
├── fpr-fprncr-ncrules-ap-southeast-1-354767975881-1261884dfe321f69/
│   └── fpc.{ruleType}Rules/{ruleKey}.json
└── fpr-fprtckt-rules-ap-southeast-1-354767975881-33d205784a0c10e1/
    └── fpc.{dataType}/{key}.json
```

### Call Chain Pattern

Every pricing request follows this chain:
```
HTTP Request
  → Handler/Controller (validates input, extracts profileKey)
    → Service (orchestrates business logic)
      → Rule Matcher (loads rules from S3/cache, matches conditions)
        → Calculator (applies tieredRules adjustment)
          → Cache (Redis: read/write intermediate results)
            → Downstream Services (via HTTP: inventory, experiment, etc.)
```

### Pricing Domain Invariants

- `totalFare = baseFare + tax + surcharge + serviceFee`
- `fare > 0` for all valid inputs
- Same input produces same output (idempotent)
- Campaign discount applies only when ALL configured conditions match
- Route matching is direction-sensitive (CGK→SIN ≠ SIN→CGK)
- Tiered rules: `adjustmentPctFromBaseCalculation` × baseFare + `adjustmentOffset`
- MaxMarkup caps the total adjustment

### Key Concepts

fare, tax, surcharge, currency, route, pax (passenger), subclass, tripType (OW/RT), searchForm, routeN, campaign, discount, profileGroup, productType, summaryTrayId, ticketOptionsType (NONE/UPSELL)

## Output Artifacts (ALL REQUIRED)

A complete test package MUST include ALL of the following:

### 1. Test Flow Document (`test-flow.md`)

Documents the test execution flow, preconditions, and call chain:

```markdown
# Test Flow: {Feature Name from PR/PRD}

## Call Chain
Request → {Handler}.{method}()
  → {Service}.{method}()
    → {Component/Calculator}.{method}()
      → {DataSource}.{operation}() // e.g., Redis, S3, downstream HTTP
      → {Result assembly}

## Preconditions
1. **Rule Required:** `fpc.{ruleType}Rules/{ruleKey}.json`
   - Must have `enabled: true`
   - Must have condition matching test inputs (route, date, etc.)
2. **State:** {Any required pre-existing state — cache entries, prior API calls, etc.}
3. **Config:** {Feature flags or config required — discover from code}

## Test Execution Order
{If scenarios are stateful (e.g., one writes cache that another reads):}
1. `{scenario_that_writes_state}` — sets up shared state
2. `{scenario_that_reads_state}` — depends on state from #1

{If scenarios are independent: "All scenarios are independent and can run in any order."}

## Dependencies
- LocalStack S3 (rules)
- {Other dependencies discovered from code: Redis, downstream services, etc.}
```

### 2. Rule Files (`rules/{ruleKey}.json`)

Pricing rules required for the tests to pass. **Discover the actual rule structure from:**
1. The PR diff (what rule fields does the code read?)
2. Existing rule files in `test-infrastructure/data/localstack/s3/`
3. The service/component code that loads and matches rules

```json
{
  "id": "<ruleKey — discovered from code>",
  "profileGroup": "TRAVELOKA",
  "productType": "<from code>",
  "currency": "<test currency>",
  "enabled": true,
  "rules": [
    {
      "title": "<matches the test scenario being exercised>",
      "enabled": true,
      "conditions": {
        "<condition fields from code — routeCriteria, dateCriteria, etc.>"
      },
      "adjustment": {
        "<adjustment fields from code — varies by feature type>"
      }
    }
  ]
}
```

**Rule file naming:** Follow existing patterns in the S3 directory. Look at how similar features name their rule files.

### 3. Karate Feature File (`{feature}.feature`)

Uses `Scenario Outline` with Examples table (matches QA's existing pattern):

```gherkin
@fprtckt @ai-generated @pr-{number}
Feature: {Feature Name from PRD/PR} — PR #{number}

  Background:
    * url fprtcktHost
    * def host = fprtckt.host

  Scenario Outline: <testCase> — <description>
    * def request_json = read('<testCase>/request.json')
    * def expected_json = read('<testCase>/expect.json')
    * call read('../../../extensiveReusable.feature') {host: '#(host)', path: '<endpoint-path>', request_json: '#(request_json)', expected_json: '#(expected_json)'}
    Examples:
      | testCase                  | description                                          |
      | <discovered_scenario_1>  | <what this scenario tests — from dimension matrix>   |
      | <discovered_scenario_2>  | <boundary/negative/integration test description>     |
      | ...                      | ...                                                  |
```

**Key points:**
- `<endpoint-path>` must be one of the valid fprtckt endpoints (e.g., `/calculate/connecting/agentfare`)
- Test case names should be descriptive camelCase reflecting the scenario
- Generate test cases from the **dimension matrix** (see below), not from examples in this skill

### 4. Request JSONs (`{testCase}/request.json`)

Full request body with realistic data. **MUST be discovered from:**
1. `wiremock-poc/mappings/` — real recorded requests for the target endpoint
2. `wiremock-poc/recordings/seeds/` — actual request payloads
3. Code: handler/controller that deserializes the request

Structure varies by endpoint. Common top-level fields for pricing endpoints:
```json
{
  "searchSpec": {
    "currentTimeMillis": "<realistic timestamp>",
    "userInterface": "DESKTOP_WEB",
    "searchSpecSeatPublishedClass": "<cabin class>",
    "searchSpecCurrency": "<currency code>",
    "numberOfSeats": {"numAdults": 1, "numChildren": 0, "numInfants": 0},
    "tripType": "<OW or RT>",
    "locale": "<locale>"
  },
  "processingSpec": {
    "profileFunnelSpec": {
      "groupType": "TRAVELOKA",
      "productType": "<from rule key>"
    },
    "sourceFunnel": "SEARCH"
  },
  "searchResultPerConnecting": ["<... actual search result structure from samples ...>"],
  "conversionTableId": -1
}
```

**CRITICAL:** Do NOT copy this template verbatim. Each endpoint has its own request schema. Always check real samples from wiremock recordings or the code's DTO/Request class definition. Modify fields to match the specific test scenario (different routes, pax counts, currencies, etc.).

### 5. Expected Response JSONs (`{testCase}/expect.json`)

**Full response match** (not just `> 0`). Use Karate's fuzzy markers where dynamic.

**How to determine expected values:**
1. If the rule says `adjustmentPct = 1.05` and baseFare = 1000000 → expected = 1050000
2. If design doc gives a formula → calculate the expected output for your test input
3. For dynamic/timing fields → use fuzzy markers
4. For fields you can't predict → use `"#notnull"` or `"#number"`

```json
{
  "connectingFareList": [
    {
      "agentFare": {
        "adultFare": "<calculated from rule + input>",
        "childFare": "#number",
        "infantFare": "#number",
        "currency": "<test currency>"
      },
      "debugInfo": {
        "<feature-specific debug section>": {
          "<relevant calculation metadata — discovered from code>"
        }
      }
    }
  ]
}
```

Use these Karate fuzzy markers in expect.json:
- `"#number"` — any number
- `"#string"` — any string
- `"#notnull"` — present and not null
- `"#present"` — field exists
- `"#ignore"` — don't check this field
- `"#? _ > 0"` — number greater than 0
- `"#? _.length > 0"` — array/string not empty

**Response structure varies by endpoint.** Always check:
1. The Response DTO class in code
2. Real responses in `wiremock-poc/__files/` or `wiremock-poc/recordings/seeds/`
3. Existing expect.json files in `service-test/` for the same endpoint

### 6. Test Summary Table (`summary.md`)

Quick-reference for reviewers:

```markdown
| # | Test Case | Rule Key | Precondition | Expected Behavior | Priority |
|---|-----------|----------|--------------|-------------------|----------|
| 1 | <scenario_name> | <rule key used> | <what must be true before> | <expected outcome with values> | P0 |
| 2 | <scenario_name> | <rule key used> | <precondition> | <expected outcome> | P0 |
| 3 | <negative_case> | <rule key or "none"> | <setup> | <expected failure/fallback> | P1 |
```

Priority guidelines:
- **P0:** Core happy path + critical business rules (must never regress)
- **P1:** Boundary values, edge cases, cap/floor enforcement
- **P2:** Cross-cutting (multi-currency, multi-pax, different locales)
- **P3:** Rare scenarios, disabled rules, backward compatibility

## Output Directory Structure

```
service-test/src/test/java/fprtckt/ai-generated/pr-{number}/
├── test-flow.md                         ← Call chain + preconditions + execution order
├── summary.md                           ← Quick reference table
├── fprtckt.feature                      ← Karate feature (Scenario Outline)
├── rules/                               ← Rule JSONs to load into LocalStack S3
│   └── {ruleType}/{ruleKey}.json
├── {testCase1}/
│   ├── request.json
│   └── expect.json
├── {testCase2}/
│   ├── request.json
│   └── expect.json
└── ...
```

## Generation Rules

### MUST DO
- Read the actual PR diff to understand what changed
- **Trace the full call chain** from handler to downstream
- **Identify and generate rule files** needed for each test case
- **Generate expect.json with full response match** (use fuzzy markers for dynamic fields only)
- **Use Scenario Outline + Examples table** pattern (not individual Scenarios)
- **Document preconditions** (Redis state, rule existence, config flags)
- **Document execution order** if scenarios are stateful
- Look at existing tests in `service-test/` for style reference
- Look at real request samples in `wiremock-poc/recordings/` or `wiremock-poc/mappings/`
- Generate at least: 3 positive + 2 negative + 2 boundary per modified endpoint
- Use actual field names from the codebase (not guessed)
- Tag features with `@fprtckt @ai-generated @pr-{number}`
- **Calculate expected values** — don't just assert `> 0`. If rule says `adjustmentPct = 1.05` and baseFare = 1000000, then expected = 1050000

### MUST NOT
- Generate tests without corresponding rule files
- Use vague assertions like `> 0` when the exact value is calculable
- Guess request body structure without checking existing samples or code
- Generate tests for endpoints not affected by the PR
- Skip precondition documentation
- Produce standalone Scenarios when Scenario Outline fits better
- Ignore execution order dependencies (e.g., cache write before read)

## Test Dimension Matrix (CRITICAL)

DO NOT generate tests linearly by "feature flow". Instead, apply a **dimension matrix** approach — systematic cartesian product of test variables discovered from the PR/design doc.

### Methodology

For each modified feature, identify these dimension types from code/design and generate tests across their combinations:

```
Test Cases = {Calculation Path} × {Method/Type} × {Boundary Values} × {Input Variations} × {Pax/User Type}
```

### How to Discover Dimensions

1. **Read the PR diff** — find `if/else`, `switch`, enum values → these are your **method/type** dimension
2. **Read the design doc** — find parameter ranges, formulas, config options → these are your **boundary** dimension
3. **Read the handler** — find distinct code paths (e.g., separate calculators) → these are your **calculation path** dimension
4. **Read existing tests** — find what pax/user/config combos are tested → these are your **input variation** dimension

### Dimension Discovery Template

For ANY feature, fill in this template:

```
Feature: {name from PR}

Dimension 1 — Calculation Paths:
  (What distinct code paths exist? e.g., path A vs path B, enabled vs disabled)
  - [discover from code: if/else branches, strategy pattern, feature flags]

Dimension 2 — Method/Type (enum or config):
  (What variations does the config support? e.g., fix vs percentage, STATIC vs MARGIN)
  - [discover from code: enum values, switch cases, config options]

Dimension 3 — Numeric Parameter Boundaries:
  (What numeric params exist? For each: min, min+1, mid, max-1, max)
  - [discover from code: validation logic, range checks, constants]

Dimension 4 — Input Variations:
  (What input combinations matter? e.g., pax types, currencies, routes)
  - [discover from existing tests and request samples]

Dimension 5 — Integration Points:
  (What external systems/features interact? e.g., experiment layer, cache, downstream)
  - [discover from code: service calls, cache reads/writes, feature flags]
```

### Boundary Value Analysis (MANDATORY)

For EVERY numeric parameter discovered:
1. Find min/max from code (validation logic, constants, or design doc)
2. Generate tests at: `min`, `min+ε`, `mid`, `max-ε`, `max`
3. Generate negative tests at: `min-ε`, `max+ε` (should fail/fallback)

### Test Category Template

Organize generated tests into these standard groups:

1. **Core Calculation** — per path × per method × per boundary
2. **Admin Tool / Config** — if feature has config UI/API (enable/disable, validation, input ranges)  
3. **Integration** — experiment layer, debug info, cache behavior
4. **Cross-cutting** — multipax, multi-currency, cabin class, backward compat

### Minimum Case Count

A well-tested feature should produce:
- **Core calc:** `paths × methods × boundaries` (typically 15-30 cases)
- **Config/Admin:** 8-15 cases (if admin API exists)
- **Integration:** 2-4 cases
- **Cross-cutting:** 3-6 cases
- **Total target:** 30-50+ cases per feature

### Example: How Dimensions Map to Different Features

**Pricing Markup Feature:**
- Paths: AP (autopilot) vs BP (base price)
- Methods: fix vs percentage
- Boundaries: multiplier 0.00–100.00
- Inputs: pax combos, cabin class
- Integration: experiment layer, debug info

**Campaign Discount Feature:**
- Paths: eligible vs ineligible
- Methods: flat discount vs percentage discount vs tiered
- Boundaries: min order amount, max discount cap, validity dates
- Inputs: route pairs, booking class, user tier
- Integration: coupon service, loyalty points

**Route N Matching Feature:**
- Paths: direct match vs multi-hop vs no match
- Methods: exact route vs wildcard vs regex
- Boundaries: segment count (1, 2, max), priority ordering
- Inputs: origin/destination pairs, airline codes, direction
- Integration: route cache, fallback rules

The AI must DISCOVER the actual dimensions from the PR code — never hardcode or assume them.

## Context Sources (MUST read before generating)

| Source | Path | Contains |
|--------|------|----------|
| Service Architecture | `tools/test_gen/knowledge/fprtckt_architecture.md` | 6-layer architecture, 37 endpoints, call chains |
| Domain Context | `domain-context.yaml` | Key concepts, invariants, API paths, code paths |
| NC Rules System Prompt | `prompts/system-prompt.md` | NC pricing rules calculation logic |
| Real Request Samples | `wiremock-poc/mappings/` and `wiremock-poc/recordings/` | Actual request/response JSON |
| Existing Karate Tests | `service-test/src/test/java/fprtckt/` (in fpr-fprtckt repo) | Style reference |
| Existing Rules | `service-test/service/fprtckt/test-infrastructure/data/localstack/s3/` | Rule file format reference |
| Reusable Feature | `service-test/src/test/java/extensiveReusable.feature` | Test execution helper (call pattern) |

### How to Use Context

1. **Read `fprtckt_architecture.md`** — understand which layers the PR touches
2. **Read `domain-context.yaml`** — get invariants, key concepts
3. **Read PR diff** — `gh pr diff {number} --repo traveloka/fpr-fprtckt`
4. **Trace the call chain** — follow the code from handler → service → calculator
5. **Find existing rules** — look at `test-infrastructure/data/localstack/s3/` for format reference
6. **Find request samples** — grep `wiremock-poc/mappings/` for the affected endpoint
7. **Check existing tests** — look at how similar endpoints use Scenario Outline + Examples

## PRD & Design Doc Analysis

When a PR references a PRD or design document:

1. **Extract testable behaviors** as numbered ACs
2. **Identify pricing rules** mentioned in design → generate rule JSONs
3. **Map PRD concepts to code** — find Controller → Service → Component chain
4. **Identify state dependencies** — what must be cached/stored before the test
5. **Calculate expected values** from the formulas in the design doc
6. **Generate boundary cases** from PRD constraints (min/max caps, multiplier ranges)

## Integration with test-master Skill

This skill complements `test-master`:
1. `testgen-fprtckt` provides domain context, rule system, output format
2. `test-master` provides testing methodology, coverage analysis, quality gates

## Execution Modes

### Manual
```bash
copilot -p "Use testgen-fprtckt skill to generate COMPLETE test package for PR #1610. Include rules, expect.json, call chain, preconditions." --allow-all --add-dir ~/IdeaProjects/fpr-fprtckt
```

### Via Lark Bot
```
@testgen genspec --engine copilot --prd <url> --design <url> --pr <pr_url>
```
