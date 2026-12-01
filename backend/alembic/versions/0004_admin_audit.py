"""Add administrator audit records."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admin_audit_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("admin_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=True),
        sa.Column("previous_state", sa.String(1000), nullable=True),
        sa.Column("updated_state", sa.String(1000), nullable=True),
        sa.Column("reason", sa.String(1000), nullable=True),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    for name in ("admin_id", "action", "created_at"):
        op.create_index("ix_admin_audit_logs_" + name, "admin_audit_logs", [name])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM admin_audit_logs")).scalar():
        raise RuntimeError("Audit history cannot be safely downgraded without data loss.")
    op.drop_table("admin_audit_logs")
