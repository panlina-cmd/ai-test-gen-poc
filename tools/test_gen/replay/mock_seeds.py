"""Mock seeds for POC — simulates recorded production traffic.

These represent requests captured by TrafficRecordingFilter in production.
In real usage, these would come from S3.
"""
import json

MOCK_SEEDS = [
    {
        "id": "seed-001",
        "endpoint": "POST /v2/calculate",
        "service_version": "fprtckt-2.34.0",
        "recorded_at": "2026-05-18T10:23:45Z",
        "request": {
            "method": "POST",
            "path": "/v2/calculate",
            "headers": {"Content-Type": "application/json", "X-Request-Id": "req-001"},
            "body": json.dumps({
                "routeId": "CGK-DPS",
                "flightNumber": "ID-6570",
                "fareClass": "Y",
                "passengers": [
                    {"type": "ADULT", "count": 2},
                    {"type": "CHILD", "count": 1},
                ],
                "currency": "IDR",
            }),
        },
        "response": {
            "status": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "routeId": "CGK-DPS",
                "totalPrice": 2850000,
                "currency": "IDR",
                "breakdown": {
                    "baseFare": 2400000,
                    "tax": 300000,
                    "surcharge": 150000,
                },
                "fareClass": "Y",
                "rules": [{"id": "R001", "name": "standard_fare", "applied": True}],
            }),
        },
        "downstream_calls": [
            {
                "target": "inventory-service",
                "method": "GET",
                "path": "/v1/availability?route=CGK-DPS&class=Y",
                "response_status": 200,
                "response_body": json.dumps({"available": True, "seats": 45}),
                "latency_ms": 32,
            },
        ],
    },
    {
        "id": "seed-002",
        "endpoint": "POST /v2/calculate",
        "service_version": "fprtckt-2.34.0",
        "recorded_at": "2026-05-18T10:24:12Z",
        "request": {
            "method": "POST",
            "path": "/v2/calculate",
            "headers": {"Content-Type": "application/json", "X-Request-Id": "req-002"},
            "body": json.dumps({
                "routeId": "SIN-HKG",
                "flightNumber": "TR-892",
                "fareClass": "C",
                "passengers": [{"type": "ADULT", "count": 1}],
                "currency": "SGD",
            }),
        },
        "response": {
            "status": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "routeId": "SIN-HKG",
                "totalPrice": 1280.50,
                "currency": "SGD",
                "breakdown": {
                    "baseFare": 1100.00,
                    "tax": 130.50,
                    "surcharge": 50.00,
                },
                "fareClass": "C",
                "rules": [{"id": "R002", "name": "business_class", "applied": True}],
            }),
        },
        "downstream_calls": [],
    },
    {
        "id": "seed-003",
        "endpoint": "GET /v1/rules",
        "service_version": "fprtckt-2.34.0",
        "recorded_at": "2026-05-18T10:30:00Z",
        "request": {
            "method": "GET",
            "path": "/v1/rules?routeId=CGK-DPS",
            "headers": {"Content-Type": "application/json", "X-Request-Id": "req-003"},
            "body": "",
        },
        "response": {
            "status": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "rules": [
                    {"id": "R001", "name": "standard_fare", "condition": {"fareClass": "Y"}, "action": "apply_base"},
                    {"id": "R002", "name": "business_class", "condition": {"fareClass": "C"}, "action": "apply_premium"},
                    {"id": "R003", "name": "promo_discount", "condition": {"promoCode": "*"}, "action": "apply_discount"},
                ],
            }),
        },
        "downstream_calls": [],
    },
    {
        "id": "seed-004",
        "endpoint": "POST /v2/calculate",
        "service_version": "fprtckt-2.34.0",
        "recorded_at": "2026-05-18T10:35:00Z",
        "request": {
            "method": "POST",
            "path": "/v2/calculate",
            "headers": {"Content-Type": "application/json", "X-Request-Id": "req-004"},
            "body": json.dumps({
                "routeId": "CGK-DPS",
                "flightNumber": "ID-6570",
                "fareClass": "Y",
                "passengers": [{"type": "ADULT", "count": 1}],
                "currency": "IDR",
                "promoCode": "SUMMER25",
            }),
        },
        "response": {
            "status": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "routeId": "CGK-DPS",
                "totalPrice": 1140000,
                "currency": "IDR",
                "breakdown": {
                    "baseFare": 1200000,
                    "tax": 150000,
                    "surcharge": 75000,
                    "discount": -285000,
                },
                "fareClass": "Y",
                "promoApplied": "SUMMER25",
                "rules": [
                    {"id": "R001", "name": "standard_fare", "applied": True},
                    {"id": "R003", "name": "promo_discount", "applied": True},
                ],
            }),
        },
        "downstream_calls": [],
    },
]
