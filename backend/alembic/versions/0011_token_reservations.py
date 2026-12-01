"""Persist token reservation estimates and reported consumption."""
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    for name in ("daily_tokens", "monthly_tokens", "max_input_bytes", "max_output_tokens"):
        op.add_column("quota_policies", sa.Column(name, sa.Integer(), nullable=True))
    for name in ("daily_spend", "monthly_spend"):
        op.add_column("quota_policies", sa.Column(name, sa.String(40), nullable=True))
    for name in ("reserved_tokens", "consumed_tokens"):
        op.add_column("quota_reservations", sa.Column(name, sa.Integer(), nullable=True))
    op.add_column("quota_reservations", sa.Column("reserved_cost", sa.String(80), nullable=True))
    op.add_column("quota_reservations", sa.Column("reserved_currency", sa.String(3), nullable=True))
    op.create_table("quota_legacy_usage", sa.Column("request_id", sa.String(40), sa.ForeignKey("request_logs.request_id"), primary_key=True))
    # Capture old logs once: new admission rejections must not become legacy usage.
    op.execute(sa.text("INSERT INTO quota_legacy_usage (request_id) SELECT l.request_id FROM request_logs l LEFT JOIN quota_reservations r ON r.request_id = l.request_id WHERE r.request_id IS NULL"))


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT COUNT(*) FROM quota_reservations WHERE reserved_tokens IS NOT NULL OR consumed_tokens IS NOT NULL OR reserved_cost IS NOT NULL")).scalar():
        raise RuntimeError("Token reservation history cannot be safely downgraded.")
    if bind.execute(sa.text("SELECT COUNT(*) FROM quota_policies WHERE daily_tokens IS NOT NULL OR monthly_tokens IS NOT NULL OR max_input_bytes IS NOT NULL OR max_output_tokens IS NOT NULL OR daily_spend IS NOT NULL OR monthly_spend IS NOT NULL")).scalar():
        raise RuntimeError("Token policies cannot be safely downgraded.")
    op.drop_table("quota_legacy_usage")
    for name in ("reserved_currency", "reserved_cost", "consumed_tokens", "reserved_tokens"):
        op.drop_column("quota_reservations", name)
    for name in ("monthly_spend", "daily_spend", "max_output_tokens", "max_input_bytes", "monthly_tokens", "daily_tokens"):
        op.drop_column("quota_policies", name)
