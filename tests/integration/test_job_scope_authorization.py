"""PostgreSQL authorization, report-isolation, and worker-scope tests for 3.4F."""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from core.models import (
    Investigation,
    Repository,
    RepositoryRevision,
    Review,
    User,
    Workspace,
    WorkspaceMembership,
)
from core.services import (
    job_authorization,
    job_queue,
    repository_analysis,
    review_service,
    workspace_publication,
)
from core.services.job_authorization import JobPermission

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.environ.get("REPOLENS_TEST_DATABASE_URL"),
        reason="Set a dedicated PostgreSQL verification URL",
    ),
]


async def _workspace_job(
    database, actors, *, status="pending", submitter_role="viewer", job_type="review"
):
    owner = actors["users"][0]
    profile = actors["profiles"][0]
    async with database() as db:
        workspace = await db.scalar(select(Workspace).where(Workspace.created_by == owner.id))
        administrator = User(
            email=f"admin-{uuid4().hex}@fixture.invalid",
            hashed_password="fixture-only",
            is_active=True,
        )
        maintainer = User(
            email=f"maintainer-{uuid4().hex}@fixture.invalid",
            hashed_password="fixture-only",
            is_active=True,
        )
        db.add_all([administrator, maintainer])
        await db.flush()
        submitter = (
            actors["users"][1]
            if submitter_role == "viewer"
            else owner if submitter_role == "owner" else maintainer
        )
        existing_membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace.id,
                WorkspaceMembership.user_id == submitter.id,
            )
        )
        if existing_membership is None:
            db.add(
                WorkspaceMembership(
                    workspace_id=workspace.id,
                    user_id=submitter.id,
                    role=submitter_role,
                    status="active",
                )
            )
        else:
            if submitter_role != "owner":
                existing_membership.role = submitter_role
            existing_membership.status = "active"
        db.add(
            WorkspaceMembership(
                workspace_id=workspace.id,
                user_id=administrator.id,
                role="administrator",
                status="active",
            )
        )
        if submitter.id != maintainer.id:
            db.add(
                WorkspaceMembership(
                    workspace_id=workspace.id,
                    user_id=maintainer.id,
                    role="maintainer",
                    status="active",
                )
            )
        repository = Repository(
            profile_id=profile.id,
            provider="github",
            full_name=f"fixture/job-{uuid4().hex}",
        )
        db.add(repository)
        await db.flush()
        revision = RepositoryRevision(
            profile_id=profile.id,
            repository_id=repository.id,
            commit_sha="a" * 40,
        )
        db.add(revision)
        await db.flush()
        publication = await workspace_publication.request_publication(
            db, owner.id, workspace.id, repository.id, [revision.id]
        )
        await workspace_publication.approve_publication(db, owner.id, workspace.id, publication.id)
        job = Review(
            id=str(uuid4()),
            profile_id=profile.id,
            revision_id=revision.id,
            job_type=job_type,
            report_kind="evidence",
            status=status,
            requested_repository=repository.full_name,
            analysis_result={"summary": "must not appear in metadata"},
            scope_kind="workspace",
            submitted_by_user_id=submitter.id,
            personal_owner_user_id=None,
            workspace_id=workspace.id,
            publication_id=publication.id,
            scope_repository_id=repository.id,
        )
        db.add(job)
        await db.flush()
        if job_type == "investigation":
            stamp = datetime.now(UTC)
            db.add(
                Investigation(
                    id=job.id,
                    owner_id=submitter.id,
                    profile_id=profile.id,
                    repository_id=repository.id,
                    revision_id=revision.id,
                    request={"objective": "workspace-only investigation detail"},
                    state={"version": 1, "events": {}, "attempts": []},
                    snapshot_digest="a" * 64,
                    deadline_at=stamp + timedelta(minutes=5),
                    outcome="completed",
                    final={"answer": "workspace-only report"},
                    created_at=stamp,
                    updated_at=stamp,
                )
            )
        await db.commit()
        return {
            "job": job.id,
            "owner": owner.id,
            "submitter": submitter.id,
            "administrator": administrator.id,
            "maintainer": maintainer.id,
            "workspace": workspace.id,
            "publication": publication.id,
            "repository": repository.id,
            "revision": revision.id,
        }


async def _personal_ingestion_job(database, actors, *, job_type="github_ingestion"):
    async with database() as db:
        row = Review(
            profile_id=actors["profiles"][0].id,
            job_type=job_type,
            report_kind="evidence" if job_type == "review" else "legacy_unverified",
            analysis_result={"summary": "private"} if job_type == "review" else None,
            requested_repository="fixture/personal-job",
            status="pending",
        )
        db.add(row)
        await db.commit()
        return row.id


async def test_personal_job_scope_is_derived_and_owner_only(database, actors):
    owner, other = actors["users"]
    job_id = actors["reviews"][0].id
    async with database() as db:
        job = await db.get(Review, job_id)
        assert job.scope_kind == "personal"
        assert job.submitted_by_user_id == owner.id
        assert job.personal_owner_user_id == owner.id
        assert job.workspace_id is None and job.publication_id is None
        assert (
            await job_authorization.authorize_personal_job(db, job_id, owner.id)
        ).scope_kind == "personal"
    async with database() as db:
        with pytest.raises(HTTPException) as denied:
            await job_authorization.authorize_personal_job(db, job_id, other.id)
    assert denied.value.status_code == 404


async def test_personal_scope_is_immutable(database, actors):
    job_id = actors["reviews"][0].id
    async with database() as db:
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await db.execute(
                    update(Review)
                    .where(Review.id == job_id)
                    .values(submitted_by_user_id=actors["users"][1].id)
                )
                await db.flush()
        await db.rollback()


async def test_personal_scope_rejects_submitter_not_owning_profile(database, actors):
    async with database() as db:
        owner, other = actors["users"]
        job = Review(
            profile_id=actors["profiles"][0].id,
            submitted_by_user_id=other.id,
            personal_owner_user_id=other.id,
            status="complete",
            job_type="review",
            report_kind="evidence",
            analysis_result={"engine_version": "fixture"},
        )
        db.add(job)
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()


async def test_personal_job_does_not_follow_profile_owner_transfer(database, actors):
    owner, new_owner = actors["users"]
    profile = actors["profiles"][0]
    async with database() as db:
        job = Review(
            profile_id=profile.id,
            status="complete",
            job_type="review",
            report_kind="evidence",
            analysis_result={"engine_version": "fixture"},
        )
        db.add(job)
        await db.commit()
        job_id = job.id

    from tests.database_probes import transfer_profile_owner

    async with database() as db:
        await transfer_profile_owner(db, profile.id, new_owner.id)
        await db.commit()

    async with database() as db:
        with pytest.raises(HTTPException):
            await job_authorization.authorize_personal_job(db, job_id, owner.id)
    async with database() as db:
        with pytest.raises(HTTPException):
            await job_authorization.authorize_personal_job(db, job_id, new_owner.id)
        assert await review_service.get_review(db, job_id, new_owner.id) is None
        rows, _ = await review_service.list_reviews(db, new_owner.id)
        assert job_id not in {row.id for row in rows}


async def test_public_personal_review_and_report_paths_hide_workspace_jobs(database, actors):
    ids = await _workspace_job(database, actors, status="complete")
    async with database() as db:
        assert await review_service.get_review(db, ids["job"], ids["owner"]) is None
        rows, _ = await review_service.list_reviews(db, ids["owner"], supported_only=True)
        assert ids["job"] not in {str(row.id) for row in rows}
        with pytest.raises(HTTPException):
            await repository_analysis.report(db, ids["job"], ids["owner"])


async def test_personal_investigation_history_hides_workspace_job_records(client, database, actors):
    from core.security import create_access_token

    ids = await _workspace_job(
        database, actors, status="complete", submitter_role="owner", job_type="investigation"
    )
    response = await client.get(
        f"/repositories/{ids['repository']}/revisions/{ids['revision']}/durable-investigations",
        headers={"Authorization": "Bearer " + create_access_token({"sub": ids["owner"]})},
    )
    assert response.status_code == 200
    assert response.json()["items"] == []


async def test_worker_rechecks_active_submitter_and_stops_without_retry(database, actors):
    from workers.run import run_attempt

    job_id = await _personal_ingestion_job(database, actors)
    async with database() as db:
        attempt = await job_queue.claim(db, "worker-test", job_id=job_id)
    assert attempt is not None and attempt.user_id == actors["users"][0].id
    attempt.factory = database

    async def revoke_during_execution(_factory, running_attempt):
        async with database() as db:
            await job_authorization.authorize_attempt(db, running_attempt)
        async with database() as db:
            await db.execute(
                update(User).where(User.id == running_attempt.user_id).values(is_active=False)
            )
            await db.commit()
        await running_attempt.checkpoint("before_result_persistence")

    await run_attempt(database, attempt, revoke_during_execution)
    async with database() as db:
        job = await db.get(Review, job_id)
        assert job.status == "failed"
        assert job.error_category == "authorization"
        assert job.retry_at is None
        assert job.attempt_count == 1


async def test_worker_completion_serializes_with_deactivation_and_revokes_report_read(
    database, actors
):
    job_id = await _personal_ingestion_job(database, actors, job_type="review")
    async with database() as db:
        attempt = await job_queue.claim(db, "worker-deactivation-race", job_id=job_id)
    assert attempt is not None
    attempt.factory = database
    started = asyncio.Event()

    async def deactivate():
        async with database() as db:
            started.set()
            await db.execute(update(User).where(User.id == attempt.user_id).values(is_active=False))
            await db.commit()

    async with database() as worker_db:
        job = await job_authorization.authorize_attempt(worker_db, attempt)
        job_queue.complete(job, attempt)
        revoke = asyncio.create_task(deactivate())
        await started.wait()
        await asyncio.sleep(0.05)
        assert not revoke.done()
        await worker_db.commit()
    await revoke
    async with database() as db:
        saved = await db.get(Review, job_id)
        assert saved.status == "complete"
        with pytest.raises(HTTPException):
            await job_authorization.authorize_report_content(db, job_id, attempt.user_id)


async def test_workspace_metadata_is_allowlisted_and_report_permission_is_separate(
    database, actors
):
    ids = await _workspace_job(database, actors, status="complete")
    async with database() as db:
        owner_access = await job_authorization.authorize_workspace_job(
            db, ids["job"], ids["owner"], JobPermission.METADATA_READ
        )
        assert owner_access.role.value == "owner"
        admin_access = await job_authorization.authorize_workspace_job(
            db, ids["job"], ids["administrator"], JobPermission.METADATA_READ
        )
        assert admin_access.role.value == "administrator"
        metadata = await job_authorization.workspace_job_metadata(db, ids["job"], ids["submitter"])
        assert metadata["id"] == ids["job"]
        assert metadata["submitted_by_user_id"] == ids["submitter"]
        assert "analysis_result" not in metadata
        assert "sections" not in metadata
        assert "error_message" not in metadata
        report_access = await job_authorization.authorize_workspace_job(
            db, ids["job"], ids["submitter"], JobPermission.REPORT_READ
        )
        assert report_access.permission is JobPermission.REPORT_READ
        with pytest.raises(HTTPException):
            await job_authorization.authorize_workspace_job(
                db, ids["job"], ids["maintainer"], JobPermission.METADATA_READ
            )
        with pytest.raises(HTTPException):
            await job_authorization.authorize_workspace_job(
                db, ids["job"], ids["administrator"], JobPermission.MANAGE
            )
    async with database() as db:
        with pytest.raises(HTTPException):
            await job_authorization.authorize_personal_job(
                db, ids["job"], ids["submitter"], JobPermission.REPORT_READ
            )


async def test_workspace_report_read_rejects_nonterminal_report(database, actors):
    ids = await _workspace_job(database, actors, status="pending")
    async with database() as db:
        with pytest.raises(HTTPException):
            await job_authorization.authorize_workspace_job(
                db, ids["job"], ids["submitter"], JobPermission.REPORT_READ
            )


async def test_unknown_job_permissions_and_scopes_fail_closed(database, actors):
    async with database() as db:
        with pytest.raises(HTTPException):
            await job_authorization.authorize_personal_job(
                db, actors["reviews"][0].id, actors["users"][0].id, "workspace.admin"
            )
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(
                    Review(
                        id=str(uuid4()),
                        profile_id=actors["profiles"][0].id,
                        job_type="review",
                        status="failed",
                        scope_kind="unrecognized",
                        submitted_by_user_id=actors["users"][0].id,
                        personal_owner_user_id=actors["users"][0].id,
                    )
                )
                await db.flush()
        await db.rollback()


async def test_workspace_job_requires_current_publication_membership_and_exact_pin(
    database, actors
):
    ids = await _workspace_job(database, actors, status="complete")
    async with database() as db:
        await workspace_publication.revoke_publication(
            db, ids["owner"], ids["workspace"], ids["publication"]
        )
        await db.commit()
    async with database() as db:
        with pytest.raises(HTTPException):
            await job_authorization.authorize_workspace_job(
                db, ids["job"], ids["submitter"], JobPermission.REPORT_READ
            )


async def test_disabled_workspace_jobs_are_terminally_rejected_before_worker_execution(
    database, actors
):
    ids = await _workspace_job(database, actors, status="pending")
    async with database() as db:
        attempt = await job_queue.claim(db, "disabled-workspace-worker")
        assert attempt is None
    async with database() as db:
        job = await db.get(Review, ids["job"])
        assert job.status == "failed"
        assert job.error_category == "authorization"
        assert job.retry_at is None
        assert job.attempt_count == 0


async def test_workspace_scope_rejects_unpinned_revision(database, actors):
    ids = await _workspace_job(database, actors, status="pending")
    async with database() as db:
        job = await db.get(Review, ids["job"])
        job.revision_id = str(uuid4())
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()


async def test_workspace_visibility_limits_non_admins_to_their_own_jobs(database, actors):
    viewer_job = await _workspace_job(database, actors, status="complete")
    maintainer_job = await _workspace_job(
        database, actors, status="complete", submitter_role="maintainer"
    )
    async with database() as db:
        for job in (viewer_job, maintainer_job):
            await job_authorization.authorize_workspace_job(
                db, job["job"], viewer_job["owner"], JobPermission.METADATA_READ
            )
            await job_authorization.authorize_workspace_job(
                db, job["job"], viewer_job["administrator"], JobPermission.METADATA_READ
            )
        await job_authorization.authorize_workspace_job(
            db, viewer_job["job"], viewer_job["submitter"], JobPermission.METADATA_READ
        )
        await job_authorization.authorize_workspace_job(
            db, maintainer_job["job"], maintainer_job["submitter"], JobPermission.METADATA_READ
        )
        with pytest.raises(HTTPException):
            await job_authorization.authorize_workspace_job(
                db, viewer_job["job"], maintainer_job["submitter"], JobPermission.METADATA_READ
            )
        with pytest.raises(HTTPException):
            await job_authorization.authorize_workspace_job(
                db, maintainer_job["job"], viewer_job["submitter"], JobPermission.METADATA_READ
            )
        with pytest.raises(HTTPException):
            await job_authorization.authorize_workspace_job(
                db, viewer_job["job"], viewer_job["administrator"], JobPermission.MANAGE
            )


@pytest.mark.parametrize(
    "mutation",
    [
        "pending_membership",
        "suspended_membership",
        "removed_membership",
        "inactive_submitter",
        "suspended_workspace",
        "inactive_resource_owner",
        "administrator_role_downgrade",
    ],
)
async def test_workspace_job_authorization_rechecks_revocation_state(database, actors, mutation):
    ids = await _workspace_job(database, actors, status="complete")
    async with database() as db:
        if mutation.endswith("_membership"):
            value = mutation.removesuffix("_membership")
            await db.execute(
                update(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id == ids["workspace"],
                    WorkspaceMembership.user_id == ids["submitter"],
                )
                .values(
                    status=value,
                    removed_at=datetime.now(UTC) if value == "removed" else None,
                )
            )
        elif mutation == "inactive_submitter":
            await db.execute(
                update(User).where(User.id == ids["submitter"]).values(is_active=False)
            )
        elif mutation == "suspended_workspace":
            await db.execute(
                update(Workspace).where(Workspace.id == ids["workspace"]).values(status="suspended")
            )
        elif mutation == "inactive_resource_owner":
            await db.execute(update(User).where(User.id == ids["owner"]).values(is_active=False))
        elif mutation == "administrator_role_downgrade":
            await db.execute(
                update(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id == ids["workspace"],
                    WorkspaceMembership.user_id == ids["administrator"],
                )
                .values(role="viewer")
            )
        await db.commit()
    principal = (
        ids["administrator"] if mutation == "administrator_role_downgrade" else ids["submitter"]
    )
    async with database() as db:
        with pytest.raises(HTTPException):
            await job_authorization.authorize_workspace_job(
                db, ids["job"], principal, JobPermission.METADATA_READ
            )


async def test_cross_workspace_principal_cannot_read_workspace_job(database, actors):
    ids = await _workspace_job(database, actors, status="complete")
    outsider = User(
        email=f"outsider-{uuid4().hex}@fixture.invalid",
        hashed_password="fixture-only",
        is_active=True,
    )
    async with database() as db:
        db.add(outsider)
        await db.commit()
    async with database() as db:
        with pytest.raises(HTTPException):
            await job_authorization.authorize_workspace_job(
                db, ids["job"], outsider.id, JobPermission.METADATA_READ
            )


async def test_workspace_scope_rejects_cross_repository_and_unpinned_revision(database, actors):
    ids = await _workspace_job(database, actors, status="complete")
    async with database() as db:
        other_revision = RepositoryRevision(
            profile_id=actors["profiles"][0].id,
            repository_id=ids["repository"],
            commit_sha="b" * 40,
        )
        other_repository = Repository(
            profile_id=actors["profiles"][0].id,
            provider="github",
            full_name=f"fixture/other-{uuid4().hex}",
        )
        db.add(other_repository)
        await db.flush()
        cross_repository_revision = RepositoryRevision(
            profile_id=actors["profiles"][0].id,
            repository_id=other_repository.id,
            commit_sha="c" * 40,
        )
        db.add_all([other_revision, cross_repository_revision])
        await db.flush()
        invalid = [
            (ids["repository"], other_revision.id),
            (other_repository.id, cross_repository_revision.id),
        ]
        for repository_id, revision_id in invalid:
            with pytest.raises(IntegrityError):
                async with db.begin_nested():
                    db.add(
                        Review(
                            id=str(uuid4()),
                            profile_id=actors["profiles"][0].id,
                            revision_id=revision_id,
                            job_type="review",
                            report_kind="evidence",
                            status="pending",
                            requested_repository="fixture/unpinned",
                            analysis_result={"summary": "fixture"},
                            scope_kind="workspace",
                            submitted_by_user_id=ids["submitter"],
                            personal_owner_user_id=None,
                            workspace_id=ids["workspace"],
                            publication_id=ids["publication"],
                            scope_repository_id=repository_id,
                        )
                    )
                    await db.flush()
        await db.rollback()


async def test_workspace_job_data_blocks_downgrade_and_preserves_history(database, actors):
    ids = await _workspace_job(database, actors, status="pending")
    from alembic.config import Config
    from sqlalchemy import text

    from alembic import command

    async with database.kw["bind"].begin() as connection:

        def downgrade(conn):
            config = Config("alembic.ini")
            config.attributes["connection"] = conn
            command.downgrade(config, "018")

        with pytest.raises(RuntimeError, match="workspace-scoped jobs exist"):
            await connection.run_sync(downgrade)
    async with database() as db:
        assert await db.get(Review, ids["job"]) is not None
        assert await db.scalar(text("SELECT version_num FROM alembic_version")) == "019"
