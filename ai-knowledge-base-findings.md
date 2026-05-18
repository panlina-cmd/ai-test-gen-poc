# AI Knowledge Base for Test Generation — Findings & Strategy

> Date: 2025-05-18 | Author: Platform Engineering (FPR Pricing)

## 1. Problem Statement

Dev 对上线缺乏信心，因为：
- 业务逻辑复杂（744+ extensive test cases, 多种条件组合）
- E2E 测试仅 6 个 generic cases，不阻塞 pipeline
- 手动给 AI (GPT/Claude) PRD 生成测试质量不高 — AI 不理解业务

**核心洞察**: AI 需要的不是更多数据（流量录制），而是**结构化的业务知识**。

## 2. Knowledge Sources (已验证可用)

### Source 1: Lark Wiki — Architecture & Business Flow
- **FPRTCKT Architecture & Dataflow** (17,765 chars)
  - 9-step calculation pipeline (SANITIZE → BUDGET → EXP → MRIP → AUTOPILOT → CURRENCY → PARALLEL_CALC → POST_PROCESS)
  - 37 API endpoints documented
  - Parallel processing: 10 calculation modules per inventory
- **Pricing团队文档** — 业务流程、Design Docs
- **Access**: `lark-cli` with user token

### Source 2: Datadog APM — Service Topology & Real Traffic
- **12,713 spans/hour** in staging
- **Service Dependencies**:
  - Upstream (调 fprtckt): fprbook, fprcapl, fprcinv, fprpalt, fprfb, fprtool
  - Downstream (fprtckt 调): fprcpr, fprbud, fprpcdt, fprmfdt, ecicpis, exp-client
- **Endpoints observed**: `/calculate/connecting/agentfare`, `/pricing/ncrules/calc`
- **Access**: Datadog MCP (patched mcp-remote for OAuth scope bug)

### Source 3: Code + S3 Rules — Complete Rule Schema
- **NC Pricing Rules** (per currency JSON in S3):
  ```
  Rule = {
    title, enable,
    treatment: { adult/child/infantTreatment: { percentageMarkup, fixedMarkup } },
    routeConditions: [{ conditionType, sign, checkedValues }],
    dateConditions: [...],
    connectingNConditions: [{ connectingNType, conditionType, sign, checkedValues }],
    userProfileConditions: [...],
    abTestTreatment: { VARIANT: {...} },
    treatmentConfiguration: { type: "AB_TEST", abTestConfiguration: { variantNamespace } }
  }
  ```
- **Condition Types**:
  | Category | Types |
  |----------|-------|
  | Route | SOURCE_DESTINATION_AIRPORT_CODE, FLIGHT_SEAT_PUBLISHED_CLASS, NUM_OF_TRANSIT |
  | Date | FIRST_FLIGHT_DATE, SEARCH_TO_FLIGHT_TIME_HOUR_DIFF, TRAVEL_DURATION_HOUR, FIRST_FLIGHT_HOUR, SEARCH_TO_FLIGHT_DAY_DIFF |
  | Connecting | ARRIVAL_TRANSIT_AIRPORT_CODE (with connectingNType: FIRST/SECOND/THIRD) |
  | User | CUSTOMER_LIFECYCLE, CUSTOMER_SATISFACTION |
- **Signs**: EQUAL_TO, MORE_THAN, LESS_THAN
- **Fare Sources**: AGENT_FARE, AIRLINE_FARE
- **Fare Types**: TOTAL_FARE

### Source 4: Existing Test Patterns
- **API endpoint**: `POST /pricing/ncrules/calc`
- **Protocol**: Traveloka JSON-RPC (`jsonrpc: "2.0", method: "getNCRulesMarkup"`)
- **Test structure**: `request.json` + `expect.json` per test case
- **744 extensive test cases** with positive/negative pairs

## 3. Markup Calculation Logic (Derived from Rules + Tests)

```
markup = percentageMarkup% × fare + fixedMarkup

where:
  fare = agentTotalFare   (if fareSource == "AGENT_FARE")
       | airlineTotalFare (if fareSource == "AIRLINE_FARE")

if enableMaxMarkup:
  markup = min(markup, maximumMarkup)

Rule matches when ALL conditions in ALL condition arrays are satisfied:
  - ALL routeConditions must match
  - ALL dateConditions must match
  - ALL connectingNConditions must match
  - ALL userProfileConditions must match
```

## 4. Test Generation Strategy

### Input to AI:
1. **Rule JSON** — the specific rule being tested
2. **Request schema** — from existing `request.json` examples
3. **Calculation logic** — markup formula documented above
4. **Condition mapping** — how request fields map to condition types

### Condition → Request Field Mapping:
| Condition Type | Request Field |
|---|---|
| SOURCE_DESTINATION_AIRPORT_CODE | `connectingSpecs[].sourceAirport + destinationAirport` (concatenated) |
| FLIGHT_SEAT_PUBLISHED_CLASS | `seatPublishedClass` |
| FIRST_FLIGHT_DATE | `timeSpec.firstFlightDepartureTime.monthDayYear` (format: YYYYMMDD) |
| SEARCH_TO_FLIGHT_TIME_HOUR_DIFF | computed: `firstFlightDepartureTime - searchTime` in hours |
| TRAVEL_DURATION_HOUR | computed: `lastFlightArrivalTime - firstFlightDepartureTime` in hours |
| NUM_OF_TRANSIT | `connectingSpecs[].numOfSegment - 1` |
| ARRIVAL_TRANSIT_AIRPORT_CODE | `connectingSpecs[N].destinationAirport` (N = connectingNType index) |
| CUSTOMER_LIFECYCLE | `userContext.userProfiles.CUSTOMER_LIFECYCLE` |
| FIRST_FLIGHT_HOUR | `timeSpec.firstFlightDepartureTime.hourMinute.hour` |
| SEARCH_TO_FLIGHT_DAY_DIFF | computed: `firstFlightDate - searchDate` in days |

### Generation Pattern (per rule):
1. **Positive case**: construct request satisfying ALL conditions → expect calculated markup
2. **Negative cases**: for each condition, violate ONLY that one → expect 0 markup (or fallback)
3. **Boundary cases**: use exact boundary values for MORE_THAN/LESS_THAN conditions

## 5. Service Topology (from Datadog)

```
                    ┌─────────────────────────────────────────┐
   fprbook ─────┐  │              fprtckt                      │  ┌──→ fprcpr (competitor)
   fprcapl ─────┤  │  ┌──────────────────────────────────┐    │  ├──→ fprbud (budget)
   fprcinv ─────┼──┤  │ 9-Step Pipeline:                  │    │  ├──→ fprpcdt (conditions)
   fprpalt ─────┤  │  │ SANITIZE → BUDGET → EXP → MRIP → │────┼──├──→ fprmfdt (market data)
   fprfb   ─────┤  │  │ AUTOPILOT → CURRENCY → CALC →    │    │  ├──→ ecicpis (inventory)
   fprtool ─────┘  │  │ POST_PROCESS                      │    │  ├──→ exp-client (A/B test)
                    │  └──────────────────────────────────┘    │  └──→ m2m-auth
                    └─────────────────────────────────────────┘
```

## 6. Technical Setup Notes

### Datadog MCP OAuth Fix
`mcp-remote` hardcodes `scope=openid email profile` but Datadog returns `scopes_supported: []`.
**Fix**: Patch `chunk-65X3S4HB.js` line 21126 to only set scope when non-empty:
```js
if (effectiveScope) { authorizationUrl.searchParams.set("scope", effectiveScope); }
```
Patched install at: `/tmp/mcp-dd/node_modules/mcp-remote/`

### fprtckt Dual Protocol
- `/calculate/connecting` — Traveloka JSON-RPC (method: "calculateConnectingFare")
- `/calculate/connecting/agentfare` — Standard REST POST (binary Fory default, needs `Accept: application/json`)
- `/pricing/ncrules/calc` — JSON-RPC (method: "getNCRulesMarkup") ← used by extensive tests
