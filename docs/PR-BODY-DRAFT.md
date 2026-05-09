# Draft PR body (this is what gets posted to GitHub when running the full POC)

---

## Source

- **Lark Task:** [t291051 — \[Campaign Support\] Search Form Condition Type or Route N sign](https://applink.larksuite.com/client/todo/detail?guid=b08d81ca-1a06-4eb0-af52-ab620a925648&suite_entity_num=t291051)
- **Requirement ID:** `t291051`
- **PRD:** https://traveloka.sg.larksuite.com/wiki/JTCCw2Mo9iuIDwkZDTFl6rWhglf

## AC list (extracted by AI from prose description)

- **[AC1]** Search Form Condition `CGK-SIN | SIN-CGK RT` matches forward-direction RT search.
- **[AC2]** Search Form Condition `CGK-SIN | SIN-CGK RT` does NOT match reversed-direction RT search (direction-sensitive).
- **[AC3]** One-way search does NOT match RT-only campaign rule.
- **[AC4]** Route N sign (Route1=CGK-SIN, Route2=SIN-CGK, RT) is direction-sensitive (forward matches, reversed doesn't).
- **[AC5]** Per-route subclass restriction `Route1.subclass∈[A,B] AND Route2.subclass∈[A,B]` matches when both legs satisfy.
- **[AC6]** Per-route subclass MUST NOT leak via legacy ANY-match (Route1=C, Route2=A → no match).
- **[AC7]** Route count mismatch → no match.

## Generated artifacts

```
service-test/src/test/java/fprtckt/ai-generated/req-t291051/
├── searchFormCondition.feature   (covers AC1, AC2, AC3)
├── routeNSign.feature             (covers AC4, AC5, AC6, AC7)
└── data/                          (8 JSON request fixtures)
```

## Review checklist (test-master rubric — design doc §5.1)

- [ ] Each AC has ≥1 corresponding Scenario
- [ ] Each negative case has ≥1 Scenario
- [ ] Assertions are specific (no truthy-only)
- [ ] Tags include `@fprtckt`, `@ai-generated`, `@req-t291051`
- [ ] Test data is co-located in `data/`

## ⚠ Assumptions to validate against PRD

The AI generated these tests against an *assumed* API contract. PR is
intentionally Draft until QA/Dev confirms or corrects:

1. **Endpoint:** `POST /api/campaign/match` — confirm path.
2. **Response schema:**
   ```
   {matched: bool, matchedBy: "searchFormCondition" | "routeNSign",
    matchReason: "directionMismatch" | "tripTypeMismatch" |
                 "subclassMismatch" | "routeCountMismatch" | null,
    appliedDiscount: number | null, matchedSubclasses: string[]}
   ```
3. **Route N subclass field:** assumed `subclassIn` (set membership). Confirm.
4. **Setup:** campaign rule injection step needs to be added (mirror
   `pricingConnectingExpLayerDataService` pattern with `upsert` reusable).
5. **Default subclass `Y`** used in direction tests — confirm it's a benign
   default in the campaign matcher.

## Model & prompt

- LLM: `claude-opus-4.7` (POC ran via Cursor)
- Prompt template: `tools/test_gen/prompts/stage1a-lark-task.j2` (v1)
- Domain context: `domain-context.yaml` (commit at PR base)

## Auto-merge eligibility

❌ This PR is intentionally Draft. AI-generated tests against `@assumed-spec`
must be marked Ready by the QA reviewer after PRD reconciliation.

## Out of scope

- Property-based invariant tests (Stage 2A — covered by jqwik in service repo)
- E2E tests across pricing+campaign chain (Stage 3B — separate PR after this lands)
