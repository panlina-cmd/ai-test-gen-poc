# testgen-fprtckt Prompt Template

Use the testgen-fprtckt skill and test-master skill together.

## Task

Generate integration test specs for PR #{{PR_NUMBER}} in repository {{REPO}}.

## Steps

1. **Read PR diff:**
   ```bash
   gh pr diff {{PR_NUMBER}} --repo {{REPO}}
   ```

2. **Read service architecture:**
   - `tools/test_gen/knowledge/fprtckt_architecture.md`
   - `domain-context.yaml`

3. **Find request samples** for the affected endpoints:
   - `wiremock-poc/mappings/` — look for files matching the endpoint path
   - `wiremock-poc/recordings/` — captured real traffic

4. **Analyze what changed** and determine:
   - Which endpoints are affected?
   - Is this a new feature, bug fix, or refactor?
   - What business logic was added/modified?

5. **Generate YAML spec** following the testgen-fprtckt skill format:
   - One scenario per testable behavior
   - Happy path + negative + boundary per endpoint
   - Assert domain invariants

6. **Convert to Karate .feature** + request JSON:
   - Follow existing test style in fpr-fprtckt/service-test/
   - Include proper tags: `@fprtckt @ai-generated @pr-{{PR_NUMBER}}`
   - Request data in co-located `data/*.json` files

7. **Write output to:**
   - `generated-tests/pr-{{PR_NUMBER}}/copilot/spec.yaml`
   - `generated-tests/pr-{{PR_NUMBER}}/copilot/{endpoint}.feature`
   - `generated-tests/pr-{{PR_NUMBER}}/copilot/data/*.json`

## Quality Checklist (self-review before output)

- [ ] Every scenario has at least one assertion with SPECIFIC expected value
- [ ] JSON-RPC envelope included for JSON-RPC endpoints
- [ ] Field names match actual codebase (verified via architecture doc or PR diff)
- [ ] Domain invariants asserted where applicable
- [ ] No hardcoded values without justification
- [ ] Each scenario is independently runnable
