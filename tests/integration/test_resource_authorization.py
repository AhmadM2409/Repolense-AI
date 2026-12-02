"""PostgreSQL resource-scope resolution and shared-access activation guards."""

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from core.models import (
    Repository,
    RepositoryRevision,
    User,
    Workspace,
    WorkspaceMembership,
    WorkspaceRepositoryPublication,
    WorkspaceRepositoryRevisionPin,
)
from core.services.resource_authorization import (
    PersonalResourceScope,
    ResourcePermission,
    WorkspacePublicationScope,
    _validate_workspace_publication_candidate,
    authorize_resource,
)
from tests.integration.test_auth_authorization import bearer

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.environ.get("REPOLENS_TEST_DATABASE_URL"),
        reason="Set a dedicated PostgreSQL verification URL",
    ),
]


async def _seed_candidate(database, actors, *, role="viewer"):
    owner, member = actors["users"]
    profile = actors["profiles"][0]
    now = datetime.now(UTC)
    async with database() as db:
        workspace = await db.scalar(select(Workspace).where(Workspace.created_by == owner.id))
        member_workspace = await db.scalar(
            select(Workspace).where(Workspace.created_by == member.id)
        )
        db.add(
            WorkspaceMembership(
                workspace_id=workspace.id, user_id=member.id, role=role, status="active"
            )
        )
        repository = Repository(
            profile_id=profile.id,
            provider="github",
            full_name=f"fixture/resource-{uuid4().hex}",
        )
        db.add(repository)
        await db.flush()
        revision = RepositoryRevision(
            repository_id=repository.id,
            profile_id=profile.id,
            commit_sha="a" * 40,
        )
        other_revision = RepositoryRevision(
            repository_id=repository.id,
            profile_id=profile.id,
            commit_sha="b" * 40,
        )
        foreign_profile_revision = RepositoryRevision(
            repository_id=actors["profiles"][1].id,
            profile_id=actors["profiles"][1].id,
            commit_sha="c" * 40,
        )
        # A real second repository lets substitution tests use valid foreign IDs.
        foreign_repository = Repository(
            profile_id=actors["profiles"][1].id,
            provider="github",
            full_name=f"fixture/foreign-{uuid4().hex}",
        )
        db.add(foreign_repository)
        await db.flush()
        foreign_profile_revision.repository_id = foreign_repository.id
        db.add_all([revision, other_revision, foreign_profile_revision])
        await db.flush()
        publication = WorkspaceRepositoryPublication(
            workspace_id=workspace.id,
            repository_id=repository.id,
            profile_id=profile.id,
            resource_owner_id=owner.id,
            published_by_user_id=owner.id,
            approved_by_user_id=owner.id,
            status="active",
            consented_at=now,
            approved_at=now,
        )
        db.add(publication)
        await db.flush()
        db.add(
            WorkspaceRepositoryRevisionPin(
                publication_id=publication.id,
                revision_id=revision.id,
                workspace_id=workspace.id,
                repository_id=repository.id,
                profile_id=profile.id,
            )
        )
        await db.commit()
        return {
            "owner": owner.id,
            "member": member.id,
            "workspace": workspace.id,
            "member_workspace": member_workspace.id,
            "profile": profile.id,
            "foreign_profile": actors["profiles"][1].id,
            "repository": repository.id,
            "foreign_repository": foreign_repository.id,
            "revision": revision.id,
            "unpinned_revision": other_revision.id,
            "foreign_revision": foreign_profile_revision.id,
            "publication": publication.id,
        }


async def _candidate(db, ids, permission=ResourcePermission.REPOSITORY_READ):
    return await _validate_workspace_publication_candidate(
        db,
        ids["member"],
        WorkspacePublicationScope(
            ids["workspace"], ids["repository"], ids["publication"], ids["revision"]
        ),
        permission,
    )


async def test_personal_owner_context_is_preserved_and_cross_user_is_denied(database, actors):
    ids = await _seed_candidate(database, actors)
    async with database() as db:
        own = await authorize_resource(
            db,
            ids["owner"],
            PersonalResourceScope(ids["repository"], ids["revision"]),
            ResourcePermission.REPOSITORY_READ,
        )
        assert own.profile_id == ids["profile"] and own.revision_id == ids["revision"]
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_resource(
                db,
                ids["member"],
                PersonalResourceScope(ids["repository"], ids["revision"]),
                ResourcePermission.REPOSITORY_READ,
            )
    assert error.value.status_code == 404
    async with database() as db, db.begin():
        await db.execute(update(User).where(User.id == ids["owner"]).values(is_active=False))
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_resource(
                db,
                ids["owner"],
                PersonalResourceScope(ids["repository"], ids["revision"]),
                ResourcePermission.REPOSITORY_READ,
            )
    assert error.value.status_code == 401


async def test_valid_publication_is_internal_candidate_but_never_shared_grant(
    database, actors, client
):
    ids = await _seed_candidate(database, actors)
    async with database() as db:
        candidate = await _candidate(db, ids)
        assert candidate.resource_owner_id == ids["owner"]
        assert candidate.workspace_id == ids["workspace"]
        assert candidate.repository_id == ids["repository"]
        assert candidate.revision_id == ids["revision"]
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_resource(
                db,
                ids["member"],
                WorkspacePublicationScope(
                    ids["workspace"],
                    ids["repository"],
                    ids["publication"],
                    ids["revision"],
                ),
                ResourcePermission.REPOSITORY_READ,
            )
    assert error.value.status_code == 404
    response = await client.get(
        f"/repositories/{ids['repository']}/revisions", headers=bearer(ids["member"])
    )
    assert response.status_code == 404
    owner_response = await client.get(
        f"/repositories/{ids['repository']}/revisions", headers=bearer(ids["owner"])
    )
    assert owner_response.status_code == 200


@pytest.mark.parametrize("status", ["pending", "suspended", "removed"])
async def test_nonactive_membership_is_rejected_from_current_state(database, actors, status):
    ids = await _seed_candidate(database, actors)
    async with database() as db, db.begin():
        membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == ids["workspace"],
                WorkspaceMembership.user_id == ids["member"],
            )
        )
        membership.status = status
        if status == "removed":
            membership.removed_at = datetime.now(UTC)
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await _candidate(db, ids)
    assert error.value.status_code == 404


async def test_suspended_workspace_and_inactive_users_fail_closed(database, actors):
    ids = await _seed_candidate(database, actors)
    async with database() as db, db.begin():
        await db.execute(
            update(Workspace).where(Workspace.id == ids["workspace"]).values(status="suspended")
        )
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await _candidate(db, ids)
    assert error.value.status_code == 404

    async with database() as db, db.begin():
        await db.execute(
            update(Workspace).where(Workspace.id == ids["workspace"]).values(status="active")
        )
        await db.execute(update(User).where(User.id == ids["owner"]).values(is_active=False))
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await _candidate(db, ids)
    assert error.value.status_code == 401
    async with database() as db, db.begin():
        await db.execute(update(User).where(User.id == ids["owner"]).values(is_active=True))
        await db.execute(update(User).where(User.id == ids["member"]).values(is_active=False))
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await _candidate(db, ids)
    assert error.value.status_code == 401


@pytest.mark.parametrize("publication_status", ["pending", "revoked"])
async def test_nonactive_publication_is_rejected(database, actors, publication_status):
    ids = await _seed_candidate(database, actors)
    async with database() as db, db.begin():
        publication = await db.get(WorkspaceRepositoryPublication, ids["publication"])
        publication.status = publication_status
        if publication_status == "pending":
            publication.approved_by_user_id = None
            publication.approved_at = None
        else:
            publication.revoked_by_user_id = ids["owner"]
            publication.revoked_at = datetime.now(UTC)
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await _candidate(db, ids)
    assert error.value.status_code == 404


@pytest.mark.parametrize(
    "scope_key", ["member_workspace", "foreign_repository", "foreign_revision", "unpinned_revision"]
)
async def test_scope_substitution_and_unpinned_revision_are_rejected(database, actors, scope_key):
    ids = await _seed_candidate(database, actors)
    scope = WorkspacePublicationScope(
        ids["workspace"], ids["repository"], ids["publication"], ids["revision"]
    )
    if scope_key == "member_workspace":
        scope = WorkspacePublicationScope(
            ids["member_workspace"], ids["repository"], ids["publication"], ids["revision"]
        )
    elif scope_key == "foreign_repository":
        scope = WorkspacePublicationScope(
            ids["workspace"],
            ids["foreign_repository"],
            ids["publication"],
            ids["revision"],
        )
    elif scope_key == "foreign_revision":
        scope = WorkspacePublicationScope(
            ids["workspace"],
            ids["repository"],
            ids["publication"],
            ids["foreign_revision"],
        )
    else:
        scope = WorkspacePublicationScope(
            ids["workspace"],
            ids["repository"],
            ids["publication"],
            ids["unpinned_revision"],
        )
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await _validate_workspace_publication_candidate(
                db, ids["member"], scope, ResourcePermission.REPOSITORY_READ
            )
    assert error.value.status_code == 404


async def test_role_is_reloaded_and_generation_permission_stays_disabled(database, actors):
    ids = await _seed_candidate(database, actors, role="administrator")
    async with database() as db:
        assert (await _candidate(db, ids, ResourcePermission.REPOSITORY_DELETE)).role.value == (
            "administrator"
        )
    async with database() as db, db.begin():
        await db.execute(
            update(WorkspaceMembership)
            .where(
                WorkspaceMembership.workspace_id == ids["workspace"],
                WorkspaceMembership.user_id == ids["member"],
            )
            .values(role="viewer")
        )
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await _candidate(db, ids, ResourcePermission.REPOSITORY_DELETE)
    assert error.value.status_code == 403
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_resource(
                db,
                ids["owner"],
                PersonalResourceScope(ids["repository"], ids["revision"]),
                ResourcePermission.REPORT_GENERATE,
            )
    assert error.value.status_code == 403


@pytest.mark.parametrize("permission", [ResourcePermission.JOB_READ, ResourcePermission.JOB_CANCEL])
async def test_job_permissions_fail_closed_without_job_identity(database, actors, permission):
    ids = await _seed_candidate(database, actors, role="owner")
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await _candidate(db, ids, permission)
    assert error.value.status_code == 403


async def test_unknown_permission_and_scope_are_rejected(database, actors):
    ids = await _seed_candidate(database, actors)
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_resource(
                db,
                ids["owner"],
                PersonalResourceScope(ids["repository"]),
                "mcp.mutate",
            )
    assert error.value.status_code == 403
    async with database() as db:
        with pytest.raises(HTTPException) as error:
            await authorize_resource(
                db, ids["owner"], {"workspace_id": ids["workspace"]}, "repository.read"
            )
    assert error.value.status_code == 403
