"""Validated, idempotent default-workspace backfill for controlled repair runs."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.profile import Profile
from core.models.user import User
from core.models.workspace import Workspace, WorkspaceMembership, WorkspaceProfile


async def ensure_default_workspaces(db: AsyncSession) -> None:
    """Ensure each existing user has one default workspace and initial owner.

    This service is deliberately not called by authorization paths and never grants
    repository access; it is intended for audited administrative repair only. The
    caller must keep this operation in one database transaction and roll it back on
    any exception. This function uses a savepoint, flushes but never commits, and
    refuses to start outside a caller-owned transaction.
    """
    if not db.in_transaction():
        raise RuntimeError("workspace backfill requires a caller-owned transaction")
    async with db.begin_nested():
        await _ensure_default_workspaces(db)


async def _ensure_default_workspaces(db: AsyncSession) -> None:
    """Perform the backfill inside the caller's transaction/savepoint."""
    users = (await db.execute(select(User).order_by(User.id).with_for_update())).scalars().all()
    for user in users:
        workspace = (
            await db.execute(
                select(Workspace)
                .where(Workspace.created_by == user.id, Workspace.is_default.is_(True))
                .with_for_update()
            )
        ).scalar_one_or_none()
        if workspace is None:
            workspace = Workspace(
                name="Personal workspace",
                created_by=user.id,
                is_default=True,
                status="active" if user.is_active else "suspended",
            )
            db.add(workspace)
            await db.flush()
        elif workspace.status == "deleted":
            raise ValueError("deleted default workspace requires audited recovery")
        expected_status = "active" if user.is_active else "suspended"
        memberships = (
            (
                await db.execute(
                    select(WorkspaceMembership)
                    .where(WorkspaceMembership.workspace_id == workspace.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        owner = next((m for m in memberships if m.user_id == user.id and m.role == "owner"), None)
        if owner is None:
            owner = WorkspaceMembership(
                workspace_id=workspace.id,
                user_id=user.id,
                role="owner",
                status=expected_status,
            )
            db.add(owner)
        elif owner.status != expected_status:
            raise ValueError("default owner status mismatch requires audited recovery")
        if workspace.status != expected_status:
            raise ValueError("default workspace status mismatch requires audited recovery")
        profiles = (
            (
                await db.execute(
                    select(Profile).where(Profile.user_id == user.id).order_by(Profile.id)
                )
            )
            .scalars()
            .all()
        )
        for profile in profiles:
            association = await db.get(WorkspaceProfile, (workspace.id, profile.id))
            if association is None:
                existing = (
                    await db.execute(
                        select(WorkspaceProfile).where(WorkspaceProfile.profile_id == profile.id)
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    raise ValueError("profile is already associated with a different workspace")
                db.add(
                    WorkspaceProfile(
                        workspace_id=workspace.id,
                        profile_id=profile.id,
                        user_id=user.id,
                    )
                )
            elif association.user_id != profile.user_id:
                raise ValueError("profile workspace owner attribution mismatch")
    await db.flush()

    # A partial unique index can prevent two active owners, but cannot require one.
    # Validate the backfilled invariant explicitly before the caller commits.
    for user in users:
        workspace = (
            await db.execute(
                select(Workspace).where(
                    Workspace.created_by == user.id, Workspace.is_default.is_(True)
                )
            )
        ).scalar_one()
        owner_count = await db.scalar(
            select(WorkspaceMembership.id)
            .where(
                WorkspaceMembership.workspace_id == workspace.id,
                WorkspaceMembership.role == "owner",
                WorkspaceMembership.status == "active",
            )
            .limit(1)
        )
        if workspace.status == "active" and owner_count is None:
            raise ValueError("active workspace must have an active Owner")
