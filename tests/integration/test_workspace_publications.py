"""PostgreSQL integrity tests for the Phase 3.4B publication schema."""

import asyncio
import os
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from core.models import (
    Repository,
    RepositoryRevision,
    WorkspaceRepositoryPublication,
    WorkspaceRepositoryRevisionPin,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.environ.get("REPOLENS_TEST_DATABASE_URL"),
        reason="Set a dedicated PostgreSQL verification URL",
    ),
]


async def add_repository(db, profile, name):
    repository = Repository(
        profile_id=profile.id,
        provider="github",
        full_name=f"fixture/{name}",
    )
    db.add(repository)
    await db.flush()
    revision = RepositoryRevision(
        profile_id=profile.id,
        repository_id=repository.id,
        commit_sha=("a" if name == "alice" else "b") * 40,
    )
    db.add(revision)
    await db.flush()
    return repository, revision


def publication(workspace, user, repository, profile, **overrides):
    values = {
        "workspace_id": workspace.id,
        "repository_id": repository.id,
        "profile_id": profile.id,
        "resource_owner_id": user.id,
        "published_by_user_id": user.id,
        "status": "pending",
        "consented_at": datetime.now(UTC),
    }
    values.update(overrides)
    return WorkspaceRepositoryPublication(**values)


def pin(publication_row, revision, **overrides):
    values = {
        "publication_id": publication_row.id,
        "workspace_id": publication_row.workspace_id,
        "repository_id": publication_row.repository_id,
        "profile_id": publication_row.profile_id,
        "revision_id": revision.id,
    }
    values.update(overrides)
    return WorkspaceRepositoryRevisionPin(**values)


@pytest.mark.parametrize("status", ["pending", "active", "revoked"])
async def test_publication_and_revision_pin_integrity(database, actors, status):
    async with database() as db:
        user, profile, workspace = actors["users"][0], actors["profiles"][0], None
        from core.models import Workspace

        workspace = await db.scalar(select(Workspace).where(Workspace.created_by == user.id))
        repository, revision = await add_repository(db, profile, "alice")
        values = {}
        if status == "active":
            values = {
                "status": "active",
                "approved_by_user_id": user.id,
                "approved_at": datetime.now(UTC),
            }
        elif status == "revoked":
            values = {
                "status": "revoked",
                "revoked_by_user_id": user.id,
                "revoked_at": datetime.now(UTC),
            }
        row = publication(workspace, user, repository, profile, **values)
        db.add(row)
        await db.flush()
        if status != "revoked":
            db.add(pin(row, revision))
            await db.commit()
            assert (
                await db.scalar(select(func.count()).select_from(WorkspaceRepositoryRevisionPin))
                == 1
            )
        else:
            await db.commit()
            assert (
                await db.scalar(select(func.count()).select_from(WorkspaceRepositoryRevisionPin))
                == 0
            )


@pytest.mark.parametrize("mismatch", ["revision_repository", "profile", "workspace"])
async def test_pin_rejects_cross_scope_substitution(database, actors, mismatch):
    from core.models import Workspace

    async with database() as db:
        alice, bob = actors["users"]
        alice_profile, bob_profile = actors["profiles"]
        alice_workspace = await db.scalar(select(Workspace).where(Workspace.created_by == alice.id))
        bob_workspace = await db.scalar(select(Workspace).where(Workspace.created_by == bob.id))
        alice_repo, alice_revision = await add_repository(db, alice_profile, "alice")
        _, bob_revision = await add_repository(db, bob_profile, "bob")
        pub = publication(alice_workspace, alice, alice_repo, alice_profile)
        db.add(pub)
        await db.flush()
        if mismatch == "revision_repository":
            candidate = pin(pub, bob_revision)
        elif mismatch == "profile":
            candidate = pin(pub, alice_revision, profile_id=bob_profile.id)
        else:
            candidate = pin(pub, alice_revision, workspace_id=bob_workspace.id)
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(candidate)
                await db.flush()
        await db.rollback()


@pytest.mark.parametrize(
    "overrides",
    [
        {"resource_owner_id": "other", "published_by_user_id": "other"},
        {"published_by_user_id": "other"},
        {"status": "active", "approved_by_user_id": None},
        {"status": "pending", "approved_by_user_id": "other", "approved_at": None},
        {"status": "revoked", "revoked_by_user_id": None, "revoked_at": None},
        {"status": "unknown"},
    ],
)
async def test_publication_rejects_invalid_owner_or_lifecycle(database, actors, overrides):
    from core.models import Workspace

    async with database() as db:
        user, profile = actors["users"][0], actors["profiles"][0]
        other_user = actors["users"][1]
        workspace = await db.scalar(select(Workspace).where(Workspace.created_by == user.id))
        repository, _ = await add_repository(db, profile, "alice")
        checked_overrides = {
            key: other_user.id if value == "other" else value for key, value in overrides.items()
        }
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(publication(workspace, user, repository, profile, **checked_overrides))
                await db.flush()
        await db.rollback()


async def test_only_one_pending_or_active_publication_per_workspace_repository(database, actors):
    from core.models import Workspace

    async with database() as db:
        user, profile = actors["users"][0], actors["profiles"][0]
        workspace = await db.scalar(select(Workspace).where(Workspace.created_by == user.id))
        repository, _ = await add_repository(db, profile, "alice")
        db.add(publication(workspace, user, repository, profile))
        await db.commit()
        conflicting = publication(
            workspace,
            user,
            repository,
            profile,
            status="active",
            approved_by_user_id=user.id,
            approved_at=datetime.now(UTC),
        )
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(conflicting)
                await db.flush()
        await db.rollback()


async def test_conflicting_concurrent_publications_are_serialized(database, actors):
    from core.models import Workspace

    async with database() as db:
        user, profile = actors["users"][0], actors["profiles"][0]
        workspace = await db.scalar(select(Workspace).where(Workspace.created_by == user.id))
        repository, _ = await add_repository(db, profile, "alice")
        await db.commit()
    sessionmaker = database

    async def create_one():
        async with sessionmaker() as db:
            row = publication(workspace, user, repository, profile)
            db.add(row)
            try:
                await db.commit()
                return "created"
            except IntegrityError:
                await db.rollback()
                return "conflict"

    outcomes = await asyncio.gather(create_one(), create_one())
    assert sorted(outcomes) == ["conflict", "created"]


async def test_pins_are_immutable_and_cannot_be_added_after_revocation(database, actors):
    from core.models import Workspace

    async with database() as db:
        user, profile = actors["users"][0], actors["profiles"][0]
        workspace = await db.scalar(select(Workspace).where(Workspace.created_by == user.id))
        repository, revision = await add_repository(db, profile, "alice")
        second_revision = RepositoryRevision(
            profile_id=profile.id,
            repository_id=repository.id,
            commit_sha="c" * 40,
        )
        db.add(second_revision)
        row = publication(workspace, user, repository, profile)
        db.add(row)
        await db.flush()
        db.add(pin(row, revision))
        await db.commit()

        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await db.execute(
                    text("UPDATE workspace_repository_revision_pins SET profile_id=:profile"),
                    {"profile": profile.id},
                )
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await db.execute(text("DELETE FROM workspace_repository_revision_pins"))

        row.status = "revoked"
        row.revoked_by_user_id = user.id
        row.revoked_at = datetime.now(UTC)
        await db.commit()
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                db.add(pin(row, second_revision))
                await db.flush()
        await db.rollback()


async def test_pin_foreign_keys_restrict_revision_and_publication_deletion(database, actors):
    from core.models import Workspace

    async with database() as db:
        user, profile = actors["users"][0], actors["profiles"][0]
        workspace = await db.scalar(select(Workspace).where(Workspace.created_by == user.id))
        repository, revision = await add_repository(db, profile, "alice")
        row = publication(workspace, user, repository, profile)
        db.add(row)
        await db.flush()
        db.add(pin(row, revision))
        await db.commit()
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await db.delete(revision)
                await db.flush()
        await db.rollback()
        with pytest.raises(IntegrityError):
            async with db.begin_nested():
                await db.delete(row)
                await db.flush()
        await db.rollback()
