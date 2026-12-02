# Phase 3.4D — Publication Lifecycle and Canonical Reads

**Status: implemented locally; workspace content access is not activated.**
This milestone reuses Alembic revision 018 and the existing Phase 3.4C
authorization core. It adds publication lifecycle operations and an internal
canonical source reader. It does not add a source-content route or widen any
existing personal repository authorization.

## Publication lifecycle

Publication requires two separate, auditable actions:

1. The current active repository owner explicitly requests publication of that
   repository and selects 1–100 exact immutable revisions. The owner must be an
   active member of the destination workspace. The request, consent event, and
   revision pins are committed together.
2. An active Owner of the destination workspace separately approves the pending
   publication. Approval revalidates the current workspace and membership,
   approver role, active resource owner, current User → Profile → Repository
   ownership, recorded consent, exact pin relationships, and revision identity.

The same person may consent and approve only through the two separate
operations. A pending or active publication prevents a conflicting publication
for the same repository in that workspace. Additional revisions require a new
consented publication after the existing one is no longer open; an approved
pin set is never expanded silently.

## API surface

`api/routes/workspace_publications.py` exposes metadata-only operations:

| Method and route | Authorization and effect |
|---|---|
| `POST /workspaces/{workspace_id}/publications` | Authenticated current repository owner records consent and exact revision selection. |
| `GET /workspaces/{workspace_id}/publications/pending` | Active workspace Owner receives a paginated, minimal approval queue. |
| `POST /workspaces/{workspace_id}/publications/{publication_id}/approve` | Active workspace Owner approves a pending, consented publication. |
| `POST /workspaces/{workspace_id}/publications/{publication_id}/revoke` | Current repository owner or active workspace Owner revokes it. An active Owner may also revoke in a suspended workspace. |

Request schemas reject extra fields, duplicate revision IDs, and out-of-range
selection counts. Actor identity and lifecycle state come from authenticated
server state; clients cannot submit publisher, approver, or status fields.
Inaccessible publication IDs use a non-enumerating not-found response. Lifecycle
responses and the pending queue set `Cache-Control: no-store`.

These routes do not return source text. There is no workspace catalog, ingestion,
retrieval, indexing, worker, report, or MCP integration in this milestone.
Existing personal repository routes continue to enforce individual ownership.
The Phase 3.4C public resource resolver continues denying workspace scope.

## Revocation and audit

The current resource owner or an active workspace Owner may revoke a pending or
active publication. Revocation records actor and time, preserves the immutable
revision pins, denies future authorization, and cannot reactivate the row.
Repeating the operation is idempotent and does not duplicate the revocation
event. A new publication requires renewed consent and approval.

The service writes request, consent, per-revision pin, approval, and revocation
events to the existing workspace audit table in the same database transaction as
the publication change. Pin or audit persistence failure rolls the entire
transaction back. The existing audit API allows only its established event and
field projection; arbitrary `details` JSON is not returned.

## Internal canonical source resolution

`core.services.workspace_publication.read_canonical_source` is service-only and
is not registered as an HTTP, retrieval, report, worker, or MCP operation. It
returns a single `CanonicalPublishedSource` only after checking:

- Exact requested workspace, publication, repository, revision pin, and source.
- Active workspace, requester account, and requester membership.
- Current active membership and account for the resource owner, who must still
  own the exact profile and repository.
- Exact profile/repository/revision/source relationships and pinned commit SHA.
- Repository source type (`repo`), so a non-repository source record cannot be
  exposed even if malformed data associates it with a pinned revision.
- Matching consent, approval, and revision-pin audit provenance for that
  publication.
- The existing internal Phase 3.4C `EVIDENCE_READ` candidate validation.

No unscoped fallback is attempted. Unpinned revisions, cross-workspace or
cross-repository substitutions, revoked publications, suspended workspaces,
inactive owners, missing audit provenance, and removed memberships fail closed.
When the resource owner leaves the workspace, the publication and pins remain
for historical integrity, but the publication authorizes no new canonical reads.
No account-deactivation, hard-delete, or purge API was added. Current reads check
the owner's active state; future deactivation/deletion workflows must coordinate
publication revocation and its audit event transactionally with account changes.

## Locking and transaction behavior

Operations lock the workspace first, then membership rows in sorted user-ID
order. Mutations revalidate current state while those locks are held. Where more
than one account is involved, active user rows are locked in sorted ID order;
read-only checks use shared locks. Repository/profile identity, revisions, and
pins are checked under row locks in stable identity order. Workspace row locking
serializes same-workspace request, approval, revocation, membership, and
suspension operations. Tests also exercise concurrent publication operations
across two workspaces sharing one repository owner to guard against a
shared-to-exclusive user-lock upgrade cycle.

No migration or database model change was required. Direct database writes are
outside the application authorization boundary; application publication writes
must use the lifecycle service. Publications created without complete lifecycle
audit provenance cannot be used by the internal canonical read service.

## Verification

Executed under Python 3.13.18 against a disposable PostgreSQL 16 + pgvector
container and database `repolens_verify_34d_20261202`:

- **253 passed**: 3.4D publication and canonical-read tests; 3.4B publication
  schema/pin tests; 3.4C resource authorization tests; 3.3 workspace RBAC,
  lifecycle, and authorization tests; and existing personal repository API
  ownership regressions.
- **3 passed**: PostgreSQL clean-database, populated-database, and startup-gate
  migration tests through revision 018.
- Ruff, Black, Python compilation, and `git diff --check` passed.
- The full backend suite was not run. It remains a required gate before the
  final Phase 3.4 pull request. Existing framework/SQLAlchemy deprecation
  warnings were emitted; the focused test selections had no failures or skips.

No model inference, GitHub access, repository ingestion, or embedding requests
were made. Existing application databases, Kubernetes resources, and Docker
volumes were not modified.

## Deferred milestones

- **3.4E:** tenant-scoped index creation and retrieval isolation.
- **3.4F:** durable workspace job, report, investigation, and worker revocation.
- **3.4G:** MCP authorization and read isolation.
- **3.4H:** staged activation, operational controls, and full end-to-end gates.

Phase 3.4D is not approval to enable shared content access. The public resolver
must remain deny-by-default until all later isolation and security gates pass
and activation is separately authorized.
