"""Add durable admission reservations and per-user request limits."""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("quota_lock", sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("revision", sa.Integer(), nullable=False),
                    sa.CheckConstraint("id = 1", name="ck_quota_lock_singleton"))
    op.execute("INSERT INTO quota_lock (id, revision) VALUES (1, 0)")
    op.create_table("quota_policies", sa.Column("scope_id", sa.Integer(), primary_key=True),
                    sa.Column("requests_per_minute", sa.Integer()), sa.Column("concurrency", sa.Integer()),
                    sa.Column("daily_requests", sa.Integer()), sa.Column("monthly_requests", sa.Integer()))
    op.create_table("quota_reservations",
                    sa.Column("request_id", sa.String(40), sa.ForeignKey("request_logs.request_id"), primary_key=True),
                    sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("created_at", sa.DateTime(), nullable=False), sa.Column("finished_at", sa.DateTime()))
    op.create_index("ix_quota_reservations_user_id", "quota_reservations", ["user_id"])
    op.create_index("ix_quota_reservations_created_at", "quota_reservations", ["created_at"])
    op.create_index("ix_quota_user_created", "quota_reservations", ["user_id", "created_at"])
    op.create_index("ix_quota_user_finished", "quota_reservations", ["user_id", "finished_at"])


def downgrade():
    conn = op.get_bind()
    if any(conn.execute(sa.text("SELECT COUNT(*) FROM " + table)).scalar() for table in ("quota_policies", "quota_reservations")):
        raise RuntimeError("Quota history cannot be safely downgraded without data loss.")
    op.drop_table("quota_reservations")
    op.drop_table("quota_policies")
    op.drop_table("quota_lock")
