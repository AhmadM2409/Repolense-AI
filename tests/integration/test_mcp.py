"""Official SDK stdio subprocess with real isolated PostgreSQL; no inference."""

import asyncio
import os
import site
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select, update

from core.config import settings
from core.models import SourceChunk, User, Workspace, WorkspaceMembership
from core.security import create_access_token
from core.services import workspace_publication
from core.services.resource_authorization import (
    ResourcePermission,
    WorkspacePublicationScope,
    authorize_resource,
)
from repolens_mcp.authorization import (
    execute_authorized,
    validate_workspace_publication_candidate,
)
from repolens_mcp.tools import SCHEMAS
from repolens_mcp.tools import execute as execute_tool
from tests.embedding_fixtures import ingested
from tests.integration.test_semantic_retrieval import counts

ROOT = Path(__file__).resolve().parents[2]

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@asynccontextmanager
async def connect(database, token, errfile):
    site.addsitedir(str(ROOT / ".test-deps"))
    from mcp import Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    # Child must use the same isolated schema, never another database or public data.
    from sqlalchemy.engine import make_url

    base = make_url(os.environ["REPOLENS_TEST_DATABASE_URL"])
    # Existing engine keeps schema in connect_args; read it from an actual connection.
    from sqlalchemy import text

    async with database() as db:
        schema = await db.scalar(text("SELECT current_schema()"))
    env = {
        "APP_ENV": "test",
        "DATABASE_URL": str(base.render_as_string(hide_password=False)),
        "SECRET_KEY": settings.secret_key,
        "REPOLENS_MCP_ACCESS_TOKEN": token,
        "PYTHONPATH": str(ROOT),
        "REPOLENS_MCP_TEST_SCHEMA": schema,
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    # Schema selection is provided by PostgreSQL connection URL server_settings via a
    # test-only bootstrap; production server/session management itself stays unchanged.
    bootstrap = """
import site
site.addsitedir('.test-deps')
import os
import core.database
from sqlalchemy.ext.asyncio import create_async_engine
replacement = create_async_engine(os.environ['DATABASE_URL'],
    connect_args={'server_settings':
        {'search_path':os.environ.pop('REPOLENS_MCP_TEST_SCHEMA')}})
core.database.AsyncSessionLocal.configure(bind=replacement)
core.database.engine = replacement
import runpy
runpy.run_module('repolens_mcp.server',run_name='__main__')
"""
    with errfile.open("w", encoding="utf-8") as err:
        async with Client(
            stdio_client(
                StdioServerParameters(
                    command=sys.executable, args=["-B", "-c", bootstrap], env=env, cwd=str(ROOT)
                ),
                errlog=err,
            ),
            read_timeout_seconds=12,
        ) as client:
            yield client


async def _create_workspace_publication(database, actors, source):
    resource_owner, workspace_owner = actors["users"]
    async with database() as db:
        workspace_id = await db.scalar(
            select(Workspace.id).where(Workspace.created_by == workspace_owner.id)
        )
        db.add(
            WorkspaceMembership(
                workspace_id=workspace_id,
                user_id=resource_owner.id,
                role="viewer",
                status="active",
            )
        )
        await db.commit()
    async with database() as db, db.begin():
        publication = await workspace_publication.request_publication(
            db,
            resource_owner.id,
            workspace_id,
            source.ingestion_result["repository_id"],
            [source.revision_id],
        )
        publication_id = publication.id
    async with database() as db, db.begin():
        await workspace_publication.approve_publication(
            db, workspace_owner.id, workspace_id, publication_id
        )
    return str(workspace_id), str(publication_id)


async def test_real_protocol_tools_security_and_changes(database, actors, tmp_path):
    source = await ingested(database, actors, files={"guard.py": b"def guard():\n    return 1\n"})
    foreign = await ingested(
        database, actors, index=1, files={"other.py": b"def other():\n    return 2\n"}
    )
    token = create_access_token({"sub": str(actors["users"][0].id)})
    before = await counts(database)
    err = tmp_path / "stderr.log"
    async with connect(database, token, err) as client:
        tools = await client.list_tools(cache_mode="bypass")
        assert {t.name for t in tools.tools} == {
            "list_repositories",
            "list_revisions",
            "search_source",
            "read_source_excerpt",
        }
        assert all(t.input_schema["additionalProperties"] is False for t in tools.tools)

        async def call(name, args):
            return await client.call_tool(name, args)

        repos = await call("list_repositories", {"limit": 1})
        assert not repos.is_error
        assert (
            repos.structured_content["items"][0]["id"] == source.ingestion_result["repository_id"]
        )
        revs = await call(
            "list_revisions", {"repository_id": source.ingestion_result["repository_id"]}
        )
        assert not revs.is_error
        assert (
            revs.structured_content["items"][0]["commit_sha"]
            == source.ingestion_result["commit_sha"]
        )
        scope = {
            "repository_id": source.ingestion_result["repository_id"],
            "revision_id": source.revision_id,
        }
        found = await call("search_source", {**scope, "query": "guard"})
        assert not found.is_error
        match = found.structured_content["matches"][0]
        excerpt = await call(
            "read_source_excerpt",
            {**scope, "chunk_id": match["chunk_id"], "line_start": 1, "line_end": 2},
        )
        assert not excerpt.is_error
        assert excerpt.structured_content["excerpt"] == "def guard():\n    return 1"
        for name, args in [
            ("list_repositories", {"owner_id": "SECRET_OWNER"}),
            ("list_repositories", {"workspace_id": str(actors["users"][1].id)}),
            ("list_revisions", {"repository_id": foreign.ingestion_result["repository_id"]}),
            ("search_source", {**scope, "revision_id": foreign.revision_id, "query": "guard"}),
            (
                "search_source",
                {**scope, "query": "guard", "workspace_id": str(actors["users"][1].id)},
            ),
            (
                "read_source_excerpt",
                {
                    **scope,
                    "chunk_id": match["chunk_id"],
                    "publication_id": str(actors["users"][1].id),
                },
            ),
            ("read_source_excerpt", {**scope, "chunk_id": str(uuid4())}),
            (
                "read_source_excerpt",
                {**scope, "chunk_id": match["chunk_id"], "line_start": 1, "line_end": 99},
            ),
            ("read_source_excerpt", {**scope, "chunk_id": match["chunk_id"], "path": "C:/secret"}),
            ("run_shell", {"command": "echo forbidden"}),
        ]:
            result = await call(name, args)
            assert result.is_error
            assert token not in str(result) and "SECRET_OWNER" not in str(result)
        async with database() as db:
            from tests.database_probes import transfer_profile_owner

            await transfer_profile_owner(db, actors["profiles"][0].id, actors["users"][1].id)
            await db.commit()
        assert (await call("search_source", {**scope, "query": "guard"})).is_error
        async with database() as db:
            await db.execute(
                update(User).where(User.id == actors["users"][0].id).values(is_active=False)
            )
            await db.commit()
        assert (await call("list_repositories", {})).is_error
        from mcp.shared.exceptions import MCPError

        with pytest.raises(MCPError):
            await client.list_tools(cache_mode="bypass")
    assert token not in err.read_text() and await counts(database) == before


async def test_workspace_candidate_is_internal_and_revalidates_current_state(
    database, actors, tmp_path
):
    source = await ingested(database, actors, files={"scope.py": b"def scoped():\n    return 1\n"})
    unpinned = await ingested(
        database, actors, files={"later.py": b"def later_revision():\n    return 2\n"}
    )
    foreign = await ingested(
        database, actors, index=1, files={"foreign.py": b"def foreign():\n    return 3\n"}
    )
    workspace_id, publication_id = await _create_workspace_publication(database, actors, source)
    repository_id = source.ingestion_result["repository_id"]
    scope = WorkspacePublicationScope(
        workspace_id, repository_id, publication_id, source.revision_id
    )
    async with database() as db:
        other_workspace_id = await db.scalar(
            select(Workspace.id).where(Workspace.created_by == actors["users"][0].id)
        )
        candidate = await validate_workspace_publication_candidate(
            db, actors["users"][0].id, scope, ResourcePermission.EVIDENCE_READ
        )
        assert candidate.workspace_id == workspace_id
        assert candidate.publication_id == publication_id
        assert candidate.role.value == "viewer"
        with pytest.raises(HTTPException):
            await validate_workspace_publication_candidate(
                db, actors["users"][0].id, scope, ResourcePermission.REPORT_READ
            )
        with pytest.raises(HTTPException) as denied:
            await authorize_resource(
                db, actors["users"][0].id, scope, ResourcePermission.EVIDENCE_READ
            )
        assert denied.value.status_code == 404

    token = create_access_token({"sub": str(actors["users"][0].id)})
    async with connect(database, token, tmp_path / "workspace-stderr.log") as client:
        external = await client.call_tool(
            "search_source",
            {
                "repository_id": str(repository_id),
                "revision_id": str(source.revision_id),
                "query": "scoped",
                "workspace_id": workspace_id,
                "publication_id": publication_id,
            },
        )
        assert external.is_error
        assert external.structured_content == {"error": "invalid_arguments"}
        assert {tool.name for tool in (await client.list_tools()).tools} == set(SCHEMAS)

    invalid_scopes = [
        WorkspacePublicationScope(
            other_workspace_id, repository_id, publication_id, source.revision_id
        ),
        WorkspacePublicationScope(
            workspace_id,
            foreign.ingestion_result["repository_id"],
            publication_id,
            source.revision_id,
        ),
        WorkspacePublicationScope(
            workspace_id, repository_id, publication_id, unpinned.revision_id
        ),
    ]
    for invalid_scope in invalid_scopes:
        async with database() as db:
            with pytest.raises(HTTPException):
                await validate_workspace_publication_candidate(
                    db,
                    actors["users"][0].id,
                    invalid_scope,
                    ResourcePermission.EVIDENCE_READ,
                )

    # Role and membership state come from the database on every resolution.
    async with database() as db:
        membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == actors["users"][0].id,
            )
        )
        membership.role = "administrator"
        await db.commit()
    async with database() as db:
        assert (
            await validate_workspace_publication_candidate(
                db, actors["users"][0].id, scope, ResourcePermission.EVIDENCE_READ
            )
        ).role.value == "administrator"
    async with database() as db:
        membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == actors["users"][0].id,
            )
        )
        membership.role = "viewer"
        membership.status = "suspended"
        await db.commit()
    async with database() as db:
        with pytest.raises(HTTPException):
            await validate_workspace_publication_candidate(
                db, actors["users"][0].id, scope, ResourcePermission.EVIDENCE_READ
            )
    async with database() as db:
        membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == actors["users"][0].id,
            )
        )
        membership.status = "active"
        await db.commit()
    async with database() as db:
        membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == actors["users"][0].id,
            )
        )
        membership.status = "removed"
        membership.removed_at = datetime.now(UTC)
        await db.commit()
    async with database() as db:
        with pytest.raises(HTTPException):
            await validate_workspace_publication_candidate(
                db, actors["users"][0].id, scope, ResourcePermission.EVIDENCE_READ
            )
    async with database() as db:
        membership = await db.scalar(
            select(WorkspaceMembership).where(
                WorkspaceMembership.workspace_id == workspace_id,
                WorkspaceMembership.user_id == actors["users"][0].id,
            )
        )
        membership.status = "active"
        membership.removed_at = None
        await db.commit()
    async with database() as db:
        await db.execute(
            update(User).where(User.id == actors["users"][0].id).values(is_active=False)
        )
        await db.commit()
    async with database() as db:
        with pytest.raises(HTTPException):
            await validate_workspace_publication_candidate(
                db, actors["users"][0].id, scope, ResourcePermission.EVIDENCE_READ
            )
    async with database() as db:
        with pytest.raises(HTTPException):
            await validate_workspace_publication_candidate(
                db, actors["users"][1].id, scope, ResourcePermission.EVIDENCE_READ
            )
    async with database() as db:
        await db.execute(
            update(User).where(User.id == actors["users"][0].id).values(is_active=True)
        )
        workspace = await db.get(Workspace, workspace_id)
        workspace.status = "suspended"
        await db.commit()
    async with database() as db:
        with pytest.raises(HTTPException):
            await validate_workspace_publication_candidate(
                db, actors["users"][0].id, scope, ResourcePermission.EVIDENCE_READ
            )
    async with database() as db:
        workspace = await db.get(Workspace, workspace_id)
        workspace.status = "active"
        await db.commit()
    async with database() as db, db.begin():
        await workspace_publication.revoke_publication(
            db, actors["users"][0].id, workspace_id, publication_id
        )
    async with database() as db:
        with pytest.raises(HTTPException):
            await validate_workspace_publication_candidate(
                db, actors["users"][0].id, scope, ResourcePermission.EVIDENCE_READ
            )
        with pytest.raises(HTTPException):
            await validate_workspace_publication_candidate(
                db, actors["users"][0].id, scope, ResourcePermission.REPORT_READ
            )


async def test_concurrent_stdio_sessions_keep_principals_isolated(database, actors, tmp_path):
    left = await ingested(
        database, actors, index=0, files={"left.py": b"def left():\n    return 1\n"}
    )
    right = await ingested(
        database, actors, index=1, files={"right.py": b"def right():\n    return 2\n"}
    )
    token_left = create_access_token({"sub": str(actors["users"][0].id)})
    token_right = create_access_token({"sub": str(actors["users"][1].id)})
    async with (
        connect(database, token_left, tmp_path / "left-stderr.log") as left_client,
        connect(database, token_right, tmp_path / "right-stderr.log") as right_client,
    ):
        left_result, right_result, cross_result = await asyncio.gather(
            left_client.call_tool("list_repositories", {}),
            right_client.call_tool("list_repositories", {}),
            left_client.call_tool(
                "list_revisions", {"repository_id": right.ingestion_result["repository_id"]}
            ),
        )
    assert not left_result.is_error and not right_result.is_error
    assert (
        left_result.structured_content["items"][0]["id"] == left.ingestion_result["repository_id"]
    )
    assert (
        right_result.structured_content["items"][0]["id"] == right.ingestion_result["repository_id"]
    )
    assert cross_result.is_error and cross_result.structured_content["error"] == "not_found"


async def test_response_revalidation_rejects_owner_transfer_after_read(database, actors):
    source = await ingested(
        database, actors, files={"transfer.py": b"def transfer():\n    return 1\n"}
    )
    arguments = SCHEMAS["search_source"].model_validate(
        {
            "repository_id": source.ingestion_result["repository_id"],
            "revision_id": source.revision_id,
            "query": "transfer",
        }
    )

    async def read_then_transfer(db, uid, name, args):
        result = await execute_tool(db, uid, name, args)
        await db.rollback()
        async with database() as transfer_db:
            from tests.database_probes import transfer_profile_owner

            await transfer_profile_owner(
                transfer_db, actors["profiles"][0].id, actors["users"][1].id
            )
            await transfer_db.commit()
        return result

    async with database() as db:
        with pytest.raises(HTTPException):
            await execute_authorized(
                db,
                str(actors["users"][0].id),
                "search_source",
                arguments,
                read_then_transfer,
            )


@pytest.mark.parametrize("fault", ["missing", "malformed", "expired", "inactive"])
async def test_startup_denies_invalid_credentials(database, actors, tmp_path, fault):
    token = (
        ""
        if fault == "missing"
        else (
            "NOT_A_TOKEN"
            if fault == "malformed"
            else create_access_token(
                {"sub": str(actors["users"][0].id)},
                expires_delta=timedelta(seconds=-1) if fault == "expired" else None,
            )
        )
    )
    if fault == "inactive":
        async with database() as db:
            await db.execute(
                update(User).where(User.id == actors["users"][0].id).values(is_active=False)
            )
            await db.commit()
    err = tmp_path / "stderr.log"
    with pytest.raises(ExceptionGroup):
        async with connect(database, token, err) as client:
            await client.list_tools(cache_mode="bypass")
    assert err.read_text().strip() == "RepoLens MCP unavailable"
    assert not token or token not in err.read_text()


async def test_source_corruption_denied(database, actors, tmp_path):
    source = await ingested(database, actors, files={"a.py": b"def guard():\n    return 1\n"})
    token = create_access_token({"sub": str(actors["users"][0].id)})
    async with connect(database, token, tmp_path / "stderr.log") as client:
        scope = {
            "repository_id": source.ingestion_result["repository_id"],
            "revision_id": source.revision_id,
        }
        found = await client.call_tool("search_source", {**scope, "query": "guard"})
        match = found.structured_content["matches"][0]
        async with database() as db:
            await db.execute(
                update(SourceChunk)
                .where(SourceChunk.id == match["chunk_id"])
                .values(text="CORRUPT")
            )
            await db.commit()
        result = await client.call_tool(
            "read_source_excerpt", {**scope, "chunk_id": match["chunk_id"]}
        )
        assert result.is_error and result.structured_content["error"] == "source_integrity"


async def test_token_expiry_between_calls(database, actors, tmp_path):
    import asyncio

    token = create_access_token(
        {"sub": str(actors["users"][0].id)}, expires_delta=timedelta(seconds=8)
    )
    async with connect(database, token, tmp_path / "stderr.log") as client:
        assert not (await client.call_tool("list_repositories", {})).is_error
        from mcp.shared.exceptions import MCPError

        await asyncio.sleep(8)
        result = await client.call_tool("list_repositories", {})
        assert result.is_error and result.structured_content["error"] == "unauthorized"
        with pytest.raises(MCPError):
            await client.list_tools(cache_mode="bypass")
