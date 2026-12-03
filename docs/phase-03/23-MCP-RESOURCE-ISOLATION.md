# Phase 3.4G — MCP Resource Isolation and Authorization

## Status and scope

Implemented locally on the Phase 3.4 development branch. This milestone
hardens the existing local MCP interface and adds internal workspace-publication
candidate validation. It does **not** activate workspace content access. The
public workspace resource resolver remains deny-by-default; Phase 3.4H staged
activation is deferred.

## Existing MCP surface

The server uses the official MCP SDK over stdio only. It registers four
read-only tools:

| Tool | Existing behavior and authorization |
|---|---|
| `list_repositories` | Lists the authenticated user's repositories; each returned repository is rechecked for owner-scoped read access. |
| `list_revisions` | Lists revisions for the requested repository after personal `REPOSITORY_READ` authorization; returned revisions are checked against that repository. |
| `search_source` | Performs bounded keyword retrieval for one explicitly identified repository and revision after personal `RETRIEVAL` authorization. |
| `read_source_excerpt` | Reads a bounded excerpt from a verified database snapshot after personal `EVIDENCE_READ` authorization. |

There are no MCP resource or prompt handlers, HTTP/SSE transports, workspace
catalog, report/investigation interface, or mutation tools. Tool schemas reject
unknown fields and contain no workspace ID, publication ID, owner, role,
permission, or scope override. A caller cannot use tool arguments to select a
different principal or authorization context.

## Identity and request authorization

The stdio process receives the existing RepoLens JWT from
`REPOLENS_MCP_ACCESS_TOKEN`, removes the credential from its environment, and
derives one immutable principal for that process. Existing JWT verification and
active-user checks run at startup and on each discovery/invocation; the
authenticated identity is checked again before returning an invocation result.
Separate stdio processes have separate principals. The existing concurrency
limit remains in place.

`repolens_mcp/authorization.py` provides a stateless adapter. Its explicit
tool-to-permission allowlist delegates personal resource checks to the existing
`authorize_resource` service. It authorizes before execution, then revalidates
the exact repository/revision and every returned item before serialization.
Unknown tools fail closed. The adapter does not trust role or permission data
from the request and adds no authorization cache.

## Workspace boundary

`validate_workspace_publication_candidate` is an internal validation helper,
not an MCP endpoint. It checks the current workspace publication candidate
against the existing publication authorization service for `MCP_READ` and an
allowlisted operation permission (`REPOSITORY_READ`, `RETRIEVAL`, or
`EVIDENCE_READ`). Unsupported permissions fail closed. The helper returns a
validated candidate only; it does not return repository contents or grant a
client access. It does not bypass the public resource resolver, which continues
to deny workspace scopes.

Workspace retrieval and the Phase 3.4D canonical source reader are not called
from the externally reachable MCP tool path. Existing personal tools continue
to use the owner-scoped repository catalog, keyword retrieval, and verified
source snapshots. No workspace-wide or unscoped retrieval fallback exists.
There is no cross-user repository, revision, source, or evidence access through
MCP.

## Input, output, and error boundaries

- Existing strict contracts retain bounded pagination, query length, top-k,
  UUID identifiers, and excerpt line ranges.
- Source filtering rejects sensitive path classes and unsafe source content;
  excerpts are bounded and sourced from verified repository snapshots, not
  arbitrary host paths.
- Input frames are capped at 16 KiB and serialized results at 32 KiB.
- Errors are converted to bounded generic codes; exception text, credentials,
  prompts, and source internals are not returned as error details.
- Calls are read-only: no lifecycle mutations, ingestion, job scheduling,
  report generation, or model inference is available.

Authorization is rechecked after tool execution immediately before response
serialization. Tests simulate ownership changes during execution and verify
that a stale result is denied. The check is a request-boundary revalidation; it
does not hold database locks through transport delivery, so deployments must
continue to fail closed and avoid adding response caches or long-lived grants.

## Verification

Verification used Python 3.13.14 and a disposable PostgreSQL 16 database with
pgvector 0.8.2. The test repository was copied into an isolated Linux container;
dependencies and the test database were confined to disposable containers.

- Final MCP unit and integration selection after formatting and final assertion
  expansion: **27 passed, 0 failed, 0 skipped** (32.94 seconds).
- A 22-module cross-phase selection: **546 passed, 0 failed, 0 skipped**
  (473.46 seconds), executed before the final MCP-only assertion expansion.
  Other selected modules were unchanged; the final MCP selection was rerun
  after the final changes.
- Earlier diagnosis rerun of five affected cases: **5 passed**. Initial
  attempts exposed a removed-membership fixture constraint and missing child
  process `DATABASE_URL`; both were corrected in the disposable test setup.
- Final Ruff, Black, Python compilation, and `git diff --check`: **passed**.
- The complete CI-equivalent backend suite has **not** been run and remains a
  required gate before the final Phase 3.4 pull request.

No Gemini, Qwen, Nomic, hosted embedding, or live GitHub requests were made.
GitHub-related tests used mocked transport. No existing database, Docker
volume, Kubernetes resource, or production data was modified.

## Remaining gates

Phase 3.4H is not included. Workspace-scoped MCP content reads remain disabled.
Before any staged activation, the complete backend suite and final cross-phase
security integration must pass, including publication revocation, exact
revision and canonical citation checks, worker/report interactions, and
transport-level session isolation. Activation requires separate owner approval.
