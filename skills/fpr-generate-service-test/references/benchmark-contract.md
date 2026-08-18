# TestGen Golden Benchmark Contract

Run benchmarks when changing the Skill, prompts, contracts, adapters, or validators; not for every requirement.

## Golden source

Pin Context Bundle and repository commit. Store approved semantic keys, labeled defects, optional feedback, and historical CI outcome. Do not compare prose or source bytes.

Compare:

- Intent semantic key and criticality;
- business outcome asserted;
- exact fixture-trigger meaning;
- observable response/state meaning;
- known defect finding codes;
- confidence distribution, duration, and token use.

Feedback never edits the Skill automatically. Promote it after evidence and correction approval. Release changes only after benchmark regression and code review.

## Release metrics

Report Intent recall, Case precision/recall, defect detection, confidence, time, tokens, and historical first-CI outcome separately. Detect every mandatory defect; critical Intents and passing fixtures cannot regress.

Run:

```bash
python3 scripts/evaluate_generation_benchmark.py <golden.json> <generated.json>
```

Store requirement-specific benchmark datasets outside the installed Skill package. Golden semantics come from frozen requirements and pinned code, never observed output alone.
