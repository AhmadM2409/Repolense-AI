"""Workspace metadata and lifecycle endpoints."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from core.database import get_db
from core.models.user import User
from core.services import workspace_lifecycle as lifecycle

router = APIRouter(prefix="/workspaces", tags=["workspaces"])
Actor = Annotated[User, Depends(get_current_user)]
Database = Annotated[AsyncSession, Depends(get_db)]


class WorkspaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class WorkspaceView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    status: str
    is_default: bool


class MembershipView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    user_id: UUID
    role: str
    status: str


class WorkspaceEntry(BaseModel):
    workspace: WorkspaceView
    membership: MembershipView


class PendingWorkspaceMetadata(BaseModel):
    id: UUID
    name: str


class PendingMembershipMetadata(BaseModel):
    id: UUID
    role: str
    status: str
    created_at: datetime


class PendingWorkspaceEntry(BaseModel):
    workspace: PendingWorkspaceMetadata
    membership: PendingMembershipMetadata


class RecoveryWorkspaceEntry(BaseModel):
    id: UUID
    name: str
    status: str


class WorkspaceRename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class AuditEventView(BaseModel):
    event_type: str
    timestamp: datetime
    actor_identifier: UUID | None
    actor_kind: Literal["user", "admin_operator", "system", "legacy_migration"]
    target_identifier: UUID | None
    previous_role: str | None
    new_role: str | None
    previous_status: str | None
    new_status: str | None


class MembershipChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: lifecycle.Role | None = None


@router.post("", response_model=WorkspaceView, status_code=201)
async def create(payload: WorkspaceCreate, actor: Actor, db: Database):
    result = await lifecycle.create(db, actor.id, payload.name)
    await db.commit()
    return result


@router.get(
    "", response_model=list[WorkspaceEntry | PendingWorkspaceEntry | RecoveryWorkspaceEntry]
)
async def list_workspaces(actor: Actor, db: Database):
    entries = []
    for workspace, membership in await lifecycle.visible(db, actor.id):
        if membership.status == "pending":
            entries.append(
                PendingWorkspaceEntry(
                    workspace=PendingWorkspaceMetadata(id=workspace.id, name=workspace.name),
                    membership=PendingMembershipMetadata(
                        id=membership.id,
                        role=membership.role,
                        status=membership.status,
                        created_at=membership.created_at,
                    ),
                )
            )
        elif workspace.status == "suspended":
            entries.append(
                RecoveryWorkspaceEntry(
                    id=workspace.id, name=workspace.name, status=workspace.status
                )
            )
        else:
            entries.append(WorkspaceEntry(workspace=workspace, membership=membership))
    return entries


@router.get(
    "/{workspace_id}",
    response_model=WorkspaceEntry | PendingWorkspaceEntry | RecoveryWorkspaceEntry,
)
async def get_workspace(workspace_id: UUID, actor: Actor, db: Database):
    rows = await lifecycle.visible(db, actor.id, str(workspace_id))
    if not rows:
        raise lifecycle._missing()
    workspace, membership = rows[0]
    if membership.status == "pending":
        return PendingWorkspaceEntry(
            workspace=PendingWorkspaceMetadata(id=workspace.id, name=workspace.name),
            membership=PendingMembershipMetadata(
                id=membership.id,
                role=membership.role,
                status=membership.status,
                created_at=membership.created_at,
            ),
        )
    if workspace.status == "suspended":
        return RecoveryWorkspaceEntry(id=workspace.id, name=workspace.name, status=workspace.status)
    return WorkspaceEntry(workspace=workspace, membership=membership)


@router.patch("/{workspace_id}", response_model=WorkspaceView)
async def rename_workspace(
    workspace_id: UUID, payload: WorkspaceRename, actor: Actor, db: Database
):
    result = await lifecycle.rename(db, actor.id, str(workspace_id), payload.name)
    await db.commit()
    return result


@router.post("/{workspace_id}/suspend", response_model=WorkspaceView)
async def suspend(workspace_id: UUID, actor: Actor, db: Database):
    result = await lifecycle.suspend(db, actor.id, str(workspace_id))
    await db.commit()
    return result


@router.get("/{workspace_id}/members", response_model=list[MembershipView])
async def members(workspace_id: UUID, actor: Actor, db: Database):
    return await lifecycle.roster(db, actor.id, str(workspace_id))


@router.get("/{workspace_id}/audit", response_model=list[AuditEventView])
async def audit_history(workspace_id: UUID, actor: Actor, db: Database):
    return await lifecycle.audit_history(db, actor.id, str(workspace_id))


@router.post("/{workspace_id}/members/{user_id}/{action}", response_model=MembershipView)
async def change_member(
    workspace_id: UUID,
    user_id: UUID,
    action: lifecycle.Action,
    actor: Actor,
    db: Database,
    payload: MembershipChange | None = None,
):
    result = await lifecycle.change_member(
        db,
        actor.id,
        str(workspace_id),
        str(user_id),
        action,
        payload.role if payload else None,
    )
    await db.commit()
    return result
