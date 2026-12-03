# Phase 3.4E — Tenant-Scoped Retrieval and Citation Isolation

**Status:** Implemented locally on the Phase 3.4 branch. Public shared retrieval
remains disabled; Phase 3.4H activation is not part of this milestone.

## Scope and architecture

Phase 3.4E adds `core/services/workspace_retrieval.py` as an internal service.
It accepts an explicit typed scope for either the existing personal repository
services or one workspace publication, repository, and exact pinned revision
set. It is not mounted as an API route and has no worker, report, investigation,
or MCP caller. There is no schema change: migration 018 already stores active
publications and immutable revision pins.

Every workspace search resolves current database state: active principal,
workspace and membership; active publication; separate resource-owner consent
and Owner approval; active resource-owner membership/account; current
User → Profile → Repository ownership; exact revisions and pins; and canonical
consent, approval, and pin audit provenance. The caller cannot supply a trusted
role, owner identity, publication status, or authorization flag. Membership by
itself does not grant content access.

The service uses Phase 3.4C's private publication-candidate validator to apply
the approved resource-permission matrix internally. The externally callable
`resource_authorization.authorize_resource` continues to deny every workspace
scope, and the Phase 3.3A workspace-permission guard still rejects future
resource permissions. No public activation flag or bypass was added.

## Retrieval paths

### Keyword/BM25

For each exact pinned revision, the service reuses
`keyword_retrieval._snapshot`, which verifies the GitHub ingestion proof,
repository/profile/revision relationships, source and chunk identities, line
windows, and source hashes before ranking. It combines only those verified
snapshots and reuses `keyword_retrieval.rank_snapshot`; no global candidate set
is searched and filtered afterward. Authorization and snapshot signatures are
checked again after CPU ranking and before results are returned.

`Snapshot` now reports source, chunk, corpus-byte, and metadata-byte totals.
Workspace retrieval applies the existing configured search limits across the
whole pinned revision set rather than granting every revision a separate full
limit.

### Vector similarity

The service opens an existing verified semantic view separately for each pinned
revision through `semantic_retrieval.view`. That path checks the owner-scoped
index generation, canonical chunk manifest, embedding dimensions, source and
revision identity, configuration fingerprint, and vector integrity. Each
pgvector distance query is constrained to that exact owner, repository,
revision, index generation, and configuration **before** ordering and LIMIT.
The per-revision candidates are then merged to the requested top-K. There is no
global vector top-K followed by tenant filtering and no unscoped fallback. A
query embedding is computed once per semantic/hybrid request; tests substitute
a deterministic local provider and do not contact an embedding service.

### Hybrid/RRF

Keyword and vector branches use the same authorized publication and pinned
revision snapshot. Each branch filters before candidate selection. Existing
`hybrid_retrieval` RRF fusion combines only those candidates, using canonical
chunk IDs and requiring the two branches to agree on citation metadata. Empty
or partial branches do not trigger a broader search.

## Canonical evidence and citation checks

Search evidence contains workspace, publication, repository, revision, source,
and chunk IDs, commit SHA, path, exact line range, and the canonical chunk text.
`resolve_evidence` treats these IDs as selectors, rechecks current membership,
publication state, consent, approval, pins, and canonical source integrity, then
delegates to Phase 3.4D's `read_canonical_source`. It rejects altered IDs,
cross-workspace or cross-repository references, unpinned revisions, stale
citations, and mismatched source text. Citation identifiers are not credentials.

## Caches, persistence, and revocation

There is no query-result, hybrid-result, evidence, citation, or authorization
cache in the personal retrieval services or this workspace service, and Phase
3.4E does not persist search results. Existing pgvector embeddings are reusable
computed data bound to owner/profile, repository, revision, and configuration;
they are selected only through the verified scoped index view and SQL query.

Search re-resolves authorization and the snapshot after keyword ranking, and
again before returning vector or hybrid results. Citation resolution performs
its own live checks. Tests cover publication revocation, membership removal,
workspace suspension, and resource-owner deactivation during keyword ranking,
as well as repeated searches and citations after membership removal. Phase
3.4D's revision pins are database-enforced immutable; requests that add an
unpinned revision fail closed.

No database locks are held across CPU ranking or query-embedding dispatch.
Initial reads use Phase 3.4D's workspace → sorted memberships → active users →
publication/resource/revision/pin lock order. A result is accepted only after a
fresh authorization/snapshot check; a state change before that checkpoint
discards the result. As with any completed read, a later revocation affects
subsequent requests, not a response already authorized and returned.

## Compatibility and activation boundary

The personal typed context delegates directly to the existing owner-only
keyword, semantic, and hybrid services. Personal API routes, profile ownership,
repository authorization, indexing, reports, workers, and MCP behavior are
unchanged. Workspace search is not wired to any API or production caller; no
shared RAG chat, hosted generation, workspace report generation, shared model
budget, worker execution, MCP content read, or persisted workspace result is
enabled. The service is internal infrastructure for later integration work,
not approval to expose it.

Each call is scoped to one publication/repository and up to 100 pinned revisions.
Searching across multiple publications or repositories in one request,
authorization-sensitive result caching, report/job integration, worker
revocation, MCP enforcement, and staged public activation remain deferred.

## Verification

Tests use Python 3.13.18, disposable PostgreSQL 16 with
`pgvector/pgvector:0.8.2-pg16`, existing realistic GitHub ingestion fixtures
with mocked HTTP transport, and a deterministic local embedding double.
Semantic distance queries execute against PostgreSQL; no live GitHub, Nomic,
Qwen, Gemini, hosted embedding, or other model request is used.

- New Phase 3.4E unit and PostgreSQL integration selection: **23 passed**.
- Combined retrieval, citation, publication, Phase 3.4C/D, Phase 3.3 RBAC,
  authentication, MCP, and personal owner-only regression selection:
  **431 passed**.
- Ruff, Black, Python compilation, and `git diff --check`: **passed**.
- The full CI-equivalent backend suite was not run; it remains a required gate
  before the final Phase 3.4 PR.

The test setup and outcomes are also summarized in
[the implementation status](../IMPLEMENTATION_STATUS.md).
