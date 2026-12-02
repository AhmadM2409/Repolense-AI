# Phase 3.4C — Resource Authorization Core

**Status: implemented locally; workspace resource access remains disabled.** This
milestone adds typed scope inputs and a service-layer resolver. It does not add
routes, publication lifecycle mutations, retrieval changes, worker permissions,
MCP sharing, or shared access activation. Existing personal owner-only service
and route checks remain authoritative.

## Typed scope and decision contract

`core/services/resource_authorization.py` defines:

- `PersonalResourceScope`: repository ID and optional exact revision ID. Profile
  and owner identity are derived from the database.
- `WorkspacePublicationScope`: workspace, repository, publication, and exact
  revision IDs. It deliberately carries no owner, role, publication status, or
  permission grant supplied by the caller.
- `ResourcePermission`: allowlisted repository, index, retrieval/evidence,
  report, job, and MCP read actions projected onto the existing
  `WorkspacePermission` values and `ROLE_PERMISSIONS` matrix.
- Frozen personal authorization and internal publication-candidate contexts.

Unknown permission/scope values fail closed. Report generation cannot use this
resolver because it does not validate the required consent and budget contract.
MCP mutation is not in the allowlist. Job actions fail closed until a job-scoped
identity can distinguish each job's submitter and permitted Owner/Administrator
visibility. No permission or role matrix was added or changed.

## Resolution behavior

### Personal scope

The resolver queries current `User.is_active` and the joined
`User → Profile → Repository` ownership chain. If a revision is requested, the
same query requires its exact repository/profile relationship. A matching owner
receives a minimal frozen personal context. Missing or cross-user resource IDs
return 404; an inactive principal returns 401. No caller-supplied profile or
owner ID is accepted.

### Workspace publication candidate

The private candidate validator reads current requester activity, workspace
status/deletion state, active membership and role, repository/profile/resource
owner identity and owner activity, publication status and consent/approval
provenance, exact revision identity, and the publication's exact revision pin in
one database query. It rejects pending/revoked publications, incomplete consent
or approval provenance, inactive users, non-active membership/workspace,
disallowed roles, unpinned revisions, and cross-workspace/repository/profile
substitution. It returns a candidate description, **not** an access grant; it has
no callers in the application API, retrieval, worker, or MCP layers.

The candidate check verifies that an active publication has the required
consent/approval actor and timestamp fields and that schema actor references
remain valid. It cannot prove retrospectively that the recorded approver held
the Owner role when approval occurred; migration 018 treats those fields as
provenance, not authorization. Phase 3.4D must enforce active Owner approval in
the lifecycle transaction and record the audited action. This limitation cannot
enable access here because every workspace request remains denied by the public
resolver.

The externally callable `authorize_resource` deliberately returns the same
non-enumerating 404 for every workspace scope, including a fully valid candidate.
It first rejects inactive principals. Thus a manually inserted active publication
cannot reveal or authorize another user's repository through this service. No
existing route calls it, and no owner-only route was modified.

Future publication writes must lock Workspace → Memberships in deterministic
user-ID order → Publication → resource/revision rows, revalidate current consent,
membership, owner activity and state under lock, then persist state and audit in
one transaction. Phase 3.4C adds no write path or authorization cache.

## Policy discrepancy requiring approval before future policy changes

The Phase 3.4A/approved RBAC contract scopes `JOB_READ` to all jobs for Owners and
Administrators and only the submitter's jobs for Maintainers and Viewers; it
scopes Maintainer job management/cancellation to the submitter's own jobs. The
existing Phase 3.3A `ROLE_PERMISSIONS` matrix expresses these as broad role bits
and does not encode per-job ownership. Phase 3.4C preserves that matrix unchanged
and denies job actions in the repository/publication resolver because it receives
no job identity. Phase 3.4F must add durable job scope and implement the approved
ownership filter. Any change to the existing role matrix needs owner approval
before implementation. No job access is activated here.

The matrix includes `REPORT_GENERATE` for multiple roles, but this resolver denies
generation to avoid bypassing explicit inference consent and budgets. Hosted
inference and model generation remain disabled for shared data. The report
permission also does not by itself authorize a report record; 3.4F must scope
report IDs and content to a verified job/publication context.

## Phase 3.4B timeout investigation

The earlier broad Phase 3.4B selection reported 99 passed and two timeouts:

- `test_administrator_cannot_escalate_or_manage_admins`
- `test_repair_racing_transfer_and_concurrent_last_owner_mutations`

Both passed when run alone. A later isolated Python 3.13/PostgreSQL run with
`--durations=5` passed **2 tests in 3.87s**. The Administrator test's call phase
took 0.84s; the concurrency test's call phase took 0.27s. Its earlier trace timed
out opening an asyncpg connection before the workspace-row locking query ran, so
it did not demonstrate a deadlock. The earlier broad run's PostgreSQL logs showed
checkpoint writes taking roughly 210–267 seconds. These results support transient
host I/O/database-gateway contention, not a reproducible application lock defect.
No lock-wait snapshot was captured at the moment of failure, so lock contention
cannot be ruled out categorically.

During Phase 3.4C, the focused selection reported **125 passed and one fixture
teardown error**: an asyncpg gateway connection timeout while dropping the
disposable schema for the existing removed-membership authorization case. That
case passed alone in **1.71s** (0.91s setup, 0.15s call, 0.05s teardown). The
resolver, schema, RBAC, repository, retrieval, report, worker and MCP assertions
in the selection passed. This is recorded as an environmental test-run error,
not relabeled as a clean batch pass.

## Verification

Python 3.13 and disposable PostgreSQL 16 + pgvector:

- New pure policy/provenance tests: **58 passed**.
- New resolver unit and PostgreSQL integration suites together: **74 passed**
  (58 unit and 16 PostgreSQL resolver cases).
- Focused combined unit/integration and existing authorization regression
  selection: **125 passed, one PostgreSQL fixture teardown error**; the specific
  affected legacy membership case passed separately (**1 passed**).
- The selection included the new PostgreSQL resolver tests, Phase 3.3 RBAC API
  and permission regressions, Phase 3.4B publication constraints, existing
  repository/profile ownership, keyword and semantic retrieval, Q&A/evidence,
  indexing, durable-worker cancellation, and MCP authorization checks.
- Earlier Phase 3.4B focused schema/migration selection: **26 passed**. The
  Phase 3.4C broad selection also exercised that publication test module.
- Ruff and Python compilation passed. Black and `git diff --check` are recorded
  in the completion report/status.
- No live Gemini, Qwen, Nomic, embedding, GitHub, or other external inference
  calls were made. No migration or production database was changed.

The full backend suite was not rerun; it remains required before the combined
Phase 3.4 pull request.

## Deferred work

- **3.4D:** consent/Owner approval mutations, publication/revocation APIs, and
  scoped catalog/canonical source reads.
- **3.4E:** index, BM25, vector, hybrid/RRF, evidence and citation isolation.
- **3.4F:** durable job context, job/report ownership, worker revocation and
  inference consent/budget boundaries.
- **3.4G:** MCP authorization through the shared resource resolver.
- **3.4H:** complete cross-tenant security integration and staged activation.

No sharing is enabled until every applicable isolation milestone and final
security gate passes and activation is separately approved.
