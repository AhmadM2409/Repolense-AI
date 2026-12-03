"""Workspace publication and immutable revision-pin persistence."""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base


class WorkspaceRepositoryPublication(Base):
    """A consented, workspace-scoped publication of selected revisions."""

    __tablename__ = "workspace_repository_publications"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    workspace_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    repository_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    profile_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    resource_owner_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    published_by_user_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    approved_by_user_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False))
    revoked_by_user_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False))
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    consented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=text("now()"),
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["repository_id", "profile_id"],
            ["repositories.id", "repositories.profile_id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_repository_profile",
        ),
        ForeignKeyConstraint(
            ["profile_id", "resource_owner_id"],
            ["profiles.id", "profiles.user_id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_profile_owner",
        ),
        ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_workspace",
        ),
        ForeignKeyConstraint(
            ["published_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_publisher",
        ),
        ForeignKeyConstraint(
            ["approved_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_approver",
        ),
        ForeignKeyConstraint(
            ["revoked_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_revoker",
        ),
        UniqueConstraint(
            "id",
            "workspace_id",
            "repository_id",
            "profile_id",
            name="uq_workspace_publication_scope",
        ),
        CheckConstraint(
            "published_by_user_id = resource_owner_id",
            name="ck_workspace_publication_owner_published",
        ),
        CheckConstraint(
            "status IN ('pending','active','revoked')",
            name="ck_workspace_publication_status",
        ),
        CheckConstraint(
            "(status = 'pending' AND approved_by_user_id IS NULL AND approved_at IS NULL "
            "AND revoked_by_user_id IS NULL AND revoked_at IS NULL) OR "
            "(status = 'active' AND approved_by_user_id IS NOT NULL AND approved_at IS NOT NULL "
            "AND revoked_by_user_id IS NULL AND revoked_at IS NULL) OR "
            "(status = 'revoked' AND revoked_by_user_id IS NOT NULL AND revoked_at IS NOT NULL "
            "AND ((approved_by_user_id IS NULL) = (approved_at IS NULL)))",
            name="ck_workspace_publication_lifecycle",
        ),
        Index(
            "uq_workspace_publication_open_repo",
            "workspace_id",
            "repository_id",
            unique=True,
            postgresql_where=text("status IN ('pending','active')"),
        ),
        Index("ix_workspace_publication_status", "workspace_id", "status", "created_at"),
        Index("ix_workspace_publication_repository", "repository_id", "profile_id", "status"),
        Index("ix_workspace_publication_owner", "resource_owner_id", "status"),
        Index("ix_workspace_publication_approver", "approved_by_user_id", "status"),
    )


class WorkspaceRepositoryRevisionPin(Base):
    """An immutable reference to one exact repository revision in a publication."""

    __tablename__ = "workspace_repository_revision_pins"

    publication_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    revision_id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    repository_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    profile_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["publication_id", "workspace_id", "repository_id", "profile_id"],
            [
                "workspace_repository_publications.id",
                "workspace_repository_publications.workspace_id",
                "workspace_repository_publications.repository_id",
                "workspace_repository_publications.profile_id",
            ],
            ondelete="RESTRICT",
            name="fk_workspace_revision_pin_publication_scope",
        ),
        ForeignKeyConstraint(
            ["revision_id", "repository_id", "profile_id"],
            [
                "repository_revisions.id",
                "repository_revisions.repository_id",
                "repository_revisions.profile_id",
            ],
            ondelete="RESTRICT",
            name="fk_workspace_revision_pin_revision_scope",
        ),
        UniqueConstraint(
            "workspace_id",
            "repository_id",
            "revision_id",
            name="uq_workspace_repository_revision_pin",
        ),
        UniqueConstraint(
            "publication_id",
            "workspace_id",
            "repository_id",
            "profile_id",
            "revision_id",
            name="uq_workspace_pin_full_scope",
        ),
        Index("ix_workspace_revision_pin_lookup", "workspace_id", "revision_id", "repository_id"),
    )
