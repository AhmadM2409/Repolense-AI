"""Fail-closed resource authorization for personal and publication scopes.

Workspace publication candidates are fully checked against current database
state, but shared resource access is intentionally not activated in Phase 3.4C.
No route or retrieval service should treat a candidate as an access grant.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TypeAlias
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from core.models.profile import Profile
from core.models.repository import Repository, RepositoryRevision
from core.models.user import User
from core.models.workspace import Workspace, WorkspaceMembership
from core.models.workspace_repository_publication import (
    WorkspaceRepositoryPublication,
    WorkspaceRepositoryRevisionPin,
)
from core.services.workspace_authorization import (
    ROLE_PERMISSIONS,
    WorkspacePermission,
    WorkspaceRole,
)


class ResourcePermission(StrEnum):
    """Allowlisted resource actions aligned with the approved Phase 3.4 matrix."""

    REPOSITORY_READ = "repository.read"
    REPOSITORY_CREATE = "repository.create"
    REPOSITORY_DELETE = "repository.delete"
    INDEX_REINDEX = "index.reindex"
    RETRIEVAL = "rag.search"
    EVIDENCE_READ = "canonical_evidence.read"
    REPORT_READ = "report.read"
    REPORT_GENERATE = "report.generate"
    JOB_READ = "job.read"
    JOB_CANCEL = "job.manage"
    MCP_READ = "mcp.read"


class ResourceScopeKind(StrEnum):
    PERSONAL = "personal"
    WORKSPACE_PUBLICATION = "workspace_publication"


@dataclass(frozen=True, slots=True)
class PersonalResourceScope:
    """Personal resource identity; profile and owner are derived from the DB."""

    repository_id: str | UUID
    revision_id: str | UUID | None = None


@dataclass(frozen=True, slots=True)
class WorkspacePublicationScope:
    """Exact workspace publication and pinned revision identity."""

    workspace_id: str | UUID
    repository_id: str | UUID
    publication_id: str | UUID
    revision_id: str | UUID


ResourceScope: TypeAlias = PersonalResourceScope | WorkspacePublicationScope


@dataclass(frozen=True, slots=True)
class PersonalResourceAccessContext:
    """Verified personal owner context for an existing resource operation."""

    scope_kind: ResourceScopeKind
    principal_id: str
    repository_id: str
    profile_id: str
    revision_id: str | None
    permission: ResourcePermission


@dataclass(frozen=True, slots=True)
class WorkspacePublicationCandidate:
    """Validated relationship only; this object never authorizes shared access."""

    scope_kind: ResourceScopeKind
    principal_id: str
    workspace_id: str
    repository_id: str
    profile_id: str
    publication_id: str
    revision_id: str
    resource_owner_id: str
    role: WorkspaceRole
    permission: ResourcePermission


_RESOURCE_TO_WORKSPACE_PERMISSION = {
    permission: WorkspacePermission(permission.value) for permission in ResourcePermission
}


def _id(value: str | UUID) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=404, detail="Resource not found") from None


def _principal(value: str | UUID | None) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=401, detail="Invalid authentication credentials") from None


def _permission(value: ResourcePermission | str) -> ResourcePermission:
    try:
        return ResourcePermission(value)
    except (ValueError, TypeError):
        raise HTTPException(status_code=403, detail="Permission denied") from None


def _publication_is_eligible(
    *,
    status: str,
    consented_at: datetime | None,
    published_by_user_id: str,
    resource_owner_id: str,
    approved_by_user_id: str | None,
    approved_at: datetime | None,
    revoked_by_user_id: str | None,
    revoked_at: datetime | None,
) -> bool:
    """Recheck lifecycle provenance in application code as well as DB constraints."""
    return (
        status == "active"
        and consented_at is not None
        and published_by_user_id == resource_owner_id
        and approved_by_user_id is not None
        and approved_at is not None
        and revoked_by_user_id is None
        and revoked_at is None
    )


def _requires_job_scope(permission: ResourcePermission) -> bool:
    return permission in {ResourcePermission.JOB_READ, ResourcePermission.JOB_CANCEL}


async def _resolve_personal_scope(
    db: AsyncSession,
    principal_id: str,
    scope: PersonalResourceScope,
    permission: ResourcePermission,
) -> PersonalResourceAccessContext:
    if _requires_job_scope(permission):
        raise HTTPException(status_code=403, detail="Job authorization requires a job scope")
    repository_id = _id(scope.repository_id)
    revision_id = _id(scope.revision_id) if scope.revision_id is not None else None
    stmt = (
        select(User.is_active, Profile.id, Profile.user_id, Repository.id, Repository.profile_id)
        .select_from(User)
        .join(Profile, Profile.user_id == User.id)
        .join(Repository, Repository.profile_id == Profile.id)
        .where(User.id == principal_id, Repository.id == repository_id)
    )
    if revision_id is not None:
        stmt = stmt.join(
            RepositoryRevision,
            and_(
                RepositoryRevision.id == revision_id,
                RepositoryRevision.repository_id == Repository.id,
                RepositoryRevision.profile_id == Profile.id,
            ),
        )
    row = (await db.execute(stmt)).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Resource not found")
    user_is_active, profile_id, owner_id, found_repository_id, found_profile_id = row
    if not user_is_active:
        raise HTTPException(status_code=401, detail="Invalid authentication credentials")
    # The join proves current User -> Profile -> Repository ownership. No caller
    # supplies an owner/profile claim and no workspace membership is consulted.
    if owner_id != principal_id or found_repository_id != repository_id:
        raise HTTPException(status_code=404, detail="Resource not found")
    if permission is ResourcePermission.REPORT_GENERATE:
        raise HTTPException(
            status_code=403,
            detail="Report generation requires its consent- and budget-aware service",
        )
    return PersonalResourceAccessContext(
        ResourceScopeKind.PERSONAL,
        principal_id,
        repository_id,
        str(profile_id),
        revision_id,
        permission,
    )


async def _validate_workspace_publication_candidate(
    db: AsyncSession,
    principal_id: str,
    scope: WorkspacePublicationScope,
    permission: ResourcePermission,
) -> WorkspacePublicationCandidate:
    """Validate current candidate provenance without producing an access grant.

    This deliberately private resolver is useful for security tests and future
    activation work. Its return type is named Candidate and is never returned by
    ``authorize_resource``.
    """
    if _requires_job_scope(permission):
        raise HTTPException(status_code=403, detail="Job authorization requires a job scope")
    workspace_id = _id(scope.workspace_id)
    repository_id = _id(scope.repository_id)
    publication_id = _id(scope.publication_id)
    revision_id = _id(scope.revision_id)
    resource_owner = aliased(User, name="resource_owner")

    stmt = (
        select(
            User.is_active,
            Workspace.status,
            Workspace.deleted_at,
            WorkspaceMembership.role,
            WorkspaceMembership.status,
            WorkspaceRepositoryPublication.profile_id,
            WorkspaceRepositoryPublication.resource_owner_id,
            WorkspaceRepositoryPublication.published_by_user_id,
            WorkspaceRepositoryPublication.status,
            WorkspaceRepositoryPublication.consented_at,
            WorkspaceRepositoryPublication.approved_by_user_id,
            WorkspaceRepositoryPublication.approved_at,
            WorkspaceRepositoryPublication.revoked_by_user_id,
            WorkspaceRepositoryPublication.revoked_at,
            resource_owner.is_active,
            RepositoryRevision.id,
        )
        .select_from(User)
        .join(
            WorkspaceMembership,
            and_(
                WorkspaceMembership.user_id == User.id,
                WorkspaceMembership.workspace_id == workspace_id,
            ),
        )
        .join(Workspace, Workspace.id == WorkspaceMembership.workspace_id)
        .join(
            WorkspaceRepositoryPublication,
            and_(
                WorkspaceRepositoryPublication.id == publication_id,
                WorkspaceRepositoryPublication.workspace_id == Workspace.id,
                WorkspaceRepositoryPublication.repository_id == repository_id,
            ),
        )
        .join(
            Profile,
            and_(
                Profile.id == WorkspaceRepositoryPublication.profile_id,
                Profile.user_id == WorkspaceRepositoryPublication.resource_owner_id,
            ),
        )
        .join(
            Repository,
            and_(
                Repository.id == WorkspaceRepositoryPublication.repository_id,
                Repository.profile_id == Profile.id,
            ),
        )
        .join(resource_owner, resource_owner.id == Profile.user_id)
        .join(
            RepositoryRevision,
            and_(
                RepositoryRevision.id == revision_id,
                RepositoryRevision.repository_id == Repository.id,
                RepositoryRevision.profile_id == Profile.id,
            ),
        )
        .join(
            WorkspaceRepositoryRevisionPin,
            and_(
                WorkspaceRepositoryRevisionPin.publication_id == WorkspaceRepositoryPublication.id,
                WorkspaceRepositoryRevisionPin.workspace_id == Workspace.id,
                WorkspaceRepositoryRevisionPin.repository_id == Repository.id,
                WorkspaceRepositoryRevisionPin.profile_id == Profile.id,
                WorkspaceRepositoryRevisionPin.revision_id == RepositoryRevision.id,
            ),
        )
        .where(User.id == principal_id)
    )
    row = (await db.execute(stmt)).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Resource not found")
    (
        principal_active,
        workspace_status,
        workspace_deleted_at,
        role_value,
        membership_status,
        profile_id,
        owner_id,
        published_by,
        publication_status,
        consented_at,
        approved_by,
        approved_at,
        revoked_by,
        revoked_at,
        owner_active,
        found_revision_id,
    ) = row
    if not principal_active or not owner_active:
        raise HTTPException(status_code=401, detail="Invalid authentication credentials")
    if workspace_status != "active" or workspace_deleted_at is not None:
        raise HTTPException(status_code=404, detail="Resource not found")
    if membership_status != "active":
        raise HTTPException(status_code=404, detail="Resource not found")
    try:
        role = WorkspaceRole(role_value)
    except (ValueError, TypeError):
        raise HTTPException(status_code=403, detail="Permission denied") from None
    workspace_permission = _RESOURCE_TO_WORKSPACE_PERMISSION[permission]
    if workspace_permission not in ROLE_PERMISSIONS[role]:
        raise HTTPException(status_code=403, detail="Permission denied")
    if not _publication_is_eligible(
        status=publication_status,
        consented_at=consented_at,
        published_by_user_id=published_by,
        resource_owner_id=owner_id,
        approved_by_user_id=approved_by,
        approved_at=approved_at,
        revoked_by_user_id=revoked_by,
        revoked_at=revoked_at,
    ):
        raise HTTPException(status_code=404, detail="Resource not found")
    return WorkspacePublicationCandidate(
        ResourceScopeKind.WORKSPACE_PUBLICATION,
        principal_id,
        workspace_id,
        repository_id,
        str(profile_id),
        publication_id,
        str(found_revision_id),
        str(owner_id),
        role,
        permission,
    )


async def authorize_resource(
    db: AsyncSession,
    principal_id: str | UUID | None,
    scope: ResourceScope,
    permission: ResourcePermission | str,
) -> PersonalResourceAccessContext:
    """Resolve personal ownership; validate then deny every workspace request.

    Valid workspace publication candidates are evaluated against current state,
    but 3.4C does not enable shared reads or mutations. Callers cannot turn a
    workspace ID, role, owner claim, publication, or pin into a grant.
    """
    principal = _principal(principal_id)
    requested_permission = _permission(permission)
    if isinstance(scope, PersonalResourceScope):
        return await _resolve_personal_scope(db, principal, scope, requested_permission)
    if isinstance(scope, WorkspacePublicationScope):
        is_active = await db.scalar(select(User.is_active).where(User.id == principal))
        if not is_active:
            raise HTTPException(status_code=401, detail="Invalid authentication credentials")
        # Keep the externally reachable result non-enumerating whether a valid
        # publication exists or not. Candidate validation remains internal-only.
        raise HTTPException(status_code=404, detail="Resource not found")
    raise HTTPException(status_code=403, detail="Resource scope is not enabled")
