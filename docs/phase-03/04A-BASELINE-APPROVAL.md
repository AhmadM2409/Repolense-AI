# Phase 3.2.3 — Keyword Baseline Approval Package

Status: **APPROVED for keyword-reference use**. Hosted CI verification remains
pending branch push.

## Baseline identity

- Reference report: `tests/fixtures/baselines/retrieval_keyword_v1.json`
- Report SHA-256: `447a44a581176e64e670af31ecd29fb5cc3004e7b8b461a234f603032258f793`
- Canonical report identity: `f32b911df6e95add5e2a3754e5b3810bca9049a12ca4f8e7a53b5ed34edfd9d8`
- Manifest identity: `74513e466ef149068112ea18451b85fdd23c26c202aef89b8f9eeac48c32668f`
- Fixture SHA-256: `01e2542f6120df346e950cee83cb63113e681321d69d4c3d6480374d9d3eac87`
- Scorer: `rag-eval-suite` version `1`; mode: `keyword`
- Code revision: `2b492ef1a85c5a21e254f3dbdb8bf0c69e2ac056`
- Retrieval configuration: `top_k=10`, `max_candidates=10`, `ranking_version=bm25-v1`, `chunking_version=fixture-document-v1`

## Results

The runner executed all 20 synthetic cases: 20 passed, 0 failed, 0 skipped,
and 100% case coverage. Aggregate observations were relevance `0.17995480599647265`,
faithfulness `0.0`, and overall `0.08997740299823632`. Faithfulness is zero
because the offline runner supplies no generated feedback; this is not a
semantic or generation-quality measurement. Evidence identifiers were paths
only and no integrity failures occurred.

Two identical runs produced byte-identical reports and the same report identity
and file SHA-256. The promotion CLI returned PASS (exit 0) for equivalent
reports. Disposable sanity copies returned FAIL for regression and evidence
integrity, and BLOCKED for fixture/scorer/mode mismatch, missing case and bad
identity.

## Policy and limitations

Policy file: `tests/fixtures/retrieval_promotion.policy.json`; schema 1,
minimum pass rate 1.0, zero failed cases/regressions, full coverage required,
and evidence-integrity required. Policy identity:
`b8386502f2a16b50e020d5c0df3c965ecbe8bb1d8f80cd8792589f95c7e6a208`.

This baseline is synthetic/deterministic keyword evaluation only. Semantic and
hybrid modes, PostgreSQL/pgvector integration, hosted model behavior, cost,
latency and production quality remain unverified. The approved baseline is now
committed as a separate immutable reference; CI generates a fresh candidate and
compares it with the existing policy. Semantic and hybrid gates remain disabled.
