# Intelligent Test Agent — Architecture Design

**Date:** 2026-05-09  
**Status:** Draft  
**Scope:** fprtckt service (Flight Pricing), extensible architecture

## 1. Problem Statement

### Current Pain Points

1. **Dev上线没信心**：Dev只负责UT和部分service test（API改了才改，跑挂了才修），测试覆盖率未知
2. **QA效率低**：QA手动在页面上做E2E测试（点击、填数据、看返回），只测功能相关的，覆盖有限
3. **Bot太笨**：现有POC只能从PRD文本提取AC，不理解代码上下文，生成的测试和实际代码对不上
4. **只有service test**：E2E场景完全没有自动化覆盖
5. **测试覆盖gap不可见**：没人知道哪些API/逻辑分支没被测到

### Current State

- **fprtckt**：Java/Spring Boot，146模块，~50%覆盖率
- **测试框架**：Karate 1.5.1 + JUnit 5
- **CI**：GitHub Actions → CodeBuild，docker-compose起服务跑测试
- **Staging**：`fprtckt.fpr.stg-tvlk.cloud:443`，有完整服务部署
- **现有POC**：Lark Bot → AC提取 → Karate生成 → 3层质量过滤 → Draft PR

### Goals

1. **加速QA测试效率**，不block开发上线进度
2. **保证质量**，让每次上线都有信心
3. **Service test覆盖率拉满**，再拓展到跨服务集成测试
4. **Bot要"聪明"**：能读代码、分析gap、自动补测试
5. **E2E测试自动化**：生成跨服务E2E测试（不仅是service test），提PR到`be-e2e-automation`
6. **流量驱动测试**：用Datadog APM/Logs的真实生产流量数据替代全量API扫描
7. **Chaos测试**：基于服务依赖图生成故障注入测试，覆盖corner case和容错能力验证

---

## 2. Architecture Overview

> 📊 **架构图** — 用 draw.io 打开：
> - [architecture-overview.drawio](diagrams/architecture-overview.drawio) — 四层架构总览
> - [workflow-1-pm-requirement.drawio](diagrams/workflow-1-pm-requirement.drawio) — 需求驱动流程
> - [workflow-2-dev-pr.drawio](diagrams/workflow-2-dev-pr.drawio) — PR驱动流程
> - [workflow-3-traffic-driven.drawio](diagrams/workflow-3-traffic-driven.drawio) — 流量驱动测试流程
> - [workflow-4-e2e-generation.drawio](diagrams/workflow-4-e2e-generation.drawio) — E2E测试生成流程
> - [workflow-5-chaos-testing.drawio](diagrams/workflow-5-chaos-testing.drawio) — Chaos测试流程
> - [evolution-path.drawio](diagrams/evolution-path.drawio) — Phase A → B 演进路线

**四层架构：**

| 层 | 职责 | 组件 |
|----|------|------|
| **触发层** | 接收外部事件，路由到编排层 | Lark Bot (PM需求), GitHub Webhook (Dev PR), Datadog APM+Logs (流量驱动) |
| **编排层** | 状态机 + 流程路由 | Run Manager: 需求驱动 / PR驱动 / 流量驱动 / E2E / Chaos 五种流程 |
| **Agent层** | 独立可复用的AI能力单元 | Code Analyzer, AC Extractor, Test Generator, Quality Filter |
| **存储层** | 持久化状态、缓存、产物 | Run State DB, Code Index Cache, Test Artifact Store, Coverage Report Store |

### 存储层详细设计

| 存储 | 类型 | 存储内容 | 生命周期 |
|------|------|----------|----------|
| **Run State DB** | SQLite (EFS-backed) | Run状态机数据：`run_id`, `status`, `trigger_type`, AC版本历史(`acs_versions`), PR信息, refine历史, filter报告, AC-to-scenario映射 | 永久保留，按`run_id`索引 |
| **Code Index Cache** | SQLite / JSON文件 | Code Analyzer产出：API endpoint列表, Controller→Service调用链, 现有.feature文件scenario映射, 覆盖率数据(JaCoCo) | 每次分析刷新，保留最近N次快照用于diff |
| **Test Artifact Store** | 文件系统 (Git repo) | 生成的Karate .feature文件, karate-config变更, 测试数据fixtures | 通过Git PR管理，merge后永久 |
| **Coverage Report Store** | SQLite / JSON文件 | 定期扫描的覆盖率报告：API覆盖率%, 分支覆盖率%, gap列表, 趋势数据(周级别) | 保留最近52周用于趋势分析 |
| **PRD-Code Mapping** | SQLite表 | Lark文档URL ↔ 代码模块映射, AC ↔ API endpoint关联, PR ↔ PRD关联 | 随Run更新，支持双向查询 |
| **LLM Prompt Cache** | Redis / 内存 | 重复prompt的LLM响应缓存(按content hash), token用量统计 | TTL 24h，减少重复调用成本 |
| **Datadog流量缓存** | SQLite / JSON files | APM span聚合、流量画像、异常信号、访问模式 | 每次分析刷新；保留最近7天 |

**存储演进路径：**
- **Phase A**：SQLite单文件 + EFS挂载（现有方案），适合单实例部署
- **Phase B**：迁移到PostgreSQL + S3，支持多Agent并发读写和持久化大文件

### Design Principles

1. **Agent独立性**：每个agent有明确的输入/输出接口，可独立测试和替换
2. **编排可替换**：Phase A用代码编排，Phase B可迁移到Dify，agent本身不变
3. **触发层解耦**：Lark Bot和GitHub Webhook是独立的入口，共用同一套agent
4. **渐进式增强**：从fprtckt开始，架构支持扩展到其他服务

---

## 3. Agent Specifications

### 3.1 Code Analyzer Agent（核心新增）

**职责**：理解fprtckt代码结构，分析测试覆盖gap，校验PRD-Code一致性。

**三个核心能力：**

#### ① API Discovery（API发现）

扫描fprtckt Spring Boot Controller，提取所有API endpoint。

```
输入: fprtckt源码路径 (fpc-fprtckt-springboot/)
输出: [
  {
    "path": "/api/pricing/calculate",
    "method": "POST",
    "controller": "PricingController.java",
    "handler_method": "calculatePrice",
    "params": ["PricingRequest"],
    "response": "PricingResponse",
    "business_logic_summary": "计算航班价格，考虑base fare + tax + surcharge + campaign discount"
  }
]
```

**实现方式**：
- 静态分析：正则/AST扫描 `@RestController`, `@PostMapping`, `@GetMapping` 等注解
- LLM增强：对每个handler方法，用LLM总结业务逻辑（读方法体 + 调用链）

#### ② Coverage Mapping（覆盖映射）

扫描现有 `.feature` 文件，映射到API endpoint。

```
输入: service-test/src/test/java/fprtckt/**/*.feature
输出: [
  {
    "api": "/api/pricing/calculate",
    "existing_scenarios": [
      {"file": "calculate.feature", "name": "happy path - OW domestic", "tags": ["@fprtckt"]},
      {"file": "calculate.feature", "name": "invalid currency", "tags": ["@fprtckt", "@negative"]}
    ],
    "covered_dimensions": ["happy_path", "invalid_input_format"],
    "missing_dimensions": ["boundary_value", "campaign_partial_match", "currency_mismatch"],
    "estimated_coverage": 0.45
  }
]
```

**实现方式**：
- 解析 `.feature` 文件中的 `url` / `path` 变量 → 映射到API
- LLM辅助分类：每个scenario覆盖了哪些测试维度（参考domain-context.yaml的negative test dimensions）

#### ③ Gap Report（差距报告）

综合 API Discovery + Coverage Mapping，生成可操作的gap报告。

```
输出: {
  "total_apis": 15,
  "tested_apis": 8,
  "overall_coverage": "53%",
  "gaps": [
    {
      "api": "/api/campaign/apply",
      "coverage": "0%",
      "priority": "high",
      "reason": "零测试覆盖，且是核心业务API",
      "suggested_scenarios": 6
    },
    {
      "api": "/api/pricing/calculate",
      "coverage": "45%",
      "priority": "medium",
      "missing": ["boundary values for discount=0", "campaign partial match"],
      "suggested_scenarios": 3
    }
  ]
}
```

#### ④ PRD-Code Consistency Check（PRD-代码一致性校验）

比对PRD需求和代码实现，发现偏差。

```
输入: PRD文档 + PR diff (或指定代码文件)
输出: {
  "consistent": ["AC1", "AC3"],
  "inconsistent": [
    {
      "ac_id": "AC2",
      "prd_says": "discount=0时返回原价",
      "code_does": "discount=0时抛出IllegalArgumentException",
      "severity": "high",
      "file": "CampaignService.java:145"
    }
  ],
  "not_implemented": ["AC5 - 多币种支持在代码中未找到"]
}
```

**实现方式**：ReAct loop
1. 读取PRD中的AC列表
2. 对每个AC，搜索相关代码（按关键词/API路径）
3. LLM对比AC描述 vs 代码逻辑，判断是否一致

---

### 3.2 AC Extractor Agent（增强）

**现有能力保留**：从PRD文本提取结构化AC。

**新增增强**：
- 接收 Code Analyzer 的 API 信息作为上下文
- 自动补充技术AC（PRD没写但代码逻辑需要测试的场景）
- 标记AC来源：`source: "prd"` vs `source: "code_analysis"`
- **Gherkin 格式输出**：AC 以 `Feature / Scenario / Given / When / Then` 格式书写，PM 和自动化都能直接理解
- **粒度规则**：小 PRD → 1个 Feature 多个 Scenario；大 PRD → 按模块自动拆分为多个 Feature

**Gherkin AC 示例：**
```gherkin
Feature: Campaign Apply 接口改造

  Scenario: 正常申请 flight campaign
    Given 用户已登录且有有效 session
    When 用户提交 campaign 申请，类型为 "flight"
    Then 返回状态码 200
    And 返回包含有效的 campaignId

  Scenario: 重复申请同一 campaign 被拒绝
    Given 用户已有一个进行中的 "flight" 类型 campaign
    When 再次提交相同类型的 campaign 申请
    Then 返回状态码 409
    And 错误信息提示重复申请
```

**AC 展示与归档流程：**
1. **Lark Card（摘要版）**：提取后 Bot 发送精简 Card，显示 Feature 标题 + Scenario 数量 + 关键场景名。PM 审查后 `@bot edit` / `@bot confirm`。
2. **Lark Wiki Doc（完整 Gherkin）**：PM 确认后，Bot 通过 Lark Open API 在原始 PRD 页面下创建 **sub-page**，内容为完整 Gherkin AC 文档（Markdown 渲染）。
3. **链接回传**：确认回复 Card 中附带 sub-page URL，方便随时查阅。

```
输入增强:
  prd_text: "..." 
  prd_wiki_token: "ItAQw2hjpidA7skevCjlDPWwgub"  ← PRD 页面 token，用于创建 sub-page
  code_context: {  ← 新增，来自Code Analyzer
    "apis": [...],
    "existing_tests": [...],
    "business_invariants": [...]
  }

输出增强:
  extracted_acs: [
    {"id": "AC1", "gherkin": "Scenario: ...", "source": "prd"},
    {"id": "AC-T1", "gherkin": "Scenario: ...", "source": "code_analysis",
     "reason": "PricingController.calculate() 有 discount=0 边界但没有对应PRD描述"}
  ]
  gherkin_doc: "Feature: ...\n  Scenario: ..."  ← 完整 Gherkin 文档，用于 Wiki 归档
```

---

### 3.3 Test Generator Agent（增强）

**保留已有能力**：基于AC生成Karate `.feature`文件。

**新增能力：**
- 参考已有测试风格生成（Code Analyzer提供few-shot）
- **E2E测试生成**：为`be-e2e-automation`仓库生成跨服务E2E测试，包括test场景、steps和data文件
- **AC分类**：自动判断每条AC是`service`、`e2e`还是`both`
- **Steps目录**：扫描`be-e2e-automation`的`{domain}/steps/`目录，构建可复用步骤目录及参数签名
- **流量驱动生成**：基于Datadog流量模式生成测试（高频路径覆盖 + 异常回放）
- **Chaos测试生成**：基于Datadog服务依赖图生成故障注入场景
- 使用API schema生成更精确的请求/响应断言

---

### 3.4 Quality Filter Agent（修复优先策略）

3层过滤从"出错即丢弃"升级为**"先修复再丢弃"**。每层遵循相同模式：

1. 验证 → 发现问题
2. 有问题 → 发给LLM带错误上下文修复（最多**重试2次**）
3. 2次修复失败后才丢弃

**Layer 1 — 语法验证 + 修复：**
- 自动修复（无需LLM）：BOM、CRLF→LF、尾部换行
- LLM修复（新增）：结构错误（缺`Feature:`头、缺`Scenario:`、缺Given/When/Then）→ 发给LLM修复
- JSON修复：`json.loads()`失败 → LLM修复

**Layer 2 — 语义验证 + 修复：**
- 检查：具体值断言、无套套娃/mock模式测试、Background无副作用
- E2E扩展：验证`call`目标在steps目录中存在、参数名匹配、`@service`/`@e2etest`/`@ignore` tag正确
- LLM修复：2次重试（从1次提升），修复prompt包含steps目录上下文

**Layer 3 — 去重 + 执行验证：**
- TF-IDF去重（已有）：余弦相似度 ≥ 0.85
- LLM去重修复（新增）：被标为重复时，LLM尝试差异化；确实冗余则丢弃
- 执行验证（E2E新增）：在staging上运行，捕获失败，LLM修复后重跑（最多2次）

**过滤报告追踪修复历史：**
```python
{
  "syntax": {"passed": [...], "auto_fixed": [...], "llm_repaired": [...], "dropped": [...]},
  "logic": {"passed": [...], "llm_repaired": [...], "dropped": [...]},
  "dedup": {"passed": [...], "differentiated": [...], "dropped": [...]},
  "summary": {"input_count": N, "output_count": M, "repair_count": R, "pass_rate": M/N}
}
```

---

## 4. Workflow Specifications

### 4.1 流程1：PM需求驱动

> 📊 详见 [workflow-1-pm-requirement.drawio](diagrams/workflow-1-pm-requirement.drawio)

| # | 动作 | Agent | 输出 |
|---|------|-------|------|
| 1 | PM `@bot extract <URL>` 或 Task 自动触发 | — | 触发流程 |
| 2 | 提取PRD中的AC + 分析相关代码补充技术AC | AC Extractor + Code Analyzer | 合并AC列表 (📋 PRD + 🔍 技术) |
| 3 | Bot展示AC摘要 (Lark Card)：Feature标题 + Scenario数 + 关键场景名 | — | PM `@bot edit` / `@bot confirm` |
| 3.5 | PM确认后：在PRD页面下创建 Lark Wiki sub-page，写入完整 Gherkin AC 文档 | Lark Wiki Client | sub-page URL 回传到 Card |
| 4 | 生成Karate .feature，参考现有测试风格 | Test Generator | .feature + JSON fixtures |
| 5 | 3层质量过滤 | Quality Filter | 过滤报告 |
| 6 | 创建Draft PR → Dev review → refine → finalize | GitHub Client | Draft PR → Ready PR |

**vs 现有POC的区别：**
- AC不再只来自PRD，还有代码分析补充的技术测试场景
- Test Generator在生成前就知道现有测试长什么样，避免重复

### 4.2 流程2：Dev PR驱动

> 📊 详见 [workflow-2-dev-pr.drawio](diagrams/workflow-2-dev-pr.drawio)

| # | 动作 | Agent | 输出 |
|---|------|-------|------|
| 1 | Dev 提交 PR (修改 fprtckt 代码) | — | GitHub Webhook 触发 |
| 2 | 分析 PR diff: 哪些 API 被修改，影响哪些逻辑分支 | Code Analyzer | 变更影响分析 |
| 3 | 查找关联 PRD，校验实现与需求是否一致 | Code Analyzer + AC Extractor | PRD一致性报告 |
| 4 | 分析变更是否被现有测试覆盖 | Code Analyzer | 测试覆盖gap |
| 5 | Bot 在 PR 上评论: PRD校验 + gap + 建议 | — | GitHub PR Comment |
| 6 | Dev `@bot generate` → 生成测试 push 到同一PR | Test Gen + Quality Filter | 新 commit |

**PRD-Code 一致性校验示例：**
- ✅ AC1, AC3: 实现与需求一致
- ⚠️ AC2: PRD要求 `discount=0` 时返回原价，代码却抛 `IllegalArgumentException`
- ❌ AC5: 多币种支持在代码中未找到实现

### 4.3 Workflow 3：流量驱动测试（替代全量扫描）

> 📊 参见 [workflow-3-traffic-driven.drawio](diagrams/workflow-3-traffic-driven.drawio)

> **替代：** 原"定期全量扫描"工作流。
> **原因：** 全量API扫描对所有接口一视同仁——很多低流量API生成了没人需要的测试。流量驱动测试聚焦于生产实际使用的接口。

| # | 动作 | Agent | 输出 |
|---|------|-------|------|
| 1 | 触发：`@bot traffic-report` 或定时 | Datadog Client | 拉取APM traces + logs（7天窗口） |
| 2 | 流量分析：按端点聚合、提取访问模式、检测异常 | Traffic Analyzer | 流量画像 + 异常信号 |
| 3 | 评分排序：`score = 请求量×0.4 + 错误率×0.3 + 业务重要性×0.3` | Traffic Analyzer | Top N端点排序 |
| 4 | Bot发送流量分析报告到Lark | — | Lark Card（热门端点、异常、未测路径） |
| 5 | PM/Dev `@bot traffic-gen` | Test Gen + Quality Filter | 三条并行路径 |

**三条测试生成路径：**

**Path 1: 高频路径测试 (`@traffic-driven @high-freq`)**
- 对Top N端点：分析trace中的参数分布 → 生成覆盖最常见参数组合的测试（>80%真实流量）
- 包含gap分析：哪些高频组合没有被已有测试覆盖

**Path 2: 异常回放 (`@anomaly-replay @from-prod`)**
- 从Datadog提取5xx/超时/异常trace → PII脱敏 → 回放到staging
- 能复现 → 生成永久回归测试
- 不能复现 → 记录为"临时性/已修复"

**Path 3: Chaos测试 (`@chaos @fault-injection`)**
- 基于APM服务依赖图 → 生成故障注入场景
- 详见Workflow 5

**Datadog集成：**
- APM: `GET /api/v2/spans/events/aggregate` — 按端点的请求量、错误率、延迟
- Logs: `POST /api/v2/logs/events/search` — ERROR/WARN日志及堆栈
- Service Map: `GET /api/v1/service_dependencies` — 上游依赖图
- PII脱敏：个人字段在测试生成前用faker数据替换

### 4.4 Workflow 4：E2E测试生成

> 📊 参见 [workflow-4-e2e-generation.drawio](diagrams/workflow-4-e2e-generation.drawio)

当AC被分类为`e2e`或`both`时，E2E测试生成作为PM需求驱动流程（Workflow 1）的一部分自动触发。

| # | 动作 | Agent | 输出 |
|---|------|-------|------|
| 1 | AC分类：AI分析每条AC → `service` / `e2e` / `both` | AC Extractor + Code Analyzer | 分类后的AC列表 |
| 2 | 扫描`be-e2e-automation`仓库：索引可用steps、数据模板、已有模式 | Code Analyzer | Steps目录 + few-shot示例 |
| 3 | 生成E2E测试文件（test + steps + data） | Test Generator | `.feature` + `.json` 文件 |
| 4 | 修复优先3层质量过滤 | Quality Filter | 过滤 + 修复后的文件 |
| 5 | 创建PR到`be-e2e-automation` | GitHub Client | Draft PR，标签 `@e2etest @service={name} @ai-generated` |

**关键设计决策：**
- Steps复用优先：优先使用已有steps，仅在无法覆盖时才生成新的
- 新steps遵循`be-e2e-automation`规范（`@ignore` tag、参数文档）
- 一次`@testgen confirm`可能产出两个repo的PR（service test repo + be-e2e-automation）
- PR reviewer从`be-e2e-automation`的CODEOWNERS自动分配

### 4.5 Workflow 5：Chaos测试

> 📊 参见 [workflow-5-chaos-testing.drawio](diagrams/workflow-5-chaos-testing.drawio)

| # | 动作 | Agent | 输出 |
|---|------|-------|------|
| 1 | 触发：`@bot chaos-report` | Datadog Client | 拉取服务依赖图 |
| 2 | 分析依赖：按调用频率排序 | Traffic Analyzer | 排序后的依赖列表 |
| 3 | 分析容错代码：检查circuit breaker、retry逻辑、fallback | Code Analyzer | 容错缺口报告 |
| 4 | 按级别生成chaos场景 | Test Generator | 带`@chaos`标签的`.feature`文件 |
| 5 | 质量过滤 | Quality Filter | 过滤后的文件 |
| 6 | 创建PR | GitHub Client | Draft PR，标签 `@chaos @fault-injection` |

**三个Chaos级别（按生产中发生频率排序）：**

1. **网络故障** — 上游503/504、超时、连接拒绝 → 验证circuit breaker、重试、降级
2. **数据异常** — 空响应、超大payload、字段缺失、类型不匹配 → 验证null安全处理、输入校验
3. **并发竞争** — 重复请求、并发写入 → 验证幂等性、锁机制

**实现方式：** Karate mock server（`karate-netty`）模拟故障上游响应，或使用服务feature flags实现更真实的测试。

---

## 5. Technical Implementation

### 5.1 Code Analyzer — 技术方案

**源码分析方式**：

```python
class CodeAnalyzer:
    def __init__(self, repo_path: str, domain_context: dict):
        self.repo_path = repo_path
        self.domain_context = domain_context
    
    def discover_apis(self) -> list[APIEndpoint]:
        """扫描Spring Boot Controller注解，提取API列表"""
        # 1. glob查找 *Controller.java
        # 2. 正则提取 @RequestMapping/@PostMapping/@GetMapping
        # 3. LLM读取handler方法体，总结业务逻辑
        
    def map_test_coverage(self) -> list[CoverageEntry]:
        """扫描.feature文件，映射到API"""
        # 1. 解析.feature中的url/path变量
        # 2. 匹配到discover_apis()的结果
        # 3. LLM分类每个scenario的测试维度
    
    def generate_gap_report(self) -> GapReport:
        """API列表 vs 测试覆盖 → gap报告"""
        
    def check_prd_consistency(self, acs: list, diff: str) -> ConsistencyReport:
        """对比AC和代码实现"""
```

**代码路径配置**（扩展domain-context.yaml）：

```yaml
code_paths:
  controllers: "fpc-fprtckt-springboot/src/main/java/**/controller/"
  services: "fpc-fprtckt-springboot/src/main/java/**/service/"
  tests: "service-test/src/test/java/fprtckt/"

analysis:
  framework: spring-boot
  annotations:
    controller: ["@RestController", "@Controller"]
    mapping: ["@RequestMapping", "@PostMapping", "@GetMapping", "@PutMapping", "@DeleteMapping"]

# E2E测试配置
e2e_config:
  repo: traveloka/be-e2e-automation
  domain_path: src/test/java/fpr
  service_tag: fprops
  shared_domains: [usr, pay, trp, common]

# 流量驱动测试配置（替代全量扫描）
traffic_analysis:
  datadog:
    api_key_env: DATADOG_API_KEY
    app_key_env: DATADOG_APP_KEY
    site: datadoghq.com
    service_name: fprtckt
    time_window_days: 7
  top_n_endpoints: 20
  pii_fields: [email, phone, name, address, creditCard]
  business_criticality:
    payment: 1.0
    booking: 0.9
    pricing: 0.8
    search: 0.7
    config: 0.2

# Chaos测试配置
chaos_config:
  enabled: true
  levels: [network_fault, data_anomaly, concurrency]
  mock_approach: karate-netty
  max_scenarios_per_dependency: 5
```

### 5.2 GitHub Integration

**Webhook 处理**：

```python
@app.post("/github/webhook")
async def github_webhook(request: Request):
    event = request.headers.get("X-GitHub-Event")
    if event == "pull_request":
        action = payload["action"]
        if action in ("opened", "synchronize"):
            # 触发 Code Analyzer → 分析diff → 评论PR
            await analyze_pr(payload["pull_request"])
    
    if event == "issue_comment":
        body = payload["comment"]["body"]
        if "@bot generate" in body:
            # 触发 Test Generator → 生成测试 → push commit
            await generate_tests_for_pr(payload)
```

**PR分析流程**：

```python
async def analyze_pr(pr: dict):
    diff = github_client.get_pr_diff(pr["number"])
    
    # 1. Code Analyzer: 分析diff影响
    changed_apis = code_analyzer.analyze_diff(diff)
    
    # 2. 查找关联PRD (通过PR描述中的Lark链接、或关联的Lark Task)
    prd_url = extract_lark_url(pr["body"])
    if prd_url:
        prd = lark_docs.fetch(prd_url)
        acs = ac_extractor.extract_acs(prd)
        consistency = code_analyzer.check_prd_consistency(acs, diff)
    
    # 3. 测试覆盖gap
    gaps = code_analyzer.analyze_coverage_for_changes(changed_apis)
    
    # 4. 生成评论
    comment = format_pr_review_comment(consistency, gaps)
    github_client.create_pr_comment(pr["number"], comment)
```

### 5.3 ReAct Loop 实现

从单次LLM调用升级为多步推理：

```python
class ReActAgent:
    """Agent with tool-use loop for code analysis tasks."""
    
    def __init__(self, tools: list[Tool], max_steps: int = 10):
        self.tools = {t.name: t for t in tools}
        self.max_steps = max_steps
    
    async def run(self, task: str, context: dict) -> AgentResult:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.append({"role": "user", "content": task})
        
        for step in range(self.max_steps):
            response = await llm.call(messages, tools=self.tool_schemas)
            
            if response.is_final_answer:
                return AgentResult(answer=response.content, steps=step+1)
            
            # Execute tool call
            tool_name = response.tool_call.name
            tool_result = await self.tools[tool_name].execute(response.tool_call.args)
            
            messages.append({"role": "assistant", "content": response.raw})
            messages.append({"role": "tool", "content": tool_result})
        
        return AgentResult(answer="Max steps reached", steps=self.max_steps)
```

**Code Analyzer 的工具集**：

| Tool | 功能 | 用途 |
|------|------|------|
| `read_file` | 读取指定文件内容 | 读Controller/Service代码 |
| `search_code` | grep搜索代码 | 查找注解、方法引用 |
| `list_files` | 列出目录下文件 | 发现Controller/测试文件 |
| `parse_feature` | 解析.feature文件结构 | 提取现有测试scenario |
| `get_pr_diff` | 获取PR diff | 分析代码变更 |

---

## 6. Data Flow

### 6.1 Agent间数据传递

| 步骤 | From | To | 数据 |
|------|------|----|------|
| 1 | Code Analyzer | AC Extractor | `api_list`, `coverage_map`, `gap_report` |
| 2 | AC Extractor | Merge | `prd_acs` |
| 3 | Code Analyzer | Merge | `technical_acs` |
| 4 | Merge | Test Generator | `confirmed_acs` + `coverage_context` |
| 5 | Test Generator | Quality Filter | `generated_files` |
| 6 | Quality Filter | GitHub Client | `filtered_files` + `filter_report` |

### 6.2 State Machine 增强

现有状态：`extracted → confirmed → refining → refined → finalized`

新增PR驱动状态：

```
pr_received → analyzing → reviewed → generating → filtered → committed
```

两条状态线共用同一个RunState结构，通过 `trigger_type` 字段区分：

```python
@dataclass
class RunState:
    trigger_type: str  # "requirement" | "pr_change" | "traffic_driven" | "e2e" | "chaos"
    # ... 现有字段保留
    pr_number: Optional[int] = None          # PR驱动时设置
    code_analysis: Optional[dict] = None     # Code Analyzer结果
    prd_consistency: Optional[dict] = None   # PRD一致性校验结果
```

---

## 7. Evolution Path

> 📊 详见 [evolution-path.drawio](diagrams/evolution-path.drawio)

### Phase A: 增强现有Bot

**A-1: Code Analyzer MVP**
- 实现API Discovery（扫描Controller注解）
- 实现Coverage Mapping（解析.feature文件）
- 实现Gap Report（API vs 测试对比）
- Lark Bot新增 `@bot analyze` 命令 → 展示gap报告

**A-2: 增强需求驱动流程**
- AC Extractor结合Code Analyzer补充技术AC
- Test Generator参考现有测试风格（few-shot from repo）
- 接入真实GitHub，真正创建PR
- Lark Bot Card格式优化

**A-3: GitHub PR驱动流程**
- 新增 `/github/webhook` endpoint
- PR打开时自动分析diff → 评论覆盖gap
- PRD-Code一致性校验
- `@bot generate` 命令 → 生成测试push到PR

**A-4: 流量驱动测试 + Chaos**
- 集成Datadog APM + Logs API
- 构建流量分析器（画像、访问模式、异常检测）
- 用流量驱动测试生成替代每周全量扫描
- 基于服务依赖图实现chaos测试生成
- 实现trace回放的PII脱敏

**A-5: E2E测试生成**
- 扫描`be-e2e-automation`仓库，构建steps目录
- AC分类（service / e2e / both）
- 生成E2E测试含steps + data → PR到`be-e2e-automation`
- E2E上下文的修复优先质量过滤

### Phase B: Multi-Agent演进

**B-1: Agent拆分**
- 每个agent独立为微服务（独立进程/容器）
- Agent间通过消息队列通信

**B-2: Dify编排层**
- 工作流可视化
- PM/leader可查看每步状态
- 保留Lark Bot作为交互层

**B-3: 扩展到其他服务**
- domain-context.yaml模板化
- Code Analyzer泛化（不限于Spring Boot）

---

## 8. Success Criteria

### Phase A 验收标准

1. **Code Analyzer**：能发现fprtckt 80%以上的API endpoint
2. **Gap Report**：准确标识无测试覆盖的API
3. **需求驱动**：PM从Lark发起 → 生成的测试 ≥60% 直接可用（不需要大量手动修改）
4. **PR驱动**：Dev提PR → bot自动评论覆盖分析 → Dev可一键生成测试
5. **测试质量**：生成的Karate测试通过Quality Filter 3层过滤
6. **E2E测试生成**：能生成通过质量过滤的有效E2E `.feature`文件，提PR到`be-e2e-automation`
7. **流量驱动**：流量分析准确识别Top N端点；生成的测试覆盖>80%高频参数组合
8. **Chaos测试**：生成的chaos场景正确测试circuit breaker和fallback行为
9. **质量过滤修复率**：≥50%初始失败的测试被LLM成功修复（现有syntax为0%，logic约30%）

### 量化目标

| 指标 | 当前 | Phase A目标 |
|------|------|------------|
| fprtckt service test覆盖率 | ~50% | ≥80% |
| 每个需求的测试生成时间 | 手动2-3天 | 自动<30分钟 |
| 生成测试可用率 | 未知 | ≥60% |
| 上线前测试回归 | 手动 | 自动触发 |
| 质量过滤通过率 | ~30%（大部分丢弃） | ≥70%（修复优先） |
| E2E测试覆盖 | 0% 自动化 | ≥3个关键流程覆盖 |
| 流量分析准确性 | N/A | Top 20端点准确识别 |

---

## 9. Constraints & Dependencies

### Technical Constraints

1. **LLM**：使用Traveloka GenAI Gateway（`genai.stg.tvlk-data.com`），模型 `gemini-2.5-flash`
2. **代码访问**：Code Analyzer需要访问fprtckt repo（本地clone或GitHub API）
3. **CI集成**：需要GitHub Actions权限（webhook + PR comment + push commit）
4. **Lark权限**：现有Bot权限已配置完成

### Out of Scope (Phase A)

1. UI层E2E测试（浏览器自动化）——QA手动测试的部分暂不替代
2. 跨服务集成测试——Phase A只做fprtckt单服务
3. Dify部署——Phase B再引入
4. 其他服务推广——先跑通fprtckt
