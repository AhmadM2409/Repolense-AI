# Phase 3.4H — Final Security Integration and Verification

**Status: locally verified; shared-resource access remains disabled.** This
checkpoint verifies the Phase 3.4A–3.4G implementation across database,
authorization, retrieval, worker, report, and MCP boundaries. It does not
activate shared access or authorize deployment.

## Implementation and migration inventory

The local feature branch preserves the A–G commits in order: architecture
(`7235976`), publication schema (`6c0b7fb`), authorization core (`e56bf1f`),
publication lifecycle and canonical reads (`27a1a79`), scoped retrieval
(`081a0c7`), jobs/workers/revocation (`e2c5525`), and MCP isolation
(`812aa8c`). No production code or migration was changed for 3.4H.

Design and implementation records: [architecture](17-MULTI-TENANT-RESOURCE-ISOLATION-ARCHITECTURE.md),
[publication schema](18-RESOURCE-PUBLICATION-SCHEMA.md),
[authorization core](19-RESOURCE-AUTHORIZATION-CORE.md),
[publication lifecycle](20-RESOURCE-PUBLICATION-LIFECYCLE.md),
[retrieval isolation](21-TENANT-RETRIEVAL-ISOLATION.md),
[jobs/workers/reports](22-TENANT-JOBS-WORKERS-REPORTS.md), and
[MCP isolation](23-MCP-RESOURCE-ISOLATION.md).

Relative links across the Phase 3.4 architecture and implementation records
17–24 resolve. One older unrelated link in `docs/IMPLEMENTATION_STATUS.md`
points to the absent `docs/phase-01/02-AUTH-AND-AUTHORIZATION.md`. Its
historical status summary is retained; the missing legacy report was not
recreated as part of this milestone.

- Migration 018 adds explicit workspace repository publications, immutable
  revision pins, and composite repository/profile/revision constraints.
- Migration 019 adds immutable personal/workspace scope to durable jobs, safely
  backfills historical jobs as personal from their existing ownership and
  revision relationships, and constrains investigation scope. Unsafe legacy
  relationships block upgrade; downgrade is guarded when workspace jobs make
  the old representation unsafe.
- Alembic reports one head, `019`. Offline SQL generation through 019 completed.

The public resource resolver remains owner-only and denies workspace content
scope. Separate owner consent and workspace Owner approval create a pinned,
audited publication; internal candidate validation is not a resource grant.
Canonical source reads, keyword/vector/hybrid retrieval, and workspace job
authorization are internal services. Public personal routes remain personal
owner-only. Workspace job execution is rejected before worker execution.
MCP remains four read-only stdio tools with personal owner-scoped access; the
workspace candidate helper is not registered as a tool or resource.

## Cross-tenant security matrix

The following existing PostgreSQL integration tests were exercised by the full
suite; they were not replaced with mocked authorization checks.

| Boundary | Representative verification |
| --- | --- |
| User/workspace and publication substitution | `test_personal_owner_context_is_preserved_and_cross_user_is_denied`; `test_scope_substitution_and_unpinned_revision_are_rejected`; `test_pin_rejects_cross_scope_substitution` |
| Current membership, workspace and publication state | `test_nonactive_membership_is_rejected_from_current_state`; `test_suspended_workspace_and_inactive_users_fail_closed`; `test_request_rejects_nonactive_owner_membership`; `test_approval_revalidates_owner_role_and_resource_owner_membership` |
| Separate consent, approval and revocation | `test_owner_consent_and_owner_approval_are_separate_audited_operations`; `test_same_person_may_consent_and_approve_only_in_separate_calls`; `test_concurrent_approval_and_revocation_end_revoked`; `test_revoke_is_authorized_idempotent_and_never_reactivates` |
| Exact pinned revision and canonical source | `test_publication_and_revision_pin_integrity`; `test_pins_are_immutable_and_cannot_be_added_after_revocation`; `test_canonical_read_is_exact_pinned_source_and_not_a_public_route`; `test_canonical_reads_recheck_current_authorization` |
| Keyword, vector, hybrid and citation isolation | `test_keyword_scope_uses_only_exact_pinned_revisions`; `test_authorization_change_during_keyword_ranking_discards_results`; `test_semantic_and_hybrid_candidates_are_revision_scoped`; `test_repeated_query_and_citation_fail_after_membership_removal` |
| Jobs, workers, reports and revocation | `test_public_personal_review_and_report_paths_hide_workspace_jobs`; `test_disabled_workspace_jobs_are_terminally_rejected_before_worker_execution`; `test_workspace_job_authorization_rechecks_revocation_state`; `test_worker_rechecks_active_submitter_and_stops_without_retry` |
| MCP identity and response revalidation | `test_concurrent_stdio_sessions_keep_principals_isolated`; `test_response_revalidation_rejects_owner_transfer_after_read`; `test_workspace_candidate_is_internal_and_revalidates_current_state` |
| Activation bypass | `test_valid_publication_is_internal_candidate_but_never_shared_grant`; `test_keyword_scope_revision_citation_and_legacy_owner_routes`; `test_public_personal_review_and_report_paths_hide_workspace_jobs` |

The full suite also exercises publication conflict serialization, stable lock
ordering, audit rollback, job revocation at checkpoints, database constraints,
and legacy owner-only behavior. No new public workspace-content route,
workspace worker execution, or shared MCP content tool was found.

## Verification environment and results

Verification used Python 3.13.18, PostgreSQL 16 with
`pgvector/pgvector:0.8.2-pg16`, and the CI dependency set. The disposable test
database was `repolens_verify_34h_a12d`; its PostgreSQL container used tmpfs and
no published port. The source was copied from the committed tree plus the
single test-fixture correction, without `.env` or ignored evaluation artifacts.
The tokenizer cache was SHA-256 verified. `asyncio.run()` passed before tests.

Exact CI-equivalent command:

```text
pytest -q tests --deselect tests/integration/test_retrieval_quality.py::test_live_local_retrieval_quality
```

Final result: **2,133 passed, 0 failed, 1 skipped, 1 deselected**, 16,811
warnings, pytest duration **959.11 seconds** (15:59); wrapper elapsed **980
seconds**. The deselected test requires a running local Nomic model and is
excluded by the repository CI workflow. No live inference or GitHub request was
made. The one skip is reported by pytest; no extra test was skipped by H.

The initial full run reported **2,114 passed, 19 failed, 1 skipped, 1
deselected** in 901.95 seconds; all 19 failures were in
`tests/integration/test_database_contracts.py`. Migration 019 correctly
rejects changing a durable job's revision after creation; the test helper and
`other_revision` case had created an unbound review and mutated its revision
later. The regression fixture now creates each review with its immutable
revision at insertion. The production trigger and authorization were not
changed. The corrected module passed **32 tests** in the full suite and again
in a focused final run (**32 passed, 0 failed**, 9.02 seconds).

Focused migration verification:

```text
pytest -q tests/integration/test_migrations.py tests/integration/test_postgresql_migrations.py
```

Result: **11 passed, 0 failed** (6.84 seconds). This includes clean and
populated upgrades, migration 019 job backfill/safe personal downgrade,
startup version checks, migration 018 safe-empty downgrade and refusal when
publication data exists. No persistent database was migrated.

Static checks: Ruff correctness rules passed; Black check passed for the
changed integration module after formatting; Python compilation passed;
`pip check` found no broken requirements; `git diff --check` passed. Alembic
reported exactly one head (`019`), and offline migration SQL through 019 was
generated (54,901 bytes, including upgrades 017→018 and 018→019). No
dependency, application, or migration changes were made. The high-confidence
credential-pattern scan of the cumulative and H diffs was clean. Dependency
installation took 253 seconds. The pinned tokenizer cache was prepared and
hash-verified; its separate duration was not recorded. Test durations are
reported above; fixture diagnosis and documentation work were not separately
timed.

## Concurrency, revocation, and limits

Publication and workspace operations use the established workspace-first lock
ordering, then deterministic membership/user/resource/revision/pin ordering.
Worker authorization is rechecked at execution and persistence checkpoints;
external calls do not hold database locks. Retrieval and canonical reads
revalidate current authorization before returning results. The suite found no
security-critical lock inversion or unauthorized result publication.

Revalidation occurs at request boundaries; database locks are not held through
network delivery. A revocation after an already-authorized response has been
returned affects later requests, not the response already delivered. No
authorization/result cache or long-lived grant was introduced. This boundary
limitation remains documented and must be considered if adding response
caching or streaming.

## Activation readiness

**Not ready for shared-resource activation.** Publication consent, Owner
approval, pinned source resolution, scoped retrieval, citation checks, internal
workspace job policies, and internal MCP candidate validation exist. Public
shared repository reads, workspace retrieval, shared report generation,
shared hosted inference, shared processing budgets, workspace worker execution,
workspace MCP content reads, and MCP mutations remain disabled. Publication
metadata lifecycle endpoints retain their approved limited behavior.

Before activation, separately approve shared-inference consent and budget
ownership, retention/deletion policy, supported report/job operations,
deployment controls and rollback, and any response-delivery/caching policy.
Then wire each public boundary explicitly and add end-to-end cross-tenant tests
for the enabled path. Passing this backend suite is not activation approval.

## Readiness

Phase 3.4H is **locally verified and ready for final PR review**, subject to
the hosted GitHub Actions run as the next merge gate. No push, merge,
deployment, migration of an existing environment, or shared-access activation
occurred. Existing Docker services, persistent volumes, Kubernetes resources,
and evaluation data were not modified.
