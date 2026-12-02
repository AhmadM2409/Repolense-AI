"""PostgreSQL migration and constraint verification for workspace persistence."""

import os
from uuid import uuid4

import pytest
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from alembic import command
from tests.auth_fixtures import isolated_engine

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("REPOLENS_TEST_DATABASE_URL"),
        reason="Set a dedicated repolens_verify_* PostgreSQL URL",
    ),
]


def _config(connection):
    config = Config("alembic.ini")
    config.attributes["connection"] = connection
    return config


@pytest.mark.asyncio
async def test_clean_workspace_migration_and_empty_downgrade():
    async with isolated_engine() as engine, engine.begin() as connection:

        def exercise(conn):
            config = _config(conn)
            command.upgrade(config, "head")
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "015"
            assert conn.scalar(text("SELECT count(*) FROM workspaces")) == 0
            assert conn.scalar(text("SELECT count(*) FROM workspace_memberships")) == 0
            assert conn.scalar(text("SELECT count(*) FROM workspace_profiles")) == 0
            command.downgrade(config, "014")
            assert "workspaces" not in inspect(conn).get_table_names()
            command.upgrade(config, "head")

        await connection.run_sync(exercise)


@pytest.mark.asyncio
async def test_populated_backfill_constraints_and_downgrade_refusal():
    async with isolated_engine() as engine, engine.begin() as connection:

        def exercise(conn):
            config = _config(conn)
            command.upgrade(config, "014")
            active_user, inactive_user = str(uuid4()), str(uuid4())
            active_profile_ids = [str(uuid4()), str(uuid4())]
            inactive_profile = str(uuid4())
            now = conn.scalar(text("SELECT now()"))
            conn.execute(
                text("""
                        INSERT INTO users (id,email,hashed_password,created_at,updated_at,is_active)
                        VALUES (:id,'active@test.invalid','hash',:now,:now,true),
                               (:inactive,'inactive@test.invalid','hash',:now,:now,false)
                    """),
                {"id": active_user, "inactive": inactive_user, "now": now},
            )
            conn.execute(
                text("""
                        INSERT INTO profiles (id,user_id,created_at,updated_at)
                        VALUES (:p1,:user,:now,:now),(:p2,:user,:now,:now),
                               (:p3,:inactive,:now,:now)
                    """),
                {
                    "p1": active_profile_ids[0],
                    "p2": active_profile_ids[1],
                    "p3": inactive_profile,
                    "user": active_user,
                    "inactive": inactive_user,
                    "now": now,
                },
            )
            command.upgrade(config, "head")

            assert conn.scalar(text("SELECT count(*) FROM workspaces")) == 2
            assert conn.scalar(text("SELECT count(*) FROM workspace_memberships")) == 2
            assert conn.scalar(text("SELECT count(*) FROM workspace_profiles")) == 3
            assert (
                conn.scalar(
                    text("""
                    SELECT count(*) FROM workspaces w
                    JOIN workspace_memberships m ON m.workspace_id=w.id
                    WHERE w.status='active' AND m.user_id=w.created_by
                      AND m.role='owner' AND m.status='active'
                """)
                )
                == 1
            )
            assert (
                conn.scalar(
                    text("""
                    SELECT count(*) FROM workspaces w
                    JOIN workspace_memberships m ON m.workspace_id=w.id
                    WHERE w.status='suspended' AND m.user_id=w.created_by
                      AND m.role='owner' AND m.status='suspended'
                """)
                )
                == 1
            )
            assert {
                str(profile_id)
                for profile_id in conn.scalars(text("SELECT profile_id FROM workspace_profiles"))
            } == {
                *active_profile_ids,
                inactive_profile,
            }
            assert (
                conn.scalar(
                    text("""
                    SELECT count(*) FROM workspace_profiles wp
                    JOIN profiles p ON p.id=wp.profile_id AND p.user_id=wp.user_id
                    JOIN workspaces w ON w.id=wp.workspace_id AND w.created_by=wp.user_id
                """)
                )
                == 3
            )

            active_workspace = conn.scalar(
                text("SELECT id FROM workspaces WHERE created_by=:id"), {"id": active_user}
            )
            other_workspace = conn.scalar(
                text("SELECT id FROM workspaces WHERE created_by=:id"), {"id": inactive_user}
            )
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text("""
                            INSERT INTO workspace_memberships (id,workspace_id,user_id,role)
                            VALUES (:id,:workspace,:user,'viewer')
                        """),
                    {
                        "id": str(uuid4()),
                        "workspace": active_workspace,
                        "user": active_user,
                    },
                )
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text("""
                            INSERT INTO workspace_profiles (workspace_id,profile_id,user_id)
                            VALUES (:workspace,:profile,:user)
                        """),
                    {
                        "workspace": active_workspace,
                        "profile": active_profile_ids[0],
                        "user": active_user,
                    },
                )
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text("""
                            INSERT INTO workspace_profiles (workspace_id,profile_id,user_id)
                            VALUES (:workspace,:profile,:user)
                        """),
                    {
                        "workspace": other_workspace,
                        "profile": active_profile_ids[0],
                        "user": active_user,
                    },
                )
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text("""
                            INSERT INTO workspace_profiles (workspace_id,profile_id,user_id)
                            VALUES (:workspace,:profile,:user)
                        """),
                    {
                        "workspace": active_workspace,
                        "profile": inactive_profile,
                        "user": active_user,
                    },
                )

            # Membership role/status is intentionally not an FK dependency of
            # workspace_profiles; only profile and immutable ownership attribution are.
            membership_fk_targets = {
                item["referred_table"]
                for item in inspect(conn).get_foreign_keys("workspace_profiles")
            }
            assert membership_fk_targets == {"profiles", "workspaces"}

            with pytest.raises(RuntimeError, match="safe downgrade cannot be proven"):
                command.downgrade(config, "014")
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "015"
            assert conn.scalar(text("SELECT count(*) FROM profiles")) == 3

        await connection.run_sync(exercise)
