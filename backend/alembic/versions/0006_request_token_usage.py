"""Store provider-reported token metadata without storing message content."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    for name in ("requested_model", "upstream_model"):
        op.add_column("request_logs", sa.Column(name, sa.String(100), nullable=True))
    for name in ("prompt_tokens", "completion_tokens", "total_tokens", "cache_hit_tokens", "cache_miss_tokens", "reasoning_tokens"):
        op.add_column("request_logs", sa.Column(name, sa.Integer(), nullable=True))
    op.add_column("request_logs", sa.Column("usage_status", sa.String(16), nullable=False, server_default="unavailable"))


def downgrade():
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT COUNT(*) FROM request_logs WHERE usage_status != 'unavailable' OR requested_model IS NOT NULL OR upstream_model IS NOT NULL")).scalar():
        raise RuntimeError("Token usage metadata cannot be safely downgraded without data loss.")
    with op.batch_alter_table("request_logs") as batch:
        for name in ("requested_model", "upstream_model", "prompt_tokens", "completion_tokens", "total_tokens", "cache_hit_tokens", "cache_miss_tokens", "reasoning_tokens", "usage_status"):
            batch.drop_column(name)
