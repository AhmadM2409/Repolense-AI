"""Workspace lifecycle against the migrated PostgreSQL schema."""

import asyncio
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from core.models import User
from core.models.workspace import Workspace, WorkspaceAuditEvent, WorkspaceMembership
from core.services import workspace_lifecycle as ws

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("REPOLENS_TEST_DATABASE_URL"), reason="Requires PostgreSQL"),
]


async def seed(database):
    users = [str(uuid4()) for _ in range(3)]
    async with database() as db, db.begin():
        db.add_all(User(id=u, email=f"{u}@example.invalid", hashed_password="test") for u in users)
        await db.flush()
        workspace = await ws.create(db, users[0], "Team")
    return workspace.id, users


async def change(database, *args):
    async with database() as db, db.begin():
        return await ws.change_member(db, *args)


async def test_membership_consent_and_owner_protection(database):
    workspace, (owner, user, other) = await seed(database)
    assert (await change(database, owner, workspace, user, "propose", "viewer")).status == "pending"
    for actor, target, action, code in [
        (owner, user, "accept", 404),
        (other, user, "accept", 404),
        (owner, user, "propose", 409),
        (owner, owner, "suspend", 409),
        (owner, owner, "remove", 409),
    ]:
        with pytest.raises(HTTPException) as failure:
            await change(database, actor, workspace, target, action, "viewer")
        assert failure.value.status_code == code
    assert (await change(database, user, workspace, user, "accept")).status == "active"
    assert (
        await change(database, owner, workspace, user, "role", "maintainer")
    ).role == "maintainer"
    assert (await change(database, owner, workspace, user, "suspend")).status == "suspended"
    await change(database, owner, workspace, other, "propose", "viewer")
    assert (await change(database, other, workspace, other, "reject")).status == "removed"
    with pytest.raises(HTTPException):
        await change(database, user, workspace, owner, "remove")
    async with database() as db, db.begin():
        await ws.suspend(db, owner, workspace)
    async with database() as db:
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 8


async def test_competing_transfers(database):
    workspace, (owner, first, second) = await seed(database)
    for user in (first, second):
        await change(database, owner, workspace, user, "propose", "viewer")
        await change(database, user, workspace, user, "accept")
    results = await asyncio.wait_for(
        asyncio.gather(
            change(database, owner, workspace, first, "transfer"),
            change(database, owner, workspace, second, "transfer"),
            return_exceptions=True,
        ),
        timeout=10,
    )
    assert sum(isinstance(result, WorkspaceMembership) for result in results) == 1
    assert any(
        isinstance(result, HTTPException) and result.status_code in {403, 404} for result in results
    )
    async with database() as db:
        persisted = await db.get(Workspace, workspace)
        assert persisted.created_by == owner
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id == workspace,
                    WorkspaceMembership.role == "owner",
                    WorkspaceMembership.status == "active",
                )
            )
            == 1
        )


async def test_atomic_rollback_default_and_inactive(database):
    workspace, (owner, user, other) = await seed(database)
    async with database() as db:
        await ws.create(db, owner, "Rolled back")
        await db.rollback()
        assert await db.scalar(select(func.count()).select_from(Workspace)) == 1
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 1
    async with database() as db, db.begin():
        (await db.get(Workspace, workspace)).is_default = True
        (await db.get(User, other)).is_active = False
    with pytest.raises(HTTPException) as failure:
        await change(database, owner, workspace, other, "propose", "viewer")
    assert failure.value.status_code == 404
    await change(database, owner, workspace, user, "propose", "viewer")
    await change(database, user, workspace, user, "accept")
    with pytest.raises(HTTPException) as failure:
        await change(database, owner, workspace, user, "transfer")
    assert failure.value.status_code == 409


async def test_workspace_http_scope(client, actors):
    from core.security import create_access_token

    owner, target = (user.id for user in actors["users"])
    auth = {
        user: {"Authorization": "Bearer " + create_access_token({"sub": user})}
        for user in (owner, target)
    }
    assert (await client.get("/workspaces")).status_code == 401
    created = await client.post("/workspaces", json={"name": "Team"}, headers=auth[owner])
    assert created.status_code == 201
    base = "/workspaces/" + created.json()["id"]
    assert (await client.get(base, headers=auth[target])).status_code == 404
    path = f"{base}/members/{target}"
    proposed = await client.post(path + "/propose", json={"role": "viewer"}, headers=auth[owner])
    assert proposed.json()["status"] == "pending"
    pending = await client.get("/workspaces", headers=auth[target])
    target_workspace = next(
        entry for entry in pending.json() if entry["workspace"]["id"] == created.json()["id"]
    )
    assert target_workspace["membership"]["status"] == "pending"
    assert (await client.post(path + "/accept", headers=auth[owner])).status_code == 404
    assert (await client.post(path + "/accept", headers=auth[target])).json()["status"] == "active"
    assert (await client.get(base + "/members", headers=auth[target])).status_code == 403
    profile_id = actors["profiles"][0].id
    assert (await client.get(f"/profiles/{profile_id}", headers=auth[target])).status_code == 404
