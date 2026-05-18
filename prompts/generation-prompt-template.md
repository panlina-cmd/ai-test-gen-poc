## Generate Test Cases

Given the following NC pricing rule, generate complete test cases.

### Rule JSON:
```json
{{RULE_JSON}}
```

### Instructions:
1. Analyze all conditions in the rule
2. For each test case, create both request.json and expect.json
3. Calculate expected markup values using the formula:
   - markup = (percentageMarkup/100) × fare + fixedMarkup
   - Apply maximumMarkup cap if enableMaxMarkup=true
4. Use realistic fare values (agent fare ~200-500000 in local currency)
5. Ensure searchTime is set correctly relative to flight time for hour/day diff conditions

### Output:
Return a JSON array of test cases:
```json
[
  {
    "name": "testCaseName",
    "description": "Human readable description of what this tests",
    "type": "positive|negative|boundary",
    "violatedCondition": null | "CONDITION_TYPE being violated",
    "request": { ... full request.json content ... },
    "expect": { ... full expect.json content ... }
  }
]
```
