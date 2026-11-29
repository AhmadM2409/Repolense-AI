"""Permit immutable terminal roadmap attempts to be retried as new versions."""

import sqlalchemy as sa

from alembic import op

revision = "013"
down_revision = "012"
branch_labels = depends_on = None


def upgrade():
    op.drop_constraint("uq_roadmap_assessment", "career_roadmaps", type_="unique")
    op.create_unique_constraint(
        "uq_roadmap_assessment_version", "career_roadmaps", ["assessment_id", "version"]
    )
    op.drop_constraint("ck_roadmap_bounds", "career_roadmaps", type_="check")
    op.create_check_constraint(
        "ck_roadmap_bounds",
        "career_roadmaps",
        "version>=1 AND status IN ('generating','complete','failed','cancelled') "
        "AND octet_length(result::text)<=65536",
    )


def downgrade():
    duplicate = op.get_bind().execute(
        sa.text(
            "SELECT count(*) FROM career_roadmaps a "
            "JOIN career_roadmaps b ON a.assessment_id=b.assessment_id AND a.id<>b.id"
        )
    ).scalar()
    if duplicate:
        raise RuntimeError("Roadmap retry history exists; refusing destructive downgrade")
    op.drop_constraint("uq_roadmap_assessment_version", "career_roadmaps", type_="unique")
    op.create_unique_constraint("uq_roadmap_assessment", "career_roadmaps", ["assessment_id"])
    op.drop_constraint("ck_roadmap_bounds", "career_roadmaps", type_="check")
    op.create_check_constraint(
        "ck_roadmap_bounds",
        "career_roadmaps",
        "version=1 AND status IN ('generating','complete','failed','cancelled') "
        "AND octet_length(result::text)<=65536",
    )
