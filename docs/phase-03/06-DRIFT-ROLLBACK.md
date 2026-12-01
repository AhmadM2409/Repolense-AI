# Phase 3.2.5 — Drift Detection and Rollback

Status: **PASS within offline evaluation scope**.

`rag/evaluator/drift.py` reuses report identity validation, monitoring
provenance checks and promotion policies. It classifies comparable runs as
`STABLE` or `REGRESSION`, and incompatible/invalid inputs as `BLOCKED`.
Insufficient history is reported as `INSUFFICIENT_DATA`; no timestamps or
synthetic chronology are invented. Supported signals are pass rate, coverage,
failed-case count, regressions and promotion reason codes.

```powershell
python scripts/analyze_evaluation_drift.py baseline.json candidate.json --policy tests/fixtures/retrieval_promotion.policy.json --output drift.json
python scripts/verify_evaluation_rollback.py tests/fixtures/baselines/retrieval_keyword_v1.json rejected.json --policy tests/fixtures/retrieval_promotion.policy.json --output rollback.json
```

The rollback drill requires a genuinely policy-rejected candidate, verifies the
committed approved baseline and policy identities, reruns the deterministic
evaluator using the approved manifest and fixture, and requires the fresh report
identity to match the approved report exactly. Blocked verification produces a
sanitized structured JSON artifact and exit code 2. The drill does not change
databases, providers or production configuration. It reports
`production_action: none`; this is not production rollback capability.

CI's existing keyword promotion gate remains unchanged. No semantic/hybrid gate,
automatic remediation, deployment, dashboard or hosted monitoring was added.
Offline synthetic fixtures do not establish production distribution drift;
PostgreSQL/pgvector and live operational telemetry remain unverified.
