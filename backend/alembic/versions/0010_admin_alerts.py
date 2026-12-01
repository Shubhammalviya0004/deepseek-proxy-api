"""Add persistent, deduplicated administrative alerts."""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("admin_alerts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dedup_key", sa.String(150), unique=True, nullable=False),
        sa.Column("category", sa.String(60), nullable=False),
        sa.Column("severity", sa.String(10), nullable=False),
        sa.Column("status", sa.String(15), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("message", sa.String(300), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_occurred_at", sa.DateTime(), nullable=False),
        sa.Column("occurrence_count", sa.Integer(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime()),
        sa.Column("resolved_at", sa.DateTime()),
        sa.Column("admin_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.CheckConstraint("severity IN ('info','warning','critical')", name="ck_alert_severity"),
        sa.CheckConstraint("status IN ('open','acknowledged','resolved')", name="ck_alert_status"))
    op.create_index("ix_admin_alerts_category", "admin_alerts", ["category"])
    op.create_index("ix_admin_alerts_status", "admin_alerts", ["status"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM admin_alerts")).scalar():
        raise RuntimeError("Alert history cannot be safely downgraded without data loss.")
    op.drop_table("admin_alerts")
