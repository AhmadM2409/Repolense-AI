# Phase 3.2.2 — Offline Retrieval Evaluation

Status: **PASS within the deterministic offline runner scope**. This milestone
does not compare baselines, gate CI, promote models, or run hosted inference;
those decisions belong to Phase 3.2.3 and later.

## Runner

`rag/evaluator/offline_runner.py` loads the strict Phase 3.2.1 manifest,
re-validates the fixture SHA-256, runs the existing positive-IDF BM25 ranker,
and scores results with `EvalSuite`/`RelevanceScorer`. The CLI is:

```powershell
python scripts/run_retrieval_evaluation.py tests/fixtures/retrieval_quality.manifest.json tests/fixtures/retrieval_quality.json --output .test-tmp/retrieval-evaluation.json
```

The report contains only synthetic case identifiers, paths and scores; source
text, prompts, credentials, tenant data and machine paths are excluded.

## Modes and reports

Keyword mode executes entirely in memory and records expected/actual evidence
identifiers, relevance/faithfulness/overall scores, missing evidence, failure
categories and deterministic aggregate counts. Semantic and hybrid manifests
are explicitly reported as `unsupported` when a verified PostgreSQL/pgvector
index is not supplied; keyword retrieval is never used as a substitute.
`report_id` is a SHA-256 of canonical report content, so equivalent inputs and
results produce the same report. Volatile timestamps and random identifiers
are not included.

Quality failures (for example missing expected evidence or unexpected results)
are distinct from validation failures and infrastructure/index failures. An
unsupported or unavailable mode is skipped and cannot be counted as a passing
quality result. Invalid manifests and fixture digests fail before execution.

## Verification and limitations

The runner reuses production tokenization/ranking and existing scoring
semantics without changing retrieval code. Unit tests use deterministic
fixtures and doubles; they do not establish semantic model quality. The
existing PostgreSQL/pgvector integration suite remains the source of real
semantic/hybrid retrieval measurements and must use a disposable database.
No provider, GitHub, database, embedding, or migration operation is performed
by this runner. Phase 3.2.3 may add baseline comparison and explicit quality
gates only after those contracts are separately approved.
