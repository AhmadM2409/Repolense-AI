"""Fast relational-contract and backfill checks independent of external services."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.models import Profile, User, Workspace, WorkspaceMembership, WorkspaceProfile
from core.models.workspace import WorkspaceAuditEvent
from core.services.workspace_backfill import authorize_repair, ensure_default_workspaces


@pytest_asyncio.fixture
async def workspace_db():
    engine = create_async_engine("sqlite+aiosqlite://")

    @event.listens_for(engine.sync_engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.create_function(
            "now", 0, lambda: datetime.now(UTC).replace(tzinfo=None).isoformat(sep=" ")
        )

    async with engine.begin() as connection:
        await connection.run_sync(
            lambda sync_connection: User.metadata.create_all(
                sync_connection,
                tables=[
                    User.__table__,
                    Profile.__table__,
                    Workspace.__table__,
                    WorkspaceMembership.__table__,
                    WorkspaceProfile.__table__,
                    WorkspaceAuditEvent.__table__,
                ],
            )
        )
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.mark.asyncio
async def test_backfill_is_atomic_and_creates_active_owner_for_active_workspace(
    workspace_db, monkeypatch
):
    monkeypatch.setenv("REPOLENS_WORKSPACE_REPAIR_ENABLED", "1")
    active = User(
        id=str(uuid4()), email="active@example.invalid", hashed_password="x", is_active=True
    )
    inactive = User(
        id=str(uuid4()), email="inactive@example.invalid", hashed_password="x", is_active=False
    )
    async with workspace_db() as db, db.begin():
        db.add_all([active, inactive])
        await db.flush()
        profiles = [Profile(id=str(uuid4()), user_id=active.id) for _ in range(2)]
        db.add_all(profiles)
        await db.flush()
        await ensure_default_workspaces(
            db,
            [active.id, inactive.id],
            authorize_repair("ops-test", "restore workspace baseline"),
        )

    async with workspace_db() as db:
        workspaces = list((await db.scalars(select(Workspace))).all())
        memberships = list((await db.scalars(select(WorkspaceMembership))).all())
        associations = list((await db.scalars(select(WorkspaceProfile))).all())
        assert len(workspaces) == len(memberships) == 2
        assert len(associations) == 2
        active_workspace = next(item for item in workspaces if item.created_by == active.id)
        active_owner = next(
            item for item in memberships if item.workspace_id == active_workspace.id
        )
        inactive_workspace = next(item for item in workspaces if item.created_by == inactive.id)
        inactive_owner = next(
            item for item in memberships if item.workspace_id == inactive_workspace.id
        )
        assert active_workspace.status == active_owner.status == "active"
        assert active_owner.role == "owner"
        assert inactive_workspace.status == inactive_owner.status == "suspended"
        assert inactive_owner.role == "owner"
        assert {association.user_id for association in associations} == {active.id}


@pytest.mark.asyncio
async def test_backfill_is_idempotent_and_keeps_zero_profile_users(workspace_db, monkeypatch):
    monkeypatch.setenv("REPOLENS_WORKSPACE_REPAIR_ENABLED", "1")
    user = User(id=str(uuid4()), email="empty@example.invalid", hashed_password="x", is_active=True)
    async with workspace_db() as db, db.begin():
        db.add(user)
        await db.flush()
        authorization = authorize_repair("ops-test", "ensure new legacy workspace")
        assert await ensure_default_workspaces(db, [user.id], authorization) == 1
        assert await ensure_default_workspaces(db, [user.id], authorization) == 0
    async with workspace_db() as db:
        assert await db.scalar(select(Workspace.id).where(Workspace.created_by == user.id))
        assert await db.scalar(
            select(WorkspaceMembership.id).where(
                WorkspaceMembership.user_id == user.id,
                WorkspaceMembership.role == "owner",
                WorkspaceMembership.status == "active",
            )
        )
        assert await db.scalar(select(WorkspaceProfile.profile_id)) is None
        event = await db.scalar(select(WorkspaceAuditEvent))
        assert event.actor_kind == "admin_operator" and event.actor_id is None
        assert event.actor_reference.endswith("|ops-test")
        assert event.details["reason"] == "ensure new legacy workspace"
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 1


@pytest.mark.asyncio
async def test_repair_requires_operational_gate_and_reason(workspace_db, monkeypatch):
    monkeypatch.delenv("REPOLENS_WORKSPACE_REPAIR_ENABLED", raising=False)
    with pytest.raises(PermissionError):
        authorize_repair("ops-test", "repair")
    monkeypatch.setenv("REPOLENS_WORKSPACE_REPAIR_ENABLED", "1")
    with pytest.raises(ValueError):
        authorize_repair("ops-test", "  ")


@pytest.mark.asyncio
async def test_database_rejects_duplicate_membership_and_profile_association(workspace_db):
    user = User(id=str(uuid4()), email="owner@example.invalid", hashed_password="x")
    profile = Profile(id=str(uuid4()), user_id=user.id)
    workspace = Workspace(id=str(uuid4()), name="Personal", created_by=user.id, is_default=True)
    membership = WorkspaceMembership(
        id=str(uuid4()), workspace_id=workspace.id, user_id=user.id, role="owner"
    )
    async with workspace_db() as db, db.begin():
        db.add_all([user, profile, workspace, membership])
        await db.flush()
        db.add(WorkspaceProfile(workspace_id=workspace.id, profile_id=profile.id, user_id=user.id))
        await db.flush()
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(
                    WorkspaceMembership(
                        id=str(uuid4()),
                        workspace_id=workspace.id,
                        user_id=user.id,
                        role="viewer",
                    )
                )
                await db.flush()
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(
                    WorkspaceProfile(
                        workspace_id=workspace.id, profile_id=profile.id, user_id=user.id
                    )
                )
                await db.flush()


@pytest.mark.asyncio
async def test_database_rejects_profile_user_and_workspace_owner_mismatch(workspace_db):
    owner = User(id=str(uuid4()), email="owner@example.invalid", hashed_password="x")
    other = User(id=str(uuid4()), email="other@example.invalid", hashed_password="x")
    profile = Profile(id=str(uuid4()), user_id=other.id)
    workspace = Workspace(id=str(uuid4()), name="Personal", created_by=owner.id, is_default=True)
    async with workspace_db() as db, db.begin():
        db.add_all([owner, other, profile, workspace])
        await db.flush()
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(
                    WorkspaceProfile(
                        workspace_id=workspace.id, profile_id=profile.id, user_id=owner.id
                    )
                )
                await db.flush()
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(
                    WorkspaceProfile(
                        workspace_id=workspace.id, profile_id=profile.id, user_id=other.id
                    )
                )
                await db.flush()


def test_workspace_profile_has_no_mutable_membership_foreign_key():
    workspace_profile = WorkspaceProfile.__table__
    targets = {foreign_key.column.table.name for foreign_key in workspace_profile.foreign_keys}
    assert targets == {"profiles", "workspaces"}
    assert {constraint.name for constraint in workspace_profile.constraints if constraint.name} >= {
        "uq_workspace_profile_one_workspace",
        "fk_workspace_profile_creator",
        "fk_workspace_profile_profile_owner",
    }
