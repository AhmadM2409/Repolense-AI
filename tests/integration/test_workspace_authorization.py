"""Current-database workspace authorization and scope-denial regressions."""

import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from core.models import User
from core.models.workspace import Workspace, WorkspaceMembership
from core.services.workspace_authorization import (
    FUTURE_RESOURCE_PERMISSIONS,
    ROLE_PERMISSIONS,
    WorkspacePermission,
    WorkspaceRole,
    authorize_workspace_permission,
)

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("REPOLENS_TEST_DATABASE_URL"), reason="Requires PostgreSQL"),
]


async def _seed(database, roles=("owner",)):
    user_ids = [str(uuid4()) for _ in roles]
    workspace_id = str(uuid4())
    async with database() as db, db.begin():
        db.add_all(
            User(id=user_id, email=f"{user_id}@example.invalid", hashed_password="test")
            for user_id in user_ids
        )
        db.add(
            Workspace(
                id=workspace_id,
                name="Authorization test",
                created_by=user_ids[0],
                status="active",
            )
        )
        await db.flush()
        db.add_all(
            WorkspaceMembership(
                workspace_id=workspace_id,
                user_id=user_id,
                role=role,
                status="active",
            )
            for user_id, role in zip(user_ids, roles, strict=True)
        )
    return workspace_id, user_ids


async def test_every_role_and_permission_through_database(database):
    workspace, users = await _seed(database, tuple(role.value for role in WorkspaceRole))
    async with database() as db:
        for user_id, role in zip(users, WorkspaceRole, strict=True):
            for permission in WorkspacePermission:
                if (
                    permission is WorkspacePermission.SUSPENDED_METADATA_READ
                    and role is WorkspaceRole.OWNER
                ):
                    await db.execute(
                        update(Workspace)
                        .where(Workspace.id == workspace)
                        .values(status="suspended")
                    )
                    result = await authorize_workspace_permission(
                        db, user_id, workspace, permission
                    )
                    assert result.role is role
                    await db.execute(
                        update(Workspace).where(Workspace.id == workspace).values(status="active")
                    )
                    continue
                allowed = (
                    permission not in FUTURE_RESOURCE_PERMISSIONS
                    and permission is not WorkspacePermission.SUSPENDED_METADATA_READ
                    and permission in ROLE_PERMISSIONS[role]
                )
                if allowed:
                    result = await authorize_workspace_permission(
                        db, user_id, workspace, permission
                    )
                    assert result.role is role
                else:
                    with pytest.raises(HTTPException) as error:
                        await authorize_workspace_permission(db, user_id, workspace, permission)
                    assert error.value.status_code == 403


@pytest.mark.parametrize("membership_status", ["pending", "suspended", "removed"])
async def test_non_active_membership_is_denied(database, membership_status):
    workspace, (user_id,) = await _seed(database)
    async with database() as db, db.begin():
        member = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace,
                WorkspaceMembership.user_id == user_id,
            )
        )
        member.status = membership_status
        if membership_status == "removed":
            from datetime import UTC, datetime

            member.removed_at = datetime.now(UTC)
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_workspace_permission(
                db, user_id, workspace, WorkspacePermission.METADATA_READ
            )
    assert error.value.status_code == 404


async def test_inactive_principal_is_denied_from_current_database_state(database):
    workspace, (user_id,) = await _seed(database)
    async with database() as db, db.begin():
        await db.execute(update(User).where(User.id == user_id).values(is_active=False))
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_workspace_permission(
                db, user_id, workspace, WorkspacePermission.METADATA_READ
            )
    assert error.value.status_code == 401


async def test_suspended_workspace_is_denied(database):
    workspace, (user_id,) = await _seed(database)
    async with database() as db, db.begin():
        await db.execute(
            update(Workspace).where(Workspace.id == workspace).values(status="suspended")
        )
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_workspace_permission(
                db, user_id, workspace, WorkspacePermission.METADATA_READ
            )
    assert error.value.status_code == 404


async def test_workspace_id_substitution_does_not_cross_membership_boundary(database):
    first_workspace, (member,) = await _seed(database)
    second_workspace, _ = await _seed(database)
    assert first_workspace != second_workspace
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_workspace_permission(
                db, member, second_workspace, WorkspacePermission.METADATA_READ
            )
    assert error.value.status_code == 404


async def test_malformed_principal_and_workspace_ids_are_denied(database):
    workspace, (user_id,) = await _seed(database)
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_workspace_permission(
                db, "not-a-user-id", workspace, "workspace.metadata.read"
            )
    assert error.value.status_code == 401
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_workspace_permission(
                db, user_id, "not-a-workspace-id", "workspace.metadata.read"
            )
    assert error.value.status_code == 404
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_workspace_permission(db, user_id, workspace, "workspace.unrecognized")
    assert error.value.status_code == 403
