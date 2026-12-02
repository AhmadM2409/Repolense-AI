"""Phase 3.3C cross-user security and compatibility integration tests."""

import asyncio
import hashlib
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from core.config import settings
from core.models import Review, User
from core.models.retrieval import RetrievalIndex
from core.models.workspace import Workspace, WorkspaceAuditEvent, WorkspaceMembership
from core.security import create_access_token
from core.services import (
    durable_investigation,
    github_ingestion,
    job_queue,
    keyword_retrieval,
    profile_service,
    repository_catalog,
    repository_analysis,
    retrieval_indexing,
    review_service,
)
from repolens_mcp.tools import Excerpt, Page, Revisions, Search, execute as execute_mcp
from tests.embedding_fixtures import ingested, submitted
from workers.run import tick

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("REPOLENS_TEST_DATABASE_URL"), reason="Requires PostgreSQL"),
]


class DeterministicEmbeddingProvider:
    """Local deterministic contract double; never contacts an embedding service."""

    def __init__(self, config):
        self.config = config

    def vector(self, value):
        result = [0.0] * self.config.dimensions
        position = int.from_bytes(hashlib.sha256(value.encode()).digest()[:2], "big")
        result[position % self.config.dimensions] = 1.0
        return result

    async def embed_documents(self, texts, before_request):
        await before_request()
        return [self.vector(text) for text in texts]

    async def embed_query(self, text, before_request):
        await before_request()
        return self.vector(text)


def _auth(user_id):
    token = create_access_token({"sub": str(user_id)})
    return {"Authorization": "Bearer " + token}


async def _shared_team(database, actors):
    owner, administrator = actors["users"]
    maintainer = User(id=str(uuid4()), email=f"{uuid4()}@example.invalid", hashed_password="test")
    viewer = User(id=str(uuid4()), email=f"{uuid4()}@example.invalid", hashed_password="test")
    workspace = Workspace(
        name="Private resource boundary",
        created_by=owner.id,
        is_default=False,
        status="active",
    )
    async with database() as db, db.begin():
        db.add_all([maintainer, viewer, workspace])
        await db.flush()
        db.add_all(
            [
                WorkspaceMembership(
                    workspace_id=workspace.id, user_id=owner.id, role="owner", status="active"
                ),
                WorkspaceMembership(
                    workspace_id=workspace.id,
                    user_id=administrator.id,
                    role="administrator",
                    status="active",
                ),
                WorkspaceMembership(
                    workspace_id=workspace.id,
                    user_id=maintainer.id,
                    role="maintainer",
                    status="active",
                ),
                WorkspaceMembership(
                    workspace_id=workspace.id,
                    user_id=viewer.id,
                    role="viewer",
                    status="active",
                ),
            ]
        )
    return workspace.id, owner, administrator, maintainer, viewer


async def test_shared_workspace_roles_do_not_grant_private_resources(
    client, database, actors, monkeypatch
):
    workspace_id, owner, administrator, maintainer, viewer = await _shared_team(database, actors)
    monkeypatch.setattr(retrieval_indexing, "make_provider", DeterministicEmbeddingProvider)
    index_id, source = await submitted(
        database,
        actors,
        index=0,
        files={"private.py": b"def private_marker():\n    return 'owner only'\n"},
    )
    analysis = await client.post(
        "/analyses", headers=_auth(owner.id), json={"ingestion_id": source.id}
    )
    assert analysis.status_code == 202, analysis.text
    analysis_id = analysis.json()["id"]
    await repository_analysis.run_job(analysis_id, owner.id)
    other_source = await ingested(
        database, actors, index=1, files={"other-private.py": b"def other_private():\n    pass\n"}
    )
    assert await tick(database, "phase33c-private-index")
    repository_id = source.ingestion_result["repository_id"]
    revision_id = source.revision_id
    review_id = str(actors["reviews"][0].id)
    monkeypatch.setattr(settings, "durable_investigation_enabled", True)
    async with database() as db:
        investigation_id = await durable_investigation.submit(
            db,
            owner.id,
            repository_id,
            revision_id,
            {
                "objective": "Inspect private marker",
                "hosted_processing_consent": "gemini-source-processing-v1",
            },
        )
        assert await db.scalar(select(RetrievalIndex.id).where(RetrievalIndex.id == index_id))
        bob_workspace = await db.scalar(
            select(Workspace).where(
                Workspace.created_by == actors["users"][1].id, Workspace.is_default.is_(True)
            )
        )
        assert bob_workspace is not None

    workspace_response = await client.get(
        f"/workspaces/{workspace_id}", headers=_auth(administrator.id)
    )
    assert workspace_response.status_code == 200
    assert workspace_response.json()["membership"]["role"] == "administrator"
    assert (
        await client.get(f"/profiles/{actors['profiles'][0].id}", headers=_auth(owner.id))
    ).status_code == 200
    assert (
        await client.get(f"/repositories/{repository_id}/revisions", headers=_auth(owner.id))
    ).status_code == 200
    assert (
        await client.get(f"/profiles/{actors['profiles'][1].id}", headers=_auth(owner.id))
    ).status_code == 404
    assert (
        await client.get(
            f"/repositories/{other_source.ingestion_result['repository_id']}/revisions",
            headers=_auth(owner.id),
        )
    ).status_code == 404

    search_path = f"/repositories/{repository_id}/revisions/{revision_id}/search"
    for principal in (administrator, maintainer, viewer):
        headers = _auth(principal.id)
        assert (
            await client.get(f"/analyses/{analysis_id}/report", headers=headers)
        ).status_code == 404
        assert (await client.get(f"/workspaces/{workspace_id}", headers=headers)).status_code == 200
        assert (
            await client.get(f"/workspaces/{bob_workspace.id}", headers=headers)
        ).status_code == (404 if principal in (maintainer, viewer) else 200)
        assert (
            await client.get(f"/profiles/{actors['profiles'][0].id}", headers=headers)
        ).status_code == 404
        assert (
            await client.put(
                f"/profiles/{actors['profiles'][0].id}",
                headers=headers,
                json={"github_username": "unauthorized-change"},
            )
        ).status_code == 404
        assert (
            await client.delete(f"/profiles/{actors['profiles'][0].id}", headers=headers)
        ).status_code == 404
        assert (
            await client.get(f"/repository-ingestions/{source.id}", headers=headers)
        ).status_code == 404
        assert (
            await client.get(f"/repositories/{repository_id}/revisions", headers=headers)
        ).status_code == 404
        for mode in ("keyword", "semantic", "hybrid"):
            response = await client.post(
                search_path,
                headers=headers,
                json={"query": "private_marker", "mode": mode, "top_k": 2},
            )
            assert response.status_code == 404, response.text
        assert (
            await client.post(
                search_path,
                headers=headers,
                json={
                    "query": "private_marker",
                    "mode": "keyword",
                    "top_k": 2,
                    "workspace_id": workspace_id,
                },
            )
        ).status_code == 422
        assert (
            await client.get(f"/retrieval-indexes/{index_id}", headers=headers)
        ).status_code == 404
        assert (
            await client.post(
                "/retrieval-indexes", headers=headers, json={"ingestion_id": source.id}
            )
        ).status_code == 404
        assert (await client.get(f"/reviews/{review_id}", headers=headers)).status_code == 404
        assert (await client.get(f"/jobs/{review_id}", headers=headers)).status_code == 404
        assert (await client.post(f"/jobs/{review_id}/cancel", headers=headers)).status_code == 404
        durable_path = (
            f"/repositories/{repository_id}/revisions/{revision_id}/durable-investigations"
            f"/{investigation_id}"
        )
        assert (await client.get(durable_path, headers=headers)).status_code == 404
        history_path = (
            f"/repositories/{repository_id}/revisions/{revision_id}/durable-investigations"
        )
        assert (await client.get(history_path, headers=headers)).status_code == 404
        assert (
            await client.post(
                "/repository-ingestions",
                headers=headers,
                json={"profile_id": actors["profiles"][0].id, "repository": "owner/private"},
            )
        ).status_code == 404

        async with database() as db:
            assert (
                await profile_service.get_profile(db, actors["profiles"][0].id, principal.id)
                is None
            )
        async with database() as db:
            with pytest.raises(HTTPException) as denied:
                await repository_catalog.revisions(db, principal.id, repository_id, 20, 0)
            assert denied.value.status_code == 404

        async with database() as db:
            with pytest.raises(HTTPException) as denied:
                await github_ingestion.submit(
                    db, actors["profiles"][0].id, principal.id, "owner/private"
                )
            assert denied.value.status_code == 404
        async with database() as db:
            with pytest.raises(HTTPException) as denied:
                await keyword_retrieval.search(
                    db,
                    principal.id,
                    repository_id,
                    revision_id,
                    {"query": "private_marker", "mode": "keyword"},
                )
            assert denied.value.status_code == 404
        async with database() as db:
            with pytest.raises(HTTPException) as denied:
                await retrieval_indexing.status(db, principal.id, index_id)
            assert denied.value.status_code == 404
        async with database() as db:
            with pytest.raises(HTTPException) as denied:
                await job_queue.owned(db, review_id, principal.id)
            assert denied.value.status_code == 404
        async with database() as db:
            with pytest.raises(HTTPException) as denied:
                await durable_investigation.status(
                    db, principal.id, repository_id, revision_id, investigation_id
                )
            assert denied.value.status_code == 404

        async with database() as db:
            visible = await execute_mcp(db, principal.id, "list_repositories", Page())
            assert repository_id not in {item["id"] for item in visible["items"]}
            with pytest.raises(HTTPException) as denied:
                await execute_mcp(
                    db,
                    principal.id,
                    "list_revisions",
                    Revisions(repository_id=repository_id),
                )
            assert denied.value.status_code == 404
            with pytest.raises(HTTPException) as denied:
                await execute_mcp(
                    db,
                    principal.id,
                    "search_source",
                    Search(
                        repository_id=repository_id,
                        revision_id=revision_id,
                        query="private_marker",
                    ),
                )
            assert denied.value.status_code == 404
            with pytest.raises(HTTPException) as denied:
                await execute_mcp(
                    db,
                    principal.id,
                    "read_source_excerpt",
                    Excerpt(
                        repository_id=repository_id,
                        revision_id=revision_id,
                        chunk_id=str(uuid4()),
                    ),
                )
            assert denied.value.status_code == 404

        await review_service.run_review_job(review_id, actors["profiles"][0].id, principal.id)

    report = await client.get(f"/analyses/{analysis_id}/report", headers=_auth(owner.id))
    assert report.status_code == 200, report.text
    assert report.json()["producer"] == "deterministic"

    async with database() as db:
        assert (await db.get(Review, review_id)).status == "pending"
        assert (await db.get(User, owner.id)).is_active


@pytest.mark.parametrize(
    ("change", "expected_audit", "expected_metadata"),
    [
        ("viewer", 403, 200),
        ("pending", 404, 200),
        ("suspended", 404, 404),
        ("removed", 404, 404),
        ("inactive", 401, 401),
    ],
)
async def test_existing_token_rechecks_current_membership_and_user_state(
    client, database, actors, change, expected_audit, expected_metadata
):
    workspace_id, _owner, administrator, _maintainer, _viewer = await _shared_team(database, actors)
    headers = _auth(administrator.id)
    assert (
        await client.get(f"/workspaces/{workspace_id}/audit", headers=headers)
    ).status_code == 200
    async with database() as db:
        if change == "viewer":
            await db.execute(
                update(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.user_id == administrator.id,
                )
                .values(role="viewer")
            )
        elif change == "inactive":
            await db.execute(
                update(User).where(User.id == administrator.id).values(is_active=False)
            )
        else:
            await db.execute(
                update(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.user_id == administrator.id,
                )
                .values(
                    status=change,
                    removed_at=datetime.now(UTC) if change == "removed" else None,
                )
            )
        await db.commit()
    assert (
        await client.get(f"/workspaces/{workspace_id}/audit", headers=headers)
    ).status_code == expected_audit
    assert (
        await client.get(f"/workspaces/{workspace_id}", headers=headers)
    ).status_code == expected_metadata


async def test_suspended_workspace_metadata_is_owner_only_and_has_no_mutations(
    client, database, actors
):
    workspace_id, owner, administrator, _maintainer, _viewer = await _shared_team(database, actors)
    async with database() as db:
        await db.execute(
            update(Workspace).where(Workspace.id == workspace_id).values(status="suspended")
        )
        await db.commit()
    owner_response = await client.get(f"/workspaces/{workspace_id}", headers=_auth(owner.id))
    assert owner_response.status_code == 200
    assert set(owner_response.json()) == {"id", "name", "status"}
    for route in ("", "/members", "/audit"):
        assert (
            await client.get(f"/workspaces/{workspace_id}{route}", headers=_auth(administrator.id))
        ).status_code == 404
    assert (
        await client.patch(
            f"/workspaces/{workspace_id}",
            headers=_auth(owner.id),
            json={"name": "no reactivation"},
        )
    ).status_code == 404
    async with database() as db:
        workspace = await db.get(Workspace, workspace_id)
        events = (
            await db.scalars(
                select(WorkspaceAuditEvent).where(WorkspaceAuditEvent.workspace_id == workspace_id)
            )
        ).all()
        assert workspace.status == "suspended"
        assert all(event.action != "workspace_renamed" for event in events)


async def test_concurrent_admin_demotion_and_admin_mutation_revalidate_under_lock(
    client, database, actors
):
    workspace_id, owner, administrator, _maintainer, _viewer = await _shared_team(database, actors)
    target = User(id=str(uuid4()), email=f"{uuid4()}@example.invalid", hashed_password="test")
    async with database() as db, db.begin():
        db.add(target)
    base = f"/workspaces/{workspace_id}/members"
    demotion, proposal = await asyncio.wait_for(
        asyncio.gather(
            client.post(
                f"{base}/{administrator.id}/role",
                headers=_auth(owner.id),
                json={"role": "viewer"},
            ),
            client.post(
                f"{base}/{target.id}/propose",
                headers=_auth(administrator.id),
                json={"role": "viewer"},
            ),
        ),
        timeout=10,
    )
    assert demotion.status_code == 200, demotion.text
    assert proposal.status_code in {200, 403}, proposal.text
    async with database() as db:
        demoted = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == administrator.id,
            )
        )
        target_membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == target.id,
            )
        )
        assert demoted.role == "viewer"
        assert (target_membership is not None) is (proposal.status_code == 200)
        if target_membership is not None:
            assert target_membership.status == "pending" and target_membership.role == "viewer"
        assert await db.scalar(
            select(WorkspaceMembership.id).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.role == "owner",
                WorkspaceMembership.status == "active",
            )
        )
        proposal_events = (
            await db.scalars(
                select(WorkspaceAuditEvent).where(
                    WorkspaceAuditEvent.workspace_id == workspace_id,
                    WorkspaceAuditEvent.action == "membership_propose",
                )
            )
        ).all()
        assert any(
            event.details.get("target_id") == str(target.id) for event in proposal_events
        ) is (proposal.status_code == 200)


async def test_concurrent_ownership_transfer_and_member_removal_keep_valid_owner(
    client, database, actors
):
    workspace_id, owner, administrator, _maintainer, _viewer = await _shared_team(database, actors)
    members = f"/workspaces/{workspace_id}/members"
    transfer, removal = await asyncio.wait_for(
        asyncio.gather(
            client.post(f"{members}/{administrator.id}/transfer", headers=_auth(owner.id)),
            client.post(f"{members}/{administrator.id}/remove", headers=_auth(owner.id)),
        ),
        timeout=10,
    )
    assert transfer.status_code in {200, 409}, transfer.text
    assert removal.status_code in {200, 404}, removal.text
    async with database() as db:
        workspace = await db.get(Workspace, workspace_id)
        memberships = (
            await db.scalars(
                select(WorkspaceMembership).where(WorkspaceMembership.workspace_id == workspace_id)
            )
        ).all()
        assert workspace.status == "active"
        assert any(
            membership.role == "owner" and membership.status == "active"
            for membership in memberships
        )
        target = next(member for member in memberships if member.user_id == administrator.id)
        if transfer.status_code == 200:
            assert target.role == "owner" and target.status == "active"
            assert removal.status_code == 404
        else:
            assert target.status == "removed" and removal.status_code == 200
        actions = (
            await db.scalars(
                select(WorkspaceAuditEvent.action).where(
                    WorkspaceAuditEvent.workspace_id == workspace_id
                )
            )
        ).all()
        assert ("membership_transfer" in actions) is (transfer.status_code == 200)
        assert ("membership_remove" in actions) is (removal.status_code == 200)
