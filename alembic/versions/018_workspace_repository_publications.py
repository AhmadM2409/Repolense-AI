"""Add explicit workspace repository publications and immutable revision pins."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "018"
down_revision = "017"
branch_labels = depends_on = None


def upgrade():
    op.create_unique_constraint(
        "uq_revision_repository_profile_scope",
        "repository_revisions",
        ["id", "repository_id", "profile_id"],
    )
    op.create_table(
        "workspace_repository_publications",
        sa.Column("id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("repository_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("resource_owner_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("published_by_user_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("approved_by_user_id", postgresql.UUID(as_uuid=False), nullable=True),
        sa.Column("revoked_by_user_id", postgresql.UUID(as_uuid=False), nullable=True),
        sa.Column("status", sa.String(16), server_default="pending", nullable=False),
        sa.Column("consented_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_workspace",
        ),
        sa.ForeignKeyConstraint(
            ["repository_id", "profile_id"],
            ["repositories.id", "repositories.profile_id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_repository_profile",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id", "resource_owner_id"],
            ["profiles.id", "profiles.user_id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_profile_owner",
        ),
        sa.ForeignKeyConstraint(
            ["published_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_publisher",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_approver",
        ),
        sa.ForeignKeyConstraint(
            ["revoked_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
            name="fk_workspace_publication_revoker",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "id",
            "workspace_id",
            "repository_id",
            "profile_id",
            name="uq_workspace_publication_scope",
        ),
        sa.CheckConstraint(
            "published_by_user_id = resource_owner_id",
            name="ck_workspace_publication_owner_published",
        ),
        sa.CheckConstraint(
            "status IN ('pending','active','revoked')",
            name="ck_workspace_publication_status",
        ),
        sa.CheckConstraint(
            "(status = 'pending' AND approved_by_user_id IS NULL AND approved_at IS NULL "
            "AND revoked_by_user_id IS NULL AND revoked_at IS NULL) OR "
            "(status = 'active' AND approved_by_user_id IS NOT NULL AND approved_at IS NOT NULL "
            "AND revoked_by_user_id IS NULL AND revoked_at IS NULL) OR "
            "(status = 'revoked' AND revoked_by_user_id IS NOT NULL AND revoked_at IS NOT NULL "
            "AND ((approved_by_user_id IS NULL) = (approved_at IS NULL)))",
            name="ck_workspace_publication_lifecycle",
        ),
    )
    op.create_index(
        "uq_workspace_publication_open_repo",
        "workspace_repository_publications",
        ["workspace_id", "repository_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending','active')"),
    )
    op.create_index(
        "ix_workspace_publication_status",
        "workspace_repository_publications",
        ["workspace_id", "status", "created_at"],
    )
    op.create_index(
        "ix_workspace_publication_repository",
        "workspace_repository_publications",
        ["repository_id", "profile_id", "status"],
    )
    op.create_index(
        "ix_workspace_publication_owner",
        "workspace_repository_publications",
        ["resource_owner_id", "status"],
    )
    op.create_index(
        "ix_workspace_publication_approver",
        "workspace_repository_publications",
        ["approved_by_user_id", "status"],
    )
    op.create_table(
        "workspace_repository_revision_pins",
        sa.Column("publication_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("revision_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("repository_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("profile_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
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
        sa.ForeignKeyConstraint(
            ["revision_id", "repository_id", "profile_id"],
            [
                "repository_revisions.id",
                "repository_revisions.repository_id",
                "repository_revisions.profile_id",
            ],
            ondelete="RESTRICT",
            name="fk_workspace_revision_pin_revision_scope",
        ),
        sa.PrimaryKeyConstraint("publication_id", "revision_id"),
        sa.UniqueConstraint(
            "workspace_id",
            "repository_id",
            "revision_id",
            name="uq_workspace_repository_revision_pin",
        ),
    )
    op.create_index(
        "ix_workspace_revision_pin_lookup",
        "workspace_repository_revision_pins",
        ["workspace_id", "revision_id", "repository_id"],
    )
    op.execute("""
        CREATE FUNCTION guard_workspace_repository_revision_pin() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE publication_status text;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                SELECT status INTO publication_status
                FROM workspace_repository_publications
                WHERE id = NEW.publication_id
                  AND workspace_id = NEW.workspace_id
                  AND repository_id = NEW.repository_id
                  AND profile_id = NEW.profile_id
                FOR UPDATE;
                IF publication_status IS NULL OR publication_status NOT IN ('pending','active') THEN
                    RAISE EXCEPTION 'revision pins require a pending or active publication'
                        USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'workspace repository revision pins are immutable'
                USING ERRCODE = '23514';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER guard_workspace_repository_revision_pin_insert
        BEFORE INSERT ON workspace_repository_revision_pins
        FOR EACH ROW EXECUTE FUNCTION guard_workspace_repository_revision_pin()
    """)
    op.execute("""
        CREATE TRIGGER guard_workspace_repository_revision_pin_update_delete
        BEFORE UPDATE OR DELETE ON workspace_repository_revision_pins
        FOR EACH ROW EXECUTE FUNCTION guard_workspace_repository_revision_pin()
    """)


def downgrade():
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "LOCK TABLE workspace_repository_revision_pins, "
            "workspace_repository_publications IN ACCESS EXCLUSIVE MODE"
        )
    )
    if bind.scalar(sa.text("""
            SELECT EXISTS (SELECT 1 FROM workspace_repository_publications)
                OR EXISTS (SELECT 1 FROM workspace_repository_revision_pins)
        """)):
        raise RuntimeError(
            "workspace publication data exists; safe downgrade cannot be proven; "
            "use forward repair or restore a verified backup"
        )
    op.execute(
        "DROP TRIGGER guard_workspace_repository_revision_pin_update_delete ON workspace_repository_revision_pins"
    )
    op.execute(
        "DROP TRIGGER guard_workspace_repository_revision_pin_insert ON workspace_repository_revision_pins"
    )
    op.execute("DROP FUNCTION guard_workspace_repository_revision_pin()")
    op.drop_index(
        "ix_workspace_revision_pin_lookup", table_name="workspace_repository_revision_pins"
    )
    op.drop_table("workspace_repository_revision_pins")
    op.drop_index(
        "ix_workspace_publication_approver", table_name="workspace_repository_publications"
    )
    op.drop_index("ix_workspace_publication_owner", table_name="workspace_repository_publications")
    op.drop_index(
        "ix_workspace_publication_repository", table_name="workspace_repository_publications"
    )
    op.drop_index("ix_workspace_publication_status", table_name="workspace_repository_publications")
    op.drop_index(
        "uq_workspace_publication_open_repo", table_name="workspace_repository_publications"
    )
    op.drop_table("workspace_repository_publications")
    op.drop_constraint(
        "uq_revision_repository_profile_scope", "repository_revisions", type_="unique"
    )
