# fpr-fprtckt Trigger Workflows

These workflow files should be added to `fpr-fprtckt/.github/workflows/` to enable
automatic AI test generation on PR events.

## Prerequisites

1. Create a GitHub PAT (`AI_TEST_GEN_PAT`) with:
   - `repo` scope on `traveloka/ai-test-gen-poc`
   - `actions:write` to trigger workflow_dispatch
2. Add as a repository secret in fpr-fprtckt

## Files

- `ai-test-gen-trigger.yml` — Triggers spec generation on PR push
- `ai-test-gen-comment.yml` — Handles `/approve-spec` and `/refine-spec` commands
