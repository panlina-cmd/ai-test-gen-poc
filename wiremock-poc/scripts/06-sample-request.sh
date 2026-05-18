#!/bin/bash
set -e

echo "📤 Sending sample requests to WireMock (fprtckt JSON-RPC format)..."
echo ""

# fprtckt uses Traveloka JSON-RPC protocol:
#   POST /calculate/connecting
#   Content-Type: application/json
#   Body: { "jsonrpc": "2.0", "method": "calculateConnectingFare", "id": N, "params": [...] }

echo "=== 1. Calculate Connecting Fare (JSON-RPC) ==="
curl -s -X POST http://localhost:8080/calculate/connecting \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "method": "calculateConnectingFare",
    "id": 1,
    "source": "wiremock-poc",
    "params": [
      {
        "searchSpec": {
          "currentTimeMillis": 1716000000000,
          "userInterface": "MOBILE_APPS_ANDROID",
          "searchSpecSeatPublishedClass": "ECONOMY",
          "searchSpecCurrency": "IDR",
          "numberOfSeats": { "numAdults": 1, "numChildren": 0, "numInfants": 0 },
          "ticketIntegratorType": "REGULAR",
          "locale": "id_ID",
          "cookieId": "test-cookie-id"
        },
        "processingSpec": {
          "profileFunnelSpec": {
            "groupType": "TRAVELOKA",
            "productType": "STANDALONE",
            "profileName": "DEFAULT"
          },
          "userProfile": {},
          "calculateLoyaltyPoint": false,
          "completeInventoryFromOneProvider": true,
          "sourceFunnel": "SEARCH"
        },
        "searchResultPerConnecting": [
          {
            "providerId": "GA_c",
            "highestSeatPublishedClass": "ECONOMY",
            "routes": [
              {
                "segments": [
                  {
                    "airlineId": "GA",
                    "brandId": "GA",
                    "flightCode": "GA-234",
                    "sourceAirport": "CGK",
                    "destinationAirport": "DPS",
                    "subclass": "V",
                    "farebasis": "VOWID",
                    "departDate": { "month": 6, "day": 15, "year": 2026 },
                    "arrivalDate": { "month": 6, "day": 15, "year": 2026 },
                    "departTime": { "hour": 8, "minute": 0 },
                    "arrivalTime": { "hour": 10, "minute": 30 }
                  }
                ]
              }
            ],
            "providerFare": {
              "adultFareBreakdown": {
                "baseFare": { "currency": "IDR", "amount": 800000 },
                "additionalFare": { "currency": "IDR", "amount": 50000 },
                "totalFare": { "currency": "IDR", "amount": 850000 }
              }
            }
          }
        ]
      }
    ]
  }' | python3 -m json.tool 2>/dev/null || echo "(no match / proxy response)"

echo ""
echo "=== 2. Calculate Connecting Agent Fare (REST, not JSON-RPC) ==="
curl -s -X POST http://localhost:8080/calculate/connecting/agentfare \
  -H "Content-Type: application/json" \
  -d '{
    "searchSpec": {
      "currentTimeMillis": 1716000000000,
      "userInterface": "DESKTOP_WEB",
      "searchSpecSeatPublishedClass": "ECONOMY",
      "searchSpecCurrency": "IDR",
      "numberOfSeats": { "numAdults": 1, "numChildren": 0, "numInfants": 0 },
      "ticketIntegratorType": "REGULAR",
      "tripType": "ONEWAY",
      "locale": "id_ID"
    },
    "processingSpec": {
      "profileFunnelSpec": {
        "groupType": "TRAVELOKA",
        "productType": "STANDALONE"
      },
      "calculateLoyaltyPoint": false,
      "completeInventoryFromOneProvider": false,
      "sourceFunnel": "SEARCH"
    },
    "searchResultPerConnecting": [],
    "conversionTableId": -1
  }' | python3 -m json.tool 2>/dev/null || echo "(no match / proxy response)"

echo ""
echo "=== 3. Check recorded requests ==="
curl -s http://localhost:8080/__admin/requests | python3 -c "
import json, sys
data = json.load(sys.stdin)
reqs = data.get('requests', [])
print(f'Total requests: {len(reqs)}')
for r in reqs[:10]:
    req = r.get('request', {})
    print(f'  [{req.get(\"method\")}] {req.get(\"url\")} → {r.get(\"responseDefinition\", {}).get(\"status\", \"?\")}')
"
