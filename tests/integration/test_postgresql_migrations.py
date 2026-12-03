"""Live PostgreSQL migration gates. Opt in with a dedicated verification database."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import MetaData, inspect, null, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from core.models import Base
from tests.auth_fixtures import isolated_engine

pytestmark = [
    pytest.mark.integration,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not os.environ.get("REPOLENS_TEST_DATABASE_URL"),
        reason="Set a dedicated PostgreSQL verification URL",
    ),
]


def migration_config(connection):
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    return config


@pytest.mark.parametrize("existing", [False, True])
async def test_live_postgresql_clean_and_existing_upgrade(existing):
    async with isolated_engine() as engine, engine.begin() as connection:

        def exercise(conn):
            config = migration_config(conn)
            command.upgrade(config, "002" if existing else "head")
            if existing:
                metadata = MetaData()
                metadata.reflect(conn)
                now = datetime.now(UTC)
                uid, pid, rid, sid = [uuid4() for _ in range(4)]
                conn.execute(
                    metadata.tables["users"]
                    .insert()
                    .values(
                        id=uid,
                        email="fixture@example.com",
                        hashed_password="fixture-only",
                        created_at=now,
                        updated_at=now,
                        is_active=True,
                    )
                )
                conn.execute(
                    metadata.tables["profiles"]
                    .insert()
                    .values(
                        id=pid,
                        user_id=uid,
                        resume_filename="resume.md",
                        resume_text="Real fixture text",
                        created_at=now,
                        updated_at=now,
                    )
                )
                conn.execute(
                    metadata.tables["reviews"]
                    .insert()
                    .values(
                        id=rid,
                        profile_id=pid,
                        status="complete",
                        sections=[],
                        overall_score=0.5,
                        created_at=now,
                        updated_at=now,
                    )
                )
                conn.execute(
                    metadata.tables["ingested_sources"]
                    .insert()
                    .values(
                        id=sid,
                        profile_id=pid,
                        source_type="resume",
                        filename="resume.md",
                        chunk_count=0,
                        ingested_at=now,
                    )
                )
                command.upgrade(config, "head")
                assert conn.scalar(text("SELECT resume_text FROM profiles")) == "Real fixture text"
                assert conn.scalar(text("SELECT sections FROM reviews")) == []
                assert conn.scalar(text("SELECT report_kind FROM reviews")) == "legacy_unverified"
                assert conn.scalar(text("SELECT count(*) FROM ingested_sources")) == 1
                assert conn.scalar(text("SELECT count(*) FROM findings")) == 0
                scope = conn.execute(
                    text(
                        "SELECT scope_kind, submitted_by_user_id, personal_owner_user_id, "
                        "workspace_id, publication_id, scope_repository_id, status "
                        "FROM reviews WHERE id=:id"
                    ),
                    {"id": rid},
                ).one()
                assert scope.scope_kind == "personal"
                assert str(scope.submitted_by_user_id) == str(uid)
                assert str(scope.personal_owner_user_id) == str(uid)
                assert scope.workspace_id is None and scope.publication_id is None
                assert scope.scope_repository_id is None and scope.status == "complete"
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "019"
            assert conn.scalar(text("SELECT count(*) FROM workspace_repository_publications")) == 0
            assert conn.scalar(text("SELECT count(*) FROM workspace_repository_revision_pins")) == 0
            diffs = compare_metadata(
                MigrationContext.configure(
                    conn, opts={"compare_type": True, "compare_server_default": True}
                ),
                Base.metadata,
            )
            assert diffs == []
            for table in Base.metadata.sorted_tables:
                expected = {
                    item.name
                    for item in table.constraints
                    if item.__class__.__name__ == "CheckConstraint"
                }
                actual = {item["name"] for item in inspect(conn).get_check_constraints(table.name)}
                assert expected == actual
            command.check(config)
            command.upgrade(config, "head")
            if existing:
                with (
                    pytest.raises(RuntimeError, match="safe downgrade cannot be proven"),
                    conn.begin_nested(),
                ):
                    command.downgrade(config, "002")
                assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "019"
                assert conn.scalar(text("SELECT resume_text FROM profiles")) == "Real fixture text"
                assert conn.scalar(text("SELECT sections FROM reviews")) == []
            else:
                command.downgrade(config, "002")
                assert "evidence_spans" not in inspect(conn).get_table_names()
            command.upgrade(config, "head")
            assert (
                compare_metadata(
                    MigrationContext.configure(
                        conn, opts={"compare_type": True, "compare_server_default": True}
                    ),
                    Base.metadata,
                )
                == []
            )

        await connection.run_sync(exercise)


async def test_live_postgresql_startup_gate(monkeypatch):
    from core import database

    async with isolated_engine() as engine:
        monkeypatch.setattr(database, "engine", engine)
        with pytest.raises(DBAPIError):
            await database.init_db()
        async with engine.begin() as conn:
            assert await conn.run_sync(lambda c: inspect(c).get_table_names()) == []
            await conn.run_sync(lambda c: command.upgrade(migration_config(c), "head"))
        await database.init_db()
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE alembic_version SET version_num='002'"))
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            await database.init_db()


async def test_live_postgresql_019_backfills_legacy_jobs_and_allows_safe_personal_downgrade():
    async with isolated_engine() as engine, engine.begin() as connection:

        def exercise(conn):
            cfg = migration_config(conn)
            command.upgrade(cfg, "018")
            metadata = MetaData()
            metadata.reflect(conn)
            stamp = datetime.now(UTC)
            user_id = uuid4()
            conn.execute(
                metadata.tables["users"]
                .insert()
                .values(
                    id=user_id,
                    email="job-scope-owner@example.invalid",
                    hashed_password="fixture-only",
                    created_at=stamp,
                    updated_at=stamp,
                    is_active=True,
                )
            )
            cases = [
                ("complete", "review", "evidence", True),
                ("pending", "review", "evidence", True),
                ("failed", "review", "evidence", False),
                ("cancelled", "github_ingestion", "legacy_unverified", True),
                ("failed", "investigation", "legacy_unverified", True),
            ]
            expected = {}
            for number, (status, job_type, report_kind, has_revision) in enumerate(cases):
                profile_id, repository_id, revision_id, job_id = [uuid4() for _ in range(4)]
                conn.execute(
                    metadata.tables["profiles"]
                    .insert()
                    .values(
                        id=profile_id,
                        user_id=user_id,
                        github_username=f"fixture{number}",
                        resume_filename="resume.md",
                        resume_text="fixture resume",
                        created_at=stamp,
                        updated_at=stamp,
                    )
                )
                conn.execute(
                    metadata.tables["repositories"]
                    .insert()
                    .values(
                        id=repository_id,
                        profile_id=profile_id,
                        provider="github",
                        full_name=f"fixture/job-scope-{number}",
                    )
                )
                if has_revision:
                    conn.execute(
                        metadata.tables["repository_revisions"]
                        .insert()
                        .values(
                            id=revision_id,
                            profile_id=profile_id,
                            repository_id=repository_id,
                            commit_sha=f"{number + 1:040x}",
                        )
                    )
                conn.execute(
                    metadata.tables["reviews"]
                    .insert()
                    .values(
                        id=job_id,
                        profile_id=profile_id,
                        revision_id=revision_id if has_revision else None,
                        status=status,
                        job_type=job_type,
                        report_kind=report_kind,
                        requested_repository=f"fixture/job-scope-{number}",
                        analysis_result=(
                            {"summary": "legacy deterministic result"}
                            if job_type == "review"
                            else None
                        ),
                        sections=null() if job_type != "review" else None,
                        overall_score=None,
                        created_at=stamp,
                        updated_at=stamp,
                    )
                )
                expected[str(job_id)] = {
                    "status": status,
                    "job_type": job_type,
                    "repository_id": str(repository_id) if has_revision else None,
                }
                if job_type == "investigation":
                    conn.execute(
                        metadata.tables["investigations"]
                        .insert()
                        .values(
                            id=job_id,
                            owner_id=user_id,
                            profile_id=profile_id,
                            repository_id=repository_id,
                            revision_id=revision_id,
                            request={"query": "legacy"},
                            state={"version": 1, "events": {}, "attempts": []},
                            snapshot_digest="a" * 64,
                            deadline_at=stamp + timedelta(minutes=5),
                            outcome="timeout",
                            final=None,
                            created_at=stamp,
                            updated_at=stamp,
                        )
                    )

            command.upgrade(cfg, "head")
            rows = conn.execute(
                text(
                    "SELECT id, scope_kind, submitted_by_user_id, personal_owner_user_id, "
                    "workspace_id, publication_id, scope_repository_id, status, job_type "
                    "FROM reviews ORDER BY id"
                )
            ).all()
            assert len(rows) == len(expected)
            for row in rows:
                prior = expected[str(row.id)]
                assert row.scope_kind == "personal"
                assert str(row.submitted_by_user_id) == str(user_id)
                assert str(row.personal_owner_user_id) == str(user_id)
                assert row.workspace_id is None and row.publication_id is None
                assert row.status == prior["status"] and row.job_type == prior["job_type"]
                assert (str(row.scope_repository_id) if row.scope_repository_id else None) == prior[
                    "repository_id"
                ]
            assert conn.scalar(text("SELECT count(*) FROM investigations")) == 1
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "019"

            command.downgrade(cfg, "018")
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "018"
            assert conn.scalar(text("SELECT count(*) FROM reviews")) == len(expected)
            assert conn.scalar(text("SELECT count(*) FROM investigations")) == 1
            command.upgrade(cfg, "head")
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "019"
            assert conn.scalar(text("SELECT count(*) FROM reviews")) == len(expected)

        await connection.run_sync(exercise)
