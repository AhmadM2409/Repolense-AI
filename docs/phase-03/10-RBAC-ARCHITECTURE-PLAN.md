# Phase 3.3 RBAC architecture plan

## Verified baseline and scope

PR #6 merged as `d1329a1837cd0e224f82dec82bb44b1af721929c`; implementation commit `ec6fe6a5735ba22825a8e2c4e55b5f5e1984bc18` is an ancestor and migration 016 exists on main. PR run [46785324980](https://github.com/AhmadM2409/Repolense-AI/actions/runs/46785324980) passed all six jobs. Main run [46787905311](https://github.com/AhmadM2409/Repolense-AI/actions/runs/46787905311) was in progress when checked. The PR backend job passed the configured tests, which deselect the live local retrieval test; exact counts were not independently retrieved. Migration tests do not establish deployment state: Kubernetes was last observed at 014 and migrations 015/016 have not been confirmed deployed.

## Findings before RBAC

| Finding | Classification | Evidence and smallest action |
|---|---|---|
| Administrative backfill can create an Owner membership outside lifecycle auditing | Must fix before RBAC | `core/services/workspace_backfill.py` creates missing owners without `WorkspaceAuditEvent`. Route repair through a restricted, audited transaction with an explicit operator identity and reason; refuse ambiguous existing memberships. |
| Lock order inversion | Must fix before RBAC | Backfill locks users first, then workspaces and memberships; `core/services/workspace_lifecycle.py` locks workspace and memberships before users. Concurrent execution can deadlock. Establish one order and test competing repair/lifecycle transactions. |
| Direct SQL bypasses Owner checks and audit | Must fix before shared access; restrict pending RBAC | Constraints in migration 016 do not enforce an active Owner or append-only audit. Restrict database write privileges to trusted services and design database-backed protection for all production writers. Do not claim direct SQL is protected. |
| Account deactivation can invalidate the active Owner invariant | Must fix before enabling account deactivation | Lifecycle rechecks active users but no coordinated deactivation service was identified. Lock affected workspaces in deterministic order, suspend ownerless workspaces atomically, and audit. No automatic replacement Owner. |
| Default workspace transfers | Defer with restriction | `_transition` rejects transfers when `is_default` is true. Keep that rule because `workspace_profiles` ties the association to immutable `created_by`; test it in future changes. |

Current `visible` includes pending members and suspended workspaces for metadata, and `roster` checks Owner status without rejecting a suspended workspace. These are current lifecycle behaviors, not a complete RBAC policy. Decide the minimum metadata needed for pending consent and suspended recovery before changing them. The backfill service is documented as administrative repair and no normal route invoking it was identified; this does not make direct calls audited.

## Existing authorization boundaries

`api/middleware/auth.py` validates JWTs and calls `core/services/authorization.py::require_active_user`. Profile routes and service-layer ownership checks scope through `Profile.user_id`. `core/services/github_ingestion.py::_profile` and `get_ingestion` bind user, profile, repository and jobs; repository revisions and chunks carry profile/revision relationships. Review services check profile ownership. Retrieval services and `repolens_mcp/tools.py` use revision-scoped retrieval checks; MCP authentication revalidates active users. `workers/run.py` passes the recorded user ID into worker services, including indexing, ingestion, investigation and analysis. Career assessment/report services additionally scope by `owner_id` and profile. Preserve each service's checks and inspect all call sites during implementation; this assessment is not a proof that every endpoint has been exhaustively audited.

## Proposed permissions

O=Owner, A=Administrator, M=Maintainer, V=Viewer. ✓ is proposed permission, — is denied. **3.3** means eligible for workspace-only activation after tests; **3.4** means shared resource access stays disabled until isolation is implemented. Existing individual owner access continues independently.

| Permission | O | A | M | V | Activation |
|---|---|---|---|---|---|
| Workspace metadata | ✓ | ✓ | ✓ | ✓ | 3.3, active members only |
| View member list | ✓ | ✓ | — | — | 3.3, subject to privacy decision |
| Invite/propose, suspend, remove non-Owners | ✓ | ✓ | — | — | 3.3 after escalation tests and approval |
| Change non-Owner role | ✓ | ✓ | — | — | 3.3, prohibit self-promotion and Owner grants |
| Workspace configuration | ✓ | ✓ | — | — | 3.3, define allowed fields first |
| Ownership transfer and workspace suspension | ✓ | — | — | — | Existing Owner-only behavior |
| Audit-event visibility | ✓ | ✓ | — | — | 3.3 after field-redaction decision |
| Repository visibility | ✓ | ✓ | ✓ | ✓ | 3.4 |
| Repository creation | ✓ | ✓ | ✓ | — | 3.4 for workspace sharing |
| Repository deletion | ✓ | ✓ | — | — | 3.4 |
| Index/reindex | ✓ | ✓ | ✓ | — | 3.4 |
| RAG search and canonical evidence | ✓ | ✓ | ✓ | ✓ | 3.4 |
| AI report read | ✓ | ✓ | ✓ | ✓ | 3.4 |
| AI report generation | ✓ | ✓ | ✓ | — | 3.4, explicit consent and budget |
| Job visibility | ✓ | ✓ | own | own | 3.4 for shared jobs; owner checks continue |
| Job cancel/manage | ✓ | ✓ | own | — | 3.4 for shared jobs |
| MCP read operations | ✓ | ✓ | ✓ | ✓ | 3.4 for shared resources |
| MCP mutation operations | — | — | — | — | Disabled unless separately designed |

Invitations remain deferred pending verified-email support. Pending targets may see only the information needed to accept/reject their own proposal. Suspended/removed memberships and inactive users have no workspace permissions; explicitly define any suspended-workspace recovery metadata separately.

## Central enforcement design

Define an allowlisted permission enum and immutable role-to-permission table in `core/services/workspace_authorization.py`. Resolve a workspace by explicit ID and authenticated principal, check current user active, membership active, workspace active, then evaluate permission. Deny unknown permissions and scopes. Return a uniform not-found response where resource enumeration is a concern. Dependencies in a dedicated API module supply context, but service methods must call the same authorization function and revalidate under the workspace lock for mutations. Do not cache membership decisions across requests. Existing owner checks remain mandatory for resource data until 3.4.

Use audited transactions for sensitive mutations. Membership acceptance must bind actor to target and pending state; only Owners can transfer ownership or suspend workspaces. For workers, revalidate initiating user and existing resource ownership at execution and publication, then add workspace checks only when job scope is designed. MCP tools retain their active-user and owner/revision checks. Workspace IDs must never substitute for profile/repository ownership predicates. Avoid tenant-sensitive cache reuse and citations across scope boundaries.

No migration is required for a static permission map. Migration 017 now provides explicit audit actor kinds for operational repair and migration observations. Audit visibility and retention still need a separate approved design. Phase 3.2D compatibility work is a prerequisite for workspace-wide behavior because new users/profiles created after the 015 backfill do not yet receive default workspaces/profile associations; a static authorization library and deny-by-default tests can proceed independently.

## Implementation milestones

1. **3.2C security repair — implemented in this hardening patch** — Migration 017 adds truthful audit actor kinds, scoped operational repair requires explicit operator/reason context, and repair/lifecycle locks follow one row order. Tests cover rollback, duplicate repair, removal/transfer/suspension races, and last Owner. No application deactivation path exists, so its transaction contract is documented for future account administration.
2. **3.3A permission core** — Add workspace authorization service and unit tests; no schema change. Enumerate every permission and deny unknown roles/actions/statuses. Acceptance: complete role/status matrix with no shared-resource grants.
3. **3.3B workspace APIs** — Update `api/routes/workspaces.py` and lifecycle services to use centralized checks with mutation-time revalidation and audit. Introduce Administrator actions only after their scope is approved. Acceptance: explicit matrix tests, no self-escalation and preserved consent.
4. **3.3C integration and compatibility** — Extend disposable PostgreSQL tests and existing authorization tests. Test concurrency, user deactivation, stale tokens and workspace ID substitution. Confirm old profile/repository routes retain ownership enforcement. Acceptance: multi-user negative tests pass across API and service boundaries.
5. **3.4 prerequisite design** — Specify repository/revision/index/chunk/job scoping, composite constraints, revocation, caches and canonical evidence before enabling shared data. Add worker and MCP revalidation tests. Acceptance: no cross-workspace evidence, job or citation leakage, including after revocation.

## Test matrix and decisions

Use isolated PostgreSQL 16 + pgvector databases. Parameterize all four roles against every matrix permission and all membership states, inactive principals and suspended workspaces. Test pending acceptance only by target, role escalation, last Owner, concurrent transfer/removal, lock-order races, audit rollback, and unchanged owner-only resource APIs. Use two users and workspaces to test private repositories, revisions, indexing, keyword/vector/hybrid retrieval, reports, jobs, workers and MCP, including guessed IDs and stale authorization. Include migration/backfill, clean startup and legacy accounts. Run existing security regressions and verify no shared data becomes accessible.

Approval decisions: Administrator member-management scope; metadata visible to pending/suspended users; audit event visibility and redaction; job visibility for Viewers; and eligible configuration fields. The administrative repair procedure is now a separate, operationally gated CLI; it does not add RBAC permissions or repository sharing.

## Phase 3.2 security-hardening result

Migration 017 adds explicit `user`, `admin_operator`, `system`, and
`legacy_migration` actor kinds. Existing user actor IDs are retained. The migration
records a truthful observation of pre-existing defaults without asserting which
historical principal created them. Runtime repair requires an enabled maintenance
process, explicit user IDs, an operator reference, and a reason; it is not exposed
over HTTP. It is atomic, idempotent, rejects inconsistent memberships, and writes
audit events without a synthetic human user ID.

Repair and lifecycle row locks now follow Workspace → Memberships sorted by
`(workspace_id,user_id)` → Users sorted by ID. Scoped PostgreSQL tests cover the
specified repair/lifecycle races and simultaneous last-Owner removal. This is not a
guarantee for privileged direct SQL or untested writers. No application
deactivation route exists. Registration and profile creation still do not
provision workspace rows/associations; this remains Phase 3.2D work before those
associations are assumed universal. No RBAC or cross-user repository, retrieval,
worker, or MCP access is enabled.
