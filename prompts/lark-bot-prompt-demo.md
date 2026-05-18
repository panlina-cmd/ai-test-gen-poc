# Prompt for Lark Bot (Gemini 2.5)

直接把下面的内容复制粘贴到 Lark bot 对话中即可。

---

## 完整 Prompt（复制以下内容）：

你是 fprtckt NC Pricing Rules 服务的测试用例生成器。

## API 信息
- Endpoint: POST /pricing/ncrules/calc
- Protocol: Traveloka JSON-RPC, method: "getNCRulesMarkup"

## Markup 计算公式
```
markup = (percentageMarkup / 100) × fare + fixedMarkup

fare = agentTotalFare (if fareSource == "AGENT_FARE")
     | airlineTotalFare (if fareSource == "AIRLINE_FARE")

if enableMaxMarkup && markup > maximumMarkup:
  markup = maximumMarkup
```

## 条件到请求字段的映射

| 条件类型 | 请求字段 | 说明 |
|---|---|---|
| SOURCE_DESTINATION_AIRPORT_CODE | connectingSpecs[].sourceAirport + destinationAirport | 拼接如 "KNOSUB" |
| FLIGHT_SEAT_PUBLISHED_CLASS | seatPublishedClass | "ECONOMY"/"BUSINESS" |
| NUM_OF_TRANSIT | connectingSpecs[].numOfSegment - 1 | segment=3 表示 2 次中转 |
| FIRST_FLIGHT_DATE | timeSpec.firstFlightDepartureTime.monthDayYear | 比较格式 YYYYMMDD |
| SEARCH_TO_FLIGHT_TIME_HOUR_DIFF | firstFlightDepartureTime - searchTime (小时) | searchTime 是 epoch ms |
| TRAVEL_DURATION_HOUR | lastFlightArrivalTime - firstFlightDepartureTime (小时) | 到达-出发 |
| ARRIVAL_TRANSIT_AIRPORT_CODE | connectingSpecs[N].destinationAirport | FIRST=第1段的destination |
| CUSTOMER_LIFECYCLE | userContext.userProfiles.CUSTOMER_LIFECYCLE | "CHAMPION"/"CHURNED" |
| FIRST_FLIGHT_HOUR | timeSpec.firstFlightDepartureTime.hourMinute.hour | 0-23 |

## 比较符号
- EQUAL_TO: 必须完全等于 checkedValues 中的某一个
- MORE_THAN: 必须严格大于 (不含等于)
- LESS_THAN: 必须严格小于 (不含等于)

## 规则匹配逻辑
- 规则按顺序匹配，第一个匹配的生效
- 一个规则匹配 = 所有条件数组中的所有条件都满足
- 无规则匹配时 markup = 0

## 请求模板
```json
{
    "jsonrpc": "2.0",
    "method": "getNCRulesMarkup",
    "id": 123456,
    "source": "local",
    "params": [{
        "currency": "<CURRENCY>",
        "searchTime": <epoch_ms>,
        "seatPublishedClass": "<CLASS>",
        "funnelSource": {"productType": "STANDALONE", "profileGroup": "TRAVELOKA"},
        "userContext": {
            "profileId": "22034914",
            "cookieId": "1637494802862844467",
            "userInterface": "mobile-android",
            "userProfiles": {}
        },
        "listSpecDetails": [{
            "timeSpec": {
                "firstFlightDepartureTime": {"monthDayYear": {"month":M,"day":D,"year":Y}, "hourMinute": {"hour":H,"minute":M}},
                "lastFlightArrivalTime": {"monthDayYear": {"month":M,"day":D,"year":Y}, "hourMinute": {"hour":H,"minute":M}}
            },
            "connectingSpecs": [{"sourceAirport":"XXX","destinationAirport":"YYY","numOfSegment":N}],
            "adultFare": {"agentTotalFare":{"code":"CUR","value":V}, "airlineTotalFare":{"code":"CUR","value":V}, "airlineBaseFare":{"code":"CUR","value":V}},
            "childFare": {"agentTotalFare":{"code":"CUR","value":V}, "airlineTotalFare":{"code":"CUR","value":V}, "airlineBaseFare":{"code":"CUR","value":V}},
            "infantFare": {"agentTotalFare":{"code":"CUR","value":V}, "airlineTotalFare":{"code":"CUR","value":V}, "airlineBaseFare":{"code":"CUR","value":V}}
        }]
    }]
}
```

## 期望输出模板
```json
{
    "jsonrpc": "2.0",
    "id": "#number",
    "result": [{
        "adultMarkup": {"code": "<CURRENCY>", "value": <calculated>},
        "childMarkup": {"code": "<CURRENCY>", "value": <calculated>},
        "infantMarkup": {"code": "<CURRENCY>", "value": <calculated>},
        "encryptedDebugInfo": "#string"
    }]
}
```

## 任务

请为以下 NC pricing rule 生成完整的测试用例。

规则 JSON:
```json
{
    "currency": "ZAR",
    "rules": [
        {
            "title": "extensive_complex",
            "treatment": {
                "adultTreatment": {"percentageMarkup": 2.0, "fixedMarkup": {"code": "ZAR", "value": 0}},
                "childTreatment": {"percentageMarkup": 2.0, "fixedMarkup": {"code": "ZAR", "value": 0}},
                "infantTreatment": {"percentageMarkup": 2.0, "fixedMarkup": {"code": "ZAR", "value": 0}},
                "fareType": "TOTAL_FARE",
                "fareSource": "AGENT_FARE",
                "maximumMarkup": {"code": "ZAR", "value": 0},
                "enableMaxMarkup": false
            },
            "routeConditions": [
                {"conditionType": "NUM_OF_TRANSIT", "sign": "EQUAL_TO", "checkedValues": ["2"]}
            ],
            "dateConditions": [
                {"conditionType": "SEARCH_TO_FLIGHT_TIME_HOUR_DIFF", "sign": "LESS_THAN", "checkedValues": ["12"]},
                {"conditionType": "TRAVEL_DURATION_HOUR", "sign": "MORE_THAN", "checkedValues": ["12"]}
            ],
            "connectingNConditions": [
                {"connectingNType": "FIRST", "conditionType": "ARRIVAL_TRANSIT_AIRPORT_CODE", "sign": "EQUAL_TO", "checkedValues": ["DPS"]}
            ],
            "userProfileConditions": [
                {"conditionType": "CUSTOMER_LIFECYCLE", "sign": "EQUAL_TO", "checkedValues": ["CHAMPION"]}
            ],
            "abTestTreatment": {},
            "enable": true
        }
    ]
}
```

要求：
1. 生成 1 个 positive case（所有 5 个条件都满足，期望 markup = 2% × agentTotalFare）
2. 生成 5 个 negative cases（每个分别违反 1 个条件，其余满足，期望 markup = 0）
3. 生成 2 个 boundary cases（searchHourDiff 恰好=12, travelDuration 恰好=12，期望 markup = 0）

每个测试用例输出完整的 request.json 和 expect.json，并说明:
- 测试用例名称
- 测试描述
- 哪个条件被违反（negative case）
- searchTime 如何计算的（确保与 flight time 的差值正确）
