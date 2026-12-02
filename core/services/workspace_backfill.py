"""Explicitly authorized, auditable repair of selected personal workspaces."""

import os
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from core.models.profile import Profile
from core.models.user import User
from core.models.workspace import (
    Workspace,
    WorkspaceAuditEvent,
    WorkspaceMembership,
    WorkspaceProfile,
)
from core.services.workspace_provisioning import lock_default_workspace_provisioning


@dataclass(frozen=True)
class RepairAuthorization:
    """Operational authorization supplied by the protected maintenance command."""

    actor_reference: str
    operator_reference: str
    reason: str


async def preview_default_workspace_repair(
    db: AsyncSession, user_ids: list[str]
) -> list[dict[str, object]]:
    """Inspect explicit repair targets without writing or changing audit history.

    The result is informational; the repair operation re-locks and revalidates all
    state before applying changes. User emails and other account data are omitted.
    """
    if not db.in_transaction():
        raise RuntimeError("workspace repair inspection requires a caller-owned transaction")
    ids = sorted({str(UUID(user_id)) for user_id in user_ids})
    if not ids:
        raise ValueError("at least one explicit user ID is required")

    users = list((await db.scalars(select(User).where(User.id.in_(ids)).order_by(User.id))).all())
    user_map = {user.id: user for user in users}
    workspaces = list(
        (
            await db.scalars(
                select(Workspace)
                .where(Workspace.created_by.in_(ids), Workspace.is_default.is_(True))
                .order_by(Workspace.id)
            )
        ).all()
    )
    workspace_map = {workspace.created_by: workspace for workspace in workspaces}
    workspace_ids = [workspace.id for workspace in workspaces]
    members = (
        list(
            (
                await db.scalars(
                    select(WorkspaceMembership)
                    .where(WorkspaceMembership.workspace_id.in_(workspace_ids))
                    .order_by(WorkspaceMembership.workspace_id, WorkspaceMembership.user_id)
                )
            ).all()
        )
        if workspace_ids
        else []
    )
    members_by_workspace: dict[str, list[WorkspaceMembership]] = {}
    for member in members:
        members_by_workspace.setdefault(member.workspace_id, []).append(member)
    profiles = list(
        (
            await db.scalars(
                select(Profile)
                .where(Profile.user_id.in_(ids))
                .order_by(Profile.user_id, Profile.id)
            )
        ).all()
    )
    profiles_by_user: dict[str, list[Profile]] = {}
    for profile in profiles:
        profiles_by_user.setdefault(profile.user_id, []).append(profile)
    profile_ids = [profile.id for profile in profiles]
    associations = (
        list(
            (
                await db.scalars(
                    select(WorkspaceProfile)
                    .where(WorkspaceProfile.profile_id.in_(profile_ids))
                    .order_by(WorkspaceProfile.profile_id)
                )
            ).all()
        )
        if profile_ids
        else []
    )
    association_by_profile = {association.profile_id: association for association in associations}

    result: list[dict[str, object]] = []
    for user_id in ids:
        user = user_map.get(user_id)
        if user is None:
            result.append(
                {
                    "user_id": user_id,
                    "state": "blocked",
                    "reason": "user_not_found",
                    "missing_workspace": False,
                    "missing_owner": False,
                    "missing_profile_associations": 0,
                }
            )
            continue

        workspace = workspace_map.get(user_id)
        user_profiles = profiles_by_user.get(user_id, [])
        missing_workspace = workspace is None
        missing_owner = workspace is None
        missing_associations = 0
        reasons: list[str] = []
        if workspace is None:
            missing_associations = len(user_profiles)
            for profile in user_profiles:
                association = association_by_profile.get(profile.id)
                if association is not None:
                    reasons.append("profile_association_mismatch")
        else:
            expected = "active" if user.is_active else "suspended"
            if workspace.status != expected:
                reasons.append("workspace_status_mismatch")
            workspace_members = members_by_workspace.get(workspace.id, [])
            owner = next((m for m in workspace_members if m.user_id == user_id), None)
            if owner is None:
                missing_owner = True
                if any(m.user_id == user_id for m in workspace_members):
                    reasons.append("existing_membership_not_owner")
                if any(m.role == "owner" for m in workspace_members):
                    reasons.append("different_owner_exists")
            elif owner.role != "owner" or owner.status != expected:
                reasons.append("owner_state_mismatch")
            for profile in user_profiles:
                association = association_by_profile.get(profile.id)
                if association is None:
                    missing_associations += 1
                elif association.user_id != user_id or association.workspace_id != workspace.id:
                    reasons.append("profile_association_mismatch")
        result.append(
            {
                "user_id": user_id,
                "state": "blocked"
                if reasons
                else (
                    "repairable"
                    if missing_workspace or missing_owner or missing_associations
                    else "complete"
                ),
                "reason": ",".join(sorted(set(reasons))) or None,
                "missing_workspace": missing_workspace,
                "missing_owner": missing_owner,
                "missing_profile_associations": missing_associations,
            }
        )
    return result


def authorize_repair(operator: str, reason: str) -> RepairAuthorization:
    """Build a repair context only for an explicitly enabled operational invocation."""
    if os.environ.get("REPOLENS_WORKSPACE_REPAIR_ENABLED") != "1":
        raise PermissionError("workspace repair is disabled; use an authorized maintenance window")
    operator, reason = operator.strip(), reason.strip()
    if not operator or len(operator) > 128 or any(ord(char) < 32 for char in operator):
        raise ValueError("operator reference must be 1..128 printable characters")
    if not reason or len(reason) > 1000 or any(ord(char) < 32 for char in reason):
        raise ValueError("repair reason must be 1..1000 printable characters")
    from getpass import getuser

    actor_reference = f"{getuser()}|{operator}"
    if len(actor_reference) > 128:
        raise ValueError("combined process and operator reference exceeds 128 characters")
    return RepairAuthorization(
        actor_reference=actor_reference, operator_reference=operator, reason=reason
    )


async def ensure_default_workspaces(
    db: AsyncSession,
    user_ids: list[str],
    authorization: RepairAuthorization,
) -> int:
    """Repair selected users within the caller's transaction; never commits.

    Lock order is repair advisory lock, workspace rows by ID, membership rows by
    (workspace ID, user ID), then user rows by ID. Lifecycle operations use the
    latter three levels in the same order. The operation is intentionally scoped
    to explicit user IDs to avoid locking or scanning every account.
    """
    if not isinstance(authorization, RepairAuthorization):
        raise PermissionError("an authorized administrative repair context is required")
    if os.environ.get("REPOLENS_WORKSPACE_REPAIR_ENABLED") != "1":
        raise PermissionError("workspace repair is disabled")
    if not db.in_transaction():
        raise RuntimeError("workspace backfill requires a caller-owned transaction")
    ids = sorted({str(UUID(user_id)) for user_id in user_ids})
    if not ids:
        raise ValueError("at least one explicit user ID is required")

    async with db.begin_nested():
        # Serializes repair commands; ordinary lifecycle calls need not take this
        # lock because all shared row locks follow the same workspace-first order.
        if db.bind.dialect.name == "postgresql":
            await db.execute(text("SELECT pg_advisory_xact_lock(1380273235, 17)"))
        await lock_default_workspace_provisioning(db, ids)
        workspaces = list(
            (
                await db.scalars(
                    select(Workspace)
                    .where(Workspace.created_by.in_(ids), Workspace.is_default.is_(True))
                    .order_by(Workspace.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
            ).all()
        )
        by_owner = {workspace.created_by: workspace for workspace in workspaces}
        workspace_ids = sorted(workspace.id for workspace in workspaces)
        memberships = (
            list(
                (
                    await db.scalars(
                        select(WorkspaceMembership)
                        .where(WorkspaceMembership.workspace_id.in_(workspace_ids))
                        .order_by(WorkspaceMembership.workspace_id, WorkspaceMembership.user_id)
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )
            if workspace_ids
            else []
        )
        members_by_workspace: dict[str, dict[str, WorkspaceMembership]] = {}
        for member in memberships:
            members_by_workspace.setdefault(member.workspace_id, {})[member.user_id] = member

        # Lifecycle services take a compatible share lock only after workspace
        # and membership locks; this also prevents concurrent user deactivation.
        locked_users = list(
            (
                await db.scalars(
                    select(User)
                    .where(User.id.in_(ids))
                    .order_by(User.id)
                    .with_for_update(read=True)
                    .execution_options(populate_existing=True)
                )
            ).all()
        )
        if len(locked_users) != len(ids):
            raise ValueError("one or more requested users do not exist")

        changed = 0
        for user in locked_users:
            expected = "active" if user.is_active else "suspended"
            workspace = by_owner.get(user.id)
            workspace_changed = False
            workspace_created = False
            owner_created = False
            if workspace is None:
                workspace = Workspace(
                    name="Personal workspace",
                    created_by=user.id,
                    is_default=True,
                    status=expected,
                )
                db.add(workspace)
                await db.flush()
                by_owner[user.id] = workspace
                members_by_workspace[workspace.id] = {}
                workspace_changed = True
                workspace_created = True
            elif workspace.status != expected:
                raise ValueError("default workspace status mismatch requires reviewed recovery")
            if workspace.status == "deleted":
                raise ValueError("deleted default workspace requires reviewed recovery")

            members = members_by_workspace.get(workspace.id, {})
            owner = members.get(user.id)
            if owner is None:
                if any(member.user_id == user.id for member in members.values()):
                    raise ValueError("existing non-Owner membership requires reviewed recovery")
                if any(member.role == "owner" for member in members.values()):
                    raise ValueError("default workspace already has a different Owner")
                owner = WorkspaceMembership(
                    workspace_id=workspace.id,
                    user_id=user.id,
                    role="owner",
                    status=expected,
                )
                db.add(owner)
                members[user.id] = owner
                workspace_changed = True
                owner_created = True
            elif owner.role != "owner" or owner.status != expected:
                raise ValueError("existing Owner state requires reviewed recovery")
            if owner.role != "owner":
                raise ValueError("repair cannot promote an existing membership")

            profiles = list(
                (
                    await db.scalars(
                        select(Profile).where(Profile.user_id == user.id).order_by(Profile.id)
                    )
                ).all()
            )
            existing_associations = (
                list(
                    (
                        await db.scalars(
                            select(WorkspaceProfile)
                            .where(WorkspaceProfile.profile_id.in_([p.id for p in profiles]))
                            .order_by(WorkspaceProfile.profile_id)
                        )
                    ).all()
                )
                if profiles
                else []
            )
            associations = {item.profile_id: item for item in existing_associations}
            associated_profiles = []
            for profile in profiles:
                association = associations.get(profile.id)
                if association is not None:
                    if association.user_id != user.id or association.workspace_id != workspace.id:
                        raise ValueError("profile association mismatch requires reviewed recovery")
                    continue
                db.add(
                    WorkspaceProfile(
                        workspace_id=workspace.id, profile_id=profile.id, user_id=user.id
                    )
                )
                associated_profiles.append(profile.id)
            if associated_profiles:
                workspace_changed = True

            if workspace.status == "active" and not (owner.status == "active" and user.is_active):
                raise ValueError("active workspace must have an active Owner")
            if workspace_changed:
                await db.flush()
                db.add(
                    WorkspaceAuditEvent(
                        workspace_id=workspace.id,
                        actor_kind="admin_operator",
                        actor_id=None,
                        actor_reference=authorization.actor_reference,
                        action="administrative_repair",
                        details={
                            "reason": authorization.reason,
                            "operator_reference": authorization.operator_reference,
                            "created_workspace": workspace.id if workspace_created else None,
                            "owner_membership_repaired": owner.id if owner_created else None,
                            "associated_profile_ids": associated_profiles,
                        },
                    )
                )
                changed += 1
        await db.flush()
        return changed
