"""Audited workspace publication lifecycle and internal canonical reads.

This module manages publication metadata only. Canonical source resolution is
available to internal tests and future services; no HTTP, retrieval, worker, or
MCP route may expose it until the later activation gate is approved.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.models import (
    IngestedSource,
    Profile,
    Repository,
    RepositoryRevision,
    User,
    Workspace,
    WorkspaceMembership,
    WorkspaceRepositoryPublication,
    WorkspaceRepositoryRevisionPin,
)
from core.models.workspace import WorkspaceAuditEvent
from core.services.resource_authorization import (
    ResourcePermission,
    WorkspacePublicationScope,
    _validate_workspace_publication_candidate,
)
from core.services.workspace_authorization import WorkspaceRole


def _not_found() -> HTTPException:
    return HTTPException(404, "Workspace publication not found")


def _conflict(message: str) -> HTTPException:
    return HTTPException(409, message)


def _uuid(value: str | UUID) -> str:
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise _not_found() from None


def _audit(
    db: AsyncSession,
    workspace_id: str,
    actor_id: str,
    action: str,
    **details,
) -> None:
    """Queue allowlisted publication audit details in the caller's transaction."""
    db.add(
        WorkspaceAuditEvent(
            workspace_id=workspace_id,
            actor_kind="user",
            actor_id=actor_id,
            actor_reference=None,
            action=action,
            details=details,
        )
    )


async def _locked_workspace_members(db: AsyncSession, workspace_id: str):
    """Follow the lifecycle order: Workspace, then Memberships by user ID."""
    workspace = await db.scalar(
        select(Workspace)
        .where(Workspace.id == workspace_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if workspace is None or workspace.status == "deleted":
        raise _not_found()
    members = (
        await db.scalars(
            select(WorkspaceMembership)
            .where(WorkspaceMembership.workspace_id == workspace_id)
            .order_by(WorkspaceMembership.user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    return workspace, {member.user_id: member for member in members}


async def _lock_active_users(
    db: AsyncSession, user_ids: set[str], *, read_only: bool = False
) -> set[str]:
    if not user_ids:
        return set()
    return set(
        (
            await db.scalars(
                select(User.id)
                .where(User.id.in_(sorted(user_ids)), User.is_active.is_(True))
                .order_by(User.id)
                .with_for_update(read=read_only)
            )
        ).all()
    )


async def _lock_current_repository(
    db: AsyncSession,
    repository_id: str,
    resource_owner_id: str,
    *,
    read_only: bool = False,
):
    """Revalidate current Profile ownership and lock the resource identity."""
    result = await db.execute(
        select(
            User.id.label("user_id"),
            User.is_active.label("owner_active"),
            Profile.id.label("profile_id"),
            Repository.id.label("repository_id"),
            Repository.profile_id.label("repository_profile_id"),
            Repository.full_name.label("repository_name"),
        )
        .select_from(User)
        .join(Profile, Profile.user_id == User.id)
        .join(Repository, Repository.profile_id == Profile.id)
        .where(User.id == resource_owner_id, Repository.id == repository_id)
        .with_for_update(
            read=read_only,
            of=(User, Profile, Repository),
        )
        .execution_options(populate_existing=True)
    )
    return result.one_or_none()


async def _lock_revisions(
    db: AsyncSession,
    repository_id: str,
    profile_id: str,
    revision_ids: list[str],
    *,
    read_only: bool = False,
) -> dict[str, str]:
    if not revision_ids:
        return {}
    rows = (
        await db.execute(
            select(RepositoryRevision.id, RepositoryRevision.commit_sha)
            .where(
                RepositoryRevision.id.in_(revision_ids),
                RepositoryRevision.repository_id == repository_id,
                RepositoryRevision.profile_id == profile_id,
            )
            .order_by(RepositoryRevision.id)
            .with_for_update(read=read_only)
        )
    ).all()
    return {row.id: row.commit_sha for row in rows}


async def _lock_publication(
    db: AsyncSession,
    workspace_id: str,
    publication_id: str,
    *,
    read_only: bool = False,
) -> WorkspaceRepositoryPublication:
    publication = await db.scalar(
        select(WorkspaceRepositoryPublication)
        .where(
            WorkspaceRepositoryPublication.workspace_id == workspace_id,
            WorkspaceRepositoryPublication.id == publication_id,
        )
        .with_for_update(read=read_only)
        .execution_options(populate_existing=True)
    )
    if publication is None:
        raise _not_found()
    return publication


async def _lock_pins(
    db: AsyncSession, publication_id: str, *, read_only: bool = False
) -> list[WorkspaceRepositoryRevisionPin]:
    return list(
        (
            await db.scalars(
                select(WorkspaceRepositoryRevisionPin)
                .where(WorkspaceRepositoryRevisionPin.publication_id == publication_id)
                .order_by(WorkspaceRepositoryRevisionPin.revision_id)
                .with_for_update(read=read_only)
                .execution_options(populate_existing=True)
            )
        ).all()
    )


def _active_member(members, user_id: str) -> WorkspaceMembership | None:
    member = members.get(user_id)
    return member if member is not None and member.status == "active" else None


async def request_publication(
    db: AsyncSession,
    actor_id: str | UUID,
    workspace_id: str | UUID,
    repository_id: str | UUID,
    revision_ids: list[str | UUID],
) -> WorkspaceRepositoryPublication:
    """Record explicit resource-owner consent and a fixed, pinned revision set."""
    actor = _uuid(actor_id)
    workspace_key = _uuid(workspace_id)
    repository_key = _uuid(repository_id)
    revisions_requested = [_uuid(value) for value in revision_ids]
    if not revisions_requested or len(revisions_requested) > 100:
        raise _conflict("Select between one and 100 repository revisions")
    if len(set(revisions_requested)) != len(revisions_requested):
        raise _conflict("Duplicate revisions are not allowed")

    workspace, members = await _locked_workspace_members(db, workspace_key)
    if workspace.status != "active":
        raise _not_found()
    owner_membership = _active_member(members, actor)
    if owner_membership is None:
        raise _not_found()

    resource = await _lock_current_repository(db, repository_key, actor)
    if resource is None or not resource.owner_active:
        raise _not_found()
    profile_id = str(resource.profile_id)
    if resource.repository_id != repository_key or resource.repository_profile_id != profile_id:
        raise _not_found()

    revision_sha = await _lock_revisions(db, repository_key, profile_id, revisions_requested)
    if len(revision_sha) != len(revisions_requested):
        raise _not_found()
    existing = await db.scalar(
        select(WorkspaceRepositoryPublication.id)
        .where(
            WorkspaceRepositoryPublication.workspace_id == workspace_key,
            WorkspaceRepositoryPublication.repository_id == repository_key,
            WorkspaceRepositoryPublication.status.in_(("pending", "active")),
        )
        .with_for_update()
    )
    if existing is not None:
        raise _conflict("A pending or active publication already exists")

    now = datetime.now(UTC)
    publication = WorkspaceRepositoryPublication(
        workspace_id=workspace_key,
        repository_id=repository_key,
        profile_id=profile_id,
        resource_owner_id=actor,
        published_by_user_id=actor,
        status="pending",
        consented_at=now,
    )
    db.add(publication)
    await db.flush()
    for revision_id in sorted(revisions_requested):
        db.add(
            WorkspaceRepositoryRevisionPin(
                publication_id=publication.id,
                revision_id=revision_id,
                workspace_id=workspace_key,
                repository_id=repository_key,
                profile_id=profile_id,
            )
        )
        _audit(
            db,
            workspace_key,
            actor,
            "repository_revision_pinned",
            target_id=publication.id,
            repository_id=repository_key,
            revision_id=revision_id,
            commit_sha=revision_sha[revision_id],
        )
    _audit(
        db,
        workspace_key,
        actor,
        "repository_publication_requested",
        target_id=publication.id,
        repository_id=repository_key,
        profile_id=profile_id,
        before={"status": None},
        after={"status": "pending"},
        revision_ids=sorted(revisions_requested),
    )
    _audit(
        db,
        workspace_key,
        actor,
        "repository_publication_consented",
        target_id=publication.id,
        repository_id=repository_key,
        profile_id=profile_id,
        consented_at=now.isoformat(),
    )
    await db.flush()
    return publication


async def pending_approvals(
    db: AsyncSession,
    actor_id: str | UUID,
    workspace_id: str | UUID,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Return a minimal approval queue only to current active workspace Owners."""
    actor = _uuid(actor_id)
    workspace_key = _uuid(workspace_id)
    workspace, members = await _locked_workspace_members(db, workspace_key)
    if workspace.status != "active":
        raise _not_found()
    owner = _active_member(members, actor)
    active = await _lock_active_users(db, {actor}, read_only=True)
    if actor not in active or owner is None or owner.role != WorkspaceRole.OWNER.value:
        raise _not_found()

    active_owner_ids = sorted(
        user_id for user_id, member in members.items() if member.status == "active"
    )
    if not active_owner_ids:
        return []
    records = (
        await db.execute(
            select(WorkspaceRepositoryPublication, Repository.full_name)
            .join(
                Repository,
                (Repository.id == WorkspaceRepositoryPublication.repository_id)
                & (Repository.profile_id == WorkspaceRepositoryPublication.profile_id),
            )
            .join(
                Profile,
                (Profile.id == WorkspaceRepositoryPublication.profile_id)
                & (Profile.user_id == WorkspaceRepositoryPublication.resource_owner_id),
            )
            .join(User, User.id == Profile.user_id)
            .where(
                WorkspaceRepositoryPublication.workspace_id == workspace_key,
                WorkspaceRepositoryPublication.status == "pending",
                WorkspaceRepositoryPublication.resource_owner_id.in_(active_owner_ids),
                User.is_active.is_(True),
            )
            .order_by(
                WorkspaceRepositoryPublication.created_at,
                WorkspaceRepositoryPublication.id,
            )
            .offset(offset)
            .limit(limit)
            .with_for_update(read=True, of=(WorkspaceRepositoryPublication,))
        )
    ).all()
    publication_ids = [row[0].id for row in records]
    revisions_by_publication: dict[str, list[dict[str, str]]] = {
        publication_id: [] for publication_id in publication_ids
    }
    if publication_ids:
        pins = (
            await db.execute(
                select(
                    WorkspaceRepositoryRevisionPin.publication_id,
                    RepositoryRevision.id,
                    RepositoryRevision.commit_sha,
                )
                .join(
                    RepositoryRevision,
                    (RepositoryRevision.id == WorkspaceRepositoryRevisionPin.revision_id)
                    & (
                        RepositoryRevision.repository_id
                        == WorkspaceRepositoryRevisionPin.repository_id
                    )
                    & (RepositoryRevision.profile_id == WorkspaceRepositoryRevisionPin.profile_id),
                )
                .where(WorkspaceRepositoryRevisionPin.publication_id.in_(publication_ids))
                .order_by(
                    WorkspaceRepositoryRevisionPin.publication_id,
                    RepositoryRevision.id,
                )
            )
        ).all()
        for publication_id, revision_id, commit_sha in pins:
            revisions_by_publication[publication_id].append(
                {"revision_id": revision_id, "commit_sha": commit_sha}
            )
    return [
        {
            "id": publication.id,
            "workspace_id": publication.workspace_id,
            "repository_id": publication.repository_id,
            "repository_name": repository_name,
            "resource_owner_id": publication.resource_owner_id,
            "status": publication.status,
            "created_at": publication.created_at,
            "revisions": revisions_by_publication[publication.id],
        }
        for publication, repository_name in records
    ]


async def approve_publication(
    db: AsyncSession,
    actor_id: str | UUID,
    workspace_id: str | UUID,
    publication_id: str | UUID,
) -> WorkspaceRepositoryPublication:
    """Approve a pending consented publication as its active Workspace Owner."""
    actor = _uuid(actor_id)
    workspace_key = _uuid(workspace_id)
    publication_key = _uuid(publication_id)
    workspace, members = await _locked_workspace_members(db, workspace_key)
    if workspace.status != "active":
        raise _not_found()
    membership = _active_member(members, actor)
    if membership is None or membership.role != WorkspaceRole.OWNER.value:
        raise _not_found()
    publication = await _lock_publication(db, workspace_key, publication_key)
    if publication.status != "pending" or publication.consented_at is None:
        raise _conflict("Only a pending, consented publication can be approved")
    resource_owner_id = publication.resource_owner_id
    owner_member = _active_member(members, resource_owner_id)
    active = await _lock_active_users(db, {actor, resource_owner_id})
    if actor not in active:
        raise _not_found()
    if owner_member is None or resource_owner_id not in active:
        raise _conflict("The resource owner must remain active in the workspace")

    resource = await _lock_current_repository(db, publication.repository_id, resource_owner_id)
    if resource is None or not resource.owner_active:
        raise _conflict("The resource owner must still own an active account and repository")
    if (
        not resource.owner_active
        or resource.profile_id != publication.profile_id
        or resource.repository_id != publication.repository_id
        or resource.repository_profile_id != publication.profile_id
        or publication.published_by_user_id != resource_owner_id
    ):
        raise _conflict("Publication ownership is no longer valid")

    pins = await _lock_pins(db, publication.id, read_only=True)
    if not pins:
        raise _conflict("Publication must contain at least one selected revision")
    if any(
        pin.workspace_id != workspace_key
        or pin.repository_id != publication.repository_id
        or pin.profile_id != publication.profile_id
        for pin in pins
    ):
        raise _conflict("Publication revision scope is inconsistent")
    revision_sha = await _lock_revisions(
        db,
        publication.repository_id,
        publication.profile_id,
        [pin.revision_id for pin in pins],
        read_only=True,
    )
    if len(revision_sha) != len(pins):
        raise _conflict("A selected revision no longer matches the publication")

    now = datetime.now(UTC)
    previous_status = publication.status
    publication.status = "active"
    publication.approved_by_user_id = actor
    publication.approved_at = now
    _audit(
        db,
        workspace_key,
        actor,
        "repository_publication_approved",
        target_id=publication.id,
        repository_id=publication.repository_id,
        resource_owner_id=resource_owner_id,
        before={"status": previous_status},
        after={"status": "active"},
        revision_ids=sorted(revision_sha),
    )
    await db.flush()
    return publication


async def revoke_publication(
    db: AsyncSession,
    actor_id: str | UUID,
    workspace_id: str | UUID,
    publication_id: str | UUID,
) -> WorkspaceRepositoryPublication:
    """Immediately revoke as the current resource owner or an active Owner.

    Repeated revocation is idempotent and creates no duplicate audit event.
    Revision pins remain untouched for audit and historical integrity.
    """
    actor = _uuid(actor_id)
    workspace_key = _uuid(workspace_id)
    publication_key = _uuid(publication_id)
    workspace, members = await _locked_workspace_members(db, workspace_key)
    if actor not in await _lock_active_users(db, {actor}, read_only=True):
        raise _not_found()
    publication = await _lock_publication(db, workspace_key, publication_key)
    owner_member = _active_member(members, actor)
    is_workspace_owner = (
        owner_member is not None
        and owner_member.role == WorkspaceRole.OWNER.value
        and workspace.status in {"active", "suspended"}
    )
    is_resource_owner = actor == publication.resource_owner_id
    if not is_workspace_owner and not is_resource_owner:
        raise _not_found()

    resource = await _lock_current_repository(
        db, publication.repository_id, publication.resource_owner_id, read_only=True
    )
    if is_resource_owner and (
        resource is None or str(resource.user_id) != publication.resource_owner_id
    ):
        raise _not_found()
    # Workspace Owners may revoke a stale publication even if ownership records
    # are no longer readable; no new access is granted by revocation.

    if publication.status == "revoked":
        return publication
    if publication.status not in {"pending", "active"}:
        raise _conflict("Publication cannot be revoked from its current state")
    pins = await _lock_pins(db, publication.id, read_only=True)
    previous_status = publication.status
    now = datetime.now(UTC)
    publication.status = "revoked"
    publication.revoked_by_user_id = actor
    publication.revoked_at = now
    _audit(
        db,
        workspace_key,
        actor,
        "repository_publication_revoked",
        target_id=publication.id,
        repository_id=publication.repository_id,
        resource_owner_id=publication.resource_owner_id,
        before={"status": previous_status},
        after={"status": "revoked"},
        revision_ids=[pin.revision_id for pin in pins],
    )
    await db.flush()
    return publication


@dataclass(frozen=True, slots=True)
class CanonicalPublishedSource:
    """Exact source projection for internal, non-HTTP consumers only."""

    workspace_id: str
    publication_id: str
    repository_id: str
    profile_id: str
    revision_id: str
    commit_sha: str
    source_id: str
    path: str
    source_type: str
    content_hash: str | None
    text: str | None


async def _has_canonical_audit_provenance(
    db: AsyncSession,
    publication: WorkspaceRepositoryPublication,
    revision_id: str,
    commit_sha: str,
) -> bool:
    events = (
        await db.scalars(
            select(WorkspaceAuditEvent).where(
                WorkspaceAuditEvent.workspace_id == publication.workspace_id,
                WorkspaceAuditEvent.action.in_(
                    {
                        "repository_publication_consented",
                        "repository_publication_approved",
                        "repository_revision_pinned",
                    }
                ),
                WorkspaceAuditEvent.actor_kind == "user",
            )
        )
    ).all()
    has_consent = False
    has_approval = False
    has_pin = False
    for event in events:
        details = event.details if isinstance(event.details, dict) else {}
        if details.get("target_id") != publication.id:
            continue
        if (
            event.action == "repository_publication_consented"
            and event.actor_id == publication.resource_owner_id
            and details.get("repository_id") == publication.repository_id
        ):
            has_consent = True
        elif (
            event.action == "repository_publication_approved"
            and event.actor_id == publication.approved_by_user_id
            and event.actor_id is not None
            and details.get("after") == {"status": "active"}
        ):
            has_approval = True
        elif (
            event.action == "repository_revision_pinned"
            and event.actor_id == publication.resource_owner_id
            and details.get("revision_id") == revision_id
            and details.get("commit_sha") == commit_sha
        ):
            has_pin = True
    return has_consent and has_approval and has_pin


async def read_canonical_source(
    db: AsyncSession,
    actor_id: str | UUID,
    *,
    workspace_id: str | UUID,
    publication_id: str | UUID,
    repository_id: str | UUID,
    revision_id: str | UUID,
    source_id: str | UUID,
) -> CanonicalPublishedSource:
    """Read one exact pinned canonical source for an internal caller.

    This function is intentionally not wired to a route. It locks the mutable
    authorization rows in lifecycle order so concurrent membership revocation,
    suspension, publication revocation, or account deactivation cannot race the
    authorization decision. It never falls back to unscoped repository reads.
    """
    actor = _uuid(actor_id)
    workspace_key = _uuid(workspace_id)
    publication_key = _uuid(publication_id)
    repository_key = _uuid(repository_id)
    revision_key = _uuid(revision_id)
    source_key = _uuid(source_id)
    workspace, members = await _locked_workspace_members(db, workspace_key)
    if workspace.status != "active":
        raise _not_found()
    membership = _active_member(members, actor)
    if membership is None or actor not in await _lock_active_users(db, {actor}, read_only=True):
        raise _not_found()

    publication = await _lock_publication(db, workspace_key, publication_key, read_only=True)
    if publication.status != "active" or publication.repository_id != repository_key:
        raise _not_found()
    resource_owner_membership = _active_member(members, publication.resource_owner_id)
    if resource_owner_membership is None:
        raise _not_found()
    owner_resource = await _lock_current_repository(
        db, repository_key, publication.resource_owner_id, read_only=True
    )
    if owner_resource is None or not owner_resource.owner_active:
        raise _not_found()
    if (
        not owner_resource.owner_active
        or owner_resource.profile_id != publication.profile_id
        or owner_resource.repository_id != repository_key
        or owner_resource.repository_profile_id != publication.profile_id
    ):
        raise _not_found()
    profile_id = str(owner_resource.profile_id)

    revision_sha = await _lock_revisions(
        db,
        repository_key,
        profile_id,
        [revision_key],
        read_only=True,
    )
    if revision_key not in revision_sha:
        raise _not_found()
    pins = await _lock_pins(db, publication.id, read_only=True)
    if not any(
        pin.revision_id == revision_key
        and pin.workspace_id == workspace_key
        and pin.repository_id == repository_key
        and pin.profile_id == profile_id
        for pin in pins
    ):
        raise _not_found()

    candidate = await _validate_workspace_publication_candidate(
        db,
        actor,
        WorkspacePublicationScope(
            workspace_key,
            repository_key,
            publication_key,
            revision_key,
        ),
        ResourcePermission.EVIDENCE_READ,
    )
    if candidate.profile_id != profile_id:
        raise _not_found()
    if not await _has_canonical_audit_provenance(
        db, publication, revision_key, revision_sha[revision_key]
    ):
        raise _not_found()

    source = await db.scalar(
        select(IngestedSource)
        .where(
            IngestedSource.id == source_key,
            IngestedSource.profile_id == profile_id,
            IngestedSource.revision_id == revision_key,
            IngestedSource.source_type == "repo",
            IngestedSource.path.is_not(None),
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if source is None:
        raise _not_found()
    return CanonicalPublishedSource(
        workspace_id=workspace_key,
        publication_id=publication_key,
        repository_id=repository_key,
        profile_id=profile_id,
        revision_id=revision_key,
        commit_sha=revision_sha[revision_key],
        source_id=source.id,
        path=source.path,
        source_type=source.source_type,
        content_hash=source.content_hash,
        text=source.text,
    )
