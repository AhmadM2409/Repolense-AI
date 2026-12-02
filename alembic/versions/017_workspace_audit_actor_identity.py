"""Represent operational and migration audit actors without synthetic user IDs."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "017"
down_revision = "016"
branch_labels = depends_on = None


def upgrade():
    op.add_column(
        "workspace_audit_events",
        sa.Column("actor_kind", sa.String(16), server_default="user", nullable=False),
    )
    op.add_column(
        "workspace_audit_events", sa.Column("actor_reference", sa.String(128), nullable=True)
    )
    op.alter_column(
        "workspace_audit_events",
        "actor_id",
        existing_type=postgresql.UUID(as_uuid=False),
        nullable=True,
    )
    op.create_check_constraint(
        "ck_workspace_audit_actor_kind",
        "workspace_audit_events",
        "actor_kind IN ('user','admin_operator','system','legacy_migration')",
    )
    op.create_check_constraint(
        "ck_workspace_audit_actor_identity",
        "workspace_audit_events",
        "(actor_kind = 'user' AND actor_id IS NOT NULL AND actor_reference IS NULL) OR "
        "(actor_kind IN ('admin_operator','system','legacy_migration') "
        "AND actor_id IS NULL AND actor_reference IS NOT NULL)",
    )
    # Record that the migration observed the pre-existing default-workspace
    # state. Do not claim which historical actor created it or synthesize a user.
    op.execute(
        sa.text("""
        INSERT INTO workspace_audit_events
            (id, workspace_id, actor_kind, actor_reference, action, details)
        SELECT gen_random_uuid(), w.id, 'legacy_migration', 'alembic:017',
               'legacy_observed',
               jsonb_build_object(
                   'observation_revision', '017',
                   'workspace_creator_attribution', w.created_by,
                   'owner_membership_id', m.id,
                   'profile_association_ids', COALESCE(p.ids, '[]'::jsonb)
               )
        FROM workspaces w
        LEFT JOIN workspace_memberships m
          ON m.workspace_id = w.id AND m.user_id = w.created_by AND m.role = 'owner'
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(wp.profile_id ORDER BY wp.profile_id) AS ids
            FROM workspace_profiles wp WHERE wp.workspace_id = w.id
        ) p ON TRUE
        WHERE w.is_default
    """)
    )


def downgrade():
    bind = op.get_bind()
    bind.execute(sa.text("LOCK TABLE workspace_audit_events IN ACCESS EXCLUSIVE MODE"))
    if bind.scalar(
        sa.text(
            "SELECT EXISTS (SELECT 1 FROM workspace_audit_events "
            "WHERE actor_kind IN ('admin_operator','system','legacy_migration'))"
        )
    ):
        raise RuntimeError(
            "safe downgrade cannot be proven: operational audit history exists; use forward repair"
        )
    op.drop_constraint("ck_workspace_audit_actor_identity", "workspace_audit_events", type_="check")
    op.drop_constraint("ck_workspace_audit_actor_kind", "workspace_audit_events", type_="check")
    op.alter_column(
        "workspace_audit_events",
        "actor_id",
        existing_type=postgresql.UUID(as_uuid=False),
        nullable=False,
    )
    op.drop_column("workspace_audit_events", "actor_reference")
    op.drop_column("workspace_audit_events", "actor_kind")
