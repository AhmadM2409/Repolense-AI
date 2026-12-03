"""Review model for storing portfolio review results."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base

if TYPE_CHECKING:
    from core.models.profile import Profile


class Review(Base):
    """Model for storing portfolio review results and analysis."""

    __tablename__ = "reviews"

    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4())
    )
    profile_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(50), nullable=False, default="pending", server_default="pending"
    )  # "pending", "processing", "complete", "failed"
    sections: Mapped[list[dict] | None] = mapped_column(
        JSON(none_as_null=True), nullable=True
    )  # Structured review output
    overall_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )

    revision_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), nullable=True)
    report_kind: Mapped[str] = mapped_column(
        String(30), nullable=False, default="legacy_unverified", server_default="legacy_unverified"
    )

    job_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="review", server_default="review"
    )
    # Immutable authorization provenance. Workspace scope is schema-supported but
    # no public submission or worker execution path enables it in Phase 3.4F.
    scope_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="personal", server_default="personal"
    )
    submitted_by_user_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    personal_owner_user_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), nullable=True)
    workspace_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), nullable=True)
    publication_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), nullable=True)
    scope_repository_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), nullable=True)
    requested_repository: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ingestion_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    analysis_result: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)

    attempt_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, default=3, server_default="3", nullable=False
    )
    worker_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    execution_token: Mapped[str | None] = mapped_column(String(36), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    progress_stage: Mapped[str] = mapped_column(
        String(64), default="queued", server_default="queued", nullable=False
    )
    progress_pct: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Relationships
    profile: Mapped["Profile"] = relationship(
        "Profile", back_populates="reviews", foreign_keys=[profile_id]
    )

    __table_args__ = (
        CheckConstraint(
            "attempt_count >= 0 AND max_attempts BETWEEN 1 AND 10 AND attempt_count <= max_attempts",
            name="ck_job_attempts",
        ),
        CheckConstraint(
            "progress_pct IS NULL OR progress_pct BETWEEN 0 AND 100", name="ck_job_progress"
        ),
        CheckConstraint(
            "(worker_id IS NULL) = (execution_token IS NULL)", name="ck_job_worker_token"
        ),
        Index("ix_job_claimable", "status", "retry_at", "created_at"),
        Index("ix_job_expired", "status", "lease_expires_at"),
        Index(
            "uq_active_analysis_profile",
            "profile_id",
            unique=True,
            postgresql_where=text(
                "job_type='review' AND report_kind='evidence' AND status IN ('pending','processing')"
            ),
            sqlite_where=text(
                "job_type='review' AND report_kind='evidence' AND status IN ('pending','processing')"
            ),
        ),
        CheckConstraint(
            "job_type IN ('review','github_ingestion','retrieval_index','investigation')",
            name="ck_review_job_type",
        ),
        CheckConstraint(
            "job_type = 'review' OR (requested_repository IS NOT NULL AND sections IS NULL AND overall_score IS NULL)",
            name="ck_ingestion_job",
        ),
        Index(
            "uq_active_ingestion_profile",
            "profile_id",
            unique=True,
            postgresql_where=text(
                "job_type = 'github_ingestion' AND status IN ('pending','processing')"
            ),
            sqlite_where=text(
                "job_type = 'github_ingestion' AND status IN ('pending','processing')"
            ),
        ),
        UniqueConstraint("id", "profile_id", name="uq_review_scope"),
        UniqueConstraint("id", "revision_id", "profile_id", name="uq_review_revision_scope"),
        UniqueConstraint("id", "submitted_by_user_id", name="uq_review_submitter_scope"),
        UniqueConstraint(
            "id", "scope_repository_id", "profile_id", name="uq_review_repository_scope"
        ),
        ForeignKeyConstraint(
            ["submitted_by_user_id"],
            ["users.id"],
            ondelete="CASCADE",
            name="fk_review_job_submitter",
        ),
        ForeignKeyConstraint(
            ["revision_id", "scope_repository_id", "profile_id"],
            [
                "repository_revisions.id",
                "repository_revisions.repository_id",
                "repository_revisions.profile_id",
            ],
            ondelete="CASCADE",
            name="fk_review_scope_revision_repository",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "submitted_by_user_id"],
            ["workspace_memberships.workspace_id", "workspace_memberships.user_id"],
            ondelete="RESTRICT",
            name="fk_review_workspace_submitter_membership",
        ),
        ForeignKeyConstraint(
            ["publication_id", "workspace_id", "scope_repository_id", "profile_id", "revision_id"],
            [
                "workspace_repository_revision_pins.publication_id",
                "workspace_repository_revision_pins.workspace_id",
                "workspace_repository_revision_pins.repository_id",
                "workspace_repository_revision_pins.profile_id",
                "workspace_repository_revision_pins.revision_id",
            ],
            ondelete="RESTRICT",
            name="fk_review_workspace_pinned_revision",
        ),
        CheckConstraint(
            "(scope_kind = 'personal' AND personal_owner_user_id IS NOT NULL "
            "AND submitted_by_user_id = personal_owner_user_id AND workspace_id IS NULL "
            "AND publication_id IS NULL "
            "AND ((revision_id IS NULL AND scope_repository_id IS NULL) OR "
            "(revision_id IS NOT NULL AND scope_repository_id IS NOT NULL))) OR "
            "(scope_kind = 'workspace' AND personal_owner_user_id IS NULL "
            "AND workspace_id IS NOT NULL AND publication_id IS NOT NULL "
            "AND scope_repository_id IS NOT NULL AND revision_id IS NOT NULL "
            "AND job_type <> 'github_ingestion')",
            name="ck_review_job_scope",
        ),
        Index(
            "ix_review_job_scope_submitter_status",
            "scope_kind",
            "submitted_by_user_id",
            "status",
            "created_at",
        ),
        Index("ix_review_workspace_job_status", "workspace_id", "status", "created_at"),
        ForeignKeyConstraint(
            ["revision_id", "profile_id"],
            ["repository_revisions.id", "repository_revisions.profile_id"],
            ondelete="CASCADE",
            name="fk_review_revision_scope",
        ),
        CheckConstraint(
            "status IN ('pending', 'processing', 'complete', 'failed', 'cancelled')",
            name="ck_review_status",
        ),
        CheckConstraint(
            "report_kind IN ('legacy_unverified', 'demo', 'evidence')", name="ck_review_kind"
        ),
        Index("ix_reviews_profile_id", "profile_id"),
        Index("ix_reviews_status", "status"),
        Index("ix_reviews_created_at", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<Review(id={self.id}, profile_id={self.profile_id}, status={self.status})>"


@event.listens_for(Review, "before_insert")
def _initialize_personal_job_scope(_mapper, connection, target):
    """Preserve legacy constructors as owner-scoped jobs with DB-derived identity."""
    if target.scope_kind not in (None, "personal"):
        return
    from core.models.profile import Profile

    owner_id = connection.execute(
        select(Profile.user_id).where(Profile.id == target.profile_id)
    ).scalar_one_or_none()
    if owner_id is None:
        return  # Let the profile FK report the canonical integrity failure.
    target.scope_kind = "personal"
    target.submitted_by_user_id = target.submitted_by_user_id or owner_id
    target.personal_owner_user_id = target.personal_owner_user_id or owner_id
    if target.revision_id is not None and target.scope_repository_id is None:
        from core.models.repository import RepositoryRevision

        target.scope_repository_id = connection.execute(
            select(RepositoryRevision.repository_id).where(
                RepositoryRevision.id == target.revision_id,
                RepositoryRevision.profile_id == target.profile_id,
            )
        ).scalar_one_or_none()
