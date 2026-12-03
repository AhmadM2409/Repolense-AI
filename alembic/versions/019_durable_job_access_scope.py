"""Persist immutable personal/workspace authorization context for Review jobs."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import context, op

revision = "019"
down_revision = "018"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()
    if not context.is_offline_mode():
        invalid_profiles = bind.scalar(
            sa.text(
                "SELECT count(*) FROM reviews r LEFT JOIN profiles p ON p.id = r.profile_id "
                "WHERE p.id IS NULL"
            )
        )
        invalid_investigations = bind.scalar(
            sa.text(
                "SELECT count(*) FROM investigations i "
                "JOIN reviews r ON r.id = i.id "
                "JOIN profiles p ON p.id = r.profile_id "
                "LEFT JOIN repository_revisions rr ON rr.id = i.revision_id "
                "WHERE i.owner_id <> p.user_id OR i.profile_id <> r.profile_id "
                "OR i.revision_id <> r.revision_id OR rr.id IS NULL "
                "OR rr.profile_id <> i.profile_id OR rr.repository_id <> i.repository_id"
            )
        )
        if invalid_profiles or invalid_investigations:
            raise RuntimeError(
                "job scope backfill cannot prove personal ownership; repair the inconsistent "
                "job/profile/investigation rows before upgrading"
            )

    op.create_unique_constraint(
        "uq_workspace_pin_full_scope",
        "workspace_repository_revision_pins",
        ["publication_id", "workspace_id", "repository_id", "profile_id", "revision_id"],
    )
    op.add_column(
        "reviews",
        sa.Column("scope_kind", sa.String(16), server_default="personal", nullable=False),
    )
    op.add_column(
        "reviews", sa.Column("submitted_by_user_id", postgresql.UUID(as_uuid=False), nullable=True)
    )
    op.add_column(
        "reviews",
        sa.Column("personal_owner_user_id", postgresql.UUID(as_uuid=False), nullable=True),
    )
    op.add_column(
        "reviews", sa.Column("workspace_id", postgresql.UUID(as_uuid=False), nullable=True)
    )
    op.add_column(
        "reviews", sa.Column("publication_id", postgresql.UUID(as_uuid=False), nullable=True)
    )
    op.add_column(
        "reviews", sa.Column("scope_repository_id", postgresql.UUID(as_uuid=False), nullable=True)
    )

    # No inference is made from workspace/profile memberships or publications.
    # Every historical queue row remains personal and retains its original IDs.
    op.execute(
        "UPDATE reviews AS r SET submitted_by_user_id = p.user_id, "
        "personal_owner_user_id = p.user_id FROM profiles AS p WHERE p.id = r.profile_id"
    )
    op.execute(
        "UPDATE reviews AS r SET scope_repository_id = rr.repository_id "
        "FROM repository_revisions AS rr WHERE r.revision_id = rr.id "
        "AND r.profile_id = rr.profile_id"
    )
    op.alter_column("reviews", "submitted_by_user_id", nullable=False)
    op.create_foreign_key(
        "fk_review_job_submitter",
        "reviews",
        "users",
        ["submitted_by_user_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.create_check_constraint(
        "ck_review_job_scope",
        "reviews",
        "(scope_kind = 'personal' AND personal_owner_user_id IS NOT NULL "
        "AND submitted_by_user_id = personal_owner_user_id AND workspace_id IS NULL "
        "AND publication_id IS NULL "
        "AND ((revision_id IS NULL AND scope_repository_id IS NULL) OR "
        "(revision_id IS NOT NULL AND scope_repository_id IS NOT NULL))) OR "
        "(scope_kind = 'workspace' AND personal_owner_user_id IS NULL "
        "AND workspace_id IS NOT NULL AND publication_id IS NOT NULL "
        "AND scope_repository_id IS NOT NULL AND revision_id IS NOT NULL "
        "AND job_type <> 'github_ingestion')",
    )
    op.create_foreign_key(
        "fk_review_scope_revision_repository",
        "reviews",
        "repository_revisions",
        ["revision_id", "scope_repository_id", "profile_id"],
        ["id", "repository_id", "profile_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_review_workspace_submitter_membership",
        "reviews",
        "workspace_memberships",
        ["workspace_id", "submitted_by_user_id"],
        ["workspace_id", "user_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_review_workspace_pinned_revision",
        "reviews",
        "workspace_repository_revision_pins",
        ["publication_id", "workspace_id", "scope_repository_id", "profile_id", "revision_id"],
        ["publication_id", "workspace_id", "repository_id", "profile_id", "revision_id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_review_submitter_scope", "reviews", ["id", "submitted_by_user_id"]
    )
    op.create_unique_constraint(
        "uq_review_repository_scope", "reviews", ["id", "scope_repository_id", "profile_id"]
    )
    op.create_foreign_key(
        "fk_investigation_submitter_job",
        "investigations",
        "reviews",
        ["id", "owner_id"],
        ["id", "submitted_by_user_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_investigation_repository_job_scope",
        "investigations",
        "reviews",
        ["id", "repository_id", "profile_id"],
        ["id", "scope_repository_id", "profile_id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_review_job_scope_submitter_status",
        "reviews",
        ["scope_kind", "submitted_by_user_id", "status", "created_at"],
    )
    op.create_index(
        "ix_review_workspace_job_status", "reviews", ["workspace_id", "status", "created_at"]
    )

    op.execute("""
        CREATE FUNCTION guard_review_job_scope() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE profile_owner uuid;
        DECLARE revision_repository uuid;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.scope_kind = 'personal' THEN
                    SELECT user_id INTO profile_owner FROM profiles WHERE id = NEW.profile_id;
                    IF profile_owner IS NOT NULL THEN
                        NEW.submitted_by_user_id := COALESCE(NEW.submitted_by_user_id, profile_owner);
                        NEW.personal_owner_user_id := COALESCE(NEW.personal_owner_user_id, profile_owner);
                        IF NEW.submitted_by_user_id IS DISTINCT FROM profile_owner
                           OR NEW.personal_owner_user_id IS DISTINCT FROM profile_owner THEN
                            RAISE EXCEPTION 'personal job submitter must own the profile at creation'
                                USING ERRCODE = '23514';
                        END IF;
                    END IF;
                    IF NEW.revision_id IS NOT NULL THEN
                        SELECT repository_id INTO revision_repository
                        FROM repository_revisions
                        WHERE id = NEW.revision_id AND profile_id = NEW.profile_id;
                        NEW.scope_repository_id := COALESCE(
                            NEW.scope_repository_id, revision_repository
                        );
                    END IF;
                END IF;
                RETURN NEW;
            END IF;

            IF NEW.profile_id IS DISTINCT FROM OLD.profile_id
               OR NEW.job_type IS DISTINCT FROM OLD.job_type
               OR NEW.scope_kind IS DISTINCT FROM OLD.scope_kind
               OR NEW.submitted_by_user_id IS DISTINCT FROM OLD.submitted_by_user_id
               OR NEW.personal_owner_user_id IS DISTINCT FROM OLD.personal_owner_user_id
               OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id
               OR NEW.publication_id IS DISTINCT FROM OLD.publication_id THEN
                RAISE EXCEPTION 'durable job scope is immutable'
                    USING ERRCODE = '23514';
            END IF;

            IF NEW.revision_id IS DISTINCT FROM OLD.revision_id
               OR NEW.scope_repository_id IS DISTINCT FROM OLD.scope_repository_id THEN
                IF NOT (OLD.scope_kind = 'personal'
                        AND OLD.job_type = 'github_ingestion'
                        AND OLD.revision_id IS NULL
                        AND OLD.scope_repository_id IS NULL
                        AND NEW.revision_id IS NOT NULL
                        AND NEW.scope_repository_id IS NOT NULL
                        AND OLD.status = 'processing'
                        AND OLD.execution_token IS NOT NULL) THEN
                    RAISE EXCEPTION 'durable job revision scope is immutable'
                        USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;
        """)
    op.execute(
        "CREATE TRIGGER guard_review_job_scope_insert_update "
        "BEFORE INSERT OR UPDATE ON reviews FOR EACH ROW EXECUTE FUNCTION guard_review_job_scope()"
    )


def downgrade():
    bind = op.get_bind()
    bind.execute(sa.text("LOCK TABLE reviews IN ACCESS EXCLUSIVE MODE"))
    if bind.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM reviews WHERE scope_kind = 'workspace')")):
        raise RuntimeError(
            "workspace-scoped jobs exist; safe downgrade cannot be proven; "
            "use forward repair or restore a verified backup"
        )

    op.execute("DROP TRIGGER guard_review_job_scope_insert_update ON reviews")
    op.execute("DROP FUNCTION guard_review_job_scope()")
    op.drop_index("ix_review_workspace_job_status", table_name="reviews")
    op.drop_index("ix_review_job_scope_submitter_status", table_name="reviews")
    op.drop_constraint(
        "fk_investigation_repository_job_scope", "investigations", type_="foreignkey"
    )
    op.drop_constraint("fk_investigation_submitter_job", "investigations", type_="foreignkey")
    op.drop_constraint("uq_review_repository_scope", "reviews", type_="unique")
    op.drop_constraint("uq_review_submitter_scope", "reviews", type_="unique")
    op.drop_constraint("fk_review_workspace_pinned_revision", "reviews", type_="foreignkey")
    op.drop_constraint("fk_review_workspace_submitter_membership", "reviews", type_="foreignkey")
    op.drop_constraint("fk_review_scope_revision_repository", "reviews", type_="foreignkey")
    op.drop_constraint("fk_review_job_submitter", "reviews", type_="foreignkey")
    op.drop_constraint("ck_review_job_scope", "reviews", type_="check")
    for column in (
        "scope_repository_id",
        "publication_id",
        "workspace_id",
        "personal_owner_user_id",
        "submitted_by_user_id",
        "scope_kind",
    ):
        op.drop_column("reviews", column)
    op.drop_constraint(
        "uq_workspace_pin_full_scope", "workspace_repository_revision_pins", type_="unique"
    )
