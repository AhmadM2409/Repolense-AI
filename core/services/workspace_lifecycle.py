"""Transactional workspace lifecycle, independent of repository authorization."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.user import User
from core.models.workspace import Workspace, WorkspaceAuditEvent, WorkspaceMembership
from core.services.workspace_provisioning import lock_default_workspace_provisioning

Role = Literal["administrator", "maintainer", "viewer"]
Action = Literal["propose", "accept", "reject", "role", "suspend", "remove", "transfer"]


def _missing() -> HTTPException:
    return HTTPException(404, "Workspace or membership not found")


def _conflict(message: str) -> HTTPException:
    return HTTPException(409, message)


def _audit(db: AsyncSession, workspace: Workspace, actor: str, action: str, **details):
    db.add(
        WorkspaceAuditEvent(
            workspace_id=workspace.id,
            actor_kind="user",
            actor_id=actor,
            actor_reference=None,
            action=action,
            details=details,
        )
    )


async def create(db: AsyncSession, actor: str, name: str) -> Workspace:
    if actor not in await _active_users(db, {actor}):
        raise _missing()
    workspace = Workspace(name=name, created_by=actor)
    db.add(workspace)
    await db.flush()
    db.add(WorkspaceMembership(workspace_id=workspace.id, user_id=actor, role="owner"))
    _audit(db, workspace, actor, "workspace_created", owner_id=actor)
    await db.flush()
    return workspace


async def create_default_personal(db: AsyncSession, actor: str) -> Workspace:
    """Provision one active personal workspace without taking transaction ownership.

    Registration calls this after flushing the new User and commits only after the
    workspace, Owner membership, and audit event have all been flushed. The
    per-user transaction advisory lock coordinates this path with the controlled
    historical repair path. Existing workspace/member rows follow the normal row
    lock order; when provisioning a genuinely new user those rows do not yet exist,
    so the active User row is checked before the new workspace and membership are
    inserted. Database uniqueness constraints remain the final duplicate guard.
    """
    await lock_default_workspace_provisioning(db, [actor])
    workspace = await db.scalar(
        select(Workspace)
        .where(Workspace.created_by == actor, Workspace.is_default.is_(True))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if workspace is not None:
        members = (
            await db.scalars(
                select(WorkspaceMembership)
                .where(WorkspaceMembership.workspace_id == workspace.id)
                .order_by(WorkspaceMembership.user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).all()
        owner = next((m for m in members if m.user_id == actor), None)
        if (
            workspace.status == "active"
            and owner is not None
            and _is_owner(owner)
            and actor in await _active_users(db, {actor})
        ):
            return workspace
        raise _conflict("Default workspace state requires controlled reconciliation")

    # For a new user no Workspace or Membership row exists to lock first.
    if actor not in await _active_users(db, {actor}):
        raise _missing()
    workspace = Workspace(
        name="Personal workspace",
        created_by=actor,
        is_default=True,
        status="active",
    )
    db.add(workspace)
    await db.flush()
    owner = WorkspaceMembership(
        workspace_id=workspace.id,
        user_id=actor,
        role="owner",
        status="active",
    )
    db.add(owner)
    _audit(db, workspace, actor, "workspace_created", owner_id=actor, personal_default=True)
    await db.flush()
    return workspace


async def visible(db: AsyncSession, actor: str, workspace_id: str | None = None):
    query = (
        select(Workspace, WorkspaceMembership)
        .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
        .where(
            WorkspaceMembership.user_id == actor,
            WorkspaceMembership.status.in_(("active", "pending")),
            Workspace.status != "deleted",
        )
        .order_by(Workspace.id)
    )
    if workspace_id is not None:
        query = query.where(Workspace.id == workspace_id)
    return (await db.execute(query)).all()


async def roster(db: AsyncSession, actor: str, workspace_id: str):
    workspace, members = await _locked(db, workspace_id)
    if not _is_owner(members.get(actor)) or actor not in await _active_users(db, {actor}):
        raise _missing()
    return list(members.values())


async def _locked(db: AsyncSession, workspace_id: str):
    workspace = await db.scalar(
        select(Workspace)
        .where(Workspace.id == workspace_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if workspace is None or workspace.status == "deleted":
        raise _missing()
    members = (
        await db.scalars(
            select(WorkspaceMembership)
            .where(WorkspaceMembership.workspace_id == workspace_id)
            .order_by(WorkspaceMembership.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    return workspace, {member.user_id: member for member in members}


async def _active_users(db: AsyncSession, ids: set[str]) -> set[str]:
    return set(
        (
            await db.scalars(
                select(User.id)
                .where(User.id.in_(ids), User.is_active.is_(True))
                .order_by(User.id)
                .with_for_update(read=True)
            )
        ).all()
    )


def _is_owner(member: WorkspaceMembership | None) -> bool:
    return member is not None and member.role == "owner" and member.status == "active"


async def suspend(db: AsyncSession, actor: str, workspace_id: str) -> Workspace:
    workspace, members = await _locked(db, workspace_id)
    if not _is_owner(members.get(actor)) or actor not in await _active_users(db, {actor}):
        raise _missing()
    if workspace.status != "active":
        raise _conflict("Workspace is already suspended")
    workspace.status = "suspended"
    _audit(db, workspace, actor, "workspace_suspended", previous_status="active")
    await db.flush()
    return workspace


async def change_member(
    db: AsyncSession,
    actor: str,
    workspace_id: str,
    target: str,
    action: Action,
    role: Role | None = None,
) -> WorkspaceMembership:
    workspace, members = await _locked(db, workspace_id)
    member = members.get(target)
    response = action in ("accept", "reject")
    if response:
        if actor != target or member is None or member.status != "pending":
            raise _missing()
    elif not _is_owner(members.get(actor)):
        raise _missing()
    ids = {actor, target} | {m.user_id for m in members.values() if m.role == "owner"}
    active = await _active_users(db, ids)
    if actor not in active:
        raise _missing()
    if workspace.status != "active" and action != "reject":
        raise _conflict("Workspace is suspended")
    if action in ("propose", "role", "transfer") and target not in active:
        raise _missing()

    actor_role_before = members[actor].role
    before = {} if member is None else {"role": member.role, "status": member.status}
    details = {"target_id": target, "before": before}
    if action == "propose":
        if member is not None:
            raise _conflict("Membership already exists")
        if role not in ("administrator", "maintainer", "viewer"):
            raise _conflict("A non-Owner role is required")
        member = WorkspaceMembership(
            workspace_id=workspace_id, user_id=target, role=role, status="pending"
        )
        db.add(member)
        members[target] = member
    else:
        if member is None:
            raise _missing()
        _transition(workspace, members[actor], member, action, role)
    if workspace.status == "active" and not any(
        _is_owner(m) and m.user_id in active for m in members.values()
    ):
        raise _conflict("Active workspace requires an active Owner")
    _audit(
        db,
        workspace,
        actor,
        f"membership_{action}",
        **details,
        after={"role": member.role, "status": member.status},
        actor_role_before=actor_role_before,
        actor_role_after=members[actor].role,
    )
    await db.flush()
    return member


def _transition(workspace, actor, member, action, role):
    if action == "accept":
        member.status = "active"
    elif action in ("reject", "remove"):
        if member.status == "removed":
            raise _conflict("Membership is already removed")
        member.status = "removed"
        member.removed_at = datetime.now(UTC)
    elif member.status != "active":
        raise _conflict("Target membership must be active")
    elif action == "suspend":
        member.status = "suspended"
    elif action == "role":
        if role not in ("administrator", "maintainer", "viewer") or member.role == "owner":
            raise _conflict("Use ownership transfer for Owner role changes")
        member.role = role
    elif action == "transfer":
        if workspace.is_default or actor is member or member.role == "owner":
            raise _conflict("Workspace or successor is ineligible for ownership transfer")
        member.role = "owner"
        actor.role = "administrator"
