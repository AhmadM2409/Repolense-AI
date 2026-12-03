# Phase 3.4F — Tenant-Scoped Jobs, Workers, Reports, and Revocation

**Status: implemented locally; workspace job execution and report access remain disabled.**
This milestone adds durable job provenance and current-state worker checks to the
existing `Review` queue. It does not publish a workspace job API or activate
shared-data processing. The Phase 3.4A–3.4E work remains unchanged.

## Job and worker inventory

`Review` is the single durable queue for these job types:

| Job | Submission | Execution | Result/read path |
|---|---|---|---|
| GitHub ingestion | `core/services/github_ingestion.py`; selected-repository preparation also enters through `core/services/career_input.py` | `workers/run.py` dispatches to `github_ingestion.process` | Existing owner-scoped ingestion status and source APIs |
| Repository analysis report | `core/services/repository_analysis.py`, from a completed personal ingestion | `workers/run.py` dispatches to `repository_analysis.process` | `api/routes/analysis.py`; report content requires `REPORT_READ` through the personal owner check |
| Retrieval indexing | `core/services/retrieval_indexing.py` | `workers/run.py` dispatches to `retrieval_indexing.process` | Existing owner-scoped retrieval index and search services |
| Durable investigation | `core/services/durable_investigation.py`, exposed by `api/routes/investigations.py` | `workers/run.py` dispatches to `durable_investigation.process` | Investigation status/history in `api/routes/investigations.py` and `api/routes/repository_workspace.py` |

The worker claims and recovers jobs through `core/services/job_queue.py`.
Compatibility `run_job`/`run_review_job` wrappers and `job_queue.direct` retain
personal-owner authorization. Public job and report routes remain personal-only.

## Migration 019 and durable scope

Alembic revision `019` follows `018`. It adds to `reviews`:

- `scope_kind` (`personal` or `workspace`),
- immutable `submitted_by_user_id` and `personal_owner_user_id`,
- `workspace_id`, `publication_id`, and `scope_repository_id`,
- a unique full publication/workspace/repository/profile/revision pin key used by
  the composite job foreign key.

Existing jobs are backfilled as personal. Submitter and personal owner are
derived from the existing profile owner; repository identity is derived from
the job's exact profile-bound revision. The migration preflights profile and
investigation relationships and refuses ambiguous legacy rows. It does not
infer workspace scope from profile associations, memberships, publications, or
default workspaces, and it preserves existing job and investigation IDs.

Constraints bind job revision, repository, and profile together; workspace
jobs, if inserted by a future authorized internal path, must identify an exact
publication pin and workspace membership identity. The database trigger
prevents changing job scope or job type after insert. Its only revision-binding
exception is one in-progress personal GitHub-ingestion job resolving its
previously unknown repository and revision. The trigger derives the personal
profile owner at insertion and rejects mismatched submitter/owner attribution.
`Investigation` has composite foreign keys back to the corresponding job
submitter and resource tuple.

Downgrade takes an exclusive lock on `reviews` and refuses when workspace-scoped
jobs exist. When only personal jobs exist, it removes the added scope contract;
if safe reversal cannot be established, use forward repair or restore a
verified backup. No persistent or Kubernetes database was migrated.

## Current-state authorization

`core/services/job_authorization.py` centralizes job and report checks.

- Personal access requires an active principal, personal scope, the original
  submitter and personal owner, and current ownership of the profile. A later
  profile transfer does not transfer historical job visibility to the new
  profile owner.
- Worker authorization re-reads active user, profile ownership, immutable job
  submitter/owner, job scope, and the current queue lease/token. Worker identity
  fences an attempt and does not replace the submitter's authority.
- Workspace job authorization is internal-only. It reuses the 3.4E publication
  resolver for current workspace membership, publication, owner status, and
  exact revision pin, then applies `JOB_READ` or `REPORT_READ`. Owners and
  Administrators may read allowed job metadata; Maintainers and Viewers are
  limited to jobs they submitted. Job management is always denied here.
- `workspace_job_metadata` returns an explicit metadata projection. It excludes
  request prompts, source content, generated answers, report bodies, and
  citations. Report content has a separate permission check and must be
  complete. No public workspace handler calls these internal workspace methods.

Unknown or inconsistent scope, inactive users, changed ownership, missing pins,
revoked publication, removed membership, and suspended workspaces fail closed.
No role snapshot, client-supplied workspace ID, authorization grant, or reusable
credential is stored as authority.

## Worker checkpoints and revocation

`workers/run.py` uses the existing queue claim, recovery, heartbeat, and lease
fencing. Every executor remains personal-only. Recovery terminally fails an
unauthorized job without a retry. The service paths revalidate at the following
boundaries:

- queue claim and recovery;
- job/resource loading;
- before GitHub fetch, embedding reservation/dispatch, or investigation
  provider work;
- after external/local computation and before persisting results;
- before result finalization and owner-scoped result reads.

Investigation journal writes and finalization recheck the current job authority.
If authorization changes, the fenced worker records `scope_changed`, clears any
result, marks the queue row failed with the non-retryable `authorization`
category, and commits both changes together. Cancellation remains terminal and
does not publish partial output. A stale token or expired lease cannot finalize;
queue recovery owns an expired attempt. Lease renewal is monotonic and cannot
shorten an already-valid lease.

No database locks are held across GitHub, embedding, provider, or analysis work.
An already-dispatched external request may finish after revocation, but a final
authorization failure prevents its result from being persisted or disclosed.
Shared hosted inference is disabled, and personal assessment consent/budgets are
not reused for workspace content.

## Reports, investigations, and activation boundary

Existing result bodies remain on their personal `Review` or `Investigation`
rows. Personal report reads require current owner authorization, and investigation
history filters to personal scope. Workspace scope fields preserve provenance
for future work, but this milestone does not create a workspace report, expose a
workspace report route, or run a workspace job. No workspace source, retrieval,
index, job, report, or MCP permission is externally activated.

Workspace publication/revision pins alone do not authorize worker execution or
hosted inference. MCP workspace enforcement and response-boundary checks remain
Phase 3.4G. Staged public activation remains Phase 3.4H and requires the complete
CI-equivalent backend suite and explicit approval.

## Verification

Verification ran on Python 3.13.18 against a disposable PostgreSQL 16 database
using `pgvector/pgvector:0.8.2-pg16`. The selected regression command covered:

- migration and PostgreSQL migration tests;
- career input and durable job/investigation tests;
- job scope authorization and GitHub ingestion;
- repository analysis, review/report services, indexing, keyword and semantic
  retrieval;
- MCP, workspace authorization, publication lifecycle, publication constraints,
  and retrieval isolation.

The selected test command was:

```text
python -m pytest -q -p no:cacheprovider --disable-warnings --tb=short \
  tests/integration/test_migrations.py \
  tests/integration/test_postgresql_migrations.py \
  tests/integration/test_career_input.py \
  tests/integration/test_durable_jobs.py \
  tests/integration/test_durable_investigation.py \
  tests/integration/test_job_scope_authorization.py \
  tests/integration/test_github_ingestion.py \
  tests/integration/test_repository_analysis.py \
  tests/integration/test_review_service.py \
  tests/integration/test_retrieval_indexing.py \
  tests/integration/test_keyword_retrieval.py \
  tests/integration/test_semantic_retrieval.py \
  tests/integration/test_mcp.py \
  tests/integration/test_workspace_authorization.py \
  tests/integration/test_workspace_publication_lifecycle.py \
  tests/integration/test_workspace_publications.py \
  tests/integration/test_workspace_retrieval_isolation.py
```

The final investigation rerun used the same options with
`tests/integration/test_durable_investigation.py` only. Static checks were
`ruff check --select E9,F63,F7,F82 --extend-exclude docs .`, Black `--check` on
the 22 changed Python files, `python -m compileall -q` on those files,
`python -m alembic heads`, and `python -m alembic upgrade head --sql`.

Result: **375 passed, 0 failed, 0 skipped**. The selection emitted 8,670
warnings; warning details were suppressed in the bounded test invocation. The
three initially reproduced failures (two revoked-scope cases and one absolute
deadline/lease case) passed after the fixes and were included in the final
selection. A separate Python 3.13 run of the durable-investigation module passed
24 tests.

The complete backend suite was not run for this milestone and remains mandatory
before the final Phase 3.4 PR. The live local Nomic retrieval-quality case is
also still excluded by the existing CI policy. Ruff correctness checks, Black,
Python compilation, Alembic offline SQL generation, and `git diff --check` are
recorded in the Phase 3.4F completion report.

Tests used synthetic GitHub transport, deterministic local providers, and the
disposable database. No Gemini, Qwen, Nomic, hosted embedding, live GitHub, or
production service request was made. The temporary verification containers and
network are removed after verification; existing containers, volumes,
Kubernetes resources, and databases remain untouched.
