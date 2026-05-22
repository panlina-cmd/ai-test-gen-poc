# LangGraph Multi-Agent Test Generation Pipeline

**Date:** 2026-05-20 (Updated: 2026-05-22)  
**Status:** Flow A POC Implemented  
**Parent:** [2026-05-15 AI Traffic Mutation Platform](2026-05-15-ai-traffic-mutation-platform-design.md)  
**Scope:** fprtckt service (Flight Pricing)，可扩展至其他服务

---

## 1. Overview (设计概览)

### 1.1 Problem Statement

本系统解决 Flight Pricing 服务（fprtckt）的两个核心测试痛点：

1. **新功能验证缓慢**：PR 提交后，手写集成测试耗时且覆盖不全。需要从 PR/PRD 自动理解变更意图，生成可执行测试，快速给开发者反馈。
2. **回归检测困难**：代码变更可能在 37 个 endpoints 中引入隐性回归。需要用真实流量对比 old/new 行为差异，区分预期变更和真实 regression。

### 1.2 Two Primary Flows + 沉淀机制

系统有且只有两条主流程。其它触发方式只是入口不同，本质都路由到以下之一：

| | Flow A: 新功能测试 | Flow B: 回归重放 |
|---|---|---|
| **目标** | 验证 PR/PRD 引入的新行为 | 对比 old/new image 识别 regression |
| **输入** | PR webhook / PRD / Lark bot | 真实 seeds + changed endpoints |
| **中间产物** | YAML Test Spec | Replay Plan + Diff Set |
| **执行方式** | 单镜像 sandbox | 双镜像 replay |
| **输出** | Test Report / Bug Report / PR Comment | Regression Report / Blocking Signal |
| **长期沉淀** | Service Test（固化为持久测试，每次 CI 复跑） | Regression Spec（种子 + 断言基线，每次全量回放） |

#### 沉淀机制

**Flow A → Karate Service Test（增量积累）**
- AI 生成 YAML spec → 转换为 Karate `.feature` 文件 + request JSON
- 提 PR 到 `fpr-fprtckt/service-test/src/test/java/fprtckt/{service}/{method}/`
- Merge 后成为正式 service test，CI pipeline 自动复跑（与人工写的 test 完全一致）
- 随着 feature 开发不断积累，service test 覆盖率持续增长

**Flow B → Regression Spec（种子 + 基线）**
- Seeds（真实请求）+ 预期 response 结构 作为回归基线
- 每次 PR 全量重放所有 endpoints 的 seeds（endpoint 不多，全跑成本低）
- 默认全量跑，未来有需要再加 endpoint 过滤/优先级口子

### 1.3 System Architecture (High-Level)

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         Trigger Layer                                    │
│  fpr-fprtckt PR push (ai-test-gen-trigger.yml)                          │
│  /approve-spec comment (ai-test-gen-comment.yml)                        │
│  Lark Bot (@testgen) │ Manual dispatch                                  │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │  (workflow_dispatch via Classic PAT)
┌───────────────────────────────▼─────────────────────────────────────────┐
│                       panlina-cmd/ai-test-gen-poc                        │
│                                                                          │
│  ┌────────────────────────────────────────────────────────────────────┐ │
│  │              LangGraph Multi-Agent Pipeline                         │ │
│  │  Context → Generator → Reviewer (≤3 rounds)                        │ │
│  └──────────────────────────────┬─────────────────────────────────────┘ │
│                                 │                                        │
│  ┌──────────────────────────────▼─────────────────────────────────────┐ │
│  │              spec_to_karate.py                                      │ │
│  │  YAML spec → .feature + request JSON → commit to fpr-fprtckt PR    │ │
│  └──────────────────────────────┬─────────────────────────────────────┘ │
│                                 │                                        │
└─────────────────────────────────┼───────────────────────────────────────┘
                                  │ (git push to PR branch)
┌─────────────────────────────────▼───────────────────────────────────────┐
│                    Execution Layer (fpr-fprtckt CI)                      │
│                                                                          │
│  ai-test-run.yml → pending Check Run                                    │
│  synchronize → bei-backend-ci-cd-platform → ECS task (VPC)              │
│  ai-test-report.yml → parse Karate report → final Check Run             │
└─────────────────────────────────┬───────────────────────────────────────┘
                                  │
┌─────────────────────────────────▼───────────────────────────────────────┐
│                    Output Layer (写回 fpr-fprtckt PR)                    │
│  "AI Integration Test" Check Run │ PR Comment (pass/fail table)         │
│  Karate Report Link │ (future: Lark Card)                               │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.4 Design Principles

- **职责分离**：每个 Agent 专注单一任务，降低 prompt 复杂度
- **公共执行底座**：Flow A 和 Flow B 共享同一套 Execution Engine + Sandbox + Report Model
- **人工审批 Gate**：生成的 spec 必须 approve 才能执行（当前阶段）
- **可观测**：每个 Agent 节点完成后推送进度到 Lark
- **可恢复**：LangGraph checkpointing 支持失败后从断点恢复

---

## 2. Multi-Agent Architecture (LangGraph)

### 2.1 Pipeline Structure

```
┌────────┐    ┌─────────┐    ┌───────────┐    ┌──────────┐    ┌──────────┐    ┌──────────────┐
│Planner │───▶│ Context │───▶│ Generator │───▶│ Reviewer │───▶│ Executor │───▶│ Quality Gate │
└────────┘    └─────────┘    └───────────┘    └──────────┘    └──────────┘    └──────────────┘
                                    ▲               │
                                    └── reject ─────┘ (≤3 rounds)
```

### 2.2 State Schema

```python
class PipelineState(TypedDict):
    trigger_type: str                    # pr / genspec / regression
    input_data: dict                     # PR info / PRD / seed bundle
    plan: Optional[dict]                 # Planner output
    context: Optional[dict]              # Context Agent output
    spec_yaml: Optional[str]            # Generated YAML
    review_result: Optional[dict]        # Reviewer verdict + feedback
    review_round: int                    # Current review iteration
    execution_result: Optional[dict]     # Executor output
    quality_verdict: Optional[str]       # GO / WARN / NO_GO
    final_report: Optional[dict]         # Final output
    current_node: str                    # For progress tracking
    error: Optional[str]                 # Error state
```

### 2.3 State Transitions & Routing

```python
def route_after_review(state: PipelineState) -> str:
    if state["review_result"]["verdict"] == "pass":
        return "executor"
    elif state["review_round"] >= 3:
        return "executor"  # force with NEEDS_HUMAN_REVIEW
    else:
        return "generator"  # retry

def route_after_quality_gate(state: PipelineState) -> str:
    if state["quality_verdict"] == "GO":
        return "report"
    elif state["quality_verdict"] == "NO_GO" and state["review_round"] < 5:
        return "generator"  # supplement
    else:
        return "report"  # force output
```

### 2.4 Checkpointing & Recovery

- **Phase 1:** SQLite checkpointing (local dev)
- **Phase 6:** Redis checkpointing (production, multi-PR concurrent)
- 每个 node 完成后 persist state
- 失败后可从最近 checkpoint 恢复
- Checkpoints TTL 7 天自动清理

### 2.5 Agent Specifications

#### Planner Agent
- **输入：** trigger_type, input_data
- **输出：** plan (mode, target endpoints, context strategy)
- **逻辑：** 分析 PR diff + 知识库 → 确定测试模式和优先级

#### Context Agent
- **输入：** plan
- **输出：** context (code, seeds, features, call chains, APM)
- **Tools：** read_wiki, read_code, load_seeds, query_apm, scan_feature_controls

#### Generator Agent
- **输入：** plan, context, review_feedback (if retry)
- **输出：** spec_yaml, environment_prep
- **知识注入：** 等价类划分、边界值分析、三层断言规范

#### Reviewer Agent
- **输入：** spec_yaml, context, plan
- **输出：** review_result (pass/reject), feedback
- **Scoring：** 4 维度加权 ≥ 75% pass

#### Executor Agent
- **输入：** spec_yaml (reviewed & passed)
- **输出：** execution_result, diagnosis
- **职责：** 调用 Execution Engine + Sandbox + 失败分类

#### Quality Gate Agent
- **输入：** execution_result, context
- **输出：** quality_verdict (GO/WARN/NO_GO), final_report
- **评估：** coverage score + confidence + risk matrix

### 2.6 Knowledge Injection Strategy

每个 Agent 的效果取决于注入的领域知识质量。

#### 2.6.1 Service Architecture Knowledge (所有 Agent 共享)

```
来源: tools/test_gen/knowledge/__init__.py
内容: 10 APIs, 37 endpoints, call chains, computation steps
注入: system prompt
```

#### 2.6.2 Test-Master Knowledge (按 Agent 分配)

| Agent | 注入知识 |
|-------|---------|
| Generator | 测试设计技术 (边界值、等价类、Pairwise)；三层断言规范 |
| Reviewer | 5 大 Anti-Pattern 检测；覆盖度标准 |
| Executor | 失败分类 (5 Whys)；Root cause 模板 |
| Quality Gate | Risk-Based 优先级；DRE 覆盖度计算 |

#### 2.6.3 Review Feedback Knowledge

| 知识点 | 影响 Agent |
|--------|-----------|
| L1/L2/L3 三层断言 | Generator + Reviewer |
| Environment Prep | Generator + Executor |
| Shadow Comparison | Planner + Executor |
| Feature Control 扫描 | Context Agent |
| Baseline 不用 prod | Reviewer (reject rule) |

---

## 3. YAML Test Spec Schema

YAML spec 是 AI 输出与 deterministic execution 之间的 **contract**。

### 3.1 Top-Level Structure

```yaml
spec:
  version: "v1"
  flow: "feature_generation | regression_replay"
  source:
    trigger: "pr | genspec | regression | cron"
    pr_number: 123
  variables:
    base_url: "http://tested-service:80"
    request_timeout_ms: 5000
  fixtures:
    - name: "seed_connecting_happy"
      source: "real_seeds.json"
      selector: { endpoint: "POST /calculate/connecting" }
  scenarios:
    - id: "connecting-happy-path"
      name: "Connecting Fare - Happy Path"
      intent: "验证 happy path 返回正确票价"
      type: "happy_path"           # happy_path | edge_case | error_case | regression
      priority: "P0"              # P0 | P1 | P2 | P3
      endpoint: "POST /calculate/connecting"
      protocol: "json-rpc"        # json-rpc | rest
      environment_prep: { ... }
      steps: [ ... ]
      assertions: [ ... ]
```

### 3.2 Step Types

| Type | 用途 | 关键字段 |
|------|------|----------|
| `call` | 发 HTTP 请求 | method, endpoint, headers, payload, mutations |
| `wait` | 等待异步状态 | duration_ms / until |
| `verify` | 验证 setup 结果 | endpoint, expected, extract |
| `replay` | 单镜像回放 seed | seed_ref |
| `replay_both` | 双镜像回放 (Flow B) | seed_ref, targets: [old, new] |

### 3.3 Assertion Layers (Generator Agent 负责定义)

> 📌 **Generator Agent** 在生成 spec 时决定每个 scenario 使用哪些 assertion，包括 layer、type、expected value。Execution Engine 只负责机械执行这些已定义的断言。

| Layer | 目标 | 确定性 | 需要环境对齐？ | Generator 决策依据 |
|-------|------|--------|---------------|-------------------|
| **L1 Protocol** | 协议/结构正确 | 高 | ❌ | 每个 step 必须包含，无条件生成 |
| **L2 Business** | 业务规则正确 | 中高 | ✅ | 根据 PR diff + knowledge base 推断业务规则 |
| **L3 Semantic** | AI 语义判断 | 中 | 视情况 | 仅在无法写出确定性断言时使用 |

**L1 examples:** `status_code`, `response_time`, `json_schema`, `content_type`, `non_empty_body`

**L2 examples:** `jsonpath` (with operators), `cross_field`, `array_length`, `numeric_range`

**L3 examples:** `semantic_compare`, `snapshot`, `expected_change_classifier`

**Supported operators:** `equals`, `not_equals`, `greater_than`, `greater_than_or_equal`, `less_than`, `contains`, `exists`, `matches_regex`, `within_range`

### 3.4 Variables & Fixtures

```yaml
variables:
  currency: IDR
  adult_count: 1

scenarios:
  - name: "Recalculate chained"
    variables:
      priceId: "${fixture.connecting.response.result[0].priceId}"
    steps:
      - action: call
        payload:
          priceId: "${priceId}"
          currency: "${currency}"
```

**Resolution order:** scenario variables → fixture outputs → spec variables → runtime (uuid, timestamp) → env (PR_NUMBER)

### 3.5 Environment Prep

L2 assertions 需要环境对齐才可靠。`environment_prep` 确保测试前置条件：

```yaml
environment_prep:
  ensure_config:
    - key: "bundling.safeguard.enabled"
      value: true
      verify:
        endpoint: /api/config/feature-control/bundling.safeguard.enabled
        expected: true
  seed_data:
    - action: "POST /internal/test/seed"
      payload: { ... }
      verify:
        endpoint: "GET /api/check"
        expected: { state: "ready" }
```

### 3.6 Real fprtckt Endpoints Covered

| Endpoint | Protocol | RPC Method | 注意事项 |
|----------|----------|------------|----------|
| `POST /calculate/connecting` | JSON-RPC 2.0 | `calculateConnectingFare` | `params` 是数组 |
| `POST /calculate/connecting/agentfare` | REST | — | **必须** `Accept: application/json`，否则返回 binary |
| `POST /pricing/ncrules/calc` | JSON-RPC 2.0 | `getNCRulesMarkup` | `params` 是数组 |
| `POST /calculate/bundling` | JSON-RPC 2.0 | `calculateBundlingPricingBulk` | `params` 是数组 |
| `POST /calculate/ticket-option-basic-inventory` | JSON-RPC 2.0 | `calculateTicketOptionBasicInventoryPricing` | `params` 是数组 |
| `POST /pricing/recalculate` | REST | — | 需要前置 priceId |

---

## 4. Flow A: New Feature Test Generation

从 PR/PRD 出发，AI 生成测试 spec，人工 approve 后自动执行。

### 4.1 End-to-End Flow

```
Step 1: Trigger
   PR webhook / @testgen genspec / PRD link
        │
Step 2: Planning (Planner Agent)
   分析变更意图 → 确定测试策略 → 列出目标 endpoints
        │
Step 3: Context Collection (Context Agent)
   收集代码片段 / seeds / feature flags / call chains
        │
Step 4: Spec Generation (Generator Agent)
   基于 context 生成 YAML test spec
        │
Step 5: AI Review (Reviewer Agent, ≤3 轮)
   检查 spec 质量 → pass/reject → reject 回 Generator
        │
Step 6: Human Approval (PR + Lark 联动)
   生成的 spec 提 PR → Lark 发审批卡片 → 人工 Approve/Reject
        │ (Approved)
Step 7: Execution (Executor Agent + Sandbox)
   启动单镜像 sandbox → 执行 HTTP 测试 → 收集结果
        │
Step 8: Quality Gate (Quality Gate Agent)
   评估结果 → GO / GO_WITH_WARNINGS / NO_GO
        │
Step 9: Deposit as Service Test
   ✅ spec 合并入 test-specs/service/{endpoint}/ → 成为持久 service test
   后续每次 PR CI 自动复跑所有已沉淀的 service tests
        │
Step 10: Report
   PR Comment + Lark Result Card + Bug Report (if applicable)
```

### 4.2 Step 1-3: Trigger → Planning → Context

**Inputs:**

| Source | Required | Optional |
|--------|----------|----------|
| PR webhook | PR diff, title/body | linked PRD |
| Lark genspec | PRD URL or description | target endpoints |
| PRD | feature description | example payloads |

**Planner Agent** 分析 trigger，确定：
- 测试模式 (feature/regression/shadow)
- 目标 endpoints (从 PR diff + 知识库匹配)
- Context 收集策略

**Context Agent** 收集：
- 代码片段 (handler + service + model)
- Seeds (真实 request 结构，max 5/endpoint)
- Feature controls (`featureControl.isEnabled()` 调用)
- Call chains (endpoint 内部调用链路)
- APM 数据 (错误率、P99、热点路径)

### 4.3 Step 4-5: Spec Generation & AI Review

**Generator** 基于 context 生成 YAML spec，遵循：
- 等价类划分 + 边界值分析
- Happy path / edge case / error case 全覆盖
- 三层断言 (L1/L2/L3)
- Environment prep (feature flag + seed data + verify)

**Reviewer** 按 4 维度打分 (≥75% pass)：

| 维度 | 权重 | 检查项 |
|------|------|--------|
| 结构合法性 | 20% | YAML schema、required fields、action type |
| 逻辑正确性 | 30% | mutation 合理性、assertion 与 setup 对齐 |
| 覆盖完整性 | 30% | 所有 intent type 都有覆盖 |
| 可执行性 | 20% | endpoint 存在、seed 格式兼容 |

Reject 时输出结构化反馈 → Generator 修正 → 最多 3 轮。超过则标记 `NEEDS_HUMAN_REVIEW`。

### 4.4 Step 6: Human Approval (PR Comment Command)

AI Review pass 后，spec **不会直接执行**。当前阶段需要人工审批。

**✅ 已实现流程 (POC)：**

```
AI Pipeline 生成 YAML spec
    ↓
AI 将 spec 通过 PR comment 发布到 fpr-fprtckt PR
    ↓
开发者 review spec 后在 PR comment 输入:
    /approve-spec  — 触发 Karate 测试生成
    ↓
ai-test-gen-comment.yml 监听 issue_comment
    ↓
验证 author_association (MEMBER/COLLABORATOR/OWNER) + PR state (open)
    ↓
触发 ai-test-gen-poc 的 spec_to_karate workflow_dispatch
    ↓
生成 Karate .feature + request JSON → 提交到 PR branch
    ↓
push 触发 CI Test → ECS 内执行 → ai-test-report.yml 解析结果
```

**AI-Generated Test 存储位置（实际实现）：**

```
fpr-fprtckt/service-test/src/test/java/fprtckt/
└── ai-generated/
    └── pr-{number}/
        ├── connecting.feature           ← AI 生成的 Karate 测试
        ├── data/
        │   ├── connecting_happy_001.json  ← request payload
        │   ├── connecting_happy_002.json
        │   └── ...
        └── (其他 feature 文件)
```

**GitHub Actions Workflows（4 个文件，已实现）：**

| Workflow | Trigger | 职责 |
|----------|---------|------|
| `ai-test-gen-trigger.yml` | `push` (paths: `**/*.java`) | 检测代码变更 → 触发 AI 分析 |
| `ai-test-gen-comment.yml` | `issue_comment` (`/approve-spec`) | 开发者批准 → 触发 Karate 生成 |
| `ai-test-run.yml` | `push` (paths: `ai-generated/**`) | AI 测试文件提交 → 创建 pending Check Run |
| `ai-test-report.yml` | `workflow_run` (CI Test completed) | 解析 Karate 报告 → 创建 "AI Integration Test" Check |

**关键设计决策：**
- 不自行执行测试（staging endpoint 只能从 VPC 内访问）
- 复用现有 `bei-backend-ci-cd-platform` CI：build image → S3 → ECS task
- `synchronize` 事件（push 到 PR branch）自动触发 CI Test
- AI 测试使用 `@ai-generated` tag，与人工测试共存但可独立过滤

**未来演进：**

| 阶段 | 审批策略 |
|------|----------|
| Phase 1 (当前) | 所有 spec 必须人工 `/approve-spec` |
| Phase 2 | AI confidence ≥ 90% + 仅 L1 assertions → auto-approve |
| Phase 3 | Trusted endpoint + 全部 L1/L2 pass → auto-approve |

### 4.5 Step 7-9: Execution → Report → Deposit

**✅ 已实现的执行模型：**

AI 测试不在 sandbox 中执行，而是复用现有 CI 基础设施：

```
.feature + request JSON 提交到 PR branch
    ↓ (push → synchronize event)
现有 CI Test workflow 触发 (bei-backend-ci-cd-platform)
    ↓
Build Docker image → zip service-test/ → upload S3
    ↓
Spawn ECS task (VPC 内，可访问 staging endpoints)
    ↓
ECS 内 ./gradlew test 执行所有 @fprtckt tagged Karate tests
    ↓
Karate 报告上传到 tqs-test-report.tqs.staging-traveloka.com
    ↓
ai-test-report.yml (workflow_run trigger) 解析报告
    ↓
创建 "AI Integration Test" Check Run (pass/fail + 详细表格)
```

**关键实现细节：**

1. **Tag 过滤：** AI 生成的 `.feature` 文件使用 `@fprtckt @ai-generated` tags
2. **Karate 变量：** 使用 `reqBody` 代替 `request`（后者是 Karate 保留字）
3. **系统属性转发：** `build.gradle` 添加 `systemProperties` 配置，支持 `-Dkarate.tag`
4. **网络访问：** ECS task 在 VPC 内运行，可直接访问 `fprtckt.fpr.stg-tvlk.cloud`

**Report Check Run 内容：**

```markdown
## AI-Generated Test Results

| Metric | Value |
|--------|-------|
| AI Scenarios | 11 |
| Passed | 11 |
| Failed | 0 |
| CI Conclusion | success |

[📊 Full Karate Report](https://tqs-test-report.tqs.staging-traveloka.com/...)
```

**Step 9: Deposit as Service Test**

当测试稳定通过后：
1. AI 生成的 `.feature` 保留在 `ai-generated/pr-{N}/` 目录
2. PR merge 后成为正式 service test，后续 CI 自动复跑
3. 随着 feature 开发不断积累，test 覆盖率持续增长

**转换逻辑（YAML spec → Karate feature）— 已实现：**

实现文件：`tools/test_gen/flow_a/spec_to_karate.py`

```
YAML spec (api_call format)         Karate output
─────────────────────────           ─────────────
spec.scenarios[*].intent       →   Scenario: {intent}
  step.api_call.endpoint       →   Given url baseUrl + '{endpoint}'
  step.api_call.body           →   * def reqBody = read('data/xxx.json')
  step.api_call.method         →   And method POST
  assertions[L1: status_code]  →   Then status 200
  assertions[L2: jsonpath]     →   And match response.xxx == expected
  assertions[L3: log_match]    →   # (future: log verification)
```

**支持两种 spec 格式：**
1. `api_call` 格式：`{intent, steps: [{api_call: {endpoint, method, body}}], assertions: [{L1/L2/L3}]}`
2. `seed` 格式：`{name, steps: [{seed, mutations}], assertions: [{type, path, expected}]}`

**产出目录结构（已实现）：**

```
service-test/src/test/java/fprtckt/
├── ai-generated/
│   └── pr-1596/
│       ├── connecting.feature           ← AI 生成 (@fprtckt @ai-generated)
│       └── data/
│           ├── connecting_happy_001.json
│           ├── connecting_happy_002.json
│           └── ...
├── pricingCalculateListConnectingFareService/
│   └── calculateConnectingFare/
│       └── calculateConnectingFare.feature  ← 人工写的
└── ...
```

---

## 5. Flow B: Regression Replay

用真实 seeds 驱动 old/new 双镜像对比，AI 分类 diff，识别 regression。

### 5.1 End-to-End Flow

```
Step 1: Trigger
   PR push / cron / @testgen regression / GitHub Actions
        │
Step 2: Load All Seeds (默认全量，endpoint 不多)
   从 repo/S3 加载所有 endpoint 的 seeds（无需 detect changes）
        │
Step 3: Start Dual-Image Sandbox
   拉起 old image (main) + new image (PR) + shared infra
        │
Step 4: Configure Downstream Stubs
   从 seed.downstream_calls 生成 WireMock mappings
        │
Step 5: Replay
   对每个 seed: 发相同 request 到 old image 和 new image
        │
Step 6: Structural Diff
   对比 response_old vs response_new (schema + values)
        │
Step 7: AI Diff Classification
   判断每个 diff 是 expected_change / regression / noise
        │
Step 8: Deposit Regression Spec (持续维护)
   seeds + ignore rules + baseline 作为 regression spec 沉淀
   每次 PR 全量重跑，不断积累 seed 和 baseline
        │
Step 9: Report
   PR Comment (blocking if regression found) + Lark Result Card
```

### 5.2 Step 2: Load Seeds (全量回放)

默认加载所有 endpoint 的 seeds 全量回放（fprtckt 只有 6 个核心 endpoint，全跑成本低）：

```python
def load_all_seeds(seeds_dir: str) -> dict[str, list[Seed]]:
    """加载所有 endpoint 的 seeds，按 endpoint 分组"""
    seeds = {}
    for seed_file in glob(f"{seeds_dir}/*.json"):
        seed = load_seed(seed_file)
        seeds.setdefault(seed.endpoint, []).append(seed)
    return seeds
```

**未来优化口子（暂不实现）：**
- 按 PR 影响范围过滤 endpoint（`detect_changed_endpoints`）
- 按 seed 优先级/新鲜度排序
- 大规模 seed 时支持采样

### 5.3 Step 3-4: Dual-Image Architecture (具体实现)

**核心思路：** 复用现有 `test-infrastructure/docker-compose.yml` 的基础设施，只需要把 `tested-service` 从 1 个变成 2 个（old + new）。

**已有基础（无需新建）：**
- ✅ Postgres + Sqitch migrations
- ✅ Mongo cluster (3 nodes)
- ✅ Redis standalone + cluster
- ✅ Mountebank (downstream mock)
- ✅ LocalStack (DynamoDB/S3/SQS)
- ✅ CoreDNS (service discovery)
- ✅ HAProxy (omni-proxy)
- ✅ ECR image build pipeline (`bei-backend-ci-cd-platform`)

**需要新增的（增量工作）：**

```yaml
# docker-compose.regression.yml
# 继承现有 test-infrastructure，只改 tested-service 部分

version: "2.4"
services:
  # ===== 基础设施：直接复用现有 ===== #
  # postgres-server, mongo-*, redis-*, localstack, dns-server, omni-proxy
  # 全部从现有 docker-compose.yml 继承（extends 或 include）

  # ===== 新增：双镜像 ===== #
  fprtckt-old:
    image: 015110552125.dkr.ecr.ap-southeast-1.amazonaws.com/fprtckt-app:${OLD_TAG}
    depends_on:
      - omni-proxy
      - dns-server
      - mountebank
      - redis-cluster-init
    networks:
      default:
        ipv4_address: 192.168.201.20    # 复用原 tested-service IP
    environment:
      SERVER_PORT: 80
      SPRING_PROFILES_ACTIVE: stg,mockextclient,mocktrackingauth,disablexptracking
    dns:
      - 192.168.201.21
    entrypoint: ./repository/script/tested-service/install-and-run.sh
    healthcheck:
      test: ["CMD-SHELL", "curl --fail http://localhost:80/healthcheck || exit 1"]
      interval: 3s
      timeout: 1s
      retries: 10

  fprtckt-new:
    image: 015110552125.dkr.ecr.ap-southeast-1.amazonaws.com/fprtckt-app:${NEW_TAG}
    depends_on:
      - omni-proxy
      - dns-server
      - mountebank
      - redis-cluster-init
    networks:
      default:
        ipv4_address: 192.168.201.30    # 新 IP，避免冲突
    environment:
      SERVER_PORT: 80
      SPRING_PROFILES_ACTIVE: stg,mockextclient,mocktrackingauth,disablexptracking
    dns:
      - 192.168.201.21
    entrypoint: ./repository/script/tested-service/install-and-run.sh
    healthcheck:
      test: ["CMD-SHELL", "curl --fail http://localhost:80/healthcheck || exit 1"]
      interval: 3s
      timeout: 1s
      retries: 10
```

**⚠️ 关键问题：两个 fprtckt 实例能共享同一套 infra 吗？**

**结论：可以共享。** fprtckt 是只读服务，不写 DB，只写 Redis（缓存）。

| 依赖 | 是否可共享 | 说明 |
|------|:---:|------|
| Mountebank (downstream mock) | ✅ | 只读 stub，无状态冲突 |
| Redis | ✅ | fprtckt 会写 Redis（缓存），但两个实例写相同 key = 相同计算结果，不冲突 |
| Postgres | ✅ | fprtckt 只读 DB（读配置/规则），不写入 → 无冲突 |
| LocalStack (DynamoDB/S3) | ✅ | 读 config，无状态冲突 |
| Mongo | ✅ | fprtckt 只读 → 无冲突 |

**为什么安全：**
- fprtckt 的计算 API（`/calculate/*`）是**纯计算服务**：读 DB 配置 + 读 Redis 缓存 + 写 Redis 缓存
- 两个实例写 Redis 的相同 key → 值是相同计算结果的缓存，互相覆盖无影响
- 不写 Postgres/Mongo → 完全无 DB 冲突风险
- **结论：双镜像共享全部 infra 没有任何问题**

**Image Tag 获取：**

```yaml
# GitHub Actions
env:
  OLD_TAG: main-latest          # main 分支最新 build
  NEW_TAG: pr-${{ github.event.pull_request.number }}  # PR 的 build

steps:
  - name: Build PR image
    run: |
      ./gradlew :fpc-fprtckt-springboot:jibDockerBuild \
        -Djib.to.image=015110552125.dkr.ecr.ap-southeast-1.amazonaws.com/fprtckt-app:${NEW_TAG}

  - name: Pull main image (already in ECR from last deploy)
    run: |
      docker pull 015110552125.dkr.ecr.ap-southeast-1.amazonaws.com/fprtckt-app:${OLD_TAG}
```

**难度评估：**

| 工作项 | 难度 | 原因 |
|--------|:----:|------|
| 写 docker-compose.regression.yml | 低 | 基本复制现有 + 加一个 service |
| 获取 old image | 低 | ECR 里 main 的 latest 一直在 |
| Build PR image | 低 | 现有 CI 已经做了 (`jib` 或 Docker build) |
| 共享 infra 兼容 | 低 | fprtckt 不写 DB，只写 Redis 缓存，双实例共享无冲突 |
| Replay + diff script | 中 | Python 脚本：发 HTTP + JSON diff |
| GHA workflow 串联 | 低 | 标准 actions |

**总耗时估算：** 1-2 天搞定 MVP（假设不遇到 infra 兼容问题）

### 5.4 Step 7: Response Diffing & Ignore Rules

```yaml
diff_config:
  schema_diff:
    - added_fields
    - removed_fields
    - type_changes

  value_diff:
    numeric_drift: 0.01         # 1% tolerance
    string_exact: true
    array_order: false          # 数组顺序不敏感

  ignore_fields:
    - "$.metadata.timestamp"
    - "$.metadata.requestId"
    - "$.metadata.processTime"
    - "$.debug.*"
```

### 5.5 Step 8: AI Diff Classification

AI Classifier 根据 PR context (description + code diff) 判断每个 diff：

| 分类 | 含义 | 动作 |
|------|------|------|
| `expected_change` | PR 故意引入的变化 | ✅ Pass |
| `regression` | 非预期的行为变化 | ❌ Block PR |
| `new_behavior` | 新功能产生的新字段 | ⚠️ 需人工确认 |
| `noise` | 时间戳等无意义变化 | 🔇 Ignore |

Classification output:

```yaml
classification:
  endpoint: "POST /calculate/bundling"
  diff_path: "$.result[0].bundlingMarkUpDown"
  label: "expected_change"
  confidence: 0.87
  reason: "PR modifies pricing rule threshold"
  needs_human_review: false
```

### 5.6 Step 9: PR Report

```markdown
## 🧪 Seed Replay Regression Report

**Seeds replayed:** 47 | **Endpoints:** 3 | **Duration:** 2m 34s

### ✅ Expected Changes (12)
| Endpoint | Diff Summary | Reason |
|----------|-------------|--------|
| POST /v2/calculate | `price.total` ±5% | PR modifies pricing rule |

### ❌ Regressions (2) ⚠️ BLOCKING
| Endpoint | Diff Summary | Impact |
|----------|-------------|--------|
| GET /v1/rules | `rules[3].condition` = null | Rule parsing broken |

### 🔇 Noise (33)
Ignored: timestamps, request-ids, debug fields
```

### 5.7 GitHub Actions Workflow

```yaml
# .github/workflows/seed-replay-regression.yml
name: Seed Replay Regression Test
on:
  pull_request:
    paths: ['src/**', '!src/test/**']

jobs:
  seed-replay:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v4
        with: { fetch-depth: 0 }

      - name: Detect changed endpoints
        run: python3 tools/test_gen/replay/detect_changes.py --output endpoints.json

      - name: Load seeds from S3
        run: python3 tools/test_gen/replay/load_seeds.py --endpoints endpoints.json --output seeds/

      - name: Start dual images
        run: docker compose -f docker-compose.regression.yml up -d --wait

      - name: Configure WireMock stubs
        run: python3 tools/test_gen/replay/setup_wiremock.py --seeds seeds/

      - name: Run replay
        run: |
          python3 tools/test_gen/replay/run_replay.py \
            --seeds seeds/ --old-url http://localhost:8081 --new-url http://localhost:8082 \
            --output results.json

      - name: AI classify diffs
        run: |
          python3 tools/test_gen/replay/classify_diffs.py \
            --results results.json --pr-description "${{ github.event.pull_request.body }}" \
            --output classification.json

      - name: Post PR comment
        uses: actions/github-script@v7
        with:
          script: |
            const results = JSON.parse(require('fs').readFileSync('classification.json'));
            // Post report + fail if regressions found
```

### 5.8 Downstream Service Handling (分阶段演进)

> 📌 完整录制方案设计见 [§4 Traffic Recording](#4-traffic-recording-seed-capture)

| Phase | 方案 | 侵入性 | 覆盖范围 |
|-------|------|--------|---------|
| **Phase 1A (当前)** | HAProxy + WireMock 录制 (Outbound) | **零代码改动** | 单服务下游 |
| **Phase 1B** | Spring MVC Filter (Inbound) | 低 (~200 行 Java) | 单服务入口 |
| Phase 2 | 统一 Recording SDK (Spring Boot Starter) | 中 | 多服务全链路 |
| Phase 3 | Service Mesh Sidecar (Istio/Envoy tap) | 零 | 全链路自动 |

**Phase 1 实现：** Seed 额外存储 `downstream_calls`，replay 时自动生成 WireMock mapping：

```python
def generate_wiremock_mappings(seed: Seed) -> list[dict]:
    mappings = []
    for call in seed.downstream_calls:
        mappings.append({
            "request": {
                "method": call.method,
                "urlPathPattern": call.path,
                "bodyPatterns": [{"equalToJson": call.request_body}]
            },
            "response": {
                "status": call.response_status,
                "body": call.response_body,
                "fixedDelayMilliseconds": call.latency_ms
            }
        })
    return mappings
```

---

## 6. Implementation Architecture

### 6.1 Trigger Routing (何时触发哪条 Flow)

并非每次 push 都同时跑两条 Flow。**Planner Agent** 分析 trigger 来源和 PR diff 后路由：

| 触发场景 | Flow A | Flow B | 说明 |
|----------|:------:|:------:|------|
| PR push — 新 feature 代码 | ✅ | ✅ | 改了 handler/service logic，两条都跑 |
| PR push — refactor/小修 | ❌ | ✅ | 无新行为，只需确认没弄坏 |
| PR push — 仅改 config/test | ❌ | ✅ (lightweight) | 低风险，跑轻量回归即可 |
| Cron 定时回归 | ❌ | ✅ | 定期安全网，不需要生成新 spec |
| Bot `@testgen genspec` | ✅ | ❌ | 人工指定要生成新功能测试 |
| Bot `@testgen regression` | ❌ | ✅ | 人工指定要跑回归重放 |
| Bot `@testgen full` | ✅ | ✅ | 人工指定两条都跑 |

**Planner Agent 路由决策（LLM 智能判断）：**

Bot 命令直接路由（无需 AI）：
- `@testgen genspec` → Flow A
- `@testgen regression` → Flow B
- `@testgen full` → Flow A + B

PR push 触发时，由 **Planner Agent (LLM)** 分析 PR diff 判断：

```python
PLANNER_PROMPT = """
你是 Test Planner。根据 PR 信息判断需要触发哪些测试流程。

PR Title: {title}
PR Description: {description}
Changed Files: {file_list}
Diff Summary (前 2000 chars): {diff_summary}

判断规则：
- Flow A (Feature Test): PR 引入了新功能、新行为、新 API 字段
- Flow B (Regression): PR 修改了现有计算逻辑、配置、规则（几乎所有 PR 都应触发）

输出 JSON:
{{
  "flows": ["feature_test", "regression"],
  "affected_endpoints": ["/calculate/connecting", ...],
  "reasoning": "PR adds surcharge cap logic in ConnectingFareCalculator, 
                this is new behavior (Flow A) and also modifies existing 
                calculation path (Flow B)"
}}
"""
```

**Planner Agent 的判断依据（LLM 自动分析）：**
- 改了 `*Controller.java` / `*Handler.java` → 可能有新 endpoint
- 改了 `*ServiceImpl.java` / `*Calc*.java` → 可能有逻辑变更
- 改了 `*Config*.java` / `*.properties` → 配置变更，跑 Flow B
- 只改了 `*Test.java` / `*.md` → 可能都不用跑
- PR title/description 含 "feat" / "新增" → Flow A
- PR title/description 含 "fix" / "refactor" → 只跑 Flow B

**成本考量：**
- Planner 调用一次 LLM（几百 token），成本可忽略
- Flow B 也需要 LLM（AI 分类 diff 是核心能力，否则一堆 diff 人看不出来），但调用量比 Flow A 轻（每个 diff 几百 token）
- Flow A 必须依赖 LLM（生成 spec + AI review），token 消耗大，只在有实质新功能时触发

### 6.2 跨 Repo GitHub Actions 触发机制

AI Agent 代码放在**独立 repo（`fpr-ai-test-agent`）**，与被测服务解耦：

```
fpr-fprtckt (被测服务 repo)              fpr-ai-test-agent (AI Agent repo)
┌────────────────────────────────┐      ┌────────────────────────────────────┐
│ .github/workflows/             │      │ .github/workflows/                 │
│   ai-test-trigger.yml          │─────▶│   run_pipeline.yml                 │
│   (轻量 trigger, 3 行 script)  │      │   (接收 dispatch, 跑完整 pipeline) │
└────────────────────────────────┘      └────────────────────────────────────┘
```

**fpr-fprtckt 侧 — 轻量 Trigger Workflow：**

```yaml
# fpr-fprtckt/.github/workflows/ai-test-trigger.yml
name: Trigger AI Test Agent
on:
  pull_request:
    types: [opened, synchronize]

jobs:
  trigger:
    runs-on: ubuntu-latest
    steps:
      - name: Dispatch to AI Test Agent
        uses: actions/github-script@v7
        with:
          github-token: ${{ secrets.AI_TEST_AGENT_PAT }}
          script: |
            await github.rest.actions.createWorkflowDispatch({
              owner: context.repo.owner,
              repo: 'fpr-ai-test-agent',
              workflow_id: 'run_pipeline.yml',
              ref: 'main',
              inputs: {
                source_repo: 'fpr-fprtckt',
                pr_number: String(context.payload.pull_request.number),
                head_sha: context.payload.pull_request.head.sha,
                base_branch: context.payload.pull_request.base.ref,
                pr_title: context.payload.pull_request.title
              }
            })
```

**fpr-ai-test-agent 侧 — Pipeline Workflow：**

```yaml
# fpr-ai-test-agent/.github/workflows/run_pipeline.yml
name: AI Test Pipeline
on:
  workflow_dispatch:
    inputs:
      source_repo:
        description: 'Source repository name'
        required: true
      pr_number:
        description: 'PR number in source repo'
        required: true
      head_sha:
        description: 'PR head commit SHA'
        required: true
      base_branch:
        description: 'PR base branch'
        required: true
      pr_title:
        description: 'PR title for Planner context'
        required: true

jobs:
  plan-and-execute:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Install dependencies
        run: pip install -r requirements.txt

      - name: Run Planner → decide flows
        id: planner
        run: |
          python -m ai_agent.planner \
            --repo ${{ inputs.source_repo }} \
            --pr ${{ inputs.pr_number }} \
            --sha ${{ inputs.head_sha }} \
            --title "${{ inputs.pr_title }}"
        env:
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          GITHUB_TOKEN: ${{ secrets.SOURCE_REPO_TOKEN }}

      - name: Run Pipeline (Flow A / B / Both)
        run: |
          python -m ai_agent.pipeline \
            --repo ${{ inputs.source_repo }} \
            --pr ${{ inputs.pr_number }} \
            --flows ${{ steps.planner.outputs.flows }}
        env:
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          GITHUB_TOKEN: ${{ secrets.SOURCE_REPO_TOKEN }}
```

### 6.3 Repo 结构 (fpr-ai-test-agent)

**fpr-ai-test-agent Repo 结构：**

```
fpr-ai-test-agent/
├── ai_agent/
│   ├── __init__.py
│   ├── planner.py              # LLM Planner: 分析 PR → 决定跑哪些 flow
│   ├── pipeline.py             # 主入口: 编排 flow 执行
│   ├── flow_a/
│   │   ├── spec_generator.py   # PR diff → YAML spec (Gemini)
│   │   ├── spec_to_karate.py   # YAML → Karate .feature 转换
│   │   └── pr_creator.py       # gh CLI 创建 PR 到 service-test/
│   ├── flow_b/
│   │   ├── replay_engine.py    # 双镜像回放 (old vs new)
│   │   ├── diff_engine.py      # Response diff 计算
│   │   └── ai_classifier.py   # AI 分类 diff (Gemini)
│   ├── common/
│   │   ├── llm_client.py       # Gemini API 封装 (langchain-google-genai)
│   │   ├── github_client.py    # PR / Check / Comment API
│   │   ├── reporter.py         # GitHub Check card + Lark 通知
│   │   └── seed_loader.py      # 从 S3/本地加载 seeds
│   └── config/
│       ├── endpoints.yaml      # fprtckt endpoint 列表 + 参数
│       └── prompts/            # LLM prompt templates
│           ├── planner.txt
│           ├── spec_gen.txt
│           └── classifier.txt
├── .github/workflows/
│   └── run_pipeline.yml        # workflow_dispatch 入口
├── tests/                      # Agent 自身的单元测试
├── requirements.txt
├── pyproject.toml
└── README.md
```

**跨 Repo 通信所需 Secrets：**

| Secret | 存放位置 | 用途 |
|--------|----------|------|
| `AI_TEST_AGENT_PAT` | fpr-fprtckt | 触发 fpr-ai-test-agent 的 workflow_dispatch |
| `SOURCE_REPO_TOKEN` | fpr-ai-test-agent | 读取 fpr-fprtckt PR diff、创建 Check Run、提交 PR |
| `GEMINI_API_KEY` | fpr-ai-test-agent | 调用 Gemini 2.5 Flash |

**为什么独立 Repo：**
- 🔄 **复用性**：未来可接入 fpr-fare-engine、fprlari 等其他服务，只需在那些 repo 加 trigger
- 🧹 **不污染业务 repo**：AI agent 代码与 fprtckt 业务代码完全隔离
- 🚀 **独立迭代**：Agent 升级不需要动业务 repo，版本独立管理
- 🔑 **权限隔离**：Gemini API key 等敏感信息不暴露给所有 fprtckt 开发者

## 7. Traffic Recording (Seed Capture)

Regression replay 的价值建立在 seed quality 之上。本节描述如何从生产/Staging 环境安全、高效地采集种子流量。

### 7.1 Recording Strategy Overview

录制分为两类流量，采集方式和用途不同：

| 类型 | 采集位置 | 用途 |
|------|----------|------|
| **Inbound request** | 对 fprtckt 的入口请求 | 作为测试 seed（测 fprtckt 自身逻辑） |
| **Outbound dependency calls** | fprtckt 对下游服务的调用 | 作为 mock/stub seed（replay 时模拟下游响应） |

### 7.2 分阶段录制方案（Phase 1 → 3）

录制能力按侵入性从低到高分阶段建设：

| Phase | 方案 | 侵入性 | 覆盖范围 | 状态 |
|-------|------|--------|---------|------|
| **1A** | HAProxy + WireMock/Mountebank 录制 (Outbound) | **零代码改动** | 单服务下游调用 | ✅ POC 已验证 |
| **1B** | Spring MVC Filter (Inbound) | 低 (~200 行 Java) | 单服务入口 | 🔜 Phase 1 目标 |
| **2** | 统一 Recording SDK (Spring Boot Starter) | 中 | 多服务全链路 | 📋 Phase 2 规划 |
| **3** | Service Mesh Sidecar (Istio/Envoy tap) | **零代码改动** | 全链路自动 | 📋 Phase 3 愿景 |

---

#### Phase 1A — HAProxy + WireMock 录制（零代码改动，Outbound 下游流量）

```
fprtckt  →  HAProxy (recording mode)  →  downstream services
                    │
                    ▼
            WireMock / Mountebank
            (自动存为 stub mapping)
```

| 项目 | 说明 |
|------|------|
| **原理** | fprtckt → HAProxy (recording mode) → downstream services，HAProxy 将 req/resp pair 存为 WireMock stub |
| **已有基础** | docker-compose 里 HAProxy + Mountebank 录制链路已 work |
| **数据位置** | `wiremock-poc/recordings/seeds/` + `data/mountebank-mbdb/25252/imposter.json` |
| **适用场景** | 本地/Staging 针对已知下游服务录制，生成 replay 时的下游 mock |
| **改动量** | **零代码改动**，只需配置 docker-compose 和路由规则 |
| **局限** | 只能录 outbound（不含 inbound seed），且需要手动指定路由目标 |

已验证的录制脚本：`wiremock-poc/scripts/07-record-all-endpoints.sh`（录制 6 个核心 endpoint）

---

#### Phase 1B — Spring MVC Filter（轻量代码改动，Inbound 入口流量）

```
Client Request
       │
       ▼
┌──────────────────────────────────────┐
│  fprtckt Application                  │
│                                       │
│  TrafficCaptureFilter (OncePerReq)    │
│    → Cache request body               │
│    → Sampling decision (rate-based)   │
│    → Async: PII scrub + store to S3   │
│    → chain.doFilter() (正常处理继续)  │
│                                       │
└──────────────────────────────────────┘
```

**SDK 代码示例：**

```java
@Component
@ConditionalOnProperty("traffic-capture.enabled")
public class TrafficCaptureFilter extends OncePerRequestFilter {

    private final CaptureService captureService;
    private final SamplingConfig samplingConfig;

    @Override
    protected void doFilterInternal(HttpServletRequest request,
                                     HttpServletResponse response,
                                     FilterChain chain) throws Exception {
        CachedBodyHttpServletRequest cached = new CachedBodyHttpServletRequest(request);

        // Sampling decision
        if (samplingConfig.shouldCapture(cached.getRequestURI())) {
            captureService.recordAsync(
                traceId  = MDC.get("dd.trace_id"),
                method   = cached.getMethod(),
                url      = cached.getRequestURI(),
                body     = cached.getBody(),
                headers  = extractHeaders(cached)
            );
        }

        chain.doFilter(cached, response);
    }
}
```

| 项目 | 说明 |
|------|------|
| **存储** | 异步写 S3 `s3://fpr-test-seeds/{service}/{endpoint}/{date}.jsonl` |
| **采样** | 按配置采样率（production 默认 1%，可按 endpoint 调整） |
| **脱敏** | 过滤 PII 字段（配置白名单/黑名单） |
| **开关** | `traffic-capture.enabled=true`，production 低采样率常开 |
| **参考** | 已有 `GzipFeignRequestInterceptor` 作为 interceptor pattern |
| **影响** | 对请求延迟影响 < 2ms（异步写入，不阻塞主线程） |

---

#### Phase 2 — 统一 Recording SDK（Spring Boot Starter）

Phase 1B 验证成功后，将 Filter 封装为可复用的 SDK，其他服务一键接入：

```xml
<dependency>
  <groupId>com.traveloka.fpr</groupId>
  <artifactId>traffic-capture-spring-boot-starter</artifactId>
  <version>1.0.0</version>
</dependency>
```

```yaml
# application.yml
traffic-capture:
  enabled: true
  service-name: fprtckt
  storage:
    type: s3
    bucket: fpr-test-seeds
  sampling:
    default-rate: 0.01
    overrides:
      "/calculate/connecting": 0.05
  pii:
    remove-headers: [Authorization, Cookie]
    mask-paths: ["$.passenger[*].name"]
```

**SDK 功能清单：**

| 功能 | 说明 |
|------|------|
| Inbound 录制 | Servlet Filter 自动捕获入口请求 + 响应 |
| Outbound 录制 | Feign RequestInterceptor 自动捕获下游调用 |
| 采样策略 | 可配置 per-endpoint rate + conditional capture |
| PII 脱敏 | JSONPath-based masking，configurable |
| Async 写入 | 独立线程池，不影响业务延迟 |
| Correlation | 通过 traceId 关联 inbound + outbound，形成完整 seed |
| 热更新 | 采样率/开关通过 config center 动态调整，无需重启 |

**关键设计决策：**
- Outbound 录制通过 Feign Interceptor 实现（fprtckt 已有 `GzipFeignRequestInterceptor` 模式）
- 同一 traceId 下的 inbound + outbound 自动关联，形成含 `downstream_calls` 的完整 seed
- SDK 默认关闭，通过 Feature Flag 灰度开启

---

#### Phase 3 — Service Mesh Sidecar（Istio/Envoy Tap）

最终愿景：零代码改动，基础设施层自动录制全链路流量。

```
┌─────────────────────────────────────────────┐
│  Kubernetes Pod                              │
│                                              │
│  ┌──────────┐    ┌──────────────────────┐   │
│  │ fprtckt  │◄──►│ Envoy Sidecar        │   │
│  │ (app)    │    │  - Traffic tap        │   │
│  └──────────┘    │  - Sampling filter    │   │
│                  │  - PII scrubbing      │   │
│                  │  - Export to S3/Kafka  │   │
│                  └──────────────────────┘   │
└─────────────────────────────────────────────┘
```

| 项目 | 说明 |
|------|------|
| **原理** | Envoy sidecar 的 tap filter 捕获所有 inbound/outbound 流量 |
| **优势** | 零代码改动、语言无关、自动覆盖所有服务 |
| **前提** | 需要 Istio/Envoy service mesh 基础设施 |
| **适用** | 规模化后多服务统一录制 |
| **局限** | 只能捕获网络层数据，无法关联应用层上下文（如 Feature Flag 状态） |

---

### 7.3 Sampling Strategy

```yaml
sampling_config:
  global_rate: 0.01              # 默认 1%
  per_api_overrides:
    "/calculate/connecting": 0.05        # 核心 API，5%
    "/pricing/ncrules/calc": 0.10        # 低频但重要
    "/calculate/connecting/agentfare": 0.05
    "/calculate/bundling": 0.03
    "/calculate/ticket-option-basic-inventory": 0.03
    "/pricing/recalculate": 0.05
    "/internal/*": 0.0                   # 内部 API 不录

  conditional_capture:
    - condition: "response.status >= 400"
      rate: 1.0                  # 错误请求全录
    - condition: "response.latency_ms > 1000"
      rate: 1.0                  # 慢请求全录
    - condition: "request.header['X-Test-Traffic'] == 'true'"
      rate: 0.0                  # 测试流量不录

  limits:
    max_body_size: 2MB           # 超大 body 截断
    max_seeds_per_day: 10000     # 每日上限（防成本膨胀）
```

### 7.4 PII Scrubbing

```yaml
pii_scrubbing:
  remove_headers: [Authorization, Cookie, X-Auth-Token, X-Session-Id]
  mask_fields:
    - "$.passenger[*].name"     → "***"
    - "$.passenger[*].phone"    → "***"
    - "$.payment.cardNumber"    → "****-****-****-{last4}"
    - "$.userSpec.cookieId"     → "cookie-***"
    - "$.userSpec.profileId"    → "profile-***"
    - "$.userSpec.deviceId"     → "device-***"
    - "$.userSpec.sessionId"    → "session-***"
  preserve_fields:
    - "$.routeId"
    - "$.flightNumber"
    - "$.price.*"
    - "$.userSpec.userLocation"
    - "$.userSpec.searchSpecCurrency"
    - "$.userSpec.numberOfSeats"
```

### 7.5 Seed Storage Schema

```yaml
seed:
  id: "uuid"
  endpoint: "POST /calculate/connecting"
  service_version: "fprtckt-2.34.1"
  recorded_at: "2026-05-20T10:23:45Z"
  environment: "staging"           # staging / production
  recording_method: "filter"       # filter / haproxy / sidecar
  request:
    method: "POST"
    path: "/calculate/connecting"
    headers: { Content-Type: "application/json" }
    body: "{...scrubbed...}"
  response:
    status: 200
    headers: { Content-Type: "application/json" }
    body: "{...scrubbed...}"
    latency_ms: 127
  downstream_calls:                # Phase 2+ 才有完整数据
    - target: "inventory-service"
      method: "POST"
      path: "/v1/check-availability"
      request_body: "{...}"
      response_status: 200
      response_body: "{...}"
      latency_ms: 45
    - target: "promo-service"
      method: "POST"
      path: "/v1/calculate-discount"
      request_body: "{...}"
      response_status: 200
      response_body: "{...}"
      latency_ms: 32
  metadata:
    sample_rate: 0.05
    route_id: "CGK-DPS"
    trace_id: "abc123def456"       # Datadog trace 关联
    ttl_days: 30
    tags: ["economy", "oneway", "domestic"]
```

### 7.6 Storage Backend

```yaml
storage:
  backend: "S3"
  bucket: "fprtckt-test-seeds"
  prefix: "seeds/v1/{service}/{endpoint_hash}/{date}/"
  format: "JSON (gzip)"
  index: "DynamoDB"               # 用于快速查询 seed by endpoint/date/tags
  lifecycle:
    transition_to_IA: 7 days
    expire: 180 days
  limits:
    max_seeds_per_endpoint: 200
    max_body_size: 2MB

  # Phase 1 临时方案（repo-committed for POC）
  local_override:
    path: "recordings/seeds/"
    format: "JSON (plain)"
    note: "POC 阶段 seed 提交到 repo，正式环境迁移到 S3"
```

### 7.7 Seed Quality & Freshness

```yaml
seed_lifecycle:
  freshness_check:
    schedule: "weekly"
    action: "re-record seeds from production (with PII scrubbing)"
    stale_threshold: 30 days

  diversity_targets:
    per_endpoint:
      min_seeds: 10
      coverage_dimensions:
        - route_type: [domestic, international, connecting]
        - passenger_type: [adult_only, with_child, with_infant]
        - class: [economy, business, first]
        - error_cases: [400, 404, 500]

  auto_refresh:
    trigger: "service version bump (production deploy)"
    action: "verify seeds still valid against new production version"
    retain_old: true               # 保留旧 seed 用于 regression 对比
```

---

## 8. Execution Engine

Execution Engine 是 **YAML spec → runnable test → result** 的桥梁。两条 flow 共用同一套执行基础设施。

### 8.1 Seven-Stage Pipeline

```
Stage 1: Load         解析 YAML，schema validation
    ↓
Stage 2: Plan         编译为内部 ExecutionPlan (resolve dependencies, parallelize)
    ↓
Stage 3: Sandbox      启动容器环境，等待 health check
    ↓
Stage 4: Seed         执行 environment_prep (config + data + verify)
    ↓
Stage 5: Execute      发 HTTP 请求，记录 request/response/latency
    ↓
Stage 6: Assert       评估 L1/L2/L3 assertions
    ↓
Stage 7: Emit         输出统一 Execution Result Model
```

### 8.2 YAML → HTTP Translation

YAML scenario 先编译为内部 `ExecutableRequest`，再发送：

```
YAML step                    Internal Model
─────────                    ──────────────
action: call                 kind: "http"
method: POST                 method: "POST"
endpoint: /calculate/...     url: "http://tested-service:80/calculate/..."
payload: {...}               body: { resolved variables }
headers: {...}               headers: { merged defaults + custom }
                             timeoutMs: 5000
                             assertionRefs: ["a1", "a2"]
```

Flow B 的 `replay_both` 会生成两个 request (target: old_image, target: new_image)。

### 8.3 Assertion Evaluation

> ⚠️ **职责边界：** Assertion 的**定义**（检查什么、期望值是什么）由 Generator Agent 在 spec generation 阶段确定，写入 YAML spec。Execution Engine 只负责**机械执行**已定义的 assertions，对比 actual vs expected，产出 PASS/FAIL 结果。

**Executor 做的事（纯执行）：**

```python
def evaluate_assertions(assertions: list, response: Response) -> list[AssertionResult]:
    """Executor 只做：取值 → 对比 → 输出 PASS/FAIL"""
    results = []
    for a in assertions:
        actual = extract_actual(a, response)  # 按 type 取值
        passed = compare(actual, a.operator, a.expected)
        results.append(AssertionResult(
            layer=a.layer, type=a.type,
            status="PASS" if passed else "FAIL",
            expected=a.expected, actual=actual
        ))
    return results
```

**Executor 不做的事（属于 Generator Agent）：**
- ❌ 决定检查哪些字段
- ❌ 确定 expected 值
- ❌ 选择用 L1/L2/L3 中的哪一层
- ❌ 准备环境（属于 Stage 4: Seed）

**各 assertion type 的执行逻辑：**

| Type | 取值方式 | 对比方式 |
|------|----------|----------|
| `status_code` | `response.status` | `== expected` |
| `response_time` | `response.latency_ms` | `<= expected` |
| `json_schema` | `response.body` | JSON Schema validate |
| `jsonpath` | `jsonpath_ng.parse(path).find(body)` | operator 对比 |
| `cross_field` | 多个 jsonpath 取值 | 自定义 expression |
| `semantic_compare` | response body text | LLM judge (confidence score) |

**L3 (Semantic) 特殊处理：**
- L3 assertion 也在 spec 里定义好（包含 `confidence_threshold`）
- Executor 调用 LLM 产出 confidence score
- `confidence < threshold` → FAIL + `needs_human_review: true`
- L3 永远不能 override L1 failure

### 8.4 Execution Result Model (两条 flow 共用)

```json
{
  "runId": "2026-05-20T09:30:00Z-pr-123",
  "flow": "feature_generation | regression_replay",
  "summary": { "total": 12, "passed": 10, "failed": 1, "errors": 1 },
  "scenarios": [
    {
      "name": "Connecting Fare - Happy Path",
      "status": "PASS",
      "durationMs": 234,
      "assertions": [
        { "layer": "L1", "type": "status_code", "status": "PASS", "expected": 200, "actual": 200 },
        { "layer": "L2", "type": "jsonpath", "status": "FAIL", "path": "$.x", "expected": ">0", "actual": 0 }
      ]
    }
  ]
}
```

### 8.5 Failure Classification

| Code | 含义 | Owner |
|------|------|-------|
| `spec_invalid` | YAML malformed / 变量无法解析 | Generator |
| `sandbox_start_failed` | 容器启动失败 / health timeout | Platform |
| `fixture_seed_failed` | setup verify 失败 | Platform / Spec |
| `http_execution_failed` | 网络错误 / 反序列化失败 | Platform / Service |
| `assertion_failed` | L1/L2 断言失败 | PR Author |
| `regression_confirmed` | old vs new diff 确认为回归 | PR Author |

---

## 9. Sandbox Runtime

### 9.1 Docker-Compose Architecture

复用 fprtckt 现有 test-infrastructure 的 13 容器拓扑：

| 容器 | 用途 |
|------|------|
| `tested-service` | PR branch image (port 80) |
| `postgres` | 主数据库 |
| `mongodb` | 文档存储 |
| `redis-single/cluster` | 缓存 |
| `localstack` | AWS (DynamoDB, S3, SQS, SNS, KMS) |
| `mountebank` | HTTP Mock/Stub (305 stubs) |
| `haproxy` | 流量录制/回放 |
| `coredns` | DNS 解析 |

Flow B 扩展为 dual-image：`fprtckt-old` (port 8081) + `fprtckt-new` (port 8082) + wiremock。

### 9.2 Lifecycle

1. **Start** — `docker compose up -d` → 拉起 images + shared infra
2. **Health Check** — 轮询 `/healthcheck`，超时中止
3. **Seed** — 执行 environment_prep + WireMock setup
4. **Execute** — 跑 spec / replay requests
5. **Collect** — 收集 responses, logs, artifacts, diffs
6. **Teardown** — `docker compose down -v`，清理临时状态

### 9.3 Fidelity Matrix

| Dimension | Production | Sandbox | 测试影响 |
|-----------|-----------|---------|----------|
| Service binary | live image | PR image in Docker | 行为接近 |
| Data | live business data | seeded fixtures | 不能断言 prod 精确值 |
| Downstream | real services | Mountebank/WireMock | side effects 不完整 |
| Feature controls | external config | ensure_config 注入 | 需 env_prep 对齐 |
| Baseline | prod history | sandbox 自身 | L3 不用 prod 做 baseline |

**测试含义：** L1 最可靠；L2 需要 setup 对齐；L3 只能基于 sandbox 自身 baseline。

---

## 10. Lark Bot Integration

### 10.1 Commands

| 命令 | 作用 |
|------|------|
| `@testgen genspec <PRD_URL>` | Flow A: 从 PRD 生成 test spec |
| `@testgen regression --full` | Flow B: 全量 regression (real seeds + AI) |
| `@testgen regression --full --api <filter>` | Flow B: 按 endpoint 过滤 |
| `@testgen regression --full --pr` | Flow B: 生成 + 自动发 PR |
| `@testgen status` | 查询当前 pipeline 进度 |
| `@testgen cancel` | 中断 pipeline + 清理 sandbox |
| `@testgen approve` | 跳过 Quality Gate NO_GO |

### 10.2 Progress Updates

每个 Agent 完成后推送 Lark 消息：

```python
PROGRESS_MESSAGES = {
    "planner": "📋 Plan 完成，开始收集上下文...",
    "context": "🔍 上下文收集完成 ({n_seeds} seeds, {n_endpoints} endpoints)...",
    "generator": "⚙️ Spec 生成完成 ({n_scenarios} scenarios)...",
    "reviewer": "✅ Review 通过 (score: {score}/100)...",
    "reviewer_reject": "🔄 Review 发现问题，修正中 (round {n}/3)...",
    "executor": "🧪 执行完成 ({pass_count}/{total} passed)...",
    "quality_gate": "🏁 质量评估: {verdict}",
}
```

### 10.3 Approval Card (Flow A)

```json
{
  "title": "🧪 New Test Spec: POST /calculate/connecting",
  "fields": {
    "scenarios": 5,
    "intents": ["happy_path", "edge_case", "error_case"],
    "source": "PR #123",
    "pr_link": "https://github.com/traveloka/fpr-fprtckt/pull/456"
  },
  "actions": ["✅ Approve & Run", "✏️ Request Changes", "❌ Reject"]
}
```

### 10.4 Result Cards (执行结果展示)

跑完后以 Lark Card 呈现结果（类似 fprtckt UT card 风格），一眼看到通过/失败：

#### Flow B Regression Result Card

```
┌─────────────────────────────────────────────────────────┐
│  🔄 Regression Replay Report                     ✅ PASS │
├─────────────────────────────────────────────────────────┤
│  PR: #234 — "Add surcharge cap for international"       │
│  Branch: feature/surcharge-cap                          │
│  Duration: 2m 34s                                       │
├─────────────────────────────────────────────────────────┤
│  📊 Summary                                             │
│  ┌──────────────────┬────────┬────────┬────────┐       │
│  │ Endpoint         │ Seeds  │ Pass   │ Diff   │       │
│  ├──────────────────┼────────┼────────┼────────┤       │
│  │ /calculate/conn  │ 15     │ 15 ✅  │ 0      │       │
│  │ /calculate/agent │ 10     │ 9 ✅   │ 1 🔄   │       │
│  │ /pricing/ncrules │ 8      │ 8 ✅   │ 0      │       │
│  │ /calculate/bund  │ 12     │ 12 ✅  │ 0      │       │
│  │ /calc/ticket-opt │ 6      │ 6 ✅   │ 0      │       │
│  │ /pricing/recalc  │ 5      │ 5 ✅   │ 0      │       │
│  └──────────────────┴────────┴────────┴────────┘       │
│                                                         │
│  🔄 Expected Changes: 1                                 │
│    • /calculate/agentfare: surcharge field added        │
│                                                         │
│  ❌ Regressions: 0                                      │
│  🔇 Noise: 0                                           │
├─────────────────────────────────────────────────────────┤
│  [📋 Full Report]  [🔍 View Diffs]  [🔁 Re-run]       │
└─────────────────────────────────────────────────────────┘
```

#### Flow A Feature Test Result Card

```
┌─────────────────────────────────────────────────────────┐
│  🧪 Feature Test Report                   ⚠️ GO_WARNINGS│
├─────────────────────────────────────────────────────────┤
│  PR: #123 — "Implement bundling safeguard"              │
│  Spec: bundling-safeguard-v1.yaml                       │
│  Duration: 4m 12s                                       │
├─────────────────────────────────────────────────────────┤
│  📊 Results                                             │
│  Total: 12 │ ✅ Passed: 10 │ ❌ Failed: 1 │ ⏭ Skip: 1 │
│                                                         │
│  Coverage Score: 85/100                                 │
│  Confidence: 78/100                                     │
├─────────────────────────────────────────────────────────┤
│  ❌ Failures:                                           │
│  • bundling_negative_price: Expected 400, got 500       │
│    → Likely Bug: missing input validation               │
│                                                         │
│  ⏭ Skipped:                                            │
│  • bundling_multi_route: needs multi-route seed         │
├─────────────────────────────────────────────────────────┤
│  [📋 Full Report]  [🐛 File Bug]  [🔁 Re-run]         │
└─────────────────────────────────────────────────────────┘
```

**Card 发送逻辑：**
- 结果 card 发到 PR 对应的 Lark 群 / 指定 channel
- 同时在 GitHub PR 上 post comment（markdown 版）
- ❌ 有 regression → card 标红 + @PR author
- ✅ 全部通过 → card 标绿，静默通知

---

## 11. Report & Output

### 11.1 Final Report (Flow A)

```yaml
report:
  verdict: GO_WITH_WARNINGS      # GO | GO_WITH_WARNINGS | NO_GO
  total_scenarios: 12
  passed: 10
  failed: 1
  skipped: 1
  coverage_score: 85
  confidence_score: 78
  warnings:
    - "P1 path not covered (no seeds)"
    - "Feature flag only tested in enabled state"
```

### 11.2 Bug Report (Flow A)

```yaml
bug_report:
  severity: HIGH
  summary: "Negative base price causes INTERNAL_ERROR instead of validation error"
  evidence:
    endpoint: "POST /v2/calculate"
    input: { basePrice: -100 }
    expected: { status: 400, error: "INVALID_PRICE" }
    actual: { status: 500, error: "INTERNAL_ERROR" }
  root_cause: "Missing input validation before PriceEngine.compute()"
```

### 11.3 Regression Report (Flow B)

见 [3.6 PR Report](#36-step-9-pr-report) — 包含 expected changes / regressions / noise 的结构化输出，支持 markdown (PR comment) 和 JSON (machine-readable) 两种格式。

---

### 11.4 Report 展示机制（两条 Flow 共用）

**GitHub Check Card（与现有 UT 一致）：**

现有 service test 通过 `bei-backend-ci-cd-platform` reusable workflow 在 PR 上展示 GitHub Check：
- ✅ 绿色 check = 全部通过
- ❌ 红色 check = 有失败，blocking merge

我们的 test report 复用同一机制：

```yaml
# GitHub Actions: 设置 Check Run
- uses: actions/github-script@v7
  with:
    script: |
      await github.rest.checks.create({
        owner: context.repo.owner,
        repo: context.repo.repo,
        head_sha: context.sha,
        name: 'Regression Replay',          // or 'AI Feature Test'
        status: 'completed',
        conclusion: hasFailed ? 'failure' : 'success',
        output: {
          title: `${passed}/${total} seeds passed`,
          summary: markdownReport,
          text: detailedDiffJson
        }
      });
```

**效果：PR 页面上出现 Check 卡片，与 UT check 并列：**

```
Checks:
  ✅ CI Build                  — passed
  ✅ CI Test (Service Test)    — 56/56 scenarios passed
  ✅ Regression Replay         — 56/56 seeds passed, 0 regressions
  ⚠️ AI Feature Test           — 10/12 passed, 1 likely bug (see details)
```

**Report 详情（点进 Check 看到的内容）：**

Flow B:
```markdown
## 🔄 Regression Replay Report
**PR:** #234 — "Add surcharge cap for international"
**Duration:** 2m 34s | **Seeds:** 56 | **Endpoints:** 6

| Endpoint | Seeds | Pass | Diff |
|----------|-------|------|------|
| /calculate/connecting | 15 | 15 ✅ | 0 |
| /calculate/connecting/agentfare | 10 | 9 ✅ | 1 🔄 |
| /pricing/ncrules/calc | 8 | 8 ✅ | 0 |
| /calculate/bundling | 12 | 12 ✅ | 0 |
| /calculate/ticket-option-basic-inventory | 6 | 6 ✅ | 0 |
| /pricing/recalculate | 5 | 5 ✅ | 0 |

### 🔄 Diffs (1)
<details><summary>/calculate/connecting/agentfare — seed #7</summary>
+ "surchargeCapApplied": true       ← new field (expected)
- "totalFare.amount": 1200000
+ "totalFare.amount": 1150000       ← value changed
</details>
```

Flow A:
```markdown
## 🧪 AI Feature Test Report
**PR:** #123 — "Implement bundling safeguard"
**Spec:** ai_bundling_safeguard.feature
**Duration:** 4m 12s | **Scenarios:** 12

| # | Scenario | Status | Duration |
|---|----------|--------|----------|
| 1 | Happy path - domestic bundling | ✅ PASS | 234ms |
| 2 | Edge - negative base price | ❌ FAIL | 156ms |
| 3 | Edge - zero quantity | ✅ PASS | 198ms |
| ... | ... | ... | ... |

### ❌ Failures (1)
**Scenario 2: Edge - negative base price**
- Expected: status 400, error "INVALID_PRICE"
- Actual: status 500, error "INTERNAL_ERROR"
- 💡 Likely bug: missing input validation
```

**Lark 通知：** 同时发 Lark card（简要版），含链接跳转到 GitHub Check 详情。

---

### 11.5 Version 管理

**Flow A Service Test 版本管理：**

```
service-test/src/test/java/fprtckt/
  pricingCalculateListConnectingFareService/
    calculateConnectingFare/
      # 人工写的（已有）
      calculateConnectingFare.feature
      reusable.feature
      request_providerFareAvailable.json

      # AI 生成的（按 PR 编号 + 日期版本化）
      ai_generated/
        v1_pr234_surcharge_cap.feature        ← PR #234 生成
        v1_pr234_request_domestic.json
        v1_pr234_request_international.json
        v2_pr256_surcharge_edge.feature       ← PR #256 补充
        v2_pr256_request_negative_price.json
```

**命名规则：** `v{version}_pr{number}_{description}.feature`
- version：同一 endpoint 第 N 次 AI 生成
- pr number：关联的 PR（可追溯）
- description：简短描述

**Flow B Seed 版本管理：**

```
regression-seeds/
  v1/                                   ← 当前活跃版本
    connecting/
      seed_001_domestic_adult.json
      seed_002_intl_multi_segment.json
    agentfare/
      seed_001_ga_economy.json
    ...
  archive/                              ← 旧版本保留（用于对比）
    v0_20260519/
```

**版本更新时机：**
- Service 有 breaking API change → bump seed version（v1 → v2）
- 平时 seed 只增不删（新录制的 append 进去）
- `ignore_rules.yaml` 有版本号，随 seed 版本同步更新

---

## 12. Implementation Plan

### 12.1 策略调整：两条 Flow 都可以快速起步

经过分析，两条 Flow 都可以快速实现简单版本：

- **Flow A**：核心就是 AI 生成 Karate `.feature` + request JSON → 提 PR。Karate 框架已有，CI 已有，report card 已有。
- **Flow B**：核心是双镜像 replay + diff → report。比 Flow A 少了 AI 生成，但需要新建双镜像基础设施。

**建议顺序：先 Flow B（无 AI 依赖，纯机械对比），再 Flow A（加 AI 层）。** 两者共享 report card 基础设施。

---

### 12.2 Phase 1：Flow B MVP（Week 1-2）

**目标：** PR push → 全量 seed replay → 双镜像 diff → GitHub Check card + Lark 通知

| Step | 具体工作 | 产出 |
|------|----------|------|
| 1.1 | Seed 整理：已录制的 6 endpoint seeds 标准化 + 放入 `regression-seeds/v1/` | seeds 目录 |
| 1.2 | 双镜像 docker-compose：old (main) + new (PR) + WireMock | `docker-compose.regression.yml` |
| 1.3 | Replay Engine：加载 seeds → 发 HTTP → 收集 response pair | `replay_engine.py` |
| 1.4 | Diff Engine：JSON deep diff + ignore rules (timestamp/traceId) | `diff_engine.py` |
| 1.5 | GitHub Check Reporter：创建 Check Run + markdown report | `reporter.py` |
| 1.6 | GHA Workflow：PR push → build image → replay → report check | `.github/workflows/regression.yml` |
| 1.7 | 端到端验收：造一个有 diff 的 PR，验证 card 展示 | Demo |

**MVP scope：**
- ✅ 全量 replay（6 endpoints，所有 seeds）
- ✅ GitHub Check card（pass/fail + markdown report）
- ✅ Lark 通知（简要结果 + link）
- ✅ AI 分类 diff（expected / regression / noise，核心价值）
- ❌ 暂不做 blocking（先报告，积累准确率后再阻止 merge）
- ❌ 暂不做 blocking（只报告，不阻止 merge）

### 12.3 Phase 2：Flow A MVP（✅ Completed 2026-05-22）

**目标：** AI 生成 Karate feature → 人工 approve PR → CI 自动跑 → GitHub Check — **已实现**

| Step | 具体工作 | 状态 |
|------|----------|------|
| 2.1 | LangGraph Pipeline（简化版）：Context → Generator → Reviewer | ✅ `tools/test_gen/agents/pipeline.py` |
| 2.2 | YAML → Karate 转换器：spec 转为 `.feature` + request JSON | ✅ `tools/test_gen/flow_a/spec_to_karate.py` |
| 2.3 | 自动提 PR：AI 生成的 feature 文件提交到 PR branch | ✅ via `workflow_dispatch` cross-repo |
| 2.4 | Human Approval：`/approve-spec` PR comment command | ✅ `ai-test-gen-comment.yml` |
| 2.5 | CI 集成：push 触发 CI → ECS 内执行 Karate | ✅ 复用 `bei-backend-ci-cd-platform` |
| 2.6 | 结果报告：CI 完成后解析 Karate 报告 → Check Run | ✅ `ai-test-report.yml` |
| 2.7 | 循环防护：AI commit 不重复触发 AI 分析 | ✅ commit message `[AI Test Gen]` guard |

**关键技术发现（实现过程中）：**
- staging endpoint 只能从 VPC 内访问 → 不能直接在 runner 上跑 Gradle
- Karate `request` 是保留字 → 改用 `reqBody`
- Gradle `-D` 不传递给 test JVM → 需 `systemProperties` 配置
- `issue_comment` workflow 只能从 default branch 运行
- 需要 Classic PAT (repo + workflow scope) 进行跨 repo 触发

**PR #1609** (`feat/ai-test-gen-workflows`) 包含所有 4 个 workflow 文件。

### 12.4 Phase 3：增强迭代（Week 5-6）

| Step | 具体工作 |
|------|----------|
| 3.1 | Flow B: AI Diff Classification（区分 expected / regression / noise） |
| 3.2 | Flow B: Blocking Signal（regression → Check FAIL → 阻止 merge） |
| 3.3 | Flow A: Knowledge base 丰富（endpoint 知识 + 断言模板） |
| 3.4 | Flow A: Spec quality 提升（增加 L2 business assertions） |
| 3.5 | Seed 自动刷新：staging deploy 后自动录制 |

### 12.5 Phase 4：Production Hardening

| Step | 具体工作 |
|------|----------|
| 4.1 | Concurrent PR 支持（多 PR 并行 replay 不冲突） |
| 4.2 | Sandbox 资源管理（TTL + cleanup） |
| 4.3 | Monitoring（Datadog metrics + alerts） |
| 4.4 | Recording SDK (Spring Boot Starter) |

---

## 13. Technical Dependencies

| 依赖 | 用途 |
|------|------|
| langgraph ≥0.2.0 | StateGraph, Checkpointing |
| langchain-core ≥0.3.0 | BaseChatModel, Messages |
| langchain-google-genai ≥2.0.0 | Gemini 2.5 Flash via Gateway |
| Docker SDK ≥7.0 | Sandbox management |
| pyyaml ≥6.0 | Spec parsing |
| jsonpath-ng ≥1.6 | L2 assertion execution |

---

## 14. Risk Mitigation

| 风险 | 严重度 | 缓解 |
|------|--------|------|
| Pipeline 耗时过长 (>5min) | 中 | timeout per node (60s) + cancel |
| Generator retry 死循环 | 高 | max 3 rounds + NEEDS_HUMAN_REVIEW |
| Sandbox 资源泄漏 | 高 | finally cleanup + container TTL |
| LLM 调用成本 | 中 | prompt size limit + context reuse |
| Quality Gate 过严 | 中 | max 2 轮 QG + auto-degrade to WARN |

---

## 15. Success Metrics

| 指标 | 目标 |
|------|------|
| Pipeline 端到端耗时 | < 3 min (无 sandbox) / < 8 min (含 sandbox) |
| Generator 一次通过率 | > 60% |
| Executor 环境失败率 | < 10% |
| Quality Gate GO 率 | > 70% |
| 真实 Bug 检出率 | 待积累数据 |

---

## Appendix: POC 实现进展 (2026-05-22)

### Flow A 完整实现状态

| 组件 | 文件 | 状态 |
|------|------|------|
| LangGraph Pipeline | `tools/test_gen/agents/pipeline.py` | ✅ Context→Generator→Reviewer |
| Spec Quality Reviewer | `tools/test_gen/agents/pipeline.py` | ✅ 4 维度打分 |
| YAML→Karate 转换器 | `tools/test_gen/flow_a/spec_to_karate.py` | ✅ 两种格式支持 |
| PR 触发 → AI 分析 | `.github/workflows/ai-test-gen-trigger.yml` | ✅ push path filter |
| 人工审批 command | `.github/workflows/ai-test-gen-comment.yml` | ✅ `/approve-spec` |
| 测试 pending 指示 | `.github/workflows/ai-test-run.yml` | ✅ Check Run in_progress |
| CI 结果解析 | `.github/workflows/ai-test-report.yml` | ✅ workflow_run trigger |
| 循环防护 | commit message `[AI Test Gen]` 检查 | ✅ API-based |
| 脚本注入防护 | `env:` + `process.env` | ✅ 所有 workflow |

### 已验证的真实 Endpoints

通过 VPN 直连 staging (`fprtckt.fpr.stg-tvlk.cloud`)，录制了 5 个有效 endpoint：

| # | Endpoint | Protocol | 状态 |
|---|----------|----------|------|
| 1 | `POST /calculate/connecting` | JSON-RPC | ✅ |
| 2 | `POST /calculate/connecting/agentfare` | REST | ✅ (需 `Accept: application/json`) |
| 3 | `POST /pricing/ncrules/calc` | JSON-RPC | ✅ |
| 4 | `POST /calculate/bundling` | JSON-RPC | ✅ |
| 5 | `POST /calculate/ticket-option-basic-inventory` | JSON-RPC | ✅ |
| 6 | `POST /pricing/recalculate` | REST | ⚠️ 需有效 priceId |

**Seeds:** `tools/test_gen/replay/real_seeds.json`  
**录制脚本:** `wiremock-poc/scripts/07-record-all-endpoints.sh`

### Full Regression Generator (已验证)

```
输入: 5 seeds (4 endpoints)
输出: 19 scenarios, 52KB YAML spec
模型: Gemini 2.5 Flash (GenAI Gateway)
耗时: 91 seconds
```

### Flow A End-to-End Flow (已验证)

```
输入: PR #1596 (pricingSafeguardCommon)
输出: 11 Karate scenarios (connecting endpoint)
转换: spec_to_karate.py → .feature + 11 data JSON files
CI: ECS task 执行成功 (Tag filter: @ai-generated)
报告: tqs-test-report.tqs.staging-traveloka.com
```

### 已实现的 GitHub Workflows

```
fpr-fprtckt/.github/workflows/
├── ai-test-gen-trigger.yml    ← push *.java → 跨 repo 触发 AI pipeline
├── ai-test-gen-comment.yml    ← /approve-spec → 触发 Karate 生成
├── ai-test-run.yml            ← push ai-generated/** → pending Check Run
└── ai-test-report.yml         ← CI Test 完成 → 解析报告 → 最终 Check Run
```

### 跨 Repo 架构

```
┌───────────────────────────────┐     workflow_dispatch      ┌──────────────────────────────┐
│   traveloka/fpr-fprtckt       │ ───────────────────────▶  │  panlina-cmd/ai-test-gen-poc │
│                               │                           │                              │
│  PR push → ai-test-gen-trigger│                           │  LangGraph Pipeline:         │
│  /approve-spec → ai-test-gen- │                           │  Context → Generator →       │
│       comment                 │  ◀─────────────────────── │  Reviewer → spec_to_karate   │
│                               │     commit .feature files │                              │
│  CI Test (ECS) →              │                           │  Output: .feature + JSON     │
│    ai-test-report (parse)     │                           │                              │
└───────────────────────────────┘                           └──────────────────────────────┘
```

### Bot Commands (已集成)

```
@testgen regression --full              # 全量 regression
@testgen regression --full --api <x>    # 按 endpoint 过滤
@testgen regression --full --pr         # 生成 + 自动 PR
```

### PR Comment Commands (已集成)

```
/approve-spec    — 批准 AI spec → 生成 Karate 测试并提交到 PR
```

### 待实现 (Next Steps)

| 优先级 | 工作 | 说明 |
|--------|------|------|
| P0 | Merge PR #1609 | 所有 workflow 进入 default branch 后才能正常工作 |
| P1 | 端到端验收 | 真实 PR → AI 分析 → spec → approve → test → report |
| P1 | Karate report JSON 结构验证 | 确认 `karate-summary-json.txt` 字段名 |
| P2 | Lark 通知集成 | Check Run 结果推送到 Lark 群 |
| P2 | Flow B 实现 | 双镜像 replay + diff |
| P3 | Auto-approve 策略 | 高 confidence spec 自动执行 |
