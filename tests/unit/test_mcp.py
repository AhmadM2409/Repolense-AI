"""Strict MCP argument contracts; no model or database needed."""

import pytest

from repolens_mcp.tools import SCHEMAS, Page


@pytest.mark.parametrize(
    "data",
    [{"owner_id": "foreign"}, {"limit": True}, {"limit": 26}, {"offset": 10001}, {"limit": "5"}],
)
def test_page_rejects_untrusted_fields(data):

    with pytest.raises(ValueError):
        Page.model_validate(data)


def test_exact_tool_set():

    assert set(SCHEMAS) == {
        "list_repositories",
        "list_revisions",
        "search_source",
        "read_source_excerpt",
    }

    assert all(m.model_json_schema()["additionalProperties"] is False for m in SCHEMAS.values())


def test_resource_permissions_are_explicit_and_read_only():
    from core.services.resource_authorization import ResourcePermission
    from repolens_mcp.authorization import MCP_TOOL_PERMISSIONS

    assert MCP_TOOL_PERMISSIONS == {
        "list_repositories": None,
        "list_revisions": ResourcePermission.REPOSITORY_READ,
        "search_source": ResourcePermission.RETRIEVAL,
        "read_source_excerpt": ResourcePermission.EVIDENCE_READ,
    }
    assert set(MCP_TOOL_PERMISSIONS) == set(SCHEMAS)


@pytest.mark.asyncio
async def test_unknown_mcp_tool_fails_closed_without_database_access():
    from fastapi import HTTPException

    from repolens_mcp.authorization import authorize_mcp_request

    with pytest.raises(HTTPException) as exc:
        await authorize_mcp_request(None, "not-a-principal", "run_shell", {})
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_response_revalidation_rejects_substituted_resource():
    from uuid import uuid4

    from fastapi import HTTPException

    from repolens_mcp.authorization import revalidate_mcp_response

    args = SCHEMAS["search_source"].model_validate(
        {"repository_id": uuid4(), "revision_id": uuid4(), "query": "x"}
    )
    with pytest.raises(HTTPException) as exc:
        await revalidate_mcp_response(
            None,
            "not-a-principal",
            "search_source",
            args,
            {"repository_id": str(uuid4()), "revision_id": str(args.revision_id)},
        )
    assert exc.value.status_code == 404


@pytest.mark.parametrize(
    "data",
    [
        {"query": "x" * 257},
        {"query": "x", "top_k": 6},
        {"query": "x", "owner_id": "foreign"},
    ],
)
def test_search_bounds(data):

    from uuid import uuid4

    from repolens_mcp.tools import Search

    with pytest.raises(ValueError):
        Search.model_validate({"repository_id": str(uuid4()), "revision_id": str(uuid4()), **data})


@pytest.mark.parametrize("path", [".env", "dir/.env.local", "private.pem", "id.key"])
def test_secret_paths_denied(path):

    from fastapi import HTTPException

    from repolens_mcp.tools import safe

    with pytest.raises(HTTPException) as exc:
        safe(path, "synthetic text")

    assert exc.value.status_code == 404


def test_excerpt_byte_and_line_limits():

    from fastapi import HTTPException

    from repolens_mcp.tools import clip

    assert clip("a\nb\nc", 2, 3, 1, 3, 10) == "b\nc"

    with pytest.raises(HTTPException) as exc:
        clip("a\nb", 1, 3, 1, 2, 10)

    assert exc.value.status_code == 422

    with pytest.raises(HTTPException) as exc:
        clip("é", 1, 1, 1, 1, 1)

    assert exc.value.status_code == 413
