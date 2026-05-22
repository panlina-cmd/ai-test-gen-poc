# AI-Driven Integration Test Platform — Tech Review

> **Team:** Flight Pricing (fprtckt)  
> **Author:** Pan Lina  
> **Date:** 2026-05-22  
> **Status:** In Progress (Flow A MVP done, Flow B building)

---

## 1. Problem

| 痛点 | 现状 | 目标 |
|------|------|------|
| 新功能验证慢 | 人工写集成测试，PR cycle 长 | PR push → AI 自动生成 test → CI 运行 → 2-5 min 反馈 |
| 回归检测难 | 隐性 regression 只能靠 QA 手动验 | 每个 PR 自动对比 old/new response → AI 分类 diff |
| 测试覆盖低 | 146 modules，~50% 自动化覆盖 | AI 持续积累 service test，覆盖率稳步增长 |

---

## 2. Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                    Trigger (fpr-fprtckt repo)                        │
│   PR push  │  /approve-spec comment  │  Lark Bot  │  Manual        │
└───────────────────────────┬─────────────────────────────────────────┘
                            │  workflow_dispatch (Cross-Repo)
┌───────────────────────────▼─────────────────────────────────────────┐
│                    AI Agent (独立 repo: ai-test-gen-poc)             │
│                                                                      │
│   ┌──────────────────────┐         ┌──────────────────────┐        │
│   │   Flow A             │         │   Flow B             │        │
│   │   Feature Test Gen   │         │   Regression Replay  │        │
│   └──────────┬───────────┘         └──────────┬───────────┘        │
│              │                                  │                    │
└──────────────┼──────────────────────────────────┼───────────────────┘
               │                                  │
┌──────────────▼──────────────────────────────────▼───────────────────┐
│                    Output (写回 fpr-fprtckt PR)                      │
│   GitHub Check Run  │  PR Comment  │  Lark Card  │  Auto PR        │
└─────────────────────────────────────────────────────────────────────┘
```

**关键设计决策：**

| 决策 | 选型 | 理由 |
|------|------|------|
| AI Agent 代码位置 | 独立 repo（ai-test-gen-poc） | 解耦、可复用到其他服务、独立迭代 |
| 触发方式 | GitHub Actions workflow_dispatch | 零 infra 维护，天然有 PR context |
| LLM | Gemini 2.5 Flash | 成本低、速度快、已有 gateway |
| 测试框架 | Karate（复用现有） | 团队已有 service-test 基础设施和 CI |
| 跨 Repo 通信 | Classic PAT + workflow_dispatch | 简单可靠，无需额外服务 |

---

## 3. Flow A: New Feature Test Generation

**触发条件：** PR 引入新功能（LLM Planner 自动判断）

```
PR push → Planner 判断需要 Flow A
    → Context Agent 收集 PR diff + code + seeds
    → Generator Agent (Gemini) 生成 YAML test spec
    → Reviewer Agent (≤3 轮自检)
    → spec_to_karate.py 转换为 .feature 文件
    → Git push 到 PR branch
    → fpr-fprtckt CI 自动执行 (ECS sandbox)
    → GitHub Check "AI Integration Test" 展示结果
```

**沉淀：** 生成的 `.feature` 文件 merge 后成为永久 service test，每次 PR CI 自动复跑。

**当前状态：** ✅ MVP 已完成（端到端跑通）

---

## 4. Flow B: Regression Replay

**触发条件：** 几乎所有 PR（安全网）

```
PR push → 加载所有 seeds（6 endpoints，全量重放）
    → 启动双镜像 sandbox: old (main) + new (PR)
    → 相同 request 同时发送到 old & new
    → JSON deep diff 对比 response
    → AI Classification (Gemini): expected / regression / noise
    → GitHub Check "Regression Replay" 展示结果
```

**双镜像实现：**
- 复用现有 docker-compose 基础设施（Postgres、Redis、Mongo、WireMock、LocalStack）
- 新增一个 `fprtckt-new` container（不同 image tag，不同 IP）
- fprtckt 不写 DB（只写 Redis 缓存），两实例共享 infra 无冲突

**沉淀：** Seeds + ignore rules + baseline 作为 regression spec，持续积累。

**当前状态：** 🚧 Building（Week 1-2）

---

## 5. Result 呈现

### 5.1 Flow A — GitHub Check

PR 的 Checks tab 出现 **"AI Integration Test"** card：

```
✅ AI Integration Test — All 12 scenarios passed
   Duration: 4m 12s | Coverage: 85/100

   ├── ✅ connecting_happy_path: 200 OK, response matches
   ├── ✅ connecting_multi_segment: 200 OK, 3 fares returned
   ├── ❌ connecting_negative_price: Expected 400, got 500
   └── ...
```

### 5.2 Flow B — GitHub Check

PR 的 Checks tab 出现 **"Regression Replay"** card：

```
✅ Regression Replay — No regressions detected

   Endpoint              Seeds   Pass    Diff
   /calculate/connecting   15     15 ✅    0
   /calculate/agentfare    10      9 ✅    1 🔄
   /pricing/ncrules         8      8 ✅    0
   /calculate/bundling     12     12 ✅    0

   🔄 Expected Changes: 1
     • /calculate/agentfare: surcharge field added (matches PR intent)

   ❌ Regressions: 0
   🔇 Noise: 0
```

### 5.3 Lark 通知

跑完后发 Lark Card 到团队群，包含 pass/fail summary + link to full report。

---

## 6. Planner Routing（何时跑哪条 Flow）

| 触发场景 | Flow A | Flow B | 说明 |
|----------|:------:|:------:|------|
| PR push — 新 feature | ✅ | ✅ | 两条都跑 |
| PR push — refactor/fix | ❌ | ✅ | 只需确认没弄坏 |
| PR push — 仅 config/test | ❌ | ✅ | 低风险，轻量回归 |
| Bot `@testgen genspec` | ✅ | ❌ | 人工指定生成测试 |
| Bot `@testgen regression` | ❌ | ✅ | 人工指定跑回归 |

**PR push 时由 LLM Planner Agent 自动判断**（分析 PR title + file list + diff summary），成本：一次 LLM 调用（几百 token）。

---

## 7. 成本分析

| 项目 | Flow A | Flow B |
|------|--------|--------|
| LLM 调用 | ~3-5 次/PR（Generator + Reviewer） | ~1 次/PR（Classifier） |
| Token 估算 | ~5000-10000 tokens/PR | ~2000 tokens/PR |
| Compute | ECS sandbox 4-5 min | Docker dual-image 2-3 min |
| 触发频率 | 仅新功能 PR（~30%） | 几乎所有 PR（~90%） |
| Gemini Flash 成本 | ~$0.01-0.02/PR | ~$0.005/PR |

---

## 8. Implementation Timeline

| Phase | 内容 | 时间 | 状态 |
|-------|------|------|------|
| **Phase 1** | Flow A MVP：AI 生成 → Karate → CI → Check | Week 1-2 | ✅ Done |
| **Phase 2** | Flow B MVP：双镜像 replay → diff → AI 分类 → Check | Week 3-4 | 🚧 In Progress |
| **Phase 3** | 增强：Lark Bot 交互、blocking signal、seed 自动录制 | Week 5-6 | Planned |
| **Phase 4** | Production Hardening：监控、fallback、扩展到其他服务 | Week 7-8 | Planned |

---

## 9. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| AI 生成测试质量不稳定 | 误报/漏报 | Reviewer Agent ≤3 轮自检 + 人工 approve gate |
| Regression 分类不准确 | 开发者失去信任 | 初期只报告不 block，积累准确率后再启用 blocking |
| GHA runner 资源/超时 | 长时间 PR 卡住 | 6h 超时兜底 + 可手动取消 |
| Dual-image 启动慢 | PR feedback cycle 变长 | Docker layer cache + 预拉取 base image |
| LLM API 不可用 | Pipeline 失败 | Graceful degradation（skip AI，直接报 raw diff） |

---

## 10. Future Extensions

- **扩展到其他服务**：fpr-fare-engine、fprlari 只需加 trigger workflow + 配置 endpoints
- **Production 流量录制**：低采样 + PII scrub → 持续更新 seeds
- **Blocking Signal**：准确率达标后，regression = block merge
- **Self-healing**：test failure → AI 自动修复 → re-run
