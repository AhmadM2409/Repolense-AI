"""Shared workspace provisioning and fail-closed profile association helpers."""

from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.user import User
from core.models.workspace import Workspace, WorkspaceMembership

_DEFAULT_WORKSPACE_LOCK_NAMESPACE = 1380273235


async def lock_default_workspace_provisioning(db: AsyncSession, user_ids: list[str]) -> None:
    """Serialize default-workspace creation for the selected users on PostgreSQL.

    The second advisory-lock key is PostgreSQL's stable-for-this-database hash of
    the user UUID. A collision only serializes unrelated provisioning; it cannot
    weaken row constraints. Callers sort IDs before invoking this helper.
    """
    if db.bind.dialect.name != "postgresql":
        return
    for user_id in sorted(set(user_ids)):
        await db.execute(
            text("SELECT pg_advisory_xact_lock(:namespace, hashtext(:user_id))"),
            {"namespace": _DEFAULT_WORKSPACE_LOCK_NAMESPACE, "user_id": user_id},
        )


async def lock_default_workspace_for_profile(db: AsyncSession, user_id: str) -> Workspace:
    """Return the active personal workspace after locking/revalidating its owner.

    Existing rows follow Workspace → Membership → User lock order. A missing
    default workspace is not silently repaired by profile creation; operators
    must use the gated, auditable reconciliation command.
    """
    workspace = await db.scalar(
        select(Workspace)
        .where(Workspace.created_by == user_id, Workspace.is_default.is_(True))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if workspace is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Default workspace is missing; controlled reconciliation is required",
        )
    if workspace.status != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Default workspace is not active",
        )

    membership = await db.scalar(
        select(WorkspaceMembership)
        .where(
            WorkspaceMembership.workspace_id == workspace.id,
            WorkspaceMembership.user_id == user_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    user = await db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if (
        workspace.created_by != user.id
        or membership is None
        or membership.role != "owner"
        or membership.status != "active"
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Default workspace ownership is not active; controlled reconciliation is required"
            ),
        )
    return workspace
