---
name: testgen-fprtckt
description: Generates integration test specs for the fprtckt Flight Pricing service. Analyzes PR diffs, understands pricing domain context, generates YAML test specs and Karate .feature files with proper assertions. Use when asked to generate tests for a fprtckt PR, create test specs, or produce Karate feature files for flight pricing endpoints.
metadata:
  author: pan.lina
  version: "1.0.0"
  domain: flight-pricing
  triggers: testgen, test generation, generate test, create test spec, fprtckt test, karate test, integration test, service test
  role: specialist
  scope: test-generation
  output-format: yaml+feature
  related-skills: test-master, java-architect, api-designer
---

# fprtckt Test Generation Skill

Generates high-quality integration test specs for the fprtckt (Flight Pricing) service, producing YAML test specs and Karate `.feature` files.

## When to Use

- Generate integration tests from a PR diff
- Create test specs for new/modified pricing endpoints
- Produce Karate `.feature` files with proper JSON-RPC request bodies
- Review and refine existing AI-generated test specs

## Core Workflow

1. **Analyze PR** — Read the PR diff to understand what changed (new endpoints, modified logic, config changes)
2. **Collect Context** — Gather relevant code: controllers, service implementations, existing tests, request samples
3. **Generate YAML Spec** — Produce a structured test specification with scenarios and assertions
4. **Convert to Karate** — Transform YAML spec into Karate `.feature` files + request JSON
5. **Self-Review** — Validate completeness, assertion quality, and domain correctness
6. **Output** — Write files to the correct directory structure

## Domain Knowledge

### fprtckt Service Overview

- **Type:** Java/Spring Boot backend API service for flight pricing
- **Protocol:** JSON-RPC 2.0 (most endpoints) + REST (some)
- **Key Endpoints:**
  - `POST /calculate/connecting` — Calculate connecting fares (JSON-RPC: `calculateConnectingFare`)
  - `POST /calculate/agentfare` — Calculate agent fares (JSON-RPC: `calculateAgentFare`)
  - `POST /calculate/bundling` — Calculate bundling pricing (JSON-RPC: `calculateBundlingPrice`)
  - `POST /calculate/ticket-option-basic-inventory` — Ticket option pricing (JSON-RPC: `calculateTicketOptionBasicInventoryPricing`)
  - `POST /pricing/ncrules` — NC rules pricing (REST)
  - `POST /pricing/recalculate` — Recalculate pricing (REST)

### Pricing Domain Invariants

- `totalFare = baseFare + tax + surcharge + serviceFee`
- `fare > 0` for all valid inputs
- Same input produces same output (idempotent)
- Campaign discount applies only when ALL configured conditions match
- Route N matching is direction-sensitive (CGK→SIN ≠ SIN→CGK)

### Key Concepts

fare, tax, surcharge, currency, route, pax (passenger), subclass, tripType (OW/RT), searchForm, routeN, campaign, discount

## YAML Test Spec Format

```yaml
version: "1.0"
metadata:
  service: fprtckt
  endpoint: /calculate/connecting
  pr_number: 123
  generated_by: copilot-cli
  generated_at: "2026-05-22T10:00:00Z"

scenarios:
  - intent: "Happy path: domestic adult one-way fare calculation"
    priority: P0
    steps:
      - api_call:
          endpoint: /calculate/connecting
          method: POST
          headers:
            Content-Type: application/json
          body:
            jsonrpc: "2.0"
            method: calculateConnectingFare
            id: "test-001"
            params:
              - searchForm:
                  tripType: OW
                  routes:
                    - origin: CGK
                      destination: DPS
                  paxCount:
                    adult: 1
                  subclass: Y
    assertions:
      - type: status_code
        expected: 200
      - type: jsonpath
        path: "$.result.totalFare"
        operator: ">"
        expected: 0
      - type: jsonpath
        path: "$.result.currency"
        operator: "=="
        expected: "IDR"
      - type: schema
        description: "Response contains required fare breakdown fields"
        required_fields:
          - "$.result.baseFare"
          - "$.result.tax"
          - "$.result.surcharge"

  - intent: "Negative: missing required field returns error"
    priority: P1
    steps:
      - api_call:
          endpoint: /calculate/connecting
          method: POST
          body:
            jsonrpc: "2.0"
            method: calculateConnectingFare
            id: "test-002"
            params:
              - searchForm: {}  # missing required fields
    assertions:
      - type: status_code
        expected: 200  # JSON-RPC returns 200 with error object
      - type: jsonpath
        path: "$.error"
        operator: "exists"
```

## Karate .feature Output Format

```gherkin
@fprtckt @ai-generated @pr-123
Feature: calculateConnectingFare — PR #123 changes

  Background:
    * url fprtcktHost
    * header Content-Type = 'application/json'

  Scenario: Happy path - domestic adult one-way fare calculation
    * def reqBody = read('data/connecting_happy_001.json')
    Given path '/calculate/connecting'
    And request reqBody
    When method POST
    Then status 200
    And match response.result.totalFare > 0
    And match response.result.currency == 'IDR'
    And match response.result contains { baseFare: '#number', tax: '#number', surcharge: '#number' }

  Scenario: Negative - missing required field returns error
    * def reqBody = read('data/connecting_negative_001.json')
    Given path '/calculate/connecting'
    And request reqBody
    When method POST
    Then status 200
    And match response.error != null
```

## Output Directory Structure

```
service-test/src/test/java/fprtckt/ai-generated/pr-{number}/
├── {endpoint}.feature          ← Karate feature file
├── data/
│   ├── {endpoint}_happy_001.json
│   ├── {endpoint}_happy_002.json
│   └── {endpoint}_negative_001.json
└── ...
```

## Generation Rules

### MUST DO
- Read the actual PR diff to understand what changed
- Look at existing tests in `service-test/` for style reference
- Look at real request samples in `wiremock-poc/recordings/` or `wiremock-poc/mappings/`
- Generate at least: 1 happy path + 1 negative case per modified endpoint
- Use actual field names from the codebase (not guessed)
- Include JSON-RPC envelope (`jsonrpc`, `method`, `id`, `params`) for JSON-RPC endpoints
- Assert domain invariants (totalFare = baseFare + tax + surcharge + serviceFee)
- Tag features with `@fprtckt @ai-generated @pr-{number}`

### MUST NOT
- Guess request body structure without checking existing samples or code
- Generate tests for endpoints not affected by the PR
- Use hardcoded expected values without justification
- Skip error/edge cases
- Produce .feature files without corresponding request JSON files

## Context Sources (MUST read before generating)

The following files contain critical business knowledge. **Always read them** to understand the service before generating tests:

| Source | Path | Contains |
|--------|------|----------|
| Service Architecture | `tools/test_gen/knowledge/fprtckt_architecture.md` | 6-layer architecture, 37 endpoints, call chains, execution logic per endpoint |
| Domain Context | `domain-context.yaml` | Key concepts, invariants, API paths, code paths, karate conventions |
| NC Rules System Prompt | `prompts/system-prompt.md` | NC pricing rules calculation logic, condition→field mapping, matching rules |
| Generation Template | `prompts/generation-prompt-template.md` | Expected output structure for rule-based tests |
| LLM Generator Prompt | `tools/test_gen/prompts/step2-test-generator.j2` | The reference prompt used by Gemini (compare quality against this) |
| Real Request Samples | `wiremock-poc/mappings/` and `wiremock-poc/recordings/` | Actual request/response JSON captured from production |
| Existing Karate Tests | `service-test/src/test/java/fprtckt/` (in fpr-fprtckt repo) | Style reference for .feature files |

### How to Use Context

1. **Read `fprtckt_architecture.md`** — understand which layers the PR touches
2. **Read `domain-context.yaml`** — get invariants, key concepts, code paths
3. **Read PR diff** — use `gh pr diff {number} --repo traveloka/fpr-fprtckt` or read from local checkout
4. **Find relevant request samples** — grep wiremock-poc/mappings for the affected endpoint
5. **Check existing tests** — look at how similar endpoints are tested in fpr-fprtckt/service-test/

## PRD & Design Doc Analysis

When a PR references a PRD or design document (in PR description or Lark link):

1. **Extract testable behaviors** as numbered ACs in Given/When/Then format
2. **Identify business rules** that map to assertions (e.g., "discount only applies when ALL conditions match")
3. **Map PRD concepts to code** — find the Controller → Service → Component chain
4. **Generate boundary cases** from PRD constraints (ranges, limits, conditions)

## Integration with test-master Skill

This skill complements `test-master` by providing fprtckt-specific domain knowledge. When invoked together:
1. `testgen-fprtckt` provides domain context, endpoint knowledge, and output format
2. `test-master` provides testing methodology, coverage analysis, and quality gates

**Recommended invocation:**
```
Use testgen-fprtckt skill and test-master skill together to generate comprehensive 
integration tests for PR #123
```

## Execution Modes

### Manual (developer in terminal)
```bash
cd ~/IdeaProjects/ai-test-gen-poc
copilot -p "Use testgen-fprtckt skill to generate test spec for PR #1596 in fpr-fprtckt. 
Read the PR diff, analyze what changed, and produce YAML spec + Karate .feature files.
Output to generated-tests/pr-1596/" --allow-all
```

### Automated (GHA non-interactive)
```bash
copilot -p "$(cat .github/prompts/testgen-prompt.md)" \
  --allow-all --quiet --share copilot-session.md \
  --plugin-dir .github/skills/testgen-fprtckt
```

### Comparison Mode (quality benchmark)
Run both approaches on the same PR and compare:
```bash
# Approach 1: Gemini via existing pipeline
python scripts/flow_a_cli.py generate --pr 1596

# Approach 2: Copilot CLI via skill  
copilot -p "Use testgen-fprtckt skill to generate test spec for PR #1596" --allow-all

# Then diff the outputs
diff generated-tests/pr-1596/gemini/ generated-tests/pr-1596/copilot/
```
