"""Mock old/new services for POC — simulates dual-image replay.

Old image: returns responses identical to recorded seeds.
New image: introduces intentional diffs (some expected, some regressions).
"""
import json
from typing import Optional


def mock_old_service(method: str, path: str, body: str) -> dict:
    """Old image — returns exact same response as production (from seeds)."""
    from .mock_seeds import MOCK_SEEDS

    for seed in MOCK_SEEDS:
        req = seed["request"]
        if req["method"] == method and req["path"].split("?")[0] == path.split("?")[0]:
            if method == "GET" or (body and _bodies_match(body, req["body"])):
                resp = seed["response"]
                return {
                    "status": resp["status"],
                    "body": json.loads(resp["body"]) if resp["body"] else {},
                }

    return {"status": 404, "body": {"error": "not_found"}}


def mock_new_service(method: str, path: str, body: str) -> dict:
    """New image — introduces changes simulating a PR that:
    1. (Expected) Adds a new 'serviceFee' field to breakdown
    2. (Expected) Changes promo discount calculation (20% → 25%)
    3. (Regression!) Accidentally nullifies rules[2].condition on GET /v1/rules
    4. (Noise) Changes metadata.processTime
    """
    old_response = mock_old_service(method, path, body)

    if old_response["status"] == 404:
        return old_response

    resp_body = old_response["body"]

    # Apply changes based on endpoint
    if method == "POST" and "/v2/calculate" in path:
        # Expected change 1: Add serviceFee to breakdown
        if "breakdown" in resp_body:
            resp_body["breakdown"]["serviceFee"] = 25000

        # Expected change 2: Modify promo discount (larger discount)
        if resp_body.get("promoApplied"):
            # Old: -285000 (discount was ~20%), New: -356250 (discount is 25%)
            if "discount" in resp_body.get("breakdown", {}):
                resp_body["breakdown"]["discount"] = -356250
                # Recalculate total
                breakdown = resp_body["breakdown"]
                resp_body["totalPrice"] = sum(
                    v for k, v in breakdown.items() if k != "discount"
                ) + breakdown["discount"]

    elif method == "GET" and "/v1/rules" in path:
        # Regression! Accidentally broke rule condition serialization
        if "rules" in resp_body:
            for rule in resp_body["rules"]:
                if rule["id"] == "R003":
                    rule["condition"] = None  # BUG: was {"promoCode": "*"}

    return {"status": old_response["status"], "body": resp_body}


def _bodies_match(body1: str, body2: str) -> bool:
    """Check if two request bodies match (by key fields, not exact)."""
    try:
        b1 = json.loads(body1) if isinstance(body1, str) else body1
        b2 = json.loads(body2) if isinstance(body2, str) else body2
        # Match by routeId + fareClass for calculate requests
        return (
            b1.get("routeId") == b2.get("routeId")
            and b1.get("fareClass") == b2.get("fareClass")
            and b1.get("promoCode") == b2.get("promoCode")
        )
    except (json.JSONDecodeError, AttributeError):
        return body1 == body2
