"""Current-state authorization for durable Review jobs and their report content.

The Review queue remains personal-only at every public and worker entry point.
The workspace policy below is deliberately service-private groundwork: it grants
metadata/report authorization only to callers that already possess an internal
job id, and it does not permit submission, execution, or a public read route.
"""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import Profile, Review, User
from core.services.authorization import require_active_user
from core.services.workspace_authorization import (
    ROLE_PERMISSIONS,
    WorkspacePermission,
    WorkspaceRole,
)


class JobPermission(StrEnum):
    METADATA_READ = "job.read"
    MANAGE = "job.manage"
    REPORT_READ = "report.read"


@dataclass(frozen=True, slots=True)
class AuthorizedJob:
    job_id: str
    scope_kind: str
    submitted_by_user_id: str
    profile_id: str
    workspace_id: str | None
    publication_id: str | None
    repository_id: str | None
    revision_id: str | None
    permission: JobPermission
    role: WorkspaceRole | None = None


def _uuid(value, *, status=404):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status, "Job not found") from None


def _permission(value):
    try:
        return JobPermission(value)
    except (ValueError, TypeError):
        raise HTTPException(403, "Permission denied") from None


def _identity(job_id):
    return select(
        Review.id,
        Review.scope_kind,
        Review.submitted_by_user_id,
        Review.personal_owner_user_id,
        Review.profile_id,
        Review.workspace_id,
        Review.publication_id,
        Review.scope_repository_id,
        Review.revision_id,
        Review.job_type,
        Review.report_kind,
        Review.status,
    ).where(Review.id == job_id)


async def authorize_personal_job(
    db: AsyncSession,
    job_id,
    principal_id,
    permission: JobPermission | str = JobPermission.METADATA_READ,
) -> AuthorizedJob:
    """Preserve owner-only public access; caller cannot supply a workspace scope."""
    normalized_permission = _permission(permission)
    principal = _uuid(principal_id, status=401)
    identity = (await db.execute(_identity(_uuid(job_id)))).one_or_none()
    if identity is None or identity.scope_kind != "personal":
        raise HTTPException(404, "Job not found")
    await require_active_user(db, principal)
    valid = await db.scalar(
        select(Review.id)
        .join(Profile, Profile.id == Review.profile_id)
        .join(User, User.id == Profile.user_id)
        .where(
            Review.id == identity.id,
            Review.scope_kind == "personal",
            Review.submitted_by_user_id == principal,
            Review.personal_owner_user_id == principal,
            Profile.user_id == principal,
            User.is_active.is_(True),
        )
    )
    if valid is None:
        raise HTTPException(404, "Job not found")
    if normalized_permission is JobPermission.REPORT_READ and (
        identity.job_type != "review" or identity.report_kind != "evidence"
    ):
        raise HTTPException(404, "Report not found")
    return AuthorizedJob(
        str(identity.id),
        "personal",
        str(identity.submitted_by_user_id),
        str(identity.profile_id),
        None,
        None,
        str(identity.scope_repository_id) if identity.scope_repository_id else None,
        str(identity.revision_id) if identity.revision_id else None,
        normalized_permission,
    )


async def authorize_workspace_job(
    db: AsyncSession,
    job_id,
    principal_id,
    permission: JobPermission | str = JobPermission.METADATA_READ,
) -> AuthorizedJob:
    """Internal metadata/report policy. This is not used by any public route or worker.

    Publication and pin authorization is revalidated through the Phase 3.4E
    locked scope resolver. The resolved role is then checked against the exact
    JOB_READ or REPORT_READ permission; retrieval permission is not used as an
    authorization substitute. Workspace job mutation remains disabled.
    """
    normalized_permission = _permission(permission)
    if normalized_permission is JobPermission.MANAGE:
        # Workspace job submission, cancellation and execution are not activated.
        raise HTTPException(403, "Workspace job management is not enabled")
    principal = _uuid(principal_id, status=401)
    identity = (await db.execute(_identity(_uuid(job_id)))).one_or_none()
    if identity is None or identity.scope_kind != "workspace":
        raise HTTPException(404, "Job not found")
    if (
        identity.job_type == "github_ingestion"
        or not identity.workspace_id
        or not identity.publication_id
        or not identity.scope_repository_id
        or not identity.revision_id
    ):
        raise HTTPException(404, "Job not found")

    from core.services import workspace_retrieval
    from core.services.resource_authorization import ResourcePermission

    context = workspace_retrieval.WorkspacePublicationRetrievalContext(
        principal_id=principal,
        workspace_id=identity.workspace_id,
        publication_id=identity.publication_id,
        repository_id=identity.scope_repository_id,
        revision_ids=(identity.revision_id,),
        permission=ResourcePermission.RETRIEVAL,
    )
    current = await workspace_retrieval._authorize(db, context)
    try:
        role = WorkspaceRole(current.permission_role)
    except (ValueError, TypeError):
        raise HTTPException(403, "Permission denied") from None
    workspace_permission = {
        JobPermission.METADATA_READ: WorkspacePermission.JOB_READ,
        JobPermission.MANAGE: WorkspacePermission.JOB_MANAGE,
        JobPermission.REPORT_READ: WorkspacePermission.REPORT_READ,
    }[normalized_permission]
    if workspace_permission not in ROLE_PERMISSIONS[role]:
        raise HTTPException(403, "Permission denied")
    if (
        role not in {WorkspaceRole.OWNER, WorkspaceRole.ADMINISTRATOR}
        and identity.submitted_by_user_id != principal
    ):
        raise HTTPException(404, "Job not found")
    if normalized_permission is JobPermission.REPORT_READ and (
        identity.job_type != "review"
        or identity.report_kind != "evidence"
        or identity.status != "complete"
    ):
        raise HTTPException(404, "Report not found")
    return AuthorizedJob(
        str(identity.id),
        "workspace",
        str(identity.submitted_by_user_id),
        str(identity.profile_id),
        str(identity.workspace_id),
        str(identity.publication_id),
        str(identity.scope_repository_id),
        str(identity.revision_id),
        normalized_permission,
        role,
    )


async def authorize_report_content(db: AsyncSession, job_id, principal_id) -> AuthorizedJob:
    """Separate report permission from job metadata; public callers remain personal-only."""
    return await authorize_personal_job(
        db, job_id, principal_id, permission=JobPermission.REPORT_READ
    )


async def authorize_attempt(db: AsyncSession, attempt):
    """Revalidate a worker's submitter authority using user → profile → job locks.

    A worker identity/token only fences an attempt; it never replaces the
    original submitter's active personal ownership. Workspace execution is
    fail-closed until a separately approved activation milestone.
    """
    job_id = _uuid(attempt.job_id)
    submitter = _uuid(attempt.user_id, status=401)
    identity = (await db.execute(_identity(job_id))).one_or_none()
    if identity is None:
        from core.services.job_queue import LostAttemptError

        raise LostAttemptError()
    if identity.scope_kind != "personal" or identity.submitted_by_user_id != submitter:
        raise HTTPException(403, "Job authorization revoked")

    user_id = await db.scalar(
        select(User.id).where(User.id == submitter, User.is_active.is_(True)).with_for_update()
    )
    if user_id is None:
        raise HTTPException(403, "Job authorization revoked")
    profile = await db.scalar(
        select(Profile)
        .where(Profile.id == identity.profile_id, Profile.user_id == submitter)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if profile is None:
        raise HTTPException(403, "Job authorization revoked")
    job = await db.scalar(
        select(Review)
        .where(Review.id == job_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        job is None
        or job.scope_kind != "personal"
        or job.submitted_by_user_id != submitter
        or job.personal_owner_user_id != submitter
        or job.profile_id != profile.id
    ):
        raise HTTPException(403, "Job authorization revoked")
    from core.services.job_queue import assert_attempt

    assert_attempt(job, attempt)
    return job


async def workspace_job_metadata(db: AsyncSession, job_id, principal_id) -> dict:
    """Return only the approved workspace job metadata projection, never report content."""
    access = await authorize_workspace_job(db, job_id, principal_id)
    row = (
        await db.execute(
            select(
                Review.id,
                Review.job_type,
                Review.status,
                Review.submitted_by_user_id,
                Review.workspace_id,
                Review.publication_id,
                Review.scope_repository_id,
                Review.revision_id,
                Review.created_at,
                Review.updated_at,
                Review.started_at,
                Review.completed_at,
                Review.progress_stage,
                Review.progress_pct,
                Review.attempt_count,
            ).where(Review.id == access.job_id)
        )
    ).one()
    return {
        "id": str(row.id),
        "job_type": row.job_type,
        "status": row.status,
        "submitted_by_user_id": str(row.submitted_by_user_id),
        "workspace_id": str(row.workspace_id),
        "publication_id": str(row.publication_id),
        "repository_id": str(row.scope_repository_id),
        "revision_id": str(row.revision_id),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "started_at": row.started_at,
        "completed_at": row.completed_at,
        "progress_stage": row.progress_stage,
        "progress_pct": row.progress_pct,
        "attempt_count": row.attempt_count,
    }
