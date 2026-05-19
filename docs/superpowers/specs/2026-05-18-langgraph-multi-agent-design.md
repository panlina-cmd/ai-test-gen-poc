# LangGraph Multi-Agent Test Generation Pipeline

**Date:** 2026-05-18  
**Status:** Draft  
**Parent:** [2026-05-15 AI Traffic Mutation Platform](2026-05-15-ai-traffic-mutation-platform-design.md)  
**Scope:** fprtckt service (Flight Pricing)，可扩展至其他服务

---

## 1. Overview

将当前线性 LLM 调用（extract → clarify → generate）重构为 **LangGraph Multi-Agent Pipeline**，实现：

- 职责分离：每个 Agent 专注单一任务，降低 prompt 复杂度
- 自审循环：Generator ↔ Reviewer 形成内部质量闭环
- 端到端执行：从 spec 生成到沙箱执行到质量评估一体化
- 可观测性：每个 Agent 节点完成后推送进度到 Lark

### 触发方式

| 触发源 | 模式 | 输入 |
|--------|------|------|
| PR Webhook | `shadow_comparison` | PR diff + PR summary/description + base branch |
| Lark Bot `@testgen genspec` | `feature` | PRD link / 文本描述 |
| Lark Bot `@testgen regression` | `regression` | API path / 最近变更 |
| 定时任务 (Cron) | `regression` | 高频 API 列表 |

> **PR Summary 作为 Design Context：** PR 触发时，Planner Agent 自动从 PR description/summary 中提取 dev 的变更意图、预期行为和边界条件，作为高优先级上下文（优先于纯 diff 分析）。Dev 无需额外操作，正常写 PR summary 即可。

---

## 2. Architecture

### 2.1 Pipeline Overview（6 Agents）

```
┌────────────────────────────────────────────────────────────────────────┐
│                      LangGraph StateGraph                              │
│                                                                        │
│  ┌──────────┐   ┌───────────┐   ┌─────────────┐   ┌──────────────┐  │
│  │ Planner  │ → │  Context  │ → │  Generator  │ → │   Reviewer   │  │
│  │  Agent   │   │   Agent   │   │    Agent    │   │    Agent     │  │
│  └──────────┘   └───────────┘   └──────┬──────┘   └──────┬───────┘  │
│                                         ▲                  │          │
│                                         │    reject (≤3x)  │          │
│                                         └──────────────────┘          │
│                                                            │ pass     │
│                                                            ▼          │
│                                                   ┌──────────────┐   │
│                                                   │   Executor   │   │
│                                                   │    Agent     │   │
│                                                   └──────┬───────┘   │
│                                              ┌───────────┼────────┐  │
│                                              │           │        │  │
│                                          env_fail    test_fail   pass │
│                                           (retry)       │        │   │
│                                                         ▼        ▼   │
│                                                  ┌─────────────────┐ │
│                                                  │  Quality Gate   │ │
│                                                  │     Agent       │ │
│                                                  └────────┬────────┘ │
│                                                    ┌──────┼──────┐   │
│                                                    │      │      │   │
│                                                  NO-GO  WARN    GO   │
│                                                    │      │      │   │
│                                                    ▼      ▼      ▼   │
│                                              [Generator] [Report [Final│
│                                              补充 case]  +warn] Report]│
└────────────────────────────────────────────────────────────────────────┘
```

### 2.2 State Schema

```python
from typing import TypedDict, Literal, Optional
from langgraph.graph import StateGraph

class PipelineState(TypedDict):
    # --- Input ---
    trigger_type: Literal["pr", "genspec", "regression", "cron"]
    mode: Literal["feature", "regression", "shadow_comparison"]
    input_data: dict  # PR diff / PRD text / API path
    
    # --- Planner output ---
    plan: dict  # context_needs, generation_strategy, target_endpoints
    
    # --- Context output ---
    context: dict  # code_snippets, seeds, feature_controls, call_chains, apm_data
    
    # --- Generator output ---
    spec_yaml: str  # Generated YAML spec
    environment_prep: dict  # Setup requirements
    
    # --- Reviewer output ---
    review_result: Literal["pass", "reject"]
    review_feedback: list[dict]  # Structured feedback per dimension
    review_round: int  # Current retry count (max 3)
    
    # --- Executor output ---
    execution_result: dict  # per-scenario pass/fail/error
    executor_diagnosis: Optional[dict]  # failure classification
    executor_retry_count: int
    
    # --- Quality Gate output ---
    quality_verdict: Literal["GO", "NO_GO", "GO_WITH_WARNINGS"]
    coverage_score: float  # 0-100
    confidence_score: float  # 0-100
    gap_report: list[dict]  # Missing scenarios
    quality_gate_round: int
    
    # --- Meta ---
    lark_thread_id: str
    requester: str  # sender_open_id
    progress_messages: list[str]  # Sent to Lark
```

### 2.3 Checkpointing & Async Execution

```python
from langgraph.checkpoint.sqlite import SqliteSaver

# Phase 1: SQLite (后续迁移 Redis)
checkpointer = SqliteSaver.from_conn_string("checkpoints.db")

graph = StateGraph(PipelineState)
# ... add nodes ...
app = graph.compile(checkpointer=checkpointer)

# 异步调用 + 进度推送
async def run_pipeline(input_data, lark_thread_id):
    config = {"configurable": {"thread_id": lark_thread_id}}
    
    async for event in app.astream(input_data, config):
        node_name = list(event.keys())[0]
        await push_lark_progress(lark_thread_id, f"✅ {node_name} 完成")
```

---

## 3. Agent Specifications

### 3.1 Planner Agent

**职责：** 分析输入，制定执行计划

```yaml
planner_agent:
  input: trigger_type, input_data
  output: plan
  
  logic:
    - 分析 trigger 类型 → 确定 mode (feature/regression/shadow_comparison)
    - PR trigger → 解析 PR summary/description 提取 dev 意图:
        - 变更目的 (what & why)
        - 预期行为变更 (哪些 endpoint 受影响)
        - dev 已知的边界条件
        - 关联的 Lark Doc / PRD 链接
    - 识别目标 endpoints (从 PR summary + diff 中提取关键词，匹配知识库)
    - 制定 context 收集策略：
        - PR trigger → need: pr_summary, diff, seeds, feature_controls, call_chain
        - PRD trigger → need: prd_text, related_endpoints, seeds
        - Regression → need: api_path, recent_changes, historical_seeds
    - 确定 generation 策略：
        - 新功能 → feature mode (边界值 + 等价类 + 异常路径)
        - 回归 → regression mode (shadow comparison + diff assertions)
    
  context_priority:  # PR 触发时的上下文优先级
    1: "PR summary/description (dev 意图，最权威)"
    2: "Code diff (实际改动)"
    3: "知识库 (endpoint 架构、call chain)"
    4: "Lark Doc (如 PR summary 中有链接则抓取)"
    5: "Seeds (历史流量样本)"
    
  knowledge_injection:
    - 服务架构知识 (10 APIs, 37 endpoints)
    - Endpoint 间依赖关系 (call chains)
```

### 3.2 Context Agent

**职责：** 收集生成所需的全部上下文

```yaml
context_agent:
  input: plan
  output: context
  
  tools:
    read_wiki:
      description: "从 Lark Wiki 读取 PRD/技术文档"
      impl: lark_wiki_api
    
    read_code:
      description: "读取相关代码片段（endpoint handler, service, repository）"
      impl: git_api + file_reader
    
    load_seeds:
      description: "从 WireMock PayloadSampleStore 加载种子流量"
      impl: payload_sample_store.pick()
    
    query_apm:
      description: "查询 Datadog APM 获取调用链和错误率"
      impl: datadog_mcp (OAuth via /tmp/mcp-dd/)
    
    scan_feature_controls:  # ← 来自 §11.5
      description: "扫描代码中的 featureControl.isEnabled() 调用"
      impl: "grep + AST analysis"
      output: "list of feature flags affecting target endpoints"
    
    scan_conditions:  # ← 来自 §11.5
      description: "扫描 @ConditionalOnProperty, if/switch 分支"
      impl: "grep + AST analysis"
      output: "list of conditional paths requiring setup"
  
  output_schema:
    code_snippets: "相关代码片段（handler + service + model）"
    seeds: "WireMock 种子数据 (max 5 per endpoint)"
    feature_controls: "feature flags list + current values"
    call_chains: "endpoint 内部调用链路"
    conditional_paths: "需要特定配置才能触达的分支"
    apm_insights: "错误率、P99 延迟、热点路径"
```

### 3.3 Generator Agent

**职责：** 基于 context 生成 YAML test spec

```yaml
generator_agent:
  input: plan, context, review_feedback (optional, for retry)
  output: spec_yaml, environment_prep
  
  knowledge_injection:  # ← 来自 test-master
    test_design_techniques:
      - "等价类划分：正常值 / 边界值 / 异常值"
      - "边界值分析：min-1, min, min+1, max-1, max, max+1"
      - "Pairwise 组合：多参数组合时用最少 case 覆盖所有 pair"
      - "Risk-Based 优先级：P0 核心路径 exhaustive，P3 rare 场景 smoke"
    
    assertion_best_practices:
      - "断言具体值，不断言 truthy (expect(result).toBe(90) not toBeTruthy())"
      - "Mock 只 mock 外部依赖，内部逻辑用真实实现"
      - "Mock 响应必须完整反映真实 API 结构"
    
    three_layer_assertions:  # ← 来自 §11.5
      L1_structural:
        - "HTTP status code 验证"
        - "Response schema 结构验证 (required fields, types)"
        - "不依赖环境状态"
      L2_logical:
        - "具体值断言 (jsonpath + expected value)"
        - "必须有对应的 environment_prep 保证数据对齐"
        - "示例：$.result[0].finalPrice == 150.0 (前提：seed 设置了 basePrice=200, discount=25%)"
      L3_behavioral:
        - "Snapshot 比对 (baseline 来自 sandbox，非 prod)"
        - "用于回归检测：新版本 vs 旧版本的 response diff"
        - "Shadow comparison mode 专用"
  
  output_format:  # YAML spec (参考 §5.2)
    scenarios:
      - intent: "string - 测试意图"
        type: "happy_path | edge_case | error_case | regression"
        priority: "P0 | P1 | P2 | P3"
        environment_prep:  # ← 来自 §11.5
          ensure_config:
            - key: "feature.x.enabled"
              value: true
              verify: "GET /internal/config/feature.x → 200"
          seed_data:
            - action: "POST /internal/test/seed"
              payload: "{...}"
              verify: "GET /api/check → expected state"
        steps:
          - action: "call | replay | replay_both"
            endpoint: "POST /v2/calculate"
            payload: "{...}"
            mutations: [{field: "$.x", strategy: "boundary", value: 0}]
        assertions:
          - layer: "L1"
            type: "status_code"
            expected: 200
          - layer: "L1"
            type: "schema"
            schema_ref: "calculate_response_v2"
          - layer: "L2"
            type: "jsonpath"
            path: "$.result[0].finalPrice"
            operator: "equals"
            expected: 150.0
          - layer: "L3"
            type: "snapshot"
            baseline_source: "sandbox_self"
            ignore_paths: ["$.timestamp", "$.requestId"]
        expected_diffs:  # shadow_comparison mode only
          - path: "$.result[0].safeguardStatus"
            reason: "New safeguard feature in this PR"
```

### 3.4 Reviewer Agent

**职责：** 多维度审查 spec 质量，拒绝不合格的 spec

```yaml
reviewer_agent:
  input: spec_yaml, context, plan
  output: review_result (pass/reject), review_feedback
  
  review_dimensions:
    structural_validity:
      weight: 0.2
      checks:
        - "YAML schema 合法性"
        - "所有 required fields 都存在"
        - "action 类型合法 (call/replay/replay_both)"
        - "assertion layer 标注正确"
    
    logical_correctness:
      weight: 0.3
      checks:
        - "mutation 值在业务合理范围内"
        - "assertion expected 值与 seed + mutation 逻辑一致"
        - "L2 assertion 有对应的 environment_prep"  # ← §11.5
        - "L3 baseline_source 不是 prod"  # ← §11.5
        - "expected_diffs 每项有 reason"  # ← §11.5
    
    coverage_completeness:
      weight: 0.3
      checks:
        - "plan 中所有 intent types 都有对应 scenario"
        - "happy_path + error_case + edge_case 都覆盖"
        - "feature_controls 中每个 flag 至少有 enabled/disabled 两个 case"
        - "conditional_paths 中每个分支都被测试"
    
    actionability:
      weight: 0.2
      checks:
        - "endpoint path 真实存在于服务中"
        - "seed 数据格式与 WireMock store 兼容"
        - "environment_prep 的 verify step 可执行"
    
    anti_pattern_detection:  # ← 来自 test-master
      checks:
        - "是否在测试 mock 行为而非真实输出"
        - "mock 数据是否完整反映真实 API 响应"
        - "scenarios 之间是否有顺序依赖 (应独立)"
        - "assertion 是否过于宽泛 (只检查 status 200)"
  
  scoring:
    pass_threshold: 0.75  # 加权分 ≥ 75% 则 pass
    reject_feedback: "structured list of issues + suggested fixes"
  
  retry_policy:
    max_rounds: 3
    escalation: "超过 3 轮 → 输出当前最佳版本 + 标注 NEEDS_HUMAN_REVIEW"
```

### 3.5 Executor Agent

**职责：** 在沙箱中执行 spec，收集结果，诊断失败

```yaml
executor_agent:
  input: spec_yaml (reviewed & passed)
  output: execution_result, executor_diagnosis
  
  workflow:
    1_deploy_sandbox:
      - "拉取 Docker image (PR branch)"
      - "启动 sandbox container"
      - "等待 health check pass"
      - "shadow mode: 部署 old + new 两个 image"
    
    2_setup_environment:
      - "执行 environment_prep.ensure_config"
      - "执行 environment_prep.seed_data"
      - "运行 verify steps 确认 setup 成功"
    
    3_execute_scenarios:
      - "逐个执行 scenario steps"
      - "replay: 从 WireMock store 加载 seed → 发送请求"
      - "replay_both: 先 old image，再 new image"
      - "记录每个 step 的 response"
    
    4_run_assertions:
      - "L1: 检查 status code + schema"
      - "L2: 执行 jsonpath 断言"
      - "L3: 对比 snapshot (sandbox baseline vs current)"
      - "Shadow: diff old_response vs new_response"
    
    5_collect_results:
      per_scenario:
        - status: "PASS | FAIL | ERROR | SKIPPED"
        - duration_ms: int
        - assertion_results: list
        - response_snapshot: dict
  
  failure_classification:  # ← 来自 test-master (5 Whys methodology)
    env_failure:
      symptoms: "sandbox 启动失败 / health check timeout / connection refused"
      action: "Executor 自身 retry (≤3次)"
    
    spec_failure:
      symptoms: "assertion expected 值明显错误 / endpoint 404 / payload schema mismatch"
      action: "生成 structured feedback → 回退到 Generator"
      feedback_template:
        scenario_id: "which scenario failed"
        failure_type: "assertion_mismatch | endpoint_not_found | schema_error"
        actual_value: "what was returned"
        expected_value: "what spec expected"
        suggestion: "AI 分析的可能原因和修复建议"
    
    real_bug:
      symptoms: "assertion 合理但结果错误 / 多个 scenario 同一 pattern 失败"
      action: "跳过 Quality Gate → 直接生成 Bug Report"
      report_template:
        severity: "CRITICAL | HIGH | MEDIUM"
        summary: "一句话描述 bug"
        evidence: "失败的 scenarios + actual responses"
        affected_endpoints: list
        suggested_root_cause: "基于 call chain 分析"
  
  retry_policy:
    env_retry_max: 3
    spec_retry: "回 Generator (计入 review_round)"
```

### 3.6 Quality Gate Agent

**职责：** 最终质量评估，决定是否发布测试报告

```yaml
quality_gate_agent:
  input: execution_result, spec_yaml, plan, context
  output: quality_verdict, coverage_score, confidence_score, gap_report
  
  knowledge_injection:  # ← 来自 test-master
    risk_based_testing:
      P0_critical: "核心路径 → 需要 exhaustive 覆盖 (所有 happy + error + edge)"
      P1_high: "常用功能 → comprehensive (happy + 主要 error)"
      P2_medium: "次要功能 → standard (happy + 1-2 edge)"
      P3_low: "罕见场景 → smoke only (happy path)"
    
    coverage_calculation:
      # Defect Removal Efficiency
      formula: "覆盖的 diff 分支数 / 总 diff 分支数 × 100"
      target: ">= 80%"
    
    quality_metrics:
      coverage_score:
        description: "PR diff 中被测试覆盖的分支比例"
        calculation: "tested_branches / total_branches * 100"
      confidence_score:
        description: "assertion 完整性和可靠性评分"
        factors:
          - "L1 覆盖率 (基础分)"
          - "L2 有 env_prep 对齐 (加分)"
          - "L3 有 sandbox baseline (加分)"
          - "anti-pattern 数量 (扣分)"
      risk_score:
        description: "未覆盖的高风险路径数量"
        calculation: "count(P0/P1 paths not tested)"
  
  checks:
    coverage_analysis:
      - "PR diff 中所有新增/修改的分支是否被覆盖"
      - "高频 API 路径是否有回归 scenario"
      - "feature_controls 的 enabled/disabled 分支是否都测了"
      - "error handling paths 是否覆盖"
    
    anti_pattern_detection:  # ← test-master 5 anti-patterns
      - "testing_mock_behavior: scenario 是否只验证了 mock 返回值"
      - "incomplete_mocks: seed 数据是否缺少关键字段"
      - "order_dependent: scenarios 之间是否有隐式依赖"
      - "over_mocking: 是否所有外部调用都被 mock 了"
      - "too_broad_assertions: 只检查 status 200 不检查 body"
    
    defect_prediction:
      - "基于历史失败模式预测高风险 scenario"
      - "标注最可能漏掉 bug 的未覆盖路径"
  
  verdicts:
    GO:
      condition: "coverage ≥ 80% AND confidence ≥ 75% AND risk_score == 0"
      action: "输出最终测试报告"
    
    GO_WITH_WARNINGS:
      condition: "coverage ≥ 60% AND confidence ≥ 60%"
      action: "输出报告 + 标注 warnings + gap_report 给 human review"
    
    NO_GO:
      condition: "coverage < 60% OR confidence < 60% OR risk_score > 2"
      action: "反馈 gap_report 给 Generator → 补充 scenarios → 重跑"
      max_rounds: 2  # Quality Gate 最多反馈 2 轮
      escalation: "超过 2 轮 → GO_WITH_WARNINGS + 标注 NEEDS_HUMAN_REVIEW"
```

---

## 4. State Transitions & Routing

### 4.1 Conditional Edges

```python
def route_after_reviewer(state: PipelineState) -> str:
    if state["review_result"] == "pass":
        return "executor"
    elif state["review_round"] >= 3:
        return "executor"  # 放行最佳版本，标注 NEEDS_HUMAN_REVIEW
    else:
        return "generator"  # retry

def route_after_executor(state: PipelineState) -> str:
    diagnosis = state.get("executor_diagnosis", {})
    failure_type = diagnosis.get("type")
    
    if failure_type == "env_failure":
        if state["executor_retry_count"] < 3:
            return "executor"  # self-retry
        return "quality_gate"  # 放弃，报告环境问题
    elif failure_type == "spec_failure":
        return "generator"  # 回 Generator 修正
    elif failure_type == "real_bug":
        return "report_bug"  # 跳过 QG，直接报告
    else:
        return "quality_gate"  # pass → 进入 QG

def route_after_quality_gate(state: PipelineState) -> str:
    if state["quality_verdict"] == "GO":
        return "final_report"
    elif state["quality_verdict"] == "GO_WITH_WARNINGS":
        return "final_report"  # 带 warnings
    elif state["quality_gate_round"] >= 2:
        return "final_report"  # 强制结束，标注 NEEDS_HUMAN_REVIEW
    else:
        return "generator"  # 补充 case
```

### 4.2 Graph Construction

```python
from langgraph.graph import StateGraph, END

graph = StateGraph(PipelineState)

# Add nodes
graph.add_node("planner", planner_agent)
graph.add_node("context", context_agent)
graph.add_node("generator", generator_agent)
graph.add_node("reviewer", reviewer_agent)
graph.add_node("executor", executor_agent)
graph.add_node("quality_gate", quality_gate_agent)
graph.add_node("final_report", generate_final_report)
graph.add_node("report_bug", generate_bug_report)

# Linear edges
graph.add_edge("planner", "context")
graph.add_edge("context", "generator")
graph.add_edge("generator", "reviewer")

# Conditional edges
graph.add_conditional_edges("reviewer", route_after_reviewer)
graph.add_conditional_edges("executor", route_after_executor)
graph.add_conditional_edges("quality_gate", route_after_quality_gate)

# Terminal edges
graph.add_edge("final_report", END)
graph.add_edge("report_bug", END)

# Entry
graph.set_entry_point("planner")
```

---

## 5. Traffic Recording (Seed Capture)

### 5.1 Overview

应用层 Filter 采样录制生产流量，解压解密后存储为 seed，供 Pipeline 使用：

```
Production Traffic
       │
       ▼
┌──────────────────────────────────┐
│  fprtckt Application             │
│                                  │
│  Request → [Decompress/Decrypt]  │
│         → [Sampling Filter]      │
│         → [PII Scrubbing]        │
│         → [Seed Storage]         │
│                                  │
│  Normal processing continues...  │
└──────────────────────────────────┘
       │
       ▼
┌──────────────────┐
│   Seed Store     │
│   (S3 / Local)   │
└──────────────────┘
       │
       ├──→ Context Agent (load_seeds tool)
       ├──→ Regression spec 生成
       └──→ 新功能测试上下文
```

### 5.2 Sampling Filter 设计

```java
@Component
public class TrafficRecordingFilter implements Filter {
    
    @Value("${traffic.recording.sample-rate:0.01}")  // 1% 采样
    private double sampleRate;
    
    @Value("${traffic.recording.enabled:false}")
    private boolean enabled;
    
    @Value("${traffic.recording.target-apis}")  // 指定录制的 API
    private List<String> targetApis;
    
    @Override
    public void doFilter(ServletRequest req, ServletResponse res, FilterChain chain) {
        HttpServletRequest request = (HttpServletRequest) req;
        
        if (!enabled || !shouldSample(request)) {
            chain.doFilter(req, res);
            return;
        }
        
        // 1. 包装 request/response 以捕获 body
        CachedBodyRequest wrappedReq = new CachedBodyRequest(request);
        CachedBodyResponse wrappedRes = new CachedBodyResponse((HttpServletResponse) res);
        
        chain.doFilter(wrappedReq, wrappedRes);
        
        // 2. 异步存储 seed（不阻塞主流程）
        asyncRecordSeed(wrappedReq, wrappedRes);
    }
    
    private boolean shouldSample(HttpServletRequest request) {
        String path = request.getRequestURI();
        return targetApis.stream().anyMatch(path::startsWith)
            && ThreadLocalRandom.current().nextDouble() < sampleRate;
    }
}
```

### 5.3 解压解密 + PII 脱敏

```java
private void asyncRecordSeed(CachedBodyRequest req, CachedBodyResponse res) {
    executor.submit(() -> {
        // 1. 解压（如 gzip body）
        byte[] rawBody = req.getCachedBody();
        String body = decompress(rawBody, req.getHeader("Content-Encoding"));
        
        // 2. 解密（如加密的 payload 字段）
        String decryptedBody = decryptIfNeeded(body, req.getHeader("X-Encryption-Key"));
        
        // 3. PII 脱敏
        String scrubbedBody = piiScrubber.scrub(decryptedBody);
        String scrubbedResponse = piiScrubber.scrub(res.getCachedBody());
        
        // 4. 构造 Seed 对象
        Seed seed = Seed.builder()
            .id(UUID.randomUUID().toString())
            .endpoint(req.getMethod() + " " + req.getRequestURI())
            .requestHeaders(filterSensitiveHeaders(req))
            .requestBody(scrubbedBody)
            .responseStatus(res.getStatus())
            .responseBody(scrubbedResponse)
            .recordedAt(Instant.now())
            .serviceVersion(BuildInfo.getVersion())
            .build();
        
        // 5. 存储
        seedStore.save(seed);
    });
}
```

### 5.4 PII 脱敏规则

```yaml
pii_scrubbing:
  # Header 过滤（直接移除）
  remove_headers:
    - Authorization
    - Cookie
    - X-Auth-Token
    - X-Session-Id
  
  # Body 字段脱敏（替换为 mask）
  mask_fields:
    - "$.passenger[*].name"        → "***"
    - "$.passenger[*].phone"       → "***"
    - "$.passenger[*].email"       → "***@***.com"
    - "$.passenger[*].idNumber"    → "***"
    - "$.payment.cardNumber"       → "****-****-****-{last4}"
    - "$.contact.phoneNumber"      → "+**-***-****"
  
  # 保留的业务字段（不脱敏）
  preserve_fields:
    - "$.routeId"
    - "$.flightNumber"
    - "$.fareClass"
    - "$.price.*"
    - "$.rules.*"
```

### 5.5 Seed Storage Schema

```yaml
seed:
  id: "uuid"
  endpoint: "POST /v2/calculate"
  service_version: "fprtckt-2.34.1"
  recorded_at: "2026-05-18T10:23:45Z"
  
  request:
    method: "POST"
    path: "/v2/calculate"
    headers: {Content-Type: "application/json", X-Request-Id: "abc"}
    body: "{...scrubbed JSON...}"
  
  response:
    status: 200
    headers: {Content-Type: "application/json"}
    body: "{...scrubbed JSON...}"
  
  metadata:
    sample_rate: 0.01
    route_id: "CGK-DPS"
    has_pii_scrubbed: true
    ttl_days: 30  # 30天后过期
```

### 5.6 Storage Backend

Seed 文件特点：大 body（KB~MB 级）、低频写入、需持久化、不可丢失。**统一使用 S3 存储**（不用 Redis，避免内存浪费和数据丢失风险）。

```yaml
storage:
  backend: "S3"
  bucket: "fprtckt-test-seeds"
  prefix: "seeds/v1/{service}/{endpoint_hash}/{date}/"
  format: "JSON (gzip compressed)"
  encryption: "SSE-S3"
  
  naming: "seeds/v1/fprtckt/calculate_v2/2026-05-19/{seed_id}.json.gz"
  
  index:
    # 轻量索引存 DynamoDB / SQLite，用于快速查询
    # S3 只做 blob 存储
    backend: "DynamoDB (prod) / SQLite (POC)"
    schema:
      seed_id: "primary key"
      endpoint: "GSI - 按 endpoint 查询"
      recorded_at: "sort key - 按时间排序"
      service_version: "记录来源版本"
      tags: "error / slow / large_payload"
  
  lifecycle:
    transition_to_IA: 7 days      # 7天后转 Infrequent Access
    transition_to_glacier: 60 days # 60天后转 Glacier（保留用于历史对比）
    expire: 180 days               # 180天后删除
  
  limits:
    max_seeds_per_endpoint: 200    # 每个 endpoint 最多保留 200 个
    max_body_size: 2MB             # 超过 2MB 只存 schema + 关键字段
    
  access:
    write: "fprtckt service IAM role (recording filter)"
    read: "test-gen-service IAM role (context agent)"
```

### 5.7 Seed 在 Pipeline 中的使用

| 用途 | 调用方 | 说明 |
|------|--------|------|
| **Regression 上下文** | Context Agent → `load_seeds` | 加载最近 N 个 seed 作为 replay 基准 |
| **新功能测试参考** | Context Agent → `load_seeds` | 提供真实 request 结构作为 mutation 基准 |
| **Shadow Comparison** | Executor Agent | 用 seed 同时请求 old/new image |
| **Schema 推断** | Generator Agent | 从多个 seed response 推断 response schema |
| **边界值发现** | Generator Agent | 分析 seed 中的字段值范围，生成边界值 case |

### 5.8 采样策略配置

```yaml
sampling_config:
  global_rate: 0.01  # 默认 1%
  
  # 按 API 覆盖重要路径
  per_api_overrides:
    "/v2/calculate": 0.05        # 核心 API，5% 采样
    "/v2/search": 0.02           # 高频 API
    "/v1/nc-pricing-rules": 0.10 # 低频但重要
    "/internal/*": 0.0           # 内部 API 不录
  
  # 按条件录制（确保边界 case 被采到）
  conditional_capture:
    - condition: "response.status >= 400"
      rate: 1.0  # 所有错误请求全录
    - condition: "request.body.passengers.size() > 5"
      rate: 0.5  # 大 payload 增加采样
    - condition: "response.latency_ms > 1000"
      rate: 1.0  # 慢请求全录
```

---

## 6. Lark Bot Integration

### 5.1 进度推送

Pipeline 每个 node 完成后推送 Lark 消息：

```python
PROGRESS_MESSAGES = {
    "planner": "📋 执行计划制定完成，开始收集上下文...",
    "context": "🔍 上下文收集完成 ({n_seeds} seeds, {n_endpoints} endpoints)...",
    "generator": "⚙️ YAML Spec 生成完成 ({n_scenarios} scenarios)...",
    "reviewer": "✅ Review 通过 (score: {score}/100)，开始执行...",
    "reviewer_reject": "🔄 Review 发现问题，正在修正 (round {n}/3)...",
    "executor": "🧪 沙箱执行完成 ({pass_count}/{total} passed)...",
    "quality_gate": "🏁 质量评估: {verdict} (coverage: {coverage}%)",
}
```

### 5.2 命令映射

| Lark 命令 | Pipeline 参数 |
|-----------|--------------|
| `@testgen genspec <PRD_URL>` | trigger=genspec, mode=feature |
| `@testgen regression <API_PATH>` | trigger=regression, mode=regression |
| PR Webhook | trigger=pr, mode=shadow_comparison |

### 5.3 中断与查询

```python
# 用户可以查询当前进度
@testgen status  → 返回当前 node + elapsed time

# 用户可以取消
@testgen cancel  → 中断 pipeline，清理 sandbox

# 用户可以人工介入
@testgen approve  → 跳过 Quality Gate NO_GO，强制输出
```

---

## 7. Knowledge Injection Strategy

### 6.1 服务架构知识（全局）

所有 Agent 共享的基础知识，注入方式：system prompt

```
来源: tools/test_gen/knowledge/__init__.py
内容: 10 APIs, 37 endpoints, call chains, computation steps
大小: ~3,444 chars
```

### 6.2 Test-Master 知识（按 Agent 分配）

| Agent | 注入的 test-master 知识 | 注入方式 |
|-------|----------------------|---------|
| Generator | 测试设计技术（边界值、等价类、Pairwise）；Assertion 写法（具体值断言）；Mock 完整性 | system prompt |
| Reviewer | 5 大 Anti-Pattern 检测规则；覆盖度评估标准 | system prompt + scoring rules |
| Executor | 失败分类方法论（5 Whys）；Root cause 分析模板 | system prompt |
| Quality Gate | Risk-Based 优先级矩阵；DRE 覆盖度计算；Quality Gate checklist | system prompt + scoring functions |

### 6.3 §11.5 Review Feedback 知识

| 知识点 | 注入 Agent | 具体影响 |
|--------|-----------|---------|
| 3-Layer Assertions (L1/L2/L3) | Generator + Reviewer | Generator 按层生成；Reviewer 按层验证 |
| Environment Prep schema | Generator + Executor | Generator 生成 setup steps；Executor 执行 verify |
| Shadow Comparison mode | Planner + Generator + Executor | Planner 路由；Generator 输出 expected_diffs；Executor 双 image 对比 |
| Feature Control 扫描 | Context Agent | 新增 scan_feature_controls tool |
| baseline 来源约束 | Reviewer | reject if baseline_source == "prod" |

---

## 8. Output Formats

### 7.1 Final Report (GO / GO_WITH_WARNINGS)

```yaml
report:
  summary:
    mode: feature | regression | shadow_comparison
    trigger: "PR #123 / genspec / cron"
    total_scenarios: 12
    passed: 10
    failed: 1
    skipped: 1
    coverage_score: 85
    confidence_score: 78
    verdict: GO_WITH_WARNINGS
  
  scenarios:
    - id: "calc-boundary-max"
      intent: "Calculate with max passenger count"
      status: PASS
      duration_ms: 234
      assertions: {L1: 2/2, L2: 3/3, L3: 0/0}
    
    - id: "calc-negative-price"
      intent: "Handle negative base price"
      status: FAIL
      duration_ms: 189
      failure:
        layer: L2
        assertion: "$.error.code == INVALID_PRICE"
        actual: "$.error.code == INTERNAL_ERROR"
        diagnosis: "Missing input validation for negative prices"
  
  warnings:
    - "P1 path '/v2/search' not covered (no seeds available)"
    - "Feature flag 'pricing.safeguard.v2' only tested in enabled state"
  
  environment_prep_executed:
    - config: "pricing.newAlgo.enabled = true"
      verify: PASS
    - seed: "POST /internal/test/seed"
      verify: PASS
```

### 7.2 Bug Report (real_bug detected)

```yaml
bug_report:
  severity: HIGH
  summary: "Negative base price causes INTERNAL_ERROR instead of validation error"
  
  evidence:
    scenario: "calc-negative-price"
    endpoint: "POST /v2/calculate"
    input: {basePrice: -100, passengers: 2}
    expected: {status: 400, error: {code: "INVALID_PRICE"}}
    actual: {status: 500, error: {code: "INTERNAL_ERROR"}}
  
  affected_endpoints:
    - "POST /v2/calculate"
    - "POST /v2/batch-calculate"  # Same validation logic
  
  root_cause_analysis:
    call_chain: "CalculateHandler → PriceEngine.compute() → NPE at line 142"
    suggestion: "Add input validation before PriceEngine.compute()"
  
  related_pr: "#123"
  triggered_by: "New code path introduced in PR"
```

---

## 9. Implementation Plan

### Phase 1: Core Pipeline (Week 1-2)

- 安装 `langgraph` + `langchain-core` 依赖
- 实现 StateGraph + State Schema
- 实现 Planner Agent (routing logic)
- 实现 Generator Agent (复用现有 spec_generator.py)
- 实现 Reviewer Agent (4 维度 scoring)
- SQLite checkpointing
- Lark Bot 集成（进度推送）

### Phase 2: Execution (Week 3-4)

- 实现 Context Agent tools (read_code, load_seeds, scan_feature_controls)
- 实现 Executor Agent (Docker sandbox 部署 + 执行)
- 失败分类 + routing 逻辑
- Shadow comparison mode

### Phase 3: Quality Gate (Week 5)

- 实现 Quality Gate Agent (coverage + anti-pattern + risk scoring)
- NO_GO → Generator 补充循环
- 最终报告生成

### Phase 4: Traffic Recording (Week 6)

- 实现 TrafficRecordingFilter (应用层 Filter)
- 解压解密 pipeline (gzip + 业务加密)
- PII 脱敏模块
- Seed Storage (Local → S3)
- 采样策略配置 (per-API rate + conditional capture)
- Seed 过期清理 (TTL 30 days)

### Phase 5: Production Hardening (Week 7-8)

- Redis 迁移（替换 SQLite checkpointer）
- 并发 pipeline 支持（多 PR 同时跑）
- Monitoring & alerting
- PR Webhook 集成

---

## 10. Technical Dependencies

| 依赖 | 版本 | 用途 |
|------|------|------|
| langgraph | ≥0.2.0 | StateGraph, Checkpointing |
| langchain-core | ≥0.3.0 | BaseChatModel, Messages |
| langchain-google-genai | ≥2.0.0 | Gemini 2.5 Flash via Gateway |
| SQLite (stdlib) | - | Phase 1 checkpointing |
| Redis (后续) | ≥7.0 | Phase 4 checkpointing |
| Docker SDK | ≥7.0 | Executor sandbox management |
| pyyaml | ≥6.0 | Spec parsing |
| jsonpath-ng | ≥1.6 | L2 assertion execution |

---

## 11. Risk Mitigation

| 风险 | 严重度 | 缓解措施 |
|------|--------|---------|
| Pipeline 耗时过长（>5min） | 中 | 进度推送 + timeout per node (60s) + 用户可 cancel |
| Generator 陷入 retry 死循环 | 高 | max 3 rounds + 强制放行 + NEEDS_HUMAN_REVIEW 标注 |
| Sandbox 资源泄漏 | 高 | finally block 清理 + 定时 GC + container TTL |
| LLM 调用成本失控 | 中 | 每个 node prompt 大小限制 + 复用 context 不重复获取 |
| Quality Gate 过于严格导致永远 NO_GO | 中 | max 2 轮 QG feedback + 自动降级为 GO_WITH_WARNINGS |
| Checkpointing 数据膨胀 | 低 | TTL 7 天自动清理 + 只存 key state 不存 raw responses |

---

## 12. Success Metrics

| 指标 | 目标 | 测量方式 |
|------|------|---------|
| Pipeline 端到端耗时 | < 3 min (无 sandbox) / < 8 min (含 sandbox) | Checkpointing timestamps |
| Generator → Reviewer 一次通过率 | > 60% | review_round == 1 的比例 |
| Executor 环境失败率 | < 10% | env_failure / total_executions |
| Quality Gate GO 率 | > 70% | GO / (GO + WARN + NO_GO) |
| 真实 Bug 检出率 | 待定（需积累数据） | real_bug reports vs actual bugs in prod |
| 用户满意度 | > 4/5 | Lark feedback 收集 |
