# Phase 3.2 Workspace Security Hardening

Date: 2026-12-01  
Branch: `codex/phase-3-2-security-hardening`  
Status: **PASS within the scoped service and operational paths; ready for review.**

## Changes

Migration `017` follows `016` and adds explicit audit actor identity:

- `user`: a RepoLens user UUID, preserving existing lifecycle events.
- `admin_operator`: no fabricated RepoLens user UUID; the audit reference records
  the process account and operator-supplied reference.
- `system`: reserved for explicitly identified system maintenance.
- `legacy_migration`: used for revision 017's observation of pre-existing default
  workspace state. It records the observed creator attribution, current Owner row
  if present, and associated profile IDs; it does not assert who originally
  created that workspace.

The database check constraints enforce compatible actor fields. The migration is
additive, keeps migrations 015/016 unchanged, and downgrades refuse once an
operational or migration audit event exists. Historical user audit events remain
identifiable as user events.

Runtime repair is now available only via `scripts/repair_workspaces.py`, not an
HTTP route. It requires `REPOLENS_WORKSPACE_REPAIR_ENABLED=1`, explicit `--user-id`
values, `--operator`, and `--reason`; it also requires the database Alembic
revision to equal the current application head. It records changes in the same
transaction, does not commit from the service, produces one audit event for each
changed workspace, and produces no event for an unchanged rerun. Existing
inconsistent status, non-Owner, or profile association rows are rejected; repair
does not promote, reactivate, replace, or transfer memberships. The scope is
explicit user IDs rather than a database-wide all-user lock.

## Locking and ownership invariants

Repair takes a transaction advisory lock used only by other repair invocations,
then locks selected Workspace rows in ID order, membership rows in
`(workspace_id,user_id)` order, and selected User rows in ID order. Workspace
lifecycle mutations use the same row order. Relevant user rows are share-locked
after workspace and membership locks. Existing last-active-Owner checks remain in
the lifecycle service; simultaneous removal attempts are rejected and transfers
remain serialized by the workspace row. No account deactivation operation exists
in the application, so no deactivation path was added.

The tested concurrency coverage includes repair against membership removal,
ownership transfer, and workspace suspension; concurrent repairs; and two
simultaneous last-Owner removals. These results apply to those paths and test
conditions only; they are not a universal database deadlock-freedom proof.

## Write-path and security review

| Write path | Classification | Authorization / audit |
| --- | --- | --- |
| `api/routes/workspaces.py` → `core/services/workspace_lifecycle.py` | Normal runtime lifecycle | Active Owner checks, workspace/member/user locks, state revalidation, same-transaction user audit event |
| `scripts/repair_workspaces.py` → `core/services/workspace_backfill.py` | Controlled operational repair | Process enable gate, explicit target IDs/operator/reason, migration-head check, same-transaction `admin_operator` event |
| Alembic 015/016/017 | Schema/backfill/migration observation | Migration-owned transaction; 017 marks observations as `legacy_migration` |
| User registration/profile creation | Existing legacy writes, not workspace provisioning | Existing user/profile owner checks remain in force; these paths currently do not create workspace records/associations |
| Privileged direct SQL | Unsupported bypass | Can bypass service authorization, owner checks, and audit; no DB role changes were made |

No application deactivation route was found. `api/routes/auth.py::register` sets
new accounts active; profile creation goes through
`core/services/profile_service.py::create_profile`. Tests and administrative SQL
can set user state directly, but those are not application deactivation paths.
There is no separate application database role for workspace writes, and the
shared runtime role is required by existing services/workers. Restrictive role
changes or database triggers were not introduced without a compatibility design.
Database administrators remain able to alter data and audit history.

### Registration/profile provisioning gap

`api/routes/auth.py::register` commits the User without a default Workspace or
Owner Membership. `core/services/profile_service.py::create_profile` commits a
Profile without a WorkspaceProfile association. Neither path takes a workspace
ID, and legacy profile/repository APIs continue to authorize by existing
User → Profile → Repository ownership. These gaps do not grant cross-user access
or bypass the current Owner checks, so they do not block this hardening patch.
They do mean the “one workspace per user / one association per profile” shape is
not maintained for post-migration data. Phase 3.2D must create the default
workspace and Owner with registration atomically, and associate each new profile
with its creator's default workspace in the profile-creation transaction, with
rollback and duplicate-concurrency tests. Do not enable workspace-based resource
authorization before that compatibility work and later RBAC/isolation phases.

## Verification

Executed in a fresh disposable Docker network with `pgvector/pgvector:0.8.2-pg16`
and a disposable Python 3.12 container. The mounted repository was read-only and
copied into container-local scratch for tests. The only database was
`repolens_verify_868e1940`; the test container, database container, and network
were removed after completion. No existing RepoLens/Kubernetes/Phase 2.9 data or
service was modified.

Exact test selection:

```text
tests/unit/test_workspace_persistence.py
tests/integration/test_workspace_backfill_security.py
tests/integration/test_workspace_lifecycle.py
tests/integration/test_workspace_persistence.py
tests/integration/test_migrations.py
tests/integration/test_postgresql_migrations.py
tests/integration/test_auth_authorization.py
tests/integration/test_career_input.py
tests/integration/test_durable_jobs.py
tests/integration/test_mcp.py
tests/integration/test_repository_workspace.py
```

Result: **122 passed, 0 failed, 0 skipped in 92.00 seconds**; 2,391 warnings
(including the existing pytest-asyncio fixture-loop-scope deprecation). This
selection covered clean migration through 017, migration 016-to-017 user audit
preservation and legacy observation, model metadata, repair audit/rollback/
idempotency/refusal (including existing alternate Owner rejection), bounded
repair/lifecycle races, last-Owner rejection,
workspace persistence, auth, career inputs, jobs, MCP, and legacy repository
owner authorization. The full backend suite was not run.

Static verification:

- Ruff checks passed for the selected files with the existing `SIM117` rule
  excluded; the known finding remains in `tests/integration/test_postgresql_migrations.py`.
- `ruff format --check` passed for all touched Python files.
- `scripts/repair_workspaces.py --help` passed.
- `git diff --check` passed.

The disposable test environment emitted the repository's existing pytest-asyncio
deprecation warning. No tokenizer-dependent suites or full regression were run.

## Remaining limitations

- Service-level authorization and audit cannot constrain a privileged SQL writer;
  DB role separation and triggers remain unimplemented.
- The operator reference is auditable operational attribution, not cryptographic
  identity proof.
- No application account-deactivation operation exists. Future deactivation must
  lock affected workspaces/memberships/users in the documented order, suspend an
  otherwise ownerless workspace atomically, audit, and never assign/reactivate an
  Owner automatically.
- Registration/profile provisioning is a Phase 3.2D prerequisite.
- Full RBAC, shared repository access, tenant retrieval isolation, worker/MCP
  sharing, and production operational recovery remain deferred.

## Changed-file inventory

Implementation and tests:

- `alembic/versions/017_workspace_audit_actor_identity.py`
- `core/models/workspace.py`
- `core/services/workspace_backfill.py`
- `core/services/workspace_lifecycle.py`
- `scripts/repair_workspaces.py`
- `tests/unit/test_workspace_persistence.py`
- `tests/integration/test_workspace_backfill_security.py`
- `tests/integration/test_migrations.py`
- `tests/integration/test_postgresql_migrations.py`
- `tests/integration/test_career_input.py`
- `tests/integration/test_durable_jobs.py`

Documentation:

- `docs/phase-03/08-WORKSPACE-PERSISTENCE.md`
- `docs/phase-03/09-WORKSPACE-LIFECYCLE.md`
- `docs/phase-03/10-RBAC-ARCHITECTURE-PLAN.md`
- `docs/IMPLEMENTATION_STATUS.md`
