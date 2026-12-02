"""Transactional workspace lifecycle, independent of repository authorization."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.user import User
from core.models.workspace import (
    Workspace,
    WorkspaceAuditEvent,
    WorkspaceMembership,
)
from core.services.workspace_authorization import (
    WorkspacePermission,
    WorkspaceRole,
    authorize_workspace_permission,
)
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
    rows = (await db.execute(query)).all()
    visible_rows = []
    for workspace, membership in rows:
        if workspace.status == "active" and membership.status == "pending":
            visible_rows.append((workspace, membership))
        elif workspace.status == "active" and membership.status == "active":
            await authorize_workspace_permission(
                db, actor, workspace.id, WorkspacePermission.METADATA_READ
            )
            visible_rows.append((workspace, membership))
        elif (
            workspace.status == "suspended"
            and membership.status == "active"
            and membership.role == "owner"
        ):
            await authorize_workspace_permission(
                db, actor, workspace.id, WorkspacePermission.SUSPENDED_METADATA_READ
            )
            visible_rows.append((workspace, membership))
    return visible_rows


async def roster(db: AsyncSession, actor: str, workspace_id: str):
    workspace, members = await _locked(db, workspace_id)
    await _authorize_locked(db, actor, workspace, members, WorkspacePermission.MEMBERS_READ)
    return list(members.values())


async def _authorize_locked(db, actor, workspace, members, permission):
    if actor not in await _active_users(db, {actor}):
        raise _missing()
    return await authorize_workspace_permission(db, actor, workspace.id, permission)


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
    await _authorize_locked(db, actor, workspace, members, WorkspacePermission.WORKSPACE_SUSPEND)
    if workspace.status != "active":
        raise _conflict("Workspace is already suspended")
    workspace.status = "suspended"
    _audit(db, workspace, actor, "workspace_suspended", previous_status="active")
    await db.flush()
    return workspace


async def rename(db: AsyncSession, actor: str, workspace_id: str, name: str) -> Workspace:
    workspace, members = await _locked(db, workspace_id)
    await _authorize_locked(db, actor, workspace, members, WorkspacePermission.CONFIGURE)
    if workspace.status != "active":
        raise _conflict("Workspace is suspended")
    normalized = name.strip()
    if not 1 <= len(normalized) <= 120:
        raise _conflict("Workspace name must contain 1 to 120 characters")
    if normalized != workspace.name:
        previous_name = workspace.name
        workspace.name = normalized
        _audit(
            db,
            workspace,
            actor,
            "workspace_renamed",
            before={"name": previous_name},
            after={"name": normalized},
        )
        await db.flush()
    return workspace


async def audit_history(db: AsyncSession, actor: str, workspace_id: str, limit: int = 100):
    workspace, members = await _locked(db, workspace_id)
    await _authorize_locked(db, actor, workspace, members, WorkspacePermission.AUDIT_READ)
    events = (
        await db.scalars(
            select(WorkspaceAuditEvent)
            .where(WorkspaceAuditEvent.workspace_id == workspace_id)
            .order_by(WorkspaceAuditEvent.created_at.desc(), WorkspaceAuditEvent.id.desc())
            .limit(limit)
        )
    ).all()

    def safe_uuid(value):
        try:
            return str(UUID(str(value)))
        except (ValueError, TypeError, AttributeError):
            return None

    allowed_roles = {"owner", "administrator", "maintainer", "viewer"}
    allowed_statuses = {"pending", "active", "suspended", "removed", "revoked"}
    allowed_actions = {
        "workspace_created",
        "workspace_suspended",
        "workspace_renamed",
        "membership_propose",
        "membership_accept",
        "membership_reject",
        "membership_role",
        "membership_suspend",
        "membership_remove",
        "membership_transfer",
        "legacy_observed",
        "repository_publication_requested",
        "repository_publication_consented",
        "repository_revision_pinned",
        "repository_publication_approved",
        "repository_publication_revoked",
    }
    allowed_actor_kinds = {"user", "admin_operator", "system", "legacy_migration"}
    result = []
    for event in events:
        if event.action not in allowed_actions or event.actor_kind not in allowed_actor_kinds:
            continue
        details = event.details if isinstance(event.details, dict) else {}
        before = details.get("before") if isinstance(details.get("before"), dict) else {}
        after = details.get("after") if isinstance(details.get("after"), dict) else {}
        previous_role = before.get("role")
        new_role = after.get("role")
        previous_status = before.get("status", details.get("previous_status"))
        new_status = after.get("status")
        if event.action == "workspace_suspended":
            new_status = "suspended"
        result.append(
            {
                "event_type": event.action,
                "timestamp": event.created_at,
                "actor_identifier": safe_uuid(event.actor_id),
                "actor_kind": event.actor_kind,
                "target_identifier": safe_uuid(
                    details.get(
                        "target_id",
                        details.get(
                            "owner_id",
                            workspace_id if event.action.startswith("workspace_") else None,
                        ),
                    )
                ),
                "previous_role": (
                    previous_role
                    if isinstance(previous_role, str) and previous_role in allowed_roles
                    else None
                ),
                "new_role": (
                    new_role if isinstance(new_role, str) and new_role in allowed_roles else None
                ),
                "previous_status": (
                    previous_status
                    if isinstance(previous_status, str) and previous_status in allowed_statuses
                    else None
                ),
                "new_status": (
                    new_status
                    if isinstance(new_status, str) and new_status in allowed_statuses
                    else None
                ),
            }
        )
    return result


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
    if response and (actor != target or member is None or member.status != "pending"):
        raise _missing()
    ids = {actor, target} | {m.user_id for m in members.values() if m.role == "owner"}
    active = await _active_users(db, ids)
    if actor not in active:
        raise _missing()
    if workspace.status != "active" and action != "reject":
        raise _conflict("Workspace is suspended")
    if action in ("propose", "role", "transfer") and target not in active:
        raise _missing()

    permission_for_action = {
        "propose": WorkspacePermission.MEMBERS_PROPOSE,
        "suspend": WorkspacePermission.MEMBERS_SUSPEND,
        "remove": WorkspacePermission.MEMBERS_REMOVE,
        "role": WorkspacePermission.MEMBERS_ROLE_CHANGE,
        "transfer": WorkspacePermission.OWNERSHIP_TRANSFER,
    }
    if action not in ("accept", "reject") and action not in permission_for_action:
        raise _missing()
    if not response:
        authorization = await authorize_workspace_permission(
            db, actor, workspace_id, permission_for_action[action]
        )
        actor_role = authorization.role
        if actor_role is WorkspaceRole.ADMINISTRATOR:
            if target == actor:
                raise _missing()
            if action == "propose" and role not in ("maintainer", "viewer"):
                raise _conflict("Administrators may propose Maintainers or Viewers only")
            if action in ("suspend", "remove", "role") and (
                member is None or member.role not in ("maintainer", "viewer")
            ):
                raise _missing()
            if action == "role" and role not in ("maintainer", "viewer"):
                raise _conflict("Administrators may grant Maintainer or Viewer only")

    actor_membership = members.get(actor)
    actor_role_before = actor_membership.role if actor_membership else None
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
        actor_role_after=(actor_membership.role if actor_membership else None),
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
