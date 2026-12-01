"""Preserve existing active accounts and introduce approval metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("role", sa.String(10), nullable=False, server_default="user"))
        batch.add_column(sa.Column("approval_status", sa.String(12), nullable=False, server_default="pending"))
        batch.add_column(sa.Column("approved_by", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("approved_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("rejected_by", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("rejected_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("rejection_reason", sa.String(1000), nullable=True))
        batch.add_column(sa.Column("suspended_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("suspension_reason", sa.String(1000), nullable=True))
        batch.create_foreign_key("fk_users_approved_by", "users", ["approved_by"], ["id"])
        batch.create_foreign_key("fk_users_rejected_by", "users", ["rejected_by"], ["id"])
        batch.create_check_constraint("ck_user_role", "role IN ('admin', 'user')")
        batch.create_check_constraint("ck_user_approval_status", "approval_status IN ('pending', 'approved', 'rejected', 'suspended')")
    op.execute("UPDATE users SET approval_status = CASE WHEN is_active THEN 'approved' ELSE 'suspended' END")
    op.create_table("account_state_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("admin_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("previous_status", sa.String(12), nullable=False),
        sa.Column("new_status", sa.String(12), nullable=False),
        sa.Column("reason", sa.String(1000)),
        sa.Column("created_at", sa.DateTime(), nullable=False))
    op.create_index("ix_account_state_history_user_id", "account_state_history", ["user_id"])
    op.create_table("admin_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("admin_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True))
    op.create_index("ix_admin_sessions_admin_id", "admin_sessions", ["admin_id"])
    op.create_index("ix_admin_sessions_token_hash", "admin_sessions", ["token_hash"], unique=True)


def downgrade():
    conn = op.get_bind()
    if any(conn.execute(sa.text("SELECT COUNT(*) FROM " + table)).scalar() for table in ("users", "account_state_history", "admin_sessions")):
        raise RuntimeError("Approval data cannot be safely downgraded without data loss.")
    op.drop_table("admin_sessions")
    op.drop_table("account_state_history")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("fk_users_approved_by", type_="foreignkey")
        batch.drop_constraint("fk_users_rejected_by", type_="foreignkey")
        batch.drop_constraint("ck_user_role", type_="check")
        batch.drop_constraint("ck_user_approval_status", type_="check")
        for name in ("role", "approval_status", "approved_by", "approved_at", "rejected_by", "rejected_at", "rejection_reason", "suspended_at", "suspension_reason"):
            batch.drop_column(name)
