"""Workspace and membership persistence; no shared authorization is granted here."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base

if TYPE_CHECKING:
    from core.models.profile import Profile
    from core.models.user import User


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    is_default: Mapped[bool] = mapped_column(
        nullable=False, default=False, server_default=text("false")
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active", server_default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    memberships: Mapped[list["WorkspaceMembership"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    profile_associations: Mapped[list["WorkspaceProfile"]] = relationship(
        back_populates="workspace",
        cascade="all, delete-orphan",
        foreign_keys="WorkspaceProfile.workspace_id",
    )

    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 120", name="ck_workspace_name"),
        CheckConstraint("status IN ('active','suspended','deleted')", name="ck_workspace_status"),
        CheckConstraint(
            "(status = 'deleted') = (deleted_at IS NOT NULL)", name="ck_workspace_deleted_at"
        ),
        UniqueConstraint("id", "created_by", name="uq_workspace_id_creator"),
        Index(
            "uq_workspace_default_owner",
            "created_by",
            unique=True,
            postgresql_where=text("is_default"),
        ),
        Index("ix_workspace_status_created", "status", "created_at"),
    )


class WorkspaceMembership(Base):
    __tablename__ = "workspace_memberships"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    workspace_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active", server_default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    workspace: Mapped[Workspace] = relationship(back_populates="memberships")
    user: Mapped["User"] = relationship(back_populates="workspace_memberships")

    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_workspace_member"),
        CheckConstraint(
            "role IN ('owner','administrator','maintainer','viewer')",
            name="ck_workspace_member_role",
        ),
        CheckConstraint(
            "status IN ('pending','active','suspended','removed')",
            name="ck_workspace_member_status",
        ),
        CheckConstraint(
            "(status = 'removed') = (removed_at IS NOT NULL)", name="ck_workspace_member_removed_at"
        ),
        Index("ix_workspace_membership_user_status", "user_id", "status", "workspace_id"),
        Index("ix_workspace_membership_workspace_role", "workspace_id", "status", "role"),
    )


class WorkspaceProfile(Base):
    __tablename__ = "workspace_profiles"

    workspace_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    profile_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    user_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    workspace: Mapped[Workspace] = relationship(
        back_populates="profile_associations", foreign_keys=[workspace_id]
    )
    profile: Mapped["Profile"] = relationship(
        back_populates="workspace_association", foreign_keys=[profile_id, user_id]
    )

    __table_args__ = (
        UniqueConstraint("profile_id", name="uq_workspace_profile_one_workspace"),
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspaces.id", "workspaces.created_by"],
            ondelete="CASCADE",
            name="fk_workspace_profile_creator",
        ),
        ForeignKeyConstraint(
            ["profile_id", "user_id"],
            ["profiles.id", "profiles.user_id"],
            ondelete="CASCADE",
            name="fk_workspace_profile_profile_owner",
        ),
        Index("ix_workspace_profiles_user", "user_id", "profile_id"),
    )


class WorkspaceAuditEvent(Base):
    __tablename__ = "workspace_audit_events"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    workspace_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False
    )
    actor_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="user", server_default="user"
    )
    actor_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False))
    actor_reference: Mapped[str | None] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[dict] = mapped_column(JSONB().with_variant(JSON(), "sqlite"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint(
            "actor_kind IN ('user','admin_operator','system','legacy_migration')",
            name="ck_workspace_audit_actor_kind",
        ),
        CheckConstraint(
            "(actor_kind = 'user' AND actor_id IS NOT NULL AND actor_reference IS NULL) OR "
            "(actor_kind IN ('admin_operator','system','legacy_migration') "
            "AND actor_id IS NULL AND actor_reference IS NOT NULL)",
            name="ck_workspace_audit_actor_identity",
        ),
        Index("ix_workspace_audit_history", "workspace_id", "created_at", "id"),
    )
