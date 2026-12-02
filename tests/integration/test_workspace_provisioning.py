"""Registration/profile workspace provisioning on isolated real databases."""

import asyncio
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from api.schemas.profile import ProfileCreate
from core.models import (
    Profile,
    User,
    Workspace,
    WorkspaceMembership,
    WorkspaceProfile,
)
from core.models.workspace import WorkspaceAuditEvent
from core.services import profile_service
from core.services.workspace_backfill import (
    authorize_repair,
    ensure_default_workspaces,
    preview_default_workspace_repair,
)
from core.services.workspace_lifecycle import create_default_personal, suspend
from tests.auth_fixtures import PASSWORD

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


async def _postgres_only(database):
    async with database() as db:
        if db.bind.dialect.name != "postgresql":
            pytest.skip("concurrency guarantees are verified on PostgreSQL")


async def test_registration_atomically_creates_default_owner_and_audit(client, database):
    email = "workspace-registration@example.com"
    response = await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert set(response.json()) == {"access_token", "token_type"}

    async with database() as db:
        user = await db.scalar(select(User).where(User.email == email))
        workspace = await db.scalar(
            select(Workspace).where(Workspace.created_by == user.id, Workspace.is_default.is_(True))
        )
        owner = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace.id,
                WorkspaceMembership.user_id == user.id,
            )
        )
        event = await db.scalar(
            select(WorkspaceAuditEvent).where(WorkspaceAuditEvent.workspace_id == workspace.id)
        )
        assert user is not None and user.is_active and user.hashed_password != PASSWORD
        assert workspace.status == "active" and workspace.created_by == user.id
        assert owner is not None and owner.role == "owner" and owner.status == "active"
        assert event.actor_kind == "user" and event.actor_id == user.id
        assert event.actor_reference is None and event.action == "workspace_created"
        assert event.details["personal_default"] is True


@pytest.mark.parametrize("table", ["workspaces", "workspace_memberships", "workspace_audit_events"])
async def test_registration_provisioning_failure_rolls_back_every_row(client, database, table):
    from tests.database_probes import reject_insert

    async with database() as db:
        await reject_insert(
            db, "reject_workspace_provision", table, "injected provisioning failure"
        )
        await db.commit()
    email = f"rollback-{table}@example.com"
    response = await client.post("/auth/register", json={"email": email, "password": PASSWORD})
    assert response.status_code == 400
    async with database() as db:
        assert (
            await db.scalar(select(func.count()).select_from(User).where(User.email == email)) == 0
        )
        assert await db.scalar(select(func.count()).select_from(Workspace)) == 0
        assert await db.scalar(select(func.count()).select_from(WorkspaceMembership)) == 0
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 0


async def test_concurrent_duplicate_registration_has_one_atomic_winner(client, database):
    await _postgres_only(database)
    email = "concurrent-registration@example.com"
    payload = {"email": email, "password": PASSWORD}
    responses = await asyncio.gather(
        client.post("/auth/register", json=payload),
        client.post("/auth/register", json=payload),
    )
    assert sorted(response.status_code for response in responses) == [200, 400]
    async with database() as db:
        user = await db.scalar(select(User).where(User.email == email))
        assert user is not None
        assert (
            await db.scalar(
                select(func.count())
                .select_from(Workspace)
                .where(Workspace.created_by == user.id, Workspace.is_default.is_(True))
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id.in_(
                        select(Workspace.id).where(Workspace.created_by == user.id)
                    ),
                    WorkspaceMembership.user_id == user.id,
                    WorkspaceMembership.role == "owner",
                    WorkspaceMembership.status == "active",
                )
            )
            == 1
        )


async def test_profile_endpoint_associates_with_own_default_without_contract_change(
    client, database, actors
):
    owner = actors["users"][0]
    foreign_workspace = await _default_workspace(database, actors["users"][1].id)
    response = await client.post(
        "/profiles",
        data={"github_username": "new-profile", "workspace_id": foreign_workspace.id},
        headers={"Authorization": "Bearer " + _token(owner.id)},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == owner.id and "workspace_id" not in body
    async with database() as db:
        profile = await db.get(Profile, body["id"])
        association = await db.scalar(
            select(WorkspaceProfile).where(WorkspaceProfile.profile_id == profile.id)
        )
        assert association.user_id == owner.id
        assert association.workspace_id == (await _default_workspace(database, owner.id)).id


async def test_profile_association_failure_rolls_back_profile(database, actors):
    from tests.database_probes import reject_insert

    owner_id = actors["users"][0].id
    async with database() as db:
        before = await db.scalar(select(func.count()).select_from(Profile))
        await reject_insert(
            db, "reject_profile_association", "workspace_profiles", "injected failure"
        )
        await db.commit()
    async with database() as db:
        with pytest.raises(IntegrityError):
            await profile_service.create_profile(
                db, owner_id, ProfileCreate(github_username="rollback")
            )
        assert await db.scalar(select(func.count()).select_from(Profile)) == before
        assert (
            await db.scalar(
                select(func.count())
                .select_from(Profile)
                .where(Profile.github_username == "rollback")
            )
            == 0
        )


async def test_missing_historical_workspace_is_reported_without_implicit_repair(database):
    user = User(id=str(uuid4()), email="historical-gap@example.com", hashed_password="test")
    async with database() as db:
        db.add(user)
        await db.commit()
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await profile_service.create_profile(db, user.id, ProfileCreate())
        assert error.value.status_code == 409
        preview = await preview_default_workspace_repair(db, [user.id])
        assert preview == [
            {
                "user_id": user.id,
                "state": "repairable",
                "reason": None,
                "missing_workspace": True,
                "missing_owner": True,
                "missing_profile_associations": 0,
            }
        ]
        assert await db.scalar(select(func.count()).select_from(Workspace)) == 0
        assert await db.scalar(select(func.count()).select_from(Profile)) == 0
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 0


async def test_default_workspace_provisioning_is_idempotent_under_concurrency(database):
    await _postgres_only(database)
    user = User(id=str(uuid4()), email="provision-race@example.com", hashed_password="test")
    async with database() as db:
        db.add(user)
        await db.commit()

    async def provision():
        async with database() as db, db.begin():
            return (await create_default_personal(db, user.id)).id

    workspace_ids = await asyncio.gather(provision(), provision())
    assert workspace_ids[0] == workspace_ids[1]
    async with database() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(Workspace)
                .where(Workspace.created_by == user.id, Workspace.is_default.is_(True))
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceMembership)
                .where(
                    WorkspaceMembership.user_id == user.id,
                    WorkspaceMembership.role == "owner",
                    WorkspaceMembership.status == "active",
                )
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceAuditEvent)
                .where(
                    WorkspaceAuditEvent.actor_id == user.id,
                    WorkspaceAuditEvent.action == "workspace_created",
                )
            )
            == 1
        )


async def test_concurrent_profile_creation_and_workspace_suspension_are_serialized(
    database, actors
):
    await _postgres_only(database)
    user_id = actors["users"][0].id
    workspace = await _default_workspace(database, user_id)

    async def create_profile_task():
        async with database() as db:
            try:
                profile = await profile_service.create_profile(db, user_id, ProfileCreate())
                return "created", profile.id
            except HTTPException as error:
                assert error.status_code == 409
                return "blocked", None

    async def suspend_task():
        async with database() as db, db.begin():
            await suspend(db, user_id, workspace.id)
        return "suspended", None

    result = await asyncio.gather(create_profile_task(), suspend_task())
    assert result[1][0] == "suspended"
    async with database() as db:
        persisted = await db.get(Workspace, workspace.id)
        assert persisted.status == "suspended"
        created = result[0][1]
        if created is not None:
            association = await db.scalar(
                select(WorkspaceProfile).where(WorkspaceProfile.profile_id == created)
            )
            assert association.workspace_id == workspace.id
        else:
            assert (
                await db.scalar(
                    select(func.count()).select_from(Profile).where(Profile.user_id == user_id)
                )
                == 1
            )


async def test_repair_and_normal_default_provisioning_share_per_user_lock(database, monkeypatch):
    await _postgres_only(database)
    monkeypatch.setenv("REPOLENS_WORKSPACE_REPAIR_ENABLED", "1")
    user = User(id=str(uuid4()), email="repair-race@example.com", hashed_password="test")
    async with database() as db:
        db.add(user)
        await db.commit()
    authorization = authorize_repair("phase32d-test", "concurrent provisioning regression")

    async def repair():
        async with database() as db, db.begin():
            return await ensure_default_workspaces(db, [user.id], authorization)

    async def provision():
        async with database() as db, db.begin():
            return (await create_default_personal(db, user.id)).id

    await asyncio.gather(repair(), provision())
    async with database() as db:
        workspace = await db.scalar(
            select(Workspace).where(Workspace.created_by == user.id, Workspace.is_default.is_(True))
        )
        assert workspace is not None and workspace.status == "active"
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id == workspace.id,
                    WorkspaceMembership.user_id == user.id,
                    WorkspaceMembership.role == "owner",
                    WorkspaceMembership.status == "active",
                )
            )
            == 1
        )


async def _default_workspace(database, user_id):
    async with database() as db:
        return await db.scalar(
            select(Workspace).where(Workspace.created_by == user_id, Workspace.is_default.is_(True))
        )


def _token(user_id):
    from core.security import create_access_token

    return create_access_token({"sub": user_id})
