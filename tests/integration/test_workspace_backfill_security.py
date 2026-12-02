"""Administrative workspace repair: audit, rollback, and lock-order regressions."""

import asyncio
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from core.models import Profile, User
from core.models.workspace import (
    Workspace,
    WorkspaceAuditEvent,
    WorkspaceMembership,
    WorkspaceProfile,
)
from core.services import workspace_lifecycle as lifecycle
from core.services.workspace_backfill import authorize_repair, ensure_default_workspaces

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("REPOLENS_TEST_DATABASE_URL"), reason="Requires PostgreSQL"),
]


def _auth(monkeypatch):
    monkeypatch.setenv("REPOLENS_WORKSPACE_REPAIR_ENABLED", "1")
    return authorize_repair("test-maintenance", "bounded PostgreSQL repair regression")


async def _user(database, *, profile=False):
    user = User(id=str(uuid4()), email=f"{uuid4()}@example.invalid", hashed_password="test")
    async with database() as db, db.begin():
        db.add(user)
        if profile:
            db.add(Profile(id=str(uuid4()), user_id=user.id))
    return user.id


async def test_repair_audits_changes_once_and_rollback_removes_both(database, monkeypatch):
    user_id = await _user(database, profile=True)
    authorization = _auth(monkeypatch)
    async with database() as db, db.begin():
        assert await ensure_default_workspaces(db, [user_id], authorization) == 1
    async with database() as db:
        event = await db.scalar(select(WorkspaceAuditEvent))
        assert event.actor_kind == "admin_operator" and event.actor_id is None
        assert event.actor_reference.endswith("|test-maintenance")
        assert event.action == "administrative_repair"
        assert len(event.details["associated_profile_ids"]) == 1
        assert event.details["reason"] == authorization.reason
    async with database() as db, db.begin():
        assert await ensure_default_workspaces(db, [user_id], authorization) == 0
    async with database() as db:
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 1

    rollback_user = await _user(database)
    async with database() as db, db.begin():
        await ensure_default_workspaces(db, [rollback_user], authorization)
        await db.rollback()
    async with database() as db:
        assert (
            await db.scalar(select(Workspace.id).where(Workspace.created_by == rollback_user))
            is None
        )
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 1


async def test_repair_refuses_existing_non_owner_instead_of_promoting(database, monkeypatch):
    user_id = await _user(database)
    async with database() as db, db.begin():
        workspace = Workspace(name="Personal", created_by=user_id, is_default=True)
        db.add(workspace)
        await db.flush()
        db.add(WorkspaceMembership(workspace_id=workspace.id, user_id=user_id, role="viewer"))
    with pytest.raises(ValueError, match="existing Owner state"):
        async with database() as db, db.begin():
            await ensure_default_workspaces(db, [user_id], _auth(monkeypatch))
    async with database() as db:
        member = await db.scalar(
            select(WorkspaceMembership).where(WorkspaceMembership.user_id == user_id)
        )
        assert member.role == "viewer" and member.status == "active"
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 0


async def test_repair_refuses_different_existing_default_owner(database, monkeypatch):
    creator, existing_owner = await _user(database), await _user(database)
    async with database() as db, db.begin():
        workspace = Workspace(name="Personal", created_by=creator, is_default=True)
        db.add(workspace)
        await db.flush()
        db.add(WorkspaceMembership(workspace_id=workspace.id, user_id=existing_owner, role="owner"))
    with pytest.raises(ValueError, match="different Owner"):
        async with database() as db, db.begin():
            await ensure_default_workspaces(db, [creator], _auth(monkeypatch))
    async with database() as db:
        membership = await db.scalar(
            select(WorkspaceMembership).where(WorkspaceMembership.workspace_id == workspace.id)
        )
        assert membership.user_id == existing_owner and membership.role == "owner"
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 0


async def test_audit_actor_identity_constraint_rejects_forged_system_actor(database):
    owner = await _user(database)
    async with database() as db, db.begin():
        workspace = Workspace(name="Audit boundary", created_by=owner)
        db.add(workspace)
        await db.flush()
        db.add(
            WorkspaceAuditEvent(
                workspace_id=workspace.id,
                actor_kind="admin_operator",
                actor_id=owner,
                actor_reference="operator",
                action="administrative_repair",
                details={"reason": "test"},
            )
        )
        with pytest.raises(IntegrityError):
            await db.flush()


async def test_concurrent_repairs_are_bounded_idempotent_and_audited(database, monkeypatch):
    user_id = await _user(database, profile=True)
    authorization = _auth(monkeypatch)
    barrier = asyncio.Barrier(2)

    async def repair():
        await barrier.wait()
        async with database() as db, db.begin():
            return await ensure_default_workspaces(db, [user_id], authorization)

    results = await asyncio.wait_for(asyncio.gather(repair(), repair()), timeout=10)
    assert sorted(results) == [0, 1]
    async with database() as db:
        assert (
            await db.scalar(
                select(func.count()).select_from(Workspace).where(Workspace.created_by == user_id)
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceMembership)
                .where(
                    WorkspaceMembership.user_id == user_id,
                    WorkspaceMembership.role == "owner",
                    WorkspaceMembership.status == "active",
                )
            )
            == 1
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceProfile)
                .where(WorkspaceProfile.user_id == user_id)
            )
            == 1
        )
        assert await db.scalar(select(func.count()).select_from(WorkspaceAuditEvent)) == 1


async def _seed_default_and_viewer(database):
    owner, viewer = await _user(database, profile=True), await _user(database)
    async with database() as db, db.begin():
        workspace = Workspace(name="Personal", created_by=owner, is_default=True)
        db.add(workspace)
        await db.flush()
        db.add_all(
            [
                WorkspaceMembership(workspace_id=workspace.id, user_id=owner, role="owner"),
                WorkspaceMembership(workspace_id=workspace.id, user_id=viewer, role="viewer"),
            ]
        )
    return workspace.id, owner, viewer


async def test_repair_racing_membership_removal_has_no_deadlock(database, monkeypatch):
    workspace_id, owner, viewer = await _seed_default_and_viewer(database)
    authorization = _auth(monkeypatch)
    barrier = asyncio.Barrier(2)

    async def repair():
        await barrier.wait()
        async with database() as db, db.begin():
            return await ensure_default_workspaces(db, [owner], authorization)

    async def remove():
        await barrier.wait()
        async with database() as db, db.begin():
            result = await lifecycle.change_member(db, owner, workspace_id, viewer, "remove")
            return result.status

    outcomes = await asyncio.wait_for(
        asyncio.gather(repair(), remove(), return_exceptions=True), 10
    )
    assert outcomes[0] in (0, 1) and outcomes[1] == "removed"
    async with database() as db:
        persisted_owner = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == owner,
            )
        )
        persisted_viewer = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == viewer,
            )
        )
        assert persisted_owner.role == "owner" and persisted_owner.status == "active"
        assert persisted_viewer.status in ("active", "removed")
        if persisted_viewer.status == "removed":
            assert persisted_viewer.removed_at is not None
        assert await db.scalar(select(WorkspaceProfile.profile_id)) is not None


async def test_repair_racing_workspace_suspension_preserves_valid_final_state(
    database, monkeypatch
):
    workspace_id, owner, _viewer = await _seed_default_and_viewer(database)
    authorization = _auth(monkeypatch)
    barrier = asyncio.Barrier(2)

    async def repair():
        await barrier.wait()
        async with database() as db, db.begin():
            return await ensure_default_workspaces(db, [owner], authorization)

    async def suspend():
        await barrier.wait()
        async with database() as db, db.begin():
            return await lifecycle.suspend(db, owner, workspace_id)

    outcomes = await asyncio.wait_for(
        asyncio.gather(repair(), suspend(), return_exceptions=True), 10
    )
    assert any(isinstance(item, Workspace) for item in outcomes)
    assert any(type(item) is int and item in (0, 1) for item in outcomes) or any(
        isinstance(item, ValueError) for item in outcomes
    )
    async with database() as db:
        workspace = await db.get(Workspace, workspace_id)
        member = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == owner,
            )
        )
        assert workspace.status in ("active", "suspended")
        if workspace.status == "active":
            assert member.status == "active" and member.role == "owner"
        assert member.role == "owner"


async def test_repair_racing_transfer_and_concurrent_last_owner_mutations(database, monkeypatch):
    default_id, owner, _viewer = await _seed_default_and_viewer(database)
    authorization = _auth(monkeypatch)
    second = await _user(database)
    async with database() as db, db.begin():
        team = await lifecycle.create(db, owner, "Transfer target")
        db.add(WorkspaceMembership(workspace_id=team.id, user_id=second, role="viewer"))
    barrier = asyncio.Barrier(2)

    async def repair():
        await barrier.wait()
        async with database() as db, db.begin():
            return await ensure_default_workspaces(db, [owner], authorization)

    async def transfer():
        await barrier.wait()
        async with database() as db, db.begin():
            return await lifecycle.change_member(db, owner, team.id, second, "transfer")

    results = await asyncio.wait_for(
        asyncio.gather(repair(), transfer(), return_exceptions=True), 10
    )
    assert any(type(item) is int and item in (0, 1) for item in results)
    assert any(isinstance(item, WorkspaceMembership) for item in results)

    last_owner_barrier = asyncio.Barrier(2)

    async def remove_owner():
        await last_owner_barrier.wait()
        async with database() as db, db.begin():
            return await lifecycle.change_member(db, owner, default_id, owner, "remove")

    last_owner_results = await asyncio.wait_for(
        asyncio.gather(remove_owner(), remove_owner(), return_exceptions=True), 10
    )
    assert all(
        isinstance(result, HTTPException) and result.status_code == 409
        for result in last_owner_results
    )
    async with database() as db:
        default = await db.get(Workspace, default_id)
        owner_member = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == default_id, WorkspaceMembership.user_id == owner
            )
        )
        assert (
            default.status == "active"
            and owner_member.role == "owner"
            and owner_member.status == "active"
        )
