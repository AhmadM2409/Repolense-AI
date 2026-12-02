"""Deny-by-default workspace permission checks.

Workspace permissions are deliberately separate from resource permissions. The
resource entries document the approved future role matrix; they remain unavailable
until Phase 3.4 implements tenant isolation.
"""

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.user import User
from core.models.workspace import Workspace, WorkspaceMembership


class WorkspaceRole(StrEnum):
    OWNER = "owner"
    ADMINISTRATOR = "administrator"
    MAINTAINER = "maintainer"
    VIEWER = "viewer"


class WorkspacePermission(StrEnum):
    METADATA_READ = "workspace.metadata.read"
    MEMBERS_READ = "workspace.members.read"
    MEMBERS_PROPOSE = "workspace.members.propose"
    MEMBERS_SUSPEND = "workspace.members.suspend"
    MEMBERS_REMOVE = "workspace.members.remove"
    MEMBERS_ROLE_CHANGE = "workspace.members.role.change"
    CONFIGURE = "workspace.configure"
    OWNERSHIP_TRANSFER = "workspace.ownership.transfer"
    WORKSPACE_SUSPEND = "workspace.suspend"
    AUDIT_READ = "workspace.audit.read"
    SUSPENDED_METADATA_READ = "workspace.suspended_metadata.read"

    REPOSITORY_READ = "repository.read"
    REPOSITORY_CREATE = "repository.create"
    REPOSITORY_DELETE = "repository.delete"
    INDEX_REINDEX = "index.reindex"
    RAG_SEARCH = "rag.search"
    CANONICAL_EVIDENCE_READ = "canonical_evidence.read"
    REPORT_READ = "report.read"
    REPORT_GENERATE = "report.generate"
    JOB_READ = "job.read"
    JOB_MANAGE = "job.manage"
    MCP_READ = "mcp.read"
    MCP_MUTATE = "mcp.mutate"


WORKSPACE_PERMISSIONS = frozenset(
    {
        WorkspacePermission.METADATA_READ,
        WorkspacePermission.MEMBERS_READ,
        WorkspacePermission.MEMBERS_PROPOSE,
        WorkspacePermission.MEMBERS_SUSPEND,
        WorkspacePermission.MEMBERS_REMOVE,
        WorkspacePermission.MEMBERS_ROLE_CHANGE,
        WorkspacePermission.CONFIGURE,
        WorkspacePermission.OWNERSHIP_TRANSFER,
        WorkspacePermission.WORKSPACE_SUSPEND,
        WorkspacePermission.AUDIT_READ,
        WorkspacePermission.SUSPENDED_METADATA_READ,
    }
)
FUTURE_RESOURCE_PERMISSIONS = frozenset(set(WorkspacePermission) - WORKSPACE_PERMISSIONS)


def _permissions(*permissions: WorkspacePermission) -> frozenset[WorkspacePermission]:
    return frozenset(permissions)


# This is the approved plan's role matrix. Resource permissions are descriptive
# only and cannot authorize anything until explicitly activated in Phase 3.4.
ROLE_PERMISSIONS = MappingProxyType(
    {
        WorkspaceRole.OWNER: _permissions(
            *WORKSPACE_PERMISSIONS,
            WorkspacePermission.REPOSITORY_READ,
            WorkspacePermission.REPOSITORY_CREATE,
            WorkspacePermission.REPOSITORY_DELETE,
            WorkspacePermission.INDEX_REINDEX,
            WorkspacePermission.RAG_SEARCH,
            WorkspacePermission.CANONICAL_EVIDENCE_READ,
            WorkspacePermission.REPORT_READ,
            WorkspacePermission.REPORT_GENERATE,
            WorkspacePermission.JOB_READ,
            WorkspacePermission.JOB_MANAGE,
            WorkspacePermission.MCP_READ,
        ),
        WorkspaceRole.ADMINISTRATOR: _permissions(
            WorkspacePermission.METADATA_READ,
            WorkspacePermission.MEMBERS_READ,
            WorkspacePermission.MEMBERS_PROPOSE,
            WorkspacePermission.MEMBERS_SUSPEND,
            WorkspacePermission.MEMBERS_REMOVE,
            WorkspacePermission.MEMBERS_ROLE_CHANGE,
            WorkspacePermission.CONFIGURE,
            WorkspacePermission.AUDIT_READ,
            WorkspacePermission.REPOSITORY_READ,
            WorkspacePermission.REPOSITORY_CREATE,
            WorkspacePermission.REPOSITORY_DELETE,
            WorkspacePermission.INDEX_REINDEX,
            WorkspacePermission.RAG_SEARCH,
            WorkspacePermission.CANONICAL_EVIDENCE_READ,
            WorkspacePermission.REPORT_READ,
            WorkspacePermission.REPORT_GENERATE,
            WorkspacePermission.JOB_READ,
            WorkspacePermission.JOB_MANAGE,
            WorkspacePermission.MCP_READ,
        ),
        WorkspaceRole.MAINTAINER: _permissions(
            WorkspacePermission.METADATA_READ,
            WorkspacePermission.REPOSITORY_READ,
            WorkspacePermission.REPOSITORY_CREATE,
            WorkspacePermission.INDEX_REINDEX,
            WorkspacePermission.RAG_SEARCH,
            WorkspacePermission.CANONICAL_EVIDENCE_READ,
            WorkspacePermission.REPORT_READ,
            WorkspacePermission.REPORT_GENERATE,
            WorkspacePermission.JOB_READ,
            WorkspacePermission.JOB_MANAGE,
            WorkspacePermission.MCP_READ,
        ),
        WorkspaceRole.VIEWER: _permissions(
            WorkspacePermission.METADATA_READ,
            WorkspacePermission.REPOSITORY_READ,
            WorkspacePermission.RAG_SEARCH,
            WorkspacePermission.CANONICAL_EVIDENCE_READ,
            WorkspacePermission.REPORT_READ,
            WorkspacePermission.JOB_READ,
            WorkspacePermission.MCP_READ,
        ),
    }
)


@dataclass(frozen=True, slots=True)
class WorkspaceAuthorization:
    """Minimal authorization result; it contains no resource access grant."""

    workspace_id: str
    principal_id: str
    role: WorkspaceRole
    permission: WorkspacePermission


def _coerce_permission(permission: WorkspacePermission | str) -> WorkspacePermission:
    try:
        return WorkspacePermission(permission)
    except (ValueError, TypeError):
        raise HTTPException(status_code=403, detail="Permission denied") from None


def _coerce_uuid(value: str | UUID) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=404, detail="Workspace or membership not found") from None


def _role_allows(role: WorkspaceRole | str, permission: WorkspacePermission) -> bool:
    """Evaluate the immutable role contract, returning false for invalid DB values."""
    try:
        normalized_role = WorkspaceRole(role)
    except (ValueError, TypeError):
        return False
    return permission in ROLE_PERMISSIONS[normalized_role]


async def authorize_workspace_permission(
    db: AsyncSession,
    principal_id: str | UUID | None,
    workspace_id: str | UUID,
    permission: WorkspacePermission | str,
) -> WorkspaceAuthorization:
    """Authorize an active member using one current-database snapshot.

    ``principal_id`` must come from the authenticated request context. No role is
    accepted from the caller. Future resource permissions are intentionally denied
    here even though the approved role matrix records their eventual policy.
    """
    normalized_permission = _coerce_permission(permission)
    if normalized_permission not in WORKSPACE_PERMISSIONS:
        raise HTTPException(status_code=403, detail="Permission is not enabled")
    try:
        principal = str(UUID(str(principal_id)))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=401, detail="Invalid authentication credentials") from None
    workspace = _coerce_uuid(workspace_id)

    # Select scalar columns so an identity-map cached ORM instance cannot supply
    # stale activity, membership, workspace, or role state.
    result = await db.execute(
        select(
            User.is_active,
            Workspace.status,
            WorkspaceMembership.role,
            WorkspaceMembership.status,
        )
        .select_from(User)
        .join(WorkspaceMembership, WorkspaceMembership.user_id == User.id)
        .join(Workspace, Workspace.id == WorkspaceMembership.workspace_id)
        .where(User.id == principal, Workspace.id == workspace)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Workspace or membership not found")
    user_is_active, workspace_status, role_value, membership_status = row
    if not user_is_active:
        raise HTTPException(status_code=401, detail="Invalid authentication credentials")
    if membership_status != "active":
        raise HTTPException(status_code=404, detail="Workspace or membership not found")
    try:
        role = WorkspaceRole(role_value)
    except (ValueError, TypeError):
        raise HTTPException(status_code=403, detail="Permission denied") from None
    if workspace_status == "suspended":
        if normalized_permission is not WorkspacePermission.SUSPENDED_METADATA_READ:
            raise HTTPException(status_code=404, detail="Workspace or membership not found")
        if role is not WorkspaceRole.OWNER:
            raise HTTPException(status_code=403, detail="Permission denied")
    elif workspace_status != "active":
        raise HTTPException(status_code=404, detail="Workspace or membership not found")
    elif normalized_permission is WorkspacePermission.SUSPENDED_METADATA_READ:
        raise HTTPException(status_code=403, detail="Permission denied")
    if not _role_allows(role, normalized_permission):
        raise HTTPException(status_code=403, detail="Permission denied")
    return WorkspaceAuthorization(workspace, principal, role, normalized_permission)
