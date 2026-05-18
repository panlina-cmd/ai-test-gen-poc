FPRTCKT  Architecture & Dataflow

一、外部可调用 Endpoint 总览
本项目共有 10 个 API 接口定义，包含 37 个外部可调用的 HTTP Endpoint，分为两大类：

完整 Endpoint 列表


注：其中还有 1 个 PricingCalculateListConnectingAgentFareServiceClientApi (SDK Client) 和 1 个 PricingCalculateListConnectingAgentFareServiceClientJsonApi 是 FeignClient，用于外部服务通过 SDK 调用 #1 端点。

二、项目整体分层架构图

┌─────────────────────────────────────────────────────────────────────────────┐
│                        外部调用方 (Other Microservices)                       │
│  引入 sdk/fpc-ticket-calc-client 依赖，注入 FeignClient 即可调用              │
└────────────────────────────────┬────────────────────────────────────────────┘
                                 │ HTTP (OpenFeign / REST)
                                 ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  Layer 1: SDK Client Layer                                                   │
│  📁 sdk/fpc-ticket-calc-client/                                              │
│  📄 PricingCalculateListConnectingAgentFareServiceClientApi.java             │
│     @FeignClient → extends PricingCalculateListConnectingAgentFareServiceApi │
│  🔧 作用: Feign 代理, 自动序列化/反序列化, 支持 kryo/fory/json 三种格式          │
├─────────────────────────────────────────────────────────────────────────────┤
│  Layer 2: API Contract Layer (接口契约层)                                     │
│  📁 sdk/fpc-ticket-calc-api/,  sdk/fpc-*-api/                               │
│  📄 PricingCalculateListConnectingAgentFareServiceApi.java 等                │
│     定义 @PostMapping/@GetMapping, Request/Response DTO                      │
│  🔧 作用: Server和Client共享的接口契约, 保证类型安全                             │
├─────────────────────────────────────────────────────────────────────────────┤
│  Layer 3: Controller Layer (请求入口层)                                       │
│  📁 fpc-ticket-calc-impl/.../controller/                                     │
│  📁 fpc-*-impl/.../controller/                                               │
│  📄 PricingCalculateListConnectingAgentFareServiceControllerImpl.java 等     │
│     @RestController implements *Api                                          │
│  🔧 作用: 接收HTTP请求, 确定计算模式, 发布性能指标, 委托Service                   │
├─────────────────────────────────────────────────────────────────────────────┤
│  Layer 4: Service Layer (业务逻辑层)                                          │
│  📁 fpc-ticket-calc-impl/.../service/                                        │
│  📄 PricingCalculateListConnectingAgentFareServiceImpl.java                  │
│  📄 PricingCalculateListConnectingFareInternalServiceImpl.java (3222行核心)   │
│  🔧 作用: 核心票价计算引擎, 多层定价规则匹配与调整                                │
├─────────────────────────────────────────────────────────────────────────────┤
│  Layer 5: Component Layer (组件层 - 内部模块 API)                              │
│  📁 fpc-*-calc-api/, fpc-*-matcher-api/                                      │
│  📄 BaselinePricingCalcComponent, FlightAutoPilotCalculationComponent 等     │
│  🔧 作用: 定义内部计算模块接口 (非HTTP), 模块间解耦                               │
├─────────────────────────────────────────────────────────────────────────────┤
│  Layer 6: Data & Integration Layer (数据与集成层)                              │
│  📁 fpc-*-data-impl/, sdk/fpc-*-data-api/                                   │
│  📄 S3Accessor, RedisAccessor, CacheAccessor, FeignClient 等               │
│  🔧 作用: S3/Redis/本地缓存 数据读写, 调用外部竞价/汇率等服务                     │
└─────────────────────────────────────────────────────────────────────────────┘

三、每个接口的详细架构与执行逻辑

接口 1：联程代理票价计算（核心主接口）
POST /calculate/connecting/agentfare
分层调用链

PricingCalculateListConnectingAgentFareServiceClientApi (FeignClient SDK)
  │
  ▼ HTTP POST (kryo/fory/json)
PricingCalculateListConnectingAgentFareServiceApi (接口契约)
  │
  ▼ implements
PricingCalculateListConnectingAgentFareServiceControllerImpl (@RestController)
  │
  ▼ delegates
PricingCalculateListConnectingAgentFareServiceImpl (@Service)
  │
  ▼ delegates (via TicketCalcInternalComponent)
PricingCalculateListConnectingFareInternalServiceImpl (3222行, 核心引擎)
执行逻辑详解 (PricingCalculateListConnectingFareInternalServiceImpl)

                 CalculateConnectingAgentFareRequest 入参
                              │
                              ▼
┌──── Step 1: SANITIZE_INPUT ─────────────────────────────────────────┐
│ preprocessSearchResultConnectingRequest()                            │
│ - 校验请求合法性 (isValidRequest)                                     │
│ - 预处理/清洗搜索结果中的联程请求                                       │
└──────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──── Step 2: BUDGET ─────────────────────────────────────────────────┐
│ getStringBudgetUsageWithLimitMap()                                    │
│ - 通过 FlightPricingBudgetUsageService 查询预算使用情况与限额            │
│ - 本地缓存 UserBudgetUsageLocalCache                                  │
└──────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──── Step 3: EXP_LAYER ─────────────────────────────────────────────┐
│ getExperimentationLayerCalcResult()                                   │
│ - 通过 PricingExperimentationLayerCalcService 计算实验层结果            │
│ - 确定当前请求落入哪个 A/B 实验分组                                     │
└──────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──── Step 4: MRIP_ORCHESTRATOR ──────────────────────────────────────┐
│ multiRouteInventoryPricingMatcherOrchestrator.bulkRuleMatch()        │
│ - 多航线库存定价规则批量匹配                                            │
│ - 根据路线/日期/其他条件匹配定价规则                                     │
└──────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──── Step 5: AUTOPILOT_PREFETCH ─────────────────────────────────────┐
│ autopilotCompetitorFarePrefetchService.prefetch()                    │
│ - 预拉取竞争对手票价数据 (从 CompetitorFareRetriever 外部服务)          │
│ - 用于后续 Autopilot 自动定价调整                                      │
└──────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──── Step 6: CURRENCY_WARMUP ────────────────────────────────────────┐
│ currencySdkService.warmUpConversionTableId()                         │
│ - 预热汇率转换表，确保后续计算使用正确的汇率                              │
└──────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──── Step 7: AUTOPILOT_SUMMARY_RANK_PREFETCH ────────────────────────┐
│ autopilotCompetitorFareRankSummaryPrefetchService.prefetch()         │
│ - (仅 TOP_N_RECALCULATION 模式) 预拉取竞争对手排名摘要                  │
└──────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──── Step 8: PARALLEL PROCESSING (ForkJoinPool, 24线程) ─────────────┐
│ 对每个联程 inventory 并行处理:                                          │
│                                                                      │
│   8a. ProviderFareCalcService → 计算航空公司基础票价                    │
│       (含机场税调整、基础票价调整)                                       │
│                                                                      │
│   8b. AgentFareEvaluatorService → 计算代理票价                         │
│       ┌───────────────────────────────────────────────┐              │
│       │ ├─ BaselinePricingCalcService (基线定价计算)     │              │
│       │ │  ├─ 规则匹配 (日期/路线/库存/其他条件)          │              │
│       │ │  ├─ 调整金额计算 (Tier → Formula → CV)        │              │
│       │ │  └─ 预算解析                                  │              │
│       │ ├─ PricingRulesBasicCalcService (基础定价规则)    │              │
│       │ │  ├─ 规则匹配 (同上多维条件)                     │              │
│       │ │  ├─ 调整金额计算                               │              │
│       │ │  └─ 预算解析                                   │              │
│       │ ├─ AutopilotCalcService (自动驾驶定价)            │              │
│       │ │  ├─ 条件检查 (路线/日期/库存/爬虫/TopN)         │              │
│       │ │  ├─ 竞价调整计算                               │              │
│       │ │  └─ 库存评分 & 策略选择                         │              │
│       │ ├─ PriceCutModifierCalculation (砍价修正)         │              │
│       │ │  ├─ 条件匹配 & 规则计算                         │              │
│       │ │  └─ 价格修正                                   │              │
│       │ ├─ CalculationBaseModifier (计算基数修正)          │              │
│       │ │  ├─ CommissionIncentiveIssuanceFee (佣金计算)   │              │
│       │ │  └─ 财务数据组件                                │              │
│       │ ├─ LoyaltyPointBasicCalc (忠诚度积分计算)          │              │
│       │ ├─ AgentFareProtectorCalc (代理票价保护)           │              │
│       │ ├─ ChildInfantBaseFareCalc (儿童/婴儿票价计算)     │              │
│       │ └─ FareSelector (票价选择器: 取最优解)             │              │
│       └───────────────────────────────────────────────┘              │
│                                                                      │
│   8c. DisplayCutPriceAdjuster → 展示价格砍价                          │
│   8d. EstimatedNtaCalculation → 预估NTA计算                          │
│   8e. PriceLayerTracking → 定价层追踪数据                             │
└──────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──── Step 9: POST-PROCESSING ────────────────────────────────────────┐
│ - LogPrinter (日志打印)                                               │
│ - InventoryCalcResultMetrics (库存计算结果指标发布)                      │
│ - OneInventoryCalculationCache (计算结果缓存至Redis)                    │
│ - 组装最终返回结果                                                     │
└──────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
            List<CalculateConnectingAgentFareResult> 返回
Controller 层额外逻辑

PricingCalculateListConnectingAgentFareServiceControllerImpl:
  1. 确定计算模式: INVENTORY_CALCULATION or TOP_N_RECALCULATION
     - 检查请求中 rankingInventoryMap 是否为空
  2. 调用 Service 执行计算
  3. 若 TOP_N 模式结果含 null → 降级为 INVENTORY_CALCULATION 重新计算
  4. 发布延迟指标 (latencyMetricsPublisher)
  5. 发送 E2E Logger 指标


接口 2：联程票价模拟计算
POST /calculate/connecting-simulator (已废弃 @Deprecated) POST /calculate/connecting-simulator/agent-fare
分层调用链

PricingSimulatorCalculateConnectingFareApi (接口契约)
  │
  ▼ implements
PricingSimulatorCalculateConnectingFareControllerImpl (@RestController)
  │
  ▼ delegates
PricingSimulatorCalculateConnectingFareService
  │
  ▼ 内部调用
PricingCalculateListConnectingFareInternalService (复用核心计算引擎)
执行逻辑


接口 3：TopN 重新计算
POST /pricing/recalculate
分层调用链

PricingTopNRecalculateController (接口契约)
  │
  ▼ implements
PricingTopNRecalculateControllerImpl (@RestController)
  │
  ├──▶ PricingCalculateListConnectingFareInternalService (联程票价计算)
  ├──▶ TicketOptionBasicInventoryPricingCalcService (TOBIP 计算)
  └──▶ BundlingPricingCalcService (捆绑定价计算)
执行逻辑（含流程图注释来自源码）

(1) Calc Connecting Fare          ← 调用核心引擎计算联程票价
      │
      ▼
(2) Extract Agent Fare (AF)       ← 提取代理票价，转换货币
      │
      ├───────────────────┐
      │                   │
      ▼                   ▼
(3) Calc TOBIP           (4) Calc Subclass Pricing
      │                   │         ← TOBIP(票务选项基础库存定价)
      ├─────────v─────────┘         ← 捆绑子类定价
      │ (Waits for 3 & 4)
      ▼
(5) Final Merge (AF + TOBIP + Subclass)  ← 合并三个维度的结果
      │
      ▼
(6) Return PricingTopNRecalculateResponse

接口 4：代理票价保护数据管理
AgentFareProtectorDataApi — 3 个 Endpoint
分层调用链

AgentFareProtectorDataApi (接口契约)
  │
  ▼ implements
AgentFareProtectorDataController (@RestController)
  │
  ▼ delegates (via AgentFareProtectorDataComponent)
AgentFareProtectorDataService
  │
  ▼
AgentFareProtectorCacheDataAccessor (本地缓存)
AgentFareProtectorS3DataAccessor (S3 持久化)
执行逻辑


接口 5：Autopilot 评分配置管理
PricingAutopilotScoringConfigurationApi — 3 个 Endpoint
分层调用链

PricingAutopilotScoringConfigurationApi (接口契约)
  │
  ▼ implements
PricingAutopilotScoringConfigurationApiController (@RestController)
  │
  ▼ delegates
PricingAutopilotScoringConfigurationDataService (→ Impl)
  │
  ▼
PricingAutopilotScoringConfigurationDataCacheAccessor (本地缓存)
PricingAutopilotScoringConfigurationDataRedisAccessor (Redis)
执行逻辑


接口 6：计算基数修正配置管理
PricingCalculationBaseModifierConfigurationApi — 5 个 Endpoint
分层调用链

PricingCalculationBaseModifierConfigurationApi (接口契约)
  │
  ▼ implements
PricingCalculationBaseModifierConfigurationApiController (@RestController)
  │
  ▼ delegates
PricingCalculationBaseModifierConfigurationService
  │
  ▼
S3/Redis/Cache Accessor
执行逻辑


接口 7：多航线库存定价数据管理
MultiRouteInventoryPricingDataApi — 6 个 Endpoint
分层调用链

MultiRouteInventoryPricingDataApi (接口契约)
  │
  ▼ implements
MultiRouteInventoryPricingDataController (@RestController)
  │
  ▼ delegates (via MultiRouteInventoryPricingDataComponent)
MultiRouteInventoryPricingDataService
  │
  ▼
S3/Cache Accessor
执行逻辑


接口 8：条件组数据管理
ConditionGroupDataApi — 3 个 Endpoint ConditionGroupUsageDataApi — 2 个 Endpoint
分层调用链

ConditionGroupDataApi / ConditionGroupUsageDataApi (接口契约)
  │
  ▼ implements
ConditionGroupDataControllerImpl / ConditionGroupUsageDataControllerImpl (@RestController)
  │
  ▼ delegates (via ConditionGroupDataComponent)
ConditionGroupDataService / ConditionGroupUsageDataService
  │
  ▼
ConditionGroupDataCachedAccessor (缓存) → ConditionGroupDataS3Accessor (S3)
执行逻辑


接口 9：动态排名查询数据管理
DynamicRankingQueryDataController — 3 个 Endpoint
分层调用链

DynamicRankingQueryDataController (接口契约)
  │
  ▼ implements
DynamicRankingQueryDataControllerImpl (@RestController)
  │
  ▼ delegates (via DynamicRankingQueryDataComponent)
DynamicRankingQueryDataService
  │
  ▼
DynamicRankingQueryCachedAccessor → DynamicRankingQueryS3Accessor
执行逻辑


接口 10：排名注册数据管理
RankingRegistryDataController — 6 个 Endpoint
分层调用链

RankingRegistryDataController (接口契约)
  │
  ▼ implements
RankingRegistryDataControllerImpl (@RestController)
  │
  ▼ delegates (via RankingRegistryComponent)
RankingRegistryDataService
  │
  ▼
S3/Cache Accessor
执行逻辑


四、核心计算引擎内部模块依赖关系
以下展示核心票价计算 (calculateConnectingAgentFare) 内部各计算模块的依赖关系：

┌────────────────────────────────────────────────────────────────────────┐
│            PricingCalculateListConnectingFareInternalService            │
│                         (核心计算编排器)                                  │
└─────────┬──────────┬──────────┬──────────┬──────────┬─────────────────┘
          │          │          │          │          │
          ▼          ▼          ▼          ▼          ▼
 ┌────────────┐ ┌────────┐ ┌────────┐ ┌────────┐ ┌────────────────┐
 │ProviderFare│ │Currency│ │ Budget │ │ ExpLay │ │  MRIP Matcher  │
 │ CalcService│ │SdkServ │ │UsageSrv│ │CalcSrv │ │  Orchestrator  │
 └─────┬──────┘ └────────┘ └────────┘ └────────┘ └────────────────┘
       │
       ▼
 ┌─────────────────────────────────────────────────────────────────────┐
 │               AgentFareEvaluatorService (票价评估器)                  │
 │  内部调用以下计算组件 (每个都是独立模块):                                 │
 ├─────────────────────────────────────────────────────────────────────┤
 │                                                                     │
 │  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐  │
 │  │ BaselinePricing   │  │ PricingRulesBasic│  │ AutopilotCalc    │  │
 │  │ CalcComponent     │  │ CalcComponent    │  │ Component        │  │
 │  │ (基线定价)         │  │ (基础定价规则)    │  │ (自动驾驶定价)    │  │
 │  └──────────────────┘  └──────────────────┘  └──────────────────┘  │
 │                                                                     │
 │  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐  │
 │  │ PriceCutModifier  │  │ CalcBaseMod      │  │ LoyaltyPoint     │  │
 │  │ RuleCalcComponent │  │ Component        │  │ BasicCalc        │  │
 │  │ (砍价修正)         │  │ (计算基数修正)    │  │ (积分计算)        │  │
 │  └──────────────────┘  └──────────────────┘  └──────────────────┘  │
 │                                                                     │
 │  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐  │
 │  │ AgentFareProtect  │  │ ChildInfantBase  │  │ FareSelector     │  │
 │  │ CalcComponent     │  │ FareCalcComp     │  │ (票价选择器)      │  │
 │  │ (代理票价保护)     │  │ (儿童/婴儿票价)  │  │ (取最优结果)      │  │
 │  └──────────────────┘  └──────────────────┘  └──────────────────┘  │
 │                                                                     │
 └─────────────────────────────────────────────────────────────────────┘

五、数据存储层架构

┌─────────────────────────┐   ┌─────────────────────────┐
│    AWS S3               │   │    Redis                │
│  (持久化存储)             │   │  (缓存/快速读取)          │
│                         │   │                         │
│  - 定价规则文档           │   │  - 评分配置              │
│  - 条件组数据             │   │  - 汇率转换表            │
│  - 代理票价保护规则        │   │  - 库存计算结果缓存       │
│  - 多航线库存定价          │   │  - 竞争对手票价缓存       │
│  - 排名注册数据           │   │  - 预算使用数据           │
│  - 动态排名查询           │   │                         │
└────────────┬────────────┘   └────────────┬────────────┘
             │                             │
             ▼                             ▼
    ┌──────────────────────────────────────────────┐
    │          Local Cache (Caffeine/Spring)        │
    │          本地内存缓存 (毫秒级访问)               │
    │                                              │
    │  CachedAccessor 模式:                         │
    │  请求 → LocalCache → (miss) → Redis/S3       │
    └──────────────────────────────────────────────┘

六、外部服务依赖


七、总结：模块与文件位置对照表


