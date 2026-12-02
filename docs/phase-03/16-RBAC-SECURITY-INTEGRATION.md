# Phase 3.3C — RBAC Security Integration and Compatibility

## Result

Implemented as a PostgreSQL integration-test milestone on
`codex/phase-3-3c-rbac-security-integration`. This milestone adds security
regression coverage; it does not change application authorization behavior,
database schema, or migration history. Existing Phase 3.3A permission checks
and Phase 3.3B workspace APIs remain the implementation under test.

## Verified boundaries

The integration tests construct an active shared workspace with Owner,
Administrator, Maintainer, and Viewer memberships alongside users' existing
private profiles and repositories. They verify that membership permits only
the workspace operations already authorized by Phase 3.3B. It does not grant
access to another user's profile, ingestion snapshot, repository revisions,
retrieval index, keyword/semantic/hybrid search, indexing operations, reports,
review/jobs, durable investigation history, or MCP repository/revision/source
tools.

The tests also verify that the private resource owner retains access and cannot
use their workspace membership to access a different user's private resources.
They exercise API routes and service entry points, a worker execution path, and
MCP tool execution using the same existing ownership authorization. A
deterministic local embedding double is used; no embedding or generative model
service is called.

Current database state is rechecked for existing tokens after a role change,
pending/suspended/removed membership, or user deactivation. Suspended workspace
metadata remains a minimal Owner-only projection and does not permit mutation.
Concurrent Administrator demotion/proposal and ownership transfer/removal are
bounded PostgreSQL races; each outcome is checked for current authorization,
an active Owner, and consistent audit events. A deterministic analysis report
is visible to its owner and denied to workspace colleagues.

## Verification

Executed in an isolated Python 3.13 container against disposable PostgreSQL 16
with pgvector:

- `tests/integration/test_rbac_security_integration.py`: **9 passed**.
- CI-equivalent backend command, with the CI-documented live local Nomic test
  deselected: **1,961 passed, 1 skipped, 1 deselected** in 603.99 seconds.
- Ruff correctness checks: passed.
- Black check for the added Python file: passed.
- `git diff --check`: passed.

The full run emitted existing framework/database deprecation warnings; no test
failed. The deselected test requires a running local Nomic model and is outside
this offline security integration. No Gemini, Qwen, Nomic, GitHub, or other
external inference/request was made by this verification.

## Compatibility and limits

Existing registration/default-workspace and profile-association behavior from
Phase 3.2D remains covered by the full backend suite. This milestone does not
add workspace-scoped repository access, role-based repository sharing, tenant
scoping for retrieval/indexes/evidence, or shared jobs/workers/MCP access.
Those capabilities require Phase 3.4 design and enforcement before any
workspace membership can authorize them. The tests cover supported service and
API paths, not privileged direct database writes. No production or Kubernetes
database was accessed or changed.
