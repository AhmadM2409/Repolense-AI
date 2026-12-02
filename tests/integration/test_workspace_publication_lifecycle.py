"""PostgreSQL lifecycle and internal canonical-source checks for Phase 3.4D."""

import asyncio
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, update

from core.models import (
    IngestedSource,
    Repository,
    RepositoryRevision,
    User,
    Workspace,
    WorkspaceMembership,
    WorkspaceRepositoryPublication,
    WorkspaceRepositoryRevisionPin,
)
from core.models.workspace import WorkspaceAuditEvent
from core.security import create_access_token
from core.services import workspace_publication as service
from core.services.resource_authorization import (
    ResourcePermission,
    WorkspacePublicationScope,
    _validate_workspace_publication_candidate,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.environ.get("REPOLENS_TEST_DATABASE_URL"),
        reason="Set a dedicated PostgreSQL verification URL",
    ),
]


def _auth(user_id):
    return {"Authorization": f"Bearer {create_access_token({'sub': user_id})}"}


async def _seed(database, actors):
    owner, workspace_owner = actors["users"]
    profile = actors["profiles"][0]
    async with database() as db:
        workspace = await db.scalar(
            select(Workspace).where(Workspace.created_by == workspace_owner.id)
        )
        repository = Repository(
            profile_id=profile.id,
            provider="github",
            full_name=f"fixture/publication-{uuid4().hex}",
        )
        db.add(repository)
        await db.flush()
        revisions = [
            RepositoryRevision(
                repository_id=repository.id,
                profile_id=profile.id,
                commit_sha=("a" if index == 0 else "b") * 40,
            )
            for index in range(2)
        ]
        db.add_all(revisions)
        await db.flush()
        sources = [
            IngestedSource(
                profile_id=profile.id,
                source_type="repo",
                revision_id=revision.id,
                path=f"src/file-{index}.py",
                text=f"# canonical source {index}\n",
                content_hash=("c" if index == 0 else "d") * 64,
            )
            for index, revision in enumerate(revisions)
        ]
        alternate_repository = Repository(
            profile_id=profile.id,
            provider="github",
            full_name=f"fixture/alternate-{uuid4().hex}",
        )
        foreign_profile = actors["profiles"][1]
        foreign_repository = Repository(
            profile_id=foreign_profile.id,
            provider="github",
            full_name=f"fixture/foreign-{uuid4().hex}",
        )
        db.add_all([alternate_repository, foreign_repository])
        await db.flush()
        alternate_revision = RepositoryRevision(
            repository_id=alternate_repository.id,
            profile_id=profile.id,
            commit_sha="e" * 40,
        )
        foreign_revision = RepositoryRevision(
            repository_id=foreign_repository.id,
            profile_id=foreign_profile.id,
            commit_sha="f" * 40,
        )
        db.add_all([alternate_revision, foreign_revision])
        await db.flush()
        alternate_source = IngestedSource(
            profile_id=profile.id,
            source_type="repo",
            revision_id=alternate_revision.id,
            path="src/alternate.py",
            text="# alternate repository source\n",
        )
        foreign_source = IngestedSource(
            profile_id=foreign_profile.id,
            source_type="repo",
            revision_id=foreign_revision.id,
            path="src/foreign.py",
            text="# foreign profile source\n",
        )
        db.add_all([alternate_source, foreign_source])
        db.add_all(sources)
        db.add(
            WorkspaceMembership(
                workspace_id=workspace.id,
                user_id=owner.id,
                role="viewer",
                status="active",
            )
        )
        await db.commit()
        return {
            "resource_owner": owner.id,
            "workspace_owner": workspace_owner.id,
            "workspace": workspace.id,
            "personal_workspace": await db.scalar(
                select(Workspace.id).where(Workspace.created_by == owner.id)
            ),
            "profile": profile.id,
            "repository": repository.id,
            "alternate_repository": alternate_repository.id,
            "foreign_repository": foreign_repository.id,
            "revisions": [revision.id for revision in revisions],
            "sources": [source.id for source in sources],
            "alternate_revision": alternate_revision.id,
            "alternate_source": alternate_source.id,
            "foreign_revision": foreign_revision.id,
            "foreign_source": foreign_source.id,
        }


async def _request(database, ids, revision_ids=None):
    async with database() as db, db.begin():
        return await service.request_publication(
            db,
            ids["resource_owner"],
            ids["workspace"],
            ids["repository"],
            revision_ids or ids["revisions"][:1],
        )


async def _approve(database, ids, publication_id):
    async with database() as db, db.begin():
        return await service.approve_publication(
            db, ids["workspace_owner"], ids["workspace"], publication_id
        )


async def test_owner_consent_and_owner_approval_are_separate_audited_operations(
    database, actors, client
):
    ids = await _seed(database, actors)
    request = await client.post(
        f"/workspaces/{ids['workspace']}/publications",
        json={"repository_id": ids["repository"], "revision_ids": ids["revisions"][:1]},
        headers=_auth(ids["resource_owner"]),
    )
    assert request.status_code == 201
    requested = request.json()
    assert requested["status"] == "pending"
    assert "profile_id" not in requested and "resource_owner_id" not in requested
    publication_id = requested["id"]

    pending = await client.get(
        f"/workspaces/{ids['workspace']}/publications/pending",
        headers=_auth(ids["workspace_owner"]),
    )
    assert pending.status_code == 200
    assert pending.json()[0]["repository_name"]
    assert pending.json()[0]["revisions"] == [
        {"revision_id": ids["revisions"][0], "commit_sha": "a" * 40}
    ]
    assert (
        await client.get(
            f"/workspaces/{ids['workspace']}/publications/pending",
            headers=_auth(ids["resource_owner"]),
        )
    ).status_code == 404

    approved = await client.post(
        f"/workspaces/{ids['workspace']}/publications/{publication_id}/approve",
        headers=_auth(ids["workspace_owner"]),
    )
    assert approved.status_code == 200 and approved.json()["status"] == "active"
    async with database() as db:
        events = (
            await db.scalars(
                select(WorkspaceAuditEvent)
                .where(WorkspaceAuditEvent.workspace_id == ids["workspace"])
                .order_by(WorkspaceAuditEvent.created_at, WorkspaceAuditEvent.id)
            )
        ).all()
        actions = [event.action for event in events]
        assert "repository_publication_requested" in actions
        assert "repository_publication_consented" in actions
        assert "repository_revision_pinned" in actions
        assert "repository_publication_approved" in actions
        assert all(event.actor_kind == "user" and event.actor_id for event in events)
        pins = (
            await db.scalars(
                select(WorkspaceRepositoryRevisionPin).where(
                    WorkspaceRepositoryRevisionPin.publication_id == publication_id
                )
            )
        ).all()
        assert [pin.revision_id for pin in pins] == [ids["revisions"][0]]

    audit = await client.get(
        f"/workspaces/{ids['workspace']}/audit", headers=_auth(ids["workspace_owner"])
    )
    assert audit.status_code == 200
    assert {event["event_type"] for event in audit.json()} >= {
        "repository_publication_requested",
        "repository_publication_consented",
        "repository_revision_pinned",
        "repository_publication_approved",
    }
    assert all("details" not in event and "repository_name" not in event for event in audit.json())


async def test_same_person_may_consent_and_approve_only_in_separate_calls(database, actors):
    ids = await _seed(database, actors)
    async with database() as db:
        personal_workspace = await db.scalar(
            select(Workspace).where(Workspace.created_by == ids["resource_owner"])
        )
    async with database() as db, db.begin():
        publication = await service.request_publication(
            db,
            ids["resource_owner"],
            personal_workspace.id,
            ids["repository"],
            ids["revisions"][:1],
        )
        publication_id = publication.id
    async with database() as db, db.begin():
        approved = await service.approve_publication(
            db, ids["resource_owner"], personal_workspace.id, publication_id
        )
        assert approved.status == "active"
    async with database() as db:
        consent_actor = await db.scalar(
            select(WorkspaceAuditEvent.actor_id).where(
                WorkspaceAuditEvent.workspace_id == personal_workspace.id,
                WorkspaceAuditEvent.action == "repository_publication_consented",
            )
        )
        approval_actor = await db.scalar(
            select(WorkspaceAuditEvent.actor_id).where(
                WorkspaceAuditEvent.workspace_id == personal_workspace.id,
                WorkspaceAuditEvent.action == "repository_publication_approved",
            )
        )
        assert consent_actor == approval_actor == ids["resource_owner"]


@pytest.mark.parametrize("membership_status", ["pending", "suspended", "removed"])
async def test_request_rejects_nonactive_owner_membership(database, actors, membership_status):
    ids = await _seed(database, actors)
    async with database() as db, db.begin():
        membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ids["workspace"],
                WorkspaceMembership.user_id == ids["resource_owner"],
            )
        )
        membership.status = membership_status
        if membership_status == "removed":
            membership.removed_at = datetime.now(UTC)
    with pytest.raises(HTTPException) as error:
        await _request(database, ids)
    assert error.value.status_code == 404


async def test_request_rejects_nonowner_inactive_owner_and_suspended_workspace(database, actors):
    ids = await _seed(database, actors)
    with pytest.raises(HTTPException) as error:
        async with database() as db, db.begin():
            await service.request_publication(
                db,
                ids["workspace_owner"],
                ids["workspace"],
                ids["repository"],
                ids["revisions"][:1],
            )
    assert error.value.status_code == 404
    async with database() as db, db.begin():
        await db.execute(
            update(User).where(User.id == ids["resource_owner"]).values(is_active=False)
        )
    with pytest.raises(HTTPException):
        await _request(database, ids)

    async with database() as db, db.begin():
        await db.execute(
            update(User).where(User.id == ids["resource_owner"]).values(is_active=True)
        )
        await db.execute(
            update(Workspace).where(Workspace.id == ids["workspace"]).values(status="suspended")
        )
    with pytest.raises(HTTPException) as error:
        await _request(database, ids)
    assert error.value.status_code == 404


async def test_revision_scope_duplicate_selection_and_conflicting_publication_rejected(
    database, actors
):
    ids = await _seed(database, actors)
    async with database() as db:
        foreign_revision = await db.scalar(
            select(RepositoryRevision.id).where(
                RepositoryRevision.profile_id == actors["profiles"][1].id
            )
        )
    with pytest.raises(HTTPException) as error:
        await _request(database, ids, [foreign_revision])
    assert error.value.status_code == 404
    with pytest.raises(HTTPException) as error:
        await _request(database, ids, [ids["alternate_revision"]])
    assert error.value.status_code == 404
    with pytest.raises(HTTPException) as error:
        await _request(database, ids, [ids["revisions"][0], ids["revisions"][0]])
    assert error.value.status_code == 409
    await _request(database, ids)
    with pytest.raises(HTTPException) as error:
        await _request(database, ids, ids["revisions"][1:])
    assert error.value.status_code == 409


async def test_concurrent_requests_create_at_most_one_pending_publication(database, actors):
    ids = await _seed(database, actors)

    async def create_one():
        try:
            return await _request(database, ids)
        except HTTPException as error:
            return error.status_code

    outcomes = await asyncio.wait_for(asyncio.gather(create_one(), create_one()), timeout=10)
    assert sum(isinstance(item, WorkspaceRepositoryPublication) for item in outcomes) == 1
    assert outcomes.count(409) == 1


async def test_concurrent_cross_workspace_requests_and_approvals_use_stable_user_locks(
    database, actors
):
    ids = await _seed(database, actors)

    async def request(workspace_id):
        async with database() as db, db.begin():
            return await service.request_publication(
                db,
                ids["resource_owner"],
                workspace_id,
                ids["repository"],
                ids["revisions"][:1],
            )

    requests = await asyncio.wait_for(
        asyncio.gather(request(ids["workspace"]), request(ids["personal_workspace"])),
        timeout=10,
    )
    assert {item.workspace_id for item in requests} == {
        ids["workspace"],
        ids["personal_workspace"],
    }

    async def approve(workspace_id, actor_id, publication_id):
        async with database() as db, db.begin():
            return await service.approve_publication(db, actor_id, workspace_id, publication_id)

    approvals = await asyncio.wait_for(
        asyncio.gather(
            approve(ids["workspace"], ids["workspace_owner"], requests[0].id),
            approve(ids["personal_workspace"], ids["resource_owner"], requests[1].id),
        ),
        timeout=10,
    )
    assert all(item.status == "active" for item in approvals)


async def test_approval_revalidates_owner_role_and_resource_owner_membership(database, actors):
    ids = await _seed(database, actors)
    publication = await _request(database, ids)
    async with database() as db, db.begin():
        await db.execute(
            update(WorkspaceMembership)
            .where(
                WorkspaceMembership.workspace_id == ids["workspace"],
                WorkspaceMembership.user_id == ids["workspace_owner"],
            )
            .values(role="administrator")
        )
    with pytest.raises(HTTPException) as error:
        await _approve(database, ids, publication.id)
    assert error.value.status_code == 404

    async with database() as db, db.begin():
        await db.execute(
            update(WorkspaceMembership)
            .where(
                WorkspaceMembership.workspace_id == ids["workspace"],
                WorkspaceMembership.user_id == ids["workspace_owner"],
            )
            .values(role="owner")
        )
        owner_membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ids["workspace"],
                WorkspaceMembership.user_id == ids["resource_owner"],
            )
        )
        owner_membership.status = "removed"
        owner_membership.removed_at = datetime.now(UTC)
    with pytest.raises(HTTPException) as error:
        await _approve(database, ids, publication.id)
    assert error.value.status_code == 409


async def test_concurrent_approval_and_revocation_end_revoked(database, actors):
    ids = await _seed(database, actors)
    publication = await _request(database, ids)

    async def approve():
        try:
            return await _approve(database, ids, publication.id)
        except HTTPException as error:
            return error.status_code

    async def revoke():
        async with database() as db, db.begin():
            return await service.revoke_publication(
                db,
                ids["resource_owner"],
                ids["workspace"],
                publication.id,
            )

    results = await asyncio.wait_for(asyncio.gather(approve(), revoke()), timeout=10)
    assert any(isinstance(item, WorkspaceRepositoryPublication) for item in results)
    async with database() as db:
        persisted = await db.get(WorkspaceRepositoryPublication, publication.id)
        assert persisted.status == "revoked"
        assert persisted.revoked_by_user_id == ids["resource_owner"]
        pin_count = await db.scalar(
            select(func.count())
            .select_from(WorkspaceRepositoryRevisionPin)
            .where(WorkspaceRepositoryRevisionPin.publication_id == publication.id)
        )
        assert pin_count == 1


async def test_revoke_is_authorized_idempotent_and_never_reactivates(database, actors):
    ids = await _seed(database, actors)
    publication = await _request(database, ids)
    async with database() as db, db.begin():
        result = await service.revoke_publication(
            db, ids["workspace_owner"], ids["workspace"], publication.id
        )
        assert result.status == "revoked"
    async with database() as db:
        before = await db.scalar(
            select(func.count())
            .select_from(WorkspaceAuditEvent)
            .where(
                WorkspaceAuditEvent.workspace_id == ids["workspace"],
                WorkspaceAuditEvent.action == "repository_publication_revoked",
            )
        )
    async with database() as db, db.begin():
        result = await service.revoke_publication(
            db, ids["resource_owner"], ids["workspace"], publication.id
        )
        assert result.status == "revoked"
    async with database() as db:
        after = await db.scalar(
            select(func.count())
            .select_from(WorkspaceAuditEvent)
            .where(
                WorkspaceAuditEvent.workspace_id == ids["workspace"],
                WorkspaceAuditEvent.action == "repository_publication_revoked",
            )
        )
    assert before == after == 1
    with pytest.raises(HTTPException) as error:
        await _approve(database, ids, publication.id)
    assert error.value.status_code == 409


async def test_revoke_endpoint_rejects_unrelated_member_and_allows_current_owner(
    database, actors, client
):
    ids = await _seed(database, actors)
    outsider_id = str(uuid4())
    async with database() as db, db.begin():
        db.add(User(id=outsider_id, email=f"{outsider_id}@example.invalid", hashed_password="test"))
        await db.flush()
        db.add(
            WorkspaceMembership(
                workspace_id=ids["workspace"],
                user_id=outsider_id,
                role="viewer",
                status="active",
            )
        )
    publication = await client.post(
        f"/workspaces/{ids['workspace']}/publications",
        json={"repository_id": ids["repository"], "revision_ids": ids["revisions"][:1]},
        headers=_auth(ids["resource_owner"]),
    )
    assert publication.status_code == 201
    publication_id = publication.json()["id"]
    path = f"/workspaces/{ids['workspace']}/publications/{publication_id}/revoke"
    denied = await client.post(path, headers=_auth(outsider_id))
    assert denied.status_code == 404
    allowed = await client.post(path, headers=_auth(ids["resource_owner"]))
    assert allowed.status_code == 200 and allowed.json()["status"] == "revoked"


async def test_canonical_read_is_exact_pinned_source_and_not_a_public_route(
    database, actors, client
):
    ids = await _seed(database, actors)
    publication = await _request(database, ids)
    await _approve(database, ids, publication.id)
    async with database() as db:
        source = await service.read_canonical_source(
            db,
            ids["workspace_owner"],
            workspace_id=ids["workspace"],
            publication_id=publication.id,
            repository_id=ids["repository"],
            revision_id=ids["revisions"][0],
            source_id=ids["sources"][0],
        )
        assert source.path == "src/file-0.py"
        assert source.commit_sha == "a" * 40
        assert source.text == "# canonical source 0\n"
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await service.read_canonical_source(
                db,
                ids["workspace_owner"],
                workspace_id=ids["workspace"],
                publication_id=publication.id,
                repository_id=ids["repository"],
                revision_id=ids["revisions"][1],
                source_id=ids["sources"][1],
            )
        assert error.value.status_code == 404
    async with database() as db:
        with pytest.raises(HTTPException):
            await service.read_canonical_source(
                db,
                ids["workspace_owner"],
                workspace_id=ids["workspace"],
                publication_id=publication.id,
                repository_id=ids["repository"],
                revision_id=ids["revisions"][0],
                source_id=ids["sources"][1],
            )
    for repository_id, revision_id, source_id in [
        (ids["alternate_repository"], ids["alternate_revision"], ids["alternate_source"]),
        (ids["repository"], ids["foreign_revision"], ids["foreign_source"]),
    ]:
        async with database() as db:
            with pytest.raises(HTTPException):
                await service.read_canonical_source(
                    db,
                    ids["workspace_owner"],
                    workspace_id=ids["workspace"],
                    publication_id=publication.id,
                    repository_id=repository_id,
                    revision_id=revision_id,
                    source_id=source_id,
                )
    async with database() as db:
        with pytest.raises(HTTPException):
            await service.read_canonical_source(
                db,
                ids["workspace_owner"],
                workspace_id=ids["personal_workspace"],
                publication_id=publication.id,
                repository_id=ids["repository"],
                revision_id=ids["revisions"][0],
                source_id=ids["sources"][0],
            )
    assert (
        await client.get(
            f"/repositories/{ids['repository']}/revisions", headers=_auth(ids["workspace_owner"])
        )
    ).status_code == 404
    assert (
        await client.get(
            f"/repositories/{ids['repository']}/revisions", headers=_auth(ids["resource_owner"])
        )
    ).status_code == 200
    assert (
        await client.get(
            f"/workspaces/{ids['workspace']}/publications/{publication.id}/sources/{ids['sources'][0]}",
            headers=_auth(ids["workspace_owner"]),
        )
    ).status_code == 404


async def test_canonical_read_rejects_nonrepository_source_on_pinned_revision(database, actors):
    ids = await _seed(database, actors)
    publication = await _request(database, ids)
    await _approve(database, ids, publication.id)
    private_source = IngestedSource(
        profile_id=ids["profile"],
        source_type="resume",
        revision_id=ids["revisions"][0],
        path="private/resume.md",
        text="private profile data",
    )
    async with database() as db, db.begin():
        db.add(private_source)
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await service.read_canonical_source(
                db,
                ids["workspace_owner"],
                workspace_id=ids["workspace"],
                publication_id=publication.id,
                repository_id=ids["repository"],
                revision_id=ids["revisions"][0],
                source_id=private_source.id,
            )
        assert error.value.status_code == 404


@pytest.mark.parametrize(
    "state", ["revoked", "inactive_owner", "suspended_workspace", "removed_member"]
)
async def test_canonical_reads_recheck_current_authorization(database, actors, state):
    ids = await _seed(database, actors)
    publication = await _request(database, ids)
    await _approve(database, ids, publication.id)
    async with database() as db, db.begin():
        if state == "revoked":
            await service.revoke_publication(
                db, ids["resource_owner"], ids["workspace"], publication.id
            )
        elif state == "inactive_owner":
            await db.execute(
                update(User).where(User.id == ids["resource_owner"]).values(is_active=False)
            )
        elif state == "suspended_workspace":
            await db.execute(
                update(Workspace).where(Workspace.id == ids["workspace"]).values(status="suspended")
            )
        else:
            member = await db.scalar(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.workspace_id == ids["workspace"],
                    WorkspaceMembership.user_id == ids["workspace_owner"],
                )
            )
            member.status = "suspended"
    async with database() as db:
        with pytest.raises(HTTPException):
            await service.read_canonical_source(
                db,
                ids["workspace_owner"],
                workspace_id=ids["workspace"],
                publication_id=publication.id,
                repository_id=ids["repository"],
                revision_id=ids["revisions"][0],
                source_id=ids["sources"][0],
            )


async def test_resource_owner_leaving_preserves_publication_but_blocks_reads(database, actors):
    ids = await _seed(database, actors)
    publication = await _request(database, ids)
    await _approve(database, ids, publication.id)
    async with database() as db, db.begin():
        member = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ids["workspace"],
                WorkspaceMembership.user_id == ids["resource_owner"],
            )
        )
        member.status = "removed"
        member.removed_at = datetime.now(UTC)
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await service.read_canonical_source(
                db,
                ids["workspace_owner"],
                workspace_id=ids["workspace"],
                publication_id=publication.id,
                repository_id=ids["repository"],
                revision_id=ids["revisions"][0],
                source_id=ids["sources"][0],
            )
        assert error.value.status_code == 404
        persisted = await db.get(WorkspaceRepositoryPublication, publication.id)
        assert persisted.status == "active"
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceRepositoryRevisionPin)
                .where(WorkspaceRepositoryRevisionPin.publication_id == publication.id)
            )
            == 1
        )
    async with database() as db:
        with pytest.raises(HTTPException):
            await service.read_canonical_source(
                db,
                ids["resource_owner"],
                workspace_id=ids["workspace"],
                publication_id=publication.id,
                repository_id=ids["repository"],
                revision_id=ids["revisions"][0],
                source_id=ids["sources"][0],
            )


async def test_failed_pin_insert_rolls_back_publication_and_audit(database, actors):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    ids = await _seed(database, actors)
    async with database() as db:
        await db.execute(text("""
            CREATE FUNCTION reject_workspace_pin() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'test pin rejection'; END $$
        """))
        await db.execute(text("""
            CREATE TRIGGER reject_workspace_pin_before_insert
            BEFORE INSERT ON workspace_repository_revision_pins
            FOR EACH ROW EXECUTE FUNCTION reject_workspace_pin()
        """))
        await db.commit()
    with pytest.raises(DBAPIError):
        async with database() as db:
            await service.request_publication(
                db,
                ids["resource_owner"],
                ids["workspace"],
                ids["repository"],
                ids["revisions"][:1],
            )
            await db.commit()
    async with database() as db:
        await db.execute(
            text(
                "DROP TRIGGER reject_workspace_pin_before_insert "
                "ON workspace_repository_revision_pins"
            )
        )
        await db.execute(text("DROP FUNCTION reject_workspace_pin()"))
        await db.commit()
        assert (
            await db.scalar(select(func.count()).select_from(WorkspaceRepositoryPublication)) == 0
        )
        assert (
            await db.scalar(select(func.count()).select_from(WorkspaceRepositoryRevisionPin)) == 0
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceAuditEvent)
                .where(WorkspaceAuditEvent.action.like("repository_publication_%"))
            )
            == 0
        )


async def test_failed_audit_write_rolls_back_publication_and_pins(database, actors, monkeypatch):
    ids = await _seed(database, actors)
    original = service._audit

    def fail_on_consent(db, workspace_id, actor_id, action, **details):
        if action == "repository_publication_consented":
            raise RuntimeError("simulated audit persistence failure")
        original(db, workspace_id, actor_id, action, **details)

    monkeypatch.setattr(service, "_audit", fail_on_consent)
    async with database() as db:
        with pytest.raises(RuntimeError):
            await service.request_publication(
                db,
                ids["resource_owner"],
                ids["workspace"],
                ids["repository"],
                ids["revisions"][:1],
            )
        await db.rollback()
    async with database() as db:
        assert (
            await db.scalar(select(func.count()).select_from(WorkspaceRepositoryPublication)) == 0
        )
        assert (
            await db.scalar(select(func.count()).select_from(WorkspaceRepositoryRevisionPin)) == 0
        )
        assert (
            await db.scalar(
                select(func.count())
                .select_from(WorkspaceAuditEvent)
                .where(WorkspaceAuditEvent.action.like("repository_publication_%"))
            )
            == 0
        )


async def test_internal_candidate_rejects_revoked_publication_and_cross_workspace_scope(
    database, actors
):
    ids = await _seed(database, actors)
    publication = await _request(database, ids)
    await _approve(database, ids, publication.id)
    async with database() as db:
        candidate = await _validate_workspace_publication_candidate(
            db,
            ids["workspace_owner"],
            WorkspacePublicationScope(
                ids["workspace"],
                ids["repository"],
                publication.id,
                ids["revisions"][0],
            ),
            ResourcePermission.EVIDENCE_READ,
        )
        assert candidate.publication_id == publication.id
    async with database() as db, db.begin():
        await service.revoke_publication(
            db, ids["workspace_owner"], ids["workspace"], publication.id
        )
    async with database() as db:
        with pytest.raises(HTTPException):
            await _validate_workspace_publication_candidate(
                db,
                ids["workspace_owner"],
                WorkspacePublicationScope(
                    ids["workspace"],
                    ids["repository"],
                    publication.id,
                    ids["revisions"][0],
                ),
                ResourcePermission.EVIDENCE_READ,
            )
