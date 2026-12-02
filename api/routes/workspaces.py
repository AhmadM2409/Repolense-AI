"""Workspace metadata and lifecycle endpoints."""

from typing import Annotated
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


class MembershipChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: lifecycle.Role | None = None


@router.post("", response_model=WorkspaceView, status_code=201)
async def create(payload: WorkspaceCreate, actor: Actor, db: Database):
    result = await lifecycle.create(db, actor.id, payload.name)
    await db.commit()
    return result


@router.get("", response_model=list[WorkspaceEntry])
async def list_workspaces(actor: Actor, db: Database):
    return [
        WorkspaceEntry(workspace=w, membership=m) for w, m in await lifecycle.visible(db, actor.id)
    ]


@router.get("/{workspace_id}", response_model=WorkspaceEntry)
async def get_workspace(workspace_id: UUID, actor: Actor, db: Database):
    rows = await lifecycle.visible(db, actor.id, str(workspace_id))
    if not rows:
        raise lifecycle._missing()
    workspace, membership = rows[0]
    return WorkspaceEntry(workspace=workspace, membership=membership)


@router.post("/{workspace_id}/suspend", response_model=WorkspaceView)
async def suspend(workspace_id: UUID, actor: Actor, db: Database):
    result = await lifecycle.suspend(db, actor.id, str(workspace_id))
    await db.commit()
    return result


@router.get("/{workspace_id}/members", response_model=list[MembershipView])
async def members(workspace_id: UUID, actor: Actor, db: Database):
    return await lifecycle.roster(db, actor.id, str(workspace_id))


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
