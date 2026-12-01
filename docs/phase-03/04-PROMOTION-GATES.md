# Phase 3.2.3 — Automated Promotion Gates

Status: **Locally complete for keyword evaluation; hosted CI verification
pending branch push.**

## Comparison contract

`rag/evaluator/promotion.py` validates report identity, manifest identity,
runner/schema versions, fixture bytes and digest, scorer, supported ranking
configuration and the complete case set before comparing results. For the
supported deterministic keyword contract it independently reconstructs
retrieved evidence, outcomes, failure categories, per-case metrics, aggregate
metrics and execution totals. Manifest identities may differ only for supported
ranking-limit changes; the fixture, code revision, scorer, mode and algorithm
provenance must not.
Invalid or incompatible provenance produces `BLOCKED`, never a quality score.

The comparator detects previously passing cases that regress, failed-case and
pass-rate violations, missing coverage, and evidence-integrity failures. A
candidate `PASS` means eligible for human review only; it does not activate or
deploy anything.

## Versioned policy and decision

`tests/fixtures/retrieval_promotion.policy.json` is a strict schema-versioned
policy with minimum pass rate, maximum regressions/failures, full-coverage and
evidence-integrity requirements. Unknown fields, malformed thresholds and
secret-bearing identifiers are rejected. Decision JSON includes policy/report
identities, compatibility, regressions, reason codes, final decision and a
deterministic `decision_id`; it contains no source text, prompts or secrets.

Run the CLI with a new output path:

```powershell
python scripts/evaluate_promotion.py baseline.json candidate.json tests/fixtures/retrieval_promotion.policy.json --output decision.json
```

Exit codes are 0 for PASS, 1 for FAIL, and 2 for BLOCKED or invalid input.
Existing output files are never overwritten.

## CI status and baseline approval

The approved reference is committed at
`tests/fixtures/baselines/retrieval_keyword_v1.json`. The
`retrieval-quality` GitHub Actions job generates a temporary candidate with the
existing runner, compares it against that immutable baseline and policy, and
fails on FAIL or BLOCKED. It uses repository-relative paths, Python
dependencies and temporary files only. Semantic and hybrid modes remain
unsupported by offline CI without verified indexes. Hosted CI verification is
pending branch push.

## Security and limitations

Reports are reconstructed and validated, not trusted merely because their
self-hash is consistent. Unsupported, missing, null or invented report fields
produce `BLOCKED`. The gate does not
read tenant content or credentials and does not mutate production configuration.
It does not add latency, cost, model, deployment, or telemetry criteria; those
are deferred to later milestones. A human must approve any promotion.
