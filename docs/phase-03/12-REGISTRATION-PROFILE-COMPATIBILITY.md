# Phase 3.2D — Registration and Profile Compatibility

Status: implementation in progress on `codex/phase-3-2d-registration-compatibility`.
Baseline: merged Phase 3.2 security hardening at `50df7ee46c2b127a9fe1f9c1dd08cefda8dd99f3`; Alembic head `017`.

## Pre-implementation findings

- `api/routes/auth.py::register` queries for the email (opening SQLAlchemy's implicit transaction), inserts the User, commits it, then refreshes and returns a token. Workspace and Owner provisioning is absent. A unique user-email constraint exists, so concurrent duplicate registration is ultimately rejected by PostgreSQL, but the current early commit can leave a registered account without workspace rows.
- `core/database.py::get_db` provides a session and rolls back on exceptions; it does not commit. Registration currently owns its explicit commit. `tests/integration/conftest.py` supplies the same real routes against isolated migrated test databases.
- `core/services/profile_service.py::create_profile` verifies active individual ownership, inserts a Profile, commits, and refreshes. It does not find the user's default workspace or add `WorkspaceProfile`. The only application profile-create route found is `api/routes/profiles.py::create_profile_endpoint`; it accepts no workspace ID and returns the legacy `ProfileResponse` shape.
- The only production User insert found is registration. The only application Profile insert found is `create_profile`; other `User`/`Profile` constructors found are test fixtures.
- Migration 015 already provides a partial unique index for one default workspace per creator, unique membership per workspace/user, unique `WorkspaceProfile.profile_id`, and composite FKs tying the association to the workspace creator and profile owner. Revision 017 supplies transactional audit actor kinds and constraints. No new schema is required for this phase.
- `core/services/workspace_lifecycle.py::create` is a composable operation: it adds the workspace, Owner and user-attributed audit event and flushes, but does not commit. It currently always creates a non-default workspace. The Phase 3.2D provisioning operation will reuse the same audit/Owner rules while marking the personal workspace as default.
- `core/services/workspace_backfill.py` and `scripts/repair_workspaces.py` provide explicit, audited, idempotent reconciliation for selected historical users. They refuse ambiguous membership/workspace/profile state and require the maintenance gate, exact user IDs, operator/reason, and current schema head. Ordinary reads will not create missing workspace state.

## Implementation design

Registration will persist User, one active default personal Workspace, one active Owner Membership, and a `workspace_created` user audit event in a single transaction. The user insert is flushed to obtain its ID; there is one final commit after provisioning. The database email and default-workspace uniqueness constraints remain the concurrency arbiters. The existing token response and password handling remain unchanged.

Profile creation will retain its legacy request/response contract. It will lock and validate the creator's default workspace, Owner membership, and active user in the documented Workspace → Membership → User order, then insert Profile plus its `WorkspaceProfile` association and commit once. A missing or suspended workspace will fail closed with a conflict directing operators to controlled reconciliation; no read or profile request will silently repair it. Composite FKs and unique constraints remain the final integrity protection.

The change does not grant access through workspace membership. Profile, repository, report, job, retrieval, worker and MCP authorization remain individual-owner based. No migration is planned unless implementation inspection uncovers a schema gap.

## Historical-user reconciliation

Users created during the post-015/pre-3.2D interval may lack a default workspace, and profiles created in that interval may lack their association. The existing scoped repair service can create only missing state and audits every changed workspace, while refusing mismatches. A dry-run inspection option will be added to the existing operator CLI if it can be implemented without weakening its maintenance gate; actual repair remains an explicit operational action. Never run reconciliation against production or Kubernetes databases as part of this phase.

## Implemented behavior

- Registration flushes the new active User, provisions one active default personal
  Workspace, active Owner membership, and user-attributed `workspace_created` audit
  event, then commits once. A failed workspace, membership, or audit insert rolls
  back the entire registration.
- Default-workspace creation uses a per-user PostgreSQL transaction advisory lock
  shared with the historical repair service. Existing workspace/member records are
  row-locked and revalidated; concurrent registration/provisioning cannot create a
  duplicate default or duplicate Owner membership.
- Profile creation keeps the old route and response shape. It locks and revalidates
  the caller's active default workspace, Owner membership, and active User, then
  persists Profile and WorkspaceProfile in one transaction. A client-supplied
  workspace ID is ignored; missing or inconsistent history fails closed for
  controlled repair.
- The existing authorized repair CLI now supports `--dry-run`. It requires the same
  enabled maintenance process, explicit user IDs, operator/reason, and Alembic-head
  check as a write. Preview output omits email/account details and marks mismatches
  as blocked. The real repair re-locks and revalidates all records before writing.
- No migration was needed; schema remains at revision `017`. Existing individual
  profile/repository ownership checks remain authoritative. Membership has not
  enabled shared access to repositories, jobs, retrieval, reports, workers, or MCP.

## Historical-user reconciliation procedure

Accounts created after migration 015 but before this change can have a User without
a default workspace, or Profiles without workspace associations. Inspect only
explicit target user IDs with the authorized maintenance process, current database
revision, and a documented operator/reason:

```powershell
$env:REPOLENS_WORKSPACE_REPAIR_ENABLED = "1"
python scripts/repair_workspaces.py --user-id <user-uuid> --operator <change-reference> --reason <reason> --dry-run
```

Review every target. `complete` means no work is proposed, `repairable` lists the
missing default/Owner/profile associations, and `blocked` requires investigation.
To apply a reviewed repair, rerun with the same explicit IDs, operator, and reason
but omit `--dry-run`. The repair remains transactional and audited. This report does
not authorize running it against Kubernetes or another persistent database.

## Final verification

Verification ran in an isolated Docker Linux container with Python 3.13, PostgreSQL
16 and pgvector; it did not use application-owned databases or volumes. The complete
backend selection passed:

```text
pytest -q tests --deselect tests/integration/test_retrieval_quality.py::test_live_local_retrieval_quality
1821 passed, 0 failed, 1 skipped, 1 deselected, 13938 warnings, 642.49s
```

The deselected test requires live local Nomic retrieval. No Gemini, Qwen, Nomic,
GitHub, or other hosted inference/API calls were made. The test suite includes
registration atomicity/rollback, duplicate registration concurrency, profile
association and rollback, historical repair preview/fail-closed behavior,
provisioning/repair concurrency, migration 001–017, and existing owner-only API,
worker, retrieval, and MCP regressions. Legacy ownership-change tests now move the
workspace association with the Profile inside their isolated test fixture so the
composite ownership foreign key remains valid; production authorization behavior
was not changed.

Ruff correctness and format checks passed for all changed Python files (29 files),
and `git diff --check` passed. A repository-wide Ruff run reports 256 findings
outside the changed-file set; they were not auto-fixed. The evaluation, development,
and Kubernetes databases were not migrated or modified.

Remaining limitation: historical users with a provisioning gap require explicit
operator review and the gated repair procedure above. Existing profile/repository
authorization remains user-owner based; this phase adds no RBAC or workspace
sharing.
