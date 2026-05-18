# AI Test Generation — Context Injection Architecture

## How the Bot Uses the Knowledge Base

### Option A: Prompt Context Injection (当前 POC 方式)

将所有上下文拼接成一个 structured prompt 给 LLM：

```
┌─────────────────────────────────────────────────┐
│                  SYSTEM PROMPT                    │
│                                                  │
│  1. Role: You are a test case generator for      │
│     fprtckt NC pricing rules                     │
│                                                  │
│  2. Rule Schema (from findings.md §3)            │
│     - Markup formula                             │
│     - Condition→Field mapping table              │
│                                                  │
│  3. Request Template (from existing test)        │
│     - Full JSON-RPC structure                    │
│     - All required fields                        │
│                                                  │
│  4. Output Format                                │
│     - request.json + expect.json                 │
│     - Karate assertion patterns (#number, etc)   │
│                                                  │
├─────────────────────────────────────────────────┤
│                  USER PROMPT                      │
│                                                  │
│  Generate tests for this rule:                   │
│  {rule JSON from S3}                             │
│                                                  │
│  Requirements:                                   │
│  - 1 positive case (all conditions met)          │
│  - N negative cases (one condition violated each)│
│  - Boundary cases for numeric conditions         │
└─────────────────────────────────────────────────┘
```

### Option B: RAG + Tool Use (生产方案)

Bot 按需查询，适合规则经常变化的场景：

```
┌─────────────┐     ┌──────────────────┐     ┌─────────────┐
│   Trigger   │────▶│  AI Agent (LLM)  │────▶│  Output     │
│             │     │                  │     │             │
│ • PR merged │     │  Tools:          │     │ • test cases│
│ • Rule added│     │  • read_s3_rule  │     │ • PR to     │
│ • Manual    │     │  • query_datadog │     │   service-  │
│             │     │  • search_lark   │     │   test repo │
└─────────────┘     │  • get_template  │     └─────────────┘
                    │  • calc_markup   │
                    └──────────────────┘
```

**Tool definitions:**

| Tool | Source | Purpose |
|------|--------|---------|
| `read_s3_rule(currency)` | S3/localstack | 获取指定货币的完整 rule JSON |
| `get_request_template()` | service-test repo | 获取 request.json 模板 |
| `calc_expected_markup(rule, fare)` | 计算逻辑 | 验证 expected value 正确性 |
| `query_datadog_trace(service, endpoint)` | Datadog MCP | 获取真实请求样本 |
| `search_lark_doc(keyword)` | Lark Wiki | 查业务规则文档 |

### Option C: Copilot Extension / Custom Agent (推荐)

在开发者 IDE 中集成，利用 code context：

```
Developer writes code change (e.g., new condition type)
       │
       ▼
Copilot Agent detects change in rule-related code
       │
       ▼
Agent reads:
  • Changed files (code diff)
  • Related S3 rule files
  • Existing test patterns in service-test/
  • Knowledge base (findings.md)
       │
       ▼
Agent generates test cases matching the change
       │
       ▼
Developer reviews & commits
```

## Knowledge Base File Structure (建议)

```
ai-test-gen-poc/
├── knowledge-base/
│   ├── schema/
│   │   ├── request-template.json      ← 标准请求模板
│   │   ├── expect-template.json       ← 标准期望模板
│   │   └── condition-field-mapping.json ← 条件到字段的映射
│   ├── rules/
│   │   ├── ZAR.json                   ← 从 S3 同步
│   │   ├── MOP.json
│   │   └── ...
│   ├── docs/
│   │   ├── calculation-logic.md       ← Markup 计算公式
│   │   ├── architecture.md            ← 9步流水线
│   │   └── service-topology.md        ← 服务依赖
│   └── examples/
│       ├── positive-simple.json       ← 参考测试用例
│       ├── negative-simple.json
│       └── boundary-complex.json
├── generated-tests/                    ← AI 生成的测试
│   ├── markupNCMOPFixedMarkupPositive/
│   ├── markupNCMOPFixedMarkupNegative/
│   └── ...
├── prompts/
│   ├── system-prompt.md               ← 给 LLM 的系统提示
│   └── generation-prompt-template.md  ← 用户提示模板
└── ai-knowledge-base-findings.md       ← 今天的发现文档
```

## 实际使用示例

### 给定 MOP.json 规则，AI 的推理过程：

```
1. 读取规则:
   - currency: MOP
   - rule "extensive_api": no conditions (matches everything)
   - treatment: fixed markup only (adult +20000, child +10000, infant +5000)
   - fareSource: AGENT_FARE, enableMaxMarkup: false

2. 生成 Positive Case:
   - 任意请求 with currency=MOP → should get fixed markup
   - Expected: adult=20000, child=10000, infant=5000

3. 生成 Negative Case:
   - 用不同的 currency (e.g., AED) → no MOP rule matches
   - Expected: all markups = 0

4. 无 Boundary Case (没有 MORE_THAN/LESS_THAN 条件)
```

### 给定 ZAR extensive_complex 规则，AI 的推理过程：

```
1. 读取规则:
   - 5 conditions must ALL match:
     a. NUM_OF_TRANSIT EQUAL_TO 2 → numOfSegment must be 3
     b. SEARCH_TO_FLIGHT_TIME_HOUR_DIFF LESS_THAN 12
     c. TRAVEL_DURATION_HOUR MORE_THAN 12
     d. ARRIVAL_TRANSIT_AIRPORT_CODE (FIRST) EQUAL_TO DPS
     e. CUSTOMER_LIFECYCLE EQUAL_TO CHAMPION

2. Positive: construct request satisfying all 5
3. Negative × 5: violate each one individually
4. Boundary × 2:
   - searchHourDiff = exactly 12 → should NOT match (LESS_THAN is strict)
   - travelDuration = exactly 12 → should NOT match (MORE_THAN is strict)
```
