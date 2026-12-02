# Original Multi-Tenant RAG Roadmap 3.2B — Workspace Persistence Foundation

Status: **Targeted verification passed; full backend suite not run.** This milestone
adds additive persistence only. It does not grant shared repository access or change
legacy authorization.

## Schema and migration

Alembic migration `015` follows `014` and creates `workspaces`,
`workspace_memberships`, and `workspace_profiles`. Each existing user receives one
default workspace, including users with no profiles. Each existing profile is
associated with the default workspace of its existing owner. Existing profile,
repository, revision, index, source, chunk, and job identifiers are untouched.

The workspace creator references `users`. A partial unique index permits at most one
default workspace per creator. Memberships have a unique `(workspace_id, user_id)`,
allowlisted role/status checks, and a matching owner-attribution scope key. A partial
unique owner index is intentionally absent: the 3.2B contract requires at least one
active Owner for each active workspace, not at most one.

`workspace_profiles` has a unique `profile_id` so one profile cannot be associated
with multiple workspaces. Composite foreign keys require `(workspace_id, user_id)`
to match `(workspaces.id, workspaces.created_by)` and `(profile_id, user_id)` to
match `(profiles.id, profiles.user_id)`. These reject both workspace/profile owner
mismatches and profile/user mismatches. Association validity does not reference a
membership row, so later role or membership-status changes cannot orphan it. The
migration separately verifies that each backfilled profile has the matching initial
Owner membership.

PostgreSQL applies the schema and backfill in the Alembic migration transaction.
Active users receive an active default workspace and active Owner; inactive users
receive suspended workspace and Owner records. The migration checks profile coverage,
ownership attribution, and the active-workspace Owner invariant before it completes.
The administrative `ensure_default_workspaces` repair service is idempotent, flushes
only, and requires its caller to commit the complete operation in one transaction;
it is not an authorization path or an API.

## Authorization and deferred safeguards

Roles are stored but are not enforced. Existing User → Profile → Repository owner
checks remain authoritative. Membership currently grants no access to repositories,
revisions, retrieval, indexes, reports, jobs, or MCP tools. No invitations or
membership mutation endpoints were added.

The migration/backfill verifies active Owner existence at initialization. The schema
does not continuously enforce “every ACTIVE workspace has at least one ACTIVE Owner”
under later concurrent membership mutations. Phase 3.2C must serialize owner-removal
and transfer operations by locking the workspace row, re-read active Owner state in
the same transaction, reject removal/demotion of the final active Owner, and commit
the membership change atomically. Database-backed concurrency tests must race these
operations and verify that one Owner remains. A partial unique index cannot guarantee
that an Owner exists.

## Downgrade and recovery

Downgrade to 014 is allowed only when all three workspace tables are empty. Migration
backfill rows are recognized as migration-created baseline data, not mislabeled as
user-created activity. For a populated database, the migration cannot prove that
baseline records remain unchanged without a durable snapshot, so it refuses to drop
the workspace layer. Recovery is a forward repair or restoration from a verified
backup; do not delete historical rows to force downgrade. No timestamp heuristic is
used.

## Verification status

`tests/unit/test_workspace_persistence.py` checks default-workspace/Owner backfill,
inactive-user suspension, zero-profile users, idempotence, duplicate prevention,
ownership mismatch constraints, and absence of a mutable-membership FK using SQLite
as a fast relational test. `tests/integration/test_workspace_persistence.py` covers
clean and populated PostgreSQL migration paths, active/inactive backfill, multiple
profiles, uniqueness/mismatch constraints, and downgrade refusal. The PostgreSQL
integration tests require the isolated `REPOLENS_TEST_DATABASE_URL` name prefix
`repolens_verify_`; they must not target application or evaluation databases.

Executed in a disposable Docker network/container using `pgvector/pgvector:0.8.2-pg16`
(PostgreSQL 16.14), database `repolens_verify_bb92a01c`, and Python 3.12.16:

```text
asyncio smoke: PASS
tests/unit/test_workspace_persistence.py
tests/integration/test_workspace_persistence.py
tests/integration/test_migrations.py
tests/integration/test_postgresql_migrations.py
tests/integration/test_auth_authorization.py
Result: 65 passed, 0 failed, 0 skipped
```

This includes clean migration through revision 015, populated upgrade/backfill,
active/inactive handling, multiple profiles, uniqueness and ownership constraints,
downgrade behavior, and owner-only authorization regressions. Ruff passed with the
known existing `SIM117` finding excluded; Ruff formatting and `git diff --check`
passed. One PostgreSQL UUID assertion initially compared UUID objects with strings;
the test now normalizes returned IDs to strings, and the complete selection was rerun.
The full backend suite was not run. The disposable container and network were removed;
no existing services or databases were modified.

The roadmap's Multi-Tenant RAG numbering is separate from the completed Phase 3.2
offline MLOps milestones. Phase 3.2C owner lifecycle, verified-email
invitations, Phase 3.3 RBAC, and Phase 3.4 retrieval/worker/MCP isolation remain out of
scope.

## Security-hardening addendum — 2026-12-01

Migration 017 extends audit identity to `user`, `admin_operator`, `system`, and
`legacy_migration`, preserving existing user actor IDs. It appends an observation
event for each pre-existing default workspace without claiming its original
creator. Runtime repair is an explicitly gated maintenance command
(`scripts/repair_workspaces.py`) scoped to supplied user IDs. It requires an
operator reference and reason, is not an HTTP endpoint, and emits one transactional
`admin_operator` event per changed workspace. Unchanged reruns create no event;
inconsistent Owner or profile state is rejected. The operator reference is
operational attribution, not independently authenticated or tamper-proof identity.

Repair locks workspace rows by ID, memberships by `(workspace_id,user_id)`, then
user rows by ID. It follows lifecycle row-lock ordering and was race-tested against
membership removal, transfer, suspension, concurrent repair, and last-Owner
removal. No application deactivation path was found; registration is the only
application write that sets `is_active`, and it sets new users active. Registration
and profile creation after migration 015 still do not provision default workspace
rows/profile associations; that is a required Phase 3.2D compatibility task.
Existing owner-only resource authorization is unchanged.
