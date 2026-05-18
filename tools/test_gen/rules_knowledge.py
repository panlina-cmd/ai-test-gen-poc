"""NC Pricing Rules knowledge layer.

Loads pricing rules from the service-test S3 localstack data and provides
structured context for the LLM test generator. This is the "missing Layer 2"
between PRD (too abstract) and code (too detailed).

Usage:
    from tools.test_gen import rules_knowledge

    knowledge = rules_knowledge.load_rules_knowledge(domain_context)
    # Returns a dict with:
    #   "system_prompt_supplement": str  -- to inject into LLM system prompt
    #   "rules_by_currency": dict       -- parsed rule JSONs
    #   "condition_field_mapping": dict  -- how conditions map to request fields
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Default path to NC rules in the service-test localstack S3 data
_DEFAULT_RULES_PATH = (
    "service-test/service/fprtckt/test-infrastructure/data/localstack/s3/"
    "fpr-fprncr-ncrules-ap-southeast-1-354767975881-1261884dfe321f69/"
    "fpc.pricingNCRules"
)

# Complete condition-to-request-field mapping (derived from code analysis)
CONDITION_FIELD_MAPPING = {
    "SOURCE_DESTINATION_AIRPORT_CODE": {
        "request_field": "connectingSpecs[].sourceAirport + destinationAirport",
        "format": "Concatenated airport codes, e.g. 'KNOSUB' = KNO→SUB",
        "example": "CGKDPS",
    },
    "FLIGHT_SEAT_PUBLISHED_CLASS": {
        "request_field": "seatPublishedClass",
        "format": "Enum: ECONOMY, BUSINESS, FIRST",
        "example": "ECONOMY",
    },
    "NUM_OF_TRANSIT": {
        "request_field": "connectingSpecs[].numOfSegment - 1",
        "format": "Integer. numOfSegment=3 means 2 transits",
        "example": "2",
    },
    "FIRST_FLIGHT_DATE": {
        "request_field": "timeSpec.firstFlightDepartureTime.monthDayYear",
        "format": "Compare as YYYYMMDD integer",
        "example": "20210615",
    },
    "SEARCH_TO_FLIGHT_TIME_HOUR_DIFF": {
        "request_field": "firstFlightDepartureTime - searchTime (hours)",
        "format": "Computed: (flightEpoch - searchTime) / 3600000",
        "example": "11 (means 11 hours before flight)",
    },
    "TRAVEL_DURATION_HOUR": {
        "request_field": "lastFlightArrivalTime - firstFlightDepartureTime (hours)",
        "format": "Computed: (arrival - departure) / 3600000",
        "example": "14 (means 14-hour journey)",
    },
    "ARRIVAL_TRANSIT_AIRPORT_CODE": {
        "request_field": "connectingSpecs[N].destinationAirport",
        "format": "N from connectingNType: FIRST=0, SECOND=1, THIRD=2",
        "example": "DPS",
    },
    "CUSTOMER_LIFECYCLE": {
        "request_field": "userContext.userProfiles.CUSTOMER_LIFECYCLE",
        "format": "Enum: CHAMPION, LOYAL, AT_RISK, CHURNED, etc.",
        "example": "CHAMPION",
    },
    "CUSTOMER_SATISFACTION": {
        "request_field": "userContext.userProfiles.CUSTOMER_SATISFACTION",
        "format": "Score string",
        "example": "HIGH",
    },
    "FIRST_FLIGHT_HOUR": {
        "request_field": "timeSpec.firstFlightDepartureTime.hourMinute.hour",
        "format": "Integer 0-23",
        "example": "12",
    },
    "SEARCH_TO_FLIGHT_DAY_DIFF": {
        "request_field": "firstFlightDate - searchDate (days)",
        "format": "Computed: date difference in days",
        "example": "25",
    },
}

MARKUP_CALCULATION_LOGIC = """
## Markup Calculation Formula

markup = (percentageMarkup / 100) × fare + fixedMarkup

where:
  fare = agentTotalFare   (if fareSource == "AGENT_FARE")
       | airlineTotalFare (if fareSource == "AIRLINE_FARE")

if enableMaxMarkup == true AND markup > maximumMarkup.value:
  markup = maximumMarkup.value

## Rule Matching
- Rules are evaluated in ORDER (first match wins)
- A rule matches when ALL conditions across ALL arrays are satisfied:
  - ALL routeConditions must match
  - ALL dateConditions must match
  - ALL connectingNConditions must match
  - ALL userProfileConditions must match
- If NO rule matches → markup = 0 for all pax types

## Sign Semantics (STRICT inequalities)
- EQUAL_TO: value must exactly match one of checkedValues
- MORE_THAN: value must be STRICTLY greater (not equal)
- LESS_THAN: value must be STRICTLY less (not equal)

## Test Generation Strategy
For each rule, generate:
1. 1 POSITIVE case: all conditions satisfied → expect calculated markup
2. N NEGATIVE cases: violate exactly 1 condition each → expect markup = 0
3. BOUNDARY cases: for MORE_THAN/LESS_THAN, use exact boundary value → expect 0
"""

REQUEST_TEMPLATE = {
    "jsonrpc": "2.0",
    "method": "getNCRulesMarkup",
    "id": 123456,
    "source": "local",
    "params": [{
        "currency": "<CURRENCY>",
        "searchTime": "<epoch_ms>",
        "seatPublishedClass": "<CLASS>",
        "funnelSource": {"productType": "STANDALONE", "profileGroup": "TRAVELOKA"},
        "userContext": {
            "profileId": "22034914",
            "cookieId": "1637494802862844467",
            "userInterface": "mobile-android",
            "userProfiles": {},
        },
        "listSpecDetails": [{
            "timeSpec": {
                "firstFlightDepartureTime": {
                    "monthDayYear": {"month": 0, "day": 0, "year": 0},
                    "hourMinute": {"hour": 0, "minute": 0},
                },
                "lastFlightArrivalTime": {
                    "monthDayYear": {"month": 0, "day": 0, "year": 0},
                    "hourMinute": {"hour": 0, "minute": 0},
                },
            },
            "connectingSpecs": [
                {"sourceAirport": "XXX", "destinationAirport": "YYY", "numOfSegment": 1}
            ],
            "adultFare": {
                "agentTotalFare": {"code": "CUR", "value": 0},
                "airlineTotalFare": {"code": "CUR", "value": 0},
                "airlineBaseFare": {"code": "CUR", "value": 0},
            },
            "childFare": {
                "agentTotalFare": {"code": "CUR", "value": 0},
                "airlineTotalFare": {"code": "CUR", "value": 0},
                "airlineBaseFare": {"code": "CUR", "value": 0},
            },
            "infantFare": {
                "agentTotalFare": {"code": "CUR", "value": 0},
                "airlineTotalFare": {"code": "CUR", "value": 0},
                "airlineBaseFare": {"code": "CUR", "value": 0},
            },
        }],
    }],
}

EXPECT_TEMPLATE = {
    "jsonrpc": "2.0",
    "id": "#number",
    "result": [{
        "adultMarkup": {"code": "<CURRENCY>", "value": 0.0},
        "childMarkup": {"code": "<CURRENCY>", "value": 0.0},
        "infantMarkup": {"code": "<CURRENCY>", "value": 0.0},
        "encryptedDebugInfo": "#string",
    }],
}


def load_rules_from_path(rules_dir: Path) -> dict[str, Any]:
    """Load all NC pricing rule JSONs from a directory (one per currency)."""
    rules_by_currency: dict[str, Any] = {}
    if not rules_dir.exists():
        log.warning("Rules directory not found: %s", rules_dir)
        return rules_by_currency

    for json_file in sorted(rules_dir.glob("*.json")):
        try:
            data = json.loads(json_file.read_text())
            currency = data.get("currency", json_file.stem)
            rules_by_currency[currency] = data
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("Failed to load rule file %s: %s", json_file, exc)

    log.info("Loaded %d currency rule files from %s", len(rules_by_currency), rules_dir)
    return rules_by_currency


def build_rules_knowledge_prompt(rules: dict[str, Any]) -> str:
    """Build a compact prompt supplement from a single currency's rules.

    This is injected into the LLM context when generating tests for
    NC pricing rules specifically.
    """
    if not rules:
        return ""

    currency = rules.get("currency", "UNKNOWN")
    rule_list = rules.get("rules", [])
    enabled_rules = [r for r in rule_list if r.get("enable", True)]

    lines = [
        f"\n## NC Pricing Rules for {currency}",
        f"Total rules: {len(rule_list)} ({len(enabled_rules)} enabled)\n",
    ]

    for rule in enabled_rules:
        title = rule.get("title", "unnamed")
        treatment = rule.get("treatment", {})
        lines.append(f"### Rule: {title}")

        # Treatment summary
        adult = treatment.get("adultTreatment", {})
        child = treatment.get("childTreatment", {})
        infant = treatment.get("infantTreatment", {})
        fare_source = treatment.get("fareSource", "AGENT_FARE")
        fare_type = treatment.get("fareType", "TOTAL_FARE")
        max_markup = treatment.get("maximumMarkup", {})
        enable_max = treatment.get("enableMaxMarkup", False)

        lines.append(f"- fareSource: {fare_source}, fareType: {fare_type}")
        lines.append(
            f"- adult: {adult.get('percentageMarkup', 0)}% + "
            f"{adult.get('fixedMarkup', {}).get('value', 0)} fixed"
        )
        lines.append(
            f"- child: {child.get('percentageMarkup', 0)}% + "
            f"{child.get('fixedMarkup', {}).get('value', 0)} fixed"
        )
        lines.append(
            f"- infant: {infant.get('percentageMarkup', 0)}% + "
            f"{infant.get('fixedMarkup', {}).get('value', 0)} fixed"
        )
        if enable_max:
            lines.append(f"- maxMarkup: {max_markup.get('value', 0)} (enabled)")

        # Conditions
        for cond_type in ("routeConditions", "dateConditions",
                          "connectingNConditions", "userProfileConditions"):
            conds = rule.get(cond_type, [])
            if conds:
                lines.append(f"- {cond_type}:")
                for c in conds:
                    extra = ""
                    if "connectingNType" in c:
                        extra = f" [segment: {c['connectingNType']}]"
                    lines.append(
                        f"    {c['conditionType']} {c['sign']} "
                        f"{c.get('checkedValues', [])}{extra}"
                    )

        # A/B test
        ab = rule.get("abTestTreatment", {})
        if ab:
            lines.append(f"- abTestVariants: {list(ab.keys())}")
            tc = rule.get("treatmentConfiguration", {})
            if tc.get("abTestConfiguration"):
                lines.append(
                    f"  namespace: {tc['abTestConfiguration'].get('variantNamespace')}"
                )

        lines.append("")

    return "\n".join(lines)


def load_rules_knowledge(domain_context: dict[str, Any]) -> dict[str, Any]:
    """Main entry point: load NC pricing rules knowledge layer.

    Returns:
        {
            "system_prompt_supplement": str,
            "rules_by_currency": dict,
            "condition_field_mapping": dict,
            "request_template": dict,
            "expect_template": dict,
        }
    """
    code_paths = (domain_context or {}).get("code_paths") or {}
    repo_root = code_paths.get("repo_root", "")
    if repo_root:
        repo_root = str(Path(repo_root).expanduser())
    else:
        repo_root = str(Path.home() / "IdeaProjects/fpr-fprtckt")

    rules_path = domain_context.get("nc_rules_path", _DEFAULT_RULES_PATH)
    rules_dir = Path(repo_root) / rules_path

    rules_by_currency = load_rules_from_path(rules_dir)

    # Build the full system prompt supplement
    supplement_parts = [
        MARKUP_CALCULATION_LOGIC,
        "\n## Condition → Request Field Mapping\n",
    ]
    for cond_type, mapping in CONDITION_FIELD_MAPPING.items():
        supplement_parts.append(
            f"- **{cond_type}**: `{mapping['request_field']}` "
            f"({mapping['format']}). Example: {mapping['example']}"
        )

    supplement_parts.append("\n## Request/Response Templates\n")
    supplement_parts.append(
        f"Request template:\n```json\n{json.dumps(REQUEST_TEMPLATE, indent=2)}\n```\n"
    )
    supplement_parts.append(
        f"Expect template:\n```json\n{json.dumps(EXPECT_TEMPLATE, indent=2)}\n```\n"
    )

    return {
        "system_prompt_supplement": "\n".join(supplement_parts),
        "rules_by_currency": rules_by_currency,
        "condition_field_mapping": CONDITION_FIELD_MAPPING,
        "request_template": REQUEST_TEMPLATE,
        "expect_template": EXPECT_TEMPLATE,
    }


def get_rules_context_for_currency(
    knowledge: dict[str, Any],
    currency: str,
) -> str:
    """Get a complete LLM context string for a specific currency's rules.

    Combines the system supplement + the specific rules for that currency.
    Ready to inject as additional context in the test generator prompt.
    """
    parts = [knowledge["system_prompt_supplement"]]

    rules = knowledge["rules_by_currency"].get(currency)
    if rules:
        parts.append(build_rules_knowledge_prompt(rules))
    else:
        parts.append(f"\n⚠ No rules found for currency: {currency}")

    return "\n".join(parts)


__all__ = [
    "load_rules_knowledge",
    "get_rules_context_for_currency",
    "build_rules_knowledge_prompt",
    "CONDITION_FIELD_MAPPING",
    "MARKUP_CALCULATION_LOGIC",
]
