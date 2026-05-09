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

---

## 2. Architecture Overview

> 📊 **架构图** — 用 draw.io 打开：
> - [architecture-overview.drawio](diagrams/architecture-overview.drawio) — 四层架构总览
> - [workflow-1-pm-requirement.drawio](diagrams/workflow-1-pm-requirement.drawio) — 需求驱动流程
> - [workflow-2-dev-pr.drawio](diagrams/workflow-2-dev-pr.drawio) — PR驱动流程
> - [workflow-3-scheduled-scan.drawio](diagrams/workflow-3-scheduled-scan.drawio) — 定期扫描流程
> - [evolution-path.drawio](diagrams/evolution-path.drawio) — Phase A → B 演进路线

**四层架构：**

| 层 | 职责 | 组件 |
|----|------|------|
| **触发层** | 接收外部事件，路由到编排层 | Lark Bot (PM需求), GitHub Webhook (Dev PR), Cron (定期扫描) |
| **编排层** | 状态机 + 流程路由 | Run Manager: 需求驱动 / PR驱动 / 扫描驱动 三种流程 |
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

**现有能力保留**：从PRD文本提取结构化AC（Given/When/Then/confidence/test_type）。

**新增增强**：
- 接收 Code Analyzer 的 API 信息作为上下文
- 自动补充技术AC（PRD没写但代码逻辑需要测试的场景）
- 标记AC来源：`source: "prd"` vs `source: "code_analysis"`

```
输入增强:
  prd_text: "..." 
  code_context: {  ← 新增，来自Code Analyzer
    "apis": [...],
    "existing_tests": [...],
    "business_invariants": [...]
  }

输出增强:
  extracted_acs: [
    {"id": "AC1", ..., "source": "prd"},
    {"id": "AC-T1", ..., "source": "code_analysis",  ← 技术AC
     "reason": "PricingController.calculate() 有 discount=0 边界但没有对应PRD描述"}
  ]
```

---

### 3.3 Test Generator Agent（增强）

**现有能力保留**：根据AC生成Karate `.feature` 文件。

**新增增强**：
- 接收现有测试作为few-shot参考（Code Analyzer提供），生成风格一致的测试
- 支持生成跨服务集成测试（Phase A后期）
- 利用API schema信息生成更精确的request/response断言

---

### 3.4 Quality Filter Agent（保留）

现有3层过滤保持不变：
1. **语法层**：.feature结构校验 + 自动修复
2. **逻辑层**：断言质量检查 + LLM重试
3. **去重层**：TF-IDF vs 现有repo测试

---

## 4. Workflow Specifications

### 4.1 流程1：PM需求驱动

> 📊 详见 [workflow-1-pm-requirement.drawio](diagrams/workflow-1-pm-requirement.drawio)

| # | 动作 | Agent | 输出 |
|---|------|-------|------|
| 1 | PM `@bot extract <URL>` 或 Task 自动触发 | — | 触发流程 |
| 2 | 提取PRD中的AC + 分析相关代码补充技术AC | AC Extractor + Code Analyzer | 合并AC列表 (📋 PRD + 🔍 技术) |
| 3 | Bot展示AC列表 (Lark Card)，PM审查 | — | PM `@bot edit` / `@bot confirm` |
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

### 4.3 流程3：定期全量扫描

> 📊 详见 [workflow-3-scheduled-scan.drawio](diagrams/workflow-3-scheduled-scan.drawio)

| # | 动作 | Agent | 输出 |
|---|------|-------|------|
| 1 | Cron 每周触发 (或手动) | — | 启动全量扫描 |
| 2 | 扫描所有 API + 映射所有现有测试 | Code Analyzer | 完整 Gap 报告 |
| 3 | Bot 在 Lark 群聊发送覆盖率周报 | — | Lark Card (总API/已测试/覆盖率/高优先gap) |
| 4 | PM/Dev `@bot fill-gaps` | Test Gen + Quality Filter | 批量 Draft PR(s) |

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
    trigger_type: str  # "requirement" | "pr_change" | "scheduled_scan"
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

**A-4: 定期扫描**
- Cron触发全量分析
- 覆盖率周报推送到Lark群聊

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

### 量化目标

| 指标 | 当前 | Phase A目标 |
|------|------|------------|
| fprtckt service test覆盖率 | ~50% | ≥80% |
| 每个需求的测试生成时间 | 手动2-3天 | 自动<30分钟 |
| 生成测试可用率 | 未知 | ≥60% |
| 上线前测试回归 | 手动 | 自动触发 |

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
