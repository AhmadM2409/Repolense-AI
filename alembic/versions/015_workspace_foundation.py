"""Additive workspace foundation and one-default-workspace-per-user backfill."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "015"
down_revision = "014"
branch_labels = depends_on = None


def upgrade():
    op.create_unique_constraint("uq_profiles_id_user", "profiles", ["id", "user_id"])
    op.create_table(
        "workspaces",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("id", "created_by", name="uq_workspace_id_creator"),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 120", name="ck_workspace_name"),
        sa.CheckConstraint(
            "status IN ('active','suspended','deleted')", name="ck_workspace_status"
        ),
        sa.CheckConstraint(
            "(status = 'deleted') = (deleted_at IS NOT NULL)", name="ck_workspace_deleted_at"
        ),
    )
    op.create_index(
        "uq_workspace_default_owner",
        "workspaces",
        ["created_by"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_index("ix_workspace_status_created", "workspaces", ["status", "created_at"])
    op.create_table(
        "workspace_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_workspace_member"),
        sa.CheckConstraint(
            "role IN ('owner','administrator','maintainer','viewer')",
            name="ck_workspace_member_role",
        ),
        sa.CheckConstraint(
            "status IN ('active','suspended','removed')", name="ck_workspace_member_status"
        ),
        sa.CheckConstraint(
            "(status = 'removed') = (removed_at IS NOT NULL)", name="ck_workspace_member_removed_at"
        ),
    )
    op.create_index(
        "ix_workspace_membership_user_status",
        "workspace_memberships",
        ["user_id", "status", "workspace_id"],
    )
    op.create_index(
        "ix_workspace_membership_workspace_role",
        "workspace_memberships",
        ["workspace_id", "status", "role"],
    )
    op.create_table(
        "workspace_profiles",
        sa.Column("workspace_id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("profile_id", name="uq_workspace_profile_one_workspace"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["workspaces.id", "workspaces.created_by"],
            ondelete="CASCADE",
            name="fk_workspace_profile_creator",
        ),
        sa.ForeignKeyConstraint(
            ["profile_id", "user_id"],
            ["profiles.id", "profiles.user_id"],
            ondelete="CASCADE",
            name="fk_workspace_profile_profile_owner",
        ),
    )
    op.create_index("ix_workspace_profiles_user", "workspace_profiles", ["user_id", "profile_id"])

    # Database-generated UUIDs make the migration atomic under PostgreSQL's Alembic
    # transaction. Inactive principals receive suspended workspaces and memberships.
    op.execute("""
      INSERT INTO workspaces
        (id, name, created_by, is_default, status, created_at, updated_at)
      SELECT gen_random_uuid(), 'Personal workspace', id, TRUE,
             CASE WHEN is_active THEN 'active' ELSE 'suspended' END, now(), now()
      FROM users
    """)
    op.execute("""
      INSERT INTO workspace_memberships
        (id, workspace_id, user_id, role, status, created_at, updated_at)
      SELECT gen_random_uuid(), w.id, u.id, 'owner',
             CASE WHEN u.is_active THEN 'active' ELSE 'suspended' END, now(), now()
      FROM users u JOIN workspaces w ON w.created_by=u.id AND w.is_default
    """)
    op.execute("""
      INSERT INTO workspace_profiles (workspace_id, profile_id, user_id, created_at)
      SELECT w.id, p.id, p.user_id, now()
      FROM profiles p JOIN workspaces w ON w.created_by=p.user_id AND w.is_default
      JOIN workspace_memberships m ON m.workspace_id=w.id AND m.user_id=p.user_id AND m.role='owner'
    """)
    op.execute("""
      DO $$ BEGIN
        IF (SELECT count(*) FROM workspace_profiles) <> (SELECT count(*) FROM profiles) THEN
          RAISE EXCEPTION 'workspace profile backfill count mismatch';
        END IF;
        IF EXISTS (
          SELECT 1 FROM workspace_profiles wp JOIN profiles p ON p.id=wp.profile_id
          WHERE wp.user_id <> p.user_id
        ) THEN RAISE EXCEPTION 'workspace profile ownership mismatch'; END IF;
        IF EXISTS (
          SELECT 1 FROM workspaces w
          WHERE w.status='active' AND NOT EXISTS (
            SELECT 1 FROM workspace_memberships m
            WHERE m.workspace_id=w.id AND m.user_id=w.created_by
              AND m.role='owner' AND m.status='active'
          )
        ) THEN RAISE EXCEPTION 'active workspace lacks an active Owner'; END IF;
        IF EXISTS (
          SELECT 1 FROM workspaces w JOIN users u ON u.id=w.created_by
          WHERE NOT EXISTS (
            SELECT 1 FROM workspace_memberships m
            WHERE m.workspace_id=w.id AND m.user_id=u.id AND m.role='owner'
              AND m.status=CASE WHEN u.is_active THEN 'active' ELSE 'suspended' END
          )
        ) THEN RAISE EXCEPTION 'default workspace initial Owner backfill mismatch'; END IF;
        IF EXISTS (
          SELECT 1 FROM workspace_profiles wp
          LEFT JOIN workspace_memberships m
            ON m.workspace_id=wp.workspace_id AND m.user_id=wp.user_id
           AND m.role='owner'
          WHERE m.id IS NULL
        ) THEN RAISE EXCEPTION 'backfilled profile has no matching initial Owner membership'; END IF;
      END $$
    """)


def downgrade():
    bind = op.get_bind()
    # This migration seeds baseline workspace, owner-membership, and profile-association
    # rows. Their presence alone is not user-created activity, but without a durable
    # immutable snapshot the migration cannot prove they remain unchanged. Only a truly
    # empty layer is safely reversible; populated databases require forward repair or
    # backup restoration, never heuristic deletion.
    populated = bind.execute(
        sa.text("""
      SELECT EXISTS (SELECT 1 FROM workspace_profiles)
          OR EXISTS (SELECT 1 FROM workspace_memberships)
          OR EXISTS (SELECT 1 FROM workspaces)
    """)
    ).scalar_one()
    if populated:
        raise RuntimeError(
            "Workspace baseline or activity exists; safe downgrade cannot be proven; "
            "use a forward repair or restore a verified backup"
        )
    op.drop_index("ix_workspace_profiles_user", table_name="workspace_profiles")
    op.drop_table("workspace_profiles")
    op.drop_index("ix_workspace_membership_workspace_role", table_name="workspace_memberships")
    op.drop_index("ix_workspace_membership_user_status", table_name="workspace_memberships")
    op.drop_table("workspace_memberships")
    op.drop_index("ix_workspace_status_created", table_name="workspaces")
    op.drop_index("uq_workspace_default_owner", table_name="workspaces")
    op.drop_table("workspaces")
    op.drop_constraint("uq_profiles_id_user", "profiles", type_="unique")
