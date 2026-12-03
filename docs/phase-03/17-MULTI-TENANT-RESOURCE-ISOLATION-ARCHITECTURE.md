# Phase 3.4A–3.4B — Multi-Tenant Resource Isolation Architecture and Schema

**Phase 3.4A: complete. Phase 3.4B: schema implemented locally at Alembic revision
018.** No publication API, resource authorization, permission activation, or shared
resource access is enabled. The verified architecture baseline is main commit
`530691c620033fe99959e24f5f02534c97857c35` (Phase 3.3C merge). Personal resource
ownership remains mandatory until later isolation milestones are separately tested
and access activation is approved.

## 1. Current resource and authorization inventory

| Resource | Current identity / constraints | Creation and read path; current authorization | Workspace state today |
|---|---|---|---|
| User and profile | `core/models/user.py::User`; `core/models/profile.py::Profile`; `Profile.user_id → users.id`; `uq_profiles_id_user`. | `api/middleware/auth.py::get_current_user` rechecks active user. `/profiles` routes call `core/services/profile_service.py::get_profile`; profile mutations are owner-scoped. | No tenant field on Profile. |
| Workspace and members | `core/models/workspace.py::{Workspace,WorkspaceMembership,WorkspaceProfile,WorkspaceAuditEvent}`. Membership unique `(workspace_id,user_id)` with role/status checks. | `/workspaces` is served by `api/routes/workspaces.py`; `workspace_authorization.authorize_workspace_permission` reads current user, workspace, role, and membership status. Mutations use `workspace_lifecycle` and transactional audit rows. | Workspace membership authorizes workspace administration only. Resource permissions in the matrix are rejected. |
| Workspace/profile association | `WorkspaceProfile` unique by `profile_id`; composite FKs bind `(workspace_id,user_id)` to `(workspaces.id,workspaces.created_by)` and `(profile_id,user_id)` to `(profiles.id,profiles.user_id)`. | Created by registration/profile provisioning and the guarded backfill path. | Association metadata is restricted to profiles whose user is immutable workspace `created_by`; it is not a shared-profile or resource-access grant. Do not reinterpret it as workspace ownership. |
| Repository and revision | `core/models/repository.py::{Repository,RepositoryRevision}`. Repository has required `profile_id`; identity unique `(profile_id,provider,full_name)`. Revision has `(repository_id,profile_id)` composite FK and immutable commit SHA. | `api/routes/repository_workspace.py`; `repository_catalog.repositories/revisions`; creation by `github_ingestion` and `source_service.register_revision`. Access joins `Profile.user_id` to the active caller. | No workspace ID. Repository and revision access is personal/profile-scoped. |
| Ingestion, source, and chunks | `IngestedSource.profile_id`, optional revision/path; composite revision/profile FK. `SourceChunk` binds source/profile and has unique chunk position. | `/repository-ingestions` in `api/routes/ingestion.py`; `github_ingestion` validates profile ownership; `source_service` checks owner and exact revision/source/chunk relationships. | No workspace ID. Canonical text is reachable only through owner-scoped paths. |
| Retrieval indexes and vectors | `RetrievalIndex` carries profile, revision, ingestion, job, config and manifest identity. `ChunkEmbedding` composite FKs bind index, revision, profile, configuration, source, and chunk. | `/retrieval-indexes` in `api/routes/retrieval.py`; `retrieval_indexing.submit/status/process`; semantic SQL in `semantic_retrieval`; hybrid composition in `hybrid_retrieval`. | Index rows and vector search are profile/revision-scoped; no workspace filter exists. Vectors are persisted; keyword ranking itself is computed from canonical snapshots and does not persist a cache. |
| Search, RAG, evidence | `Finding` and `Evidence` use composite review/profile, source/revision/profile, and review/revision/profile FKs. | Search APIs in `api/routes/search.py`; Q&A in `api/routes/questions.py` and `repository_qa`; `keyword_retrieval._scope/_snapshot`, semantic `generations/view/distances/search`, and hybrid `search` enforce active user/profile/repository/revision scope. Canonical source/evidence reads use `source_service`. | No workspace scope; model prompts are downstream of server-side retrieval. A model is never an authorization boundary. |
| Deterministic reports and jobs | `Review` is both report record and durable queue row; it has `profile_id`, optional `revision_id`, `job_type`, status, attempts, lease, execution token, and result fields. Composite FKs bind revision/profile. | `/analyses`, `/reviews`, `/jobs`; `repository_analysis._owned_job/report`, `review_service.get_review/list_reviews`, and `job_queue.owned/cancel` scope through `Profile.user_id`. | One existing queue; no workspace/job owner context is persisted. Reports remain profile-owner-only. |
| Durable investigation | `Investigation` links review, user owner, repository, revision and profile; FK to the same review/revision/profile tuple. Stores request, state, snapshot digest, events/results. | `/repositories/{repo}/revisions/{rev}/durable-investigations`; `durable_investigation.owned/status/process`. Revalidates user/profile ownership and snapshot digest. | No workspace ID. Saved replay events are per-investigation state, not a cross-tenant cache. |
| Career inputs, assessments, roadmaps | `CareerInput` has owner and profile; `CareerAssessment.owner_id`, `input_id`, `profile_id`; `CareerRoadmap` links to assessment and source signature. Selections pin job/revision/profile with composite FKs. | `api/routes/career.py`, `career_matching.py`, `career_roadmap.py`; `career_input.owned`, `career_assessment.current`, and `career_roadmap.parent_scope` revalidate owner and canonical citation scope. | These records are personal career data. Sharing a repository snapshot must not share its owner's job description, assessment, budget, matches, or roadmap. |
| Workers | `workers.run.execute` dispatches Review job types. `job_queue.Attempt` stores job/user/worker/token; `checkpoint` checks active user and `Profile.user_id`; each processor rechecks owner/resource/snapshot around external work and persistence. | Independent worker claims a leased row, fences writes by execution token and revalidates current state. | No workspace context; stored `user_id` is personal owner context, not a future workspace grant. |
| MCP | `repolens_mcp.auth.principal` decodes the process token and calls `require_active_user`; `server.serve` revalidates before and after each tool. Tools are list repositories, list revisions, search source, read source excerpt. | `repolens_mcp/tools.py::execute` delegates to owner-scoped catalog and keyword retrieval. | Read-only and owner-scoped. No workspace context or mutation tool exists. |
| Cache and derived artifacts | No general Redis/process-wide result cache was found. Durable investigation replay data is persisted in `investigations.state/final`, keyed by step-local event names and tied to a snapshot digest. Index/vector artifacts are persisted in `retrieval_indexes` and `chunk_embeddings`. | Every replay re-loads and validates the owner-scoped canonical snapshot before reconstructing excerpts. | Any future cache must include access scope and content/version identity; cache hits must never bypass live authorization. |

Key constraint: most resource tables do not store a workspace ID. They are not
tenant-safe merely because their parent profile has a `WorkspaceProfile`
association. Current effective authorization is User → Profile → Repository /
Review / Source, with composite FKs preserving profile and revision consistency.

## 2. Recommended tenancy model

Preserve two disjoint access paths:

1. **Personal:** current `Profile.user_id` ownership remains the sole authority.
   Personal resources are private by default and never become shared because a
   profile is associated with a workspace or its user joins a workspace.
2. **Workspace publication:** an explicit, auditable workspace publication points
   to an existing repository and a finite set of immutable repository revisions.
   It grants workspace members a scoped view of those revisions only. It does not
   publish the owner's Profile, resume, other repositories, private career data,
   or unselected/future revisions.

For the first implementation, recommend **Option A: explicitly publish selected
existing personal repository snapshots into a workspace**. Require affirmative
consent by the Profile/Repository owner and acceptance by a workspace Owner (or
another role only if approved). Treat the publication as a distinct workspace
resource and keep the underlying personal resource owner-scoped. Do not mutate an
existing Repository's scope in place and do not copy or re-parent its Profile.
Selected revision pins avoid silently sharing future ingestion results; each new
revision needs a new explicit publication action.

| Option | Benefits | Risks / cost | Decision |
|---|---|---|---|
| A. Publish an existing personal repository snapshot | Reuses verified source bytes and canonical revision IDs; minimal backfill; personal ownership remains intact; explicit consent is auditable. | Every read/search/job must prove an active publication for the exact workspace, repository, and revision. Owner deletion/withdrawal and publication lifetime need policy. | Recommended first cut. |
| B. Create a separate workspace-owned repository copy | Strong independent workspace lifecycle and no personal owner dependency. | Duplicates content, revisions, indexes and provenance; copying canonical evidence changes IDs; requires a new workspace ingestion/ownership model and significantly more schema. | Defer unless product requires workspace resources to outlive the source profile. |
| C. Support A and B | Covers both collaboration and independent team repositories. | Two creation and deletion semantics, more parent-child scope combinations, larger test and migration surface. | Possible later, but do not bundle into first release. |

This recommendation makes the workspace resource the **publication record**, not
the Profile. Joining a second workspace creates no access until a distinct
publication exists in that workspace. The underlying repository remains visible
to its original owner through existing routes even if it is not published.

### Lifecycle semantics to implement

- Users may belong to multiple workspaces; every request selects one exact
  workspace context and current membership is checked for that context.
- Leaving, suspension, or removal revokes that user's workspace access on the
  next authorization transaction; it does not delete personal data or grant
  access through another workspace.
- Suspending a workspace denies all workspace publication reads and jobs; it
  does not revoke the source owner's personal access.
- Revoking/unpublishing a repository immediately denies subsequent workspace
  reads. It cancels pending workspace jobs, prevents running jobs from
  publishing, and hides/de-authorizes workspace reports and citations derived
  from it. It does not delete the owner's source snapshot or personal indexes.
- Publication pins are immutable. Transfer between workspaces/scopes is not an
  in-place ID or owner change: create a separately consented target publication
  and revoke the old one in an audited transaction.
- Workspace soft deletion revokes publications and jobs while preserving audit
  history. Hard purge requires retention, legal-hold, and child-reference checks.
- If a repository owner leaves the workspace, other current members retain only
  the already approved published revisions; the former member loses membership
  access. Owner revocation and workspace unpublishing are separate operations.
  Owner deactivation is fail-closed: a future resource resolver must deny
  publication access while its resource owner is inactive. No account-deactivation
  or deletion API is introduced by Phase 3.4B; future lifecycle paths must
  coordinate publication suspension/revocation and audit in the same operation.

## 3. Schema and migrations

The current Alembic head is 018. Migration 018 is additive: it creates publication
and revision-pin tables and adds a unique key needed for a tenant-consistent
composite foreign key. It creates no publication rows, so no existing repository
or revision becomes shared.

Before workspace jobs, a later additive migration must add durable job
authorization context and backfill all existing jobs as personal-only. RLS is
deferred and is not a substitute for application authorization.

### Migration 018: publication and revision-pin records

`workspace_repository_publications` columns:

| Column | Contract |
|---|---|
| `id` | UUID primary key. |
| `workspace_id` | NOT NULL FK to `workspaces.id`; restrict hard delete. |
| `repository_id`, `profile_id` | NOT NULL, FK `(repository_id,profile_id)` to `repositories`; retain owner provenance. |
| `resource_owner_id` | NOT NULL, composite FK `(profile_id,resource_owner_id)` to `profiles(id,user_id)`. Must equal the current repository profile owner at publication. |
| `published_by_user_id`, `approved_by_user_id`, `revoked_by_user_id` | Publisher is a NOT NULL user FK equal to `resource_owner_id`; approver and revoker are nullable user FKs required by their lifecycle state. A DB constraint cannot prove current user, membership, or role authorization. |
| `status` | `pending`, `active`, or `revoked`; CHECK and paired activation/revocation timestamps. No active authorization depends solely on this value: user, workspace and membership are re-read. |
| `consented_at`, `approved_at`, `revoked_at`, `created_at`, `updated_at` | timezone-aware timestamps. `consented_at` is required with no database default so a future owner-consent operation must supply it explicitly. Audit transitions in `workspace_audit_events`; preserve revoked rows. |

Constraints: FK `(repository_id,profile_id)` to `repositories(id,profile_id)`;
composite FK `(profile_id,resource_owner_id)` to `profiles(id,user_id)`; user and
workspace FKs; publisher-equals-owner CHECK; lifecycle state/timestamp CHECKs;
unique `(id,workspace_id,repository_id,profile_id)` for child pins; and a partial
unique index on `(workspace_id,repository_id)` while status is pending or active.
Indexes cover workspace/status/created time, repository/profile/status, owner/status,
and approver/status. No mutable membership-status FK is used. Future audit events
must capture actor, operation, affected IDs, exact revision SHA, consent and
approval transitions without source text or credentials.

`workspace_repository_revision_pins` stores `publication_id`, `workspace_id`,
`repository_id`, `profile_id`, `revision_id`, and `created_at`. Its primary key is
`(publication_id,revision_id)`; composite FKs bind the complete publication tuple
and `(revision_id,repository_id,profile_id)` to the revision. Migration 018 adds
the required unique key on `repository_revisions(id,repository_id,profile_id)`.
Unique `(workspace_id,repository_id,revision_id)` prevents duplicate scope pins;
an index supports workspace/revision/repository lookup. Commit SHA is derived by
joining to the immutable revision row, not duplicated in the pin.

PostgreSQL triggers reject pin UPDATE and DELETE. Pin INSERT locks and checks the
parent publication, allowing additions only while it is pending or active. This
serializes pin creation against revocation and prevents a post-revocation insert.
It does not authorize the inserting actor: future services must authenticate,
recheck consent/Owner approval and current state, lock workspace and publication
in the established order, and write audit events in the same transaction.

No historical publications are backfilled. All existing repositories remain
personal. Workspace/profile associations are not converted into publications.
Migration 018 was verified against clean and populated legacy schemas; new tables
were empty after both upgrades. Empty-layer downgrade to 017 succeeds. Downgrade
refuses when publication or pin rows exist, preserving those records for forward
repair or verified backup restoration.

### Later job authorization context migration (not implemented)

Before workspace indexing or report jobs, add one immutable `job_access_context`
row per applicable durable job (or equivalent explicit columns/table), including
`job_id`, `scope_kind` (`personal`/`workspace`), `submitted_by_user_id`,
`workspace_id` nullable, `publication_id` nullable, `repository_id`,
`revision_id`, and creation timestamp. CHECK exactly one scope. Composite FKs tie
the row to the Review and, for workspace jobs, the pinned publication/revision.
Never persist a role or reusable “authorized” boolean. Backfill existing jobs as
personal using Profile ownership; validate every row before making the context
required. Do not assign old jobs to a workspace.

### Optional RLS migration

Evaluate PostgreSQL Row-Level Security after service filtering is implemented,
not as a substitute. RLS can help catch accidental missing predicates on
publications, pins and workspace-scoped result rows. A custom session GUC alone
is not protection against a compromised application role that can set it.
Policies need transaction-local context set by trusted code, `FORCE ROW LEVEL
SECURITY`, a non-owner application/worker role without `BYPASSRLS`, and a
separate restricted migration/maintenance role. With async SQLAlchemy pooling,
use transaction-local settings (`SET LOCAL`/`set_config(..., true)`) in every
transaction and clear by commit/rollback; never use connection-persistent
`SET`. Test connection reuse, rollback, worker execution and migrations. Review
RLS performance against vector and source queries before activation.

### Upgrade and downgrade safety

Deploy expand → validate/backfill personal job contexts → deploy compatible code
→ enable workspace paths only after the complete gate. Validate orphan counts,
publication owner attribution, pin SHA/repository consistency, job context
coverage, and absence of implicit grants. Downgrades are allowed only if the
new tables contain no publications/jobs and all new columns can be safely
reversed. Otherwise refuse downgrade; recover by forward repair or verified
backup restoration, never by deleting publication/audit history to force rollback.

## 4. Authorization architecture and RBAC integration

`core/services/workspace_authorization.py` already has an immutable
Owner/Administrator/Maintainer/Viewer matrix. Resource permissions
(`REPOSITORY_READ`, `INDEX_REINDEX`, `RAG_SEARCH`, `CANONICAL_EVIDENCE_READ`,
`REPORT_READ`, `REPORT_GENERATE`, `JOB_READ`, `JOB_MANAGE`, `MCP_READ`) are
descriptive future policy and are explicitly rejected by
`authorize_workspace_permission` today. Do not loosen that guard as a shortcut.
MCP mutation stays denied for all roles.

Phase 3.4C implements a separate resolver in
`core/services/resource_authorization.py`, not a route-only check. Typed immutable
scope inputs distinguish personal resources from exact workspace publication and
revision candidates. Personal authorization resolves current active User → Profile
→ Repository ownership, with an optional exact RepositoryRevision check. The
private workspace candidate validator loads current user/workspace/membership,
profile/repository owner, publication, revision and pin relationships in one
database query; it does not trust caller-supplied owner, role, status, or consent.
Candidate validation is not an access grant. The externally callable resolver
returns a non-enumerating denial for every workspace scope, even if its candidate
is otherwise valid. No route uses that externally callable resolver to grant
workspace content access, and no legacy owner-only check was changed. Candidate
validation by itself checks approval fields and actor
references; it does not retrospectively prove the approver held the Owner role
at approval time. Phase 3.4D now enforces that role in the audited approval
transaction, and its internal canonical-read service requires matching consent,
approval, and revision-pin audit events. Older publication rows without that
provenance fail closed. This remains an internal candidate path only; the
external resolver continues to deny workspace scope.

The approved role matrix is reused from `workspace_authorization.ROLE_PERMISSIONS`;
no second role matrix was introduced. Report generation is denied by this core so
it cannot bypass consent/budget-aware services, and MCP mutation is absent from
the allowlist. Job actions are also denied here because the repository/revision
scope has no job identity; job ownership semantics are implemented with durable
job scope in 3.4F. See the
[Phase 3.4C report](19-RESOURCE-AUTHORIZATION-CORE.md) for the
permission-definition discrepancy and its safe deferral.

- **Workspace permission:** action on the workspace object (metadata, members,
  configure, audit, transfer). Phase 3.3A/B applies.
- **Resource permission:** action on one repository/revision/report/job inside
  one active scope, evaluated against current RBAC plus the requested operation.
- **Individual ownership:** existing `Profile.user_id` and service-level owner
  predicates. This remains sufficient for personal scope and mandatory there.
- **Publication consent:** distinct owner approval to expose selected repository
  revisions plus workspace approval. It is not a role and cannot be inferred
  from membership, profile association, repository discovery, or a previous
  consent to send data to a model provider.

For legacy requests without workspace context, retain the existing owner-only
path. For requests with workspace context, require an exact active publication
and permission; never fallback to personal ownership or another workspace when
the requested workspace fails. Return non-enumerating 404s for absent/unavailable
resources. Mutations lock Workspace → Memberships sorted by user ID → publication
and resource rows in stable ID order; revalidate under the locks and commit state
plus audit atomically. Reads must scope in SQL, not fetch broadly then filter in
Python. Never cache a membership or permission decision.

The reserved role matrix from Phase 3.3A remains policy intent, not current
access:

| Future action | Owner | Administrator | Maintainer | Viewer |
|---|---:|---:|---:|---:|
| Read published repository/revision | ✓ | ✓ | ✓ | ✓ |
| Create/import publication | ✓ | ✓ | ✓ | — |
| Revoke/delete publication | ✓ | ✓ | — | — |
| Build/rebuild index | ✓ | ✓ | ✓ | — |
| Search/RAG and canonical evidence read | ✓ | ✓ | ✓ | ✓ |
| Read reports | ✓ | ✓ | ✓ | ✓ |
| Generate reports | ✓ | ✓ | ✓ | — |
| Read jobs | all | all | own | own |
| Manage/cancel jobs | all | all | own | — |
| MCP read | ✓ | ✓ | ✓ | ✓ |
| MCP mutation | — | — | — | — |

An affirmative check in this matrix never bypasses a publication, revision,
resource ownership, consent, or canonical evidence check.

## 5. Repository and retrieval isolation

Every operation begins by resolving the requested personal or workspace access
context. The database query then uses that context before selecting content:

1. Repository list/detail joins publication → repository → profile → workspace
   membership and filters by the exact requested workspace and active status.
   Personal listing continues filtering `Profile.user_id = principal`.
2. Revision/source/chunk reads additionally join the exact revision pin and
   verify repository/profile/commit SHA equality. Guessed UUIDs do not bypass
   the join.
3. Index creation is allowed only for a pinned revision. Existing vector tables
   use profile/revision/config keys; vector SQL must add the exact publication
   scope predicate **before** distance ordering and LIMIT, never search globally
   then filter results. Hybrid BM25 and vector candidate sets must share one
   verified snapshot/access context before RRF.
4. Canonical source, chunk, evidence and citation validation re-resolves current
   access and verifies source ID, chunk ID, repository, revision, SHA, path, and
   line text before response serialization. Model-produced citation IDs are
   untrusted references, never authority.
5. Workspace Q&A/investigation/report input assembly must be built only from
   the authorized pinned revision set. Owner's unrelated profile documents,
   private assessment snapshots, other workspace publications, and unpinned
   revisions are excluded before model context construction.
6. Stored report reads validate both the job's access context and every
   supporting evidence reference. A revoked pin or membership makes later reads
   inaccessible; old JSON result fields cannot retain a bypass.

IDs are not tenant boundaries. Every join must include scope identity. Tests must
mutate one foreign key at a time and verify the database rejects mismatched
workspace/repository/profile/revision relationships. A workspace ID supplied in
an API request is context selection only; it cannot create a grant.

No cross-tenant cache may be introduced without review. If caches are later
needed, keys must include scope kind/ID, workspace ID where applicable,
publication ID/version, repository and revision SHA, snapshot digest, retrieval
configuration/model identity, and relevant authorization epoch. Authorization
must still be checked on every hit. Revocation invalidates scope-specific derived
results. Existing persisted embeddings stay profile/revision/config-bound and
must only be selected through the live scope join.

## 6. Jobs, workers, and revocation

Job authorization is checked at submission, claim, each resource read, before
external/model dispatch, after the call, before result persistence/publication,
and when a result is read. A stored submitter or workspace ID is descriptive
context, not a capability. No role snapshot or reusable authorization token is
persisted.

Workers load the durable job context and resolve current user, membership,
workspace, publication, revision, and permission at each checkpoint using the
existing Review lease/execution-token fencing. Release database locks before
network/model calls. Before dispatch and after return, revalidate the same
publication/revision and current scope. If authorization changed during a call,
discard output, publish no evidence/report, mark the job canceled or
authorization-revoked, and make it unavailable through the old scope. Subsequent
requests after membership/publication revocation are denied. Already delivered
bytes and an in-flight response cannot be recalled; define revocation as taking
effect for new authorization transactions and prevent later result publication.

Cancellation uses existing durable cancellation semantics; workspace/member
removal should request cancellation of matching pending/processing jobs in the
same controlled lifecycle flow or through a transactional outbox if work spans
large batches. Tests race membership/publication revoke with claim, provider
dispatch boundary, checkpoint, persistence, and result retrieval. Current
`workers/run.py`, `job_queue.Attempt`, and `job_queue.checkpoint` are
profile-owner-only; they must not be changed to trust a stored workspace ID.

## 7. MCP isolation

Keep `repolens_mcp.auth.principal`'s active-user check and per-invocation
revalidation. Introduce workspace context as an explicit tool argument only
when a read tool needs it. Resolve current membership and the exact publication
and revision pin through the same resource-access service as HTTP; do not create
a separate MCP authorization policy. Apply source/query filters before returning
content, revalidate before response serialization, and retain existing result
size/path safety checks. Omitted workspace context preserves current personal
owner-only behavior. Invalid/substituted workspace IDs return non-enumerating
errors. No mutation tools, ingestion tools, or administrative tools are enabled.

## 8. Threat model and required tests

| Threat | Mitigation | Verification |
|---|---|---|
| Cross-workspace leakage / guessed IDs | Exact workspace-publication-revision joins in every query; non-enumerating 404. | Two workspaces share different pins; swap workspace/repository/revision/source/chunk/report/job IDs in API, service, vector and MCP calls. |
| Horizontal privilege escalation / Administrator overreach | Current 3.3A/B allowlist plus separate resource permissions; no role from request data. | Every role × resource permission matrix, self/other workspace substitutions, admin delete/create limits. |
| Stale token or revoked membership | Re-read User and Membership each request and at job checkpoints; no auth cache. | Reuse same JWT after demotion, suspension, removal, deactivation; read and mutation fail after committed state change. |
| Personal resource implicitly shared | No historical backfill of publications; profile association is not a grant. | Upgrade populated DB; assert zero publication rows and unchanged owner-only API outcomes. |
| Inconsistent joins / revision confusion | Composite FKs include publication, repository, profile and revision; immutable SHA validation. | Direct insert mismatch tests for each tuple and repository/revision SHA. |
| Unscoped vector search / RRF contamination | Scope SQL filters before vector distance/limit; both hybrid legs share snapshot. | Seed near-identical vectors across users/workspaces and assert excluded neighbors never enter candidates or fused results. |
| Cache contamination / stale derived output | Scope-aware keys; live auth on cache hit; invalidate on revoke. | Same query/data IDs in two workspaces; revoke between cache fill and hit. |
| Citation/report leakage | Resolve canonical sources under access context; verify revision SHA, path, line quote and scope on read. | Forge report references, reuse foreign source/chunk IDs, revoke pin after report creation. |
| Worker race / stale authorization | Durable scope context contains no privilege; checkpoints before/after provider and publication; fencing retained. | Race revoke with claim, external dispatch, persistence and result read; no post-revocation result becomes visible. |
| Membership removal vs transfer/publication mutation race | Established workspace-first lock order; lock memberships/publications in sorted stable order; atomic audit. | PostgreSQL concurrency tests with independent sessions and bounded timeouts. |
| Legacy missing association / partial migration | No implicit grants; preflight counts and transactional expand/backfill; forward repair for ambiguous rows. | Empty/populated upgrade, injected failure/rollback, orphan query, idempotence, downgrade refusal on active data. |
| Privileged SQL or RLS bypass | Least-privilege DB roles; RLS only defense-in-depth; separate owner/migrator role. | Verify app/worker roles lack table ownership/BYPASSRLS; test RLS across reused pooled connections. |

## 9. Migration and compatibility plan

- Preserve `Profile.user_id`, existing profile IDs, repository/revision/source
  IDs, canonical evidence, and owner-only route contracts. No existing private
  record is published during migration.
- Use additive nullable/new tables first. Validate all historical rows before
  any `NOT NULL` or uniqueness change; do not infer tenant from workspace creator
  unless a verified relation exists.
- Backfill only personal scope if a later schema requires it; derive from the
  profile owner and assert one consistent owner chain. Never backfill workspace
  publications. Existing jobs get personal context only.
- Gate all new workspace parameters behind authorization code that fails closed.
  Old route signatures continue to execute the personal-owner path.
- Downgrade publication/job schema only when the new scope tables are empty and
  no report/job depends on them; otherwise refuse. Recovery is forward repair or
  verified backup restore.
- Any policy that reassigns/retains resources on account deletion or moves a
  resource across owners is an explicit operator/product decision, not a
  migration default.

## 10. Implementation milestones

| Milestone | Objective / likely files | Migration and tests | Shared access enabled? / rollback |
|---|---|---|---|
| 3.4A Architecture (this record) | Inventory, scope model, policies, threat/test plan. | None. Static review and link checks. | No. Documentation-only commit. |
| 3.4B Scope schema | `core/models/workspace_repository_publication.py`, repository revision unique key, Alembic 018, and schema/audit documentation. | PostgreSQL clean/populated upgrade, empty tables after migration, composite FKs, concurrent partial uniqueness, pin immutability, post-revocation insert denial, downgrade guards. | Complete locally. No shared access; downgrade only while publication tables are empty. |
| 3.4C Resource authorization core | `core/services/resource_authorization.py`; typed personal/workspace publication scopes; current-state candidate validation. | Unit + PostgreSQL tests for owner resolution, publication/pin identity, stale state, matrix projection and non-enumerating denial; no route integration. | Complete locally; shared access remains denied and legacy owner-only checks remain in force. |
| 3.4D Publication lifecycle and internal canonical reads | `api/routes/workspace_publications.py`, `core/services/workspace_publication.py`, `api/main.py`, the existing audit projection. No catalog, ingestion, or personal repository route is widened. | PostgreSQL tests for consent, Owner approval, revision pins, revocation, current-state authorization, audit rollback, concurrency, and exact canonical source resolution. | Implemented locally, but no shared content access is enabled. Routes expose lifecycle metadata only; canonical source resolution is service-only and the public workspace resolver still denies access. |
| 3.4E Index and retrieval isolation | `retrieval_indexing.py`, `keyword_retrieval.py`, `semantic_retrieval.py`, `hybrid_retrieval.py`, schemas/routes; add only proven indexes/FKs. | Cross-workspace vector/BM25/RRF fixtures, citation integrity, configuration and scope identity, no unfiltered candidate. | Implemented locally; scoped retrieval and canonical reads remain internal, with public workspace content access disabled pending staged activation. |
| 3.4F Jobs, reports, investigations | `Review` job context model, `job_authorization.py`, `job_queue.py`, `workers/run.py`, ingestion, analysis, indexing, and durable investigation services. | Implemented at migration 019; PostgreSQL migration, scope integrity, owner-only compatibility, current-state authorization, worker revocation, and report-read tests. | Implemented locally, not activated. Public jobs/reports remain personal-only; workspace execution and shared inference are denied. |
| 3.4G MCP read isolation | `repolens_mcp/auth.py`, `authorization.py`, `server.py`, `tools.py`. | Tool discovery/invocation, personal-owner authorization, internal publication-candidate validation, substituted IDs, revocation during invocation, and response serialization. | Implemented locally: existing personal-owner-only tools remain available. Workspace candidate validation is internal only; externally reachable workspace reads and mutation remain disabled. |
| 3.4H staged activation | Feature-flag/config and operations docs; no broad refactor. | Full backend + frontend + PostgreSQL migration suite, RLS/pool tests if adopted, audit and rollback drill. | Yes, only after explicit approval and all acceptance checks; disabling flag restores deny-by-default. |

Keep each milestone in a separate commit on the Phase 3.4 branch for the planned
single final pull request. Do not enable workspace access in the schema or
authorization-core milestones.

## 11. Acceptance strategy

For each resource class, test both the HTTP route and direct service entry point
for personal owner, same-workspace member, different-workspace member, pending,
suspended, removed, inactive user, guessed ID, missing association and revoked
publication. Verify no workspace role can read the owner's Profile, resume,
other repositories, career input/assessment, or another workspace's source.
Database tests must assert each composite FK and unique constraint using actual
PostgreSQL 16 + pgvector, not only SQLite. Concurrency tests use independent
connections and time-bounded operations. Add worker/MCP tests at their respective
milestones. Run the existing owner-only suite unchanged at every stage and the
CI full backend suite before any access activation.

## 12. Approved policies and remaining decisions

The owner approved the following Phase 3.4 direction:

1. **Publication model:** use explicit publication of existing personal
   repositories at selected immutable revisions (Option A). Do not support
   workspace-owned imports in the first release and do not backfill historic
   repositories as shared.
2. **Consent and approval:** repository-owner consent and active workspace Owner
   approval are separate recorded operations. The same person may perform both
   only when they are both the resource owner and an active Owner of the target
   workspace. Only active Owners approve. The resource owner may revoke their
   publication; an active workspace Owner may also revoke it.
3. **Account lifecycle:** inactive resource owners fail closed in any future
   workspace resource resolver. No deactivation or deletion API is added here;
   future lifecycle operations must suspend/revoke publications and record audit
   atomically. Membership removal does not silently transfer repository ownership.
4. **Revocation and retention:** revocation denies future publication-derived
   access and does not erase audit history. No physical deletion or automatic
   purge occurs without an approved retention policy. Derived shared reports must
   be hidden after revocation; retention of their underlying data remains a
   separate policy decision.
5. **Inference and budgets:** publication does not consent to hosted inference.
   Shared-data inference is disabled; personal assessment consent or budgets must
   not be reused. A separate consent and budget owner are required before enabling
   shared model processing.
6. **Jobs and reports:** job visibility and report-content permissions remain
   separate. Future workers must revalidate current authorization. The exact
   operations available to Owners/Administrators after a submitter loses access
   must be settled before the job milestone.
7. **RLS:** deferred. Application authorization remains mandatory; no caller-set
   session variable is trusted. Any later RLS adoption requires isolated database
   roles and verified pooled-connection behavior.
8. **Deletion:** no physical publication purge is implemented. Workspace and
   data retention, export, legal hold, and hard-purge rules remain to be approved
   before destructive lifecycle behavior.

Until later implementation gates pass, workspace membership continues to grant
workspace administration only. Personal repository, retrieval, evidence, report,
job, worker, and MCP authorization remains owner-only.

## 13. Phase 3.4F implementation boundary

Migration 019 adds immutable personal/workspace scope fields to the existing
`Review` queue and binds investigation records to their job submitter and
repository/revision/profile tuple. Historical queue rows remain personal; no
workspace scope is inferred from prior membership or publication state.

The worker rechecks the original submitter, active account, current profile
ownership, and fenced queue attempt before resource work and before results can
be persisted. Workspace job metadata/report authorization exists only as an
internal service policy using the current 3.4E publication resolver. Public
workspace job creation, execution, result reads, and shared inference remain
disabled. See the [Phase 3.4F implementation record](22-TENANT-JOBS-WORKERS-REPORTS.md).

At the Phase 3.4F checkpoint, local Python 3.13.18/PostgreSQL 16 verification
passed 375 selected regression tests. At that checkpoint, the full backend
suite remained required before the final Phase 3.4 PR; 3.4G MCP boundary
integration and 3.4H staged activation were future gates.

## 14. Phase 3.4G implementation boundary

Phase 3.4G is implemented locally on the Phase 3.4 branch. The official MCP
SDK server remains stdio-only and registers exactly four existing tools:
`list_repositories`, `list_revisions`, `search_source`, and
`read_source_excerpt`. It registers no MCP resources or prompts and no HTTP,
SSE, or streamable-HTTP transport. Tool contracts reject extra fields and do
not accept workspace, publication, role, owner, or permission claims.

`repolens_mcp/authorization.py` wraps tool execution with the existing resource
authorization policy. It derives identity from the authenticated process
principal, checks current personal owner-scoped access before execution, then
revalidates each returned repository/revision and exact requested scope before
response serialization. `list_repositories` checks each item individually.
The server revalidates the process JWT and active user around each request;
separate stdio processes retain separate principals. The adapter introduces no
authorization cache, database grant, migration, mutation, job, report, or
inference path.

The public workspace resolver continues to deny workspace scopes. A separate
internal helper validates an exact workspace publication candidate against
current state and both the MCP channel permission and the requested read
permission; it returns only the validated candidate, not source content, and is
not registered as an MCP tool or resource. It does not activate workspace
access. Existing personal MCP search and excerpts continue to use the
owner-scoped keyword retrieval and verified database snapshot services. The
workspace retrieval and canonical-source services are not exposed through MCP
while public workspace resolution remains denied. No path-based filesystem
reads or global retrieval fallback were added.

Input/output contracts retain bounded pagination, query and line ranges,
source safety filtering, sanitized error codes, a 16 KiB input-frame cap, and a
32 KiB serialized-result cap. Authorization is rechecked immediately before
serialization; the focused revocation test simulates ownership changing during
execution and confirms response denial. This is request-boundary revalidation,
not a claim that database authorization locks remain held through network
delivery.

The implementation record is [Phase 3.4G MCP Resource Isolation and
Authorization](23-MCP-RESOURCE-ISOLATION.md). Focused MCP tests passed after the
final test and formatting changes. A 546-test cross-phase selection passed
before the last MCP-only assertion expansion; the final MCP-only selection
passed afterward. The full CI-equivalent backend suite is still required before
the final Phase 3.4 PR. Phase 3.4H staged activation remains deferred and
requires separate approval after all isolation gates pass.
