"""Introduce model policy and optional per-user restrictions."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("model_policies", sa.Column("model", sa.String(100), primary_key=True),
                    sa.Column("enabled", sa.Boolean(), nullable=False), sa.Column("max_output_tokens", sa.Integer(), nullable=True))
    op.create_table("user_model_policies", sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), primary_key=True),
                    sa.Column("model", sa.String(100), sa.ForeignKey("model_policies.model"), primary_key=True),
                    sa.Column("allowed", sa.Boolean(), nullable=False))


def downgrade():
    conn = op.get_bind()
    if any(conn.execute(sa.text("SELECT COUNT(*) FROM " + table)).scalar() for table in ("model_policies", "user_model_policies")):
        raise RuntimeError("Model policies cannot be safely downgraded without data loss.")
    op.drop_table("user_model_policies")
    op.drop_table("model_policies")
