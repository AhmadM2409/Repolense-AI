"""PostgreSQL isolation tests for internal publication-scoped retrieval."""

import asyncio
import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from core.models import RepositoryRevision, User, Workspace, WorkspaceMembership
from core.security import create_access_token
from core.services import keyword_retrieval, workspace_publication
from core.services import workspace_retrieval as retrieval
from core.services.resource_authorization import ResourcePermission
from tests.analysis_fixtures import verified_ingestion

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.environ.get("REPOLENS_TEST_DATABASE_URL"),
        reason="Set a dedicated PostgreSQL verification URL",
    ),
]


def _headers(user_id):
    return {"Authorization": f"Bearer {create_access_token({'sub': user_id})}"}


def _context(principal_id, workspace_id, publication, revision_ids=None, overrides=None):
    overrides = overrides or {}
    return retrieval.WorkspacePublicationRetrievalContext(
        principal_id=overrides.get("principal_id", principal_id),
        workspace_id=overrides.get("workspace_id", workspace_id),
        publication_id=overrides.get("publication_id", publication.id),
        repository_id=overrides.get("repository_id", publication.repository_id),
        revision_ids=tuple(revision_ids or publication.revision_ids),
        permission=overrides.get("permission", ResourcePermission.RETRIEVAL),
    )


async def _workspace(database, owner_id):
    async with database() as db:
        return await db.scalar(select(Workspace.id).where(Workspace.created_by == owner_id))


async def _add_viewer(database, actors, workspace_id):
    member_id = str(uuid4())
    async with database() as db:
        db.add(
            User(
                id=member_id,
                email=f"viewer-{member_id}@example.com",
                hashed_password=actors["users"][0].hashed_password,
                is_active=True,
            )
        )
        db.add(
            WorkspaceMembership(
                workspace_id=workspace_id,
                user_id=member_id,
                role="viewer",
                status="active",
            )
        )
        await db.commit()
    return member_id


async def _publish(
    database,
    actors,
    profile_index=0,
    files=None,
    additional_revision_files=(),
    pin_count=None,
):
    user = actors["users"][profile_index]
    workspace_owner = actors["users"][1]
    workspace_id = await _workspace(database, workspace_owner.id)
    async with database() as db:
        job = await verified_ingestion(
            db,
            actors["profiles"][profile_index].id,
            user.id,
            files or {"src/needle.py": b"def needle_handler():\n    return 'published'\n"},
        )
        repository_id = str(job.ingestion_result["repository_id"])
        revision_ids = [str(job.revision_id)]
        for revision_files in additional_revision_files:
            revision_job = await verified_ingestion(
                db,
                actors["profiles"][profile_index].id,
                user.id,
                revision_files,
            )
            revision_ids.append(str(revision_job.revision_id))
        pinned_revision_ids = revision_ids if pin_count is None else revision_ids[:pin_count]
        member = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user.id,
            )
        )
        if member is None:
            db.add(
                WorkspaceMembership(
                    workspace_id=workspace_id,
                    user_id=user.id,
                    role="viewer",
                    status="active",
                )
            )
            await db.flush()
        publication = await workspace_publication.request_publication(
            db,
            user.id,
            workspace_id,
            repository_id,
            pinned_revision_ids,
        )
        await db.commit()
    async with database() as db:
        await workspace_publication.approve_publication(
            db, workspace_owner.id, workspace_id, publication.id
        )
        await db.commit()
    publication.revision_ids = pinned_revision_ids
    return job, workspace_id, publication


async def test_keyword_scope_uses_only_exact_pinned_revisions(database, actors):
    pinned_files = [
        {"src/needle.py": b"def needle_handler():\n    return 'pinned-one'\n"},
        {"src/needle.py": b"def needle_handler():\n    return 'pinned-two'\n"},
        {"src/needle.py": b"def needle_handler():\n    return 'unpinned'\n"},
    ]
    job, workspace_id, publication = await _publish(
        database,
        actors,
        files=pinned_files[0],
        additional_revision_files=pinned_files[1:],
        pin_count=2,
    )
    pinned = {str(value) for value in publication.revision_ids}
    async with database() as db:
        unpinned = await db.scalar(
            select(RepositoryRevision.id)
            .where(
                RepositoryRevision.repository_id == publication.repository_id,
                RepositoryRevision.id.not_in(publication.revision_ids),
            )
            .limit(1)
        )
    assert unpinned is not None
    context = _context(actors["users"][0].id, workspace_id, publication)
    async with database() as db:
        result = await retrieval.search(db, context, {"query": "needle", "top_k": 20})
    assert {str(value) for value in result.revision_ids} == pinned
    assert {str(match.evidence.revision_id) for match in result.matches} == pinned
    assert all("unpinned" not in match.evidence.quote for match in result.matches)

    unpinned_context = _context(
        actors["users"][0].id,
        workspace_id,
        publication,
        revision_ids=tuple([*publication.revision_ids, unpinned]),
    )
    async with database() as db:
        with pytest.raises(HTTPException):
            await retrieval.search(db, unpinned_context, {"query": "needle"})
    assert str(publication.revision_ids[0]) in pinned


async def test_keyword_scope_revision_citation_and_legacy_owner_routes(database, actors, client):
    job, workspace_id, publication = await _publish(database, actors)
    principal_id = actors["users"][0].id
    context = _context(principal_id, workspace_id, publication)
    async with database() as db:
        result = await retrieval.search(db, context, {"query": "needle"})
        assert len(result.matches) == 1
        evidence = result.matches[0].evidence
        assert str(evidence.workspace_id) == str(workspace_id)
        assert str(evidence.publication_id) == str(publication.id)
        assert str(evidence.repository_id) == str(job.ingestion_result["repository_id"])
        assert str(evidence.revision_id) == str(job.revision_id)
        assert evidence.path == "src/needle.py"
        resolved = await retrieval.resolve_evidence(db, context, evidence)
        assert resolved == evidence

    other_workspace_id = await _workspace(database, actors["users"][0].id)
    denied_scopes = [
        _context(
            principal_id,
            workspace_id,
            publication,
            overrides={"workspace_id": other_workspace_id},
        ),
        _context(
            principal_id,
            workspace_id,
            publication,
            overrides={"repository_id": actors["reviews"][1].profile_id},
        ),
        _context(principal_id, workspace_id, publication, [str(uuid4())]),
        _context(
            principal_id,
            workspace_id,
            publication,
            overrides={"permission": "mcp.read"},
        ),
    ]
    for denied in denied_scopes:
        async with database() as db:
            with pytest.raises(HTTPException):
                await retrieval.search(db, denied, {"query": "needle"})

    forged = evidence.model_copy(update={"workspace_id": uuid4()})
    async with database() as db:
        with pytest.raises(HTTPException):
            await retrieval.resolve_evidence(db, context, forged)

    personal_request = keyword_retrieval.KeywordSearchRequest(query="needle")
    # Workspace membership does not replace the existing per-profile owner check.
    async with database() as db:
        personal_result = await retrieval.search(
            db,
            retrieval.PersonalRetrievalContext(
                actors["users"][0].id,
                job.ingestion_result["repository_id"],
                job.revision_id,
            ),
            personal_request,
        )
        assert len(personal_result.matches) == 1
    async with database() as db:
        with pytest.raises(HTTPException):
            await keyword_retrieval.search(
                db,
                actors["users"][1].id,
                job.ingestion_result["repository_id"],
                job.revision_id,
                personal_request,
            )
    response = await client.post(
        f"/repositories/{job.ingestion_result['repository_id']}/revisions/{job.revision_id}/search",
        headers=_headers(actors["users"][1].id),
        json={"query": "needle"},
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "state", ["revoked", "removed_member", "inactive_requester", "inactive_owner", "suspended"]
)
async def test_keyword_scope_rechecks_revocation_and_current_membership(database, actors, state):
    job, workspace_id, publication = await _publish(database, actors)
    principal_id = actors["users"][1].id
    context = _context(principal_id, workspace_id, publication)
    async with database() as db:
        if state == "revoked":
            await workspace_publication.revoke_publication(
                db, principal_id, workspace_id, publication.id
            )
        elif state == "removed_member":
            member = await db.scalar(
                select(WorkspaceMembership).where(
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.user_id == actors["users"][0].id,
                )
            )
            member.status = "removed"
            member.removed_at = datetime.now(UTC)
        elif state == "inactive_requester":
            await db.execute(update(User).where(User.id == principal_id).values(is_active=False))
        elif state == "inactive_owner":
            await db.execute(
                update(User).where(User.id == actors["users"][0].id).values(is_active=False)
            )
        else:
            await db.execute(
                update(Workspace).where(Workspace.id == workspace_id).values(status="suspended")
            )
        await db.commit()
    async with database() as db:
        with pytest.raises(HTTPException):
            await retrieval.search(db, context, {"query": "needle"})


@pytest.mark.parametrize("change", ["publication", "membership", "workspace", "resource_owner"])
async def test_authorization_change_during_keyword_ranking_discards_results(
    database, actors, monkeypatch, change
):
    _, workspace_id, publication = await _publish(database, actors)
    principal_id = await _add_viewer(database, actors, workspace_id)
    context = _context(principal_id, workspace_id, publication)
    entered = asyncio.Event()
    resume = asyncio.Event()
    original = keyword_retrieval.rank_snapshot

    async def paused(*args):
        entered.set()
        await asyncio.wait_for(resume.wait(), timeout=5)
        return await original(*args)

    monkeypatch.setattr(keyword_retrieval, "rank_snapshot", paused)

    async def read():
        async with database() as db:
            return await retrieval.search(db, context, {"query": "needle"})

    task = asyncio.create_task(read())
    await asyncio.wait_for(entered.wait(), timeout=5)
    async with database() as db:
        if change == "publication":
            await workspace_publication.revoke_publication(
                db, actors["users"][0].id, workspace_id, publication.id
            )
        elif change == "membership":
            await db.execute(
                update(WorkspaceMembership)
                .where(
                    WorkspaceMembership.workspace_id == workspace_id,
                    WorkspaceMembership.user_id == principal_id,
                )
                .values(status="removed", removed_at=datetime.now(UTC))
            )
        elif change == "workspace":
            await db.execute(
                update(Workspace).where(Workspace.id == workspace_id).values(status="suspended")
            )
        elif change == "resource_owner":
            await db.execute(
                update(User).where(User.id == actors["users"][0].id).values(is_active=False)
            )
        await db.commit()
    resume.set()
    with pytest.raises(HTTPException):
        await asyncio.wait_for(task, timeout=10)


async def test_repeated_query_and_citation_fail_after_membership_removal(database, actors):
    _, workspace_id, publication = await _publish(database, actors)
    principal_id = await _add_viewer(database, actors, workspace_id)
    context = _context(principal_id, workspace_id, publication)
    async with database() as db:
        initial = await retrieval.search(db, context, {"query": "needle"})
        evidence = initial.matches[0].evidence
    async with database() as db:
        await db.execute(
            update(WorkspaceMembership)
            .where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == principal_id,
            )
            .values(status="removed", removed_at=datetime.now(UTC))
        )
        await db.commit()
    async with database() as db:
        with pytest.raises(HTTPException):
            await retrieval.search(db, context, {"query": "needle"})
    async with database() as db:
        with pytest.raises(HTTPException):
            await retrieval.resolve_evidence(db, context, evidence)


async def test_semantic_and_hybrid_candidates_are_revision_scoped(database, actors, monkeypatch):
    from core.services import retrieval_indexing
    from tests.embedding_fixtures import submitted
    from workers.run import tick

    calls = []

    class FixedProvider:
        def __init__(self, config):
            self.config = config

        def _vector(self, _text):
            values = [0.0] * self.config.dimensions
            values[0] = 1.0
            return values

        async def embed_documents(self, texts, reserve):
            await reserve()
            return [self._vector(text) for text in texts]

        async def embed_query(self, query, reserve):
            calls.append(query)
            await reserve()
            return self._vector(query)

    monkeypatch.setattr(retrieval_indexing, "make_provider", FixedProvider)
    index_id, job = await submitted(
        database,
        actors,
        0,
        {"src/needle.py": b"def needle_handler():\n    return 'authorized'\n"},
    )
    assert await tick(database, "semantic-index")
    _second_index, second_job = await submitted(
        database,
        actors,
        0,
        {"src/needle.py": b"def needle_handler():\n    return 'authorized-second'\n"},
    )
    assert await tick(database, "semantic-index")
    # This second, ready index has identical vectors but is not in the publication.
    _foreign_index, foreign_job = await submitted(
        database,
        actors,
        1,
        {"src/needle.py": b"def needle_handler():\n    return 'foreign'\n"},
    )
    assert await tick(database, "semantic-index")
    _, workspace_id, publication = await _publish_existing_job(
        database, actors, job, 0, additional_jobs=(second_job,)
    )
    context = _context(actors["users"][0].id, workspace_id, publication)
    for mode in ("semantic", "hybrid"):
        async with database() as db:
            result = await retrieval.search(db, context, {"query": "needle", "mode": mode})
        assert result.matches
        assert all(
            str(match.evidence.repository_id) == str(publication.repository_id)
            for match in result.matches
        )
        assert {str(match.evidence.revision_id) for match in result.matches} == {
            str(job.revision_id),
            str(second_job.revision_id),
        }
        assert all(
            str(match.evidence.revision_id) != str(foreign_job.revision_id)
            for match in result.matches
        )
    async with database() as db:
        partial = await retrieval.search(
            db,
            context,
            {"query": "nolexicalmatch-9c81f", "mode": "hybrid"},
        )
    assert partial.matches
    assert all(match.retrieval_source == "semantic" for match in partial.matches)
    assert len(calls) == 3
    assert index_id


async def _publish_existing_job(database, actors, job, profile_index, additional_jobs=()):
    user = actors["users"][profile_index]
    workspace_owner = actors["users"][1]
    workspace_id = await _workspace(database, workspace_owner.id)
    async with database() as db:
        member = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == user.id,
            )
        )
        if member is None:
            db.add(
                WorkspaceMembership(
                    workspace_id=workspace_id,
                    user_id=user.id,
                    role="viewer",
                    status="active",
                )
            )
            await db.flush()
        publication = await workspace_publication.request_publication(
            db,
            user.id,
            workspace_id,
            job.ingestion_result["repository_id"],
            [job.revision_id, *(item.revision_id for item in additional_jobs)],
        )
        await db.commit()
    async with database() as db:
        await workspace_publication.approve_publication(
            db, workspace_owner.id, workspace_id, publication.id
        )
        await db.commit()
    publication.revision_ids = [job.revision_id, *(item.revision_id for item in additional_jobs)]
    return job, workspace_id, publication
