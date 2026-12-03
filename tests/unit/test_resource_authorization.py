"""Pure policy and denial tests for the resource authorization core."""

from datetime import UTC, datetime

import pytest
from fastapi import HTTPException

from core.services.resource_authorization import (
    _RESOURCE_TO_WORKSPACE_PERMISSION,
    ResourcePermission,
    _permission,
    _publication_is_eligible,
)
from core.services.workspace_authorization import (
    ROLE_PERMISSIONS,
    WorkspacePermission,
    WorkspaceRole,
)

_APPROVED_RESOURCE_PERMISSIONS = {
    WorkspaceRole.OWNER: frozenset(ResourcePermission),
    WorkspaceRole.ADMINISTRATOR: frozenset(ResourcePermission),
    WorkspaceRole.MAINTAINER: frozenset(
        {
            ResourcePermission.REPOSITORY_READ,
            ResourcePermission.REPOSITORY_CREATE,
            ResourcePermission.INDEX_REINDEX,
            ResourcePermission.RETRIEVAL,
            ResourcePermission.EVIDENCE_READ,
            ResourcePermission.REPORT_READ,
            ResourcePermission.REPORT_GENERATE,
            ResourcePermission.JOB_READ,
            ResourcePermission.JOB_CANCEL,
            ResourcePermission.MCP_READ,
        }
    ),
    WorkspaceRole.VIEWER: frozenset(
        {
            ResourcePermission.REPOSITORY_READ,
            ResourcePermission.RETRIEVAL,
            ResourcePermission.EVIDENCE_READ,
            ResourcePermission.REPORT_READ,
            ResourcePermission.JOB_READ,
            ResourcePermission.MCP_READ,
        }
    ),
}


@pytest.mark.parametrize("role", list(WorkspaceRole))
@pytest.mark.parametrize("permission", list(ResourcePermission))
def test_resource_role_policy_is_exact_projection_of_approved_matrix(role, permission):
    actual = frozenset(
        item
        for item in ResourcePermission
        if _RESOURCE_TO_WORKSPACE_PERMISSION[item] in ROLE_PERMISSIONS[role]
    )
    assert actual == _APPROVED_RESOURCE_PERMISSIONS[role]
    assert _RESOURCE_TO_WORKSPACE_PERMISSION[permission] == WorkspacePermission(permission.value)


@pytest.mark.parametrize("bad_permission", ["repository.admin", "mcp.mutate", None, object()])
def test_unknown_and_mutation_permissions_are_not_allowlisted(bad_permission):
    with pytest.raises(HTTPException) as error:
        _permission(bad_permission)
    assert error.value.status_code == 403


@pytest.mark.parametrize("permission", [ResourcePermission.JOB_READ, ResourcePermission.JOB_CANCEL])
def test_job_actions_require_a_job_scoped_context(permission):
    from core.services.resource_authorization import _requires_job_scope

    assert _requires_job_scope(permission)


@pytest.mark.parametrize(
    "values",
    [
        {"status": "pending"},
        {"status": "revoked"},
        {"consented_at": None},
        {"published_by_user_id": "different-owner"},
        {"approved_by_user_id": None},
        {"approved_at": None},
        {"revoked_by_user_id": "revoker", "revoked_at": datetime.now(UTC)},
    ],
)
def test_incomplete_or_nonactive_publication_provenance_is_ineligible(values):
    baseline = {
        "status": "active",
        "consented_at": datetime.now(UTC),
        "published_by_user_id": "owner",
        "resource_owner_id": "owner",
        "approved_by_user_id": "approver",
        "approved_at": datetime.now(UTC),
        "revoked_by_user_id": None,
        "revoked_at": None,
    }
    baseline.update(values)
    assert not _publication_is_eligible(**baseline)


def test_complete_publication_provenance_is_eligible():
    now = datetime.now(UTC)
    assert _publication_is_eligible(
        status="active",
        consented_at=now,
        published_by_user_id="owner",
        resource_owner_id="owner",
        approved_by_user_id="workspace-owner",
        approved_at=now,
        revoked_by_user_id=None,
        revoked_at=None,
    )
