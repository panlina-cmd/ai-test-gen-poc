# AI 驱动的流量回放与变异集成测试平台

**Date:** 2026-05-15
**Status:** ⚠️ **Superseded / V3 future** — 当前主线已回退至 [2026-05-18 context-enrichment-pivot](2026-05-18-context-enrichment-pivot.md)。本文档保留作为 V3 future 选项参考(沙箱执行 + 流量变异 + self-heal),**不作为当前迭代的实施依据**。
**Scope:** fprtckt service (Flight Pricing)，可扩展至其他服务

> **回撤原因(详见 pivot doc):** 生产流量采集需重 infra 改造、沙箱启动慢、种子价值不足以撑起整个 mutation 平台。本文档中的"Call Chain Analysis(§4.3)"思想已被吸收到 [2026-05-18 主线](2026-05-18-context-enrichment-pivot.md)的 Call Chain Tracer 模块中。

---

## 1. Problem Statement

### Current Pain Points

1. **变更影响范围缺少自动化验证**：Dev 只负责 UT 和部分 service test（API 改了才改，跑挂了才修），测试覆盖率未知，上线前对影响范围没有系统性验证
2. **QA 依赖大量手工回归**：QA 手动在页面上做回归测试（点击、填数据、看返回），覆盖范围受人力限制，只能测功能相关路径
3. **现有 POC 缺少代码上下文和真实数据约束**：仅从 PRD 文本提取 AC，不理解代码逻辑，生成的测试用例相关性不足
4. **集成测试覆盖缺失**：跨模块、跨服务的集成场景没有自动化覆盖
5. **测试覆盖 gap 不可见**：没人知道哪些 API / 逻辑分支没被测到，高频路径是否有回归保障

### 为什么不继续做 AI 生成测试代码

| 问题 | 说明 |
|------|------|
| 定位重叠 | AI 生成单测/service test 质量不如 IDE (Copilot/Cursor)，开发者视为"多此一举" |
| AI 幻觉 | 仅根据 PRD 生成用例，缺乏系统拓扑与真实数据约束，测试"一眼假" |
| 造数困难 | E2E 测试缺乏真实"种子数据"，手工造数成本极高且容易过期 |
| 环境冲突 | 跨服务集成测试容易引发数据冲突（Flaky Tests），无隔离机制 |
| 维护负担 | 生成的测试代码需要人维护，改一次接口所有相关测试可能全挂 |

### 战略转变

避免与 IDE 级测试生成能力（Copilot / Cursor）重叠，转向**集成验证和质量反馈**场景。

| 旧思路 | 新思路 |
|--------|--------|
| AI 从零生成测试代码 | AI 基于真实流量**靶向变异** |
| 与 IDE 能力重叠（单测） | 差异化：集成验证 + 流量回放 |
| 输出代码（.feature 文件） | 输出声明式 YAML Spec（降低测试维护成本） |
| PM 触发为主 | PR 触发 + 定时回归 |
| 单服务 service test | PR 级集成验证 |
| 测试覆盖 gap 无人知 | 基于真实流量自动发现高频未覆盖路径 |

### Goals

1. **Dev 变更有反馈**：每个 PR 自动跑流量验证，结果直接显示在 PR 上
2. **加速 QA 回归**：AI 自动生成测试场景，QA 只需 review 报告而非手动测试
3. **真实流量驱动**：用生产流量作为测试种子，提高测试数据质量，降低造数成本
4. **核心链路守护**：高频路径持续回归，防止隐性退化
5. **沙箱隔离**：每次测试独立环境，运行后销毁，降低共享环境导致的 Flaky 风险
6. **测试 gap 可见**：通过流量分析自动发现未覆盖的高频路径

---

## 2. 技术栈现状

### fprtckt 服务

| 技术项 | 现状 |
|--------|------|
| 语言/框架 | Java 21 + Spring Boot |
| 服务通信 | HTTP/REST via OpenFeign + OkHttp（**非 gRPC**） |
| 部署 | AWS ECS Fargate SPOT + CodeDeploy |
| 容器化 | Gradle JIB → ECR |
| CI/CD | GitHub Actions |
| 监控 | Datadog APM (dd-java-agent 1.56.3) + Micrometer StatsD |
| 模块数 | 146 个 Gradle 模块 |

### 已有测试基础设施（可复用）

| 组件 | 作用 | 现状 |
|------|------|------|
| **HAProxy** | 流量录制/回放 | ✅ docker-compose 已配置 recording mode |
| **Mountebank** | HTTP Mock/Stub 服务 | ✅ 357KB 已有 imposter 数据 |
| **Docker-compose 沙箱** | 完整测试环境 | ✅ 13 容器（Postgres + MongoDB + Redis + LocalStack + 服务） |
| **Karate 框架** | BDD 测试执行 | ✅ 396 个 service test |
| **Sqitch** | DB migration | ✅ 测试数据初始化脚本 |
| **CoreDNS** | DNS 解析 | ✅ 容器间服务发现 |
| **be-e2e-automation** | E2E 测试仓库 | ✅ 按 @domain/@service 组织 |

---

## 3. Architecture Overview

> 📊 **架构图** — 用 draw.io 打开：
> - [architecture-traffic-platform.drawio](diagrams/architecture-traffic-platform.drawio) — 四阶段平台架构总览
> - [workflow-traffic-capture.drawio](diagrams/workflow-traffic-capture.drawio) — Phase 1: 流量采集流程
> - [workflow-ai-planner.drawio](diagrams/workflow-ai-planner.drawio) — Phase 2: AI 变异与编排
> - [workflow-executor.drawio](diagrams/workflow-executor.drawio) — Phase 3: 沙箱执行
> - [workflow-self-heal.drawio](diagrams/workflow-self-heal.drawio) — Phase 4: 自省修复

**四阶段流转：**

| Phase | 名称 | 核心职责 | 输入 | 输出 |
|-------|------|----------|------|------|
| **Phase 1** | 流量采种与上下文组装 | 收集真实数据 + 契约 + 需求 | 生产流量, PR diff, PRD | Context Bundle |
| **Phase 2** | AI 变异与编排 | AI 生成候选测试编排 | Context Bundle | YAML Spec |
| **Phase 3** | 确定性执行与沙箱隔离 | 无状态执行器 + 隔离环境 | YAML Spec | Assertion Results |
| **Phase 4** | 失败诊断与反馈 | 失败分类 + 诊断建议 | Failed Results | Final Report |

### Design Principles

1. **真实流量作为高置信度种子**：生产数据提高测试参数的合法性和覆盖面，但断言仍必须来自需求、契约和业务规则
2. **声明式 > 命令式**：YAML spec 可审计、可版本化、可手工编辑
3. **一次性隔离沙箱**：运行结束后销毁所有本地状态，降低环境串扰
4. **失败诊断优先**：自动诊断失败原因并给出修复建议，但不自动修改断言
5. **PR 原生**：从 PR 触发，结果回到 PR，开发者无需切换上下文

---

## 4. Phase 1：流量采种与上下文组装

> 📊 详见 [workflow-traffic-capture.drawio](diagrams/workflow-traffic-capture.drawio)

### 4.1 流量采集（分阶段实施）

流量分为两类，采集方式和用途不同：

| 类型 | 采集位置 | 用途 |
|------|----------|------|
| **Inbound request** | Spring MVC Filter / HandlerInterceptor / API Gateway access log | 作为测试入口 seed（测 fprtckt 自身逻辑） |
| **Outbound dependency calls** | Feign RequestInterceptor / HAProxy / Mountebank 录制 | 作为 mock/stub seed（模拟下游响应） |

#### Phase 1A — HAProxy + Mountebank 录制（Outbound 下游流量，零代码改动）

| 项目 | 说明 |
|------|------|
| **原理** | fprtckt → HAProxy (recording mode) → downstream services，自动存为 Mountebank imposter |
| **已有基础** | docker-compose 里 HAProxy + Mountebank 录制链路已 work |
| **数据位置** | `data/mountebank-mbdb/25252/imposter.json`（357KB 已有数据） |
| **操作** | 在 staging 跑一轮真实流量 → 录制存储 → 作为下游 mock 种子 |
| **改动量** | **零代码改动** |

#### Phase 1B — Spring Filter（Inbound 入口流量，轻量代码改动）

```java
@Component
@ConditionalOnProperty("traffic-capture.enabled")
public class TrafficCaptureFilter extends OncePerRequestFilter {

    @Override
    protected void doFilterInternal(HttpServletRequest request,
                                     HttpServletResponse response,
                                     FilterChain chain) throws Exception {
        // 缓存 request body 以便读取后继续传递
        CachedBodyHttpServletRequest cached = new CachedBodyHttpServletRequest(request);
        captureService.recordAsync(
            traceId  = MDC.get("dd.trace_id"),
            method   = cached.getMethod(),
            url      = cached.getRequestURI(),
            body     = cached.getBody(),
            headers  = extractHeaders(cached)
        );
        chain.doFilter(cached, response);
    }
}
```

| 项目 | 说明 |
|------|------|
| **存储** | 异步写 S3 `s3://fpr-test-seeds/{service}/{endpoint}/{date}.jsonl` |
| **采样** | 按配置采样率（默认 1%），staging 可调高 |
| **脱敏** | 过滤 PII 字段（配置白名单/黑名单），详见 Section 14 安全设计 |
| **开关** | `traffic-capture.enabled=true` 仅 staging 开启 |
| **参考** | 已有 `GzipFeignRequestInterceptor` 作为 interceptor pattern |

### 4.2 上下文组装（三维输入 + 契约）

AI Planner 的输入由 4 部分组成：

| 输入 | 来源 | 作用 |
|------|------|------|
| **PR Diff** | GitHub API `GET /repos/{repo}/pulls/{pr}/files` | 代码改了什么 |
| **PRD 需求** | PR description 中的 Lark URL / JIRA link | 为什么改（PM 意图） |
| **种子流量** | Mountebank imposter / S3 captures | 真实数据长什么样 |
| **API 契约** | Feign interface 扫描 / OpenAPI spec | 接口签名约束 |
| **调用链图** | 静态分析（Feign client 引用 + Spring 注解扫描） | 变更代码的上下游调用拓扑 |

### 4.3 调用链分析（Call Chain Analysis）

AI Planner 在生成 spec 之前，先构建**变更代码的调用链上下文**，帮助 Dev 理解变更影响范围：

**构建方式：**

| 方法 | 数据来源 | 产出 |
|------|----------|------|
| **静态分析** | PR diff 涉及的类 → 向上找 Controller 入口，向下找 Feign/Repository 调用 | 调用树 (call tree) |
| **Datadog APM** (V2) | `dd.trace_id` → span 链 → 实际运行时调用路径 | 运行时调用链 + 耗时 |
| **Feign Interface 扫描** | 扫描 `@FeignClient` 注解 → 建立 service dependency graph | 服务间依赖图 |

**静态分析逻辑（V1）：**

```
PR diff 修改了 BundlingPricingSafeguardServiceImpl.validate()
        ↓
向上追溯 (callers):
  BundlingPricingCalcService.calculate()
    → BundlingPricingController.calculateBulk()
      → POST /api/pricing/calculateBundlingPricingBulk  ← API 入口
        ↓
向下追溯 (callees):
  SafeguardServiceImpl.validate()
    → featureControlClient.getThreshold()  ← 下游依赖 1
    → pricingEngineClient.getFare()        ← 下游依赖 2
```

**输出格式（注入 YAML spec 的 meta 中）：**

```yaml
meta:
  call_chain:
    entry_point: "POST /api/pricing/calculateBundlingPricingBulk"
    modified_method: "BundlingPricingSafeguardServiceImpl.validate()"
    upstream_path:
      - "BundlingPricingController.calculateBulk()"
      - "BundlingPricingCalcService.calculate()"
      - "BundlingPricingSafeguardServiceImpl.validate()"
    downstream_dependencies:
      - service: "feature-control"
        method: "FeatureControlClient.getThreshold()"
        mock_source: "mountebank://25252/feature-control"
      - service: "pricing-engine"
        method: "PricingEngineClient.getFare()"
        mock_source: "mountebank://25252/pricing-engine"
    impact_summary: "该方法被所有 bundling pricing 请求经过，上游入口 1 个，下游依赖 2 个"
```

**价值：**

1. **Dev 一目了然**：PR 报告里直接看到"我改的代码在整个调用链中的位置"
2. **AI 更精准**：知道上下游后，能更准确地选择 seed 和生成 mutation
3. **Mock 覆盖检查**：自动检测下游依赖是否都有对应的 Mountebank mock，缺失则标记 `MISSING_STUB`

---

## 5. Phase 2：AI 变异与编排

> 📊 详见 [workflow-ai-planner.drawio](diagrams/workflow-ai-planner.drawio)

### 5.1 AI Planner 核心职责

AI Planner 负责生成候选测试编排，**不从零生成测试代码**：

1. **分析代码变更的业务语义**（PR diff → 改了什么逻辑）
2. **理解 PM 的业务需求**（PRD → 为什么要改）
3. **匹配相关种子流量**（哪些真实请求会经过变更的代码路径）
4. **生成靶向 mutations**（只篡改与需求/变更相关的字段，其余保持真实值）
5. **生成 assertions**（基于需求 + 契约，断言来源需分级，见 5.5）
6. **生成 setup/teardown**（前置条件 + 清理脏数据）

### 5.2 YAML Spec 格式

```yaml
meta:
  trigger: pr
  pr_number: 1596
  service: fprtckt
  module: fpc-bundling-pricing-calc-impl
  
  code_change:
    summary: "Added safeguard pricing validation with threshold-based fallback"
    files_changed:
      - BundlingPricingSafeguardServiceImpl.java
    key_logic: "percentage = markUpDown / totalAgentFare; if > threshold → fallback"
    
  business_requirement:
    prd_url: "https://traveloka.sg.larksuite.com/wiki/xxx"
    requirement: "Bundling pricing 新增安全阀机制"
    acceptance_criteria:
      - "markup 在 ±5% 内正常通过"
      - "markup 超过 ±10% 时 fallback 归零"
      - "不同币种可配置不同阈值"

seeds:
  - id: seed_calculate_bundling
    source: mountebank://25252/calculateBundlingPricingBulk
    description: "真实 bundling pricing 批量计算请求"

scenarios:
  - name: "Safeguard NORMAL — markup within threshold"
    intent: verify_requirement
    
    setup:
      - action: ensure_config
        endpoint: /api/config/feature-control
        payload:
          key: "bundling.safeguard.threshold"
          value: { IDR: { markup: 5, discount: -5 } }

    steps:
      - action: call
        method: POST
        endpoint: /api/pricing/calculateBundlingPricingBulk
        seed: seed_calculate_bundling
        mutations:
          - path: $.params[0].totalAgentFare.adultFare.value
            value: 1000000
          - path: $.params[0].currency
            value: "IDR"

    assertions:
      - type: status
        expected: 200
      - type: jsonpath
        path: $.result[0].safeguardStatus
        expected: "NORMAL"

  - name: "Safeguard FALLBACK — exceeds threshold"
    intent: verify_requirement
    
    steps:
      - action: call
        method: POST
        endpoint: /api/pricing/calculateBundlingPricingBulk
        seed: seed_calculate_bundling
        mutations:
          - path: $.params[0].totalAgentFare.adultFare.value
            value: 100    # 极小 fare → 极大 percentage → 触发 fallback

    assertions:
      - type: status
        expected: 200
      - type: jsonpath
        path: $.result[0].safeguardStatus
        expected: "FALLBACK"
      - type: jsonpath
        path: $.result[0].bundlingMarkUpDown.adult.value
        expected: 0

  - name: "Regression — existing behavior unchanged"
    intent: regression
    
    steps:
      - action: replay
        seed: seed_calculate_bundling
        
    assertions:
      - type: snapshot
        baseline: s3://fpr-test-baselines/calculateBundlingPricingBulk/latest.json
        ignore_paths: [$.result[*].encrypted, $.result[*].timestamp]
```

### 5.3 Scenario Intent 分类

| Intent | 含义 | 触发条件 |
|--------|------|----------|
| `verify_requirement` | 验证 PM 需求 | 有 PRD 需求对应 |
| `regression` | 确保旧行为不变 | 必须包含 ≥1 个 |
| `boundary` | 边界值测试 | AI 从代码发现阈值/边界 |
| `error_handling` | 异常路径 | AI 从代码发现 try-catch/异常分支 |

### 5.4 AI Planner Prompt 策略

```
你是一个测试架构师。基于以下三维输入，生成 YAML 测试编排计划。

## 输入 1：代码变更
{pr_diff}

## 输入 2：业务需求（PM 的意图）
{prd_text}

## 输入 3：种子流量（真实生产数据样本）
{seed_traffic_json}

## 输入 4：API 契约
{feign_interface_or_openapi}

## 规则
1. 不生成代码，只生成 YAML spec
2. mutations 只篡改与需求/变更相关的字段，保持其他字段为真实值
3. assertions 必须基于需求描述或代码逻辑，不能凭空臆断
4. 必须包含至少 1 个 regression scenario（原始种子无变异回放）
5. 目标 3-8 个 scenario，质量优先
6. setup 只在需要前置条件时生成（如改 feature control 配置）
7. 每个 scenario 标注 intent（verify_requirement / regression / boundary / error_handling）
```

### 5.5 Assertion 来源与可信度分级

AI 生成的断言不能直接作为可信判定，需按来源分级处理：

| 断言来源 | 可信度 | 用途 | 是否可自动 blocking |
|----------|--------|------|---------------------|
| PRD / AC | 高 | 需求验证 | ✅ |
| API contract / schema | 中高 | 结构验证 | ✅ |
| 历史 baseline (snapshot) | 中 | 回归检测 | ✅（diff 超阈值才报） |
| 代码 diff 推断 | 低 | 候选建议 | ❌ 仅作参考，需人工确认 |
| AI 推测（无明确依据） | 不可接受 | — | ❌ 禁止 |

---

## 6. Phase 3：确定性执行与沙箱隔离

> 📊 详见 [workflow-executor.drawio](diagrams/workflow-executor.drawio)

### 6.1 沙箱环境（复用现有 docker-compose）

**现有 13 容器拓扑：**

| 容器 | 用途 | 端口 |
|------|------|------|
| `tested-service` | PR branch 镜像 | 60021 (内部) / 80 (mapped) |
| `postgres` | 主数据库 | 5432 |
| `mongodb` | 文档存储 | 27117 |
| `redis-single` / `redis-cluster` | 缓存 | 6379 / 6380-6385 |
| `memcached` | 缓存 | 11211 |
| `localstack` | AWS 模拟 (DynamoDB, S3, SQS, SNS, KMS, SSM, STS) | 4566 |
| `mountebank` | HTTP Mock/Stub | 25252 |
| `haproxy` | 流量录制/回放 | — |
| `coredns` | DNS 解析 | 53 |

**关键配置：**

```yaml
tested-service:
  image: 015110552125.dkr.ecr.ap-southeast-1.amazonaws.com/fprtckt-app:${PR_SHA}
  environment:
    SPRING_PROFILES_ACTIVE: stg,mockextclient,mocktrackingauth,disablexptracking
  healthcheck:
    test: curl --fail http://localhost:80/healthcheck
    interval: 3s
    retries: 10
  networks:
    test-network:
      ipv4_address: 192.168.201.x
```

**DB 初始化：** Sqitch migrations + test data SQL → 种子数据自动填充

### 6.2 GitHub Actions CI 集成

```yaml
name: AI E2E Test
on:
  pull_request:
    types: [opened, synchronize]
    paths: ['fpc-*/src/main/java/**']

jobs:
  ai-e2e:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      
      - name: Build PR image
        run: ./gradlew :fpc-fprtckt-springboot:jibDockerBuild \
             -Djib.to.image=fprtckt-app:pr-${{ github.sha }}
      
      - name: Start sandbox
        working-directory: service-test/service/fprtckt/test-infrastructure
        run: docker-compose up -d --wait
      
      - name: AI Planner
        run: |
          python ai_executor/planner.py \
            --pr ${{ github.event.pull_request.number }} \
            --repo ${{ github.repository }} \
            --seed-dir data/mountebank-mbdb/
      
      - name: Execute YAML spec
        run: python ai_executor/runner.py --spec output/test-plan.yaml
      
      - name: Post results to PR
        if: always()
        run: python ai_executor/reporter.py \
             --pr ${{ github.event.pull_request.number }}
      
      - name: Teardown（阅后即焚）
        if: always()
        run: docker-compose down -v
```

### 6.3 Python Executor 核心逻辑

```python
def execute_spec(spec: dict) -> list[ScenarioResult]:
    results = []
    seeds = load_seeds(spec["seeds"])
    
    for scenario in spec["scenarios"]:
        # 1. Setup
        for step in scenario.get("setup", []):
            execute_setup(step)
        
        # 2. Execute steps with mutations
        for step in scenario["steps"]:
            if step["action"] == "call":
                seed_data = seeds[step["seed"]]
                mutated = apply_jsonpath_mutations(seed_data, step["mutations"])
                response = httpx.request(
                    method=step["method"],
                    url=f"http://tested-service:80{step['endpoint']}",
                    json=mutated
                )
            elif step["action"] == "replay":
                response = httpx.post(
                    f"http://tested-service:80{step['endpoint']}",
                    json=seeds[step["seed"]]
                )
        
        # 3. Evaluate assertions
        results.append(evaluate_assertions(scenario, response))
        
        # 4. Teardown
        for step in scenario.get("teardown", []):
            execute_teardown(step)
    
    return results
```

---

## 7. Phase 4：失败诊断与反馈

> 📊 详见 [workflow-self-heal.drawio](diagrams/workflow-self-heal.drawio)

### 7.1 失败分析流程

| 步骤 | 动作 | 说明 |
|------|------|------|
| 1 | 捕获错误 | 失败的 scenario + 实际 request/response + 错误栈 |
| 2 | 打包上下文 | Error Context = failed scenario + response + original spec |
| 3 | AI 反思 | 判断失败原因 |
| 4 | 分类处理 | 根据原因采取不同动作 |

### 7.2 失败分类与处理

| 分类 | 判断依据 | 处理 |
|------|----------|------|
| **A) Spec 错误** | mutation 不合理 / assertion 预期值错误 | AI 提出修正建议，标记 `HEALED_PASS`（不等同于 PASS） |
| **B) 真实 Bug** | 代码行为与 PRD 需求明确不符 | 标记 FAIL → 详细报告 |
| **C) 环境问题** | timeout / 依赖未启动 / 连接拒绝 | 标记 INFRA_ISSUE → 跳过 |

**Self-heal 约束规则：**

1. Self-heal 后的场景标记为 `HEALED_PASS`，PR 报告中与正常 `PASS` 区分展示
2. 原始失败信息**必须保留**在报告中，不能被覆盖
3. AI 只能修改 mutation（输入参数），**不能自动放宽或修改 assertion**（预期结果）
4. assertion 变更必须经过人工确认
5. 作为 merge gate 时，`HEALED_PASS` 不等于 `PASS`，需人工 review 后决定是否放行
6. Self-heal 最多重试 2 次

### 7.3 Self-Heal Prompt

```
执行器运行了以下 scenario，但断言失败：

## 失败的 Scenario
{scenario_yaml}

## 实际请求（mutation 后）
{actual_request_json}

## 实际响应
{actual_response_json}

## 错误信息
{error_message}

## 原始 PR 代码变更
{pr_diff_snippet}

请判断：
A) Spec 有误（mutation/assertion 不合理）→ 给出修正后的 scenario YAML
B) 代码有 Bug（行为与需求不符）→ 解释为什么是 bug
C) 环境问题 → 解释原因
```

---

## 8. 两种运行模式

### 8.1 PR 模式 — 新功能验证

| 项目 | 说明 |
|------|------|
| **触发** | PR opened / synchronize |
| **目标** | 验证新代码是否满足 PRD 需求，且不破坏旧行为 |
| **输入** | PR diff + PRD + 种子流量 |
| **Scenario 类型** | verify_requirement + regression |
| **输出** | PR comment report |
| **Spec 生命周期** | 一次性，不持久化（每次 PR 重新生成） |

### 8.2 Regression 模式 — 高频路径持续守护

| 项目 | 说明 |
|------|------|
| **触发** | 定时（每日/每周）或手动 `@bot traffic-regression` |
| **目标** | 验证核心高频链路未退化 |
| **输入** | Datadog APM Top N 高频流量 + 最新 staging 服务 |
| **Scenario 类型** | regression (纯回放) + boundary (参数分布边缘) |
| **输出** | Lark 群聊报告 / Dashboard |
| **Spec 生命周期** | 持久化到 repo，版本管理（见 8.3） |

**Regression 模式工作流：**

```
1. Datadog APM 分析 (7天窗口)
   → 按 endpoint 聚合: 请求量、错误率、延迟
   → 提取 Top N 高频 endpoint (如 /pricing/calculate 12.4K/天)
       ↓
2. 流量画像
   → 分析参数分布（哪些参数组合占 80% 流量）
   → 识别边界值（极端参数出现频率）
   → 与现有测试覆盖对比 → 发现未覆盖的高频路径
       ↓
3. AI 生成 Regression Spec
   → 从真实高频组合中选取代表性种子（无需 mutation）
   → 添加边界值 scenario（分布边缘的参数）
   → assertion 用 snapshot baseline 对比
       ↓
4. 沙箱执行
   → 部署 latest staging image（非 PR branch）
   → 回放种子 → 对比 baseline
       ↓
5. Diff 检测
   → response 与 baseline 有差异？
   → 差异是否在 ignore_paths 内（timestamp, encrypted 等）？
   → 真实差异 → 报告可能的退化
```

**Regression YAML Spec 示例：**

```yaml
meta:
  trigger: scheduled
  mode: regression
  service: fprtckt
  schedule: daily

seeds:
  - id: seed_calculate_top1
    source: datadog://traces/pricing-calculate?top=1
    description: "Top 1 高频请求模式: OW domestic IDR adult"
  - id: seed_calculate_top2
    source: datadog://traces/pricing-calculate?top=2
    description: "Top 2: RT international USD family"

scenarios:
  - name: "Core path regression — OW domestic IDR"
    intent: regression
    steps:
      - action: replay
        seed: seed_calculate_top1
    assertions:
      - type: status
        expected: 200
      - type: snapshot
        baseline: s3://fpr-test-baselines/pricing-calculate/ow-dom-idr.json
        ignore_paths: [$.timestamp, $.traceId, $.encrypted]

  - name: "Core path regression — RT international USD"
    intent: regression
    steps:
      - action: replay
        seed: seed_calculate_top2
    assertions:
      - type: snapshot
        baseline: s3://fpr-test-baselines/pricing-calculate/rt-intl-usd.json
        ignore_paths: [$.timestamp, $.traceId]

  - name: "Boundary — minimum fare edge case"
    intent: boundary
    steps:
      - action: call
        seed: seed_calculate_top1
        mutations:
          - path: $.params[0].totalAgentFare.adultFare.value
            value: 1    # 分布最低边界
    assertions:
      - type: status
        expected: 200
      - type: jsonpath
        path: $.result[0].status
        not_expected: "ERROR"
```

**Baseline 管理：**

| 操作 | 时机 | 存储 |
|------|------|------|
| 创建 baseline | 首次跑通 或 手动 approve | S3 `fpr-test-baselines/{endpoint}/{pattern}.json` |
| 更新 baseline | Dev 确认新 response 正确后 | 覆盖旧 baseline |
| Diff 容忍 | ignore_paths 配置 | 时间戳、加密字段、traceId 等 |

### 8.3 Spec 持久化策略

**核心思路**：PR 模式跑通的 spec 自动成为 regression 候选，经确认后沉淀为持久化回归用例。

| | PR 模式（生成） | Regression 模式（执行） |
|---|---|---|
| **Spec 来源** | AI 每次 PR 重新生成 | 由 PR 模式沉淀 + AI 定期补充 |
| **执行时机** | PR CI 中即时执行 | 每次 PR CI + 定时任务 |
| **存储位置** | `output/test-plan.yaml`（CI 临时） | `specs/regression/{service}/` 目录（repo） |

**Spec 沉淀流程：**

```
PR 模式生成 spec → 执行通过
       ↓
自动提 PR 将通过的 scenario 追加到 specs/regression/
       ↓
人工 review（去重、确认业务价值）→ merge
       ↓
后续每次 CI / 定时任务自动执行所有 regression spec
```

**Regression spec 目录结构：**

```
specs/regression/
  ├── fprtckt/
  │   ├── pricing-calculate-core-paths.yaml     # 高频路径回放
  │   ├── bundling-pricing-safeguard.yaml       # 从 PR #1596 沉淀
  │   └── multi-currency-boundary.yaml          # 边界值
  └── ...
```

**Spec 更新触发条件：**

| 触发条件 | 动作 |
|----------|------|
| PR spec 全部通过 | 自动提 PR 沉淀到 regression（需人工 approve） |
| 定期（每月） | AI 分析 Datadog Top N，发现新高频路径 → 补充候选 spec |
| API 变更 | AI 检测到已有 spec 涉及的 endpoint 变更 → 建议更新 |
| Spec 连续失败 | 标记为 stale，触发 AI 重新评估或人工处理 |
| 手动 | `@bot refresh-regression` 按需触发 |

**核心原则**：每个 PR 验证通过的场景都是有价值的回归守护，应该持续积累。AI 负责生成和提议，人负责审批入库，CI 负责持续执行。

---

## 9. PR 报告格式

> 以下为 PR comment 实际渲染效果：

---

### 🤖 AI E2E Test Report

**PR**: #1596 — Bundling Pricing Safeguard
**Trigger**: PR code change + PRD requirement
**Duration**: 45s (sandbox: 28s, execution: 12s, teardown: 5s)

#### Results: ✅ 4/5 passed, 🔄 1 healed

| # | Scenario | Intent | Result | Self-Heal |
|---|----------|--------|--------|-----------|
| 1 | Safeguard NORMAL — within threshold | verify_requirement | ✅ PASS | — |
| 2 | Safeguard WARNING — near threshold | verify_requirement | ✅ PASS | — |
| 3 | Safeguard FALLBACK — exceeds threshold | verify_requirement | 🔄 HEALED_PASS | 1次修正 |
| 4 | Multi-currency config | verify_requirement | ✅ PASS | — |
| 5 | Regression — existing behavior | regression | ✅ PASS | — |

#### 🔄 Self-Heal Detail: Scenario 3
**首次失败**: Expected `FALLBACK`, got `WARNING`
**AI 分析**: totalAgentFare=100 产生 8.5% markup，在 WARNING 范围内
**修正**: 调整 fare=50 → percentage=17% → 触发 FALLBACK ✅

#### 📋 Requirement Traceability
| PRD AC | Scenario | Result |
|--------|----------|--------|
| markup ±5% 内正常 | Scenario 1 | ✅ |
| markup >10% fallback | Scenario 3 | ✅ (self-healed) |
| 多币种配置 | Scenario 4 | ✅ |

#### 🌱 Seed Traffic
- `calculateBundlingPricingBulk` — Mountebank imposter (captured 2026-05-14)

#### 🔗 Call Chain Visualization

> Scenario 1: Safeguard NORMAL — within threshold

```
POST /api/pricing/calculateBundlingPricingBulk
  → BundlingPricingController.calculateBulk()
    → BundlingPricingCalcService.calculate()
      → BundlingPricingSafeguardServiceImpl.validate()  ← 本次 PR 修改
        → FeatureControlClient.getThreshold("bundling.safeguard.threshold")  [mock]
      → PricingEngineClient.getFare()  [mock]
    → ResponseBuilder.build()
```

> 影响分析：本次 PR 修改了 `SafeguardServiceImpl.validate()`，该方法被所有 bundling pricing 请求经过。上游入口 1 个，下游依赖 2 个（FeatureControl + PricingEngine）。

---

---

## 10. 与旧 POC 的关系

| 维度 | 旧 POC（ai-test-gen-poc） | 新平台 |
|------|---|---|
| 触发方式 | PM via Lark Bot | PR via GitHub Actions |
| AI 输出 | Karate 测试代码 (.feature) | YAML Spec（声明式） |
| 数据来源 | AI 从零构造 | 真实流量种子 + 靶向变异 |
| 执行方式 | 生成后 Dev 自己跑 | 平台自动执行 + 报告 |
| 验证层级 | 单服务 service test | API 级集成验证（流量回放 + 变异） |
| 与 IDE 关系 | 重叠竞争 | 差异化互补 |

**结论**：旧 POC 的 Lark Bot 交互层可保留作为手动触发入口（V2），但核心引擎重写为流量变异 + 声明式编排。

---

## 11. 演进路线

### V1 — MVP（单 endpoint 技术验证）

> **V1 目标**：在 PR CI 中，对一个核心 endpoint 执行基于真实 seed 的 replay + 少量确定性 mutation，并生成可读报告，验证方案可行性。

| 任务 | 说明 | 依赖 |
|------|------|------|
| 种子提取 | 从现有 Mountebank imposter.json 提取 `calculateBundlingPricingBulk` 的 seed | 无 |
| 最小 YAML schema | 定义 meta / seeds / scenarios / assertions 结构 | 无 |
| Executor | Python HTTP 执行器：解析 YAML → 发请求 → 断言（支持 status / jsonpath / schema） | 无 |
| CI 集成 | GitHub Actions workflow，PR 触发，sandbox 启动/销毁 | docker-compose |
| PR Reporter | 在 PR 留 comment，展示结果 | GitHub API |
| 初始 Spec | 人工编写 3-5 条初始 spec，或 AI 生成后人工确认 | LLM API |

**V1 不做**：Self-heal、PRD 解析、Feign/Filter 流量采集、ECS ephemeral、多 endpoint、自动 baseline 更新、blocking merge

**V1 成功标准：**

| 指标 | 目标 |
|------|------|
| CI 连续 20 次成功率 | > 95% |
| PR CI 总耗时 | < 10 分钟 |
| 有效 regression 检出 | 至少发现 1 个（真实或人工注入） |
| 误报率 | < 20% |
| 敏感数据 | 无 PII 进入 LLM |
| 采纳意愿 | QA/Dev 愿意继续试用 |

### V2 — 智能增强

| 任务 | 说明 |
|------|------|
| AI Planner 自动化 | PR diff + seed → AI 生成候选 YAML spec（人工确认后执行） |
| PRD 解析 | 从 PR description 提取 Lark URL → 读取需求 → 注入 AI context |
| 失败诊断 | 失败后 AI 分析原因 → 分类（spec 错误 / 真实 bug / 环境问题）→ 修复建议 |
| Snapshot 基线 | 自动存储成功的 response 作为回归基线 |
| Feign Interceptor | Staging 采集 outbound 下游流量到 S3，丰富 mock 种子 |
| **Regression 模式** | Datadog APM 分析 Top N 高频路径 → 自动生成回归 spec → 定时执行 |
| Lark Bot 触发 | 保留旧 POC 入口，手动触发指定 PR/需求 |

### V3 — 规模化

| 任务 | 说明 |
|------|------|
| 多服务支持 | 配置化支持 fprbudgt / fpr-fprtool-backend 等 |
| ECS Ephemeral | 云端沙箱，支持并发 PR 隔离 |
| 种子自动更新 | 定期从 staging 录制新种子，淘汰过期数据 |
| 质量门禁 | 作为 PR merge 的可选 check（HEALED_PASS 需人工 review） |
| 流量 diff | 新版本 vs 旧版本 response 自动对比 |
| **回归覆盖看板** | 展示高频路径覆盖率、退化趋势、未覆盖 gap |

---

## 11.5 Review Feedback & 解决方案（2026-05-15 Review 会议）

### 问题 1：Assertion 不确定性 — 线上规则/数据 ≠ 测试环境

**根因**：线上流量的 response 基于 prod 的 rule config / feature control / 数据状态。Sandbox 配置不同，同样 input 得到不同 output，导致 assertion 大面积失败。

**解决方案：三层 Assertion 策略**

| 层级 | 类型 | 确定性 | 示例 | 依赖环境对齐？ |
|------|------|--------|------|---------------|
| **L1 结构性** | status code + response schema | 高 | `status=200`, `has field safeguardStatus` | ❌ 不依赖 |
| **L2 逻辑性** | 基于 setup 阶段配置的规则做断言 | 中高 | `safeguardStatus=FALLBACK`（因为 setup 已设 threshold=5%） | ✅ 依赖 setup 对齐 |
| **L3 行为一致性** | 与同环境历史 baseline 对比 | 中 | snapshot diff（baseline 来自 sandbox 自身，非 prod） | ❌ 不依赖 |

**关键原则**：Baseline 来自 sandbox 自身的上次成功运行，NOT from prod response。

```yaml
assertions:
  # L1: 结构性（高确定性，不依赖环境）
  - type: status
    expected: 200
  - type: schema
    path: $.result[0]
    required_fields: [safeguardStatus, bundlingMarkUpDown]
  
  # L2: 逻辑性（依赖 setup 已对齐配置）
  - type: jsonpath
    path: $.result[0].safeguardStatus
    expected: "FALLBACK"
    confidence: high
  
  # L3: 行为一致性（sandbox 自身历史对比）
  - type: snapshot
    baseline: sandbox-local
    ignore_paths: [$.timestamp, $.traceId]
```

### 问题 2：环境准备 — 如何确保 Setup 到位

**根因**：要让请求走到特定逻辑分支，需要 feature control 开关、rule 配置、依赖数据都到位。

**解决方案：新增 Environment Preparation 阶段**

AI 通过分析代码分支条件，自动识别需要的 setup：

| AI 能力 | 分析方式 | 产出 |
|---------|----------|------|
| 识别 feature control | 扫描 `if featureControl.isEnabled("xxx")` | setup step: enable feature |
| 识别 rule 依赖 | 扫描 `@ConditionalOnProperty` / rule engine 引用 | setup step: set rule config |
| 识别数据依赖 | 扫描 DB query / repository 调用 | setup step: seed data SQL |
| 验证 setup 成功 | 每个 setup step 后加 verify | health-check assertion |

**YAML Schema 扩展（`environment_prep` 字段）：**

```yaml
scenarios:
  - name: "Safeguard FALLBACK"
    
    environment_prep:
      # Step 1: 确保 feature control 开启
      - action: ensure_config
        endpoint: /api/config/feature-control
        method: PUT
        payload:
          key: "bundling.safeguard.enabled"
          value: true
        verify:
          endpoint: /api/config/feature-control/bundling.safeguard.enabled
          expected: true
      
      # Step 2: 设置 threshold rule
      - action: ensure_config
        endpoint: /api/config/feature-control
        payload:
          key: "bundling.safeguard.threshold"
          value: { IDR: { markup: 5, discount: -5 } }
      
      # Step 3: 确保依赖数据存在
      - action: seed_data
        target: postgres
        sql: "INSERT INTO pricing_rule (...) VALUES (...) ON CONFLICT DO NOTHING"

    steps:
      - action: call
        ...
```

**AI 不能自动解决的（需人工 / 半自动）：**
- 复杂关联数据链（如先创建 booking → 才能测 pricing）
- 第三方系统状态 → 走 Mountebank mock

### 问题 3：Regression 新旧版本对比 — Shadow Testing

**根因**：prod 流量 replay 到 staging 因配置差异导致 response 不同；新旧版本对比时新功能也会引起 diff。

**解决方案：Shadow Comparison 模式**

不是 prod vs staging，而是 **old-version vs new-version 在同一 sandbox 里对比**：

```
PR branch image (new)  ─┐
                        ├─→ 同一 sandbox，同一 config，同一 seed
Base branch image (old) ─┘
                        
对比 response diff → 只有代码变更引起的 diff
```

**实现方式：**

```yaml
meta:
  mode: shadow_comparison
  images:
    new: fprtckt-app:pr-${PR_SHA}
    old: fprtckt-app:base-${BASE_SHA}

scenarios:
  - name: "Regression — core path unchanged"
    intent: regression
    steps:
      - action: replay_both
        seed: seed_calculate_top1
    assertions:
      - type: diff
        strategy: structural
        allowed_new_fields: true
        ignore_paths: [$.timestamp, $.version]
      - type: diff_threshold
        max_changed_fields: 3
        
      # 预期 diff（新功能引起，不算退化）
      expected_diffs:
        - path: $.result[0].safeguardStatus
          reason: "New safeguard feature in this PR"
```

**Shadow Testing 工作流：**

```
1. Build 两个 image: PR branch + base branch
2. 启动 sandbox，先部署 old image → 跑 seed → 记录 response (baseline)
3. 换成 new image → 跑同样 seed → 记录 response (candidate)
4. Diff 对比：
   - 完全一样 → PASS（无退化）
   - 有 diff 但在 expected_diffs 内 → PASS（预期变更）
   - 有 diff 且不在 expected 内 → WARN / FAIL（可能退化）
```

**优点：**
- 不依赖 prod config 对齐
- 新旧在完全相同环境里跑，diff 100% 由代码变更引起
- 新功能的 diff 可以 whitelist

---

## 12. 技术风险与缓解

| 风险 | 严重度 | 缓解措施 |
|------|--------|----------|
| AI 变异质量不稳定 | 高 | 失败诊断机制 + YAML 可人工审查/编辑 + assertion 分级管理 |
| 种子流量过期 | 中 | 定期重录 + 版本化 + 过期告警 + seed 与服务版本绑定 |
| 沙箱启动慢 | 低 | Docker layer 缓存 + 并行 pull；V3 ECS 预热 |
| 下游 mock 不完整 | 中 | CI 默认 strict mock mode（缺 mock 报 MISSING_STUB）；手动触发可开启 proxy 录制 |
| 敏感数据泄露 | 高 | 采集时脱敏 + 沙箱一次性销毁 + S3 加密 + LLM 输入审计，详见 Section 14 |
| LLM 调用成本 | 中 | 按 PR 触发（非持续），prompt 缓存，diff 大小限制，seed 数量限制 |
| Self-heal 掩盖真实 bug | 高 | AI 不能修改 assertion + HEALED_PASS 不等于 PASS + 原始失败保留 |
| 沙箱并发资源竞争 | 中 | V1 串行执行；V3 ECS ephemeral task 实现 PR 级隔离 |

---

## 13. 差异化能力总结

| 痛点 | 传统方案局限 | 本方案改进 |
|------|-------------|-----------|
| 测试造数 | 开发者手写 SQL/Mock，耗时且易错 | **流量变异**：复用真实生产流量，仅篡改需求相关字段 |
| HTTP Body 黑盒 | Datadog 不抓 body，强行全量抓包性能差 | **应用层 Filter**：精准拦截入口请求，按需采样 |
| 测试数据冲突 | 多 PR 共享环境踩踏 → Flaky | **一次性沙箱**：PR 级隔离，运行结束后销毁 |
| AI 幻觉 | 仅读 PRD，缺真实数据约束 | **三维输入**：PR diff + PRD + 真实种子流量 = 强约束 |
| 测试代码维护 | 生成的代码需持续维护 | **声明式 YAML**：降低维护成本，但仍需维护 seed、baseline 和 spec schema |

---

## 14. 安全与合规设计

### 14.1 数据脱敏

| 层级 | 措施 |
|------|------|
| **采集时** | PII 字段白名单/黑名单过滤（姓名、手机号、邮箱、身份证号、信用卡号） |
| **Header 过滤** | 自动移除 Authorization、Cookie、X-Auth-Token 等敏感 header |
| **存储加密** | S3 server-side encryption (SSE-S3)，bucket policy 限制访问 |

### 14.2 LLM 数据安全

| 风险点 | 控制措施 |
|--------|----------|
| Request/Response body 是否进入 LLM | ✅ seed 数据脱敏后才传入 LLM；大 body 只传 schema + 关键字段 |
| LLM vendor 数据保留 | 使用公司内部 GenAI Gateway（`genai.stg.tvlk-data.com`），遵守公司 data retention policy |
| 跨境传输 | GenAI Gateway 在 SGP region，数据不出境 |

### 14.3 访问控制与审计

| 资源 | 控制 |
|------|------|
| S3 test seeds | IAM Role 限 CI runner + 平台服务账号读写 |
| S3 baselines | 写入需 PR approve（baseline 更新走 PR flow） |
| LLM prompt/response | 记录 audit log（trace_id + timestamp + token 用量） |
| 种子删除 | 过期 seed 自动归档（90 天 lifecycle policy），PII 相关 seed 支持手动立即删除 |

---

## 15. 与现有 QA/CI 流程衔接

### 15.1 执行顺序

```
PR opened / synchronize
  │
  ├── 1. 现有 Karate service test（blocking，已有）
  │
  ├── 2. AI 流量变异集成测试（non-blocking，新增）
  │       ├── PASS → PR comment 展示结果
  │       ├── FAIL → PR comment 报告 + 通知相关人员
  │       └── HEALED_PASS → PR comment 标注，需人工 review
  │
  └── 3. 人工 code review（已有）
```

### 15.2 失败处理流程

| 结果 | 处理 | 谁负责 |
|------|------|--------|
| PASS | 自动展示，无需操作 | — |
| FAIL（真实 bug） | PR 作者修复代码 | PR Author |
| FAIL（false positive） | 标记 false positive → 反馈给平台改进 prompt | PR Author + Platform |
| HEALED_PASS | PR 作者 review 原始失败和修复细节，判断是否合理 | PR Author |
| INFRA_ISSUE | 平台团队排查 sandbox 稳定性 | Platform |
| MISSING_STUB | 补充 Mountebank imposter 数据 | PR Author / Platform |

### 15.3 有效场景沉淀

当 AI 生成的场景被确认有价值后，可通过以下方式沉淀为正式回归用例：

1. 将 YAML spec 提交到 `specs/` 目录进行版本管理
2. 标记为 `pinned: true`，后续 regression 模式自动包含
3. 定期 review pinned specs，淘汰过时场景

---

## 16. Seed 与 Baseline 生命周期管理

### 16.1 Seed 管理

| 操作 | 规则 |
|------|------|
| 创建 | Phase 1A 自动录制 或 手动从 staging 采集 |
| 版本绑定 | seed 文件名包含采集日期：`{endpoint}/{date}.jsonl` |
| 过期策略 | 90 天未更新的 seed 触发告警，提示重新录制 |
| 自动更新（V3） | 定期从 staging 录制新种子，淘汰过期数据 |

### 16.2 Baseline 管理

| 操作 | 规则 |
|------|------|
| 创建 | 首次成功运行后自动存储，或手动 approve |
| 更新 | Dev 确认新 response 正确 → 提 PR 更新 baseline → code review 后合并 |
| 回滚 | baseline 存储在 S3 并保留历史版本（S3 versioning），可随时回滚 |
| ignore_paths 治理 | 定期 review ignore 列表，避免越加越多掩盖真实 diff |
| 与服务版本绑定 | baseline key 包含 service version tag，大版本升级时重新建立 |

---

## 17. Ownership 与分工

| 职责 | Owner | 协作方 |
|------|-------|--------|
| 平台核心开发（Planner / Executor / Reporter） | Platform Team | — |
| Seed 采集策略 & 脱敏规则 | Platform Team | Security |
| Sandbox 维护（docker-compose / CI） | Platform Team | DevOps |
| YAML Spec 人工审查 | PR Author | QA |
| Baseline approve | PR Author | QA |
| Flaky / INFRA_ISSUE 分诊 | Platform Team | DevOps |
| False positive 反馈 & prompt 调优 | Platform Team | PR Author |
| 安全合规审计 | Security Team | Platform Team |
| 新服务接入配置 | Service Owner | Platform Team |
