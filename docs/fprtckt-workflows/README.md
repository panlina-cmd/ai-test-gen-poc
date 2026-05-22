# fpr-fprtckt Workflows for AI Test Gen

These files should be added to `fpr-fprtckt` to enable the full AI test generation pipeline.

## Setup Steps

### 1. Create GitHub PATs

需要创建 **2 个** Fine-grained Personal Access Token：

#### Token A: `AI_TEST_GEN_PAT`（放在 fpr-fprtckt repo 的 secret 里）

用途：fpr-fprtckt 的 workflow 通过这个 token 调用 ai-test-gen-poc 的 workflow_dispatch

创建步骤：
1. 打开 https://github.com/settings/tokens?type=beta （GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens）
2. 点击 **"Generate new token"**
3. 填写：
   - Token name: `AI_TEST_GEN_PAT`
   - Expiration: 90 days（或按需）
   - Resource owner: `traveloka`
4. **Repository access** → 选 "Only select repositories" → 选 `traveloka/ai-test-gen-poc`
5. **Permissions** → Repository permissions:
   - `Actions`: **Read and write**（这就是 actions:write）
   - 其他全部保持 No access
6. 点击 "Generate token"，复制 token 值

```bash
# 将 token 设为 fpr-fprtckt 的 secret
gh secret set AI_TEST_GEN_PAT --repo traveloka/fpr-fprtckt --body "github_pat_xxxx..."
```

#### Token B: `FPRTCKT_PAT`（放在 ai-test-gen-poc repo 的 secret 里）

用途：ai-test-gen-poc 的 workflow 通过这个 token 读写 fpr-fprtckt 的 PR（commit spec/feature files, 发 comment, 创建 Check Run）

创建步骤：
1. 同样在 https://github.com/settings/tokens?type=beta
2. 填写：
   - Token name: `FPRTCKT_PAT`
   - Resource owner: `traveloka`
3. **Repository access** → "Only select repositories" → 选 `traveloka/fpr-fprtckt`
4. **Permissions** → Repository permissions:
   - `Contents`: **Read and write**（commit files 到 PR branch）
   - `Pull requests`: **Read and write**（发 PR comment）
   - `Checks`: **Read and write**（创建 Check Run 卡片）
   - 其他保持 No access
5. Generate token

```bash
# 将 token 设为 ai-test-gen-poc 的 secret
gh secret set FPRTCKT_PAT --repo traveloka/ai-test-gen-poc --body "github_pat_xxxx..."
```

#### Token C: `LLM_API_KEY`（放在 ai-test-gen-poc repo 的 secret 里）

```bash
# 就是本地 .env 里的 LLM_API_KEY 值
gh secret set LLM_API_KEY --repo traveloka/ai-test-gen-poc --body "your-llm-key"
```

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
