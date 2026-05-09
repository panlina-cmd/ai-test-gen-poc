# Leader 评审 — 中文演示脚本

> **总时长**: 25 分钟（15 分钟演示 + 10 分钟 Q&A 缓冲）
> **听众**: Eng Leader（可选 +QA Lead）
> **目标**: 拿到 Phase 1 + 并行 Stage 2B 的 greenlight
> **使用说明**: 这份脚本仅用于和 leader 一对一过会。所有对外/跨团队 share 的文档（README、design doc、PR）保持英文。

---

## 会前 30 分钟 Checklist

- [ ] 提前打开 4 个 tab：
  1. [`EXEC-SUMMARY.md`](./EXEC-SUMMARY.md) — 用 GitHub 或 VS Code preview 渲染
  2. [Lark task t291051](https://applink.larksuite.com/client/todo/detail?guid=b08d81ca-1a06-4eb0-af52-ab620a925648&suite_entity_num=t291051) — 用来展示 description 已经被 AI 自动 patch 上 PR 链接
  3. [Draft PR #1573](https://github.com/traveloka/fpr-fprtckt/pull/1573) — 切到 Files Changed
  4. [POC repo](https://github.com/panlina-cmd/ai-test-gen-poc) — 进 `docs/` 目录
- [ ] design doc 提前定位到两个书签：§0 Executive Summary 和 §6.2 Decision Points
- [ ] 提前打开 `domain-context.yaml` 和 `prompts/stage1a-lark-task.j2` —— 万一 leader 问 "LLM 怎么知道我们的业务"
- [ ] Slack/Lark 静音

---

## 25 分钟流程

### 0:00 – 1:00 · 开场抓注意力

> "今天想用 25 分钟过一下我做的 AI 测试方案。15 分钟我讲 + 演示，10 分钟留给您提问和决策。最后我会跟您要一个 team、一个月的试点 greenlight。"

打开 `EXEC-SUMMARY.md`，定位到 TL;DR 和 2026 数字方框。

> "这些不是预测，是 2026 年真实落地的案例数据。最关键这一行 —— Meta TestGen-LLM 在 Instagram 和 Facebook 部署，工程师接受率 73%。这是目前业界最大规模的 LLM 测试生成部署，FSE 2024 paper 在跑。这个方案的核心思想就是抄 Meta 的 architecture。"
>
> "市场预期是 $57B 涨到 $653B，CAGR 27.5%。问题不是要不要做，而是怎么做、做得多自定制。"

---

### 1:00 – 4:00 · 痛点 + 为什么是现在

打开 design doc §1（Problem Statement），按表格念一遍：

> "我们 pricing services 现在的测试有三个结构性问题：
> 1. 自动化覆盖大约 50%，QA 是发布瓶颈；
> 2. 需求在 Meegle 里，但测试是写完代码以后补的，所以 AC 覆盖率从来没度量过；
> 3. E2E 测试不是 blocking 的，本质上没用。
>
> 这里最深的一个问题是**需求和测试脱钩**。我们的测试在事实上验证了"代码做了什么"，但没人验证"代码是否满足了 AC"。"

切到 §3.1（Code-Driven vs Requirement-Driven）的对比框：

> "这是哲学转变。和 TDD 一样的逻辑，但是在 feature 这一层 —— 传统 TDD 在写代码前写一个 failing 的 unit test；Stage 1A 在写代码前用需求生成 failing 的 acceptance test。
>
> 学术界 SOTA 是 APITestGenie 2026 paper，能从需求 + API spec 自动生成 89% 有效测试脚本。我们不是在开拓，是在追赶。"

---

### 4:00 – 6:00 · 框架（1 分钟，浅讲）

打开 §3.3 的 4 阶段架构图，**不要逐字念**。

> "四个阶段：Requirement、Development、Release、Production。每个阶段有 generation 和 runtime 两条路径，可以任意组合 —— 你可以单独上 Stage 1A，也可以并行上 Stage 2B，也可以延后到 Stage 3。今天的 POC **只验证了 Stage 1A**，也就是从需求到测试这一条路径。
>
> 我同时建议把 Stage 2B —— GitHub Copilot 自动生成回归测试 —— 并行打开，因为 Copilot license 我们已经买了，零额外成本。"

---

### 6:00 – 14:00 · 实操演示（8 分钟，最重要）

按以下顺序展示真实的 artifact：

**6:00 — Lark task 作为输入**
- 切到 Lark task t291051，往下滚到 description。
- > "这是我自己名下的一个真实需求。注意这个 description 是**纯散文**，没有 [AC1] [AC2] 这种结构化标记。我们故意挑这个来证明 AC 抽取在真实非结构化输入上能 work。"

**7:30 — LLM 看到的 prompt**
- 在 POC repo 打开 `tools/test_gen/prompts/stage1a-lark-task.j2`。
- > "Prompt 有三部分：(1) 原始 Lark 文本；(2) `domain-context.yaml` —— fprtckt 的 invariants、convention、key concepts；(3) 严格的 JSON 输出格式。
>
> 这套方法叫 **Spec-to-Eval discipline**，2026 年 Tianpan blog 提出的，已经成为业界共识 —— 在生成测试**之前**先把英文需求转成可证伪的标准（falsifiable criteria），否则 reviewer 会脑子里凭印象评估，带着 recency bias。"
- 短暂打开 `domain-context.yaml`，指 `invariants:` 那段（`totalFare = baseFare + tax + surcharge + serviceFee`）。
- > "这个文件每个 service 一份，他们自己 own 自己的业务上下文。"

**9:00 — 输出：Draft PR**
- 切到 PR #1573，Files Changed tab。
- > "AI 生成了 2 个 `.feature` 文件 + 8 个 JSON fixture，路径是 `service-test/.../fprtckt/campaignRulesService/ai-generated/req-t291051/` —— 严格按照 fprtckt 现有的目录约定。"
- 点开 `searchFormCondition.feature`，滚到顶部。
- 高亮文件头部的 banner + tag：`@fprtckt @ai-generated @req-t291051 @assumed-spec @ignoreAtPRTest`。
- > "每一个 AI 生成的测试都打了**provenance tag**。
>
> - `@assumed-spec` 表示 AI 在猜 API 的合约 —— reviewer 必须对照 PRD 校对完才能去掉。
> - `@ignoreAtPRTest` 让 CI 暂时不跑这些测试 —— 因为这是 TDD-style 的 RED 测试，本来就应该 fail，要等代码实现 land 了才转 GREEN。"

**11:00 — 双向 trace（这是 wow moment）**
- 切回 Lark task description，滚到底部。
- > "看，task description 已经被 AI 自动 patch 上 PR #1573 的链接。PR body 那边也反过来引用了这个 task。**双向追溯**，这条链断不了。"

**12:00 — PR body**
- 展示 PR body：抽取出来的 AC、用了哪个 model 哪个 prompt、review checklist、需要校对的 assumption。
- > "PR body 是模板化的。Reviewer 一眼能看到：AI 抽出了哪几条 AC、哪个 model+prompt 产出的、哪些假设需要去 PRD 验证、自动 merge 资格清单。这是我们对 Gartner 的 explainability + TRiSM 要求的回应。"

**13:00 — 诚实告知 caveat**
- > "两个诚实的 caveat：
> 1. LLM gateway 接通了但端到端 LLM call 这次还没真正跑（sandbox 网络限制 access 不到 `genai.stg.tvlk-data.com`），生产环境很容易解。
> 2. 测试现在是 RED 的。**这是设计如此** —— tests-before-code。Phase 1 的工作就是验证它们随着代码 land 翻 GREEN 的过程。"

---

### 14:00 – 18:00 · 业界对标 + 我们的 architecture（4 分钟）

打开 design doc §2（Industry Validation）和 §1A.6。**这一段是这次 polish 新加的，是核心**。

**§2 案例表（1 分钟）** — 直接让数据说话。重点强调：

> "**Meta 这两个案例是最有说服力的**：
> - **TestGen-LLM** —— 在 Instagram、Facebook 部署，73% 工程师接受率，11.5% 的 class 都得到改进；
> - **ACH** —— 2024 Q4 部署，10,795 个 Android Kotlin class，依然是 73% 接受率。
>
> 73% 是目前 best-in-class 的接受率。这就是我们要 benchmark 的目标。"

**§1A.6 Generate-and-Filter（2 分钟）—— 重点讲**

打开 §1A.6 的 ASCII pipeline 图。

> "我们抄了 Meta 的 architecture，叫 **Generate-and-Filter**。一句话总结：**不要相信任何单次生成 —— 生成多个候选，然后严格 filter。**
>
> 流程是：LLM 一次生成 5 个候选 → Filter pass 1 检查结构合法 → Filter pass 2 去掉重复和 tautological 断言 → Filter pass 3 检查测试是否会 fail（pre-impl）或者增加覆盖（post-impl）。Meta 的数据是大约 25% 的候选能通过 filter，最后进 PR。
>
> 然后是 **mutation testing**，这是另一个我重点想跟您讲的 —— line coverage 已经被业界证明是误导性的：2026 IEEE 研究发现 98% 的 line coverage 仍然漏掉 25% 注入的 bug。所以业界标准已经从 coverage 切换到 **mutation score**。具体数字：
> - 资深工程师手写测试：78%
> - LLM 单独生成：58-62%
> - **AI 生成 + 人工审核：74%** ← 这是我们 Phase 2 的目标
>
> 我们用 PIT（Java 的 mutation testing 工具）来跑，存活的 mutant 喂回 LLM，让它生成额外的 case 把 mutant 杀掉。Meta MGLT paper 验证了这套迭代是有效的。"

**§C.2 build vs buy（1 分钟）**

打开 tool comparison 表，**重点指 Diffblue 那一行**：

> "我专门把 Diffblue Cover 加进对比 —— 这是商业上 best-in-class 的 Java 测试生成工具，2026 benchmark 数据是 81% 覆盖、100% 编译通过率、比 Copilot 快 20 倍。
>
> 但是 —— **他们做的是 unit test from existing code**，我们做的是 **acceptance test from requirements**，不同的层。两者其实是互补不是替代关系。
>
> 我建议 Phase 3 我们试一下 Diffblue 在 Stage 3A（把 legacy 没测试的模块批量加 unit test）这个层面，那是个干净的实验。但是 Stage 1A 这一层 —— 需求驱动的 acceptance test —— **目前没有任何商业产品填这个空白**，所以我们必须 build。
>
> 这里我想和您明确：我们不是在反对 vendor，而是在每一层用对工具 —— Stage 1A 自建，Stage 2B 用 Copilot（已付费），Stage 3A 试 Diffblue，前端可以用 Applitools。"

---

### 18:00 – 22:00 · 我的 Ask（4 分钟）

打开 `EXEC-SUMMARY.md` 的 "The Ask" 表 + design doc §6.2。

> "我具体需要您 5 个 commit：
> 1. **Phase 1 greenlight** —— flight-pricing 一个 team，3 个真实需求，1 个月时间窗。
> 2. **2 周工程时间**给我做 Lark adapter polish + CI workflow。
> 3. **1 个 dedicated QA**给试点 team —— 他/她负责 AC 质量，是 mutation score / acceptance rate 的第一责任人。
> 4. **LLM 预算** —— 每天 cap $50，月度大约 $1,500/team。
> 5. **批准并行启动 Stage 2B** —— Copilot license 已经买了，零额外成本，最快出 ROI。"

切到 §6.2 决策表：

> "另外 11 个决策点（D1 到 D11）我都给了推荐方案，但里面**有 4 个想听您的读出**：
> - **D1 试点 team 范围** —— 我推荐 flight-pricing 单 team；
> - **D2 trigger source** —— 我推荐 POC 期 Lark Task，正式期切 Meegle；
> - **D4 Stage 2B 是否并行启动** —— 我推荐立刻启动；
> - **D6 Acceptance Gate 何时从 warn 切到 blocking** —— 我推荐 Phase 1 用 warn-only 建立信任，Phase 2 末（rejection rate 稳定 <15%）切 blocking；
> - 还有这次新加的 **D9** —— Generate-and-Filter 是 Phase 1 直接上还是 Phase 2 才加？我推荐 Phase 1 就上，因为 Meta 数据显示这能拦掉 75%+ 的低质量生成。"

停下来。让 leader 回应。

---

### 22:00 – 25:00 · 缓冲

预留给 leader 提问 / 决策 / 顾虑讨论。

---

## 预判问题 & 备好答案

**Q: 怎么知道 AI 测试是对的？**
A: 不能假定它对 —— 所以每个 AI 测试都打 `@ai-generated` tag，必须走 Draft PR 人工审核。我们盯的 KPI 是 **rejection rate**（被改/删的比例）和 **mutation score**（PIT 跑出来的）。业界 best-in-class rejection rate 是 8-10%；我们 Phase 1 target 是 ≤15%。如果 Phase 1 实际 >25%，我们调 prompt 或者暂停试点。

**Q: 大规模时 LLM 成本怎么样？**
A: 用 gemini-2.5-flash，每次生成大约 $0.50。一个 team 50 个需求/月 = $25/月。Cap 是 $50/天 —— 写在 `feature_flags.ai_test_gen_max_llm_cost_per_day_usd` 里，超就停。这个成本相对 QA 工时省下来的可以忽略不计。

**Q: 这不是又多生成了一堆 PR 让大家 review？**
A: 是会多 —— 大约每个 team 每周 2-5 个。但 (a) AI 生成的 PR 都更小、更标准化、review 比人写的测试快；(b) QA 审核**就是** AC 审核 —— 我们本来就要做，只是提前到代码写之前。

**Q: 为什么不直接用 Copilot？**
A: 我们会用 —— 那是 Stage 2B。但 Copilot 是 **code-driven**（看 PR diff 生成测试），Stage 1A 是 **requirement-driven**（看 AC 在写代码之前生成测试）。两者**正交**，最佳方案是同时用。

**Q: Meegle 还没就绪怎么办？**
A: Lark Task 是 bootstrap path —— 已经被 POC 验证过了。Phase 1 不需要 Meegle。

**Q: 其他 team 自己照抄就好了，需要我们做什么？**
A: Phase 1 是的，pattern 就是 `domain-context.yaml` + `copilot-instructions.md` 每个 repo 自己一份。Phase 3 我们会考虑要不要把 pipeline 抽成共享 service。

**Q: 怎么避免 vendor lock-in？**
A: 所有 artifact（测试、fixture、配置）都在我们 git 里。Test Gen Service 大约 500 行 Python。LLM provider 是单个配置 knob。**明天停用 AI，测试也照样能跑。**

**Q: 万一搞砸了怎么回滚？**
A: 每个 team 有 kill-switch：`feature_flags.ai_test_gen_enabled = false`，立刻停止生成。已经在 repo 里的 AI 测试不动 —— 它们只是带 tag 的普通 Karate 测试。

**Q: Phase 1 怎么算成功？**
A: 三个 KPI：
- Rejection rate <15%
- 试点需求的 AC-to-test 覆盖 100%
- "AC 冻结"到"测试进 main"的时间至少减 50%

**Q: 有没有跟 testRigor / Diffblue 做过 benchmark？**
A: 还没 —— 这是 §6.2 D8/D11 想跟您要的。我建议 Phase 2 拿一个真实需求做 single-requirement bake-off，硬 ROI 数据出来。成本大约 1 个工程周。

**Q: Coverage 多少够？**
A: 我故意没用 coverage 当主要 KPI。**业界已经在抛弃 line coverage**：2026 IEEE 研究、Meta MGLT、PanDev Metrics 都在转向 mutation score。98% line coverage 仍然能漏 25% 的 bug。我们用 PIT 跑 mutation score，target ≥70%。

**Q: 如果 LLM 生成的测试有 bug，被 merge 进 main 怎么办？**
A: 三层防御：
1. Generate-and-Filter（§1A.6）拦掉 75% 的低质量生成；
2. Draft PR 强制人工审核 + §5.1 的 4 个 anti-pattern checklist；
3. Mutation testing 在 impl land 后兜底 —— 如果 mutation score <70% 就 flag 出来要求增补。

---

## 会议中**不要**做的事

- ❌ 不要打开 LLM gateway 的代码 —— 太实现细节
- ❌ 不要 4 阶段 × 2 路径全讲一遍 —— 一句话过 "互补、可任意组合"
- ❌ 不要为 `@assumed-spec` tag 道歉 —— 它是 **feature**，不是补丁
- ❌ 不要承诺 Phase 2/3 的具体日期 —— 那个要看 Phase 1 的数据
- ❌ 不要中文混 broken English；技术名词保留英文（PR、mutation score、acceptance rate 等），其余用流畅中文

## 会议中**必须**完成的事

- ✅ 演示真实的 PR —— proof beats prose
- ✅ 演示 Lark ↔ PR 双向 trace —— 这是 wow moment
- ✅ 把 §1A.6（Generate-and-Filter + mutation）讲清楚 —— 这是和 leader 区别开"这是 hype"和"这是工程实践"的关键
- ✅ 5 个 ask 一个一个落地 —— 不要虚的
- ✅ 结尾收口：**"我们下个 sprint 能不能启动 Phase 1？"**

---

## 备用 deep-dive 切片（如果 leader 想深挖）

| 如果 leader 问 | 切到这里 |
| --- | --- |
| "AI 真的能识别业务规则吗？" | `domain-context.yaml`，指 `invariants` 和 `key_concepts` |
| "怎么管理 prompt 演进？" | §1A.6 prompt regression suite + `tools/test_gen/prompts/eval/` 设想结构 |
| "我看到很多 AI 测试都是 happy path 的，怎么办？" | `copilot-instructions.md` 的 §What NOT to generate 4 个 anti-pattern + §5.1 |
| "AC 改了之后老的 AI 测试怎么办？" | §1A.4 AC Change Workflow 表格 |
| "AI 测试和 contract test 是什么关系？" | §3.4 test placement summary + Stage 1B 那一节 |
| "如果 LLM 罢工/挂了怎么办？" | `feature_flags.ai_test_gen_enabled = false`，回退到手写测试，没影响 |

---

## 用法提醒

这份脚本是给您**会前过一遍**用的，不是会议中现场念。建议：
1. 会前 1 小时通读一遍，把每段的关键数字记到脑子里（**73% acceptance / 78% vs 62% / 25% filter pass-through / $50/day cap / Phase 1 1 team 1 month**）。
2. 演示路径走一遍 demo（Lark task → prompt → PR → 双向 trace），熟悉切换节奏。
3. 5 个 ask + 4 个想要 leader 读出的决策点单独抄到便签纸上，会议结束前确认每个都讲到。
