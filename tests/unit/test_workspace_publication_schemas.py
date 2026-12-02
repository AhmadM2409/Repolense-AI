"""Strict, minimal request contracts for publication metadata endpoints."""

from uuid import uuid4

import pytest
from pydantic import ValidationError

from api.routes.workspace_publications import PublicationRequest


def test_publication_request_accepts_only_explicit_repository_and_revisions():
    repository_id, revision_id = str(uuid4()), str(uuid4())
    payload = PublicationRequest(repository_id=repository_id, revision_ids=[revision_id])
    assert str(payload.repository_id) == repository_id
    assert [str(value) for value in payload.revision_ids] == [revision_id]


def test_publication_request_rejects_duplicate_revisions_and_client_authority_fields():
    revision_id = str(uuid4())
    with pytest.raises(ValidationError):
        PublicationRequest(repository_id=str(uuid4()), revision_ids=[revision_id, revision_id])
    with pytest.raises(ValidationError):
        PublicationRequest(
            repository_id=str(uuid4()),
            revision_ids=[str(uuid4())],
            resource_owner_id=str(uuid4()),
            status="active",
            approved_by_user_id=str(uuid4()),
        )
