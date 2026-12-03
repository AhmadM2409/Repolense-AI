"""Metadata-only publication lifecycle endpoints; never return source content."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from api.middleware.auth import get_current_user
from core.database import get_db
from core.models.user import User
from core.services import workspace_publication as publications

router = APIRouter(prefix="/workspaces", tags=["workspace publications"])
Actor = Annotated[User, Depends(get_current_user)]
Database = Annotated[AsyncSession, Depends(get_db)]


class PublicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository_id: UUID
    revision_ids: list[UUID] = Field(min_length=1, max_length=100)

    @field_validator("revision_ids")
    @classmethod
    def unique_revision_ids(cls, values: list[UUID]) -> list[UUID]:
        if len(set(values)) != len(values):
            raise ValueError("revision_ids must be unique")
        return values


class PublicationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    workspace_id: UUID
    repository_id: UUID
    status: Literal["pending", "active", "revoked"]
    consented_at: datetime
    approved_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime


class SelectedRevisionView(BaseModel):
    revision_id: UUID
    commit_sha: str


class PendingPublicationView(BaseModel):
    id: UUID
    workspace_id: UUID
    repository_id: UUID
    repository_name: str
    resource_owner_id: UUID
    status: Literal["pending"]
    created_at: datetime
    revisions: list[SelectedRevisionView]


@router.post("/{workspace_id}/publications", response_model=PublicationView, status_code=201)
async def request_publication(
    workspace_id: UUID,
    payload: PublicationRequest,
    actor: Actor,
    db: Database,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    publication = await publications.request_publication(
        db,
        actor.id,
        workspace_id,
        payload.repository_id,
        payload.revision_ids,
    )
    await db.commit()
    return publication


@router.get(
    "/{workspace_id}/publications/pending",
    response_model=list[PendingPublicationView],
)
async def pending_publications(
    workspace_id: UUID,
    actor: Actor,
    db: Database,
    response: Response,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0, le=10000),
):
    response.headers["Cache-Control"] = "no-store"
    try:
        return await publications.pending_approvals(
            db, actor.id, workspace_id, limit=limit, offset=offset
        )
    finally:
        await db.rollback()


@router.post(
    "/{workspace_id}/publications/{publication_id}/approve",
    response_model=PublicationView,
)
async def approve_publication(
    workspace_id: UUID,
    publication_id: UUID,
    actor: Actor,
    db: Database,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    publication = await publications.approve_publication(db, actor.id, workspace_id, publication_id)
    await db.commit()
    return publication


@router.post(
    "/{workspace_id}/publications/{publication_id}/revoke",
    response_model=PublicationView,
)
async def revoke_publication(
    workspace_id: UUID,
    publication_id: UUID,
    actor: Actor,
    db: Database,
    response: Response,
):
    response.headers["Cache-Control"] = "no-store"
    publication = await publications.revoke_publication(db, actor.id, workspace_id, publication_id)
    await db.commit()
    return publication
