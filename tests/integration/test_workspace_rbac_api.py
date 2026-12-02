"""Owner/Administrator workspace API policy with PostgreSQL state."""

import asyncio
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from core.models import User
from core.models.workspace import Workspace, WorkspaceAuditEvent, WorkspaceMembership
from core.security import create_access_token
from core.services import workspace_lifecycle

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("REPOLENS_TEST_DATABASE_URL"), reason="Requires PostgreSQL"),
]


async def _workspace(database):
    ids = [str(uuid4()) for _ in range(6)]
    workspace_id = str(uuid4())
    async with database() as db, db.begin():
        db.add_all(
            User(id=uid, email=f"{uid}@example.invalid", hashed_password="test") for uid in ids
        )
        db.add(Workspace(id=workspace_id, name="RBAC team", created_by=ids[0], status="active"))
        await db.flush()
        db.add_all(
            WorkspaceMembership(workspace_id=workspace_id, user_id=uid, role=role)
            for uid, role in zip(
                ids[:4], ("owner", "administrator", "maintainer", "viewer"), strict=True
            )
        )
    return workspace_id, ids


def _auth(user_id):
    return {"Authorization": "Bearer " + create_access_token({"sub": user_id})}


async def test_administrator_cannot_escalate_or_manage_admins(client, database):
    workspace, (owner, admin, maintainer, viewer, target, admin_target) = await _workspace(database)
    path = f"/workspaces/{workspace}/members"
    denied = [
        (admin, admin, "role", {"role": "maintainer"}, 404),
        (admin, admin, "remove", None, 404),
        (admin, owner, "remove", None, 404),
        (admin, target, "propose", {"role": "administrator"}, 409),
        (admin, target, "propose", {"role": "owner"}, 422),
        (admin, owner, "transfer", None, 403),
    ]
    for actor, subject, action, body, expected in denied:
        response = (
            await client.post(f"{path}/{subject}/{action}", headers=_auth(actor), json=body)
            if body is not None
            else await client.post(f"{path}/{subject}/{action}", headers=_auth(actor))
        )
        assert response.status_code == expected, response.text
    assert (
        await client.post(f"/workspaces/{workspace}/suspend", headers=_auth(admin))
    ).status_code == 403

    proposed = await client.post(
        f"{path}/{target}/propose", headers=_auth(admin), json={"role": "maintainer"}
    )
    assert proposed.status_code == 200 and proposed.json()["status"] == "pending"
    assert (await client.post(f"{path}/{target}/accept", headers=_auth(admin))).status_code == 404
    assert (await client.post(f"{path}/{target}/accept", headers=_auth(target))).json()[
        "status"
    ] == "active"
    assert (
        await client.post(f"{path}/{target}/role", headers=_auth(admin), json={"role": "viewer"})
    ).status_code == 200
    assert (await client.post(f"{path}/{target}/remove", headers=_auth(admin))).status_code == 200
    owner_proposal = await client.post(
        f"{path}/{admin_target}/propose",
        headers=_auth(owner),
        json={"role": "administrator"},
    )
    assert owner_proposal.status_code == 200
    assert (
        await client.post(f"{path}/{admin_target}/accept", headers=_auth(admin_target))
    ).status_code == 200
    for action, payload in (
        ("role", {"role": "viewer"}),
        ("suspend", None),
        ("remove", None),
    ):
        response = (
            await client.post(f"{path}/{admin_target}/{action}", headers=_auth(admin), json=payload)
            if payload is not None
            else await client.post(f"{path}/{admin_target}/{action}", headers=_auth(admin))
        )
        assert response.status_code == 404
    assert admin != maintainer != viewer


async def test_owner_may_manage_admin_role_and_rename_allowlist(client, database):
    workspace, (owner, admin, *_rest) = await _workspace(database)
    path = f"/workspaces/{workspace}"
    assert (
        await client.patch(path, headers=_auth(admin), json={"name": "Renamed team"})
    ).status_code == 200
    assert (
        await client.post(
            f"{path}/members/{admin}/role",
            headers=_auth(owner),
            json={"role": "viewer"},
        )
    ).status_code == 200
    assert (
        await client.patch(path, headers=_auth(admin), json={"name": "Denied"})
    ).status_code == 403
    assert (
        await client.patch(path, headers=_auth(owner), json={"name": "x", "is_default": True})
    ).status_code == 422
    assert (await client.patch(path, headers=_auth(owner), json={"name": "   "})).status_code == 422


async def test_audit_projection_and_suspended_metadata_are_limited(client, database):
    workspace, (owner, admin, *_rest) = await _workspace(database)
    path = f"/workspaces/{workspace}"
    changed = await client.patch(path, headers=_auth(admin), json={"name": "Renamed"})
    assert changed.status_code == 200
    audit = await client.get(f"{path}/audit", headers=_auth(admin))
    assert audit.status_code == 200
    assert audit.json()
    assert set(audit.json()[0]) == {
        "event_type",
        "timestamp",
        "actor_identifier",
        "actor_kind",
        "target_identifier",
        "previous_role",
        "new_role",
        "previous_status",
        "new_status",
    }
    async with database() as db:
        event = await db.scalar(
            select(WorkspaceAuditEvent).where(WorkspaceAuditEvent.workspace_id == workspace)
        )
        event.details = {"password": "never expose", "target_id": owner}
        await db.commit()
    audit = await client.get(f"{path}/audit", headers=_auth(owner))
    assert "details" not in audit.text and "never expose" not in audit.text
    assert (await client.post(path + "/suspend", headers=_auth(owner))).status_code == 200
    recovery = await client.get(path, headers=_auth(owner))
    assert recovery.status_code == 200
    assert set(recovery.json()) == {"id", "name", "status"}
    assert recovery.json()["status"] == "suspended"
    assert (await client.get(path, headers=_auth(admin))).status_code == 404
    assert (await client.patch(path, headers=_auth(owner), json={"name": "no"})).status_code == 404


async def test_pending_member_receives_only_consent_projection(client, database):
    workspace, (owner, admin, maintainer, viewer, target, *_rest) = await _workspace(database)
    path = f"/workspaces/{workspace}/members/{target}"
    assert (
        await client.post(path + "/propose", headers=_auth(owner), json={"role": "viewer"})
    ).status_code == 200
    response = await client.get(f"/workspaces/{workspace}", headers=_auth(target))
    assert response.status_code == 200
    assert set(response.json()) == {"workspace", "membership"}
    assert set(response.json()["workspace"]) == {"id", "name"}
    assert set(response.json()["membership"]) == {"id", "role", "status", "created_at"}
    assert (
        await client.get(f"/workspaces/{workspace}/members", headers=_auth(target))
    ).status_code == 404


async def test_pending_target_cannot_enumerate_suspended_workspace(client, database):
    workspace, (owner, _admin, _maintainer, _viewer, target, *_rest) = await _workspace(database)
    path = f"/workspaces/{workspace}"
    assert (
        await client.post(
            f"{path}/members/{target}/propose", headers=_auth(owner), json={"role": "viewer"}
        )
    ).status_code == 200
    assert (await client.post(path + "/suspend", headers=_auth(owner))).status_code == 200
    assert (await client.get(path, headers=_auth(target))).status_code == 404


async def test_service_rejects_admin_and_owner_role_grants(client, database):
    workspace, (owner, admin, _maintainer, _viewer, target, *_rest) = await _workspace(database)
    for requested_role in ("administrator", "owner"):
        async with database() as db:
            with pytest.raises(HTTPException) as denied:
                await workspace_lifecycle.change_member(
                    db, admin, workspace, target, "propose", requested_role
                )
            assert denied.value.status_code == 409
    async with database() as db:
        assert (
            await db.scalar(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.workspace_id == workspace,
                    WorkspaceMembership.user_id == target,
                )
            )
            is None
        )
    assert owner != admin


async def test_current_database_role_and_workspace_scope_are_rechecked(client, database):
    workspace, (_owner, admin, *_rest) = await _workspace(database)
    other_workspace, _ = await _workspace(database)
    async with database() as db:
        await db.execute(
            update(WorkspaceMembership)
            .where(
                WorkspaceMembership.workspace_id == workspace,
                WorkspaceMembership.user_id == admin,
            )
            .values(role="viewer")
        )
        await db.commit()
    assert (
        await client.get(f"/workspaces/{workspace}/audit", headers=_auth(admin))
    ).status_code == 403
    assert (
        await client.patch(
            f"/workspaces/{other_workspace}", headers=_auth(admin), json={"name": "substituted"}
        )
    ).status_code == 404


async def test_concurrent_role_change_and_workspace_suspend_serialize(client, database):
    workspace, (owner, _admin, maintainer, *_rest) = await _workspace(database)
    base = f"/workspaces/{workspace}"
    role_change, suspension = await asyncio.gather(
        client.post(
            f"{base}/members/{maintainer}/role",
            headers=_auth(owner),
            json={"role": "viewer"},
        ),
        client.post(f"{base}/suspend", headers=_auth(owner)),
    )
    assert role_change.status_code in {200, 409}
    assert suspension.status_code == 200
    async with database() as db:
        saved_workspace = await db.get(Workspace, workspace)
        owner_membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace,
                WorkspaceMembership.user_id == owner,
            )
        )
        assert saved_workspace.status == "suspended"
        assert owner_membership.role == "owner" and owner_membership.status == "active"


async def test_concurrent_role_change_and_member_removal_serialize(client, database):
    workspace, (owner, _admin, maintainer, *_rest) = await _workspace(database)
    base = f"/workspaces/{workspace}/members/{maintainer}"
    role_change, removal = await asyncio.gather(
        client.post(base + "/role", headers=_auth(owner), json={"role": "viewer"}),
        client.post(base + "/remove", headers=_auth(owner)),
    )
    assert role_change.status_code in {200, 409}
    assert removal.status_code == 200
    async with database() as db:
        member = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace,
                WorkspaceMembership.user_id == maintainer,
            )
        )
        assert member.status == "removed"
