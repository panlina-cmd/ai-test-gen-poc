# AI 上下文增强 + PR 驱动 Workflow 2 — 策略回撤

**Date:** 2026-05-18
**Status:** Active (supersedes 05-15 as the V1 main line)
**Scope:** fprtckt service (Flight Pricing)

---

## 1. 为什么回撤

[2026-05-15 流量回放与变异平台](2026-05-15-ai-traffic-mutation-platform-design.md)的核心思路是"以真实生产流量为种子,AI 做靶向变异,在沙箱里跑断言"。设计本身完整,但在我们尝试落地的过程中发现:

| 阻力 | 实际情况 |
|------|----------|
| **生产流量采集** | 需要在 fprtckt 加 Spring Filter(Phase 1B),或在生产前加 HAProxy 转发(Phase 1A 只能跑 staging)。前者要走 infra 评审 + 改 146 个 Gradle 模块的部署模板;后者生产侧没条件。两条路都需要重 infra 改造,本团队推不动。 |
| **沙箱执行** | docker-compose 13 容器在本地 work,但 CI 跑要打 PR image + 推 ECR + 等容器健康检查,启动 >2min,资源占用高。 |
| **种子价值不对称** | 我们做了 [wiremock-poc](../../../wiremock-poc/) 验证从 staging 录流量,最后只采到 4 条 mapping。"种子"本质上只给 AI 提供了**真实 payload 形状**这一项上下文,远没到撑起整套 mutation + replay 平台的密度。 |
| **生成 spec 的杠杆点不在 mutation** | 反过来看,如果 AI 拿不到代码上下文和需求上下文,即使有 100 条种子,变出来的 spec 也是"输入对了,断言不对"。AI 生成质量的瓶颈在**输入语义**,不是输入分布。 |

**结论:** 流量回放 / 变异 / 沙箱执行 / self-heal 这条路目前 ROI 不够,**降级为 V3 future**。当前主线回到 [2026-05-14 智能测试 Agent 设计](2026-05-14-intelligent-test-agent-design.md)。

---

## 2. 主线重定义

**核心信念:** 提高 AI 生成测试质量的杠杆点是**上下文**,不是流量。

具体把以下上下文维度堆给 AI:

| 维度 | 现状 | V1 目标 |
|------|------|---------|
| PRD 文本 | ✅ 已通过 Lark Docs API 拉取 | 保持 |
| API 列表 + Controller handler 方法体 | ✅ [code_analyzer.py](../../../tools/test_gen/code_analyzer.py) 已实现 | 保持 |
| 现有测试覆盖映射(coverage map) | ✅ 已实现 | 保持 |
| **Service 一跳调用上下文** | ❌ 缺失(只截 Controller handler) | **新增** |
| **下游 Feign 客户端列表 + 签名** | ❌ 缺失 | **新增** |
| **Repository / Mapper 调用** | ❌ 缺失 | **新增** |
| **PRD → 相关 API 精准筛选** | ❌ 现在 prompt 灌全部 API,噪声大 | **新增** |
| **真实请求/响应 payload 样例** | ❌ wiremock 录了但没用 | **新增**(只作 context,不做 replay) |
| **PR diff(PR 触发模式)** | ❌ 完全没有 PR 驱动入口 | **新增** |

---

## 3. 范围

### V1 in scope(本 plan 覆盖)

1. **Call Chain Analyzer** — Controller → Service → Feign / Repository 的静态调用链追溯
2. **Targeted code context** — 按 PRD 精准筛选要喂给 AI 的 API 子集
3. **Payload sample injection** — 把 [wiremock-poc/mappings](../../../wiremock-poc/mappings/) 退化成"真实样例 payload 库"注入 prompt
4. **PR-driven entry(Workflow 2)** — 实现 05-14 Workflow 2:`POST /github/webhook` + PR diff 分析 + PRD-Code 一致性校验 + PR comment 报告
5. **Lark Bot 衔接** — 现有 PM 流程继续 work,可选 `--pr` 参数享受 PR-aware context

### V1 out of scope(明确不做,留给 future)

| 弃用项 | 原归属 | 处置 |
|--------|--------|------|
| 沙箱执行 / docker-compose CI | 05-15 Phase 3 | V3 future |
| AI mutation / self-heal | 05-15 Phase 2/4 | V3 future |
| 生产流量采集(Spring Filter) | 05-15 Phase 1B | V3 future |
| Datadog APM 流量分析 | 05-14 Workflow 3 | 等 V1 PR 模式稳定后再启动 |
| E2E / chaos 测试生成 | 05-14 Workflow 4/5 | 单独立项 |
| 失败诊断 LLM 反思 | 05-15 Phase 4 | 等真实 PR 报告积累后再做 |

---

## 4. 架构(变更后)

```mermaid
flowchart TD
    PRD[PRD Lark Doc]
    PR[GitHub PR diff]
    Repo[fpr-fprtckt repo]
    WM["wiremock-poc/mappings/*.json"]

    subgraph CA [Code Analyzer]
        Disc[API Discovery]
        Cov[Coverage Mapping]
        Chain[Call Chain Tracer]
    end

    subgraph Ctx [Context Builder]
        Focus[PRD/Diff to API Filter]
        Pay[Payload Sample Picker]
    end

    PRD --> Focus
    PR --> Focus
    Repo --> Disc
    Repo --> Cov
    Repo --> Chain
    WM --> Pay

    Disc --> Focus
    Chain --> Focus
    Focus --> Bundle["Targeted Context Bundle"]
    Pay --> Bundle
    Bundle --> Prompt["ac-extractor LLM"]
    Prompt --> ACs[Confirmed ACs]
    Prompt --> Report["PR Comment Report"]
    ACs --> TG[Test Generator]
```

### 两个入口共享同一套 Context Builder

| 入口 | 触发 | 用到的上下文 | 输出 |
|------|------|--------------|------|
| Lark Bot(PM 驱动,已有) | `@testgen extract <PRD url>` | PRD + 全 codebase + call chain | AC → 确认 → Karate `.feature` PR |
| GitHub Webhook(新增,Dev 驱动) | PR opened/synchronize | PR diff + PRD(可选)+ changed code 的 call chain | PR comment 报告(影响范围 + 一致性 + 建议 AC) |

---

## 5. 模块边界

| 模块 | 路径 | 职责 |
|------|------|------|
| `code_analyzer` | [tools/test_gen/code_analyzer.py](../../../tools/test_gen/code_analyzer.py) | API discovery + coverage(已有,加 `focus_apis` 参数) |
| `call_chain` | `tools/test_gen/call_chain.py`(新) | Controller→Service→Feign/Repo 调用链追溯 |
| `context_focus` | `tools/test_gen/context_focus.py`(新) | 根据 PRD/diff 推出相关 API 子集 |
| `payload_samples` | `tools/test_gen/payload_samples.py`(新) | 从 wiremock mappings 选 1-2 条真实样例 |
| `pr_analyzer` | `tools/test_gen/pr_analyzer.py`(新) | 编排 PR 驱动入口:diff → changed APIs → context → AC → 一致性 |
| `pr_reporter` | `tools/test_gen/pr_reporter.py`(新) | PR comment markdown 渲染 |
| `ac_extractor` | [tools/test_gen/ac_extractor.py](../../../tools/test_gen/ac_extractor.py) | 加 `call_chains` / `payload_samples` 入参 |
| `github_client` | [tools/test_gen/github_client.py](../../../tools/test_gen/github_client.py) | 加 `get_pr` / `get_pr_diff` / `create_pr_comment` |
| `service` | [tools/test_gen/service.py](../../../tools/test_gen/service.py) | 加 `POST /v1/pr/analyze` + `POST /github/webhook` |

---

## 6. PR Comment 报告示例

```
### AI PR Analysis

**Changed APIs**
- POST `/api/pricing/calculateBundlingPricingBulk` — handler: `calculateBulk` (BundlingPricingController.java)

**Call Chain**
POST /api/pricing/calculateBundlingPricingBulk
  -> BundlingPricingController.calculateBulk()
    -> BundlingPricingCalcService.calculate()
      -> BundlingPricingSafeguardServiceImpl.validate()  [MODIFIED]
        -> FeatureControlClient.getThreshold("bundling.safeguard.threshold")
      -> PricingEngineClient.getFare()

**PRD ⇄ Code Consistency** (PRD: [Bundling Pricing Safeguard](https://...))
- ✅ AC1: markup ±5% 内正常 — 实现一致
- ✅ AC2: markup >10% fallback 归零 — 实现一致
- ⚠️ AC3: 多币种可配置不同阈值 — 代码中 threshold 是单一常量,未读 currency

**Coverage Gaps**
- POST /api/pricing/calculateBundlingPricingBulk: 0 个现有测试覆盖到改动方法

**Suggested ACs** (run `@testgen generate` to create tests)
1. markup within threshold => safeguardStatus=NORMAL
2. markup exceeds threshold => safeguardStatus=FALLBACK, markUpDown=0
3. multi-currency threshold lookup (gap from AC3)
```

---

## 7. 演进路径

| 阶段 | 内容 | 时间盒 |
|------|------|--------|
| **Now** | Phase 0-4(本 plan) | 当前迭代 |
| **Next-1** | PR 报告里加 `@bot generate` 触发测试生成(已有 Lark 链路复用) | 待 PR 报告 dogfood 2 周后 |
| **Next-2** | Feign client mock 自动建议(从 call_chain 推出来) | Next-1 后 |
| **Next-3** | Datadog APM 接入(05-14 Workflow 3) | 业务密度足够后 |
| **V3 future** | 沙箱 + mutation + replay(05-15 原设计) | 有人力 / 真实需求后 |

---

## 8. 与 05-14 / 05-15 文档的关系

- [2026-05-14 智能测试 Agent 设计](2026-05-14-intelligent-test-agent-design.md):本 plan 是它的 V1 落地切片(主要落 Workflow 1 增强 + Workflow 2,不做 Workflow 3/4/5)
- [2026-05-15 流量回放与变异平台](2026-05-15-ai-traffic-mutation-platform-design.md):整体降级为 V3 future。其中"Call Chain Analysis(§4.3)"思想被本 plan 吸收并改造为静态调用链追溯模块
- 已录制的 [wiremock-poc](../../../wiremock-poc/) 不删,降级为 payload context 库
