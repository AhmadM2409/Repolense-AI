"""MCP authorization adapter over the canonical Phase 3.4 resource policy.

The public MCP surface remains personal-owner-only. Workspace publication
resolution is internal validation only and never returns a resource grant or
content to an MCP client.
"""

from collections.abc import Awaitable, Callable
from types import MappingProxyType
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from core.services.authorization import require_active_user
from core.services.resource_authorization import (
    PersonalResourceAccessContext,
    PersonalResourceScope,
    ResourcePermission,
    WorkspacePublicationCandidate,
    WorkspacePublicationScope,
    _validate_workspace_publication_candidate,
    authorize_resource,
)

MCP_TOOL_PERMISSIONS = MappingProxyType(
    {
        "list_repositories": None,
        "list_revisions": ResourcePermission.REPOSITORY_READ,
        "search_source": ResourcePermission.RETRIEVAL,
        "read_source_excerpt": ResourcePermission.EVIDENCE_READ,
    }
)
_WORKSPACE_READ_PERMISSIONS = frozenset(
    {
        ResourcePermission.MCP_READ,
        ResourcePermission.REPOSITORY_READ,
        ResourcePermission.RETRIEVAL,
        ResourcePermission.EVIDENCE_READ,
    }
)
Executor = Callable[[AsyncSession, str, str, Any], Awaitable[dict[str, Any]]]


def _deny() -> HTTPException:
    return HTTPException(status_code=404, detail="Resource not found")


async def _authorize_personal(
    db: AsyncSession,
    principal_id: str,
    repository_id: Any,
    revision_id: Any | None,
    permission: ResourcePermission,
) -> PersonalResourceAccessContext:
    return await authorize_resource(
        db,
        principal_id,
        PersonalResourceScope(repository_id, revision_id),
        permission,
    )


async def authorize_mcp_request(
    db: AsyncSession, principal_id: str, tool_name: str, arguments: Any
) -> PersonalResourceAccessContext | None:
    """Authorize the current tool request from authenticated identity and DB state.

    The principal is supplied by the per-process JWT authenticator, never by
    MCP arguments. Tool argument contracts are strict and expose no workspace,
    owner, role, publication, permission, or authorization claims.
    """
    if tool_name not in MCP_TOOL_PERMISSIONS:
        raise HTTPException(status_code=404, detail="Tool not found")
    permission = MCP_TOOL_PERMISSIONS[tool_name]
    if permission is None:
        await require_active_user(db, principal_id)
        return None
    return await _authorize_personal(
        db,
        principal_id,
        arguments.repository_id,
        getattr(arguments, "revision_id", None),
        permission,
    )


async def revalidate_mcp_response(
    db: AsyncSession,
    principal_id: str,
    tool_name: str,
    arguments: Any,
    result: Any,
) -> None:
    """Revalidate every returned resource immediately before serialization."""
    if not isinstance(result, dict):
        raise _deny()
    if tool_name == "list_repositories":
        items = result.get("items")
        if not isinstance(items, list):
            raise _deny()
        for item in items:
            if not isinstance(item, dict) or "id" not in item:
                raise _deny()
            await _authorize_personal(
                db, principal_id, item["id"], None, ResourcePermission.REPOSITORY_READ
            )
        return

    permission = MCP_TOOL_PERMISSIONS.get(tool_name)
    if permission is None:
        raise HTTPException(status_code=404, detail="Tool not found")
    repository_id = arguments.repository_id
    if tool_name == "list_revisions":
        items = result.get("items")
        if not isinstance(items, list):
            raise _deny()
        await _authorize_personal(
            db, principal_id, repository_id, None, ResourcePermission.REPOSITORY_READ
        )
        for item in items:
            if (
                not isinstance(item, dict)
                or "id" not in item
                or str(item.get("repository_id")) != str(repository_id)
            ):
                raise _deny()
            await _authorize_personal(
                db,
                principal_id,
                repository_id,
                item["id"],
                ResourcePermission.REPOSITORY_READ,
            )
        return

    revision_id = arguments.revision_id
    if str(result.get("repository_id")) != str(repository_id) or str(
        result.get("revision_id")
    ) != str(revision_id):
        raise _deny()
    await _authorize_personal(db, principal_id, repository_id, revision_id, permission)


async def execute_authorized(
    db: AsyncSession,
    principal_id: str,
    tool_name: str,
    arguments: Any,
    executor: Executor,
) -> dict[str, Any]:
    """Apply request and response-boundary authorization around tool execution."""
    await authorize_mcp_request(db, principal_id, tool_name, arguments)
    result = await executor(db, principal_id, tool_name, arguments)
    await revalidate_mcp_response(db, principal_id, tool_name, arguments, result)
    return result


async def validate_workspace_publication_candidate(
    db: AsyncSession,
    principal_id: str,
    scope: WorkspacePublicationScope,
    permission: ResourcePermission | str,
) -> WorkspacePublicationCandidate:
    """Validate an internal workspace candidate without activating MCP access.

    This helper is not registered as an MCP tool or resource. Both the MCP
    channel permission and the operation-specific read permission are checked
    against current state. The externally reachable authorization core still
    denies every workspace scope, and no content is returned here.
    """
    try:
        requested = ResourcePermission(permission)
    except (ValueError, TypeError):
        raise HTTPException(status_code=403, detail="Permission denied") from None
    if requested not in _WORKSPACE_READ_PERMISSIONS:
        raise HTTPException(status_code=403, detail="Permission denied")
    await _validate_workspace_publication_candidate(
        db, principal_id, scope, ResourcePermission.MCP_READ
    )
    return await _validate_workspace_publication_candidate(db, principal_id, scope, requested)
