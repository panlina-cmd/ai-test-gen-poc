"""Service-wide knowledge layer for fprtckt.

This module provides rich context about the FULL fprtckt service architecture,
not just NC pricing rules. It loads:
  1. Architecture overview (endpoints, call chains, modules)
  2. NC pricing rules (existing rules_knowledge.py)
  3. Domain invariants from domain-context.yaml
  4. Endpoint-specific context for targeted test generation

The knowledge is injected into LLM prompts to produce high-quality,
architecturally-aware test specs.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"

# ──────────────────────────── Architecture Knowledge ──────────────────────────

# Structured endpoint registry — derived from the architecture doc
ENDPOINTS = [
    {
        "id": 1,
        "name": "联程代理票价计算 (Core Connecting Agent Fare)",
        "method": "POST",
        "path": "/calculate/connecting/agentfare",
        "category": "core_computation",
        "description": "核心主接口 — 计算联程机票的代理票价",
        "layers": [
            "PricingCalculateListConnectingAgentFareServiceClientApi (FeignClient SDK)",
            "PricingCalculateListConnectingAgentFareServiceApi (Contract)",
            "PricingCalculateListConnectingAgentFareServiceControllerImpl (Controller)",
            "PricingCalculateListConnectingAgentFareServiceImpl (Service)",
            "PricingCalculateListConnectingFareInternalServiceImpl (3222 lines, core engine)",
        ],
        "computation_steps": [
            "SANITIZE_INPUT: preprocessSearchResultConnectingRequest()",
            "BUDGET: getStringBudgetUsageWithLimitMap()",
            "EXP_LAYER: getExperimentationLayerCalcResult()",
            "MRIP_ORCHESTRATOR: multiRouteInventoryPricingMatcherOrchestrator.bulkRuleMatch()",
            "AUTOPILOT_PREFETCH: autopilotCompetitorFarePrefetchService.prefetch()",
            "CURRENCY_WARMUP: currencySdkService.warmUpConversionTableId()",
            "AUTOPILOT_SUMMARY_RANK_PREFETCH (TOP_N only)",
            "PARALLEL PROCESSING (ForkJoinPool 24 threads): ProviderFareCalc + AgentFareEvaluator + DisplayCutPrice + EstimatedNTA + PriceLayerTracking",
            "POST-PROCESSING: LogPrinter + Metrics + Cache + Assemble result",
        ],
        "internal_modules": [
            "BaselinePricingCalcComponent (基线定价)",
            "PricingRulesBasicCalcComponent (基础定价规则/NC Rules)",
            "AutopilotCalcComponent (自动驾驶定价/竞价)",
            "PriceCutModifierRuleCalcComponent (砍价修正)",
            "CalculationBaseModifierComponent (计算基数修正/佣金)",
            "LoyaltyPointBasicCalc (积分计算)",
            "AgentFareProtectorCalcComponent (代理票价保护)",
            "ChildInfantBaseFareCalcComponent (儿童/婴儿票价)",
            "FareSelector (票价选择器: 取最优解)",
        ],
        "controller_extra": "Determines mode: INVENTORY_CALCULATION or TOP_N_RECALCULATION. Fallback: if TOP_N returns null → retry as INVENTORY_CALCULATION.",
        "test_relevance": "HIGH — most tests should cover this endpoint",
    },
    {
        "id": 2,
        "name": "联程票价模拟计算 (Simulator)",
        "method": "POST",
        "path": "/calculate/connecting-simulator/agent-fare",
        "category": "core_computation",
        "description": "模拟计算接口 — 复用核心引擎但用于模拟/调试场景",
        "layers": [
            "PricingSimulatorCalculateConnectingFareApi",
            "PricingSimulatorCalculateConnectingFareControllerImpl",
            "PricingSimulatorCalculateConnectingFareService",
            "→ Reuses PricingCalculateListConnectingFareInternalService",
        ],
        "deprecated_sibling": "POST /calculate/connecting-simulator (deprecated)",
        "test_relevance": "MEDIUM — same engine, different entry point",
    },
    {
        "id": 3,
        "name": "TopN 重新计算 (Recalculate)",
        "method": "POST",
        "path": "/pricing/recalculate",
        "category": "core_computation",
        "description": "TopN重新计算 — 合并联程票价 + TOBIP + 捆绑定价",
        "layers": [
            "PricingTopNRecalculateController",
            "PricingTopNRecalculateControllerImpl",
        ],
        "computation_steps": [
            "(1) Calc Connecting Fare → 核心引擎",
            "(2) Extract Agent Fare (AF) → 提取+货币转换",
            "(3) Calc TOBIP (parallel)",
            "(4) Calc Subclass Pricing (parallel)",
            "(5) Final Merge: AF + TOBIP + Subclass",
            "(6) Return PricingTopNRecalculateResponse",
        ],
        "test_relevance": "HIGH — integration of multiple pricing dimensions",
    },
    {
        "id": 4,
        "name": "代理票价保护数据管理 (Agent Fare Protector)",
        "method": "POST/GET/DELETE",
        "path": "/agent-fare-protector/data",
        "category": "data_management",
        "description": "代理票价保护规则的CRUD管理",
        "endpoints": [
            "POST   /agent-fare-protector/data — create/update",
            "GET    /agent-fare-protector/data — query",
            "DELETE /agent-fare-protector/data — delete",
        ],
        "layers": [
            "AgentFareProtectorDataApi",
            "AgentFareProtectorDataController",
            "AgentFareProtectorDataService",
            "AgentFareProtectorCacheDataAccessor (Local Cache)",
            "AgentFareProtectorS3DataAccessor (S3)",
        ],
        "test_relevance": "MEDIUM — CRUD operations for configuration data",
    },
    {
        "id": 5,
        "name": "Autopilot 评分配置 (Scoring Configuration)",
        "method": "POST/GET/DELETE",
        "path": "/autopilot/scoring-configuration",
        "category": "data_management",
        "description": "自动驾驶定价的评分配置管理",
        "endpoints": [
            "POST   /autopilot/scoring-configuration — create/update",
            "GET    /autopilot/scoring-configuration — query",
            "DELETE /autopilot/scoring-configuration — delete",
        ],
        "layers": [
            "PricingAutopilotScoringConfigurationApi",
            "PricingAutopilotScoringConfigurationApiController",
            "PricingAutopilotScoringConfigurationDataService",
            "Cache → Redis Accessor",
        ],
        "test_relevance": "MEDIUM",
    },
    {
        "id": 6,
        "name": "计算基数修正配置 (Calculation Base Modifier)",
        "method": "POST/GET/PUT/DELETE",
        "path": "/calculation-base-modifier/configuration",
        "category": "data_management",
        "description": "计算基数修正（佣金/费用）配置管理 — 5个endpoint",
        "endpoints": [
            "POST /calculation-base-modifier/configuration",
            "GET  /calculation-base-modifier/configuration",
            "GET  /calculation-base-modifier/configuration/{id}",
            "PUT  /calculation-base-modifier/configuration/{id}",
            "DELETE /calculation-base-modifier/configuration/{id}",
        ],
        "layers": [
            "PricingCalculationBaseModifierConfigurationApi",
            "PricingCalculationBaseModifierConfigurationApiController",
            "PricingCalculationBaseModifierConfigurationService",
            "S3/Redis/Cache Accessor",
        ],
        "test_relevance": "LOW-MEDIUM — configuration CRUD",
    },
    {
        "id": 7,
        "name": "多航线库存定价 (Multi-Route Inventory Pricing)",
        "method": "POST/GET/PUT/DELETE",
        "path": "/multi-route-inventory-pricing/data",
        "category": "data_management",
        "description": "多航线库存定价数据管理 — 6个endpoint",
        "endpoints": [
            "POST /multi-route-inventory-pricing/data",
            "GET  /multi-route-inventory-pricing/data",
            "GET  /multi-route-inventory-pricing/data/{id}",
            "PUT  /multi-route-inventory-pricing/data/{id}",
            "DELETE /multi-route-inventory-pricing/data/{id}",
            "POST /multi-route-inventory-pricing/data/bulk",
        ],
        "layers": [
            "MultiRouteInventoryPricingDataApi",
            "MultiRouteInventoryPricingDataController",
            "MultiRouteInventoryPricingDataService",
            "S3/Cache Accessor",
        ],
        "test_relevance": "MEDIUM — affects MRIP matcher in core computation",
    },
    {
        "id": 8,
        "name": "条件组数据管理 (Condition Group)",
        "method": "POST/GET/DELETE",
        "path": "/condition-group/data",
        "category": "data_management",
        "description": "条件组数据管理 (3 endpoint) + 条件组使用数据 (2 endpoint)",
        "endpoints": [
            "POST /condition-group/data",
            "GET  /condition-group/data",
            "DELETE /condition-group/data",
            "POST /condition-group-usage/data",
            "GET  /condition-group-usage/data",
        ],
        "layers": [
            "ConditionGroupDataApi / ConditionGroupUsageDataApi",
            "ConditionGroupDataControllerImpl / ConditionGroupUsageDataControllerImpl",
            "ConditionGroupDataService",
            "ConditionGroupDataCachedAccessor → ConditionGroupDataS3Accessor",
        ],
        "test_relevance": "MEDIUM — shared condition matching used by multiple modules",
    },
    {
        "id": 9,
        "name": "动态排名查询 (Dynamic Ranking Query)",
        "method": "POST/GET/DELETE",
        "path": "/dynamic-ranking-query/data",
        "category": "data_management",
        "description": "动态排名查询数据管理 — 3个endpoint",
        "endpoints": [
            "POST /dynamic-ranking-query/data",
            "GET  /dynamic-ranking-query/data",
            "DELETE /dynamic-ranking-query/data",
        ],
        "layers": [
            "DynamicRankingQueryDataController",
            "DynamicRankingQueryDataControllerImpl",
            "DynamicRankingQueryDataService",
            "DynamicRankingQueryCachedAccessor → S3Accessor",
        ],
        "test_relevance": "LOW",
    },
    {
        "id": 10,
        "name": "排名注册数据管理 (Ranking Registry)",
        "method": "POST/GET/PUT/DELETE",
        "path": "/ranking-registry/data",
        "category": "data_management",
        "description": "排名注册数据管理 — 6个endpoint",
        "endpoints": [
            "POST /ranking-registry/data",
            "GET  /ranking-registry/data",
            "GET  /ranking-registry/data/{id}",
            "PUT  /ranking-registry/data/{id}",
            "DELETE /ranking-registry/data/{id}",
            "POST /ranking-registry/data/bulk",
        ],
        "layers": [
            "RankingRegistryDataController",
            "RankingRegistryDataControllerImpl",
            "RankingRegistryDataService",
            "S3/Cache Accessor",
        ],
        "test_relevance": "LOW",
    },
    {
        "id": 11,
        "name": "联程票价计算 (Connecting Fare - Legacy)",
        "method": "POST",
        "path": "/calculate/connecting",
        "category": "core_computation",
        "description": "联程票价计算（旧版入口）— 不含 agentfare 后缀",
        "layers": [
            "PricingCalculateListConnectingFareServiceApi",
            "PricingCalculateListConnectingFareServiceControllerImpl",
            "→ Reuses core internal service",
        ],
        "test_relevance": "HIGH — has wiremock seeds available",
    },
    {
        "id": 12,
        "name": "捆绑定价计算 (Bundling Pricing)",
        "method": "POST",
        "path": "/calculate/bundling",
        "category": "core_computation",
        "description": "捆绑产品定价计算 — 计算附加产品（保险、行李等）的打包价格",
        "layers": [
            "PricingCalculateBundlingApi",
            "PricingCalculateBundlingController",
            "PricingCalculateBundlingService",
        ],
        "test_relevance": "MEDIUM — has wiremock seeds available",
    },
    {
        "id": 13,
        "name": "基础库存票价计算 (Ticket Option Basic Inventory)",
        "method": "POST",
        "path": "/calculate/ticket-option-basic-inventory",
        "category": "core_computation",
        "description": "基础库存票价选项计算",
        "layers": [
            "TicketOptionBasicInventoryApi",
            "TicketOptionBasicInventoryController",
            "TicketOptionBasicInventoryService",
        ],
        "test_relevance": "MEDIUM — has wiremock seeds available",
    },
    {
        "id": 14,
        "name": "NC规则定价计算 (NC Rules Calc)",
        "method": "POST",
        "path": "/pricing/ncrules/calc",
        "category": "core_computation",
        "description": "NC (Non-Comissionable) 规则定价计算 — 独立的规则匹配计算入口",
        "layers": [
            "PricingNcRulesCalcApi",
            "PricingNcRulesCalcController",
            "PricingNcRulesCalcService",
        ],
        "test_relevance": "HIGH — has wiremock seeds available, core NC pricing logic",
    },
]

# Endpoints that have real wiremock seed data available
ENDPOINTS_WITH_SEEDS = [
    "/calculate/connecting/agentfare",
    "/calculate/connecting",
    "/calculate/bundling",
    "/calculate/ticket-option-basic-inventory",
    "/pricing/ncrules/calc",
    "/pricing/recalculate",
]

# Data storage architecture
DATA_STORAGE = {
    "s3": [
        "定价规则文档",
        "条件组数据",
        "代理票价保护规则",
        "多航线库存定价",
        "排名注册数据",
        "动态排名查询",
    ],
    "redis": [
        "评分配置",
        "汇率转换表",
        "库存计算结果缓存",
        "竞争对手票价缓存",
        "预算使用数据",
    ],
    "local_cache": "CachedAccessor pattern: Request → LocalCache → (miss) → Redis/S3",
}

# External service dependencies
EXTERNAL_DEPENDENCIES = [
    "CompetitorFareRetriever — 竞争对手票价数据",
    "CurrencySdkService — 汇率转换",
    "FlightPricingBudgetUsageService — 预算使用数据",
    "PricingExperimentationLayerCalcService — A/B 实验分组",
    "E2E Logger — 端到端日志",
]

# ──────────────────────────── Knowledge Building ──────────────────────────────


def load_architecture_knowledge() -> str:
    """Load the full architecture doc from knowledge/ directory."""
    arch_path = KNOWLEDGE_DIR / "fprtckt_architecture.md"
    if arch_path.exists():
        return arch_path.read_text()
    return ""


def get_endpoint_context(endpoint_filter: str = "") -> str:
    """Get structured endpoint context, optionally filtered."""
    if not endpoint_filter:
        # Return overview of all endpoints
        lines = ["## fprtckt Service Endpoints (14 APIs, 37+ HTTP endpoints)\n"]
        for ep in ENDPOINTS:
            seed_marker = " ⭐HAS_SEEDS" if ep["path"] in ENDPOINTS_WITH_SEEDS else ""
            lines.append(
                f"- **#{ep['id']} {ep['name']}**: `{ep['method']} {ep['path']}` "
                f"[{ep['category']}] relevance={ep.get('test_relevance', 'MEDIUM')}{seed_marker}"
            )
        return "\n".join(lines)

    # Filter by endpoint path
    needle = endpoint_filter.lower()
    matched = [
        ep for ep in ENDPOINTS
        if needle in ep["path"].lower()
        or needle in ep["name"].lower()
        or any(needle in e.lower() for e in ep.get("endpoints", []))
    ]

    if not matched:
        return get_endpoint_context("")  # fallback to full list

    lines = []
    for ep in matched:
        lines.append(f"## #{ep['id']} {ep['name']}")
        lines.append(f"**Path:** `{ep['method']} {ep['path']}`")
        lines.append(f"**Category:** {ep['category']}")
        lines.append(f"**Description:** {ep['description']}")

        if ep.get("endpoints"):
            lines.append("\n**Sub-endpoints:**")
            for sub in ep["endpoints"]:
                lines.append(f"  - `{sub}`")

        if ep.get("layers"):
            lines.append("\n**Call chain:**")
            for layer in ep["layers"]:
                lines.append(f"  → {layer}")

        if ep.get("computation_steps"):
            lines.append("\n**Computation steps:**")
            for step in ep["computation_steps"]:
                lines.append(f"  {step}")

        if ep.get("internal_modules"):
            lines.append("\n**Internal computation modules:**")
            for mod in ep["internal_modules"]:
                lines.append(f"  - {mod}")

        if ep.get("controller_extra"):
            lines.append(f"\n**Controller logic:** {ep['controller_extra']}")

        lines.append("")

    return "\n".join(lines)


def build_service_knowledge_prompt(
    *,
    endpoint_filter: str = "",
    include_architecture: bool = True,
    include_nc_rules: bool = False,
    max_chars: int = 6000,
) -> str:
    """Build a comprehensive knowledge supplement for the LLM.

    This replaces the old NC-only knowledge with full service context.
    """
    parts = []

    # 1. Service overview
    parts.append(
        "## fprtckt Service Knowledge\n\n"
        "fprtckt is a Flight Pricing Ticket Calculation service at Traveloka. "
        "It has 10 API interfaces with 37 HTTP endpoints, split into:\n"
        "- **Core computation** (3 APIs): fare calculation, simulation, TopN recalculation\n"
        "- **Data management** (7 APIs): CRUD for pricing rules, configs, condition groups\n\n"
        "Architecture: 6-layer (SDK Client → API Contract → Controller → Service → Component → Data/Integration)\n"
        "Storage: S3 (persistent) + Redis (cache) + Local Cache (Caffeine)\n"
        "Concurrency: ForkJoinPool with 24 threads for parallel per-inventory calculation\n"
    )

    # 2. Endpoint-specific context
    ep_context = get_endpoint_context(endpoint_filter)
    parts.append(ep_context)

    # 3. External dependencies
    parts.append("\n## External Service Dependencies")
    for dep in EXTERNAL_DEPENDENCIES:
        parts.append(f"- {dep}")

    # 4. Data flow patterns
    parts.append(
        "\n## Data Flow Patterns\n"
        "- **CachedAccessor pattern**: Request → Local Cache (Caffeine) → Redis → S3\n"
        "- **Currency handling**: All fares support multi-currency via CurrencySdkService\n"
        "- **Budget**: User budget checked before pricing → affects fare calculation\n"
        "- **Experimentation**: A/B test layer determines which pricing logic applies\n"
        "- **Autopilot**: Competitor fare prefetch → scoring → dynamic price adjustment\n"
    )

    # 5. Test generation hints
    parts.append(
        "\n## Test Generation Guidelines for fprtckt\n"
        "- Core computation endpoints: test with mutations on fare amounts, currency, "
        "route, pax types, subclass, dates\n"
        "- Data management endpoints: test CRUD operations, validation, concurrent access\n"
        "- Key invariants: totalFare = baseFare + tax + surcharge + serviceFee; fare > 0\n"
        "- Multi-currency: test IDR, USD, MYR, SGD, THB, VND, PHP\n"
        "- Computation modes: INVENTORY_CALCULATION vs TOP_N_RECALCULATION\n"
        "- Parallel processing: test with multiple inventories (ForkJoinPool behavior)\n"
        "- Cache layers: test cache miss scenarios (cold start)\n"
        "- Budget limits: test when budget is exceeded\n"
        "- Autopilot: test with/without competitor fare data\n"
    )

    result = "\n".join(parts)

    # Truncate if too long
    if len(result) > max_chars:
        result = result[:max_chars] + "\n...(truncated)"

    return result


def get_relevant_endpoints_for_prd(prd_text: str) -> list[dict[str, Any]]:
    """Identify which endpoints are relevant given PRD text.

    Simple keyword matching to determine which endpoints a PRD is about.
    """
    prd_lower = prd_text.lower()

    keyword_map = {
        "agentfare": [1],
        "agent fare": [1],
        "connecting fare": [1],
        "联程": [1],
        "票价计算": [1, 3],
        "simulator": [2],
        "模拟": [2],
        "recalculate": [3],
        "topn": [3],
        "top_n": [3],
        "重新计算": [3],
        "protector": [4],
        "保护": [4],
        "autopilot": [5],
        "自动驾驶": [5],
        "scoring": [5],
        "base modifier": [6],
        "基数修正": [6],
        "commission": [6],
        "佣金": [6],
        "multi-route": [7],
        "multi route": [7],
        "mrip": [7],
        "多航线": [7],
        "inventory pricing": [7],
        "condition group": [8],
        "条件组": [8],
        "dynamic ranking": [9],
        "动态排名": [9],
        "ranking registry": [10],
        "排名注册": [10],
        "nc rule": [1],
        "nc pricing": [1],
        "markup": [1],
        "discount": [1],
        "campaign": [1],
        "budget": [1],
        "预算": [1],
        "bundling": [3],
        "捆绑": [3],
    }

    matched_ids: set[int] = set()
    for keyword, ids in keyword_map.items():
        if keyword in prd_lower:
            matched_ids.update(ids)

    if not matched_ids:
        # Default to core endpoints
        matched_ids = {1, 3}

    return [ep for ep in ENDPOINTS if ep["id"] in matched_ids]
