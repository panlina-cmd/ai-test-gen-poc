# POC Run Log — Lark Task t291051

Live trace of one end-to-end iteration of the AI Test Gen POC against a real
Lark task. Captured as evidence of the §1A.7 flow described in the design doc.

## Inputs

| Field | Value |
| ----- | ----- |
| Lark task GUID | `b08d81ca-1a06-4eb0-af52-ab620a925648` |
| Lark task ID | `t291051` |
| Tasklist GUID | `61bd17cf-c871-42df-ba29-ea98082cabb2` |
| Summary | `[Campaign Support] Search Form Condition Type or Route N sign` |
| Description type | Free-form prose describing two design options (Search Form Condition vs Route N sign), with bug-case examples — **no `[ACn]` markers, no API spec** |
| PRD link | https://traveloka.sg.larksuite.com/wiki/JTCCw2Mo9iuIDwkZDTFl6rWhglf |

## Step 1 — AC extraction (LLM)

The LLM extracted 7 testable behaviors from the prose:

| # | AC | Type |
| --- | --- | --- |
| AC1 | When `searchFormCondition = "CGK-SIN \| SIN-CGK RT"`, search `CGK-SIN \| SIN-CGK RT` matches | positive |
| AC2 | When `searchFormCondition = "CGK-SIN \| SIN-CGK RT"`, search `SIN-CGK \| CGK-SIN RT` does NOT match (regression fix) | negative / direction |
| AC3 | One-way search MUST NOT match an RT-only campaign | negative / triptype |
| AC4 | Route N rule (Route1=CGK-SIN, Route2=SIN-CGK, RT) is direction-sensitive | positive + negative |
| AC5 | Per-route subclass restriction (Route1.subclass∈[A,B] AND Route2.subclass∈[A,B]) | positive |
| AC6 | Per-route subclass MUST NOT leak via ANY-match (Route1=C, Route2=A → no match) | negative / leakage-regression |
| AC7 | Route count mismatch → no match | negative / boundary |

## Step 2 — Generated artifacts

```
service-test/src/test/java/fprtckt/ai-generated/req-t291051/
├── searchFormCondition.feature   (3 scenarios → AC1, AC2, AC3)
├── routeNSign.feature             (5 scenarios → AC4a, AC4b, AC5, AC6, AC7)
└── data/
    ├── request_searchform_match.json
    ├── request_searchform_reversed.json
    ├── request_searchform_oneway.json
    ├── request_routen_forward.json
    ├── request_routen_reversed.json
    ├── request_routen_subclass_AA.json
    ├── request_routen_subclass_CA.json
    └── request_routen_singleleg.json
```

## Step 3 — Tags applied

Every Scenario carries:
- `@fprtckt`            (required by domain-context.yaml)
- `@ai-generated`       (allows mass-filter for review)
- `@req-t291051`        (bi-directional trace per §1A.5)
- `@assumed-spec`       (signals: API contract not confirmed against PRD)

Plus per-scenario qualifier tags: `@positive`, `@negative`, `@direction`,
`@triptype`, `@subclass`, `@routecount`, `@leakage-regression`.

## Step 4 — Quality issues the human reviewer should catch

The AI made these explicit assumptions that need PRD validation:

1. **API endpoint** assumed `POST /api/campaign/match` — needs PRD confirmation.
2. **Response schema** assumed fields `matched`, `matchedBy`, `matchReason`,
   `appliedDiscount`, `matchedSubclasses` — needs PRD confirmation.
3. **Route N field name** assumed `subclassIn` (set membership) — actual
   field name unknown.
4. **No data setup/teardown** for the `campaignRule` — production tests will
   need a `Background` that POSTs the rule via a setup endpoint, or use a
   reusable feature similar to existing `pricingConnectingExpLayerDataService`.
5. **Subclass `Y`** used as default in non-subclass-tests — should verify
   that's a safe default in the campaign engine's universe.

These are explicitly listed in the PR body (see §5) so the QA reviewer can
ask the PM/dev rather than hunting for implicit assumptions.

## Step 5 — Draft PR body (would be posted to GitHub)

See [docs/PR-BODY-DRAFT.md](PR-BODY-DRAFT.md).

## Step 6 — Lark task patch

Description appended with:

```markdown
---

## AI Test Gen — Generated

- **Status:** generated, ready for QA review
- **Branch:** `ai-tests/req-t291051`
- **Files:** 2 .feature + 8 JSON data
- **Assumed spec:** see PR body for the 5 assumptions to validate against PRD

(Once PR is created, this section will be patched again with the PR URL.)
```

## Open questions for the team

1. Which repo's `service-test` should this PR target — `fpr-fprtckt`, or a
   campaign-engine-specific repo (`fpr-cpr-competitor-price-retriever-backend`?
   `fpr-fprbpf`?)
2. Does the campaign engine expose an HTTP endpoint suitable for Karate
   service tests, or is it a library called from `fprtckt`? (Affects whether
   tests should be Service Test or moved to Property-Based jqwik.)
3. PRD wiki page contents — would let the AI extract a tighter spec.
