# Phase 3.3A — RBAC Permission Core

## Status and boundary

Phase 3.3A adds a centralized, deny-by-default workspace permission contract. It
does not wire new permissions into workspace routes and does not grant shared
repository, revision, indexing, retrieval, report, worker, or MCP access. Existing
user/profile ownership checks remain authoritative. Phase 3.3B owns lifecycle API
integration; Phase 3.4 owns tenant-isolated resource access.

No migration is required: the service reads the current `users`, `workspaces`, and
`workspace_memberships` rows added by the existing schema.

## Workspace role policy

| Permission | Owner | Administrator | Maintainer | Viewer |
|---|---:|---:|---:|---:|
| Workspace metadata | Allow | Allow | Allow | Allow |
| Suspended-workspace recovery metadata | Allow, minimal projection only | Deny | Deny | Deny |
| View member list | Allow | Allow | Deny | Deny |
| Propose / suspend / remove non-Owner membership | Allow | Allow | Deny | Deny |
| Change non-Owner role | Allow | Allow | Deny | Deny |
| Workspace configuration | Allow | Allow | Deny | Deny |
| Ownership transfer | Allow | Deny | Deny | Deny |
| Suspend workspace | Allow | Deny | Deny | Deny |
| Read audit events | Allow | Allow | Deny | Deny |

The explicit `WorkspacePermission` enum also records the approved future resource
matrix (repository access, indexing, RAG/evidence, reports, jobs, and MCP reads).
Those entries are classified separately and always rejected by the 3.3A
authorization function. MCP mutations are denied for every role. Future job
permissions still need resource ownership/scope checks before any activation.

| Future resource permission | Owner | Administrator | Maintainer | Viewer |
|---|---:|---:|---:|---:|
| Repository visibility | Allow | Allow | Allow | Allow |
| Repository create | Allow | Allow | Allow | Deny |
| Repository delete | Allow | Allow | Deny | Deny |
| Index/reindex | Allow | Allow | Allow | Deny |
| RAG search and canonical evidence | Allow | Allow | Allow | Allow |
| AI report read | Allow | Allow | Allow | Allow |
| AI report generation | Allow | Allow | Allow | Deny |
| Job visibility | Allow | Allow | Own jobs | Own jobs |
| Job cancel/manage | Allow | Allow | Own jobs | Deny |
| MCP read | Allow | Allow | Allow | Allow |
| MCP mutation | Deny | Deny | Deny | Deny |

This table is a reserved policy contract only. The 3.3A service denies every
permission in it, including entries allowed by role, until Phase 3.4 provides
resource-specific isolation and ownership checks.

## Authorization behavior

`authorize_workspace_permission` accepts the authenticated principal ID, an explicit
workspace ID, and one enum/allowlisted permission. It reads user activity, workspace
status, membership status, and role together from current database state. It accepts
no caller-supplied role and does not rely on token role claims or cached ORM object
attributes. Ordinary workspace permissions require an active user, active
membership, and active workspace. The Phase 3.3B recovery-metadata exception
allows only an active Owner of a suspended workspace to read the minimal recovery
projection; it grants no mutation permission. Unknown permissions, invalid role
values, non-active membership states, unavailable workspaces, and permissions
outside this phase fail closed. A mismatched workspace ID cannot use membership in
another workspace.

Workspace authorization results are not resource grants. Callers handling existing
repository or other resource operations must continue the individual owner checks.
No route behavior or workspace lifecycle API changed in 3.3A. Mutation routes in
3.3B must revalidate under the approved Workspace → Memberships → Users lock order.

## Verification and limitations

Unit tests enumerate all four roles against every enum permission, validate the
immutable matrix, unknown permissions, and invalid roles. PostgreSQL integration
tests exercise every permission through the service and cover pending, suspended,
and removed membership; inactive users; suspended workspaces; malformed IDs; and
cross-workspace substitution. These tests do not prove tenant isolation for
resources, workers, or MCP; those remain Phase 3.4 acceptance work. No migration or
database write path was added.

Focused verification used disposable PostgreSQL 16 + pgvector. The RBAC unit and
PostgreSQL authorization tests, existing workspace lifecycle tests, and existing
authentication authorization tests passed: **173 passed**. Existing
repository/profile owner-only integration tests passed separately: **3 passed**.
Ruff and Ruff formatting checks passed for all three Python files. The full backend
suite was started in the isolated Linux runner but stopped at 7% because local
execution was progressing too slowly; no full-suite result is claimed. The CI
workflow remains the broader backend regression gate.
