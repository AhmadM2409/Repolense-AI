# Phase 3.2.3 — Automated Promotion Gates

Status: **PARTIAL — comparison and policy implementation complete; CI activation
blocked pending an explicitly approved baseline report.**

## Comparison contract

`rag/evaluator/promotion.py` validates report identity, runner schema, fixture
digest, scorer identity/version, retrieval mode and the complete case set before
comparing results. Manifest identities may differ when ranking configuration or
code revision changes; the shared fixture, scorer, mode and case set must not.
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

The current repository has no separately committed, explicitly approved
baseline report. The Phase 3.2.2 report was generated as an evaluation artifact,
not approved as a promotion reference. Therefore the GitHub Actions workflow
was intentionally not modified: activating the gate now would compare a
candidate against an untrusted or self-generated baseline. Phase 3.2.3 CI
activation requires a review-approved report committed through the normal
change process. Semantic and hybrid modes remain unsupported by offline CI
without verified indexes. No hosted inference, database, or new infrastructure
is required by the comparison itself.

## Security and limitations

Reports are identity-checked and sanitized before comparison. The gate does not
read tenant content or credentials and does not mutate production configuration.
It does not add latency, cost, model, deployment, or telemetry criteria; those
are deferred to later milestones. A human must approve any promotion.
