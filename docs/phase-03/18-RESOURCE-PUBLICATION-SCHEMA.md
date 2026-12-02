# Phase 3.4B — Resource Publication Schema

**Status: implemented locally; shared resource access is disabled.** This
milestone adds persistence and database integrity for explicit workspace
publications. It does not add publication APIs, shared reads, retrieval changes,
worker permissions, MCP sharing, or access activation.

## Preflight

- Continued on `codex/phase-3-4a-resource-isolation-design`; architecture commit
  `7235976aef72bbc8f4db6d3bfa68f5b624b26a60` was preserved.
- Confirmed the Alembic head was `017` and migration `018` extends it directly.
- Repository revisions are immutable in practice: ORM updates reject revision
  identity changes, and migration 003 installs a PostgreSQL immutability trigger.
- Existing profile/repository/revision composite keys support the planned
  ownership chain. Migration 018 adds one explicit unique key for the full
  revision tuple used by pins.
- Existing workspace/profile associations and owner-only routes are unchanged;
  no new ORM relationship grants resource access.
- The new tables are empty on upgrade. There is no historical publication
  backfill.

## Schema and integrity

Migration `018_workspace_repository_publications.py` adds:

### `workspace_repository_publications`

- UUID primary key and required workspace, repository, profile, resource-owner,
  and publisher identities.
- Publisher must equal the repository profile's owner. Composite FKs bind the
  repository to its profile and profile to its owner; additional FKs preserve
  workspace and actor references.
- `pending`, `active`, and `revoked` status values are checked with their
  corresponding approval and revocation actor/timestamp combinations.
- Owner consent timestamp is required and has no database default. Active status
  requires an approver and approval timestamp. Stored actors/timestamps record
  provenance; they do not prove current authorization.
- A partial unique index allows at most one pending or active publication for a
  given workspace/repository. Additional indexes support workspace/status,
  repository/profile/status, owner/status, and approver/status lookups.

### `workspace_repository_revision_pins`

- Pins identify one publication and exact revision, carrying workspace,
  repository, and profile IDs to enforce tenant-consistent composite FKs.
- Primary key `(publication_id, revision_id)` and unique
  `(workspace_id, repository_id, revision_id)` prevent duplicates.
- Revision commit SHA is read from the immutable revision row; it is not copied.
- PostgreSQL triggers reject pin updates and deletes. Pin insertion locks the
  parent publication and rejects insertion after revocation, serializing that
  check with a concurrent state transition.
- The trigger enforces data-state integrity only. It cannot authorize a caller;
  future services must check current user, Owner membership, consent, workspace
  state, and audit in the same transaction.

No audit table change was needed. Future lifecycle code must write transactional
`workspace_audit_events` for request/consent, Owner approval, each pin, and
revocation. Suggested action names are `repository_publication_requested`,
`repository_publication_approved`, `repository_revision_pinned`, and
`repository_publication_revoked`. Details should be allowlisted to actor/target
IDs, transition, and exact revision identity/SHA; never include source content,
credentials, or arbitrary sensitive payloads. Migration 018 does not fabricate
historical consent or audit events.

## Migration and downgrade behavior

The migration creates only schema and a revision composite unique key. Clean and
populated upgrades preserve existing personal resources, and publication/pin
tables remain empty. Downgrade to 017 succeeds only while both new tables are
empty. It takes exclusive table locks, refuses when any publication or pin exists,
and drops the supporting triggers/functions and unique key only after the guard
passes. Recovery from populated state is forward repair or verified backup
restoration, not deletion to force a downgrade.

## Verification

On disposable PostgreSQL 16 + pgvector with Python 3.13:

- Focused schema, publication, and migration selection: **26 passed**.
- Covered fresh and populated upgrade paths, model/schema parity, no implicit
  publication, valid publication/pin pairs, repository/profile/workspace/revision
  substitution, invalid owner and lifecycle combinations, pending/active
  uniqueness, concurrent conflicting inserts, immutable pins, post-revocation
  insertion rejection, FK delete restrictions, and safe/refused downgrade.
- Ruff passed with the repository's known `SIM117` finding excluded; Black and
  offline Alembic DDL validation passed.
- Broader owner-only/workspace regression selection: **99 passed, 2 timed out**
  after about four minutes while the disposable PostgreSQL instance was under
  sustained migration/test load. Both timed-out tests passed when rerun alone
  (**2 passed**): the Administrator membership-boundary case and the concurrent
  repair/ownership-transfer case. PostgreSQL was accepting connections afterward;
  the initial failures were request/connection timeouts, not failed assertions.
- Ruff correctness and `git diff --check` passed. Black had passed in the earlier
  isolated Python 3.13 formatter check; a repeated host-side Black command did not
  return and was interrupted. Offline Alembic DDL generation passed.
- The full backend suite was attempted in the Linux container but stopped at
  approximately 25% after prolonged runtime, with no final summary. The complete
  CI-equivalent backend suite is therefore **not verified** and remains required
  before the final Phase 3.4 pull request.

The disposable verification database/container is isolated from existing
development, evaluation, and Kubernetes data. No inference or external API calls
were made.

## Deferred work and limitations

- Phase 3.4C: current-state resource authorization resolver.
- Phase 3.4D: separate owner consent and active Owner approval operations plus
  publication/revocation APIs and scoped canonical reads.
- Phase 3.4E: BM25, vector, hybrid/RRF, and citation isolation.
- Phase 3.4F: durable job context, worker revalidation/revocation, and report
  authorization.
- Phase 3.4G: MCP enforcement through the same resource resolver.
- Phase 3.4H: cross-tenant security integration and staged activation.
- Inactive resource owners must fail closed in a future resolver. No account
  deactivation/deletion API, physical purge, RLS, or shared-data inference is
  introduced here.

Workspace membership, stored roles, and `WorkspaceProfile` associations still do
not authorize access to repositories, revisions, retrieval, reports, jobs,
workers, or MCP. Existing personal owner-only authorization remains authoritative.
