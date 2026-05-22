# fpr-fprtckt Workflows for AI Test Gen

These files should be added to `fpr-fprtckt` to enable the full AI test generation pipeline.

## Setup Steps

### 1. Create GitHub PAT

Create a **fine-grained** Personal Access Token (`AI_TEST_GEN_PAT`) with:
- Repository access: `traveloka/ai-test-gen-poc`
- Permissions: `actions:write` (to trigger workflow_dispatch)

### 2. Add Secret to fpr-fprtckt

```bash
gh secret set AI_TEST_GEN_PAT --repo traveloka/fpr-fprtckt --body "<your-token>"
```

### 3. Copy Workflow Files

```bash
cp ai-test-gen-trigger.yml  ~/IdeaProjects/fpr-fprtckt/.github/workflows/
cp ai-test-gen-comment.yml  ~/IdeaProjects/fpr-fprtckt/.github/workflows/
cp ai-test-run.yml          ~/IdeaProjects/fpr-fprtckt/.github/workflows/
```

### 4. Patch ServiceTest.java (Required for tag filtering)

The existing `ServiceTest.java` truncates `@ai-generated` to `@ai` due to the `-` splitting logic.

Apply the patch in `ServiceTest.java.patch`:
- Adds `System.getProperty("karate.tag")` support
- Falls back to existing `SERVICE` env var behavior
- This allows `./gradlew test -Dkarate.tag=@ai-generated` to work correctly

```bash
cp ServiceTest.java.patch ~/IdeaProjects/fpr-fprtckt/service-test/src/test/java/ServiceTest.java
```

## Files

| File | Purpose |
|------|---------|
| `ai-test-gen-trigger.yml` | Triggers spec generation when .java/.kt files change on PR |
| `ai-test-gen-comment.yml` | Handles `/approve-spec` and `/refine-spec` PR comments |
| `ai-test-run.yml` | Runs AI-generated Karate tests, reports Check card + PR comment |
| `ServiceTest.java.patch` | Patched Karate runner that supports `-Dkarate.tag=@ai-generated` |

## Flow Diagram

```
PR push (.java/.kt)
  → ai-test-gen-trigger.yml dispatches to ai-test-gen-poc
  → flow-a-generate-spec.yml generates spec, commits spec.yaml
  → PR comment shows spec for review

Developer comments /approve-spec
  → ai-test-gen-comment.yml dispatches to ai-test-gen-poc
  → flow-a-on-comment.yml generates .feature files, commits to PR
  → Push to ai-generated/** path triggers ai-test-run.yml
  → Karate runs @ai-generated tests
  → Check Run card + PR comment with results
```

## Important Notes

- `ai-test-gen-trigger.yml` skips commits containing `[AI Test Gen]` in the message to prevent infinite loops
- `ai-test-run.yml` skips commits with `[AI Test Gen]` for the same reason
- The `push` trigger in `ai-test-run.yml` fires on non-default branches (PR branches) — this is correct behavior
- PAT-authenticated commits DO trigger workflows (unlike GITHUB_TOKEN)
