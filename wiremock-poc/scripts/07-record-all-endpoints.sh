#!/bin/bash
set -e

# =============================================================================
# Record all 6 fprtckt endpoints from staging
# Usage: ./07-record-all-endpoints.sh
# Prerequisites: VPN connected, staging accessible
# =============================================================================

STAGING_HOST="fprtckt.fpr.stg-tvlk.cloud"
STAGING_IP="10.247.45.119"
OUTPUT_DIR="$(dirname "$0")/../recordings/seeds"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)

mkdir -p "$OUTPUT_DIR"

echo "=============================================="
echo "  fprtckt Full Endpoint Recording"
echo "  Target: $STAGING_HOST"
echo "  Output: $OUTPUT_DIR"
echo "=============================================="
echo ""

# Helper function
call_endpoint() {
    local name="$1"
    local path="$2"
    local payload="$3"
    local output_file="$OUTPUT_DIR/${name}_${TIMESTAMP}.json"

    echo "▶ [$name] POST $path"
    
    HTTP_CODE=$(curl -sk --resolve "${STAGING_HOST}:443:${STAGING_IP}" \
        -X POST "https://${STAGING_HOST}${path}" \
        -H "Content-Type: application/json" \
        -H "Accept: application/json" \
        -d "$payload" \
        -o "$output_file" \
        -w "%{http_code}" \
        --max-time 30)

    if [ "$HTTP_CODE" -eq 200 ]; then
        SIZE=$(wc -c < "$output_file" | tr -d ' ')
        echo "  ✅ HTTP $HTTP_CODE — ${SIZE} bytes → $output_file"
    else
        echo "  ❌ HTTP $HTTP_CODE"
        cat "$output_file" 2>/dev/null | head -3
    fi
    echo ""
}

# -----------------------------------------------------------------------------
# 1. POST /calculate/connecting (JSON-RPC)
# -----------------------------------------------------------------------------
call_endpoint "connecting" "/calculate/connecting" '{
  "jsonrpc": "2.0",
  "method": "calculateConnectingFare",
  "id": 123456,
  "source": "local",
  "params": [{
    "searchSpec": {
      "currentTimeMillis": 1756355311000,
      "userInterface": "MOBILE_APPS_ANDROID",
      "searchSpecSeatPublishedClass": "ECONOMY",
      "searchSpecCurrency": "SGD",
      "tripType": "ROUNDTRIP",
      "numberOfSeats": {"numAdults": 1, "numChildren": 0, "numInfants": 0},
      "ticketIntegratorType": "REGULAR",
      "locale": "en_ID",
      "cookieId": "1659409388377484910"
    },
    "processingSpec": {
      "profileFunnelSpec": {"groupType": "TRAVELOKA", "productType": "STANDALONE", "profileName": "DEFAULT"},
      "userprofile": {"CUSTOMER_LIFECYCLE": "CHAMPION", "CUSTOMER_SATISFACTION": "HIGH"},
      "calculateLoyaltyPoint": true,
      "calculateMobileAppDeal": false,
      "completeInventoryFromOneprovider": true,
      "sourceFunnel": "SEARCH"
    },
    "searchResultPerConnecting": [{
      "fulfillmentId": "",
      "providerId": "SQicingTest_GA_c",
      "highestSeatPublishedClass": "ECONOMY",
      "ticketOptionsSpec": {"ticketOptionsType": "NONE", "ticketOptionsName": "ECONOMY"},
      "routes": [
        {"segments": [{"airlineId": "SQ", "brandId": "SQ", "flightCode": "SQ-12", "sourceAirport": "SIN", "destinationAirport": "LAX", "subclass": "Y", "farebasis": "TYO3X76", "departDate": {"month": 12, "day": 25, "year": 2025}, "arrivalDate": {"month": 12, "day": 25, "year": 2025}, "departTime": {"hour": 13, "minute": 50}, "arrivalTime": {"hour": 15, "minute": 0}}]},
        {"segments": [{"airlineId": "SQ", "brandId": "SQ", "flightCode": "SQ-37", "sourceAirport": "LAX", "destinationAirport": "SIN", "subclass": "Y", "farebasis": "TYO3X76", "departDate": {"month": 1, "day": 1, "year": 2026}, "arrivalDate": {"month": 1, "day": 1, "year": 2026}, "departTime": {"hour": 13, "minute": 50}, "arrivalTime": {"hour": 15, "minute": 0}}]}
      ],
      "providerFare": {
        "adultFareBreakdown": {"baseFare": {"currency": "SGD", "amount": 90000}, "additionalFare": {"currency": "SGD", "amount": 0}, "totalFare": {"currency": "SGD", "amount": 90000}}
      }
    }]
  }]
}'

# -----------------------------------------------------------------------------
# 2. POST /calculate/connecting/agentfare (REST)
# -----------------------------------------------------------------------------
call_endpoint "agentfare" "/calculate/connecting/agentfare" '{
  "searchSpec": {
    "currentTimeMillis": 1710471600000,
    "userInterface": "MOBILE_APPS_ANDROID",
    "searchSpecSeatPublishedClass": "ECONOMY",
    "searchSpecCurrency": "EGP",
    "numberOfSeats": {"numAdults": 3, "numChildren": 0, "numInfants": 0},
    "ticketIntegratorType": "REGULAR",
    "locale": "en_ID",
    "cookieId": "1659409388377484910"
  },
  "agentFareCalculationMode": "INVENTORY_CALCULATION",
  "processingSpec": {
    "profileFunnelSpec": {"groupType": "CORPORATE", "productType": "BUNDLE", "profileName": "PERTAMINA"},
    "userProfile": {"CUSTOMER_LIFECYCLE": "CHAMPION", "CUSTOMER_SATISFACTION": "HIGH"},
    "calculateLoyaltyPoint": false,
    "completeInventoryFromOneProvider": true,
    "sourceFunnel": "SEARCH"
  },
  "searchResultPerConnecting": [
    {
      "providerId": "EK_c",
      "highestSeatPublishedClass": "ECONOMY",
      "ticketOptionsSpec": {"ticketOptionsType": "NONE", "ticketOptionsName": "ECONOMY"},
      "routes": [{"segments": [{"airlineId": "EK", "brandId": "EK", "flightCode": "EK-888", "sourceAirport": "CGK", "destinationAirport": "CDG", "subclass": "Z", "farebasis": "TYO3X76", "departDate": {"month": 3, "day": 18, "year": 2024}, "arrivalDate": {"month": 3, "day": 19, "year": 2024}, "departTime": {"hour": 23, "minute": 0}, "arrivalTime": {"hour": 3, "minute": 40}}]}],
      "fare": {"adult": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 1000000}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 1000000}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "child": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 0}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 0}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "infant": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 0}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 0}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "adultNextSubclass": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 1000000}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 1000000}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "adultHighestSubclass": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 1000000}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 1000000}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "childNextSubclass": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 0}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 0}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}}
    },
    {
      "providerId": "EK_c",
      "highestSeatPublishedClass": "ECONOMY",
      "ticketOptionsSpec": {"ticketOptionsType": "NONE", "ticketOptionsName": "ECONOMY"},
      "routes": [{"segments": [{"airlineId": "EK", "brandId": "EK", "flightCode": "EK-777", "sourceAirport": "CGK", "destinationAirport": "CDG", "subclass": "Z", "farebasis": "TYO3X76", "departDate": {"month": 3, "day": 18, "year": 2024}, "arrivalDate": {"month": 3, "day": 19, "year": 2024}, "departTime": {"hour": 23, "minute": 0}, "arrivalTime": {"hour": 3, "minute": 40}}]}],
      "fare": {"adult": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 500000}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 500000}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "child": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 0}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 0}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "infant": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 0}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 0}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "adultNextSubclass": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 500000}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 500000}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "adultHighestSubclass": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 500000}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 500000}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "childNextSubclass": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 0}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 0}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}}
    },
    {
      "providerId": "EK_c",
      "highestSeatPublishedClass": "ECONOMY",
      "ticketOptionsSpec": {"ticketOptionsType": "NONE", "ticketOptionsName": "ECONOMY"},
      "routes": [{"segments": [{"airlineId": "EK", "brandId": "EK", "flightCode": "EK-666", "sourceAirport": "CGK", "destinationAirport": "CDG", "subclass": "Z", "farebasis": "TYO3X76", "departDate": {"month": 3, "day": 18, "year": 2024}, "arrivalDate": {"month": 3, "day": 19, "year": 2024}, "departTime": {"hour": 23, "minute": 0}, "arrivalTime": {"hour": 3, "minute": 40}}]}],
      "fare": {"adult": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 750000}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 750000}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "child": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 0}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 0}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "infant": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 0}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 0}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "adultNextSubclass": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 750000}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 750000}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "adultHighestSubclass": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 750000}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 750000}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}, "childNextSubclass": {"airlineFareBreakdown": {"baseFare": {"currency": "EGP", "amount": 0}, "additionalFare": {"currency": "EGP", "amount": 0}, "totalFare": {"currency": "EGP", "amount": 0}}, "costRevenueBreakdown": {"commission": {"currency": "EGP", "amount": 0}, "basicIncentive": {"currency": "EGP", "amount": 0}, "issuanceFee": {"currency": "EGP", "amount": 0}, "achievedTieredIncentive": [], "projectedTieredIncentive": []}}}
    }
  ]
}'

# -----------------------------------------------------------------------------
# 3. POST /pricing/ncrules/calc (JSON-RPC)
# -----------------------------------------------------------------------------
call_endpoint "ncrules" "/pricing/ncrules/calc" '{
  "jsonrpc": "2.0",
  "method": "getNCRulesMarkup",
  "id": 123456,
  "source": "local",
  "params": [{
    "currency": "IDR",
    "searchTime": 1615792930905,
    "firstFlightDate": {"month": 4, "day": 15, "year": 2021},
    "sourceAirport": "CGK",
    "destinationAirport": "DPS",
    "funnelSource": {"productType": "STANDALONE", "profileGroup": "TRAVELOKA"},
    "listSpecDetails": [{
      "agentFare": {
        "adultBaseFare": {"code": "IDR", "value": 786687},
        "childBaseFare": {"code": "IDR", "value": 0},
        "infantBaseFare": {"code": "IDR", "value": 0},
        "adultTotalFare": {"code": "IDR", "value": 786687},
        "childTotalFare": {"code": "IDR", "value": 0},
        "infantTotalFare": {"code": "IDR", "value": 0}
      },
      "airlineFare": {
        "adultBaseFare": {"code": "IDR", "value": 568988},
        "childBaseFare": {"code": "IDR", "value": 0},
        "infantBaseFare": {"code": "IDR", "value": 0},
        "adultTotalFare": {"code": "IDR", "value": 786687},
        "childTotalFare": {"code": "IDR", "value": 0},
        "infantTotalFare": {"code": "IDR", "value": 0}
      }
    }],
    "seatPublishedClass": "ECONOMY",
    "userContext": {
      "profileId": "22032575",
      "cookieId": "1659486012939725713",
      "locale": "id_ID",
      "userInterface": "mobile"
    }
  }]
}'

# -----------------------------------------------------------------------------
# 4. POST /pricing/recalculate (REST)
# -----------------------------------------------------------------------------
call_endpoint "recalculate" "/pricing/recalculate" '{
  "userSpec": {
    "currentTimeMillis": 1698364800000,
    "userInterface": "DESKTOP_WEB",
    "searchSpecSeatPublishedClass": "ECONOMY",
    "searchSpecCurrency": "IDR",
    "numberOfSeats": {"numAdults": 1, "numChildren": 0, "numInfants": 0},
    "ticketType": "REGULAR",
    "tripType": "ONEWAY",
    "searchSpecRoutesTotal": 1,
    "locale": "en_ID",
    "cookieId": "cookie-123456",
    "profileId": "profile-123456",
    "deviceId": "device-123456",
    "appVersion": "1.0.0",
    "userLocation": "CGK",
    "searchId": "search-123456",
    "sessionId": "session-123456",
    "searchCount": 1
  },
  "processingSpec": {
    "profileFunnelSpec": {"groupType": "TRAVELOKA", "productType": "STANDALONE", "profileName": null},
    "calculateLoyaltyPoint": true,
    "completeInventoryFromOneProvider": false,
    "userProfile": {"profileKey1": "profileValue1", "profileKey2": "profileValue2"},
    "sourceFunnel": "SEARCH",
    "bookingId": null,
    "userLoginState": "LOGGED_IN"
  },
  "searchResultPerConnecting": [{
    "providerId": "PROVIDER_001",
    "routes": [{
      "segments": [{
        "airlineId": "GA",
        "brandId": "GARUDA_ECONOMY",
        "flightCode": "GA100",
        "sourceAirport": "CGK",
        "destinationAirport": "DPS",
        "subclass": "Y",
        "farebasis": "YBASIS",
        "departDate": {"month": 11, "day": 15, "year": 2026},
        "departTime": {"hour": 8, "minute": 30},
        "arrivalDate": {"month": 11, "day": 15, "year": 2026},
        "arrivalTime": {"hour": 11, "minute": 45},
        "operatingAirlineCode": "GA",
        "baggagePolicy": {"quantity": 2, "weight": 20}
      }],
      "refundReschedulePolicy": {
        "refundPolicy": {"availability": "AVAILABLE", "adultFee": {"currency": "IDR", "amount": 250000}},
        "reschedulePolicy": {"availability": "AVAILABLE", "adultFee": {"currency": "IDR", "amount": 150000}}
      },
      "inventoryCode": {"providerFareType": "REGULAR_FARE", "accountCode": "", "tourCode": ""},
      "airlineFareBreakdownPerRoute": {
        "adultAirlineFareBreakdown": {"baseFare": {"currency": "IDR", "amount": 800000}, "additionalFare": {"currency": "IDR", "amount": 200000}, "totalFare": {"currency": "IDR", "amount": 1000000}},
        "childAirlineFareBreakdown": null,
        "infantAirlineFareBreakdown": null
      }
    }],
    "providerFare": {
      "adultFareBreakdown": {"totalFare": {"currency": "IDR", "amount": 1000000}, "baseFare": {"currency": "IDR", "amount": 800000}, "additionalFare": {"currency": "IDR", "amount": 200000}},
      "childFareBreakdown": null,
      "infantFareBreakdown": null
    },
    "highestSeatPublishedClass": "ECONOMY",
    "ticketOptionsSpec": {"ticketOptionsType": "BASIC", "ticketOptionsName": "ECONOMY"},
    "fulfillmentId": "FULFILLMENT_123",
    "bundleIdsSubclass": ["BUNDLE_001", "BUNDLE_002"],
    "ticketBasicInventoryBundleId": ["BUNDLE_001"],
    "rankingInventoryMap": {"RANKING_OVERALL": 1, "RANKING_TRANSIT": 2, "RANKING_NON_TRANSIT": 1}
  }]
}'

# -----------------------------------------------------------------------------
# 5. POST /calculate/bundling (JSON-RPC)
# -----------------------------------------------------------------------------
call_endpoint "bundling" "/calculate/bundling" '{
    "id": 7222348323,
    "jsonrpc": "2.0",
    "method": "calculateBundlingPricingBulk",
    "params": [
        {
            "profileGroup": "TRAVELOKA",
            "profileType": "DEFAULT",
            "productType": "STANDALONE",
            "profileName": "DEFAULT",
            "currency": "IDR",
            "requestTimestamp": 1681322400000,
            "expSpec": {
                "cookieId": "1760584892916171229",
                "profileId": "23205353",
                "userInterface": "mobile-android",
                "userProfiling": {
                    "PRODUCT": "TESTING"
                },
                "locale": "en_ID"
            },
            "bundlingInventoryList": [
                {
                    "totalAgentFare": {
                        "adultFare": {
                            "code": "IDR",
                            "value": 100000
                        },
                        "childFare": {
                            "code": "IDR",
                            "value": 70000
                        }
                    },
                    "bundleIds": [
                        "FL_cheaper_resched_refund"
                    ],
                    "bundlingJourneyInventory": [
                        {
                            "departureTimestamp": 1681533900000,
                            "bundlingConnectingRoute": [
                                {
                                    "srcAirport": "CGK",
                                    "dstAirport": "DPS",
                                    "brandId": [
                                        [
                                            "QG"
                                        ]
                                    ],
                                    "providerId": "JT_backup_c",
                                    "subclass": [
                                        [
                                            "G"
                                        ]
                                    ]
                                }
                            ]
                        }
                    ]
                },
                {
                    "totalAgentFare": {
                        "adultFare": {
                            "code": "IDR",
                            "value": 100000
                        }
                    },
                    "bundleIds": [
                        "FL_cheaper_resched_refund"
                    ],
                    "bundlingJourneyInventory": [
                        {
                            "departureTimestamp": 1681533900000,
                            "bundlingConnectingRoute": [
                                {
                                    "srcAirport": "CGK",
                                    "dstAirport": "DPS",
                                    "brandId": [
                                        [
                                            "IU"
                                        ]
                                    ],
                                    "providerId": "JT_backup_c",
                                    "subclass": [
                                        [
                                            "G"
                                        ]
                                    ]
                                }
                            ]
                        }
                    ]
                }
            ]
        }
    ]
}'

# -----------------------------------------------------------------------------
# 6. POST /calculate/ticket-option-basic-inventory (JSON-RPC)
# -----------------------------------------------------------------------------
call_endpoint "ticket-option" "/calculate/ticket-option-basic-inventory" '{
  "jsonrpc": "2.0",
  "method": "calculateTicketOptionBasicInventoryPricing",
  "id": 123456,
  "source": "local",
  "params": [
    {
        "profileGroup": "TRAVELOKA",
        "productType": "STANDALONE",
        "profileName": "DEFAULT",
        "currency": "IDR",
        "requestTimestamp": 1763440544000,
        "expSpec": {
            "cookieId": "cookieId",
            "profileId": "profileId",
            "userInterface": "desktop",
            "userProfiling": {},
            "locale": "en_ID",
            "seatPublishedClass": "ECONOMY"
        },
        "inventoryList": [
            {
                "routeSpecList": [
                    {
                        "srcAirport": "CGK", 
                        "dstAirport": "DPS", 
                        "brandId": ["JT"],
                        "providerId": "JT_trinusa"
                        
                    }
                ],
                "departureTimestamp": 1763440936000,
                "totalAgentFare": {
                    "adult": {
                        "code": "IDR",
                        "value": 10000
                    },
                    "child": {
                        "code": "IDR",
                        "value": 10000
                    },
                    "infant": {
                        "code": "IDR",
                        "value": 10000
                    }
                },
                "bundleIds": [
                    "test_refund_plan"
                ]
            }
        ]
    }
  ]
}'



# =============================================================================
# Summary
# =============================================================================
echo ""
echo "=============================================="
echo "  Recording Complete!"
echo "  Files saved to: $OUTPUT_DIR"
echo "=============================================="
ls -la "$OUTPUT_DIR"/*_${TIMESTAMP}.json 2>/dev/null
