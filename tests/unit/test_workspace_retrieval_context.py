"""Typed and fail-closed retrieval scope contracts."""

from dataclasses import FrozenInstanceError
from uuid import uuid4

import pytest
from fastapi import HTTPException

from core.services.resource_authorization import ResourcePermission
from core.services.workspace_retrieval import (
    WorkspaceEvidence,
    WorkspacePublicationRetrievalContext,
    _workspace_context,
)


def _context(**values):
    return WorkspacePublicationRetrievalContext(
        principal_id=values.get("principal_id", uuid4()),
        workspace_id=values.get("workspace_id", uuid4()),
        publication_id=values.get("publication_id", uuid4()),
        repository_id=values.get("repository_id", uuid4()),
        revision_ids=values.get("revision_ids", (uuid4(),)),
        permission=values.get("permission", ResourcePermission.RETRIEVAL),
    )


def test_workspace_scope_is_frozen_and_identifies_exact_authorized_pins():
    context = _context()
    resolved = _workspace_context(context)
    assert resolved[:4] == (
        str(context.principal_id),
        str(context.workspace_id),
        str(context.publication_id),
        str(context.repository_id),
    )
    assert resolved[4] == tuple(str(value) for value in context.revision_ids)
    with pytest.raises((FrozenInstanceError, AttributeError)):
        context.workspace_id = uuid4()


@pytest.mark.parametrize(
    "changes",
    [
        {"revision_ids": ()},
        {"revision_ids": (uuid4(),) * 2},
        {"revision_ids": [uuid4()]},
        {"revision_ids": tuple(uuid4() for _ in range(101))},
        {"permission": "unknown.permission"},
        {"permission": ResourcePermission.MCP_READ},
        {"permission": ResourcePermission.REPORT_READ},
    ],
)
def test_invalid_or_future_resource_permissions_fail_closed(changes):
    with pytest.raises(HTTPException):
        _workspace_context(_context(**changes))


def test_workspace_citation_requires_valid_canonical_range():
    base = {
        "workspace_id": uuid4(),
        "publication_id": uuid4(),
        "repository_id": uuid4(),
        "revision_id": uuid4(),
        "source_id": uuid4(),
        "chunk_id": uuid4(),
        "commit_sha": "a" * 40,
        "path": "src/module.py",
        "line_start": 2,
        "line_end": 3,
        "quote": "two lines",
    }
    evidence = WorkspaceEvidence.model_validate(base)
    assert evidence.line_start <= evidence.line_end
    with pytest.raises(ValueError, match="Invalid citation line range"):
        WorkspaceEvidence.model_validate({**base, "line_start": 4, "line_end": 3})


def test_citation_size_is_bounded():
    with pytest.raises(ValueError):
        WorkspaceEvidence.model_validate(
            {
                "workspace_id": uuid4(),
                "publication_id": uuid4(),
                "repository_id": uuid4(),
                "revision_id": uuid4(),
                "source_id": uuid4(),
                "chunk_id": uuid4(),
                "commit_sha": "b" * 40,
                "path": "source.py",
                "line_start": 1,
                "line_end": 1,
                "quote": "x" * (16 * 1024 + 1),
            }
        )
