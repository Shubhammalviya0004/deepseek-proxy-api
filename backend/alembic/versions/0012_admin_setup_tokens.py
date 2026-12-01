"""Add short-lived, single-use administrator setup tokens."""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("admin_setup_tokens",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("admin_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("consumed_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False))
    op.create_index("ix_admin_setup_tokens_admin_id", "admin_setup_tokens", ["admin_id"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM admin_setup_tokens")).scalar():
        raise RuntimeError("Administrator setup history cannot be safely downgraded.")
    op.drop_index("ix_admin_setup_tokens_admin_id", table_name="admin_setup_tokens")
    op.drop_table("admin_setup_tokens")
