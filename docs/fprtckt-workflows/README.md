# fpr-fprtckt Workflows for AI Test Gen

These files should be added to `fpr-fprtckt` to enable the full AI test generation pipeline.

## Setup Steps

### 1. Create GitHub PAT

由于 `ai-test-gen-poc` 在个人名下、`fpr-fprtckt` 在 traveloka org 下，fine-grained PAT 无法跨 owner 使用。
**POC 阶段用一个 Classic PAT 即可**，同时覆盖两个 repo。

#### 创建 Classic PAT

1. 打开 https://github.com/settings/tokens （选 **Tokens (classic)** 标签）
2. 点击 **"Generate new token"** → 选 classic
3. 填写：
   - Note: `ai-test-gen-poc`
   - Expiration: 90 days
4. **Scopes** 勾选：
   - ✅ `repo`（Full control — 用于读写 fpr-fprtckt 的 PR/contents/checks）
   - ✅ `workflow`（用于触发 ai-test-gen-poc 的 workflow_dispatch）
5. 点击 "Generate token"，复制 `ghp_xxxx...` 值

#### 设置 Secrets

同一个 token 设到两个 repo（因为两边 workflow 都需要跨 repo 操作）：

```bash
# fpr-fprtckt 用这个 token 来 dispatch ai-test-gen-poc 的 workflow
gh secret set AI_TEST_GEN_PAT --repo traveloka/fpr-fprtckt --body "ghp_xxxx..."

# ai-test-gen-poc 用这个 token 来读写 fpr-fprtckt 的 PR
gh secret set FPRTCKT_PAT --repo panlina-cmd/ai-test-gen-poc --body "ghp_xxxx..."

# LLM API key（就是本地 .env 里的 LLM_API_KEY 值）
gh secret set LLM_API_KEY --repo panlina-cmd/ai-test-gen-poc --body "your-llm-key"
```

> **注意**：等 POC 验证完毕后再考虑把 repo transfer 到 traveloka org。

### 2. Copy Workflow Files

```bash
cp ai-test-gen-trigger.yml  ~/IdeaProjects/fpr-fprtckt/.github/workflows/
cp ai-test-gen-comment.yml  ~/IdeaProjects/fpr-fprtckt/.github/workflows/
cp ai-test-run.yml          ~/IdeaProjects/fpr-fprtckt/.github/workflows/
```

### 3. Patch ServiceTest.java (Required for tag filtering)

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
