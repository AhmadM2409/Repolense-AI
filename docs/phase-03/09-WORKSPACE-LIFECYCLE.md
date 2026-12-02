# Phase 3.2C — Workspace and membership lifecycle

Migration 016 follows 015. It allows pending memberships and adds
`workspace_audit_events` with actor ID, operation, before/after details, and
database timestamp. The workspace foreign key restricts deletion when history
exists. The downgrade refuses when pending memberships or audit history exist.

## API

- `POST /workspaces` creates a workspace and its initial active Owner in one transaction.
- `GET /workspaces` and `GET /workspaces/{id}` expose workspace metadata and the
  caller's own active or pending membership.
- `POST /workspaces/{id}/suspend` suspends a workspace.
- `GET /workspaces/{id}/members` exposes the roster to an active Owner.
- `POST /workspaces/{id}/members/{user_id}/{action}` supports propose, accept,
  reject, role, suspend, remove and transfer. Propose and role take a non-Owner
  role in the JSON body.

Only an active Owner can initiate changes. Acceptance and rejection belong to
the authenticated pending target. A proposal uses an exact active user ID.
Removed and rejected rows are retained and cannot be proposed again in this
phase. A suspended workspace stops membership changes except a target rejecting
a pending proposal.

Mutations lock the workspace, then membership rows in user-ID order, then read
and share-lock relevant active user rows. Checks run after acquiring the locks.
Successful state changes and audit rows commit together. Transfers promote an
eligible active successor and change the prior Owner to Administrator.
`created_by` is immutable provenance. Default personal workspaces cannot transfer.
Repository, profile, retrieval, indexing, report, worker and MCP access continues
to use the existing owner-only rules.

## Operational boundaries

Owner protection applies to lifecycle operations through the service. There is
no application user-deactivation route. Future account administration must
coordinate deactivation and workspace suspension in the same transaction, using
the workspace-first lock order. Direct database writers can bypass lifecycle
checks and must be restricted. The audit table provides durable history for
application operations. Database administrators can still alter it.

Ownerless suspended recovery is deferred. A future administrative procedure must
verify the successor through an approved identity process and record independent
approval, the reason and affected IDs. It must lock the workspace and membership
rows, restore an eligible active Owner atomically, write an audit event and verify
the invariant before reactivation. No recovery API is exposed.

Email invitations, user discovery, full RBAC and shared repository access remain
deferred.

## Security-hardening addendum — 2026-12-01

Migration 017 gives audit events explicit `user`, `admin_operator`, `system`, or
`legacy_migration` identity. Repair is a scoped maintenance CLI, not an API;
ambiguous records are refused, and mutations plus audit events are atomic. Repair
and lifecycle writes use Workspace → Memberships sorted by workspace/user → Users
sorted by ID. PostgreSQL tests cover repair against removal, transfer, suspension,
duplicate repair, and concurrent last-Owner removal. This applies to tested paths;
direct privileged SQL can still bypass service-level checks, and database roles
were not changed.

No application account-deactivation operation was found. A future deactivation
service must coordinate affected workspaces in one transaction, suspend any
workspace that would otherwise become ownerless, write audit events, and never
assign or reactivate an Owner automatically. New-user and new-profile workspace
provisioning remains assigned to Phase 3.2D.

## Verification

Disposable PostgreSQL 16 with pgvector and Linux Python 3.12: 102 tests passed,
zero failed or skipped. Coverage included workspace lifecycle and persistence,
fresh and legacy schema upgrades, authentication and owner-only authorization,
career inputs, and durable jobs. Ruff, focused formatting, and diff checks passed.
The full backend suite was outside this focused run.
