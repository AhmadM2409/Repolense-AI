# Phase 3.3B — Workspace RBAC APIs

## Scope

Phase 3.3B connects the Phase 3.3A workspace permission service to the existing
workspace lifecycle APIs. It adds an allowlisted audit projection and name-only
workspace rename. It does not change database schema, repository ownership, or
resource authorization. A workspace membership never grants access to another
user's profiles, repositories, revisions, retrieval/indexing, reports, jobs,
workers, or MCP tools. Those remain owner-scoped until Phase 3.4 isolation is
implemented.

## Endpoint policy

| Endpoint | Permission and restrictions |
|---|---|
| `POST /workspaces` | Any authenticated active user may create a workspace; creation and initial Owner membership/audit are one transaction. |
| `GET /workspaces`, `GET /workspaces/{id}` | Active members may read ordinary metadata. Pending targets receive only workspace ID/name and their pending membership ID, role, status, and timestamp. Suspended workspace metadata is limited to ID/name/status for active Owners. |
| `PATCH /workspaces/{id}` | `CONFIGURE`; Owners and Administrators may change only `name` on an active workspace. Extra fields are rejected. |
| `POST /workspaces/{id}/suspend` | `WORKSPACE_SUSPEND`; Owner only. |
| `GET /workspaces/{id}/members` | `MEMBERS_READ`; Owner and Administrator. |
| `GET /workspaces/{id}/audit` | `AUDIT_READ`; Owner and Administrator. Response fields are allowlisted and omit raw audit JSON, email, and operational payloads. |
| `POST /workspaces/{id}/members/{user_id}/propose` | `MEMBERS_PROPOSE`; Owners may propose Administrator, Maintainer, or Viewer. Administrators may propose Maintainer or Viewer only and may not target themselves. Target must accept their own pending proposal. |
| `.../{user_id}/accept` or `.../{user_id}/reject` | Only the pending target may respond. Acceptance requires an active user and active workspace. |
| `.../{user_id}/role`, `/suspend`, or `/remove` | `MEMBERS_ROLE_CHANGE`, `MEMBERS_SUSPEND`, or `MEMBERS_REMOVE`. Owners may manage non-Owner roles. Administrators may manage only active Maintainer/Viewer memberships, cannot manage themselves or Administrators/Owners, and cannot grant Administrator/Owner. No role operation grants Owner. |
| `.../{user_id}/transfer` | `OWNERSHIP_TRANSFER`; Owner only, through the existing transfer behavior. Default personal workspaces remain ineligible. |

All sensitive mutations lock the workspace first and memberships in deterministic
user-ID order, revalidate current user and membership state, apply role-target
restrictions, and write the audit event in the same database transaction. The
last-active-Owner invariant remains checked before commit. Existing Owner-only
resource authorization is unchanged.

## Audit and suspended-state behavior

Audit records are returned newest first with a bounded page of at most 100. Only
recognized event kinds and actor kinds (`user`, `admin_operator`, `system`, and
`legacy_migration`) are projected. Actor/target identifiers are parsed as UUIDs;
role and status values are allowlisted. Raw `details` are never serialized.

Suspended workspaces do not permit ordinary metadata, member-list, audit, rename,
or lifecycle permissions. An active Owner may see the minimal recovery projection;
this does not enable self-service recovery or change workspace state. Pending
targets see only the minimal consent projection and receive no ordinary workspace
permission.

## Verification

Focused verification runs the permission matrix, lifecycle and transfer tests,
workspace API tests, authentication/authorization regressions, and repository
owner-scope regressions against a disposable PostgreSQL 16 + pgvector database.
The CI-style full backend suite excludes only the documented live Nomic retrieval
evaluation. The final focused set passed **189 tests**. The full backend result and
its three pre-existing Phase 3.2 drift/rollback failures are recorded in
`docs/IMPLEMENTATION_STATUS.md`; the final suspended-workspace visibility fix was
retested in the focused set after that full run.

## Limitations

Stored roles authorize workspace administration only as specified here. They do
not enable cross-user resources, and Phase 3.3B does not implement full Phase 3.3C
integration or Phase 3.4 tenant isolation. Administrators cannot transfer
ownership or suspend a workspace. Invitations/email verification remain deferred;
membership proposals address an existing user ID and require target consent.
