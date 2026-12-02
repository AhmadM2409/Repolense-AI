"""Run a scoped administrative workspace repair in an authorized maintenance window."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


async def _run(user_ids: list[str], operator: str, reason: str, dry_run: bool):
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import text

    from core.database import AsyncSessionLocal
    from core.services.workspace_backfill import (
        authorize_repair,
        ensure_default_workspaces,
        preview_default_workspace_repair,
    )

    authorization = authorize_repair(operator, reason)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    expected_revision = ScriptDirectory.from_config(config).get_current_head()
    async with AsyncSessionLocal() as db, db.begin():
        actual_revision = await db.scalar(text("SELECT version_num FROM alembic_version"))
        if actual_revision != expected_revision:
            raise RuntimeError("workspace repair requires the current Alembic schema revision")
        if dry_run:
            return await preview_default_workspace_repair(db, user_ids)
        return await ensure_default_workspaces(db, user_ids, authorization)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--user-id", action="append", required=True, help="User UUID to repair; repeatable"
    )
    parser.add_argument(
        "--operator", required=True, help="Operational identity/reference for audit"
    )
    parser.add_argument(
        "--reason", required=True, help="Reason recorded in each changed workspace audit event"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="inspect explicit targets without changing rows or writing audit events",
    )
    options = parser.parse_args()
    if os.environ.get("REPOLENS_WORKSPACE_REPAIR_ENABLED") != "1":
        parser.error(
            "set REPOLENS_WORKSPACE_REPAIR_ENABLED=1 in the authorized maintenance process"
        )
    try:
        result = asyncio.run(
            _run(options.user_id, options.operator, options.reason, options.dry_run)
        )
    except (ValueError, PermissionError, RuntimeError) as exc:
        parser.error(str(exc))
    if options.dry_run:
        print(json.dumps({"dry_run": True, "targets": result}, sort_keys=True))
        return 2 if any(target["state"] == "blocked" for target in result) else 0
    print(f"Workspace repair committed for {result} changed workspace(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
