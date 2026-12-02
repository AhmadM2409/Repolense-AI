"""Real database failure probes with equivalent SQLite/PostgreSQL semantics."""

import re
from uuid import UUID

from sqlalchemy import select, text

from core.models.workspace import Workspace, WorkspaceMembership, WorkspaceProfile


async def reject_insert(db, name: str, table: str, message: str):
    if not all(re.fullmatch(r"[a-z_]+", value) for value in (name, table)):
        raise ValueError("Probe identifiers must be static SQL identifiers")
    message = message.replace("'", "''")
    if db.bind.dialect.name == "postgresql":
        await db.execute(
            text(
                "CREATE FUNCTION " + name + "_probe() RETURNS trigger LANGUAGE plpgsql AS $$ "
                "BEGIN RAISE EXCEPTION '" + message + "' USING ERRCODE = '23514'; END; $$"
            )
        )
        await db.execute(
            text(
                "CREATE TRIGGER "
                + name
                + " BEFORE INSERT ON "
                + table
                + " FOR EACH ROW EXECUTE FUNCTION "
                + name
                + "_probe()"
            )
        )
    else:
        await db.execute(
            text(
                "CREATE TRIGGER "
                + name
                + " BEFORE INSERT ON "
                + table
                + " BEGIN SELECT RAISE(ABORT, '"
                + message
                + "'); END"
            )
        )


async def revoke_processing_job(db, action: str):
    """Action contains only generated fixture UUIDs and static test SQL."""
    if db.bind.dialect.name == "postgresql":
        await db.execute(
            text(
                "CREATE FUNCTION revoke_job_probe() RETURNS trigger LANGUAGE plpgsql AS $$ "
                "BEGIN IF NEW.status='processing' THEN " + action + " END IF; RETURN NEW; END; $$"
            )
        )
        await db.execute(
            text(
                "CREATE TRIGGER revoke_job AFTER UPDATE OF status ON reviews "
                "FOR EACH ROW EXECUTE FUNCTION revoke_job_probe()"
            )
        )
    else:
        await db.execute(
            text(
                "CREATE TRIGGER revoke_job AFTER UPDATE OF status ON reviews "
                "WHEN NEW.status='processing' BEGIN " + action + " END"
            )
        )


async def profile_owner_transfer_sql(db, profile_id: str, new_owner_id: str) -> str:
    """Build test-only SQL to move a Profile and its workspace association together."""
    profile_id = str(UUID(profile_id))
    new_owner_id = str(UUID(new_owner_id))
    workspace_id = await _active_default_workspace_id(db, new_owner_id)
    timestamp = "now()" if db.bind.dialect.name == "postgresql" else "CURRENT_TIMESTAMP"
    return (
        f"DELETE FROM workspace_profiles WHERE profile_id='{profile_id}';"
        f"UPDATE profiles SET user_id='{new_owner_id}' WHERE id='{profile_id}';"
        "INSERT INTO workspace_profiles (workspace_id, profile_id, user_id, created_at) "
        f"VALUES ('{workspace_id}', '{profile_id}', '{new_owner_id}', {timestamp});"
    )


async def transfer_profile_owner(db, profile_id: str, new_owner_id: str) -> None:
    """Apply a test-only ownership transfer while preserving composite-FK invariants."""
    profile_id = str(UUID(profile_id))
    new_owner_id = str(UUID(new_owner_id))
    workspace_id = await _active_default_workspace_id(db, new_owner_id)
    await db.execute(
        text("DELETE FROM workspace_profiles WHERE profile_id=:profile_id"),
        {"profile_id": profile_id},
    )
    await db.flush()
    await db.execute(
        text("UPDATE profiles SET user_id=:user_id WHERE id=:profile_id"),
        {"user_id": new_owner_id, "profile_id": profile_id},
    )
    await db.flush()
    db.add(WorkspaceProfile(workspace_id=workspace_id, profile_id=profile_id, user_id=new_owner_id))
    await db.flush()


async def clear_workspace_layer_for_legacy_downgrade(db) -> None:
    """Clear temporary fixture workspace rows before exercising pre-015 guards.

    Call only inside an isolated test schema. Production downgrades remain guarded.
    """
    for table in (
        "workspace_audit_events",
        "workspace_profiles",
        "workspace_memberships",
        "workspaces",
    ):
        await db.execute(text(f"DELETE FROM {table}"))


async def _active_default_workspace_id(db, owner_id: str) -> str:
    workspace_id = await db.scalar(
        select(Workspace.id)
        .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
        .where(
            Workspace.created_by == owner_id,
            Workspace.is_default.is_(True),
            Workspace.status == "active",
            WorkspaceMembership.user_id == owner_id,
            WorkspaceMembership.role == "owner",
            WorkspaceMembership.status == "active",
        )
    )
    if workspace_id is None:
        raise ValueError("target user must have an active default workspace and Owner membership")
    return str(UUID(workspace_id))
