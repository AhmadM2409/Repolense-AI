"""Authoritative migration roundtrips on PostgreSQL, including historical 002 data.

007 is intentionally PostgreSQL/pgvector-only; these formerly SQLite head tests
now exercise the actual production engine without removing their assertions.
"""

import io
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import MetaData, inspect, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from core.models import Base
from tests.auth_fixtures import isolated_engine


def config(connection):
    cfg = Config("alembic.ini")
    cfg.attributes["connection"] = connection
    return cfg


@pytest.mark.asyncio
@pytest.mark.parametrize("existing", [False, True])
async def test_upgrade_retains_existing_data_and_matches_models(existing):
    async with isolated_engine() as engine, engine.begin() as connection:

        def exercise(conn):
            cfg = config(conn)
            command.upgrade(cfg, "002" if existing else "head")
            if existing:
                metadata = MetaData()
                metadata.reflect(conn)
                stamp = datetime.now(UTC)
                uid, pid, rid, sid = [uuid4() for _ in range(4)]
                conn.execute(
                    metadata.tables["users"]
                    .insert()
                    .values(
                        id=uid,
                        email="fixture@example.com",
                        hashed_password="not-a-real-hash",
                        created_at=stamp,
                        updated_at=stamp,
                        is_active=True,
                    )
                )
                conn.execute(
                    metadata.tables["profiles"]
                    .insert()
                    .values(
                        id=pid,
                        user_id=uid,
                        github_username="example",
                        resume_filename="resume.md",
                        resume_text="actual uploaded text",
                        created_at=stamp,
                        updated_at=stamp,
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
                        created_at=stamp,
                        updated_at=stamp,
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
                        ingested_at=stamp,
                    )
                )
                command.upgrade(cfg, "head")
                assert (
                    conn.scalar(text("SELECT resume_text FROM profiles")) == "actual uploaded text"
                )
                assert conn.scalar(text("SELECT report_kind FROM reviews")) == "legacy_unverified"
                assert conn.scalar(text("SELECT sections FROM reviews")) == []
                assert conn.scalar(text("SELECT count(*) FROM ingested_sources")) == 1
                assert conn.scalar(text("SELECT count(*) FROM findings")) == 0
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "018"
            assert conn.scalar(text("SELECT count(*) FROM workspace_repository_publications")) == 0
            assert conn.scalar(text("SELECT count(*) FROM workspace_repository_revision_pins")) == 0
            conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
            assert (
                compare_metadata(
                    MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata
                )
                == []
            )
            for table in Base.metadata.sorted_tables:
                actual = {c["name"] for c in inspect(conn).get_check_constraints(table.name)}
                expected = {
                    c.name for c in table.constraints if c.__class__.__name__ == "CheckConstraint"
                }
                assert actual == expected
            command.upgrade(cfg, "head")
            if existing:
                with (
                    pytest.raises(RuntimeError, match="safe downgrade cannot be proven"),
                    conn.begin_nested(),
                ):
                    command.downgrade(cfg, "002")
                assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "018"
                assert (
                    conn.scalar(text("SELECT resume_text FROM profiles")) == "actual uploaded text"
                )
            else:
                command.downgrade(cfg, "002")
                assert "repositories" not in inspect(conn).get_table_names()
            command.upgrade(cfg, "head")
            assert (
                compare_metadata(
                    MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata
                )
                == []
            )

        await connection.run_sync(exercise)


@pytest.mark.asyncio
async def test_017_preserves_historical_user_audit_identity():
    async with isolated_engine() as engine, engine.begin() as connection:

        def exercise(conn):
            cfg = config(conn)
            command.upgrade(cfg, "016")
            user_id, workspace_id, event_id, default_workspace_id, owner_membership_id = (
                str(uuid4()) for _ in range(5)
            )
            stamp = conn.scalar(text("SELECT now()"))
            conn.execute(
                text("""
                    INSERT INTO users (id,email,hashed_password,created_at,updated_at,is_active)
                    VALUES (:id,'audit@test.invalid','hash',:now,:now,true)
                """),
                {"id": user_id, "now": stamp},
            )
            conn.execute(
                text("""
                    INSERT INTO workspaces
                        (id,name,created_by,is_default,status,created_at,updated_at)
                    VALUES (:id,'Audit fixture',:user,false,'active',:now,:now)
                """),
                {"id": workspace_id, "user": user_id, "now": stamp},
            )
            conn.execute(
                text("""
                    INSERT INTO workspace_audit_events (id,workspace_id,actor_id,action,details)
                    VALUES (:id,:workspace,:actor,'workspace_created','{}'::jsonb)
                """),
                {"id": event_id, "workspace": workspace_id, "actor": user_id},
            )
            conn.execute(
                text("""
                    INSERT INTO workspaces
                        (id,name,created_by,is_default,status,created_at,updated_at)
                    VALUES (:id,'Legacy default',:user,true,'active',:now,:now)
                """),
                {"id": default_workspace_id, "user": user_id, "now": stamp},
            )
            conn.execute(
                text("""
                    INSERT INTO workspace_memberships
                        (id,workspace_id,user_id,role,status,created_at,updated_at)
                    VALUES (:id,:workspace,:user,'owner','active',:now,:now)
                """),
                {
                    "id": owner_membership_id,
                    "workspace": default_workspace_id,
                    "user": user_id,
                    "now": stamp,
                },
            )
            command.upgrade(cfg, "017")
            row = conn.execute(
                text("""
                    SELECT actor_kind,actor_id,actor_reference
                    FROM workspace_audit_events WHERE id=:id
                """),
                {"id": event_id},
            ).one()
            assert row.actor_kind == "user"
            assert str(row.actor_id) == user_id and row.actor_reference is None
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "017"
            legacy = conn.execute(
                text("""
                    SELECT actor_kind,actor_id,actor_reference,action,details
                    FROM workspace_audit_events WHERE workspace_id=:id
                      AND actor_kind='legacy_migration'
                """),
                {"id": default_workspace_id},
            ).one()
            assert legacy.actor_kind == "legacy_migration" and legacy.actor_id is None
            assert legacy.actor_reference == "alembic:017" and legacy.action == "legacy_observed"
            assert legacy.details["workspace_creator_attribution"] == user_id
            assert legacy.details["owner_membership_id"] == owner_membership_id
            conn.execute(
                text("""
                    INSERT INTO workspace_audit_events
                        (id,workspace_id,actor_kind,actor_reference,action,details)
                    VALUES (:id,:workspace,'admin_operator','ops-maintenance',
                            'administrative_repair','{}'::jsonb)
                """),
                {"id": str(uuid4()), "workspace": workspace_id},
            )
            with pytest.raises(RuntimeError, match="safe downgrade cannot be proven"):
                command.downgrade(cfg, "016")
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "017"

        await connection.run_sync(exercise)


def test_postgresql_offline_migration_ddl():
    output = io.StringIO()
    cfg = Config("alembic.ini", output_buffer=output)
    cfg.set_main_option("sqlalchemy.url", "postgresql+asyncpg://unused:unused@localhost/unused")
    command.upgrade(cfg, "head", sql=True)
    sql = output.getvalue()
    assert "CREATE TABLE repositories" in sql
    assert "CREATE TABLE evidence_spans" in sql
    assert "fk_evidence_review_revision" in sql
    assert "CREATE FUNCTION immutable_repository_revisions" in sql
    assert sql.index("ADD CONSTRAINT uq_review_scope") < sql.index("CREATE TABLE findings")
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql
    assert "CREATE CONSTRAINT TRIGGER retrieval_ready" in sql
    assert "CREATE TABLE workspaces" in sql
    assert "CREATE TABLE workspace_memberships" in sql
    assert "CREATE TABLE workspace_profiles" in sql
    assert "fk_workspace_profile_creator" in sql
    assert "fk_workspace_profile_profile_owner" in sql
    assert "uq_workspace_profile_one_workspace" in sql
    assert "fk_workspace_profile_owner_membership" not in sql
    assert "uq_workspace_single_owner" not in sql
    assert "CREATE TABLE workspace_repository_publications" in sql
    assert "CREATE TABLE workspace_repository_revision_pins" in sql
    assert "uq_revision_repository_profile_scope" in sql
    assert "guard_workspace_repository_revision_pin" in sql


@pytest.mark.asyncio
async def test_018_empty_publication_layer_downgrades_safely():
    async with isolated_engine() as engine, engine.begin() as connection:

        def exercise(conn):
            cfg = config(conn)
            command.upgrade(cfg, "head")
            assert conn.scalar(text("SELECT count(*) FROM workspace_repository_publications")) == 0
            assert conn.scalar(text("SELECT count(*) FROM workspace_repository_revision_pins")) == 0
            command.downgrade(cfg, "017")
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "017"
            names = set(inspect(conn).get_table_names())
            assert "workspace_repository_publications" not in names
            assert "workspace_repository_revision_pins" not in names
            command.upgrade(cfg, "018")

        await connection.run_sync(exercise)


@pytest.mark.asyncio
async def test_018_downgrade_refuses_existing_publication():
    async with isolated_engine() as engine, engine.begin() as connection:

        def exercise(conn):
            cfg = config(conn)
            command.upgrade(cfg, "head")
            metadata = MetaData()
            metadata.reflect(conn)
            now = datetime.now(UTC)
            user_id, workspace_id, profile_id, repository_id, revision_id, publication_id = (
                str(uuid4()) for _ in range(6)
            )
            conn.execute(
                text("""
                    INSERT INTO users (id,email,hashed_password,created_at,updated_at,is_active)
                    VALUES (:id,'publication@test.invalid','fixture',:now,:now,true)
                """),
                {"id": user_id, "now": now},
            )
            conn.execute(
                text("""
                    INSERT INTO workspaces
                        (id,name,created_by,is_default,status,created_at,updated_at)
                    VALUES (:id,'Publication fixture',:user,false,'active',:now,:now)
                """),
                {"id": workspace_id, "user": user_id, "now": now},
            )
            conn.execute(
                text("""
                    INSERT INTO profiles (id,user_id,created_at,updated_at)
                    VALUES (:id,:user,:now,:now)
                """),
                {"id": profile_id, "user": user_id, "now": now},
            )
            conn.execute(
                text("""
                    INSERT INTO repositories (id,profile_id,provider,full_name)
                    VALUES (:id,:profile,'github','fixture/publication')
                """),
                {"id": repository_id, "profile": profile_id},
            )
            conn.execute(
                text("""
                    INSERT INTO repository_revisions (id,repository_id,profile_id,commit_sha)
                    VALUES (:id,:repo,:profile,:sha)
                """),
                {
                    "id": revision_id,
                    "repo": repository_id,
                    "profile": profile_id,
                    "sha": "a" * 40,
                },
            )
            conn.execute(
                text("""
                    INSERT INTO workspace_repository_publications
                        (id,workspace_id,repository_id,profile_id,resource_owner_id,
                         published_by_user_id,status,consented_at,created_at,updated_at)
                    VALUES (:id,:workspace,:repo,:profile,:user,:user,'pending',:now,:now,:now)
                """),
                {
                    "id": publication_id,
                    "workspace": workspace_id,
                    "repo": repository_id,
                    "profile": profile_id,
                    "user": user_id,
                    "now": now,
                },
            )
            with (
                pytest.raises(RuntimeError, match="workspace publication data exists"),
                conn.begin_nested(),
            ):
                command.downgrade(cfg, "017")
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "018"
            assert conn.scalar(text("SELECT count(*) FROM workspace_repository_publications")) == 1

        await connection.run_sync(exercise)


@pytest.mark.asyncio
async def test_startup_checks_version_without_creating_schema(monkeypatch):
    from core import database

    async with isolated_engine() as engine:
        monkeypatch.setattr(database, "engine", engine)
        with pytest.raises(DBAPIError):
            await database.init_db()
        async with engine.begin() as conn:
            assert await conn.run_sync(lambda c: inspect(c).get_table_names()) == []
            await conn.run_sync(lambda c: command.upgrade(config(c), "head"))
        await database.init_db()
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE alembic_version SET version_num='002'"))
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            await database.init_db()
