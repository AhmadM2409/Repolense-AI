"""Add pending memberships and transactional workspace audit history."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "016"
down_revision = "015"
branch_labels = depends_on = None


def _status_check(values):
    op.drop_constraint("ck_workspace_member_status", "workspace_memberships", type_="check")
    op.create_check_constraint(
        "ck_workspace_member_status", "workspace_memberships", f"status IN ({values})"
    )


def upgrade():
    _status_check("'pending','active','suspended','removed'")
    op.create_table(
        "workspace_audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.Column("workspace_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=False), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="RESTRICT"),
    )
    op.create_index(
        "ix_workspace_audit_history", "workspace_audit_events", ["workspace_id", "created_at", "id"]
    )


def downgrade():
    op.execute("""
        LOCK TABLE workspace_memberships, workspace_audit_events IN ACCESS EXCLUSIVE MODE
    """)
    if op.get_bind().scalar(
        sa.text("""
        SELECT EXISTS (SELECT 1 FROM workspace_audit_events)
            OR EXISTS (SELECT 1 FROM workspace_memberships WHERE status = 'pending')
    """)
    ):
        raise RuntimeError("Workspace lifecycle history exists; use forward repair")
    op.drop_table("workspace_audit_events")
    _status_check("'active','suspended','removed'")
