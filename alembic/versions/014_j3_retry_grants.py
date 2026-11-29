"""Add one-time, owner-authorized J3 retry allocation without changing normal caps."""

import sqlalchemy as sa

from alembic import op

revision = "014"
down_revision = "013"
branch_labels = depends_on = None


def upgrade():
    op.add_column("career_assessments", sa.Column("roadmap_retry_grant", sa.JSON(), nullable=True))
    op.drop_constraint("ck_assessment_bounds", "career_assessments", type_="check")
    op.create_check_constraint(
        "ck_assessment_bounds", "career_assessments",
        "json_array_length(calls)<=14 AND json_array_length(requirements)<=4 "
        "AND json_array_length(matches)<=4 AND octet_length(snapshot::text)<=32768 "
        "AND octet_length(requirements::text)<=16384 AND octet_length(matches::text)<=65536 "
        "AND octet_length(calls::text)<=16384",
    )


def downgrade():
    over = op.get_bind().execute(
        sa.text("SELECT count(*) FROM career_assessments WHERE json_array_length(calls)>12")
    ).scalar()
    if over:
        raise RuntimeError("Retry call receipts exist; refusing destructive downgrade")
    op.drop_constraint("ck_assessment_bounds", "career_assessments", type_="check")
    op.create_check_constraint(
        "ck_assessment_bounds", "career_assessments",
        "json_array_length(calls)<=12 AND json_array_length(requirements)<=4 "
        "AND json_array_length(matches)<=4 AND octet_length(snapshot::text)<=32768 "
        "AND octet_length(requirements::text)<=16384 AND octet_length(matches::text)<=65536 "
        "AND octet_length(calls::text)<=16384",
    )
    op.drop_column("career_assessments", "roadmap_retry_grant")
