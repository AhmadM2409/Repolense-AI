"""Workspace role policy is explicit, immutable, and workspace-only in 3.3A."""

from itertools import product

import pytest
from fastapi import HTTPException

from core.services.workspace_authorization import (
    FUTURE_RESOURCE_PERMISSIONS,
    ROLE_PERMISSIONS,
    WORKSPACE_PERMISSIONS,
    _coerce_permission,
    _role_allows,
)
from core.services.workspace_authorization import (
    WorkspacePermission as P,
)
from core.services.workspace_authorization import (
    WorkspaceRole as R,
)

EXPECTED = {
    R.OWNER: {
        P.METADATA_READ,
        P.MEMBERS_READ,
        P.MEMBERS_PROPOSE,
        P.MEMBERS_SUSPEND,
        P.MEMBERS_REMOVE,
        P.MEMBERS_ROLE_CHANGE,
        P.CONFIGURE,
        P.OWNERSHIP_TRANSFER,
        P.WORKSPACE_SUSPEND,
        P.AUDIT_READ,
        P.SUSPENDED_METADATA_READ,
        P.REPOSITORY_READ,
        P.REPOSITORY_CREATE,
        P.REPOSITORY_DELETE,
        P.INDEX_REINDEX,
        P.RAG_SEARCH,
        P.CANONICAL_EVIDENCE_READ,
        P.REPORT_READ,
        P.REPORT_GENERATE,
        P.JOB_READ,
        P.JOB_MANAGE,
        P.MCP_READ,
    },
    R.ADMINISTRATOR: {
        P.METADATA_READ,
        P.MEMBERS_READ,
        P.MEMBERS_PROPOSE,
        P.MEMBERS_SUSPEND,
        P.MEMBERS_REMOVE,
        P.MEMBERS_ROLE_CHANGE,
        P.CONFIGURE,
        P.AUDIT_READ,
        P.REPOSITORY_READ,
        P.REPOSITORY_CREATE,
        P.REPOSITORY_DELETE,
        P.INDEX_REINDEX,
        P.RAG_SEARCH,
        P.CANONICAL_EVIDENCE_READ,
        P.REPORT_READ,
        P.REPORT_GENERATE,
        P.JOB_READ,
        P.JOB_MANAGE,
        P.MCP_READ,
    },
    R.MAINTAINER: {
        P.METADATA_READ,
        P.REPOSITORY_READ,
        P.REPOSITORY_CREATE,
        P.INDEX_REINDEX,
        P.RAG_SEARCH,
        P.CANONICAL_EVIDENCE_READ,
        P.REPORT_READ,
        P.REPORT_GENERATE,
        P.JOB_READ,
        P.JOB_MANAGE,
        P.MCP_READ,
    },
    R.VIEWER: {
        P.METADATA_READ,
        P.REPOSITORY_READ,
        P.RAG_SEARCH,
        P.CANONICAL_EVIDENCE_READ,
        P.REPORT_READ,
        P.JOB_READ,
        P.MCP_READ,
    },
}


@pytest.mark.parametrize(("role", "permission"), list(product(R, P)))
def test_role_matrix_matches_approved_architecture(role, permission):
    assert (permission in ROLE_PERMISSIONS[role]) is (permission in EXPECTED[role])
    assert _role_allows(role, permission) is (permission in EXPECTED[role])


def test_future_resource_matrix_is_documented_but_not_workspace_scope():
    assert WORKSPACE_PERMISSIONS.isdisjoint(FUTURE_RESOURCE_PERMISSIONS)
    assert frozenset(P) == WORKSPACE_PERMISSIONS | FUTURE_RESOURCE_PERMISSIONS
    # The eventual role matrix is explicit while callers can separately enforce
    # the 3.4 activation boundary.
    assert P.REPOSITORY_READ in ROLE_PERMISSIONS[R.VIEWER]
    assert P.REPOSITORY_CREATE in ROLE_PERMISSIONS[R.MAINTAINER]
    assert P.MCP_MUTATE not in set().union(*ROLE_PERMISSIONS.values())


def test_permission_matrix_is_immutable():
    with pytest.raises(TypeError):
        ROLE_PERMISSIONS[R.VIEWER] = frozenset()
    with pytest.raises(AttributeError):
        ROLE_PERMISSIONS[R.VIEWER].add(P.CONFIGURE)


@pytest.mark.parametrize("permission", ["", "workspace.unknown", None, object()])
def test_unknown_permission_fails_closed(permission):
    with pytest.raises(HTTPException) as error:
        _coerce_permission(permission)
    assert error.value.status_code == 403


@pytest.mark.parametrize("role", ["unknown", "Owner", None, object()])
def test_invalid_persisted_role_fails_closed(role):
    assert not _role_allows(role, P.METADATA_READ)


@pytest.mark.parametrize("permission", list(FUTURE_RESOURCE_PERMISSIONS))
def test_future_resource_permissions_never_enter_workspace_scope(permission):
    assert permission not in WORKSPACE_PERMISSIONS
